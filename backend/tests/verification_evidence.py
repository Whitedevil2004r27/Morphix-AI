"""Reusable redacted verification checkpoint writer and timing reconciliation helpers.

Designed for offline regressions, disposable HTTP verification, and future owner-approved
live Studio runs without modifying production authorization, CORS, or user storage.
"""

from __future__ import annotations

import json
import os
import re
import tempfile
import time
from collections.abc import Callable, Mapping
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

UNAVAILABLE = "unavailable"
HISTORICAL_LIVE_DRIFT_NOTE = "below 85 ms (Phase 3.11 live assertion passed; raw float unserialized)"

# Exact header contract from backend/app/main.py CORSMiddleware & src/api/client.js
WORKSPACE_HEADER = "X-Workspace-Key"
CSRF_HEADER = "X-CSRF-Token"
WORKSPACE_STORAGE_KEY = "morphix.workspace.v1"
CSRF_STORAGE_KEY = "morphix.csrf.v1"

_SENSITIVE_KEY_RE = re.compile(
    r"(?i)(workspace[_-]?key|x-workspace-key|x-csrf-token|csrf|authorization|cookie|"
    r"token|secret|password|embedding|model[_-]?(sha256|hash|digest)|raw[_-]?row|db[_-]?row|"
    r"media[_-]?bytes|image[_-]?bytes|video[_-]?bytes)"
)
_HEX64_RE = re.compile(r"^[a-fA-F0-9]{64}$")
_DATA_OR_BLOB_URI_RE = re.compile(r"^(?:data:|blob:)", re.IGNORECASE)


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()


def _is_within(child: Path, parent: Path) -> bool:
    try:
        child.resolve().relative_to(parent.resolve())
        return True
    except ValueError:
        return False


def redact_value(value: Any, *, key_hint: str = "") -> Any:
    """Recursively redact secrets, auth headers, cookies, embeddings, model hashes, and media."""
    if key_hint and _SENSITIVE_KEY_RE.search(key_hint):
        return "[REDACTED]"
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, (bytes, bytearray, memoryview)):
        return "[REDACTED_BINARY]"
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, str):
        if _DATA_OR_BLOB_URI_RE.match(value):
            return "[REDACTED_URI]"
        # Redact raw 64-hex strings when stored in header/auth/owner/model/hash contexts
        if _HEX64_RE.match(value) and re.search(
            r"(?i)(key|owner|auth|header|cookie|model|sha|hash|digest)", key_hint
        ):
            return "[REDACTED_HASH_OR_KEY]"
        return value
    if isinstance(value, Mapping):
        cleaned: dict[str, Any] = {}
        for k, v in value.items():
            ks = str(k)
            if _SENSITIVE_KEY_RE.search(ks):
                cleaned[ks] = "[REDACTED]"
            else:
                cleaned[ks] = redact_value(v, key_hint=ks)
        return cleaned
    if isinstance(value, (list, tuple)):
        return [redact_value(item, key_hint=key_hint) for item in value]
    return redact_value(str(value), key_hint=key_hint)


def safe_rate(count: int | float | None, duration_sec: float | None) -> float | str:
    """Compute count / duration_sec safely, returning UNAVAILABLE for zero or missing inputs."""
    if count is None or duration_sec is None:
        return UNAVAILABLE
    try:
        c = float(count)
        d = float(duration_sec)
    except (TypeError, ValueError):
        return UNAVAILABLE
    if c < 0 or d <= 0:
        return UNAVAILABLE
    return round(c / d, 2)


