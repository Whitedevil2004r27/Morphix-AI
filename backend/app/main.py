import asyncio
import json
import logging
import os
import time
from contextlib import asynccontextmanager, suppress
from ipaddress import ip_address

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import ValidationError
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException

from .api import detection, exports, health, jobs, media, projects, reports, session, workspace
from .config import VERSION, Settings
from .database import initialize, uid
from .services.abuse_service import build_rate_limiter, client_ip
from .services.detection_service import DetectionRunner
from .services.job_service import GenerationRunner
from .services.media_service import sweep
from .services.metrics_service import OperationalMetrics
from .services.session_service import purge_expired_workspaces
from .services.storage_backend import build_storage_backend
from .services.worker_runtime import reclaim_stale_leases

logger = logging.getLogger("morphix")
if not logger.handlers:
    logger.addHandler(logging.StreamHandler())
logger.setLevel(logging.INFO)
logger.propagate = False


def failure(request, status, message, fields=None, headers=None):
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
                    415: "invalid_media",
                    422: "validation",
                    429: "rate_limited",
                    501: "not_implemented",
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


async def janitor(cfg, metrics: OperationalMetrics | None = None):
    while True:
        await asyncio.sleep(300)
        try:
            reclaimed = await run_in_threadpool(reclaim_stale_leases, cfg)
            await run_in_threadpool(purge_expired_workspaces, cfg)
            await run_in_threadpool(sweep, cfg)
            if metrics:
                metrics.record_cleanup(reclaimed.get("reclaimed_count", 0))
        except Exception as error:
            logger.error(json.dumps({"event": "cleanup_failed", "type": type(error).__name__}))


