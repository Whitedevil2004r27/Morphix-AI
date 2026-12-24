"""Private, restart-safe delivery jobs on the generation executor."""

import json
import threading
import time
from datetime import UTC, datetime, timedelta

import av
from fastapi import HTTPException

from ..database import db, now, uid
from ..engine.export import check_space, description, digest, encode, verified_digest
from ..engine.renderer import CancelledError
from .media_service import discard, path_for, record
from .project_service import get as project
from .project_service import require_grant

FINAL = ("completed", "cancelled", "failed", "expired", "missing", "corrupt")


def owned(c, owner, eid):
    row = c.execute("SELECT * FROM exports WHERE id=? AND owner=?", (eid, owner)).fetchone()
    if not row:
        raise HTTPException(404, "Export not found")
    return row


def authorized(c, cfg, owner, jid):
    job = c.execute(
        "SELECT * FROM generation_jobs WHERE id=? AND owner=?", (jid, owner)
    ).fetchone()
    if not job:
        raise HTTPException(404, "Generation not found")
    if (
        job["state"] != "completed"
        or not job["replaced_frames"]
        or job["output_media_id"] != jid
    ):
        raise HTTPException(409, "Generate a completed AI preview before export.")
    require_grant(c, owner, jid)
    p = project(c, owner, job["project_id"])
    snapshot = c.execute(
        "SELECT settings FROM generation_inputs WHERE job_id=?", (jid,)
    ).fetchone()
    if snapshot and json.loads(snapshot[0]) != p["settings"]:
        raise HTTPException(409, "Transformation changed. Generate a new preview.")
    if not p["consent"]:
        raise HTTPException(403, "Project consent required.")
    if (
        not p["assignments"]
        or p["video_id"] != job["video_id"]
        or p["assignments"] != json.loads(job["assignments_json"])
        or p["start"] != job["start_sec"]
        or p["end"] != job["end_sec"]
    ):
        raise HTTPException(
            409, "Project media, tracks or trim changed. Generate a new preview."
        )

    def verify(mid, kind):
        item = record(c, owner, mid, kind)
        path = path_for(cfg, mid, kind)
        if (
            not path.is_file()
            or path.stat().st_size != item["size"]
            or not c.execute(
                "SELECT 1 FROM consent_records WHERE owner=? AND media_id=? AND accepted=TRUE",
                (owner, mid),
            ).fetchone()
        ):
            raise HTTPException(409, "Source media or permission unavailable.")
        return item["expires_at"]

    expires = verify(job["video_id"], "video")
    for a in p["assignments"]:
        expires = min(expires, verify(a["reference_id"], "reference"))
        choice = c.execute(
            """SELECT r.analysis FROM reference_choices r,face_tracks t JOIN detection_jobs d ON d.id=t.detection_id
        WHERE r.media_id=? AND r.face_index=? AND d.id=? AND d.state='completed' AND d.video_id=? AND d.owner=? AND t.owner=? AND t.track_id=?""",
            (
                a["reference_id"],
                a["face_index"],
                job["detection_id"],
                job["video_id"],
                owner,
                owner,
                a["track_id"],
            ),
        ).fetchone()
        if (
            a["detection_id"] != job["detection_id"]
            or not choice
            or not json.loads(choice[0]).get("valid")
        ):
            raise HTTPException(409, "Validate the selected face and portrait again.")
    return job, p["name"], expires


def change(c, eid, state, done, elapsed, error=None):
    stamp = now()
    c.execute(
        "UPDATE exports SET state=?,frames_done=?,elapsed_ms=?,error=?,updated_at=? WHERE id=?",
        (state, done, round(elapsed, 2), error, stamp, eid),
    )
    c.execute(
        "INSERT INTO export_events(export_id,state,frames_done,created_at) VALUES(?,?,?,?)",
        (eid, state, done, stamp),
    )


