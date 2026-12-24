from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import FileResponse
from starlette.concurrency import run_in_threadpool

from ..database import db, now
from ..schemas.contracts import Cancel, Detection, ReferenceValidation
from ..services.abuse_service import enforce_rate_limit, require_ai_enabled
from ..utils.access import consent, workspace

router = APIRouter(tags=["Detection"], dependencies=[Depends(workspace)])


@router.post("/detections", status_code=202)
def create_detection(body: Detection, request: Request, owner: str = Depends(workspace)):
    """Start a real background face detection and tracking job for an uploaded video."""
    consent(body.consent)
    cfg = request.app.state.cfg
    require_ai_enabled(cfg)
    enforce_rate_limit(request, "jobs", cfg.rate_limit_jobs_per_min, principal=owner)
    runner = request.app.state.detection_runner
    return runner.submit(
        cfg,
        owner,
        str(body.video_id),
        sample_fps=body.sample_fps,
        score_threshold=body.score_threshold,
        start=body.start,
        end=body.end,
        min_face=body.min_face,
        max_dim=body.max_dim,
        device=body.device,
    )


@router.post("/detections/reference")
async def validate_reference(
    body: ReferenceValidation, request: Request, owner: str = Depends(workspace)
):
    """Validate an uploaded reference portrait for face count, pose, sharpness, and landmarks."""
    consent(body.consent)
    cfg = request.app.state.cfg
    require_ai_enabled(cfg)
    enforce_rate_limit(request, "jobs", cfg.rate_limit_jobs_per_min, principal=owner)
    runner = request.app.state.detection_runner
    return await run_in_threadpool(
        runner.validate_reference,
        cfg,
        owner,
        str(body.media_id),
        body.face_index,
    )


@router.get("/detections/{id}")
def get_detection(
    id: UUID,
    request: Request,
    include_frames: bool = True,
    owner: str = Depends(workspace),
):
    """Retrieve detection job status, progress, persistent face tracks, and frame overlays."""
    runner = request.app.state.detection_runner
    return runner.get_detection(
        request.app.state.cfg, owner, str(id), include_frames=include_frames
    )


@router.get("/detections/{id}/faces")
def get_faces(id: UUID, request: Request, owner: str = Depends(workspace)):
    data = request.app.state.detection_runner.get_detection(
        request.app.state.cfg, owner, str(id), include_frames=False
    )
    return {"detection_id": str(id), "state": data["state"], "faces": data["tracks"]}


@router.get("/detections/{id}/events")
def get_detection_events(
    id: UUID,
    request: Request,
    after: int = Query(0, ge=0),
    owner: str = Depends(workspace),
):
    """Retrieve ordered progress events for a detection job."""
    runner = request.app.state.detection_runner
    return runner.get_events(request.app.state.cfg, owner, str(id), after=after)


@router.post("/detections/{id}/cancel")
def cancel_detection(
    id: UUID,
    request: Request,
    body: Cancel | None = None,
    owner: str = Depends(workspace),
):
    """Cancel a running or queued detection job at the next frame checkpoint."""
    runner = request.app.state.detection_runner
    return runner.cancel(request.app.state.cfg, owner, str(id))


@router.get("/detections/{id}/tracks/{track_id}/thumbnail", include_in_schema=False)
def get_track_thumbnail(
    id: UUID,
    track_id: str,
    request: Request,
    owner: str = Depends(workspace),
):
    """Serve the private dynamically extracted face thumbnail for a confirmed track."""
    cfg = request.app.state.cfg
    with db(cfg) as c:
        row = c.execute(
            """SELECT f.thumbnail_rel FROM face_tracks f JOIN detection_jobs d ON f.detection_id=d.id
               JOIN media m ON d.video_id=m.id JOIN consent_records r ON r.media_id=m.id AND r.owner=f.owner AND r.accepted=TRUE WHERE f.detection_id=? AND f.track_id=? AND f.owner=? AND m.expires_at>?""",
            (str(id), track_id, owner, now()),
        ).fetchone()
    if not row or not row["thumbnail_rel"]:
        raise HTTPException(404, "Face track thumbnail not found")
    path = request.app.state.detection_runner.thumb_path(cfg, str(id), track_id)
    if not path.is_file():
        raise HTTPException(404, "Face track thumbnail unavailable")
    return FileResponse(path, media_type="image/jpeg")