def reconcile_generation_timing(
    *,
    frames_processed: int | None,
    elapsed_ms: float | None,
    timing_ms: Mapping[str, Any] | None = None,
    windows: list[Mapping[str, Any]] | None = None,
    load_ms: float | None = None,
    reference_extract_ms: float | None = None,
    output_video_fps: float | None = None,
    export_elapsed_ms: float | None = None,
    export_encode_s: float | None = None,
    export_validate_s: float | None = None,
) -> dict[str, Any]:
    """Reconcile Morphix generation, render, window, output stream, and export timing metrics.

    Keeps output stream FPS, pre-flush video-loop window FPS (renderer.py sample_window),
    derived full-render FPS (timing_ms.total_ms), cold job wall FPS (job_service.py elapsed_ms),
    and export timing strictly separated. Never invents rates for zero or missing durations.
    """
    tmap = dict(timing_ms or {})
    win_list = list(windows or [])

    total_render_ms = tmap.get("total_ms")
    total_render_s = (
        float(total_render_ms) / 1000.0
        if isinstance(total_render_ms, (int, float)) and total_render_ms > 0
        else None
    )
    cold_wall_s = (
        float(elapsed_ms) / 1000.0
        if isinstance(elapsed_ms, (int, float)) and elapsed_ms > 0
        else None
    )
    export_wall_s = (
        float(export_elapsed_ms) / 1000.0
        if isinstance(export_elapsed_ms, (int, float)) and export_elapsed_ms > 0
        else None
    )

    reconciled_windows: list[dict[str, Any]] = []
    prev_end = 0
    for idx, win in enumerate(win_list):
        end_frame = win.get("end")
        win_fps = win.get("fps")
        win_frames = (
            int(end_frame) - prev_end
            if isinstance(end_frame, int) and end_frame >= prev_end
            else None
        )
        if isinstance(end_frame, int):
            prev_end = end_frame
        implied_sec = (
            round(win_frames / float(win_fps), 4)
            if (
                win_frames is not None
                and win_frames > 0
                and isinstance(win_fps, (int, float))
                and win_fps > 0
            )
            else UNAVAILABLE
        )
        ms_pf = win.get("ms_per_frame") if isinstance(win.get("ms_per_frame"), Mapping) else {}
        reconciled_windows.append(
            {
                "window_index": idx,
                "end_frame": end_frame if isinstance(end_frame, int) else UNAVAILABLE,
                "window_frames": win_frames if win_frames is not None else UNAVAILABLE,
                "reported_fps": (
                    round(float(win_fps), 2)
                    if isinstance(win_fps, (int, float)) and win_fps > 0
                    else UNAVAILABLE
                ),
                "implied_duration_s": implied_sec,
                "audio_ms_per_frame_in_window": ms_pf.get("audio_ms", UNAVAILABLE),
                "finalize_ms_per_frame_in_window": ms_pf.get("finalize_ms", UNAVAILABLE),
                "encode_ms_per_frame_in_window": ms_pf.get("encode_ms", UNAVAILABLE),
                "clock_scope": (
                    "renderer.py sample_window() before H.264 flush, AAC audio mux, "
                    "and output validation"
                ),
            }
        )

    # Compute H.264 flush overhead when single-window encode_ms/frame and total encode_ms exist
    h264_flush_ms: float | str = UNAVAILABLE
    if (
        len(reconciled_windows) == 1
        and isinstance(frames_processed, int)
        and frames_processed > 0
        and isinstance(reconciled_windows[0]["encode_ms_per_frame_in_window"], (int, float))
        and isinstance(tmap.get("encode_ms"), (int, float))
    ):
        pre_flush_encode = float(reconciled_windows[0]["encode_ms_per_frame_in_window"]) * frames_processed
        h264_flush_ms = round(max(0.0, float(tmap["encode_ms"]) - pre_flush_encode), 2)

    audio_ms = (
        round(float(tmap["audio_ms"]), 2)
        if isinstance(tmap.get("audio_ms"), (int, float))
        else UNAVAILABLE
    )
    finalize_ms = (
        round(float(tmap["finalize_ms"]), 2)
        if isinstance(tmap.get("finalize_ms"), (int, float))
        else UNAVAILABLE
    )

    post_window_delta_ms: float | str = UNAVAILABLE
    if (
        len(reconciled_windows) == 1
        and isinstance(reconciled_windows[0]["implied_duration_s"], float)
        and isinstance(total_render_ms, (int, float))
        and total_render_ms > 0
    ):
        post_window_delta_ms = round(
            float(total_render_ms) - reconciled_windows[0]["implied_duration_s"] * 1000.0, 2
        )

    return {
        "frames_processed": frames_processed if isinstance(frames_processed, int) else UNAVAILABLE,
        "output_stream_fps": (
            round(float(output_video_fps), 2)
            if isinstance(output_video_fps, (int, float)) and output_video_fps > 0
            else UNAVAILABLE
        ),
        "video_loop_windows": reconciled_windows,
        "full_render": {
            "total_ms": (
                round(float(total_render_ms), 2)
                if isinstance(total_render_ms, (int, float)) and total_render_ms > 0
                else UNAVAILABLE
            ),
            "derived_fps": safe_rate(frames_processed, total_render_s),
            "derived": True,
            "includes": [
                "video_loop_decode_detect_swap_blend_encode",
                "h264_flush",
                "aac_audio_mux",
                "mp4_validation_and_finalize",
            ],
            "post_window_breakdown_ms": {
                "total_post_window_delta_ms": post_window_delta_ms,
                "h264_flush_ms": h264_flush_ms,
                "audio_ms": audio_ms,
                "finalize_ms": finalize_ms,
            },
        },
        "cold_job_wall": {
            "elapsed_ms": (
                round(float(elapsed_ms), 2)
                if isinstance(elapsed_ms, (int, float)) and elapsed_ms > 0
                else UNAVAILABLE
            ),
            "reported_fps": safe_rate(frames_processed, cold_wall_s),
            "load_ms": (
                round(float(load_ms), 2)
                if isinstance(load_ms, (int, float)) and load_ms >= 0
                else UNAVAILABLE
            ),
            "reference_extract_ms": (
                round(float(reference_extract_ms), 2)
                if isinstance(reference_extract_ms, (int, float)) and reference_extract_ms >= 0
                else UNAVAILABLE
            ),
        },
        "export": {
            "elapsed_ms": (
                round(float(export_elapsed_ms), 2)
                if isinstance(export_elapsed_ms, (int, float)) and export_elapsed_ms > 0
                else UNAVAILABLE
            ),
            "encode_s": (
                round(float(export_encode_s), 3)
                if isinstance(export_encode_s, (int, float)) and export_encode_s >= 0
                else UNAVAILABLE
            ),
            "validate_s": (
                round(float(export_validate_s), 3)
                if isinstance(export_validate_s, (int, float)) and export_validate_s >= 0
                else UNAVAILABLE
            ),
            "derived_fps": safe_rate(frames_processed, export_wall_s),
            "derived": True,
        },
    }


