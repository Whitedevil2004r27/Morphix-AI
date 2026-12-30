"""Sliding-window rate limiting (local memory + optional Redis), quotas, and fail-closed AI gate."""

from __future__ import annotations

import logging
import threading
import time
from collections import deque
from ipaddress import ip_address, ip_network
from uuid import uuid4

from fastapi import HTTPException

from ..engine.models import public_release_eligibility, verify_release_authorization
from ..release_gates import load_release_gate_registry, summarize_release_gates
from ..repositories import JobRepository, WorkspaceRepository

logger = logging.getLogger("morphix")


class RateLimiter:
    """Thread-safe bounded in-process sliding-window (60 s) rate limiter."""

    backend_name = "memory"

    def __init__(self, window_seconds: float = 60.0, *, max_keys: int = 10_000):
        self._window = window_seconds
        self._max_keys = max(1, int(max_keys))
        self._lock = threading.Lock()
        self._buckets: dict[tuple[str, str], deque[float]] = {}
        self._last_gc = time.monotonic()

    def _evict_locked(self, now_t: float, cutoff: float) -> None:
        stale = [k for k, q in self._buckets.items() if not q or q[-1] <= cutoff]
        for k in stale:
            del self._buckets[k]
        self._last_gc = now_t
        while len(self._buckets) >= self._max_keys:
            oldest_key = next(iter(self._buckets))
            del self._buckets[oldest_key]

    def check(self, bucket: str, principal: str, limit: int) -> tuple[bool, int]:
        """Record an attempt if below `limit`; return `(allowed, retry_after_seconds)`."""
        if limit <= 0:
            return True, 0
        now_t = time.monotonic()
        cutoff = now_t - self._window
        key = (bucket, principal)
        with self._lock:
            if now_t - self._last_gc > 60:
                stale = [k for k, q in self._buckets.items() if not q or q[-1] <= cutoff]
                for k in stale:
                    del self._buckets[k]
                self._last_gc = now_t
            q = self._buckets.get(key)
            if q is None:
                if len(self._buckets) >= self._max_keys:
                    self._evict_locked(now_t, cutoff)
                q = deque()
                self._buckets[key] = q
            else:
                # Refresh insertion order for approximate LRU eviction under pressure.
                self._buckets[key] = self._buckets.pop(key)
            while q and q[0] <= cutoff:
                q.popleft()
            if len(q) >= limit:
                retry = max(1, int(self._window - (now_t - q[0]) + 0.999))
                return False, retry
            q.append(now_t)
            return True, 0


_REDIS_SLIDING_WINDOW_LUA = """
local key = KEYS[1]
local now_ms = tonumber(ARGV[1])
local window_ms = tonumber(ARGV[2])
local limit = tonumber(ARGV[3])
local member = ARGV[4]
local cutoff = now_ms - window_ms
redis.call('ZREMRANGEBYSCORE', key, '-inf', cutoff)
local count = redis.call('ZCARD', key)
if count >= limit then
  local oldest = redis.call('ZRANGE', key, 0, 0, 'WITHSCORES')
  local retry_ms = window_ms
  if oldest and #oldest >= 2 then
    retry_ms = math.max(1000, window_ms - (now_ms - tonumber(oldest[2])))
  end
  return {0, math.ceil(retry_ms / 1000)}
end
redis.call('ZADD', key, now_ms, member)
redis.call('PEXPIRE', key, window_ms + 5000)
return {1, 0}
"""


class RedisRateLimiter:
    """Shared atomic sliding-window rate limiter for multi-process deployment.

    Uses a Redis Lua script over sorted sets with automatic key expiry.
    When `fail_closed=True` (default), Redis outages raise HTTP 503 rather
    than silently disabling abuse protections.
    """

    backend_name = "redis"

    def __init__(
        self,
        redis_url: str | None = None,
        *,
        window_seconds: float = 60.0,
        fail_closed: bool = True,
        client=None,
    ):
        self._window_ms = int(window_seconds * 1000)
        self._fail_closed = fail_closed
        if client is not None:
            self._client = client
        else:
            try:
                import redis  # type: ignore[import-not-found]
            except ImportError as exc:
                raise RuntimeError(
                    "Distributed rate limiting requires optional 'redis' package."
                ) from exc
            self._client = redis.Redis.from_url(
                redis_url, socket_connect_timeout=1.5, socket_timeout=1.5
            )

    def check(self, bucket: str, principal: str, limit: int) -> tuple[bool, int]:
        if limit <= 0:
            return True, 0
        key = f"morphix:rl:{bucket}:{principal}"
        now_ms = int(time.time() * 1000)
        member = f"{now_ms}:{uuid4().hex[:12]}"
        try:
            res = self._client.eval(
                _REDIS_SLIDING_WINDOW_LUA, 1, key, now_ms, self._window_ms, limit, member
            )
            return bool(int(res[0])), int(res[1])
        except Exception as exc:
            logger.error('{"event":"rate_limiter_unavailable","backend":"redis","error":"%s"}', type(exc).__name__)
            if self._fail_closed:
                raise HTTPException(
                    503, "Rate-limit service temporarily unavailable. Retry shortly."
                ) from None
            return True, 0


