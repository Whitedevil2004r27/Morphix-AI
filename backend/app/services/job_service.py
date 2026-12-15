"""Worker-side job persistence and Phase 2.3 asynchronous AI face replacement job runner."""

from __future__ import annotations

import json
import logging
import shutil
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from uuid import UUID

import cv2
import numpy as np
from fastapi import HTTPException
from PIL import Image, ImageOps

from ..database import db, now, uid
from ..engine.detector import MediaPipeLandmarker, YuNetDetector
from ..engine.models import DEFAULT_MODELS_DIR
from ..engine.renderer import CancelledError, TrackTargetHint, render_video_replacement
from ..engine.swapper import GhostFaceSwapper, SwapperError
from .media_service import path_for, record
from .project_service import get as get_project

logger = logging.getLogger("morphix")

# Phase 2.1 worker-side persistence states (preserved for backward compatibility)
STATES = (
    "queued",
    "validating",
    "detecting",
    "tracking",
    "processing",
    "rendering",
    "completed",
    "failed",
    "cancelled",
)

GENERATION_STATES = (
    "queued",
    "validating",
    "loading_model",
    "preparing_reference",
    "decoding",
    "replacing_faces",
    "blending",
    "rendering",
    "validating_output",
    "completed",
    "failed",
    "cancelled",
)

TERMINAL_GENERATION_STATES = ("completed", "failed", "cancelled")


def unavailable():
    raise HTTPException(501, "This feature is not implemented in Phase 2.3")


def log_event(c, jid):
    c.execute(
        """INSERT INTO job_events(job_id,state,frames_done,frames_total,created_at)
                SELECT id,state,frames_done,frames_total,updated_at FROM jobs WHERE id=?""",
        (jid,),
    )


def enqueue(cfg, pid):
    with db(cfg, True) as c:
        if not c.execute(
            "SELECT 1 FROM consent_records WHERE project_id=?", (pid,)
        ).fetchone():
            raise ValueError("Project must have consent")
        jid = uid()
        c.execute(
            "INSERT INTO jobs(id,project_id,state,created_at,updated_at) VALUES(?,?,'queued',?,?)",
            (jid, pid, now(), now()),
        )
        log_event(c, jid)
        return jid


def advance(cfg, jid, state, done=0, total=None, error=None):
    with db(cfg, True) as c:
        row = c.execute("SELECT * FROM jobs WHERE id=?", (jid,)).fetchone()
        if not row or row["state"] in STATES[-3:]:
            raise ValueError("Missing or terminal job")
        current = row["state"]
        if row["cancel_requested_at"] and state != "cancelled":
            raise ValueError("Cancellation pending")
        if state not in (current, STATES[STATES.index(current) + 1], "failed", "cancelled"):
            raise ValueError("Illegal job transition")
        if state == current and done < row["frames_done"]:
            raise ValueError("Progress regressed")
        if state == "completed" and (
            not total
            or done != total
            or row["frames_total"] != total
            or row["frames_done"] != total
        ):
            raise ValueError("Incomplete render")
        if (
            state == current
            and row["frames_total"] is not None
            and total != row["frames_total"]
        ):
            raise ValueError("Frame total changed during stage")
        if state == "failed" and not error:
            raise ValueError("Failure needs an error code")
        c.execute(
            "UPDATE jobs SET state=?,frames_done=?,frames_total=?,error_code=?,updated_at=? WHERE id=?",
            (state, done, total, error, now(), jid),
        )
        log_event(c, jid)


def request_cancel(cfg, owner, jid):
    with db(cfg, True) as c:
        cur = c.execute(
            """UPDATE jobs SET cancel_requested_at=?,updated_at=? WHERE id=?
        AND project_id IN (SELECT id FROM projects WHERE owner=?)
        AND state NOT IN ('completed','failed','cancelled') AND cancel_requested_at IS NULL""",
            (now(), now(), jid, owner),
        )
        return cur.rowcount == 1


