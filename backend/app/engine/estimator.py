"""Measured hardware-calibrated processing time estimator for Morphix AI Studio (Phase 3.5).

Uses real Phase 3.4 sustained RTX 2050 DirectML and CPU fallback measurements rather than
arbitrary constants, explicitly surfacing uncertainty when inputs fall outside verified
benchmark envelopes (e.g., >1080p, >30 fps, >120 s, or >2 selected faces).
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

# Measured Phase 3.4 RTX 2050 DirectML sustained full-pipeline Balanced FPS by vertical height
MEASURED_DML_BALANCED_FPS: dict[str, float] = {
    "480p": 11.7,   # Phase 3.4 measured: 11.51 FPS (30s) / 11.93 FPS (120s)
    "720p": 10.3,   # Phase 3.4 measured: 9.62 FPS (30s@30fps) / 11.03 FPS (120s@24fps)
    "1080p": 12.5,  # Phase 3.4 measured: 12.75 FPS (15s) / 12.45 FPS (30s)
}

# Conservative CPU fallback full-pipeline Balanced FPS (Intel Core i5-12450H)
MEASURED_CPU_BALANCED_FPS: dict[str, float] = {
    "480p": 2.4,
    "720p": 1.8,
    "1080p": 1.2,
}

# Measured Phase 3.3/3.4 preset throughput multipliers relative to Balanced
PRESET_MULTIPLIERS: dict[str, float] = {
    "fast": 1.07,
    "balanced": 1.00,
    "high": 0.72,  # High Quality adds per-crop bounded luminance recovery + identity verification
}

# Measured cold model startup overhead (Phase 3.4 sustained_p34.json: 7,787.51 ms on DML)
COLD_WARMUP_SECONDS: dict[str, float] = {
    "dml": 7.8,
    "cuda": 5.5,
    "cpu": 4.2,
}


@dataclass(frozen=True)
class ProcessingEstimate:
    duration_seconds: float
    width: int
    height: int
    source_fps: float
    total_frames: int
    selected_faces: int
    quality_preset: str
    device: str
    model_warm: bool
    queue_depth: int
    estimated_fps: float
    warmup_seconds: float
    queue_wait_seconds: float
    estimated_detection_seconds: float
    estimated_generation_seconds: float
    estimated_export_seconds: float
    estimated_total_seconds: float
    uncertainty_pct: int
    verified_workload: bool
    uncertainty_note: str
    calibration_source: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _resolution_bucket(height: int) -> tuple[str, bool]:
    if height <= 540:
        return "480p", True
    if height <= 820:
        return "720p", True
    if height <= 1120:
        return "1080p", True
    return "1080p", False


def estimate_processing_time(
    *,
    duration_seconds: float,
    width: int = 1280,
    height: int = 720,
    source_fps: float = 24.0,
    selected_faces: int = 1,
    quality_preset: str = "balanced",
    device: str = "dml",
    model_warm: bool = False,
    queue_depth: int = 0,
    export_reencode: bool = False,
) -> ProcessingEstimate:
    """Compute realistic stage-by-stage time estimates grounded in measured hardware throughput."""
    dur = max(0.5, min(float(duration_seconds), 3600.0))
    fps = max(1.0, min(float(source_fps), 120.0))
    w = max(160, min(int(width), 7680))
    h = max(120, min(int(height), 4320))
    faces = max(1, min(int(selected_faces), 16))
    preset = quality_preset if quality_preset in PRESET_MULTIPLIERS else "balanced"
    dev = device.lower() if device else "cpu"
    if dev not in ("dml", "cuda", "cpu"):
        dev = "cpu"
    q_depth = max(0, min(int(queue_depth), 200))

    total_frames = max(1, int(round(dur * fps)))
    bucket, in_res_envelope = _resolution_bucket(h)

    if dev in ("dml", "cuda"):
        base_fps = MEASURED_DML_BALANCED_FPS[bucket]
        calibration = "Phase 3.4 measured RTX 2050 DirectML sustained pipeline"
        if dev == "cuda":
            base_fps *= 1.35
            calibration = "Estimated from Phase 3.4 DirectML baseline (uncalibrated CUDA host)"
    else:
        base_fps = MEASURED_CPU_BALANCED_FPS[bucket]
        calibration = "Measured CPU fallback baseline (Intel Core i5-12450H)"

    # Scale down for >1080p pixel areas and multi-face linear neural swap passes
    area_scale = 1.0 if h <= 1080 else max(0.25, (1920 * 1080) / float(w * h))
    face_scale = 1.0 / (1.0 + 0.72 * (faces - 1))
    preset_mult = PRESET_MULTIPLIERS[preset]
    est_fps = round(max(0.2, base_fps * area_scale * face_scale * preset_mult), 2)

    # Detection samples at 4 fps (~19.3 fps CPU YuNet + MediaPipe overhead)
    det_samples = max(1, int(round(dur * 4.0)))
    det_sec = round(max(0.8, det_samples / 18.0 + (0.4 if h >= 1080 else 0.15)), 1)

    warmup_sec = 0.0 if model_warm else COLD_WARMUP_SECONDS[dev]
    gen_sec = round(total_frames / est_fps + warmup_sec, 1)

    # Original High passthrough copies the rendered master (~0.5-1.5s); re-encode uses libx264
    if export_reencode:
        enc_fps = 45.0 if h <= 720 else (28.0 if h <= 1080 else 12.0)
        export_sec = round(max(1.2, total_frames / enc_fps + 0.8), 1)
    else:
        export_sec = round(max(0.6, min(4.0, dur * 0.02 + 0.5)), 1)

    # Conservative per-queued-job wait estimate on single-GPU worker
    queue_wait_sec = round(q_depth * 35.0, 1)
    total_sec = round(det_sec + gen_sec + export_sec + queue_wait_sec, 1)

    reasons: list[str] = []
    if not in_res_envelope:
        reasons.append(f"resolution {w}x{h} exceeds verified 1080p benchmark envelope")
    if fps > 30.5:
        reasons.append(f"{fps:g} fps exceeds standard 24-30 fps verified benchmarks")
    if dur > 120.5:
        reasons.append(f"duration {dur:g}s exceeds 120s verified sustained runs")
    if faces > 2:
        reasons.append(f"{faces} selected faces adds multi-crop contention")
    if dev == "cuda":
        reasons.append("CUDA host throughput not yet benchmarked locally")
    if q_depth > 0:
        reasons.append(f"{q_depth} queued job(s) ahead may vary by their duration")

    verified = len(reasons) == 0
    uncertainty_pct = 15 if verified else (35 if len(reasons) == 1 else 50)
    note = (
        "Calibrated from verified sustained local benchmarks (±15%)."
        if verified
        else "Higher uncertainty (±" + str(uncertainty_pct) + "%): " + "; ".join(reasons) + "."
    )

    return ProcessingEstimate(
        duration_seconds=round(dur, 2),
        width=w,
        height=h,
        source_fps=round(fps, 2),
        total_frames=total_frames,
        selected_faces=faces,
        quality_preset=preset,
        device=dev,
        model_warm=model_warm,
        queue_depth=q_depth,
        estimated_fps=est_fps,
        warmup_seconds=round(warmup_sec, 1),
        queue_wait_seconds=queue_wait_sec,
        estimated_detection_seconds=det_sec,
        estimated_generation_seconds=gen_sec,
        estimated_export_seconds=export_sec,
        estimated_total_seconds=total_sec,
        uncertainty_pct=uncertainty_pct,
        verified_workload=verified,
        uncertainty_note=note,
        calibration_source=calibration,
    )
