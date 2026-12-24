import json

from fastapi import HTTPException

from ..database import db, now, uid
from ..schemas.contracts import Project
from ..utils.access import consent
from .abuse_service import check_workspace_project_quota
from .media_service import detach, discard, output_path, path_for, record


def get(c, owner, pid):
    row = c.execute("SELECT * FROM projects WHERE id=? AND owner=?", (pid, owner)).fetchone()
    if not row:
        raise HTTPException(404, "Project not found")
    data = dict(row)
    data.pop("owner")
    for key, table in (("settings", "transformation_configs"), ("output", "export_configs")):
        data[key] = json.loads(
            c.execute(f"SELECT settings FROM {table} WHERE project_id=?", (pid,)).fetchone()[0]
        )
    data["assignments"] = [
        dict(r)
        for r in c.execute(
            "SELECT f.track_id,f.reference_id,s.detection_id,s.face_index FROM face_assignments f LEFT JOIN assignment_sources s ON f.id=s.assignment_id WHERE f.project_id=? ORDER BY f.created_at, f.id",
            (pid,),
        )
    ]
    data["consent"] = bool(
        c.execute("SELECT 1 FROM consent_records WHERE project_id=?", (pid,)).fetchone()
    )
    return data


def save(cfg, owner, payload, pid=None):
    with db(cfg, True) as c:
        if pid:
            old = get(c, owner, pid)
            values = {k: old[k] for k in Project.model_fields}
            patch = payload.model_dump(mode="json", exclude_unset=True)
            if patch == {"consent": False}:
                # A withdrawal may only remove this owner's grant, never edit the snapshot.
                c.execute(
                    "DELETE FROM consent_records WHERE project_id=? AND owner=?",
                    (pid, owner),
                )
                return get(c, owner, pid)
            if {"video_id", "assignments"} & patch.keys() and patch.get(
                "video_id", old["video_id"]
            ):
                consent(patch.get("consent"))
            if "video_id" in patch and patch["video_id"] != old["video_id"]:
                values.update(start=0, end=None, assignments=[], consent=False)
            for k in ("settings", "output"):
                if k in patch:
                    patch[k] = {**old[k], **patch[k]}
            project = Project.model_validate({**values, **patch})
        else:
            check_workspace_project_quota(c, cfg, owner)
            project = payload
            pid = uid()
        v = str(project.video_id) if project.video_id else None
        if v:
            consent(project.consent)
            video = record(c, owner, v, "video")
            if project.start >= video["duration"] or (
                project.end is not None and project.end > video["duration"] + 0.001
            ):
                raise HTTPException(422, "Trim exceeds video duration")
        linked = {}
        for a in project.assignments:
            record(c, owner, a.reference_id, "reference")
            if a.track_id not in ("sample-0", "sample-1"):
                if a.detection_id is None:
                    match = c.execute(
                        """SELECT d.id FROM detection_jobs d JOIN face_tracks t ON d.id=t.detection_id
                    WHERE d.owner=? AND d.video_id=? AND t.track_id=? AND d.state='completed' LIMIT 2""",
                        (owner, v, a.track_id),
                    ).fetchall()
                else:
                    match = c.execute(
                        """SELECT d.id FROM detection_jobs d JOIN face_tracks t ON d.id=t.detection_id
                    WHERE d.owner=? AND d.video_id=? AND t.track_id=? AND d.state='completed'
                    AND d.id=? LIMIT 2""",
                        (owner, v, a.track_id, str(a.detection_id)),
                    ).fetchall()
                if len(match) != 1:
                    raise HTTPException(
                        422, "Select a track from a matching completed detection"
                    )
                choice = c.execute(
                    "SELECT analysis FROM reference_choices WHERE media_id=? AND face_index=?",
                    (str(a.reference_id), a.face_index if a.face_index is not None else -1),
                ).fetchone()
                if not choice or not json.loads(choice[0])["valid"]:
                    raise HTTPException(422, "Validate the selected portrait face first")
                linked[a.track_id] = (match[0][0], a.face_index or 0)

        if (
            len({did for did, _ in linked.values()}) > 1
            or linked
            and len(linked) != len(project.assignments)
        ):
            raise HTTPException(422, "Use tracks from one detection only")
        ts = now()
        c.execute(
            """INSERT INTO projects VALUES(?,?,?,?,?,?,?,?)
            ON CONFLICT(id) DO UPDATE SET name=excluded.name,video_id=excluded.video_id,
            start=excluded.start,"end"=excluded."end",updated_at=excluded.updated_at""",
            (pid, owner, project.name, v, project.start, project.end, ts, ts),
        )
        for table, config in (
            ("transformation_configs", project.settings),
            ("export_configs", project.output),
        ):
            c.execute(
                f"""INSERT INTO {table}(project_id, settings, updated_at) VALUES(?,?,?)
                    ON CONFLICT(project_id) DO UPDATE SET settings=excluded.settings, updated_at=excluded.updated_at""",
                (pid, config.model_dump_json(), ts),
            )
        c.execute("DELETE FROM face_assignments WHERE project_id=?", (pid,))
        for a in project.assignments:
            aid = uid()
            c.execute(
                "INSERT INTO face_assignments VALUES(?,?,?,?,?,?)",
                (aid, pid, owner, a.track_id, str(a.reference_id), ts),
            )
            if a.track_id in linked:
                c.execute(
                    "INSERT INTO assignment_sources VALUES(?,?,?)", (aid, *linked[a.track_id])
                )
        if not v or "consent" in payload.model_fields_set:
            c.execute("DELETE FROM consent_records WHERE project_id=?", (pid,))
            if v and project.consent:
                c.execute(
                    "INSERT INTO consent_records VALUES(?,?,NULL,?,TRUE,?)",
                    (uid(), owner, pid, ts),
                )
        return get(c, owner, pid)


