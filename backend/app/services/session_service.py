"""Anonymous workspace lifecycle, session tokens, expiry, suspension, and revocation.

No accounts, logins, or passwords exist. Each anonymous workspace is authorized
solely by a 256-bit cryptographically random key (64 lowercase hex characters);
only its SHA-256 hash (`owner`) is stored in SQLite.
"""

import secrets
from datetime import UTC, datetime, timedelta
from hashlib import sha256

from fastapi import HTTPException

from ..database import db, now
from ..repositories import JobRepository, WorkspaceRepository

_MUTATING = ("POST", "PUT", "PATCH", "DELETE")


def hash_workspace_key(raw_key: str) -> str:
    return sha256(raw_key.encode()).hexdigest()


def _expiry(hours: int) -> str:
    return (datetime.now(UTC) + timedelta(hours=hours)).isoformat()


def issue_session(cfg) -> dict:
    """Mint a cryptographically random 256-bit anonymous workspace key and register it."""
    raw_key = secrets.token_hex(32)
    owner = hash_workspace_key(raw_key)
    csrf = secrets.token_hex(24)
    ts = now()
    exp = _expiry(cfg.session_ttl_hours)
    with db(cfg, True) as c:
        WorkspaceRepository.create_session(c, owner, ts, exp, csrf)
    return {
        "workspace_key": raw_key,
        "workspace_id": owner,
        "csrf_token": csrf,
        "created_at": ts,
        "expires_at": exp,
        "ttl_hours": cfg.session_ttl_hours,
    }


def validate_session(
    cfg,
    owner: str,
    *,
    used_cookie: bool = False,
    method: str = "GET",
    csrf_header: str | None = None,
) -> dict:
    """Validate an anonymous workspace owner hash via WorkspaceRepository.

    - Enforces operator suspension (`403`), revocation (`401`), expiration (`401`),
      and CSRF token checks (`403`) on cookie-backed mutations.
    - Uses a lock-free read path unless the 60 s sliding-expiration window elapsed.
    - In `strict_sessions=True` mode (mandatory for `deployment_profile='public'`),
      rejects arbitrary client-generated keys that were not issued by `POST /session`.
    """
    ts = now()
    new_exp = _expiry(cfg.session_ttl_hours)
    with db(cfg) as c:
        suspension = WorkspaceRepository.get_suspension(c, owner)
        row = WorkspaceRepository.get_session(c, owner)
    if suspension is not None:
        raise HTTPException(
            403, "This anonymous workspace is suspended pending operator review."
        )
    if row is not None:
        if row["revoked_at"] is not None:
            raise HTTPException(
                401, "This anonymous workspace session was revoked. Start a new workspace."
            )
        if row["expires_at"] <= ts:
            raise HTTPException(
                401, "This anonymous workspace session expired. Start a new workspace."
            )
        if used_cookie and method in _MUTATING:
            if not csrf_header or not secrets.compare_digest(csrf_header, row["csrf_token"]):
                raise HTTPException(403, "Invalid or missing CSRF token")
        last_seen = datetime.fromisoformat(row["last_seen_at"])
        if (datetime.now(UTC) - last_seen).total_seconds() < 60:
            return {
                "workspace_id": owner,
                "created_at": row["created_at"],
                "last_seen_at": row["last_seen_at"],
                "expires_at": row["expires_at"],
                "csrf_token": row["csrf_token"],
            }
        with db(cfg, True) as c:
            WorkspaceRepository.touch_session(c, owner, ts, new_exp)
        return {
            "workspace_id": owner,
            "created_at": row["created_at"],
            "last_seen_at": ts,
            "expires_at": new_exp,
            "csrf_token": row["csrf_token"],
        }
    if cfg.strict_sessions:
        raise HTTPException(
            401, "Anonymous session expired or unknown. Start a new anonymous workspace."
        )
    csrf = secrets.token_hex(24)
    with db(cfg, True) as c:
        row = WorkspaceRepository.ensure_session(c, owner, ts, new_exp, csrf)
    return {
        "workspace_id": owner,
        "created_at": row["created_at"],
        "last_seen_at": row["last_seen_at"],
        "expires_at": row["expires_at"],
        "csrf_token": row["csrf_token"],
    }


def get_session_info(cfg, owner: str) -> dict:
    with db(cfg) as c:
        row = WorkspaceRepository.get_session(c, owner)
    if not row or row["revoked_at"] is not None or row["expires_at"] <= now():
        raise HTTPException(401, "Anonymous workspace session is not active")
    return {
        "workspace_id": row["owner"],
        "created_at": row["created_at"],
        "last_seen_at": row["last_seen_at"],
        "expires_at": row["expires_at"],
        "csrf_token": row["csrf_token"],
        "ttl_hours": cfg.session_ttl_hours,
        "strict_sessions": cfg.strict_sessions,
        "cookie_enabled": cfg.session_cookie_enabled,
    }


def revoke_session(cfg, owner: str, *, delete_data: bool = False) -> dict:
    """Revoke an anonymous workspace session, optionally erasing all owned server data."""
    from .media_service import sweep

    ts = now()
    with db(cfg, True) as c:
        if delete_data:
            if JobRepository.count_active(c, owner):
                raise HTTPException(
                    409, "Finish or cancel processing before deleting this workspace."
                )
            WorkspaceRepository.delete_owned_data(c, owner)
        WorkspaceRepository.revoke_session(c, owner, ts, secrets.token_hex(24))
    if delete_data:
        sweep(cfg)
    return {"revoked": True, "data_deleted": delete_data, "revoked_at": ts}


def purge_expired_workspaces(cfg) -> int:
    """Remove server data belonging to expired or revoked anonymous workspaces with no active jobs."""
    ts = now()
    purged = 0
    with db(cfg, True) as c:
        for owner in WorkspaceRepository.list_expired_or_revoked(c, ts):
            if JobRepository.count_active(c, owner):
                continue
            if WorkspaceRepository.has_owned_data(c, owner):
                WorkspaceRepository.delete_owned_data(c, owner)
                purged += 1
    return purged
