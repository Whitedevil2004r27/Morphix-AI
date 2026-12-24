from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse

from ..database import db
from ..schemas.contracts import ExportRequest
from ..services.abuse_service import enforce_rate_limit
from ..services.export_service import FINAL, authorized, change, owned
from ..services.media_service import discard
from ..utils.access import consent, workspace

router = APIRouter(prefix="/exports", tags=["Exports"])


@router.post("", status_code=202)
def submit(body: ExportRequest, request: Request, owner: str = Depends(workspace)):
    consent(body.consent)
    cfg = request.app.state.cfg
    enforce_rate_limit(request, "jobs", cfg.rate_limit_jobs_per_min, principal=owner)
    return request.app.state.exports.submit(owner, str(body.job_id), body.output.model_dump())


@router.get("")
def history(
    request: Request,
    owner: str = Depends(workspace),
    limit: int = Query(25, ge=1, le=100),
    offset: int = Query(0, ge=0),
):
    runner = request.app.state.exports
    with db(runner.cfg) as c:
        rows = c.execute(
            "SELECT * FROM exports WHERE owner=? ORDER BY created_at DESC LIMIT ? OFFSET ?",
            (owner, limit + 1, offset),
        ).fetchall()
        # An open history preview must lose access as soon as its grant is revoked.
        items = [runner.public(r) for r in rows[:limit]]
        grants = {}
        for item in items:
            if item["state"] != "completed":
                continue
            jid = item["job_id"]
            if jid not in grants:
                try:
                    authorized(c, runner.cfg, owner, jid)
                    grants[jid] = True
                except HTTPException as exc:
                    if exc.status_code not in (403, 404, 409, 410):
                        raise
                    grants[jid] = False
            if not grants[jid]:
                item["state"] = "unavailable"
        return {"items": items, "more": len(rows) > limit}


@router.get("/{id}")
def status(id: UUID, request: Request, owner: str = Depends(workspace)):
    return request.app.state.exports.get(owner, str(id))


@router.get("/{id}/events")
def events(
    id: UUID, request: Request, owner: str = Depends(workspace), after: int = Query(0, ge=0)
):
    with db(request.app.state.cfg) as c:
        owned(c, owner, str(id))
        return {
            "events": [
                dict(row)
                for row in c.execute(
                    "SELECT * FROM export_events WHERE export_id=? AND sequence>? ORDER BY sequence LIMIT 200",
                    (str(id), after),
                )
            ]
        }


@router.post("/{id}/cancel")
def cancel(id: UUID, request: Request, owner: str = Depends(workspace)):
    eid = str(id)
    runner = request.app.state.exports
    with db(runner.cfg, True) as c:
        row = owned(c, owner, eid)
        if row["state"] not in FINAL:
            c.execute("UPDATE exports SET cancel=TRUE WHERE id=?", (eid,))
            if row["state"] == "queued":
                change(c, eid, "cancelled", 0, 0)
    return runner.get(owner, eid)


@router.delete("/{id}", status_code=204)
def delete(id: UUID, request: Request, owner: str = Depends(workspace)):
    eid = str(id)
    runner = request.app.state.exports
    with db(runner.cfg, True) as c:
        row = owned(c, owner, eid)
        if row["state"] not in FINAL:
            raise HTTPException(409, "Cancel the export before deleting.")
        out = runner.path(eid)
        c.execute("DELETE FROM exports WHERE id=?", (eid,))
    discard([out, out.with_suffix(".part.mp4")])
    return Response(status_code=204)


@router.get("/{id}/download")
def download(
    id: UUID, request: Request, owner: str = Depends(workspace), inline: bool = False
):
    path = request.app.state.exports.download(owner, str(id))
    return FileResponse(
        path,
        media_type="video/mp4",
        filename=f"morphix-ai-{id}.mp4",
        content_disposition_type="inline" if inline else "attachment",
    )
