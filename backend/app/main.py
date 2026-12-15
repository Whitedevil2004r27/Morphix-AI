import asyncio
import json
import logging
import sqlite3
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

from .api import detection, exports, health, jobs, media, projects
from .config import Settings
from .database import initialize, uid
from .services.detection_service import DetectionRunner
from .services.job_service import GenerationRunner
from .services.media_service import sweep

logger = logging.getLogger("morphix")
if not logger.handlers:
    logger.addHandler(logging.StreamHandler())
logger.setLevel(logging.INFO)
logger.propagate = False


def failure(request, status, message, fields=None):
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
                    501: "not_implemented",
                }.get(status, "request_failed"),
                "message": message,
                "fields": fields or [],
                "request_id": request.state.rid,
            }
        },
        status_code=status,
    )


async def janitor(cfg):
    while True:
        await asyncio.sleep(300)
        try:
            await run_in_threadpool(sweep, cfg)
        except Exception as error:
            logger.error(json.dumps({"event": "cleanup_failed", "type": type(error).__name__}))


def create_app(cfg=None):
    cfg = cfg or Settings()

    @asynccontextmanager
    async def lifespan(app):
        initialize(cfg)
        sweep(cfg)
        app.state.upload_slots = asyncio.Semaphore(2)
        app.state.detection_runner = DetectionRunner()
        app.state.detection_runner.recover(cfg)
        app.state.generation_runner = GenerationRunner()
        app.state.generation_runner.recover(cfg)
        task = asyncio.create_task(janitor(cfg))
        try:
            yield
        finally:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task
            app.state.generation_runner.shutdown()
            app.state.detection_runner.shutdown()

    api = FastAPI(title="Morphix AI Local API", version="2.3", lifespan=lifespan)
    api.state.cfg = cfg

    @api.exception_handler(HTTPException)
    async def http_error(request, exc):
        return failure(request, exc.status_code, exc.detail)

    @api.exception_handler(RequestValidationError)
    @api.exception_handler(ValidationError)
    async def validation(request, exc):
        return failure(
            request,
            422,
            "Invalid request",
            [
                {"field": ".".join(map(str, x["loc"])), "type": x["type"]}
                for x in exc.errors()[:20]
            ],
        )

    @api.exception_handler(sqlite3.IntegrityError)
    async def conflict(request, exc):
        return failure(request, 409, "Conflicting database relationship")

    @api.middleware("http")
    async def guard(request: Request, call_next):
        start = time.monotonic()
        request.state.rid = uid()
        try:
            try:
                local = bool(request.client and ip_address(request.client.host).is_loopback)
            except ValueError:
                local = False
            host = request.url.hostname
            origin = request.headers.get("origin")
            if (
                not local
                or host not in ("127.0.0.1", "localhost", "::1")
                or origin is not None
                and origin not in cfg.origins
            ):
                response = failure(request, 403, "Local development access only")
            else:
                response = await call_next(request)
        except Exception as exc:
            logger.error(
                json.dumps({"request_id": request.state.rid, "exception": type(exc).__name__})
            )
            response = failure(request, 500, "Internal request error")
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Request-ID"] = request.state.rid
        logger.info(
            json.dumps(
                dict(
                    request_id=request.state.rid,
                    method=request.method,
                    route=getattr(request.scope.get("route"), "path", "unknown"),
                    status=response.status_code,
                    duration_ms=round((time.monotonic() - start) * 1000, 1),
                )
            )
        )
        return response

    api.add_middleware(
        CORSMiddleware,
        allow_origins=cfg.origins,
        allow_methods=["GET", "POST", "PATCH", "DELETE"],
        allow_headers=["Content-Type", "X-Workspace-Key", "X-Consent", "Range"],
        expose_headers=["X-Request-ID", "Content-Range"],
    )
    for module in (health, media, projects, detection, jobs, exports):
        api.include_router(module.router, prefix="/api/v1")
    return api


app = create_app()
if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=8000, proxy_headers=False, access_log=False)
