"""Lightweight fail-closed control-plane ASGI app for ₹0 free-tier private staging.

Runs cleanly within 512 MB RAM with ZERO OpenCV, PyAV, MediaPipe, ONNX Runtime,
or NumPy dependencies. Serves anonymous workspace sessions, privacy-minimized
abuse reports, health checks, and explicitly fails closed (HTTP 503) on all
AI/media processing routes. Local Windows Studio continues to use `app.main:app`.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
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
from .services.abuse_service import build_rate_limiter, client_ip
from .services.metrics_service import OperationalMetrics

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


def create_control_plane_app(cfg: Settings | None = None) -> FastAPI:
    cfg = cfg or Settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        initialize(cfg)
        app.state.rate_limiter = build_rate_limiter(cfg)
        app.state.metrics = getattr(app.state, "metrics", OperationalMetrics())
        app.state.draining = False
        yield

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

    def _host_allowed(host_header: str) -> bool:
        if cfg.deployment_profile == "local":
            return bool(
                re.fullmatch(
                    r"(?:127\.0\.0\.1|localhost|\[::1\])(?::[0-9]{1,5})?",
                    host_header,
                    re.I,
                )
            )
        if not host_header or any(ch.isspace() for ch in host_header):
            return False
        host_only = (
            host_header.partition("]")[0] + "]"
            if host_header.startswith("[")
            else host_header.partition(":")[0]
        )
        return host_only.lower() in allowed_hosts

    @api.middleware("http")
    async def guard(request: Request, call_next):
        start = time.monotonic()
        request.state.rid = uid()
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
                or not _host_allowed(host)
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
                cfg.rate_limit_enabled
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
                try:
                    async with asyncio.timeout(15):
                        async for chunk in request.stream():
                            if len(data) + len(chunk) > 65536:
                                return _failure(request, 413, "Request exceeds 64 KiB")
                            data.extend(chunk)
                except TimeoutError:
                    return _failure(request, 408, "Request timed out")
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
        return response

    system_router = APIRouter(prefix="/api/v1", tags=["System"])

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

    for prefix in ("/media", "/detections", "/jobs", "/exports", "/system/capabilities"):
        disabled_router.add_api_route(
            prefix, _ai_disabled, methods=["GET", "POST", "PUT", "PATCH", "DELETE"]
        )
        disabled_router.add_api_route(
            f"{prefix}/{{subpath:path}}",
            _ai_disabled,
            methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        )

    api.include_router(system_router)
    api.include_router(session.router, prefix="/api/v1")
    api.include_router(reports.router, prefix="/api/v1")
    api.include_router(disabled_router)
    return api


app = create_control_plane_app()