class ExportRunner:
    def __init__(self, cfg, runner):
        self.cfg = cfg
        self.runner = runner
        self.stopping = threading.Event()

    def path(self, eid):
        return self.runner.output_path(self.cfg, eid)

    def recover(self):
        with db(self.cfg, True) as c:
            for row in c.execute("SELECT * FROM exports").fetchall():
                eid = row["id"]
                out = self.path(eid)
                discard([out.with_suffix(".part.mp4")])
                if row["state"] not in FINAL:
                    discard([out])
                    change(
                        c,
                        eid,
                        "cancelled" if row["cancel"] else "failed",
                        row["frames_done"],
                        row["elapsed_ms"],
                        "Interrupted during shutdown. Retry from the completed generation.",
                    )

    def public(self, row):
        d = dict(row)
        meta = json.loads(d.pop("details"))
        meta.pop("sha256", None)
        d.update(meta)
        d.pop("owner")
        d["output"] = json.loads(d.pop("options"))
        d["name"] = (
            d["project_name"]
            + " · "
            + d["output"]["resolution"]
            + " · "
            + d["output"]["quality"]
        )
        d["cancel_requested"] = bool(d.pop("cancel"))
        if d["state"] == "completed":
            path = self.path(row["id"])
            if d["expires_at"] <= now():
                d["state"] = "expired"
            elif not path.is_file():
                d["state"] = "missing"
            elif path.stat().st_size != d["size_bytes"]:
                d["state"] = "corrupt"
        d["progress"] = d["frames_done"] / max(1, d["frames"])
        d["fps"] = (
            round(d["frames_done"] * 1000 / d["elapsed_ms"], 2)
            if d["elapsed_ms"] and d["frames_done"]
            else None
        )
        d["eta_seconds"] = (
            round((d["frames"] - d["frames_done"]) / d["fps"], 1)
            if d["state"] == "encoding"
            and d["frames_done"] >= 24
            and d["elapsed_ms"] >= 1000
            and d["fps"]
            else None
        )
        return d

    def get(self, owner, eid):
        with db(self.cfg) as c:
            return self.public(owned(c, owner, eid))

    def submit(self, owner, jid, options):
        src = self.path(jid)
        key = json.dumps(options, sort_keys=True)
        with db(self.cfg) as c:
            job, name, expiry = authorized(c, self.cfg, owner, jid)
            candidates = c.execute(
                "SELECT * FROM exports WHERE owner=? AND job_id=? AND options=? AND state='completed' ORDER BY created_at DESC LIMIT 1",
                (owner, jid, key),
            ).fetchall()
        for old in candidates:
            data = self.public(old)
            if (
                data["state"] == "completed"
                and digest(self.path(old["id"])) == json.loads(old["details"])["sha256"]
            ):
                return {**data, "reused": True}
        if not src.is_file():
            raise HTTPException(410, "Preview expired. Generate it again.")
        benchmark = json.loads(job["benchmark"] or "{}")
        try:
            meta = description(src, options)
            if meta["frames"] != job["frames_done"] or (
                benchmark.get("output_size_bytes")
                and src.stat().st_size != benchmark["output_size_bytes"]
            ):
                raise ValueError("Master size or frame count changed.")
            check_space(src.parent, src.stat().st_size)
        except (av.FFmpegError, OSError) as exc:
            raise HTTPException(409, "Cannot read preview. Generate it again.") from exc
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc
        if bool(job["audio_preserved"]) != bool(meta["audio"]) and options["preserve_audio"]:
            raise HTTPException(409, "Master audio mismatch.")
        meta.update(
            preset=json.loads(job["settings_json"]).get("quality_preset", "balanced"),
            replaced_frames=job["replaced_frames"],
            skipped_frames=job["skipped_frames"],
            device="CPU · file copy" if meta["passthrough"] else "CPU · libx264",
            generation_device=job["active_device"],
            audio_note=job["audio_note"] if options["preserve_audio"] else "Audio disabled",
            restoration_rejected=benchmark.get("restoration_rejected", 0),
        )
        eid = uid()
        stamp = now()
        expiry = min(
            expiry, (datetime.now(UTC) + timedelta(hours=self.cfg.retention_hours)).isoformat()
        )
        with db(self.cfg, True) as c:
            authorized(c, self.cfg, owner, jid)
            active = c.execute(
                "SELECT * FROM exports WHERE state NOT IN ('completed','cancelled','failed','corrupt','missing','expired')"
            ).fetchall()
            for other in active:
                if (
                    other["owner"] == owner
                    and other["job_id"] == jid
                    and other["options"] == key
                    and not other["cancel"]
                ):
                    return self.public(other)
            from .abuse_service import check_workspace_active_jobs

            if len(active) >= 4:
                raise HTTPException(429, "Export queue is full.")
            check_workspace_active_jobs(c, self.cfg, owner)
            c.execute(
                """INSERT INTO exports(id,owner,job_id,project_name,options,details,state,created_at,updated_at,expires_at)
                        VALUES(?,?,?,?,?,?,'queued',?,?,?)""",
                (eid, owner, jid, name, key, json.dumps(meta), stamp, stamp, expiry),
            )
            c.execute("INSERT INTO export_grants VALUES(?,?)", (eid, stamp))
            change(c, eid, "queued", 0, 0)
        self.runner.enqueue_export(self.run, owner, eid)
        return self.get(owner, eid)

    def run(self, owner, eid):
        start = time.monotonic()
        last = 0
        done = 0
        try:
            out = self.path(eid)
            tmp = out.with_suffix(".part.mp4")
            if tmp.is_symlink() or tmp.resolve() != tmp:
                raise ValueError("Unsafe temporary path")
        except (HTTPException, OSError, ValueError):
            with db(self.cfg, True) as c:
                if c.execute(
                    "SELECT 1 FROM exports WHERE id=? AND owner=?", (eid, owner)
                ).fetchone():
                    change(c, eid, "failed", 0, 0, "Check private output storage and retry.")
            return

        def elapsed():
            return (time.monotonic() - start) * 1000

        def check(row):
            if row["cancel"] or self.stopping.is_set():
                raise CancelledError()
            if row["expires_at"] <= now():
                raise ValueError("Source expired.")

        def cancel():
            nonlocal last
            if self.stopping.is_set():
                return True
            if time.monotonic() - last > 0.1:
                last = time.monotonic()
                with db(self.cfg) as c:
                    check(owned(c, owner, eid))
            return False

        def emit(stage, count):
            nonlocal done
            done = count
            with db(self.cfg, True) as c:
                row = owned(c, owner, eid)
                check(row)
                change(c, eid, stage, count, elapsed())

        try:
            emit("validating", 0)
            with db(self.cfg) as c:
                row = owned(c, owner, eid)
                job, _, _ = authorized(c, self.cfg, owner, row["job_id"])
            src = self.path(job["id"])
            sha = json.loads(job["benchmark"] or "{}").get("sha256")
            if sha and digest(src, cancel) != sha:
                raise ValueError("Master integrity check failed.")
            meta = json.loads(row["details"])
            result = encode(src, tmp, json.loads(row["options"]), meta, emit, cancel)
            with db(self.cfg, True) as c:
                check(owned(c, owner, eid))
                authorized(c, self.cfg, owner, job["id"])
                tmp.replace(out)
                c.execute(
                    "UPDATE exports SET details=? WHERE id=?",
                    (json.dumps({**meta, **result}), eid),
                )
                change(c, eid, "completed", meta["frames"], elapsed())
        except Exception as exc:
            discard([tmp, out])
            with db(self.cfg, True) as c:
                row = c.execute("SELECT cancel FROM exports WHERE id=?", (eid,)).fetchone()
                if not row:
                    return
                stopped = (
                    row["cancel"]
                    or isinstance(exc, CancelledError)
                    and not self.stopping.is_set()
                )
                reason = "Export interrupted or invalid media. Check the preview and retry."
                if type(exc) is ValueError and str(exc).startswith("Insufficient storage"):
                    reason = str(exc)
                change(
                    c,
                    eid,
                    "cancelled" if stopped else "failed",
                    done,
                    elapsed(),
                    None if stopped else reason,
                )

    def download(self, owner, eid):
        with db(self.cfg) as c:
            row = owned(c, owner, eid)
            if row["state"] != "completed":
                raise HTTPException(409, "Export not ready.")
            if self.public(row)["state"] != "completed":
                raise HTTPException(410, "File missing, expired or damaged.")
            authorized(c, self.cfg, owner, row["job_id"])
        path = self.path(eid)
        if verified_digest(path) != json.loads(row["details"])["sha256"]:
            with db(self.cfg, True) as c:
                owned(c, owner, eid)
                change(
                    c,
                    eid,
                    "corrupt",
                    row["frames_done"],
                    row["elapsed_ms"],
                    "File integrity failed. Retry export.",
                )
            raise HTTPException(410, "File integrity failed.")
        return path
