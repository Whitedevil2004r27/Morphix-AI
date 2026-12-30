"""Responsible AI abuse reporting endpoint."""

from typing import Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request
from pydantic import Field

from ..database import db
from ..repositories import WorkspaceRepository
from ..schemas.contracts import Input
from ..services.abuse_service import enforce_rate_limit
from ..utils.access import workspace

router = APIRouter(prefix="/reports", tags=["Abuse reporting"])


class AbuseReportRequest(Input):
    category: Literal[
        "nonconsensual", "impersonation", "harassment", "fraud", "illegal", "other"
    ]
    resource_kind: Literal["project", "media", "generation", "export", "general"] = "general"
    resource_id: UUID | None = None
    summary: str = Field(min_length=10, max_length=2000)


def _optional_owner(request: Request) -> str | None:
    cfg = request.app.state.cfg
    header_key = request.headers.get("x-workspace-key")
    has_cookie = bool(cfg.session_cookie_enabled and request.cookies.get(cfg.session_cookie_name))
    if not header_key and not has_cookie:
        return None
    try:
        # Delegate cookie fallback to `workspace()` so cookie-backed requests enforce CSRF.
        return workspace(value=header_key, request=request)
    except HTTPException:
        return None


@router.post("", status_code=201)
def submit_report(body: AbuseReportRequest, request: Request):
    """Submit a privacy-minimized abuse report for operator triage. No login required."""
    cfg = request.app.state.cfg
    if not cfg.abuse_reporting_enabled:
        raise HTTPException(404, "Abuse reporting is not enabled on this instance.")
    enforce_rate_limit(request, "abuse_report", 10)
    owner = getattr(request.state, "workspace_owner", None) or _optional_owner(request)
    with db(cfg, True) as c:
        return WorkspaceRepository.create_abuse_report(
            c,
            owner=owner,
            category=body.category,
            resource_kind=body.resource_kind,
            resource_id=str(body.resource_id) if body.resource_id else None,
            summary=body.summary,
        )
