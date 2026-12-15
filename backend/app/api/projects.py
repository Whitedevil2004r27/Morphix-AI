from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response

from ..database import db
from ..schemas.contracts import Patch, Project
from ..services import project_service as service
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
        return service.get(c, owner, str(id))


@router.patch("/{id}")
def patch(id: UUID, body: Patch, request: Request, owner: str = Depends(workspace)):
    validate_choices(request, owner, body)
    return service.save(request.app.state.cfg, owner, body, str(id))


@router.delete("/{id}", status_code=204)
def delete(id: UUID, request: Request, owner: str = Depends(workspace)):
    service.delete(request.app.state.cfg, owner, str(id))
    return Response(status_code=204)