def build_rate_limiter(cfg):
    if cfg.rate_limit_backend == "redis":
        return RedisRateLimiter(
            cfg.redis_url,
            fail_closed=cfg.rate_limit_fail_closed,
        )
    return RateLimiter()


def _is_trusted_proxy(peer: str, trusted: list[str]) -> bool:
    if not trusted or peer == "unknown":
        return False
    if peer in trusted:
        return True
    try:
        peer_ip = ip_address(peer)
    except ValueError:
        return False
    for entry in trusted:
        if "/" in entry:
            try:
                if peer_ip in ip_network(entry, strict=False):
                    return True
            except ValueError:
                continue
    return False


def client_ip(request, cfg) -> str:
    """Resolve client IP, walking all X-Forwarded-For headers right-to-left only from trusted proxies."""
    peer = request.client.host if request.client else "unknown"
    if _is_trusted_proxy(peer, cfg.trusted_proxies):
        if hasattr(request.headers, "getlist"):
            xff = ",".join(request.headers.getlist("x-forwarded-for"))
        else:
            xff = request.headers.get("x-forwarded-for", "")
        if xff:
            parts = [p.strip() for p in xff.split(",") if p.strip()]
            for candidate in reversed(parts):
                try:
                    ip_address(candidate)
                except ValueError:
                    continue
                if not _is_trusted_proxy(candidate, cfg.trusted_proxies):
                    return candidate
            for candidate in reversed(parts):
                try:
                    ip_address(candidate)
                    return candidate
                except ValueError:
                    continue
    return peer


def enforce_rate_limit(request, bucket: str, limit: int, principal: str | None = None):
    cfg = request.app.state.cfg
    if not cfg.rate_limit_enabled or limit <= 0:
        return
    limiter = request.app.state.rate_limiter
    key = principal or client_ip(request, cfg)
    allowed, retry = limiter.check(bucket, key, limit)
    if not allowed:
        raise HTTPException(
            429,
            "Rate limit exceeded. Wait briefly before retrying.",
            headers={"Retry-After": str(retry)},
        )


def check_workspace_media_quota(conn, cfg, owner: str, incoming_bytes: int):
    count, used = WorkspaceRepository.media_usage(conn, owner)
    if cfg.workspace_max_media > 0 and count >= cfg.workspace_max_media:
        raise HTTPException(
            429,
            "Workspace media limit reached. Delete unused uploads before adding more.",
        )
    if cfg.workspace_storage_quota_bytes > 0 and used + incoming_bytes > cfg.workspace_storage_quota_bytes:
        raise HTTPException(
            413,
            "Workspace storage quota exceeded. Delete unused media before uploading.",
        )


def check_workspace_project_quota(conn, cfg, owner: str):
    if cfg.workspace_max_projects > 0:
        if WorkspaceRepository.project_count(conn, owner) >= cfg.workspace_max_projects:
            raise HTTPException(
                429,
                "Workspace project limit reached. Delete unused projects before creating another.",
            )


def check_workspace_active_jobs(conn, cfg, owner: str):
    if JobRepository.count_active(conn, owner) >= cfg.workspace_max_active_jobs:
        raise HTTPException(
            429,
            "Too many active jobs in this workspace. Wait for current work to finish or cancel it.",
        )


def require_ai_enabled(cfg, *, models_dir=None):
    """Keep public processing closed until both authorization and deployment are verified."""
    if cfg.deployment_profile != "public":
        return
    if not cfg.public_ai_enabled:
        raise HTTPException(503, "AI processing is disabled in public mode.")
    if not (cfg.deployment_config_id.strip() and cfg.authorization_scope.strip()):
        raise HTTPException(503, "AI processing blocked: deployment scope unavailable.")
    model_args = {} if models_dir is None else {"models_dir": models_dir}
    try:
        registry = load_release_gate_registry()
        summary = summarize_release_gates(registry)
        if summary["overall_release_status"] != "CLEARED":
            raise HTTPException(503, "AI processing blocked: outstanding release gates.")
        auth = verify_release_authorization(
            cfg.public_release_authorization,
            require_signature=True,
            require_gates=True,
            expected_evidence_snapshot_sha256=summary["evidence_snapshot_sha256"],
            expected_deployment_config_id=cfg.deployment_config_id,
            expected_scope=cfg.authorization_scope,
            **model_args,
        )
        allowed = summarize_release_gates(
            registry,
            owner_authorized=auth["authorized"] and auth.get("signature_scheme") == "ed25519",
            deployment_approved=cfg.deployment_approved,
            production_config_verified=cfg.production_config_verified,
        )["public_release_permitted"]
    except (OSError, ValueError, TypeError, KeyError) as exc:
        raise HTTPException(503, "AI processing blocked: invalid release evidence.") from exc
    if not allowed:
        raise HTTPException(503, "AI processing blocked: release approval unavailable.")
    if not public_release_eligibility(**model_args)["eligible"]:
        raise HTTPException(
            503,
            "AI processing blocked: one or more required model weights lack verified public-service licensing.",
        )
