"""Real face detection, tracking, and reference portrait validation service."""

from __future__ import annotations

import json
import logging
import shutil
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from functools import lru_cache
from pathlib import Path
from uuid import UUID

import cv2
import numpy as np
import psutil
from fastapi import HTTPException
from PIL import Image, ImageOps

from ..database import db, now, uid
from ..engine.detector import (
    MediaPipeLandmarker,
    YuNetDetector,
    validate_reference_portrait,
)
from ..engine.models import DEFAULT_MODELS_DIR
from ..engine.tracker import FaceTracker
from ..engine.video import iter_video_frames, probe_video
from .media_service import path_for, record

logger = logging.getLogger("morphix")


class DetectionRunner:
    """Single-worker bounded background runner for CPU face detection and tracking."""

    def __init__(self, models_dir: Path = DEFAULT_MODELS_DIR, *, executor=None):
        self.models_dir = models_dir
        self._owns_executor = executor is None
        self._executor = executor or ThreadPoolExecutor(
            max_workers=1, thread_name_prefix="morphix-detect"
        )
        self._lock = threading.Lock()
        self._slots = threading.BoundedSemaphore(5)
        self._detector = lru_cache(maxsize=1)(self._create_detector)
        self._mesh = None
        self._cancel_events: dict[str, threading.Event] = {}
        self._futures: dict[str, object] = {}

    def _create_detector(self, score, dim, minimum, device):
        return YuNetDetector(
            models_dir=self.models_dir,
            score_threshold=score,
            max_dim=dim,
            min_face=minimum,
            device=device,
        )

    def mesh(self):
        if self._mesh is None:
            self._mesh = MediaPipeLandmarker(models_dir=self.models_dir, num_faces=4)
        return self._mesh

    def recover(self, cfg):
        # One local API process owns the queue. Never resume partially written observations.
        with db(cfg, True) as c:
            stale = c.execute(
                "SELECT * FROM detection_jobs WHERE state NOT IN ('completed','cancelled','failed')"
            ).fetchall()
            for row in stale:
                self._record_event(
                    c,
                    row["id"],
                    "cancelled" if row["cancel_requested_at"] else "failed",
                    row["frames_done"],
                    row["frames_total"],
                    "Interrupted by restart. Run analysis again.",
                )
                c.execute(
                    "UPDATE detection_jobs SET error_code='interrupted',error_message='Interrupted by restart' WHERE id=?",
                    (row["id"],),
                )
        cleanup_thumbnails(cfg, [r["id"] for r in stale])

    def _thumb_dir(self, cfg, detection_id: str) -> Path:
        root = cfg.storage / "outputs" / "thumbnails"
        if root.resolve() != root:
            raise HTTPException(400, "Unsafe thumbnail directory")
        root.mkdir(parents=True, exist_ok=True, mode=0o700)
        target = root / str(UUID(str(detection_id)))
        if root.resolve() != root or target.is_symlink() or target.resolve() != target:
            raise HTTPException(400, "Unsafe thumbnail directory")
        return target

    def thumb_path(self, cfg, detection_id: str, track_id: str) -> Path:
        base = self._thumb_dir(cfg, detection_id)
        safe_name = f"{track_id}.jpg"
        target = base / safe_name
        if target.is_symlink() or target.resolve().parent != base.resolve():
            raise HTTPException(400, "Unsafe thumbnail path")
        return target

    def _record_event(
        self, c, detection_id: str, state: str, done: int, total: int | None, message: str
    ) -> None:
        ts = now()
        legacy = {"decoding": "validating", "analyzing": "tracking"}.get(state, state)
        c.execute(
            "UPDATE detection_details SET stage=? WHERE detection_id=?", (state, detection_id)
        )
        c.execute(
            "UPDATE detection_jobs SET state=?, frames_done=?, frames_total=?, updated_at=? WHERE id=?",
            (legacy, done, total, ts, detection_id),
        )
        seq_row = c.execute(
            """INSERT INTO detection_events(detection_id, state, frames_done, frames_total, message, created_at)
               VALUES(?,?,?,?,?,?) RETURNING sequence""",
            (detection_id, state, done, total, message, ts),
        ).fetchone()
        c.execute(
            "INSERT INTO detection_clocks SELECT ?,source_time FROM detection_details WHERE detection_id=?",
            (seq_row[0], detection_id),
        )

    def _is_cancelled(self, cfg, detection_id: str, ev: threading.Event) -> bool:
        if ev.is_set():
            return True
        with db(cfg) as c:
            row = c.execute(
                "SELECT cancel_requested_at FROM detection_jobs WHERE id=?", (detection_id,)
            ).fetchone()
            if not row or row["cancel_requested_at"]:
                ev.set()
                return True
        return False

    def submit(self, *args, **kwargs):
        if not self._slots.acquire(blocking=False):
            raise HTTPException(429, "Analysis queue full. Retry after another job finishes.")
        try:
            return self._submit(*args, **kwargs)
        except BaseException:
            self._slots.release()
            raise

    def _submit(
        self,
        cfg,
        owner: str,
        video_id: str,
        *,
        sample_fps: float | None = None,
        score_threshold: float = 0.62,
        start=0,
        end=None,
        min_face=16,
        max_dim=640,
        device=None,
    ) -> dict:
        with db(cfg, True) as c:
            from .abuse_service import check_workspace_active_jobs

            check_workspace_active_jobs(c, cfg, owner)
            video = record(c, owner, video_id, "video")
            stop = video["duration"] if end is None else end
            if not start < stop <= video["duration"] + 0.05:
                raise HTTPException(422, "Trim outside source duration")
            if shutil.disk_usage(cfg.storage).free < 256 * 1024**2:
                raise HTTPException(507, "Insufficient storage for observations")
            options = dict(
                start=start,
                end=stop,
                min_face=min_face,
                max_dim=max_dim,
                device=device or cfg.detection_device,
                score_threshold=score_threshold,
            )
            did = uid()
            ts = now()
            models = {"detector": "YuNet 2023mar", "landmarks": "Face Landmarker float16/1"}
            c.execute(
                """INSERT INTO detection_jobs(
                    id, owner, video_id, state, frames_done, frames_total, sample_fps,
                    model_info, created_at, updated_at
                ) VALUES(?,?,?,'queued',0,NULL,?,?,?,?)""",
                (did, owner, str(video["id"]), sample_fps, json.dumps(models), ts, ts),
            )
            c.execute(
                """INSERT INTO detection_events(
                    detection_id, state, frames_done, frames_total, message, created_at
                ) VALUES(?, 'queued', 0, NULL, 'Detection job queued', ?)""",
                (did, ts),
            )

            c.execute(
                "INSERT INTO detection_details(detection_id,stage,options) VALUES(?,?,?)",
                (did, "queued", json.dumps(options)),
            )
        ev = threading.Event()
        with self._lock:
            self._cancel_events[did] = ev
            fut = self._executor.submit(
                self._run_job,
                cfg,
                owner,
                did,
                str(video_id),
                sample_fps,
                score_threshold,
                ev,
                options,
            )
            self._futures[did] = fut
        return self.get_detection(cfg, owner, did, include_frames=False)

    def _run_job(
        self,
        cfg,
        owner: str,
        did: str,
        video_id: str,
        requested_sample_fps: float | None,
        score_threshold: float,
        ev: threading.Event,
        options: dict,
    ) -> None:
        t0 = time.perf_counter()
        proc = psutil.Process()
        peak_rss = proc.memory_info().rss
        try:
            with db(cfg, True) as c:
                if self._is_cancelled(cfg, did, ev):
                    self._record_event(c, did, "cancelled", 0, None, "Cancelled before start")
                    return
                self._record_event(c, did, "validating", 0, None, "Probing video stream")

            video_path = path_for(cfg, video_id, "video")
            if not video_path.is_file():
                raise FileNotFoundError("Video file is no longer available")
            with db(cfg, True) as c:
                self._record_event(
                    c, did, "decoding", 0, None, "Reading stream timestamps and rotation"
                )
            info = probe_video(video_path)

            # Adaptive sampling: full FPS for short clips (<= 8s), bounded for longer videos
            if requested_sample_fps is not None:
                eff_sample_fps = min(info.fps, float(requested_sample_fps))
            elif info.duration <= 8.0:
                eff_sample_fps = min(info.fps, 12.0)
            elif info.duration <= 30.0:
                eff_sample_fps = min(info.fps, 8.0)
            else:
                eff_sample_fps = min(info.fps, 5.0)

            sample_interval = 1 / eff_sample_fps
            est_sampled = max(1, round((options["end"] - options["start"]) * eff_sample_fps))
            detector = self._detector(
                score_threshold, options["max_dim"], options["min_face"], options["device"]
            )
            tracker = FaceTracker(
                max_missed_frames=max(8, int(round(1.5 / max(0.05, sample_interval)))),
            )

            with db(cfg, True) as c:
                c.execute(
                    "UPDATE detection_jobs SET sample_fps=? WHERE id=?",
                    (round(eff_sample_fps, 3), did),
                )
                self._record_event(
                    c,
                    did,
                    "detecting",
                    0,
                    est_sampled,
                    f"Detecting faces at {eff_sample_fps:.1f} fps",
                )

            frames_done = 0
            stats = {"corrupt": 0}
            timing = []
            last_emit = time.monotonic()
            for decoded in iter_video_frames(
                video_path,
                sample_fps=eff_sample_fps,
                start=options["start"],
                end=options["end"],
                stats=stats,
                should_cancel=lambda: self._is_cancelled(cfg, did, ev),
            ):
                if self._is_cancelled(cfg, did, ev):
                    with db(cfg, True) as c:
                        self._record_event(
                            c,
                            did,
                            "cancelled",
                            frames_done,
                            max(frames_done, est_sampled),
                            "Detection cancelled by user",
                        )
                    return

                timing.append((decoded.pts, decoded.source_index))
                faces = detector.detect(decoded.bgr)
                tracker.update(
                    decoded.bgr,
                    faces,
                    frame_index=decoded.index,
                    timestamp=decoded.timestamp,
                )
                frames_done += 1
                rss = proc.memory_info().rss
                if rss > peak_rss:
                    peak_rss = rss

                now_mono = time.monotonic()
                if frames_done == 1 or frames_done % 8 == 0 or (now_mono - last_emit) >= 0.25:
                    total_now = max(est_sampled, frames_done)
                    with db(cfg, True) as c:
                        c.execute(
                            "UPDATE detection_details SET source_time=? WHERE detection_id=?",
                            (decoded.timestamp, did),
                        )
                        self._record_event(
                            c,
                            did,
                            "detecting",
                            frames_done,
                            total_now,
                            f"Analyzed {frames_done} of ~{total_now} frames",
                        )
                    last_emit = now_mono

            if self._is_cancelled(cfg, did, ev):
                with db(cfg, True) as c:
                    self._record_event(
                        c, did, "cancelled", frames_done, max(1, frames_done), "Cancelled"
                    )
                return

            if not frames_done:
                raise ValueError("No decodable frames within trim")
            final_total = frames_done
            with db(cfg, True) as c:
                self._record_event(
                    c,
                    did,
                    "tracking",
                    frames_done,
                    final_total,
                    "Finalizing face tracks, landmarks, and thumbnails",
                )

            tracks = tracker.finalize(sample_interval_sec=sample_interval)
            thumb_dir = self._thumb_dir(cfg, did)
            thumb_dir.mkdir(parents=True, exist_ok=True, mode=0o700)

            with db(cfg, True) as c:
                self._record_event(
                    c,
                    did,
                    "analyzing",
                    frames_done,
                    final_total,
                    "Extracting representative landmarks and pose",
                )
            geometry = {}
            with nullcontext(self.mesh()) as landmarker:
                for trk in tracks:
                    if self._is_cancelled(cfg, did, ev):
                        shutil.rmtree(thumb_dir, ignore_errors=True)
                        with db(cfg, True) as c:
                            self._record_event(
                                c, did, "cancelled", frames_done, final_total, "Cancelled"
                            )
                        return
                    landmarks = None
                    pose = None
                    if trk["best_crop_bgr"] is not None and trk["best_crop_meta"] is not None:
                        landmarks, pose, _lm_count = landmarker.enrich_crop(
                            trk["best_crop_bgr"], trk["best_crop_meta"]
                        )
                    geometry[trk["track_id"]] = {
                        "expressions": landmarker.expressions if landmarks else {},
                        "dense_landmark_count": _lm_count if landmarks else 0,
                        "landmark_confidence": None,
                    }
                    trk["landmarks"] = landmarks
                    trk["pose"] = pose
                    thumb_rel = None
                    if trk["thumb_jpeg"]:
                        tp = self.thumb_path(cfg, did, trk["track_id"])
                        tp.write_bytes(trk["thumb_jpeg"])
                        thumb_rel = f"{did}/{trk['track_id']}.jpg"
                    trk["thumbnail_rel"] = thumb_rel

            elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            rss = proc.memory_info().rss
            if rss > peak_rss:
                peak_rss = rss
            benchmark = {
                "elapsed_ms": elapsed_ms,
                "detection_provider": detector.provider,
                "fallback": detector.fallback,
                "landmark_provider": "MediaPipe CPU",
                "rotation": info.rotation,
                "time_base": info.time_base,
                "start_pts": info.start_pts,
                "corrupt_frames_skipped": stats["corrupt"],
                "duration": info.duration,
                "has_audio": info.has_audio,
                "frames_analyzed": frames_done,
                "fps": round(frames_done / max(0.001, elapsed_ms / 1000.0), 2),
                "ms_per_frame": round(elapsed_ms / max(1, frames_done), 2),
                "peak_rss_bytes": peak_rss,
                "source_fps": round(info.fps, 3),
                "effective_sample_fps": round(eff_sample_fps, 3),
                "source_resolution": [info.width, info.height],
                "track_count": len(tracks),
                "scene_cut_count": len(tracker.scene_cuts),
            }

            ts = now()
            with db(cfg, True) as c:
                # Re-check cancellation atomically before committing completed state
                row = c.execute(
                    "SELECT cancel_requested_at FROM detection_jobs WHERE id=?", (did,)
                ).fetchone()
                if not row or row["cancel_requested_at"]:
                    shutil.rmtree(thumb_dir, ignore_errors=True)
                    if row:
                        self._record_event(
                            c, did, "cancelled", frames_done, final_total, "Cancelled"
                        )
                    return

                c.execute(
                    "UPDATE detection_details SET geometry=?, source_time=? WHERE detection_id=?",
                    (json.dumps(geometry), decoded.timestamp, did),
                )
                c.executemany(
                    "INSERT INTO source_frames VALUES(?,?,?,?)",
                    ((did, i, pts, idx) for i, (pts, idx) in enumerate(timing)),
                )
                for trk in tracks:
                    c.execute(
                        """INSERT INTO face_tracks(
                            id, detection_id, owner, track_id, label, best_frame, best_time,
                            confidence, uncertainty_score, appearance_count, total_duration,
                            bbox, bbox_norm, landmarks, pose, segments, quality_flags,
                            thumbnail_rel, created_at
                        ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                        (
                            uid(),
                            did,
                            owner,
                            trk["track_id"],
                            trk["label"],
                            trk["best_frame"],
                            trk["best_time"],
                            trk["confidence"],
                            trk["uncertainty_score"],
                            trk["appearance_count"],
                            trk["total_duration"],
                            json.dumps(trk["bbox"]),
                            json.dumps(trk["bbox_norm"]),
                            json.dumps(trk["landmarks"]) if trk["landmarks"] else None,
                            json.dumps(trk["pose"]) if trk["pose"] else None,
                            json.dumps(trk["segments"]),
                            json.dumps(trk["quality_flags"]),
                            trk["thumbnail_rel"],
                            ts,
                        ),
                    )
                    for frec in trk["frames"]:
                        c.execute(
                            """INSERT INTO face_track_frames(
                                detection_id, track_id, frame_index, timestamp,
                                bbox, bbox_norm, keypoints_norm, confidence, uncertain, flags
                            ) VALUES(?,?,?,?,?,?,?,?,?,?)""",
                            (
                                did,
                                trk["track_id"],
                                frec.frame_index,
                                frec.timestamp,
                                json.dumps([round(v, 2) for v in frec.bbox]),
                                json.dumps([round(v, 5) for v in frec.bbox_norm]),
                                json.dumps(
                                    {
                                        k: [round(v[0], 5), round(v[1], 5)]
                                        for k, v in frec.keypoints_norm.items()
                                    }
                                ),
                                round(frec.confidence, 4),
                                bool(frec.uncertain),
                                json.dumps(frec.flags),
                            ),
                        )

                c.execute(
                    "UPDATE detection_jobs SET benchmark=?, scene_cuts=? WHERE id=?",
                    (json.dumps(benchmark), json.dumps(tracker.scene_cuts), did),
                )
                self._record_event(
                    c,
                    did,
                    "completed",
                    final_total,
                    final_total,
                    f"Detected {len(tracks)} face track{'s' if len(tracks) != 1 else ''}",
                )
        except Exception as exc:
            logger.error(
                json.dumps(
                    {
                        "event": "detection_failed",
                        "exception": type(exc).__name__,
                    }
                )
            )
            cleanup_thumbnails(cfg, [did])
            try:
                with db(cfg, True) as c:
                    row = c.execute(
                        "SELECT frames_done, frames_total FROM detection_jobs WHERE id=?",
                        (did,),
                    ).fetchone()
                    if row:
                        c.execute(
                            "UPDATE detection_jobs SET error_code=?, error_message=? WHERE id=?",
                            (
                                type(exc).__name__.lower(),
                                "Unable to analyze this clip. Check media, model files or shorten the trim.",
                                did,
                            ),
                        )
                        self._record_event(
                            c,
                            did,
                            "failed",
                            row["frames_done"],
                            row["frames_total"],
                            "Detection failed",
                        )
            except Exception:
                pass
        finally:
            with self._lock:
                self._cancel_events.pop(did, None)
                self._futures.pop(did, None)
            self._slots.release()

    def cancel(self, cfg, owner: str, detection_id: str) -> dict:
        with db(cfg, True) as c:
            row = c.execute(
                "SELECT * FROM detection_jobs WHERE id=? AND owner=?", (detection_id, owner)
            ).fetchone()
            if not row:
                raise HTTPException(404, "Detection job not found")
            if row["state"] not in ("completed", "failed", "cancelled"):
                ts = now()
                c.execute(
                    "UPDATE detection_jobs SET cancel_requested_at=?, updated_at=? WHERE id=? AND cancel_requested_at IS NULL",
                    (ts, ts, detection_id),
                )
                with self._lock:
                    ev = self._cancel_events.get(detection_id)
                    if ev:
                        ev.set()
                # If job never started (e.g., queued without active future), mark cancelled
                with self._lock:
                    active_future = self._futures.get(detection_id)
                if row["state"] == "queued" and (
                    active_future is None or active_future.cancel()
                ):
                    if active_future is not None:
                        with self._lock:
                            self._cancel_events.pop(detection_id, None)
                            self._futures.pop(detection_id, None)
                        self._slots.release()
                    self._record_event(
                        c,
                        detection_id,
                        "cancelled",
                        row["frames_done"],
                        row["frames_total"],
                        "Detection cancelled",
                    )
        return self.get_detection(cfg, owner, detection_id, include_frames=False)

    def get_detection(
        self, cfg, owner: str, detection_id: str, *, include_frames: bool = True
    ) -> dict:
        with db(cfg) as c:
            row = c.execute(
                "SELECT * FROM detection_jobs WHERE id=? AND owner=?", (detection_id, owner)
            ).fetchone()
            if not row:
                raise HTTPException(404, "Detection job not found")
            data = dict(row)
            data.pop("owner")
            record(c, owner, data["video_id"], "video")
            extra = c.execute(
                "SELECT * FROM detection_details WHERE detection_id=?", (detection_id,)
            ).fetchone()
            geometry = {}
            if extra:
                data.update(
                    state=extra["stage"],
                    source_time=extra["source_time"],
                    options=json.loads(extra["options"]),
                )
                geometry = json.loads(extra["geometry"])
            data["message"] = c.execute(
                "SELECT message FROM detection_events WHERE detection_id=? ORDER BY sequence DESC LIMIT 1",
                (detection_id,),
            ).fetchone()[0]
            for k in ("model_info", "benchmark", "scene_cuts"):
                data[k] = json.loads(data[k]) if data[k] else None
            total = data["frames_total"]
            done = data["frames_done"]
            if data["state"] == "completed":
                data["progress"] = 1.0
            elif total and total > 0:
                data["progress"] = round(min(0.99, done / float(total)), 4)
            else:
                data["progress"] = 0.0

            track_rows = c.execute(
                "SELECT * FROM face_tracks WHERE detection_id=? AND owner=? ORDER BY created_at, track_id",
                (detection_id, owner),
            ).fetchall()
            tracks = []
            for tr in track_rows:
                t = dict(tr)
                t.pop("owner")
                t.pop("thumbnail_rel", None)
                for col in (
                    "bbox",
                    "bbox_norm",
                    "landmarks",
                    "pose",
                    "segments",
                    "quality_flags",
                ):
                    t[col] = json.loads(t[col]) if t[col] else None
                t["thumbnail_url"] = (
                    f"/detections/{detection_id}/tracks/{t['track_id']}/thumbnail"
                )
                t.update(geometry.get(t["track_id"], {}))
                t["first_seen"] = t["segments"][0]["start"]
                t["last_seen"] = c.execute(
                    "SELECT timestamp FROM face_track_frames WHERE detection_id=? AND track_id=? ORDER BY frame_index DESC LIMIT 1",
                    (detection_id, t["track_id"]),
                ).fetchone()[0]
                t["quality"] = round(t["confidence"] * (1 - t["uncertainty_score"]), 4)
                tracks.append(t)
            data["tracks"] = tracks

            if include_frames and data["state"] == "completed":
                clocks = {
                    r[0]: r[1:]
                    for r in c.execute(
                        "SELECT frame_index,pts,source_index FROM source_frames WHERE detection_id=?",
                        (detection_id,),
                    )
                }
                frows = c.execute(
                    """SELECT track_id, frame_index, timestamp, bbox, bbox_norm,
                              keypoints_norm, confidence, uncertain, flags
                       FROM face_track_frames WHERE detection_id=? ORDER BY frame_index, track_id""",
                    (detection_id,),
                ).fetchall()
                frames_by_idx: dict[int, dict] = {}
                for fr in frows:
                    idx = fr["frame_index"]
                    entry = frames_by_idx.setdefault(
                        idx,
                        {
                            "frame_index": idx,
                            "timestamp": fr["timestamp"],
                            "faces": [],
                            "pts": clocks.get(idx, (None, None))[0],
                            "source_index": clocks.get(idx, (None, None))[1],
                        },
                    )
                    entry["faces"].append(
                        {
                            "track_id": fr["track_id"],
                            "bbox": json.loads(fr["bbox"]),
                            "bbox_norm": json.loads(fr["bbox_norm"]),
                            "keypoints_norm": json.loads(fr["keypoints_norm"]),
                            "confidence": fr["confidence"],
                            "uncertain": bool(fr["uncertain"]),
                            "flags": json.loads(fr["flags"]),
                        }
                    )
                data["frames"] = list(frames_by_idx.values())
            else:
                data["frames"] = []
            return data

    def get_events(self, cfg, owner: str, detection_id: str, after: int = 0) -> dict:
        with db(cfg) as c:
            job = c.execute(
                "SELECT coalesce(x.stage,j.state) state,j.frames_done,j.frames_total,j.video_id FROM detection_jobs j LEFT JOIN detection_details x ON j.id=x.detection_id WHERE j.id=? AND j.owner=?",
                (detection_id, owner),
            ).fetchone()
            if not job:
                raise HTTPException(404, "Detection job not found")
            record(c, owner, job["video_id"], "video")
            rows = c.execute(
                """SELECT sequence, state, frames_done, frames_total, message, created_at,source_time
                   FROM detection_events LEFT JOIN detection_clocks USING(sequence) WHERE detection_id=? AND sequence>? ORDER BY sequence LIMIT 500""",
                (detection_id, after),
            ).fetchall()
            return {
                "detection_id": detection_id,
                "state": job["state"],
                "frames_done": job["frames_done"],
                "frames_total": job["frames_total"],
                "events": [dict(r) for r in rows],
            }

    def validate_reference(self, cfg, owner, media_id, face_index=None):
        with db(cfg) as c:
            record(c, owner, media_id, "reference")
            cached = c.execute(
                "SELECT analysis FROM reference_choices WHERE media_id=? AND face_index=?",
                (media_id, -1 if face_index is None else face_index),
            ).fetchone()
            if cached:
                return json.loads(cached[0])
        if not self._slots.acquire(blocking=False):
            raise HTTPException(429, "Analysis queue full")
        try:
            return self._executor.submit(
                self._portrait, cfg, owner, media_id, face_index
            ).result()
        finally:
            self._slots.release()

    def _portrait(self, cfg, owner, media_id, face_index):
        with db(cfg) as c:
            record(c, owner, media_id, "reference")
        img_path = path_for(cfg, media_id, "reference")
        if not img_path.is_file():
            raise HTTPException(404, "Reference image file is unavailable")

        with Image.open(img_path) as pil_img:
            rgb = np.array(ImageOps.exif_transpose(pil_img).convert("RGB"))
        bgr = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)

        detector = self._detector(0.62, 640, 16, "cpu")
        result = validate_reference_portrait(bgr, detector, self.mesh(), face_index)
        models = {"detector": detector.provider, "landmarks": "MediaPipe CPU"}
        ts = now()
        with db(cfg, True) as c:
            record(c, owner, media_id, "reference")
            selected = -1 if face_index is None else face_index
            if result["valid"] or face_index is None:
                data = dict(media_id=media_id, **result, model_info=models, created_at=ts)
                c.execute(
                    """INSERT INTO reference_choices(media_id, face_index, analysis) VALUES(?,?,?)
                       ON CONFLICT(media_id, face_index) DO UPDATE SET analysis=excluded.analysis""",
                    (media_id, selected, json.dumps(data)),
                )
                if result["valid"] and selected == -1:
                    c.execute(
                        """INSERT INTO reference_choices(media_id, face_index, analysis) VALUES(?,?,?)
                           ON CONFLICT(media_id, face_index) DO UPDATE SET analysis=excluded.analysis""",
                        (media_id, 0, json.dumps(data)),
                    )
            c.execute(
                """INSERT INTO reference_analyses(
                    media_id, owner, valid, face_count, primary_face, faces,
                    quality, issues, model_info, created_at
                ) VALUES(?,?,?,?,?,?,?,?,?,?)
                ON CONFLICT(media_id) DO UPDATE SET
                    owner=excluded.owner, valid=excluded.valid, face_count=excluded.face_count,
                    primary_face=excluded.primary_face, faces=excluded.faces, quality=excluded.quality,
                    issues=excluded.issues, model_info=excluded.model_info, created_at=excluded.created_at""",
                (
                    str(media_id),
                    owner,
                    bool(result["valid"]),
                    result["face_count"],
                    json.dumps(result["primary_face"]) if result["primary_face"] else None,
                    json.dumps(result["faces"]),
                    json.dumps(result["quality"]),
                    json.dumps(result["issues"]),
                    json.dumps(models),
                    ts,
                ),
            )

        return {
            "media_id": str(media_id),
            **result,
            "model_info": models,
            "created_at": ts,
        }

    def request_stop(self) -> None:
        with self._lock:
            for ev in self._cancel_events.values():
                ev.set()

    def shutdown(self) -> None:
        self.request_stop()
        if self._owns_executor:
            self._executor.shutdown(wait=True, cancel_futures=True)
        if self._mesh:
            self._mesh.close()
        self._detector.cache_clear()


def cleanup_thumbnails(cfg, detection_ids: list[str]) -> None:
    root = cfg.storage / "outputs" / "thumbnails"
    if not root.exists() or root.is_symlink() or root.resolve() != root:
        return
    for did in detection_ids:
        try:
            target = root / str(UUID(str(did)))
            if not target.is_symlink() and target.resolve() == target:
                shutil.rmtree(target, ignore_errors=True)
        except ValueError:
            continue
