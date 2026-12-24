import shutil

from fastapi import APIRouter, HTTPException, Query, Request

from ..config import EDITION, VERSION
from ..database import db
from ..engine.device import capabilities, replacement_models_ready, resolve_execution_device
from ..engine.estimator import estimate_processing_time
from ..engine.models import (
    model_inventory,
    public_release_eligibility,
)
from ..services.abuse_service import require_ai_enabled

router = APIRouter(tags=["System"])


@router.get("/health")
def health(request: Request):
    cfg = request.app.state.cfg
    with db(cfg) as c:
        c.execute("SELECT id FROM projects LIMIT 1")
    models = model_inventory()
    replacement_ok = replacement_models_ready(models)
    eligibility = public_release_eligibility()
    if cfg.deployment_profile == "public":
        try:
            require_ai_enabled(cfg)
            available = replacement_ok
        except HTTPException:
            available = False
        # Minimize public health disclosure: omit hardware, provider, and internal model lists.
        return {
            "status": "ok",
            "version": VERSION,
            "deployment_profile": cfg.deployment_profile,
            "database": "ok",
            "ai_available": available,
            "public_release_eligible": eligibility["eligible"],
            "abuse_reporting": cfg.abuse_reporting_enabled,
        }
    active_device, providers = resolve_execution_device(cfg.device)
    return {
        "status": "ok",
        "version": VERSION,
        "edition": EDITION,
        "public_ai_enabled": cfg.public_ai_enabled,
        "deployment_profile": cfg.deployment_profile,
        "database": "ok",
        "detection_available": bool(models.get("yunet", {}).get("verified")),
        "landmark_available": bool(
            models.get("mediapipe_face_landmarker", {}).get("verified")
        ),
        "replacement_available": replacement_ok,
        "ai_available": replacement_ok,
        "public_release_eligible": eligibility["eligible"],
        "public_blocked_models": eligibility["blocked_models"],
        "active_device": active_device,
        "active_execution_provider": providers[0],
        "retention_hours": cfg.retention_hours,
        "session_ttl_hours": cfg.session_ttl_hours,
        "strict_sessions": cfg.strict_sessions,
        "cookie_sessions": cfg.session_cookie_enabled,
        "abuse_reporting": cfg.abuse_reporting_enabled,
    }


@router.get("/system/capabilities")
def system(request: Request):
    cfg = request.app.state.cfg
    if cfg.deployment_profile == "public":
        raise HTTPException(
            403, "Detailed hardware capabilities are restricted to local operator diagnostics."
        )
    metrics = getattr(request.app.state, "metrics", None)
    return {
        **capabilities(cfg.device),
        "video_limit_bytes": cfg.video_limit,
        "reference_limit_bytes": cfg.reference_limit,
        "detection_device_preference": cfg.detection_device,
        "landmark_provider": "MediaPipe CPU",
        "disk_free_bytes": shutil.disk_usage(cfg.storage).free,
        "public_release_eligibility": public_release_eligibility(),
        "operational_metrics": metrics.snapshot() if metrics else None,
    }


@router.get("/system/estimate")
def estimate(
    request: Request,
    duration_seconds: float = Query(6.0, ge=0.5, le=3600.0),
    width: int = Query(1280, ge=160, le=7680),
    height: int = Query(720, ge=120, le=4320),
    source_fps: float = Query(24.0, ge=1.0, le=120.0),
    selected_faces: int = Query(1, ge=1, le=16),
    quality_preset: str = Query("balanced"),
    device: str = Query("auto"),
    export_reencode: bool = Query(False),
):
    """Hardware-calibrated processing time estimator (safe in both local and public profiles)."""
    cfg = request.app.state.cfg
    active_dev, _ = resolve_execution_device(cfg.device if device in ("", "auto") else device)
    runner = getattr(request.app.state, "generation_runner", None)
    swapper = getattr(runner, "_swapper", None)
    model_warm = bool(
        swapper and swapper.is_loaded and swapper.generator_key == "ghost_1_256"
    )
    queue_depth = 0
    try:
        with db(cfg) as c:
            row = c.execute(
                "SELECT COUNT(*) AS n FROM generation_jobs WHERE state IN ('queued','validating','loading_model','preparing_reference','decoding','replacing_faces','blending','rendering','validating_output')"
            ).fetchone()
            queue_depth = int(row["n"]) if row else 0
    except Exception:
        queue_depth = 0
    return estimate_processing_time(
        duration_seconds=duration_seconds,
        width=width,
        height=height,
        source_fps=source_fps,
        selected_faces=selected_faces,
        quality_preset=quality_preset,
        device=active_dev,
        model_warm=model_warm,
        queue_depth=queue_depth,
        export_reencode=export_reencode,
    ).to_dict()