class GenerationRunner:
    """Single-worker bounded background runner for Phase 2.3 AI video face replacement."""

    MIN_FREE_DISK_BYTES = 250 * 1024 * 1024

    def __init__(self, models_dir: Path = DEFAULT_MODELS_DIR):
        self.models_dir = models_dir
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="morphix-gen")
        self._lock = threading.Lock()
        self._cancel_events: dict[str, threading.Event] = {}
        self._futures: dict[str, object] = {}
        self._swapper = GhostFaceSwapper(models_dir=models_dir)

    def recover(self, cfg):
        with db(cfg, True) as c:
            rows = c.execute(
                "SELECT id,frames_done,frames_total FROM generation_jobs WHERE state NOT IN ('completed','cancelled','failed')"
            ).fetchall()
            for row in rows:
                jid = row["id"]
                path = self.output_path(cfg, jid)
                path.with_suffix(".part.mp4").unlink(missing_ok=True)
                path.unlink(missing_ok=True)
                message = "Generation interrupted by server shutdown. Submit again."
                c.execute(
                    "UPDATE generation_jobs SET error_code='interrupted',error_message=? WHERE id=?",
                    (message, jid),
                )
                self._record_event(
                    c, jid, "failed", row["frames_done"], row["frames_total"], message
                )

    def output_path(self, cfg, job_id: str) -> Path:
        root = cfg.storage / "outputs"
        root.mkdir(parents=True, exist_ok=True, mode=0o700)
        target = root / f"{UUID(str(job_id))}.mp4"
        if root.resolve() != root or target.is_symlink() or target.resolve().parent != root:
            raise HTTPException(400, "Unsafe output path")
        return target

    def _record_event(
        self,
        c,
        job_id: str,
        state: str,
        done: int,
        total: int | None,
        message: str,
        *,
        elapsed_ms: float | None = None,
        fps: float | None = None,
        eta_seconds: float | None = None,
    ) -> None:
        ts = now()
        c.execute(
            """UPDATE generation_jobs
               SET state=?, frames_done=?, frames_total=?, elapsed_ms=COALESCE(?, elapsed_ms),
                   fps=COALESCE(?, fps), eta_seconds=?, updated_at=?
               WHERE id=?""",
            (state, done, total, elapsed_ms, fps, eta_seconds, ts, job_id),
        )
        c.execute(
            """INSERT INTO generation_events(job_id, state, frames_done, frames_total, message, created_at)
               VALUES(?,?,?,?,?,?)""",
            (job_id, state, done, total, message, ts),
        )

    def _is_cancelled(self, cfg, job_id: str, ev: threading.Event) -> bool:
        if ev.is_set():
            return True
        with db(cfg) as c:
            row = c.execute(
                "SELECT cancel_requested_at FROM generation_jobs WHERE id=?", (job_id,)
            ).fetchone()
            if not row or row["cancel_requested_at"]:
                ev.set()
                return True
        return False

    def submit(
        self,
        cfg,
        owner: str,
        *,
        project_id: str,
        detection_id: str | None = None,
        settings_override: dict | None = None,
        device: str | None = None,
        reference_face_indices: dict[str, int] | None = None,
    ) -> dict:
        free_bytes = shutil.disk_usage(cfg.storage).free
        if free_bytes < self.MIN_FREE_DISK_BYTES:
            raise HTTPException(
                409,
                "Insufficient free disk space for video generation (at least 250 MiB required).",
            )

        with db(cfg, True) as c:
            proj = get_project(c, owner, str(project_id))
            if not proj["video_id"]:
                raise HTTPException(422, "Project must have an uploaded video")
            if not proj["consent"]:
                raise HTTPException(403, "Project consent confirmation is required")
            if not proj["assignments"]:
                raise HTTPException(
                    422, "At least one face track must be assigned a reference portrait"
                )
            # Verify video and all assigned references exist & have not expired
            record(c, owner, proj["video_id"], "video")
            for a in proj["assignments"]:
                record(c, owner, a["reference_id"], "reference")

            for a in proj["assignments"]:
                if not a.get("detection_id") or (
                    detection_id and str(detection_id) != a["detection_id"]
                ):
                    raise HTTPException(422, "Reconfirm assignments against this detection")
                detection_id = a["detection_id"]
                if (reference_face_indices or {}).get(a["track_id"], a["face_index"]) != a[
                    "face_index"
                ]:
                    raise HTTPException(
                        422, "Update the selected reference in the project first"
                    )
            reference_face_indices = {
                a["track_id"]: a["face_index"] for a in proj["assignments"]
            }
            # Resolve completed detection job for this video
            if detection_id:
                det_row = c.execute(
                    """SELECT id, state, video_id FROM detection_jobs
                       WHERE id=? AND owner=?""",
                    (str(detection_id), owner),
                ).fetchone()
                if not det_row:
                    raise HTTPException(404, "Detection job not found for this workspace")
                if det_row["video_id"] != proj["video_id"]:
                    raise HTTPException(
                        422, "Detection job does not match the project's video"
                    )
                if det_row["state"] != "completed":
                    raise HTTPException(
                        409, "Face detection must finish before starting generation"
                    )
                resolved_det_id = det_row["id"]
            else:
                det_row = c.execute(
                    """SELECT id FROM detection_jobs
                       WHERE video_id=? AND owner=? AND state='completed'
                       ORDER BY updated_at DESC LIMIT 1""",
                    (proj["video_id"], owner),
                ).fetchone()
                if not det_row:
                    raise HTTPException(
                        409,
                        "Analyze the video with face detection before starting generation.",
                    )
                resolved_det_id = det_row["id"]

            # Ensure all assigned track_ids exist in that completed detection
            known_tracks = {
                r[0]
                for r in c.execute(
                    "SELECT track_id FROM face_tracks WHERE detection_id=? AND owner=?",
                    (resolved_det_id, owner),
                ).fetchall()
            }
            missing = [
                a["track_id"] for a in proj["assignments"] if a["track_id"] not in known_tracks
            ]
            if missing:
                raise HTTPException(
                    422,
                    f"Assigned face track(s) not found in detection results: {', '.join(missing)}",
                )

            effective_settings = settings_override or proj["settings"]
            if effective_settings.get("identity_strength", 0.85) <= 0:
                raise HTTPException(422, "Choose a positive identity strength")
            if (
                c.execute(
                    "SELECT COUNT(*) FROM generation_jobs WHERE state NOT IN ('completed','cancelled','failed')"
                ).fetchone()[0]
                >= 4
            ):
                raise HTTPException(429, "Generation queue full. Try again later.")
            requested_device = device or cfg.device
            jid = uid()
            ts = now()
            c.execute(
                """INSERT INTO generation_jobs(
                    id, owner, project_id, video_id, detection_id, state,
                    assignments_json, settings_json, start_sec, end_sec, preserve_audio,
                    requested_device, frames_done, created_at, updated_at
                ) VALUES(?,?,?,?,?,'queued',?,?,?,?,?,?,0,?,?)""",
                (
                    jid,
                    owner,
                    str(project_id),
                    proj["video_id"],
                    resolved_det_id,
                    json.dumps(proj["assignments"]),
                    json.dumps(effective_settings),
                    float(proj["start"] or 0.0),
                    proj["end"],
                    1 if proj["output"].get("preserve_audio", True) else 0,
                    requested_device,
                    ts,
                    ts,
                ),
            )
            c.execute(
                """INSERT INTO generation_events(
                    job_id, state, frames_done, frames_total, message, created_at
                ) VALUES(?, 'queued', 0, NULL, 'Generation job queued', ?)""",
                (jid, ts),
            )

        ev = threading.Event()
        with self._lock:
            self._cancel_events[jid] = ev
            fut = self._executor.submit(
                self._run_job,
                cfg,
                owner,
                jid,
                proj["video_id"],
                resolved_det_id,
                proj["assignments"],
                effective_settings,
                float(proj["start"] or 0.0),
                proj["end"],
                bool(proj["output"].get("preserve_audio", True)),
                requested_device,
                reference_face_indices or {},
                ev,
            )
            self._futures[jid] = fut

        return self.get_job(cfg, owner, jid)

    def _run_job(
        self,
        cfg,
        owner: str,
        jid: str,
        video_id: str,
        detection_id: str,
        assignments: list[dict],
        settings: dict,
        start_sec: float,
        end_sec: float | None,
        preserve_audio: bool,
        requested_device: str,
        reference_face_indices: dict[str, int],
        ev: threading.Event,
    ) -> None:
        t0 = time.perf_counter()
        out_path = self.output_path(cfg, jid)
        try:
            with db(cfg, True) as c:
                if self._is_cancelled(cfg, jid, ev):
                    self._record_event(c, jid, "cancelled", 0, None, "Cancelled before start")
                    return
                self._record_event(
                    c, jid, "validating", 0, None, "Validating inputs and tracks"
                )

            video_path = path_for(cfg, video_id, "video")
            if not video_path.is_file():
                raise FileNotFoundError("Source video file is unavailable")

            # Load detection track trajectories for assigned tracks ONLY
            track_hints: dict[str, TrackTargetHint] = {}
            with db(cfg) as c:
                sampling = c.execute(
                    "SELECT sample_fps FROM detection_jobs WHERE id=? AND owner=?",
                    (detection_id, owner),
                ).fetchone()[0]
                for a in assignments:
                    tid = a["track_id"]
                    frows = c.execute(
                        """SELECT timestamp, bbox, uncertain, flags
                           FROM face_track_frames
                           WHERE detection_id=? AND track_id=?
                           ORDER BY timestamp""",
                        (detection_id, tid),
                    ).fetchall()
                    track_hints[tid] = TrackTargetHint(
                        track_id=tid,
                        max_delta=min(0.25, 0.65 / (sampling or 5)),
                        frames=[
                            {
                                "timestamp": float(fr["timestamp"]),
                                "bbox": json.loads(fr["bbox"]),
                                "uncertain": bool(fr["uncertain"]),
                                "flags": json.loads(fr["flags"]),
                            }
                            for fr in frows
                        ],
                    )

            if self._is_cancelled(cfg, jid, ev):
                with db(cfg, True) as c:
                    self._record_event(c, jid, "cancelled", 0, None, "Cancelled")
                return

            with db(cfg, True) as c:
                self._record_event(
                    c,
                    jid,
                    "loading_model",
                    0,
                    None,
                    f"Loading GHOST 1.0 replacement model ({requested_device})",
                )
            load_info = self._swapper.load(requested_device)
            with db(cfg, True) as c:
                c.execute(
                    "UPDATE generation_jobs SET active_device=?, execution_provider=? WHERE id=?",
                    (load_info["device"], load_info["execution_provider"], jid),
                )

            if self._is_cancelled(cfg, jid, ev):
                with db(cfg, True) as c:
                    self._record_event(c, jid, "cancelled", 0, None, "Cancelled")
                return

            with db(cfg, True) as c:
                self._record_event(
                    c,
                    jid,
                    "preparing_reference",
                    0,
                    None,
                    f"Extracting identity for {len(assignments)} reference portrait(s)",
                )

            detector = YuNetDetector(models_dir=self.models_dir)
            identities = {}
            ref_extract_ms = 0.0
            with MediaPipeLandmarker(models_dir=self.models_dir, num_faces=4) as landmarker:
                for a in assignments:
                    if self._is_cancelled(cfg, jid, ev):
                        raise CancelledError("Cancelled during reference preparation")
                    ref_path = path_for(cfg, a["reference_id"], "reference")
                    if not ref_path.is_file():
                        raise FileNotFoundError("Reference portrait file is unavailable")
                    with Image.open(ref_path) as pil_img:
                        rgb = np.array(ImageOps.exif_transpose(pil_img).convert("RGB"))
                    ref_bgr = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
                    face_idx = reference_face_indices.get(a["track_id"])
                    ident = self._swapper.extract_reference_identity(
                        ref_bgr,
                        detector,
                        landmarker,
                        face_index=face_idx,
                        require_explicit_selection=True,
                    )
                    identities[a["track_id"]] = ident
                    ref_extract_ms += ident.extract_ms

                last_emit = time.monotonic()

                def on_progress(stage: str, done: int, total: int, msg: str) -> None:
                    nonlocal last_emit
                    now_m = time.monotonic()
                    if (
                        stage not in ("replacing_faces", "blending")
                        or done <= 1
                        or (now_m - last_emit) >= 0.35
                    ):
                        elapsed = (time.perf_counter() - t0) * 1000.0
                        cur_fps = (
                            round(done / max(0.01, elapsed / 1000.0), 2) if done > 0 else None
                        )
                        eta = (
                            round(max(0.0, (total - done) / cur_fps), 1)
                            if (cur_fps and cur_fps > 0.05 and total and total >= done)
                            else None
                        )
                        with db(cfg, True) as c_prog:
                            c_prog.execute(
                                "UPDATE generation_jobs SET active_device=?,execution_provider=? WHERE id=?",
                                (
                                    self._swapper.active_device,
                                    self._swapper.active_provider,
                                    jid,
                                ),
                            )
                            self._record_event(
                                c_prog,
                                jid,
                                stage,
                                done,
                                total,
                                msg,
                                elapsed_ms=round(elapsed, 2),
                                fps=cur_fps,
                                eta_seconds=eta,
                            )
                        last_emit = now_m

                # Job cancellation sets ev synchronously. Poll persistent state less often
                # for deletion/cleanup by another request, including during audio muxing.
                next_check = 0.0

                def cancelled():
                    nonlocal next_check
                    if ev.is_set():
                        return True
                    now_m = time.monotonic()
                    if now_m < next_check:
                        return False
                    next_check = now_m + 0.25
                    return self._is_cancelled(cfg, jid, ev)

                stats = render_video_replacement(
                    video_path=video_path,
                    output_path=out_path,
                    identities=identities,
                    track_hints=track_hints,
                    swapper=self._swapper,
                    detector=detector,
                    landmarker=landmarker,
                    settings=settings,
                    start_sec=start_sec,
                    end_sec=end_sec,
                    preserve_audio=preserve_audio,
                    should_cancel=cancelled,
                    on_progress=on_progress,
                )

            elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            avg_fps = round(stats.frames_processed / max(0.001, elapsed_ms / 1000.0), 2)
            benchmark = {
                "model": "ghost_1_256",
                "load_ms": load_info["load_ms"],
                "reference_extract_ms": round(ref_extract_ms, 2),
                "device": stats.device,
                "execution_provider": stats.execution_provider,
                "fallback_reason": stats.fallback_reason,
                "timing_ms": stats.timing_ms,
                "elapsed_ms": elapsed_ms,
                "fps": avg_fps,
                "frames_processed": stats.frames_processed,
                "replaced_frames": stats.replaced_frames,
                "skipped_frames": stats.skipped_frames,
                "restoration_rejected":stats.restoration_rejected,
                "uncertain_frames": stats.uncertain_frames,
                "scene_cuts": stats.scene_cuts,
                "output_resolution": [stats.output_width, stats.output_height],
                "output_duration": stats.output_duration,
                "output_size_bytes": stats.output_size_bytes,
                "peak_rss_bytes": stats.peak_rss_bytes,
                "peak_gpu_used_mib": stats.peak_gpu_used_mib,
            }

            with db(cfg, True) as c:
                row = c.execute(
                    "SELECT cancel_requested_at FROM generation_jobs WHERE id=?", (jid,)
                ).fetchone()
                if not row or row["cancel_requested_at"]:
                    out_path.unlink(missing_ok=True)
                    if row:
                        self._record_event(
                            c,
                            jid,
                            "cancelled",
                            stats.frames_processed,
                            stats.frames_total,
                            "Cancelled before publishing output",
                        )
                    return

                c.execute(
                    """UPDATE generation_jobs
                       SET active_device=?, execution_provider=?,
                           replaced_frames=?, skipped_frames=?, uncertain_frames=?,
                           audio_preserved=?, audio_note=?,
                           output_media_id=?, output_rel=?, benchmark=?
                       WHERE id=?""",
                    (
                        stats.device,
                        stats.execution_provider,
                        stats.replaced_frames,
                        stats.skipped_frames,
                        stats.uncertain_frames,
                        1 if stats.audio_preserved else 0,
                        stats.audio_note,
                        jid,
                        f"{jid}.mp4",
                        json.dumps(benchmark),
                        jid,
                    ),
                )
                self._record_event(
                    c,
                    jid,
                    "completed",
                    stats.frames_total,
                    stats.frames_total,
                    f"Generated preview video ({stats.replaced_frames}/{stats.frames_processed} frames replaced)",
                    elapsed_ms=elapsed_ms,
                    fps=avg_fps,
                    eta_seconds=0.0,
                )
        except CancelledError:
            out_path.unlink(missing_ok=True)
            with db(cfg, True) as c:
                row = c.execute(
                    "SELECT frames_done, frames_total FROM generation_jobs WHERE id=?", (jid,)
                ).fetchone()
                if row:
                    self._record_event(
                        c,
                        jid,
                        "cancelled",
                        row["frames_done"],
                        row["frames_total"],
                        "Generation cancelled by user",
                        elapsed_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                    )
        except SwapperError as exc:
            out_path.unlink(missing_ok=True)
            self._mark_failed(cfg, jid, exc.code, exc.message, t0)
        except Exception as exc:
            out_path.unlink(missing_ok=True)
            logger.error(
                json.dumps(
                    {
                        "event": "generation_failed",
                        "job_id": jid,
                        "exception": type(exc).__name__,
                    }
                )
            )
            self._mark_failed(
                cfg,
                jid,
                type(exc).__name__.lower(),
                str(exc)[:240]
                if isinstance(exc, ValueError)
                else "Render failed. Check the input and retry on CPU.",
                t0,
            )
        finally:
            with self._lock:
                self._cancel_events.pop(jid, None)
                self._futures.pop(jid, None)

    def _mark_failed(self, cfg, jid: str, code: str, message: str, t0: float) -> None:
        try:
            with db(cfg, True) as c:
                row = c.execute(
                    "SELECT frames_done, frames_total FROM generation_jobs WHERE id=?", (jid,)
                ).fetchone()
                if row:
                    c.execute(
                        "UPDATE generation_jobs SET error_code=?, error_message=? WHERE id=?",
                        (code, message, jid),
                    )
                    self._record_event(
                        c,
                        jid,
                        "failed",
                        row["frames_done"],
                        row["frames_total"],
                        message,
                        elapsed_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                    )
        except Exception:
            pass

    def get_job(self, cfg, owner: str, job_id: str) -> dict:
        with db(cfg) as c:
            row = c.execute(
                "SELECT * FROM generation_jobs WHERE id=? AND owner=?", (job_id, owner)
            ).fetchone()
            if not row:
                raise HTTPException(404, "Generation job not found")
            data = dict(row)
            data.pop("owner")
            data.pop("output_rel", None)
            data["assignments"] = json.loads(data.pop("assignments_json"))
            data["settings"] = json.loads(data.pop("settings_json"))
            data["preserve_audio"] = bool(data["preserve_audio"])
            data["audio_preserved"] = (
                None if data["audio_preserved"] is None else bool(data["audio_preserved"])
            )
            data["benchmark"] = json.loads(data["benchmark"]) if data["benchmark"] else None
            total = data["frames_total"]
            done = data["frames_done"]
            if data["state"] == "completed":
                data["progress"] = 1.0
            elif data["state"] in ("loading_model", "preparing_reference"):
                data["progress"] = 0.05 if data["state"] == "loading_model" else 0.10
            elif total and total > 0:
                data["progress"] = round(min(0.98, 0.12 + 0.86 * (done / float(total))), 4)
            else:
                data["progress"] = 0.0
            data["output_url"] = (
                f"/jobs/{job_id}/output"
                if data["state"] == "completed" and data["output_media_id"]
                else None
            )
            return data

    def get_events(self, cfg, owner: str, job_id: str, after: int = 0) -> dict:
        with db(cfg) as c:
            job = c.execute(
                "SELECT state, frames_done, frames_total FROM generation_jobs WHERE id=? AND owner=?",
                (job_id, owner),
            ).fetchone()
            if not job:
                raise HTTPException(404, "Generation job not found")
            rows = c.execute(
                """SELECT sequence, state, frames_done, frames_total, message, created_at
                   FROM generation_events WHERE job_id=? AND sequence>? ORDER BY sequence""",
                (job_id, after),
            ).fetchall()
            return {
                "job_id": job_id,
                "state": job["state"],
                "frames_done": job["frames_done"],
                "frames_total": job["frames_total"],
                "events": [dict(r) for r in rows],
            }

    def cancel(self, cfg, owner: str, job_id: str) -> dict:
        with db(cfg, True) as c:
            row = c.execute(
                "SELECT * FROM generation_jobs WHERE id=? AND owner=?", (job_id, owner)
            ).fetchone()
            if not row:
                raise HTTPException(404, "Generation job not found")
            if row["state"] not in TERMINAL_GENERATION_STATES:
                ts = now()
                c.execute(
                    "UPDATE generation_jobs SET cancel_requested_at=?, updated_at=? WHERE id=? AND cancel_requested_at IS NULL",
                    (ts, ts, job_id),
                )
                with self._lock:
                    ev = self._cancel_events.get(job_id)
                    if ev:
                        ev.set()
                    active_future = self._futures.get(job_id)
                if active_future is None and row["state"] == "queued":
                    self._record_event(
                        c,
                        job_id,
                        "cancelled",
                        row["frames_done"],
                        row["frames_total"],
                        "Generation cancelled",
                    )
        return self.get_job(cfg, owner, job_id)

    def shutdown(self) -> None:
        with self._lock:
            for ev in self._cancel_events.values():
                ev.set()
        self._executor.shutdown(wait=True, cancel_futures=True)
        self._swapper.unload()
