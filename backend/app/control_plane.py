"""Lightweight fail-closed control-plane ASGI app for ₹0 free-tier private staging.

Runs cleanly within 512 MB RAM with ZERO OpenCV, PyAV, MediaPipe, ONNX Runtime,
or NumPy dependencies. Serves anonymous workspace sessions, privacy-minimized
abuse reports, health/liveness checks, optional fail-closed private staging
authorization (Edge Secret + Cloudflare Access RS256 JWT), and explicitly fails
closed (HTTP 503) on all AI/media processing routes. Local Windows Studio
continues to use `app.main:app`.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from contextlib import asynccontextmanager
from ipaddress import ip_address

from fastapi import APIRouter, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import ValidationError
from starlette.exceptions import HTTPException

from .api import reports, session
from .config import VERSION, Settings
from .database import db, initialize, uid
from .db_adapter import close_postgres_pools
from .services.abuse_service import build_rate_limiter, client_ip
from .services.metrics_service import OperationalMetrics
from .services.staging_auth import StagingAuthVerifier

logger = logging.getLogger("morphix.control_plane")
if not logger.handlers:
    logger.addHandler(logging.StreamHandler())
logger.setLevel(logging.INFO)
logger.propagate = False


def _failure(request: Request, status: int, message: str, fields=None, headers=None):
    return JSONResponse(
        {
            "error": {
                "code": {
                    400: "bad_request",
                    401: "workspace_required",
                    403: "forbidden",
                    404: "not_found",
                    408: "request_timeout",
                    409: "conflict",
                    413: "too_large",
                    422: "validation",
                    429: "rate_limited",
                    503: "service_unavailable",
                }.get(status, "request_failed"),
                "message": message,
                "fields": fields or [],
                "request_id": request.state.rid,
            }
        },
        status_code=status,
        headers=headers,
    )


def _parse_host_header(host_header: str) -> str | None:
    """Validate `Host` header syntax (`host[:port]` with port 1..65535) and return lowercase host."""
    if not host_header or any(ch.isspace() for ch in host_header):
        return None
    if host_header.startswith("["):
        host_part, sep, rest = host_header.partition("]")
        if not sep:
            return None
        host_only = f"{host_part}]"
        if rest:
            if not rest.startswith(":") or not rest[1:].isascii() or not rest[1:].isdigit():
                return None
            port = int(rest[1:])
            if not (1 <= port <= 65535):
                return None
        return host_only.lower()
    if ":" in host_header:
        host_only, _, port_str = host_header.partition(":")
        if (
            not host_only
            or not port_str.isascii()
            or not port_str.isdigit()
            or not (1 <= int(port_str) <= 65535)
        ):
            return None
        return host_only.lower()
    return host_header.lower()


def create_control_plane_app(cfg: Settings | None = None) -> FastAPI:
    cfg = cfg or Settings()
    staging_auth = StagingAuthVerifier(cfg)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        await asyncio.to_thread(initialize, cfg)
        if getattr(app.state, "rate_limiter", None) is None:
            app.state.rate_limiter = build_rate_limiter(cfg)
        app.state.metrics = getattr(app.state, "metrics", OperationalMetrics())
        app.state.draining = False
        try:
            yield
        finally:
            app.state.draining = True
            close_postgres_pools()

    api = FastAPI(
        title="Morphix AI Control Plane API",
        version=VERSION,
        lifespan=lifespan,
        docs_url=None,
        redoc_url=None,
        openapi_url=None if cfg.deployment_profile == "public" else "/openapi.json",
    )
    api.state.cfg = cfg
    api.state.draining = False
    api.state.rate_limiter = build_rate_limiter(cfg)
    api.state.metrics = OperationalMetrics()
    api.state.staging_auth = staging_auth

    @api.exception_handler(HTTPException)
    async def http_error(request: Request, exc: HTTPException):
        return _failure(request, exc.status_code, exc.detail, headers=exc.headers)

    @api.exception_handler(RequestValidationError)
    @api.exception_handler(ValidationError)
    async def validation_error(request: Request, exc):
        return _failure(
            request,
            422,
            "Invalid request",
            [
                {
                    "field": ".".join(
                        map(
                            str,
                            x["loc"][:1] if x["type"] == "extra_forbidden" else x["loc"],
                        )
                    ),
                    "type": x["type"],
                }
                for x in exc.errors()[:20]
            ],
        )

    try:
        import psycopg  # type: ignore[import-not-found]
        from psycopg_pool import PoolTimeout  # type: ignore[import-not-found]

        @api.exception_handler(psycopg.errors.IntegrityError)
        async def pg_integrity_error(request: Request, _exc):
            return _failure(request, 409, "Resource conflict")

        @api.exception_handler(psycopg.OperationalError)
        @api.exception_handler(PoolTimeout)
        async def pg_unavailable_error(request: Request, _exc):
            return _failure(
                request,
                503,
                "Database temporarily unavailable. Retry shortly.",
                headers={"Retry-After": "3"},
            )
    except ImportError:
        pass

    api.add_middleware(
        CORSMiddleware,
        allow_origins=cfg.origins,
        allow_credentials=cfg.session_cookie_enabled,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        allow_headers=[
            "Content-Type",
            "X-Workspace-Key",
            "X-Consent",
            "X-CSRF-Token",
        ],
        expose_headers=["X-Request-ID", "Retry-After"],
    )

    allowed_hosts = {h.lower() for h in cfg.allowed_hosts}
    loopback_hosts = {"127.0.0.1", "localhost", "[::1]"}

    def _host_allowed(host_header: str, *, allow_loopback: bool = False) -> bool:
        host_only = _parse_host_header(host_header)
        if host_only is None:
            return False
        if cfg.deployment_profile == "local":
            return host_only in loopback_hosts
        if allow_loopback and host_only in loopback_hosts:
            return True
        return host_only in allowed_hosts

    @api.middleware("http")
    async def guard(request: Request, call_next):
        start = time.monotonic()
        request.state.rid = uid()
        is_livez = request.url.path == "/api/v1/livez" and request.method in ("GET", "HEAD")
        try:
            try:
                local = bool(request.client and ip_address(request.client.host).is_loopback)
            except ValueError:
                local = False

            host = request.headers.get("host", "")
            length = request.headers.get("content-length", "0")
            origin = request.headers.get("origin")
            peer_ok = local if cfg.deployment_profile == "local" else True

            if (
                not peer_ok
                or not _host_allowed(host, allow_loopback=(is_livez and local))
                or any(
                    len(request.headers.getlist(k)) > 1
                    for k in (
                        "host",
                        "origin",
                        "x-workspace-key",
                        "x-consent",
                        "x-csrf-token",
                        "content-length",
                    )
                )
                or (request.headers.get("sec-fetch-site") == "cross-site" and not origin)
                or (origin is not None and origin not in cfg.origins)
            ):
                response = _failure(request, 403, "Origin or host not allowed")
            elif api.state.draining and request.method not in ("GET", "HEAD", "OPTIONS"):
                response = _failure(request, 503, "Service shutting down. Retry shortly.")
            elif (
                not is_livez
                and cfg.rate_limit_enabled
                and cfg.rate_limit_requests_per_min > 0
                and request.method != "OPTIONS"
            ):
                try:
                    allowed, retry = api.state.rate_limiter.check(
                        "global", client_ip(request, cfg), cfg.rate_limit_requests_per_min
                    )
                except HTTPException as rl_exc:
                    response = _failure(
                        request, rl_exc.status_code, rl_exc.detail, headers=rl_exc.headers
                    )
                else:
                    if not allowed:
                        response = _failure(
                            request,
                            429,
                            "Rate limit exceeded. Wait briefly before retrying.",
                            headers={"Retry-After": str(retry)},
                        )
                    else:
                        response = None
            else:
                response = None

            if (
                response is None
                and not is_livez
                and request.method != "OPTIONS"
                and staging_auth.enabled
            ):
                auth_res = await asyncio.to_thread(staging_auth.verify_request, request)
                if not auth_res.ok:
                    response = _failure(request, auth_res.status_code, auth_res.message)

            if response is not None:
                pass
            elif (
                not length.isascii()
                or not length.isdigit()
                or len(length) > 10
                or int(length) > 65536
            ):
                response = _failure(request, 413, "Request exceeds 64 KiB")
            elif request.method in ("POST", "PUT", "PATCH", "DELETE"):
                data = bytearray()
                stream_error = None
                try:
                    async with asyncio.timeout(15):
                        async for chunk in request.stream():
                            if len(data) + len(chunk) > 65536:
                                stream_error = _failure(request, 413, "Request exceeds 64 KiB")
                                break
                            data.extend(chunk)
                except TimeoutError:
                    stream_error = _failure(request, 408, "Request timed out")
                if stream_error is not None:
                    response = stream_error
                else:
                    request._body = bytes(data)
                    response = await call_next(request)
            else:
                response = await call_next(request)
        except Exception as exc:
            logger.error(
                json.dumps({"request_id": request.state.rid, "exception": type(exc).__name__})
            )
            response = _failure(request, 500, "Internal request error")

        response.headers["Content-Security-Policy"] = (
            "default-src 'none'; frame-ancestors 'none'; base-uri 'none'"
        )
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Permissions-Policy"] = (
            "camera=(), microphone=(), geolocation=(), payment=(), usb=()"
        )
        response.headers["Cross-Origin-Resource-Policy"] = (
            "same-site" if cfg.deployment_profile == "public" else "cross-origin"
        )
        if cfg.deployment_profile == "public":
            response.headers["Strict-Transport-Security"] = (
                "max-age=63072000; includeSubDomains"
            )
        response.headers["X-Request-ID"] = request.state.rid
        duration_ms = round((time.monotonic() - start) * 1000, 1)
        api.state.metrics.record_request(response.status_code, duration_ms)
        if not is_livez or response.status_code >= 400:
            logger.info(
                json.dumps(
                    {
                        "event": "http_request",
                        "request_id": request.state.rid,
                        "method": request.method,
                        "path": request.url.path,
                        "status": response.status_code,
                        "duration_ms": duration_ms,
                    }
                )
            )
        return response

    system_router = APIRouter(prefix="/api/v1", tags=["System"])

    @system_router.api_route("/livez", methods=["GET", "HEAD"])
    def livez():
        """DB-free, secret-free liveness probe for Render/Docker healthchecks."""
        return {"status": "ok"}

    @system_router.get("/health")
    def health(request: Request):
        with db(request.app.state.cfg) as c:
            c.execute("SELECT id FROM projects LIMIT 1")
        return {
            "status": "ok",
            "version": VERSION,
            "mode": "control_plane",
            "deployment_profile": request.app.state.cfg.deployment_profile,
            "database": "ok",
            "ai_available": False,
            "public_release_eligible": False,
            "abuse_reporting": request.app.state.cfg.abuse_reporting_enabled,
        }

    # Explicit fail-closed 503 on all heavy AI/media routes in control-plane mode.
    disabled_router = APIRouter(prefix="/api/v1", tags=["Disabled"])

    async def _ai_disabled():
        raise HTTPException(
            503,
            "AI and media processing are disabled on this private control-plane instance. "
            "Use the local Windows Studio for inference.",
        )

    disabled_methods = ["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE"]
    for prefix in ("/media", "/detections", "/jobs", "/exports", "/system/capabilities"):
        disabled_router.add_api_route(prefix, _ai_disabled, methods=disabled_methods)
        disabled_router.add_api_route(
            f"{prefix}/{{subpath:path}}",
            _ai_disabled,
            methods=disabled_methods,
        )

    api.include_router(system_router)
    api.include_router(session.router, prefix="/api/v1")
    api.include_router(reports.router, prefix="/api/v1")
    api.include_router(disabled_router)
    return api


app = create_control_plane_app()
