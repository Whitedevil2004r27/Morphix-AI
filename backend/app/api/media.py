import asyncio
from typing import Literal
from uuid import UUID

import av
from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response
from fastapi.responses import FileResponse
from starlette.concurrency import run_in_threadpool
from starlette.formparsers import MultiPartException, MultiPartParser

from ..database import db, uid
from ..services.abuse_service import enforce_rate_limit
from ..services.detection_service import cleanup_thumbnails
from ..services.media_service import commit_upload, detach, discard, path_for, record, sweep
from ..utils.access import consent, workspace

router = APIRouter(prefix="/media", tags=["Media"])


class LimitedParser(MultiPartParser):
    """Stop a file part before spooling more than its declared policy limit."""

    def __init__(self, *args, limit, folder, **kwargs):
        self.folder = folder
        self.expected_type = None
        super().__init__(*args, **kwargs)
        self.limit = limit
        self.total = 0
        self.finished = False
        self.header_bytes = 0

    def on_headers_finished(self):
        # Starlette initially provides an empty in-memory spool. Replace before writing
        # any bytes to keep rollover inside the private store. Drop all supplied names.
        from tempfile import SpooledTemporaryFile

        super().on_headers_finished()
        upload = self._current_part.file
        if upload is not None:
            upload.file.close()
            # Typed browser clients must supply a matching supported extension.
            # Opaque v1 streams are extensionless by contract and identified by decoding.
            name = upload.filename or ""
            if name != "media" and upload.content_type not in (
                None,
                "application/octet-stream",
            ):
                suffix = name.rpartition(".")[2].lower()
                self.expected_type = {
                    "png": "image/png",
                    "jpg": "image/jpeg",
                    "jpeg": "image/jpeg",
                    "webp": "image/webp",
                    "mp4": "video/mp4",
                    "mov": "video/quicktime",
                    "webm": "video/webm",
                }.get(suffix)
                if (
                    not self.expected_type
                    or "." not in name
                    or any(ch in "/\\:" or ord(ch) < 32 for ch in name)
                ):
                    raise MultiPartException("invalid_filename")
            upload.filename = "media"
            upload.file = SpooledTemporaryFile(max_size=self.spool_max_size, dir=self.folder)
            self._files_to_close_on_error[-1] = upload.file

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
    enforce_rate_limit(request, "upload", cfg.rate_limit_uploads_per_min, principal=owner)
    limit = cfg.video_limit if kind == "video" else cfg.reference_limit
    if (
        request.headers.get("content-type", "").split(";")[0].strip().lower()
        != "multipart/form-data"
    ):
        raise HTTPException(415, "Use multipart/form-data")
    length = request.headers.get("content-length", "0")
    if (
        not length.isascii()
        or not length.isdigit()
        or len(length) > 18
        or int(length) > limit + 65536
    ):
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
    import shutil

    if request.app.state.upload_slots.locked():
        raise HTTPException(429, "Two uploads are already running. Retry shortly.")
    if (
        shutil.disk_usage(tmp.parent).free
        < 2 * min(int(length) or limit, limit) + 128 * 1024**2
    ):
        raise HTTPException(507, "Free disk space before uploading.")
    async with request.app.state.upload_slots:
        parser = LimitedParser(
            request.headers,
            bounded(),
            max_files=1,
            max_fields=0,
            limit=limit,
            folder=tmp.parent,
        )
        try:
            try:
                async with asyncio.timeout(900):
                    form = await parser.parse()
            except TimeoutError:
                raise HTTPException(408, "Upload timed out") from None
            except (MultiPartException, ValueError) as e:
                if getattr(e, "message", "") == "invalid_filename":
                    raise HTTPException(415, "Use a plain supported media filename.") from None
                if getattr(e, "message", "") == "too_large":
                    raise HTTPException(413, "Upload too large") from None
                raise HTTPException(400, "Malformed multipart body") from None
            file = form.get("file")
            if not parser.finished or not file or not file.size:
                raise HTTPException(422, "One complete nonempty file is required")
            await run_in_threadpool(transfer, file.file, tmp)
            return await run_in_threadpool(
                commit_upload, cfg, owner, kind, tmp, parser.expected_type
            )
        except OSError as exc:
            if exc.errno == 28:
                raise HTTPException(
                    507, "Insufficient storage. Free disk space and retry the upload."
                ) from None
            raise
        finally:
            for f in parser._files_to_close_on_error:
                f.close()
            tmp.unlink(missing_ok=True)


@router.get("/{id}")
def get_media(
    id: UUID,
    request: Request,
    content: bool = False,
    clock: bool = False,
    owner: str = Depends(workspace),
):
    cfg = request.app.state.cfg
    with db(cfg) as c:
        data = record(c, owner, id)
    if clock:
        if data["kind"] != "video":
            raise HTTPException(422, "Select video media.")
        try:
            with av.open(str(path_for(cfg, id, "video"))) as container:
                stream = container.streams.video[0]
                times = []
                for pkt in container.demux(stream):
                    if pkt.pts is not None:
                        times.append(pkt.pts)
                    if len(times) > 120000:
                        raise HTTPException(413, "Frame index exceeds local limit.")
                origin = (
                    stream.start_time
                    if stream.start_time is not None
                    else min(times, default=0)
                )
                return [
                    round(float((t - origin) * stream.time_base), 7)
                    for t in sorted(set(times))
                    if t >= origin
                ]
        except (OSError, av.FFmpegError, IndexError) as exc:
            raise HTTPException(422, "Video timing unavailable.") from exc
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
    sweep(cfg)
    return Response(status_code=204)
