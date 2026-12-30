"""Anonymous workspace session issuance, inspection, and revocation endpoints."""

from fastapi import APIRouter, Depends, Request, Response
from pydantic import Field

from ..schemas.contracts import Input
from ..services.abuse_service import enforce_rate_limit
from ..services.session_service import get_session_info, issue_session, revoke_session
from ..utils.access import workspace

router = APIRouter(prefix="/session", tags=["Anonymous session"])


class RevokeRequest(Input):
    delete_data: bool = False
    confirm: str | None = Field(None, max_length=32)


@router.post("", status_code=201)
def create_session(request: Request, response: Response):
    """Issue a new cryptographically random anonymous workspace session. No login or account."""
    cfg = request.app.state.cfg
    enforce_rate_limit(request, "session_create", cfg.rate_limit_sessions_per_min)
    session = issue_session(cfg)
    if cfg.session_cookie_enabled:
        response.set_cookie(
            key=cfg.session_cookie_name,
            value=session["workspace_key"],
            max_age=cfg.session_ttl_hours * 3600,
            httponly=True,
            secure=cfg.session_cookie_secure,
            samesite=cfg.session_cookie_samesite,
            path="/api/v1",
        )
    return session


@router.get("")
def read_session(request: Request, owner: str = Depends(workspace)):
    """Return metadata for the active anonymous workspace session (never returns the raw key)."""
    return get_session_info(request.app.state.cfg, owner)


@router.delete("")
def delete_session(
    request: Request,
    response: Response,
    body: RevokeRequest | None = None,
    owner: str = Depends(workspace),
):
    """Revoke the current anonymous workspace session and optionally delete all owned data."""
    cfg = request.app.state.cfg
    delete_data = bool(body and body.delete_data)
    if delete_data and (not body or body.confirm != "DELETE"):
        from fastapi import HTTPException

        raise HTTPException(422, "Set confirm to DELETE when deleting workspace data.")
    result = revoke_session(cfg, owner, delete_data=delete_data)
    if cfg.session_cookie_enabled:
        response.delete_cookie(
            key=cfg.session_cookie_name,
            path="/api/v1",
            secure=cfg.session_cookie_secure,
            httponly=True,
            samesite=cfg.session_cookie_samesite,
        )
    return result
