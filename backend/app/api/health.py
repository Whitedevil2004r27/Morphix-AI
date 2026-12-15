import shutil

from fastapi import APIRouter, Request

from ..database import db
from ..engine.device import capabilities, replacement_models_ready, resolve_execution_device
from ..engine.models import model_inventory

router = APIRouter(tags=["System"])


@router.get("/health")
def health(request: Request):
    cfg = request.app.state.cfg
    with db(cfg) as c:
        c.execute("SELECT id FROM projects LIMIT 1")
    models = model_inventory()
    replacement_ok = replacement_models_ready(models)
    active_device, providers = resolve_execution_device(cfg.device)
    return {
        "status": "ok",
        "version": "2.3",
        "database": "ok",
        "detection_available": bool(models.get("yunet", {}).get("verified")),
        "landmark_available": bool(
            models.get("mediapipe_face_landmarker", {}).get("verified")
        ),
        "replacement_available": replacement_ok,
        "ai_available": replacement_ok,
        "active_device": active_device,
        "active_execution_provider": providers[0],
        "retention_hours": cfg.retention_hours,
    }


@router.get("/system/capabilities")
def system(request: Request):
    cfg = request.app.state.cfg
    return {
        **capabilities(cfg.device),
        "detection_device_preference": cfg.detection_device,
        "landmark_provider": "MediaPipe CPU",
        "disk_free_bytes": shutil.disk_usage(cfg.storage).free,
    }