def delete(cfg, owner, pid):
    paths = []
    with db(cfg, True) as c:
        data = get(c, owner, pid)
        ids = {data["video_id"], *(a["reference_id"] for a in data["assignments"])} - {None}
        for row in c.execute(
            "SELECT id FROM generation_jobs WHERE project_id=? AND owner=? UNION ALL SELECT e.id FROM exports e JOIN generation_jobs g ON g.id=e.job_id WHERE g.project_id=? AND e.owner=?",
            (pid, owner, pid, owner),
        ).fetchall():
            out_file = output_path(cfg, row[0])
            if out_file.is_file() and not out_file.is_symlink():
                paths.append(out_file)
        c.execute("DELETE FROM projects WHERE id=?", (pid,))
        cleanup = []
        for mid in ids:
            if c.execute(
                "SELECT 1 FROM projects WHERE video_id=? UNION SELECT 1 FROM face_assignments WHERE reference_id=?",
                (mid, mid),
            ).fetchone():
                continue
            kind = c.execute(
                "SELECT kind FROM media WHERE id=? AND owner=?", (mid, owner)
            ).fetchone()[0]
            paths.append(path_for(cfg, mid, kind))
            cleanup.extend(
                r[0]
                for r in c.execute("SELECT id FROM detection_jobs WHERE video_id=?", (mid,))
            )
            detach(c, mid)
    from .detection_service import cleanup_thumbnails

    cleanup_thumbnails(cfg, cleanup)
    discard(paths)


def require_grant(c, owner, jid):
    if not c.execute(
        """SELECT 1 FROM generation_grants g JOIN consent_records r ON r.id=g.grant_id
        JOIN generation_jobs j ON g.job_id=j.id
        WHERE g.job_id=? AND r.project_id=j.project_id AND j.owner=? AND r.owner=j.owner AND r.accepted=TRUE""",
        (jid, owner),
    ).fetchone():
        raise HTTPException(403, "Permission changed. Review assignments and generate again.")
