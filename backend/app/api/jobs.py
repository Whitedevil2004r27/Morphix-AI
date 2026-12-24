from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse

from ..database import db
from ..schemas.contracts import Cancel, JobRequest
from ..services.abuse_service import enforce_rate_limit, require_ai_enabled
from ..services.export_service import authorized
from ..utils.access import consent, workspace

router = APIRouter(prefix="/jobs", tags=["Generation jobs"], dependencies=[Depends(workspace)])


@router.post("", status_code=202)
def submit(body: JobRequest, request: Request, owner: str = Depends(workspace)):
    """Start a real asynchronous AI video face replacement job."""
    consent(body.consent)
    cfg = request.app.state.cfg
    require_ai_enabled(cfg)
    enforce_rate_limit(request, "jobs", cfg.rate_limit_jobs_per_min, principal=owner)
    runner = request.app.state.generation_runner
    return runner.submit(
        cfg,
        owner,
        project_id=str(body.project_id),
        detection_id=str(body.detection_id) if body.detection_id else None,
        settings_override=body.settings.model_dump() if body.settings else None,
        device=body.device,
        reference_face_indices=body.reference_face_indices,
    )


@router.get("/{id}")
def status(id: UUID, request: Request, owner: str = Depends(workspace)):
    """Retrieve live generation job status, progress, metrics, and output metadata."""
    return request.app.state.generation_runner.get_job(request.app.state.cfg, owner, str(id))


@router.get("/{id}/events")
def events(
    id: UUID,
    request: Request,
    after: int = Query(0, ge=0),
    owner: str = Depends(workspace),
):
    """Retrieve ordered progress events for a generation job."""
    return request.app.state.generation_runner.get_events(
        request.app.state.cfg, owner, str(id), after=after
    )


@router.post("/{id}/cancel")
def cancel(
    id: UUID,
    request: Request,
    body: Cancel | None = None,
    owner: str = Depends(workspace),
):
    """Cancel a queued or running generation job at the next frame checkpoint."""
    return request.app.state.generation_runner.cancel(request.app.state.cfg, owner, str(id))


@router.get("/{id}/output")
def output_video(
    id: UUID,
    request: Request,
    download: bool = False,
    access_only: bool = False,
    owner: str = Depends(workspace),
):
    """Stream or download the private workspace-authorized generated preview MP4."""
    cfg = request.app.state.cfg
    with db(cfg) as c:
        row = c.execute(
            "SELECT state, output_rel FROM generation_jobs WHERE id=? AND owner=?",
            (str(id), owner),
        ).fetchone()
    if not row:
        raise HTTPException(404, "Generation job not found")
    if row["state"] != "completed" or not row["output_rel"]:
        raise HTTPException(409, "Generated preview video is not available yet")
    with db(cfg) as c:
        job, _, _ = authorized(c, cfg, owner, str(id))
    path = request.app.state.generation_runner.output_path(cfg, str(id))
    if not path.is_file():
        raise HTTPException(404, "Generated output file is no longer available")
    if access_only:
        # Permission probe for an already open preview. Actual transfers still verify the digest.
        return Response(status_code=204)
    import json

    from ..engine.export import verified_digest

    sha = json.loads(job["benchmark"] or "{}").get("sha256")
    if sha and verified_digest(path) != sha:
        raise HTTPException(410, "Damaged preview. Generate it again.")
    headers = (
        {"Content-Disposition": f'attachment; filename="morphix-preview-{str(id)[:8]}.mp4"'}
        if download
        else {"Content-Disposition": "inline"}
    )
    return FileResponse(path, media_type="video/mp4", headers=headers)