def create_app(cfg=None):
    cfg = cfg or Settings()

    @asynccontextmanager
    async def lifespan(app):
        import cv2

        # OpenCV's pool is process-wide. Set it once before any job starts.
        # Leave CPU capacity for the codec, MediaPipe and the DirectML driver.
        local_windows = os.name == "nt" and cfg.deployment_profile == "local"
        cv2.setNumThreads(4 if local_windows and cv2.getNumberOfCPUs() >= 8 else 2)
        initialize(cfg)
        reclaim_stale_leases(cfg)
        purge_expired_workspaces(cfg)
        sweep(cfg)
        app.state.upload_slots = asyncio.Semaphore(2)
        app.state.rate_limiter = build_rate_limiter(cfg)
        app.state.storage_backend = build_storage_backend(cfg)
        app.state.metrics = getattr(app.state, "metrics", OperationalMetrics())
        app.state.draining = False
        app.state.generation_runner = GenerationRunner()
        # A single FIFO handles analysis, portraits, generation and export.
        app.state.detection_runner = DetectionRunner(
            executor=app.state.generation_runner.executor
        )
        if local_windows:
            app.state.generation_runner.shared_mesh = app.state.detection_runner.mesh
        app.state.detection_runner.recover(cfg)
        app.state.generation_runner.recover(cfg)
        from .services.export_service import ExportRunner

        app.state.exports = ExportRunner(cfg, app.state.generation_runner)
        app.state.exports.recover()
        task = asyncio.create_task(janitor(cfg, app.state.metrics))
        try:
            yield
        finally:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task
            app.state.exports.stopping.set()
            app.state.detection_runner.request_stop()
            app.state.generation_runner.shutdown()
            app.state.detection_runner.shutdown()

    api = FastAPI(
        title="Morphix AI Local API",
        version=VERSION,
        lifespan=lifespan,
        docs_url=None,
        redoc_url=None,
        openapi_url=None if cfg.deployment_profile == "public" else "/openapi.json",
    )
    api.state.cfg = cfg
    api.state.draining = False
    api.state.rate_limiter = build_rate_limiter(cfg)
    api.state.storage_backend = build_storage_backend(cfg)
    api.state.metrics = OperationalMetrics()

    if cfg.deployment_profile != "public":

        @api.get("/docs", include_in_schema=False)
        def local_docs():
            from html import escape

            from fastapi.responses import HTMLResponse

            entries = "".join(
                f"<li><code>{method.upper()} {escape(path)}</code> &mdash; {escape(op.get('summary', ''))}</li>"
                for path, methods in api.openapi()["paths"].items()
                for method, op in methods.items()
            )
            return HTMLResponse(
                f'<!doctype html><title>Morphix AI</title><h1>Local API {VERSION}</h1><a href="/openapi.json">OpenAPI schema</a><ul>{entries}</ul>'
            )

    @api.exception_handler(HTTPException)
    async def http_error(request, exc):
        return failure(request, exc.status_code, exc.detail, headers=exc.headers)

    @api.exception_handler(RequestValidationError)
    @api.exception_handler(ValidationError)
    async def validation(request, exc):
        return failure(
            request,
            422,
            "Invalid request",
            [
                {
                    "field": ".".join(
                        map(str, x["loc"][:1] if x["type"] == "extra_forbidden" else x["loc"])
                    ),
                    "type": x["type"],
                }
                for x in exc.errors()[:20]
            ],
        )

    async def conflict(request, exc):
        return failure(request, 409, "Conflicting database relationship")

    try:
        import sqlite3

        api.add_exception_handler(sqlite3.IntegrityError, conflict)
    except ModuleNotFoundError:
        pass
    try:
        import psycopg.errors

        api.add_exception_handler(psycopg.errors.IntegrityError, conflict)
    except ModuleNotFoundError:
        pass

    api.add_middleware(
        CORSMiddleware,
        allow_origins=cfg.origins,
        allow_credentials=cfg.session_cookie_enabled,
        allow_methods=["PUT", "GET", "POST", "PATCH", "DELETE"],
        allow_headers=[
            "Content-Type",
            "X-Workspace-Key",
            "X-Consent",
            "X-CSRF-Token",
            "Range",
        ],
        expose_headers=["X-Request-ID", "Content-Range", "Retry-After"],
    )

    allowed_hosts = {h.lower() for h in cfg.allowed_hosts}

    def _host_allowed(host_header: str) -> bool:
        import re

        if cfg.deployment_profile == "local":
            return bool(
                re.fullmatch(
                    r"(?:127\.0\.0\.1|localhost|\[::1\])(?::[0-9]{1,5})?", host_header, re.I
                )
            )
        if not host_header or any(ch.isspace() for ch in host_header):
            return False
        if host_header.startswith("["):
            host_only = host_header.partition("]")[0] + "]"
        else:
            host_only = host_header.partition(":")[0]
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
            upload = request.method == "POST" and request.scope["path"] == "/api/v1/media"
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
                or origin is not None
                and origin not in cfg.origins
            ):
                msg = (
                    "Local development access only"
                    if cfg.deployment_profile == "local"
                    else "Origin or host not allowed"
                )
                response = failure(request, 403, msg)
            elif api.state.draining and request.method not in ("GET", "HEAD", "OPTIONS"):
                response = failure(
                    request, 503, "Morphix is shutting down. Retry after restart."
                )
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
                    response = failure(
                        request, rl_exc.status_code, rl_exc.detail, headers=rl_exc.headers
                    )
                else:
                    if not allowed:
                        response = failure(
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
            elif not upload and (
                not length.isascii()
                or not length.isdigit()
                or len(length) > 10
                or int(length) > 65536
            ):
                response = failure(request, 413, "Request exceeds 64 KiB")
            elif not upload and request.method in ("POST", "PUT", "PATCH", "DELETE"):
                # Bound streaming JSON too, before the framework collects the whole body.
                data = bytearray()
                try:
                    async with asyncio.timeout(30):
                        async for chunk in request.stream():
                            if len(data) + len(chunk) > 65536:
                                return failure(request, 413, "Request exceeds 64 KiB")
                            data.extend(chunk)
                except TimeoutError:
                    return failure(request, 408, "Request timed out")
                request._body = bytes(data)
                response = await call_next(request)
            else:
                response = await call_next(request)
        except Exception as exc:
            logger.error(
                json.dumps({"request_id": request.state.rid, "exception": type(exc).__name__})
            )
            response = failure(request, 500, "Internal request error")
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
        logger.info(
            json.dumps(
                dict(
                    request_id=request.state.rid,
                    method=request.method
                    if request.method
                    in ("GET", "POST", "PATCH", "DELETE", "PUT", "OPTIONS", "HEAD")
                    else "other",
                    route=getattr(request.scope.get("route"), "path", "unknown"),
                    status=response.status_code,
                    duration_ms=duration_ms,
                )
            )
        )
        return response

    for module in (health, session, media, projects, detection, jobs, exports, workspace, reports):
        api.include_router(module.router, prefix="/api/v1")
    return api


app = create_app()
if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=8000, proxy_headers=False, access_log=False)
