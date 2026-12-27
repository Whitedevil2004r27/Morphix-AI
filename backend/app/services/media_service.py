import logging
import math
import os
import shutil
import time
from datetime import UTC, datetime, timedelta
from uuid import UUID

from fastapi import HTTPException

from ..database import db, now, uid
from ..repositories import MediaRepository
from .abuse_service import check_workspace_media_quota


def output_path(cfg, jid):
    root = cfg.storage / "outputs"
    target = root / f"{UUID(str(jid))}.mp4"
    if root.resolve() != root or target.is_symlink() or target.resolve() != target:
        raise HTTPException(400, "Unsafe output path")
    return target


def path_for(cfg, mid, kind):
    folder = cfg.storage / ("uploads" if kind == "video" else "references")
    target = folder / str(UUID(str(mid)))
    if folder.resolve() != folder or target.is_symlink() or target.resolve().parent != folder:
        raise HTTPException(400, "Unsafe media location")
    return target


def inspect_file(path, kind, max_duration=7200):
    try:
        if kind == "reference":
            from PIL import Image

            with Image.open(path, formats=["JPEG", "PNG", "WEBP"]) as image:
                w, h = image.size
                if w * h > 40000000 or getattr(image, "is_animated", False):
                    raise ValueError()
                mime = Image.MIME[image.format]
                image.verify()
            with Image.open(path, formats=["JPEG", "PNG", "WEBP"]) as image:
                image.load()
            return mime, w, h, None, None, False
        import av

        with path.open("rb") as stream:
            head = stream.read(4096)
            stream.seek(0)
            if head.startswith(b"\x1aE\xdf\xa3") and b"\x42\x82\x84webm" in head:
                fmt, mime = "matroska", "video/webm"
            elif head[4:8] == b"ftyp" and head[8:12] in (
                b"qt  ",
                b"isom",
                b"iso2",
                b"iso3",
                b"iso4",
                b"iso5",
                b"iso6",
                b"iso7",
                b"iso8",
                b"mp41",
                b"mp42",
                b"avc1",
                b"M4V ",
                b"dash",
                b"MSNV",
            ):
                fmt = "mov"
                mime = "video/quicktime" if head[8:12] == b"qt  " else "video/mp4"
            elif head[4:8] in (b"moov", b"mdat", b"wide"):
                fmt, mime = "mov", "video/quicktime"
            else:
                raise ValueError()
            with av.open(
                stream, format=fmt, options={"protocol_whitelist": "pipe", "enable_drefs": "0"}
            ) as container:
                video = container.streams.video[0]
                duration = float(
                    container.duration / av.time_base
                    if container.duration
                    else video.duration * video.time_base
                )
                fps = float(video.average_rate or video.guessed_rate)
                if (
                    not all(math.isfinite(v) and v > 0 for v in (duration, fps))
                    or not 0 < video.width * video.height <= 33554432
                    or duration * fps > 120000
                    or fps > 240
                    or duration > max_duration
                ):
                    raise ValueError()
                video.thread_count = 2
                frame = next(container.decode(video))
                if frame.width * frame.height > 33554432:
                    raise ValueError()
                return (
                    mime,
                    frame.width,
                    frame.height,
                    duration,
                    fps,
                    bool(container.streams.audio),
                )
    except Exception as exc:
        raise HTTPException(415, "Invalid, unsupported or undecodable media") from exc


def record(c, owner, mid, kind=None):
    row = c.execute(
        "SELECT * FROM media WHERE id=? AND owner=? AND expires_at>?", (str(mid), owner, now())
    ).fetchone()
    if not row or kind and row["kind"] != kind:
        raise HTTPException(404, "Media not found for this workspace and type")
    if not c.execute(
        "SELECT 1 FROM consent_records WHERE media_id=? AND owner=? AND accepted=TRUE",
        (str(mid), owner),
    ).fetchone():
        raise HTTPException(403, "Media permission unavailable.")
    item = dict(row)
    item.pop("owner")
    item["has_audio"] = bool(item["has_audio"])
    return item


def commit_upload(cfg, owner, kind, tmp, expected_type=None):
    mime, w, h, duration, fps, audio = inspect_file(
        tmp, kind, max_duration=cfg.max_video_duration_seconds
    )
    if expected_type and mime != expected_type:
        raise HTTPException(415, "File extension does not match the media content.")
    mid = uid()
    target = path_for(cfg, mid, kind)
    with db(cfg) as c:
        pref = c.execute(
            "SELECT hours FROM workspace_retention WHERE owner=?", (owner,)
        ).fetchone()
    hours = min(cfg.retention_hours, pref[0]) if pref else cfg.retention_hours
    expiry = (datetime.now(UTC) + timedelta(hours=hours)).isoformat()
    file_size = tmp.stat().st_size
    try:
        with db(cfg, True) as c:
            check_workspace_media_quota(c, cfg, owner, file_size)
            c.execute(
                "INSERT INTO media VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    mid,
                    owner,
                    kind,
                    mime,
                    file_size,
                    w,
                    h,
                    duration,
                    fps,
                    audio,
                    now(),
                    expiry,
                ),
            )
            if kind == "reference":
                c.execute("INSERT INTO reference_photographs VALUES(?,?)", (mid, now()))
            c.execute(
                "INSERT INTO consent_records VALUES(?,?,?,NULL,TRUE,?)",
                (uid(), owner, mid, now()),
            )
            os.replace(tmp, target)
            return record(c, owner, mid)
    except BaseException:
        target.unlink(missing_ok=True)
        raise