def _atomic_write_json(path: Path, payload: Mapping[str, Any]) -> None:
    """Write JSON atomically via temp file + fsync + os.replace; clean temp on failure."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_name(f".{path.name}.{os.getpid()}.{time.time_ns()}.tmp")
    data = json.dumps(payload, indent=2, sort_keys=False)
    try:
        with tmp_path.open("w", encoding="utf-8") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_path, path)
    except BaseException:
        tmp_path.unlink(missing_ok=True)
        raise


class EvidenceCheckpointer:
    """Stage-by-stage atomic, redacted verification evidence writer outside Git."""

    def __init__(
        self,
        *,
        test_mode: str,
        build_info: Mapping[str, Any],
        base_dir: Path | None = None,
        repo_root: Path | None = None,
        run_prefix: str = "morphix-verify-",
    ) -> None:
        self.repo_root = (repo_root or Path(__file__).resolve().parents[2]).resolve()
        parent = (base_dir or Path(tempfile.gettempdir())).resolve()
        if _is_within(parent, self.repo_root):
            raise ValueError("Evidence run directory must be outside the Git repository.")
        parent.mkdir(parents=True, exist_ok=True)
        self.run_id = f"{datetime.now(UTC).strftime('%Y%m%d-%H%M%S')}-{uuid4().hex[:8]}"
        self.run_dir = Path(tempfile.mkdtemp(prefix=f"{run_prefix}{self.run_id}-", dir=str(parent)))
        self.checkpoint_path = self.run_dir / "checkpoint.json"
        self._started_mono = time.perf_counter()
        self._cleanup_callbacks: list[tuple[str, Callable[[], None]]] = []
        self._state: dict[str, Any] = {
            "schema_version": "phase312-evidence-v1",
            "run_id": self.run_id,
            "test_mode": test_mode,
            "build": redact_value(dict(build_info)),
            "status": "in_progress",
            "started_utc": _utc_now(),
            "updated_utc": _utc_now(),
            "finished_utc": None,
            "elapsed_ms": 0.0,
            "provider": UNAVAILABLE,
            "gpu": {
                "engine_peak_vram_mib": UNAVAILABLE,
                "external_nvidia_smi": {
                    "status": UNAVAILABLE,
                    "sample_count": 0,
                    "peak_mem_used_mib": UNAVAILABLE,
                    "peak_util_gpu_pct": UNAVAILABLE,
                },
            },
            "comparison": {
                "drift_samples_ms": [],
                "max_playing_drift_ms": UNAVAILABLE,
                "paused_before_drift_ms": UNAVAILABLE,
                "paused_after_drift_ms": UNAVAILABLE,
                "units": {"drift": "ms"},
                "historical_live_drift_note": HISTORICAL_LIVE_DRIFT_NOTE,
            },
            "stages": {},
            "cleanup_results": [],
            "failure": None,
        }
        self._flush()

    def register_cleanup(self, name: str, callback: Callable[[], None]) -> None:
        """Register a test-owned resource cleanup callback (closed in LIFO order)."""
        self._cleanup_callbacks.append((name, callback))

    def _flush(self) -> None:
        self._state["updated_utc"] = _utc_now()
        self._state["elapsed_ms"] = round((time.perf_counter() - self._started_mono) * 1000.0, 2)
        _atomic_write_json(self.checkpoint_path, redact_value(self._state))

    def set_provider(self, provider: str | None) -> None:
        self._state["provider"] = provider if provider else UNAVAILABLE
        self._flush()

    def record_gpu(
        self,
        *,
        engine_peak_vram_mib: int | float | None = None,
        external_samples: list[Mapping[str, Any]] | None = None,
        sampler_available: bool = True,
    ) -> None:
        """Record engine VRAM separately from external nvidia-smi samples."""
        if engine_peak_vram_mib is not None:
            self._state["gpu"]["engine_peak_vram_mib"] = int(engine_peak_vram_mib)
        if not sampler_available or external_samples is None:
            self._state["gpu"]["external_nvidia_smi"] = {
                "status": UNAVAILABLE,
                "sample_count": 0,
                "peak_mem_used_mib": UNAVAILABLE,
                "peak_util_gpu_pct": UNAVAILABLE,
            }
        else:
            valid = [s for s in external_samples if isinstance(s.get("mem_used_mib"), (int, float))]
            self._state["gpu"]["external_nvidia_smi"] = {
                "status": "measured" if valid else UNAVAILABLE,
                "sample_count": len(valid),
                "peak_mem_used_mib": (
                    max(int(s["mem_used_mib"]) for s in valid) if valid else UNAVAILABLE
                ),
                "peak_util_gpu_pct": (
                    max(int(s["util_gpu_pct"]) for s in valid if isinstance(s.get("util_gpu_pct"), (int, float)))
                    if any(isinstance(s.get("util_gpu_pct"), (int, float)) for s in valid)
                    else UNAVAILABLE
                ),
                "samples": [
                    {
                        "mem_used_mib": int(s["mem_used_mib"]),
                        "util_gpu_pct": (
                            int(s["util_gpu_pct"])
                            if isinstance(s.get("util_gpu_pct"), (int, float))
                            else UNAVAILABLE
                        ),
                    }
                    for s in valid
                ],
            }
        self._flush()

    def record_comparison(
        self,
        *,
        drift_samples_ms: list[float] | None = None,
        paused_before_drift_ms: float | None = None,
        paused_after_drift_ms: float | None = None,
        trim_offset_s: float | None = None,
        single_audible_track: bool | None = None,
        ab_toggle_playhead_s: list[float] | None = None,
    ) -> None:
        samples = [round(float(x), 3) for x in (drift_samples_ms or [])]
        self._state["comparison"] = {
            "trim_offset_s": trim_offset_s if trim_offset_s is not None else UNAVAILABLE,
            "drift_samples_ms": samples,
            "max_playing_drift_ms": max(samples) if samples else UNAVAILABLE,
            "paused_before_drift_ms": (
                round(float(paused_before_drift_ms), 3)
                if paused_before_drift_ms is not None
                else UNAVAILABLE
            ),
            "paused_after_drift_ms": (
                round(float(paused_after_drift_ms), 3)
                if paused_after_drift_ms is not None
                else UNAVAILABLE
            ),
            "single_audible_track": (
                bool(single_audible_track) if single_audible_track is not None else UNAVAILABLE
            ),
            "ab_toggle_playhead_s": (
                [round(float(x), 3) for x in ab_toggle_playhead_s]
                if ab_toggle_playhead_s is not None
                else UNAVAILABLE
            ),
            "units": {"drift": "ms", "trim_offset": "s", "playhead": "s"},
            "historical_live_drift_note": HISTORICAL_LIVE_DRIFT_NOTE,
        }
        self._flush()

    def checkpoint_stage(
        self,
        stage: str,
        *,
        status: str,
        elapsed_ms: float | None = None,
        counters: Mapping[str, Any] | None = None,
        units: Mapping[str, str] | None = None,
        details: Mapping[str, Any] | None = None,
    ) -> None:
        self._state["stages"][stage] = {
            "stage": stage,
            "status": status,
            "recorded_utc": _utc_now(),
            "elapsed_ms": (
                round(float(elapsed_ms), 2)
                if isinstance(elapsed_ms, (int, float)) and elapsed_ms >= 0
                else UNAVAILABLE
            ),
            "counters": redact_value(dict(counters or {})),
            "units": redact_value(dict(units or {})),
            "details": redact_value(dict(details or {})),
        }
        self._flush()

    def _run_cleanups(self) -> None:
        # Checkpoint right before running cleanup callbacks
        try:
            self._flush()
        except Exception:
            pass
        while self._cleanup_callbacks:
            name, cb = self._cleanup_callbacks.pop()
            try:
                cb()
                self._state["cleanup_results"].append({"resource": name, "status": "closed"})
            except Exception as exc:
                self._state["cleanup_results"].append(
                    {"resource": name, "status": "error", "error_type": type(exc).__name__}
                )

    def finalize_success(self) -> dict[str, Any]:
        self._run_cleanups()
        self._state["status"] = "passed"
        self._state["finished_utc"] = _utc_now()
        self._flush()
        return json.loads(self.checkpoint_path.read_text(encoding="utf-8"))

    def finalize_failure(self, stage: str, exc: BaseException) -> None:
        self._state["status"] = "failed"
        self._state["finished_utc"] = _utc_now()
        self._state["failure"] = {
            "stage": stage,
            "error_type": type(exc).__name__,
            "message": redact_value(str(exc)[:300]),
            "recorded_utc": _utc_now(),
        }
        if stage not in self._state["stages"] or self._state["stages"][stage]["status"] == "in_progress":
            self._state["stages"][stage] = {
                "stage": stage,
                "status": "failed",
                "recorded_utc": _utc_now(),
                "elapsed_ms": UNAVAILABLE,
                "counters": {},
                "units": {},
                "details": {"error_type": type(exc).__name__},
            }
        self._run_cleanups()
        try:
            self._flush()
        except Exception:
            # Never mask the original exception if finalization write fails
            pass

    @contextmanager
    def stage(self, name: str, *, units: Mapping[str, str] | None = None):
        """Context manager that times a stage, checkpoints on exit, and preserves prior data on failure."""
        t0 = time.perf_counter()
        bucket: dict[str, Any] = {"counters": {}, "details": {}}
        try:
            yield bucket
        except BaseException as exc:
            elapsed = (time.perf_counter() - t0) * 1000.0
            self._state["stages"][name] = {
                "stage": name,
                "status": "failed",
                "recorded_utc": _utc_now(),
                "elapsed_ms": round(elapsed, 2),
                "counters": redact_value(bucket.get("counters", {})),
                "units": redact_value(dict(units or {})),
                "details": redact_value(
                    {**bucket.get("details", {}), "error_type": type(exc).__name__}
                ),
            }
            self.finalize_failure(name, exc)
            raise
        else:
            elapsed = (time.perf_counter() - t0) * 1000.0
            self.checkpoint_stage(
                name,
                status="passed",
                elapsed_ms=elapsed,
                counters=bucket.get("counters"),
                units=units,
                details=bucket.get("details"),
            )
