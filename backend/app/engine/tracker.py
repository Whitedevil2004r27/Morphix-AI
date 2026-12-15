"""Multi-face tracker with persistent track IDs, scene-cut guards, and uncertainty reporting."""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Protocol

import cv2
import numpy as np

from .detector import DetectedFace, encode_face_thumbnail


class Tracker(Protocol):
    def update(
        self,
        frame_bgr: np.ndarray,
        detections: list[DetectedFace],
        *,
        frame_index: int,
        timestamp: float,
    ) -> dict: ...


def _bbox_iou(
    a: tuple[float, float, float, float], b: tuple[float, float, float, float]
) -> float:
    ax1, ay1, aw, ah = a
    bx1, by1, bw, bh = b
    ix1, iy1 = max(ax1, bx1), max(ay1, by1)
    ix2, iy2 = min(ax1 + aw, bx1 + bw), min(ay1 + ah, by1 + bh)
    inter = max(0.0, ix2 - ix1) * max(0.0, iy2 - iy1)
    if inter <= 0.0:
        return 0.0
    union = aw * ah + bw * bh - inter
    return inter / max(1e-6, union)


def _cosine_distance(a: np.ndarray | None, b: np.ndarray | None) -> float:
    if a is None or b is None:
        return 0.5
    dot = float(np.dot(a, b))
    return max(0.0, min(1.0, 1.0 - dot))


def _frame_histogram(frame_bgr: np.ndarray) -> np.ndarray:
    small = cv2.resize(frame_bgr, (96, 54), interpolation=cv2.INTER_AREA)
    hsv = cv2.cvtColor(small, cv2.COLOR_BGR2HSV)
    hist = cv2.calcHist([hsv], [0, 1], None, [16, 4], [0, 180, 0, 256]).flatten()
    total = float(hist.sum())
    if total > 0:
        hist /= total
    return hist.astype(np.float32)


def _solve_assignment(
    cost: np.ndarray, threshold: float
) -> list[tuple[int, int, float, bool]]:
    """Optimal minimum-cost bipartite matching for small track/detection matrices (<=32)."""
    n_rows, n_cols = cost.shape
    if n_rows == 0 or n_cols == 0:
        return []

    # Hungarian algorithm (Jonker-Volgenant / Kuhn-Munkres) in pure NumPy
    dim = max(n_rows, n_cols)
    pad = np.full((dim, dim), threshold + 1.0, dtype=np.float64)
    pad[:n_rows, :n_cols] = np.minimum(cost, threshold + 1.0)

    u = np.zeros(dim + 1, dtype=np.float64)
    v = np.zeros(dim + 1, dtype=np.float64)
    p = np.zeros(dim + 1, dtype=np.int64)
    way = np.zeros(dim + 1, dtype=np.int64)

    for i in range(1, dim + 1):
        p[0] = i
        j0 = 0
        minv = np.full(dim + 1, float("inf"), dtype=np.float64)
        used = np.zeros(dim + 1, dtype=bool)
        while True:
            used[j0] = True
            i0 = p[j0]
            delta = float("inf")
            j1 = 0
            for j in range(1, dim + 1):
                if not used[j]:
                    cur = pad[i0 - 1, j - 1] - u[i0] - v[j]
                    if cur < minv[j]:
                        minv[j] = cur
                        way[j] = j0
                    if minv[j] < delta:
                        delta = minv[j]
                        j1 = j
            for j in range(dim + 1):
                if used[j]:
                    u[p[j]] += delta
                    v[j] -= delta
                else:
                    minv[j] -= delta
            j0 = j1
            if p[j0] == 0:
                break
        while True:
            j1 = way[j0]
            p[j0] = p[j1]
            j0 = j1
            if j0 == 0:
                break

    matches: list[tuple[int, int, float, bool]] = []
    for j in range(1, dim + 1):
        r = int(p[j] - 1)
        c = j - 1
        if r < n_rows and c < n_cols:
            val = float(cost[r, c])
            if val <= threshold:
                # Check ambiguity: is another candidate close in cost?
                ambiguous = False
                if n_cols > 1:
                    row_other = [float(cost[r, k]) for k in range(n_cols) if k != c]
                    if row_other and min(row_other) - val < 0.10:
                        ambiguous = True
                if n_rows > 1 and not ambiguous:
                    col_other = [float(cost[k, c]) for k in range(n_rows) if k != r]
                    if col_other and min(col_other) - val < 0.10:
                        ambiguous = True
                matches.append((r, c, val, ambiguous))
    return matches


