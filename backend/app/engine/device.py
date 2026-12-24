"""Hardware capability inspection and verified ONNX Runtime GPU/CPU execution management."""

from __future__ import annotations

import platform
import shutil
import subprocess
from functools import lru_cache
from pathlib import Path

import av
import numpy as np
import onnxruntime as ort
import psutil

from .models import DEFAULT_MODELS_DIR, model_inventory, verify_model

SUPPORTED_TRANSFORM_FIELDS = [
    "replacement_model",
    "identity_strength",
    "expression_preservation",
    "facial_detail_enhancement",
    "skin_tone_blending",
    "motion_consistency",
    "edge_blending",
    "lighting_correction",
    "flicker_reduction",
    "face_restoration",
    "restoration_strength",
    "quality_preset",
    "occlusion_protection",
]

UNSUPPORTED_TRANSFORM_FIELDS = {
    "neural_restoration": "No verified neural restoration weights."
}


def cpu_name() -> str:
    if platform.system() == "Windows":
        import winreg

        try:
            with winreg.OpenKey(
                winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0"
            ) as key:
                return winreg.QueryValueEx(key, "ProcessorNameString")[0].strip()
        except OSError:
            pass
    return platform.processor() or platform.machine() or "Unknown"


def on_battery() -> bool | None:
    """Return only the power source, never battery level or hardware identifiers."""
    try:
        status = psutil.sensors_battery()
    except (AttributeError, OSError, NotImplementedError, psutil.Error):
        return None
    if status is None or status.power_plugged is None:
        return None
    return not status.power_plugged


