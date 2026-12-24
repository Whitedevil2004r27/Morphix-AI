import re
from hashlib import sha256

from fastapi import HTTPException, Request, Security
from fastapi.security import APIKeyHeader

from ..services.session_service import validate_session

key = APIKeyHeader(
    name="X-Workspace-Key",
    auto_error=False,
    description="Private anonymous workspace capability. Supply 32 random bytes encoded as 64 hex characters.",
)


def workspace(value: str | None = Security(key), request: Request = None):
    if request is None:
        if not value or not re.fullmatch("[a-f0-9]{64}", value):
            raise HTTPException(401, "A local workspace key is required")
        return sha256(value.encode()).hexdigest()
    cfg = request.app.state.cfg
    used_cookie = False
    raw = value
    if not raw and cfg.session_cookie_enabled:
        raw = request.cookies.get(cfg.session_cookie_name)
        used_cookie = bool(raw)
    if not raw or not re.fullmatch("[a-f0-9]{64}", raw):
        raise HTTPException(401, "A local workspace key is required")
    owner = sha256(raw.encode()).hexdigest()
    csrf = request.headers.get("x-csrf-token")
    info = validate_session(
        cfg, owner, used_cookie=used_cookie, method=request.method, csrf_header=csrf
    )
    request.state.workspace_owner = owner
    request.state.workspace_session = info
    return owner


def consent(accepted):
    if accepted is not True:
        raise HTTPException(403, "Explicit media permission is required")