@dataclass
class TrackFrameRecord:
    frame_index: int
    timestamp: float
    bbox: tuple[float, float, float, float]
    bbox_norm: tuple[float, float, float, float]
    keypoints_norm: dict[str, tuple[float, float]]
    confidence: float
    uncertain: bool
    flags: list[str]

    def to_dict(self) -> dict:
        return {
            "frame_index": self.frame_index,
            "timestamp": round(self.timestamp, 4),
            "bbox": [round(v, 2) for v in self.bbox],
            "bbox_norm": [round(v, 5) for v in self.bbox_norm],
            "keypoints_norm": {
                k: [round(v[0], 5), round(v[1], 5)] for k, v in self.keypoints_norm.items()
            },
            "confidence": round(self.confidence, 4),
            "uncertain": self.uncertain,
            "flags": list(self.flags),
        }


def _extract_padded_crop(
    frame_bgr: np.ndarray, bbox: tuple[float, float, float, float]
) -> tuple[np.ndarray, tuple[int, int, int, int]]:
    img_h, img_w = frame_bgr.shape[:2]
    x, y, w, h = bbox
    pad_x, pad_y = w * 0.45, h * 0.45
    x1 = max(0, int(math.floor(x - pad_x)))
    y1 = max(0, int(math.floor(y - pad_y)))
    x2 = min(img_w, int(math.ceil(x + w + pad_x)))
    y2 = min(img_h, int(math.ceil(y + h + pad_y)))
    crop = frame_bgr[y1:y2, x1:x2]
    scale = min(1, 512 / max(crop.shape[:2]))
    if scale < 1:
        crop = cv2.resize(crop, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
        return crop, (x1 * scale, y1 * scale, img_w * scale, img_h * scale)
    return crop.copy(), (x1, y1, img_w, img_h)


@dataclass
class _TrackState:
    track_id: str
    last_bbox: tuple[float, float, float, float]
    velocity: tuple[float, float, float, float] = (0.0, 0.0, 0.0, 0.0)
    appearance: np.ndarray | None = None
    last_frame_index: int = 0
    last_timestamp: float = 0.0
    missed: int = 0
    hits: int = 0
    reacquisitions: int = 0
    ambiguous_frames: int = 0
    low_conf_frames: int = 0
    confidence_sum: float = 0.0
    best_score: float = -1.0
    best_frame_index: int = 0
    best_timestamp: float = 0.0
    best_bbox: tuple[float, float, float, float] = (0.0, 0.0, 0.0, 0.0)
    best_bbox_norm: tuple[float, float, float, float] = (0.0, 0.0, 0.0, 0.0)
    best_thumb_jpeg: bytes | None = None
    best_crop_bgr: np.ndarray | None = None
    best_crop_meta: tuple[int, int, int, int] | None = None
    best_face: DetectedFace | None = None
    frames: list[TrackFrameRecord] = field(default_factory=list)

    def predict_bbox(self, steps: int = 1) -> tuple[float, float, float, float]:
        damp = 0.7 ** max(0, steps - 1)
        x, y, w, h = self.last_bbox
        vx, vy, vw, vh = self.velocity
        return (
            x + vx * steps * damp,
            y + vy * steps * damp,
            max(16.0, w + vw * steps * damp * 0.5),
            max(16.0, h + vh * steps * damp * 0.5),
        )


class FaceTracker:
    """Multi-face tracker with persistent IDs, re-acquisition, and uncertainty tracking."""

    def __init__(
        self,
        *,
        max_missed_frames: int = 18,
        match_threshold: float = 0.62,
        scene_cut_threshold: float = 0.55,
        min_confirm_hits: int = 2,
    ):
        self.max_missed_frames = max_missed_frames
        self.match_threshold = match_threshold
        self.scene_cut_threshold = scene_cut_threshold
        self.min_confirm_hits = min_confirm_hits
        self._next_id = 1
        self.observations = 0
        self._tracks: list[_TrackState] = []
        self._prev_hist: np.ndarray | None = None
        self.scene_cuts: list[dict] = []
        self.total_frames = 0

    def _quality_score(self, face: DetectedFace, img_w: int, img_h: int) -> float:
        x, y, w, h = face.bbox
        size_factor = min(1.0, min(w, h) / 180.0)
        sharp_factor = min(1.0, face.sharpness / 120.0)
        cx = (x + w * 0.5) / max(1.0, float(img_w))
        cy = (y + h * 0.5) / max(1.0, float(img_h))
        center_bonus = max(0.7, 1.0 - 0.35 * math.hypot(cx - 0.5, cy - 0.5))
        left, right, nose = (face.keypoints[k] for k in ("left_eye", "right_eye", "nose_tip"))
        eye_span = max(1.0, math.dist(left, right))
        deviation = abs(nose[0] - (left[0] + right[0]) / 2) / eye_span
        center_bonus *= 1 - min(
            0.35, 0.3 * deviation + 0.2 * abs(left[1] - right[1]) / eye_span
        )
        return (
            face.confidence * (0.45 + 0.30 * size_factor + 0.25 * sharp_factor) * center_bonus
        )

    def _create_track(
        self,
        frame_bgr: np.ndarray,
        face: DetectedFace,
        frame_index: int,
        timestamp: float,
        flags: list[str],
    ) -> _TrackState:
        tid = f"track-{self._next_id}"
        self._next_id += 1
        img_h, img_w = frame_bgr.shape[:2]
        qscore = self._quality_score(face, img_w, img_h)
        uncertain = bool(set(flags) & {"low_confidence", "ambiguous_match", "scene_cut"})
        rec = TrackFrameRecord(
            frame_index=frame_index,
            timestamp=timestamp,
            bbox=face.bbox,
            bbox_norm=face.bbox_norm,
            keypoints_norm=face.keypoints_norm,
            confidence=face.confidence,
            uncertain=uncertain,
            flags=list(flags),
        )
        crop_bgr, crop_meta = _extract_padded_crop(frame_bgr, face.bbox)
        st = _TrackState(
            track_id=tid,
            last_bbox=face.bbox,
            appearance=face.appearance.copy() if face.appearance is not None else None,
            last_frame_index=frame_index,
            last_timestamp=timestamp,
            missed=0,
            hits=1,
            low_conf_frames=1 if "low_confidence" in flags else 0,
            confidence_sum=face.confidence,
            best_score=qscore,
            best_frame_index=frame_index,
            best_timestamp=timestamp,
            best_bbox=face.bbox,
            best_bbox_norm=face.bbox_norm,
            best_thumb_jpeg=encode_face_thumbnail(frame_bgr, face.bbox),
            best_crop_bgr=crop_bgr,
            best_crop_meta=crop_meta,
            best_face=face,
            frames=[rec],
        )
        self._tracks.append(st)
        return st

    def update(
        self,
        frame_bgr: np.ndarray,
        detections: list[DetectedFace],
        *,
        frame_index: int,
        timestamp: float,
    ) -> dict:
        self.total_frames += 1
        self.observations += len(detections)
        if (
            len(detections) > 32
            or self.observations > 20000
            or self.total_frames > 30000
            or len(self._tracks) > 96
        ):
            raise ValueError("Analysis capacity reached. Trim the clip or lower sampling.")
        img_h, img_w = frame_bgr.shape[:2]
        diag = math.hypot(img_w, img_h)

        # Scene-cut check
        hist = _frame_histogram(frame_bgr)
        scene_cut = False
        if self._prev_hist is not None:
            hist_diff = 0.5 * float(np.abs(hist - self._prev_hist).sum())
            if hist_diff >= self.scene_cut_threshold:
                scene_cut = True
                self.scene_cuts.append(
                    {
                        "frame_index": frame_index,
                        "timestamp": round(timestamp, 4),
                        "score": round(hist_diff, 3),
                    }
                )
        self._prev_hist = hist

        active = [t for t in self._tracks if t.missed <= self.max_missed_frames]
        if scene_cut:
            for t in active:
                t.velocity = (0.0, 0.0, 0.0, 0.0)

        matched_tracks: set[int] = set()
        matched_dets: set[int] = set()
        frame_outputs: list[dict] = []

        if active and detections:
            cost = np.full((len(active), len(detections)), 2.0, dtype=np.float64)
            for ti, trk in enumerate(active):
                steps = max(1, frame_index - trk.last_frame_index)
                pred = trk.predict_bbox(steps) if not scene_cut else trk.last_bbox
                px, py, pw, ph = pred
                pcx, pcy = px + pw * 0.5, py + ph * 0.5
                for di, det in enumerate(detections):
                    dx, dy, dw, dh = det.bbox
                    dcx, dcy = dx + dw * 0.5, dy + dh * 0.5
                    iou = _bbox_iou(pred, det.bbox)
                    dist = math.hypot(dcx - pcx, dcy - pcy) / max(1.0, diag)
                    # Normalize spatial movement relative to face size as well
                    rel_dist = math.hypot(dcx - pcx, dcy - pcy) / max(32.0, math.hypot(pw, ph))
                    scale_diff = abs(math.log(max(1.0, dw * dh) / max(1.0, pw * ph)))
                    app_dist = _cosine_distance(trk.appearance, det.appearance)

                    if scene_cut:
                        # Across a scene cut, require strong appearance similarity to keep same ID
                        c_val = 0.85 * app_dist + 0.15 * min(1.0, scale_diff)
                        if app_dist > 0.32:
                            c_val = 2.0
                    elif trk.missed > 0:
                        # Re-acquiring after occlusion: lean heavily on appearance + reasonable scale
                        spatial = min(1.0, 0.55 * dist * 3.0 + 0.45 * min(1.0, scale_diff))
                        c_val = 0.68 * app_dist + 0.32 * spatial
                        if app_dist > 0.48:
                            c_val = 2.0
                    else:
                        spatial = (
                            0.50 * (1.0 - iou)
                            + 0.35 * min(1.0, rel_dist / 1.4)
                            + 0.15 * min(1.0, scale_diff)
                        )
                        c_val = 0.60 * spatial + 0.40 * app_dist
                        if iou < 0.02 and rel_dist > 1.8:
                            c_val = 2.0
                    cost[ti, di] = c_val

            thresh = 0.36 if scene_cut else self.match_threshold
            for ti, di, _cval, ambiguous in _solve_assignment(cost, thresh):
                matched_tracks.add(ti)
                matched_dets.add(di)
                trk = active[ti]
                det = detections[di]
                flags: list[str] = []
                if det.confidence < 0.72:
                    flags.append("low_confidence")
                    trk.low_conf_frames += 1
                if trk.missed > 0:
                    flags.append("reacquired")
                    trk.reacquisitions += 1
                if ambiguous:
                    flags.append("ambiguous_match")
                    trk.ambiguous_frames += 1
                if scene_cut:
                    flags.append("scene_cut")

                # Update velocity & appearance smoothly
                dt_frames = max(1, frame_index - trk.last_frame_index)
                if not scene_cut and trk.missed == 0:
                    lx, ly, lw, lh = trk.last_bbox
                    dx, dy, dw, dh = det.bbox
                    alpha = 0.55
                    nvx = (dx - lx) / dt_frames
                    nvy = (dy - ly) / dt_frames
                    nvw = (dw - lw) / dt_frames
                    nvh = (dh - lh) / dt_frames
                    ovx, ovy, ovw, ovh = trk.velocity
                    trk.velocity = (
                        alpha * nvx + (1 - alpha) * ovx,
                        alpha * nvy + (1 - alpha) * ovy,
                        alpha * nvw + (1 - alpha) * ovw,
                        alpha * nvh + (1 - alpha) * ovh,
                    )
                else:
                    trk.velocity = (0.0, 0.0, 0.0, 0.0)

                if not ambiguous and det.appearance is not None:
                    if trk.appearance is None:
                        trk.appearance = det.appearance.copy()
                    else:
                        blended = 0.80 * trk.appearance + 0.20 * det.appearance
                        norm = float(np.linalg.norm(blended))
                        trk.appearance = blended / norm if norm > 1e-6 else blended

                trk.last_bbox = det.bbox
                trk.last_frame_index = frame_index
                trk.last_timestamp = timestamp
                trk.missed = 0
                trk.hits += 1
                trk.confidence_sum += det.confidence

                qscore = self._quality_score(det, img_w, img_h)
                if not ambiguous and qscore > trk.best_score:
                    trk.best_score = qscore
                    trk.best_frame_index = frame_index
                    trk.best_timestamp = timestamp
                    trk.best_bbox = det.bbox
                    trk.best_bbox_norm = det.bbox_norm
                    trk.best_thumb_jpeg = encode_face_thumbnail(frame_bgr, det.bbox)
                    trk.best_crop_bgr, trk.best_crop_meta = _extract_padded_crop(
                        frame_bgr, det.bbox
                    )
                    trk.best_face = det

                uncertain = bool(flags)
                rec = TrackFrameRecord(
                    frame_index=frame_index,
                    timestamp=timestamp,
                    bbox=det.bbox,
                    bbox_norm=det.bbox_norm,
                    keypoints_norm=det.keypoints_norm,
                    confidence=det.confidence,
                    uncertain=uncertain,
                    flags=flags,
                )
                trk.frames.append(rec)
                frame_outputs.append({"track_id": trk.track_id, **rec.to_dict()})

        # Age unmatched tracks
        for ti, trk in enumerate(active):
            if ti not in matched_tracks:
                trk.missed += 1

        # Spawn tracks for unmatched detections
        for di, det in enumerate(detections):
            if di in matched_dets:
                continue
            flags = []
            if det.confidence < 0.72:
                flags.append("low_confidence")
            if scene_cut:
                flags.append("scene_cut")
            trk = self._create_track(frame_bgr, det, frame_index, timestamp, flags)
            frame_outputs.append({"track_id": trk.track_id, **trk.frames[-1].to_dict()})

        return {
            "frame_index": frame_index,
            "timestamp": round(timestamp, 4),
            "scene_cut": scene_cut,
            "detections": frame_outputs,
        }

    def finalize(self, *, sample_interval_sec: float = 0.25) -> list[dict]:
        """Confirm persistent tracks, build timeline segments, and summarize uncertainty."""
        min_hits = self.min_confirm_hits if self.total_frames >= 6 else 1
        confirmed = [t for t in self._tracks if t.hits >= min_hits]
        # Order tracks stably: longest appearance / highest confidence first, then re-label nicely
        confirmed.sort(key=lambda t: (-t.hits, -t.confidence_sum, t.frames[0].frame_index))

        max_gap = max(sample_interval_sec * 2.5, 0.45)
        results: list[dict] = []
        for idx, trk in enumerate(confirmed, start=1):
            segments: list[dict] = []
            if trk.frames:
                seg_start = trk.frames[0]
                seg_prev = trk.frames[0]
                seg_confs = [seg_start.confidence]
                seg_uncertain = seg_start.uncertain
                seg_count = 1
                for rec in trk.frames[1:]:
                    if (rec.timestamp - seg_prev.timestamp) <= max_gap and (
                        rec.frame_index - seg_prev.frame_index
                    ) <= 3:
                        seg_prev = rec
                        seg_confs.append(rec.confidence)
                        seg_uncertain = seg_uncertain or rec.uncertain
                        seg_count += 1
                    else:
                        segments.append(
                            {
                                "start": round(seg_start.timestamp, 4),
                                "end": round(seg_prev.timestamp + sample_interval_sec, 4),
                                "frame_start": seg_start.frame_index,
                                "frame_end": seg_prev.frame_index,
                                "frame_count": seg_count,
                                "avg_confidence": round(sum(seg_confs) / len(seg_confs), 4),
                                "uncertain": seg_uncertain,
                            }
                        )
                        seg_start = rec
                        seg_prev = rec
                        seg_confs = [rec.confidence]
                        seg_uncertain = rec.uncertain
                        seg_count = 1
                segments.append(
                    {
                        "start": round(seg_start.timestamp, 4),
                        "end": round(seg_prev.timestamp + sample_interval_sec, 4),
                        "frame_start": seg_start.frame_index,
                        "frame_end": seg_prev.frame_index,
                        "frame_count": seg_count,
                        "avg_confidence": round(sum(seg_confs) / len(seg_confs), 4),
                        "uncertain": seg_uncertain,
                    }
                )

            avg_conf = trk.confidence_sum / max(1, trk.hits)
            uncertain_ratio = (
                trk.low_conf_frames + trk.ambiguous_frames + trk.reacquisitions
            ) / max(1.0, float(trk.hits))
            uncertainty_score = round(
                min(1.0, 0.55 * uncertain_ratio + 0.45 * (1.0 - avg_conf)), 3
            )

            quality_flags: list[str] = []
            if trk.reacquisitions > 0:
                quality_flags.append("occlusion_reacquired")
            if trk.ambiguous_frames > 0:
                quality_flags.append("ambiguous_overlap")
            if avg_conf < 0.75:
                quality_flags.append("low_average_confidence")
            if len(segments) > 1:
                quality_flags.append("intermittent_visibility")

            total_dur = round(sum(max(0.0, s["end"] - s["start"]) for s in segments), 3)
            results.append(
                {
                    "track_id": trk.track_id,
                    "label": f"Face {idx}",
                    "best_frame": trk.best_frame_index,
                    "best_time": round(trk.best_timestamp, 4),
                    "confidence": round(avg_conf, 4),
                    "uncertainty_score": uncertainty_score,
                    "appearance_count": trk.hits,
                    "total_duration": total_dur,
                    "bbox": [round(v, 2) for v in trk.best_bbox],
                    "bbox_norm": [round(v, 5) for v in trk.best_bbox_norm],
                    "segments": segments,
                    "quality_flags": quality_flags,
                    "reacquisitions": trk.reacquisitions,
                    "ambiguous_frames": trk.ambiguous_frames,
                    "best_face": trk.best_face,
                    "best_crop_bgr": trk.best_crop_bgr,
                    "best_crop_meta": trk.best_crop_meta,
                    "thumb_jpeg": trk.best_thumb_jpeg,
                    "frames": trk.frames,
                }
            )
        return results
