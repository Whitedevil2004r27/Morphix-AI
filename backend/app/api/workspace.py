"""Owner-scoped Studio status and upload retention."""

import json
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import Field

from ..database import db
from ..repositories import JobRepository, WorkspaceRepository
from ..schemas.contracts import Input
from ..services.abuse_service import enforce_rate_limit
from ..services.media_service import sweep
from ..utils.access import workspace

router = APIRouter(prefix="/workspace", tags=["Studio"])


class Retention(Input):
    hours: int = Field(strict=True, ge=1, le=8760)


@router.put("")
def retention(body: Retention, request: Request, owner: str = Depends(workspace)):
    cfg = request.app.state.cfg
    if body.hours > cfg.retention_hours:
        raise HTTPException(422, "This exceeds the local retention limit.")
    with db(cfg, True) as c:
        WorkspaceRepository.set_retention_hours(c, owner, body.hours)
    return body


@router.post("/cleanup")
def cleanup(request: Request, owner: str = Depends(workspace)):
    # Same expiry and abandoned temporary file policy as the automatic sweep.
    enforce_rate_limit(request, "workspace_cleanup", 4, principal=owner)
    sweep(request.app.state.cfg)
    return {"complete": True}


@router.get("")
def overview(request: Request, owner: str = Depends(workspace)):
    cfg = request.app.state.cfg
    runner = request.app.state.generation_runner
    jobs = []
    with db(cfg) as c:
        active = active_jobs(c, owner)
        pref = c.execute(
            "SELECT hours FROM workspace_retention WHERE owner=?", (owner,)
        ).fetchone()
        size = c.execute(
            "SELECT coalesce(sum(size),0) FROM media WHERE owner=?", (owner,)
        ).fetchone()[0]
        for kind in ("detections", "jobs", "exports"):
            if kind == "exports":
                rows = c.execute(
                    """SELECT * FROM exports WHERE owner=?
                       ORDER BY state IN ('completed','cancelled','failed','expired','missing','corrupt'),created_at DESC LIMIT 25""",
                    (owner,),
                ).fetchall()
            elif kind == "jobs":
                rows = c.execute(
                    """SELECT j.*,
                              (SELECT e.message FROM generation_events e
                               WHERE e.job_id=j.id ORDER BY e.sequence DESC LIMIT 1) AS _last_msg
                       FROM generation_jobs j WHERE j.owner=?
                       ORDER BY j.state IN ('completed','cancelled','failed','expired','missing','corrupt'),j.created_at DESC LIMIT 25""",
                    (owner,),
                ).fetchall()
            else:
                rows = c.execute(
                    """SELECT d.*,
                              (SELECT e.message FROM detection_events e
                               WHERE e.detection_id=d.id ORDER BY e.sequence DESC LIMIT 1) AS _last_msg,
                              dd.stage AS _detail_stage
                       FROM detection_jobs d
                       LEFT JOIN detection_details dd ON dd.detection_id=d.id
                       WHERE d.owner=?
                       ORDER BY d.state IN ('completed','cancelled','failed','expired','missing','corrupt'),d.created_at DESC LIMIT 25""",
                    (owner,),
                ).fetchall()
            for row in rows:
                r = dict(row)
                if kind == "exports":
                    r = request.app.state.exports.public(row)
                    r["frames_total"] = r["frames"]
                    r["stage_message"] = r.get("error") or r["name"]
                else:
                    r["stage_message"] = r.get("error_message") or r.get("_last_msg")
                    if kind == "jobs":
                        stats = json.loads(r["benchmark"] or "{}")
                        r["restoration_rejected"] = stats.get("restoration_rejected")
                    if kind == "detections":
                        stats = json.loads(r["benchmark"] or "{}")
                        if r.get("_detail_stage"):
                            r["state"] = r["_detail_stage"]
                        r["device"] = stats.get("detection_provider")
                        r["fps"] = stats.get("fps")
                if not r.get("elapsed_ms"):
                    until = (
                        datetime.fromisoformat(r["updated_at"])
                        if r["state"] in ("completed", "failed", "cancelled")
                        else datetime.now(UTC)
                    )
                    r["elapsed_ms"] = max(
                        0,
                        (until - datetime.fromisoformat(r["created_at"])).total_seconds()
                        * 1000,
                    )
                if (
                    kind == "detections"
                    and not r.get("fps")
                    and r["frames_done"]
                    and r["elapsed_ms"]
                ):
                    r["fps"] = round(1000 * r["frames_done"] / r["elapsed_ms"], 2)
                jobs.append(
                    dict(
                        kind=kind,
                        **{
                            k: r.get(k)
                            for k in (
                                "id",
                                "state",
                                "created_at",
                                "frames_done",
                                "frames_total",
                                "elapsed_ms",
                                "fps",
                                "device",
                                "execution_provider",
                                "eta_seconds",
                                "restoration_rejected",
                                "uncertain_frames",
                                "skipped_frames",
                                "replaced_frames",
                                "stage_message",
                                "project_id",
                                "video_id",
                                "job_id",
                            )
                        },
                    )
                )
        # Include thumbnail bytes without exposing paths or reading image data.
        from uuid import UUID

        base = cfg.storage / "outputs" / "thumbnails"
        if base.is_dir() and base.resolve() == base:
            for detection in c.execute(
                "SELECT id FROM detection_jobs WHERE owner=?", (owner,)
            ):
                folder = base / str(UUID(detection[0]))
                if not folder.is_dir() or folder.resolve() != folder:
                    continue
                for path in folder.glob("*.jpg"):
                    try:
                        if path.is_file() and not path.is_symlink():
                            size += path.stat().st_size
                    except FileNotFoundError:
                        continue
        for row in c.execute(
            "SELECT id FROM generation_jobs WHERE owner=? AND state='completed' UNION ALL SELECT id FROM exports WHERE owner=? AND state='completed'",
            (owner, owner),
        ):
            try:
                size += runner.output_path(cfg, row[0]).stat().st_size
            except FileNotFoundError:
                pass
    session_info = getattr(request.state, "workspace_session", None)
    return dict(
        active_jobs=active,
        jobs=sorted(jobs, key=lambda x: x["created_at"], reverse=True),
        bytes=size,
        storage_quota_bytes=cfg.workspace_storage_quota_bytes,
        max_active_jobs=cfg.workspace_max_active_jobs,
        retention_limit=cfg.retention_hours,
        hours=min(cfg.retention_hours, pref[0]) if pref else cfg.retention_hours,
        session_expires_at=session_info["expires_at"] if session_info else None,
        initialized=runner._swapper.is_loaded,
        loaded_provider=runner._swapper.active_provider if runner._swapper.is_loaded else None,
    )


def active_jobs(c, owner=None):
    return JobRepository.count_active(c, owner)


class Reset(Input):
    confirm: str


@router.delete("")
def reset(body: Reset, request: Request, owner: str = Depends(workspace)):
    if body.confirm != "RESET":
        raise HTTPException(422, "Type RESET to confirm this workspace.")
    cfg = request.app.state.cfg
    with db(cfg, True) as c:
        if active_jobs(c, owner):
            raise HTTPException(409, "Finish or cancel processing before resetting.")
        for table in ("projects", "media", "workspace_retention"):
            c.execute(f"DELETE FROM {table} WHERE owner=?", (owner,))
    sweep(cfg)
    return {"complete": True}