def nvidia_telemetry() -> list[dict]:
    gpu: list[dict] = []
    tool = shutil.which("nvidia-smi")
    if not tool:
        return gpu
    try:
        output = subprocess.check_output(
            [
                tool,
                "--query-gpu=name,driver_version,memory.total,memory.free,memory.used,compute_cap,clocks.gr,utilization.gpu",
                "--format=csv,noheader,nounits",
            ],
            text=True,
            timeout=4,
            stderr=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        for line in output.splitlines():
            parts = [p.strip() for p in line.split(",")]
            if len(parts) >= 6:
                name, driver, total, free, used, compute = parts[:6]
                gpu.append(
                    dict(
                        name=name,
                        driver=driver,
                        total_mib=int(total),
                        free_mib=int(free),
                        used_mib=int(used),
                        compute=compute,
                        clock_mhz=int(parts[6])
                        if len(parts) > 6 and parts[6].isdigit()
                        else None,
                        utilization_pct=int(parts[7])
                        if len(parts) > 7 and parts[7].isdigit()
                        else None,
                    )
                )
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    return gpu


def available_onnx_providers() -> list[str]:
    try:
        return list(ort.get_available_providers())
    except Exception:
        return []


@lru_cache(maxsize=4)
def probe_onnx_gpu(models_dir: Path = DEFAULT_MODELS_DIR) -> dict:
    """Verify actual GPU model inference using the lightweight 21 MB converter model."""
    providers = available_onnx_providers()
    result = {
        "available_providers": providers,
        "gpu_inference_verified": False,
        "cuda_runtime_verified": False,
        "dml_runtime_verified": False,
        "verified_gpu_provider": None,
        "probe_error": None,
    }
    try:
        spec = verify_model("arcface_converter_ghost", models_dir)
    except Exception as exc:
        result["probe_error"] = f"probe_model_unavailable: {type(exc).__name__}"
        return result

    dummy = np.zeros((1, 512), dtype=np.float32)
    for ep, flag in (
        ("CUDAExecutionProvider", "cuda_runtime_verified"),
        ("DmlExecutionProvider", "dml_runtime_verified"),
    ):
        if ep not in providers:
            continue
        try:
            sess_opts = ort.SessionOptions()
            sess_opts.log_severity_level = 3
            sess_opts.enable_mem_pattern = False
            sess_opts.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
            sess_opts.add_session_config_entry("session.disable_cpu_ep_fallback", "1")
            sess = ort.InferenceSession(str(spec.path), sess_options=sess_opts, providers=[ep])
            sess.disable_fallback()
            active = sess.get_providers()
            if ep not in active:
                continue
            out = sess.run(["output"], {"input": dummy})[0]
            if out.shape == (1, 512) and bool(np.isfinite(out).all()):
                result[flag] = True
                result["gpu_inference_verified"] = True
                result["verified_gpu_provider"] = ep
                del sess
                return result
        except Exception as exc:
            result["probe_error"] = f"{ep}: {type(exc).__name__}"
    return result


def resolve_execution_device(
    requested: str = "auto", models_dir: Path = DEFAULT_MODELS_DIR
) -> tuple[str, list[str]]:
    """Return (device_label, onnxruntime_providers_list) with safe automatic CPU fallback."""
    req = (requested or "auto").lower()
    if req == "cpu":
        return "cpu", ["CPUExecutionProvider"]
    probe = probe_onnx_gpu(models_dir)
    if req == "cuda":
        if probe["cuda_runtime_verified"]:
            return "cuda", ["CUDAExecutionProvider", "CPUExecutionProvider"]
        return "cpu", ["CPUExecutionProvider"]
    if req == "dml":
        if probe["dml_runtime_verified"]:
            return "dml", ["DmlExecutionProvider", "CPUExecutionProvider"]
        return "cpu", ["CPUExecutionProvider"]
    # auto
    if probe["cuda_runtime_verified"]:
        return "cuda", ["CUDAExecutionProvider", "CPUExecutionProvider"]
    if probe["dml_runtime_verified"]:
        return "dml", ["DmlExecutionProvider", "CPUExecutionProvider"]
    return "cpu", ["CPUExecutionProvider"]


def replacement_models_ready(models: dict[str, dict]) -> bool:
    return all(
        bool(models.get(k, {}).get("verified"))
        for k in ("yunet", "ghost_1_256", "arcface_converter_ghost", "arcface_w600k_r50")
    )


def capabilities(requested_device: str = "auto") -> dict:
    gpu = nvidia_telemetry()
    ram = psutil.virtual_memory()
    models = model_inventory()
    detection_ok = bool(models.get("yunet", {}).get("verified"))
    landmark_ok = bool(models.get("mediapipe_face_landmarker", {}).get("verified"))
    replacement_ok = replacement_models_ready(models)
    probe = probe_onnx_gpu()
    active_device, providers = resolve_execution_device(requested_device)

    return dict(
        os=platform.system(),
        python=platform.python_version(),
        cpu=cpu_name(),
        physical_cores=psutil.cpu_count(False),
        logical_cores=psutil.cpu_count(),
        ram_bytes=ram.total,
        available_ram_bytes=ram.available,
        nvidia=gpu,
        nvcc_on_path=bool(shutil.which("nvcc")),
        ffmpeg_on_path=bool(shutil.which("ffmpeg")),
        libavcodec=av.library_versions["libavcodec"],
        h264_encoder_available="libx264" in av.codecs_available,
        aac_encoder_available="aac" in av.codecs_available,
        onnxruntime_version=getattr(ort, "__version__", "unknown"),
        execution_providers=probe["available_providers"],
        active_device=active_device,
        active_execution_provider=providers[0],
        gpu_inference_verified=probe["gpu_inference_verified"],
        cuda_runtime_verified=probe["cuda_runtime_verified"],
        dml_runtime_verified=probe["dml_runtime_verified"],
        gpu_probe_error="Provider verification failed" if probe["probe_error"] else None,
        detection_available=detection_ok,
        landmark_available=landmark_ok,
        replacement_available=replacement_ok,
        ai_available=replacement_ok,
        models=models,
        supported_transform_fields=SUPPORTED_TRANSFORM_FIELDS if replacement_ok else [],
        unsupported_transform_fields=UNSUPPORTED_TRANSFORM_FIELDS,
    )
