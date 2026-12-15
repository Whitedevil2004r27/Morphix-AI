import asyncio
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response
from fastapi.responses import FileResponse
from starlette.concurrency import run_in_threadpool
from starlette.formparsers import MultiPartException, MultiPartParser

from ..database import db, uid
from ..services.detection_service import cleanup_thumbnails
from ..services.media_service import commit_upload, detach, discard, path_for, record
from ..utils.access import consent, workspace

router = APIRouter(prefix="/media", tags=["Media"])


class LimitedParser(MultiPartParser):
    """Stop a file part before spooling more than its declared policy limit."""

    def __init__(self, *args, limit, **kwargs):
        super().__init__(*args, **kwargs)
        self.limit = limit
        self.total = 0
        self.finished = False
        self.header_bytes = 0

    def _count_header(self, start, end):
        self.header_bytes += end - start
        if self.header_bytes > 16384:
            raise MultiPartException("Multipart headers too large")

    def on_header_field(self, data, start, end):
        self._count_header(start, end)
        super().on_header_field(data, start, end)

    def on_header_value(self, data, start, end):
        self._count_header(start, end)
        super().on_header_value(data, start, end)

    def on_part_data(self, data, start, end):
        self.total += end - start
        if self.total > self.limit:
            raise MultiPartException("too_large")
        super().on_part_data(data, start, end)

    def on_end(self):
        self.finished = True
        super().on_end()


def transfer(file, path):
    with path.open("xb") as out:
        while block := file.read(1024 * 1024):
            out.write(block)


@router.post(
    "",
    status_code=201,
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {
                "multipart/form-data": {
                    "schema": {
                        "type": "object",
                        "required": ["file"],
                        "properties": {"file": {"type": "string", "format": "binary"}},
                    }
                }
            },
        }
    },
)
async def upload(
    request: Request,
    kind: Literal["video", "reference"],
    x_consent: Literal["true"] | None = Header(None),
    owner: str = Depends(workspace),
):
    """One file per request. Explicit permission requires X-Consent: true."""
    consent(x_consent == "true")
    cfg = request.app.state.cfg
    limit = cfg.video_limit if kind == "video" else cfg.reference_limit
    if (
        request.headers.get("content-type", "").split(";")[0].strip().lower()
        != "multipart/form-data"
    ):
        raise HTTPException(415, "Use multipart/form-data")
    length = request.headers.get("content-length", "0")
    if not length.isdigit() or len(length) > 18 or int(length) > limit + 65536:
        raise HTTPException(413, "Upload too large")

    async def bounded():
        count = 0
        async for part in request.stream():
            count += len(part)
            if count > limit + 65536:
                raise MultiPartException("too_large")
            yield part

    tmp = cfg.storage / "temporary" / uid()
    if tmp.parent.resolve() != tmp.parent:
        raise HTTPException(400, "Unsafe temporary path")
    async with request.app.state.upload_slots:
        parser = LimitedParser(
            request.headers, bounded(), max_files=1, max_fields=0, limit=limit
        )
        try:
            try:
                async with asyncio.timeout(900):
                    form = await parser.parse()
            except TimeoutError:
                raise HTTPException(408, "Upload timed out") from None
            except (MultiPartException, ValueError) as e:
                if getattr(e, "message", "") == "too_large":
                    raise HTTPException(413, "Upload too large") from None
                raise HTTPException(400, "Malformed multipart body") from None
            file = form.get("file")
            if not parser.finished or not file or not file.size:
                raise HTTPException(422, "One complete nonempty file is required")
            await run_in_threadpool(transfer, file.file, tmp)
            return await run_in_threadpool(commit_upload, cfg, owner, kind, tmp)
        finally:
            for f in parser._files_to_close_on_error:
                f.close()
            tmp.unlink(missing_ok=True)


@router.get("/{id}")
def get_media(
    id: UUID, request: Request, content: bool = False, owner: str = Depends(workspace)
):
    cfg = request.app.state.cfg
    with db(cfg) as c:
        data = record(c, owner, id)
    if not content:
        return data
    path = path_for(cfg, id, data["kind"])
    if not path.is_file():
        raise HTTPException(404, "Media unavailable")
    return FileResponse(
        path, media_type=data["mime"], headers={"Content-Disposition": "attachment"}
    )


@router.delete("/{id}", status_code=204)
def delete_media(id: UUID, request: Request, owner: str = Depends(workspace)):
    cfg = request.app.state.cfg
    with db(cfg, True) as c:
        data = record(c, owner, id)
        path = path_for(cfg, id, data["kind"])
        det_ids = [
            r[0]
            for r in c.execute(
                "SELECT id FROM detection_jobs WHERE video_id=? AND owner=?", (str(id), owner)
            ).fetchall()
        ]
        detach(c, str(id))
    discard([path])
    cleanup_thumbnails(cfg, det_ids)
    return Response(status_code=204)
