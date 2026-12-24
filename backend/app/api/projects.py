from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response

from ..database import db
from ..schemas.contracts import Patch, Project
from ..services import project_service as service
from ..services.export_service import authorized
from ..utils.access import consent, workspace


def validate_choices(request, owner, body):
    for a in body.assignments or []:
        if a.track_id in ("sample-0", "sample-1"):
            continue
        consent(body.consent)
        result = request.app.state.detection_runner.validate_reference(
            request.app.state.cfg, owner, str(a.reference_id), a.face_index
        )
        if not result["valid"]:
            raise HTTPException(422, result["issues"][0]["message"])


router = APIRouter(prefix="/projects", tags=["Projects"])


@router.post("", status_code=201)
def create(body: Project, request: Request, owner: str = Depends(workspace)):
    validate_choices(request, owner, body)
    return service.save(request.app.state.cfg, owner, body)


@router.get("")
def projects(
    request: Request,
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    owner: str = Depends(workspace),
):
    with db(request.app.state.cfg) as c:
        rows = c.execute(
            "SELECT id,name,video_id,created_at,updated_at FROM projects WHERE owner=? ORDER BY updated_at DESC LIMIT ? OFFSET ?",
            (owner, limit, offset),
        )
        return [dict(r) for r in rows]


@router.get("/{id}")
def read(id: UUID, request: Request, owner: str = Depends(workspace)):
    with db(request.app.state.cfg) as c:
        project = service.get(c, owner, str(id))
        # Only restore a master created with the displayed settings. Job-level
        # overrides are valid for export, but can differ from the saved project.
        if project["consent"]:
            import json

            for row in c.execute(
                "SELECT id, settings_json FROM generation_jobs WHERE owner=? AND project_id=? AND state='completed' ORDER BY created_at DESC LIMIT 16",
                (owner, str(id)),
            ):
                if json.loads(row["settings_json"]) != project["settings"]:
                    continue
                try:
                    authorized(c, request.app.state.cfg, owner, row["id"])
                except HTTPException:
                    continue
                if request.app.state.generation_runner.output_path(
                    request.app.state.cfg, row["id"]
                ).is_file():
                    project["master_id"] = row["id"]
                    break
        return project


@router.patch("/{id}")
def patch(id: UUID, body: Patch, request: Request, owner: str = Depends(workspace)):
    if body.assignments:
        with db(request.app.state.cfg) as c:
            service.get(c, owner, str(id))
    validate_choices(request, owner, body)
    return service.save(request.app.state.cfg, owner, body, str(id))


@router.delete("/{id}", status_code=204)
def delete(id: UUID, request: Request, owner: str = Depends(workspace)):
    service.delete(request.app.state.cfg, owner, str(id))
    return Response(status_code=204)