def detach(c, mid):
    # An older render can reference a portrait no longer assigned in its project.
    MediaRepository.delete_jobs_referencing_media(c, mid)
    affected = [
        r[0]
        for r in c.execute(
            "SELECT id FROM projects WHERE video_id=? UNION SELECT project_id FROM face_assignments WHERE reference_id=?",
            (mid, mid),
        )
    ]
    for pid in affected:
        # Drop derivatives as well as permission when an input is removed.
        c.execute("DELETE FROM generation_jobs WHERE project_id=?", (pid,))
        c.execute("DELETE FROM consent_records WHERE project_id=?", (pid,))
        c.execute("UPDATE projects SET updated_at=? WHERE id=?", (now(), pid))
    c.execute(
        "DELETE FROM face_assignments WHERE project_id IN (SELECT id FROM projects WHERE video_id=?)",
        (mid,),
    )
    c.execute('UPDATE projects SET video_id=NULL,start=0,"end"=NULL WHERE video_id=?', (mid,))
    c.execute("DELETE FROM media WHERE id=?", (mid,))


def discard(paths):
    for p in paths:
        try:
            p.unlink(missing_ok=True)
        except OSError:
            logging.getLogger("morphix").warning("deferred_file_cleanup")


def sweep(cfg):
    paths = []
    with db(cfg, True) as c:
        for mid, kind in c.execute(
            "SELECT id,kind FROM media WHERE expires_at<=?", (now(),)
        ).fetchall():
            paths.append(path_for(cfg, mid, kind))
            detach(c, mid)
        for folder in ("temporary", "uploads", "references"):
            base = cfg.storage / folder
            if base.resolve() != base:
                continue
            for p in base.iterdir():
                try:
                    if p.is_symlink() or not p.is_file() or str(UUID(p.name)) != p.name:
                        continue
                    if folder == "temporary":
                        if p.stat().st_mtime < time.time() - 3600:
                            paths.append(p)
                    elif not c.execute("SELECT 1 FROM media WHERE id=?", (p.name,)).fetchone():
                        paths.append(p)
                except (ValueError, FileNotFoundError):
                    continue
        thumb_root = cfg.storage / "outputs" / "thumbnails"
        if (
            thumb_root.is_dir()
            and not thumb_root.is_symlink()
            and thumb_root.resolve() == thumb_root
        ):
            for d in thumb_root.iterdir():
                try:
                    if (
                        d.is_symlink()
                        or d.resolve() != d
                        or not d.is_dir()
                        or str(UUID(d.name)) != d.name
                    ):
                        continue
                    if not c.execute(
                        "SELECT 1 FROM detection_jobs WHERE id=?", (d.name,)
                    ).fetchone():
                        shutil.rmtree(d, ignore_errors=True)
                except (ValueError, FileNotFoundError):
                    continue
        out_root = cfg.storage / "outputs"
        if out_root.is_dir() and not out_root.is_symlink() and out_root.resolve() == out_root:
            cutoff = time.time() - cfg.retention_hours * 3600
            for f in out_root.iterdir():
                try:
                    if f.is_symlink() or not f.is_file() or f.suffix != ".mp4":
                        continue
                    stem = f.stem.removesuffix(".part")
                    if str(UUID(stem)) != stem:
                        continue
                    expired = f.stat().st_mtime < cutoff
                    exists = c.execute(
                        "SELECT 1 FROM generation_jobs WHERE id=? UNION ALL SELECT 1 FROM exports WHERE id=? AND expires_at>?",
                        (stem, stem, now()),
                    ).fetchone()
                    if f.stem.endswith(".part"):
                        active = c.execute(
                            """SELECT 1 FROM generation_jobs WHERE id=? AND state NOT IN ('failed','cancelled','completed')
                            UNION ALL SELECT 1 FROM exports WHERE id=? AND state NOT IN ('failed','cancelled','completed','expired','missing','corrupt')""",
                            (stem, stem),
                        ).fetchone()
                        if not active:
                            paths.append(f)
                        continue
                    if expired or not exists:
                        paths.append(f)
                except (ValueError, FileNotFoundError):
                    continue
    discard(paths)
