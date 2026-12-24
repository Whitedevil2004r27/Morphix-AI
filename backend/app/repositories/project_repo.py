"""Project, consent grant, and assignment repository."""

from __future__ import annotations

import json


class ProjectRepository:
    """Parameterized SQL operations for owner-scoped projects and consent grants."""

    @staticmethod
    def list_by_owner(conn, owner: str, *, limit: int = 50, offset: int = 0) -> list[dict]:
        rows = conn.execute(
            """SELECT id, name, video_id, created_at, updated_at
               FROM projects WHERE owner=? ORDER BY updated_at DESC LIMIT ? OFFSET ?""",
            (owner, limit, offset),
        ).fetchall()
        return [dict(r) for r in rows]

    @staticmethod
    def get_owned(conn, owner: str, project_id: str) -> dict | None:
        row = conn.execute(
            "SELECT * FROM projects WHERE id=? AND owner=?", (project_id, owner)
        ).fetchone()
        if not row:
            return None
        data = dict(row)
        data.pop("owner", None)
        for key, table in (("settings", "transformation_configs"), ("output", "export_configs")):
            cfg_row = conn.execute(
                f"SELECT settings FROM {table} WHERE project_id=?", (project_id,)
            ).fetchone()
            data[key] = json.loads(cfg_row[0]) if cfg_row else {}
        data["assignments"] = [
            dict(r)
            for r in conn.execute(
                """SELECT f.track_id, f.reference_id, s.detection_id, s.face_index
                   FROM face_assignments f
                   LEFT JOIN assignment_sources s ON f.id=s.assignment_id
                   WHERE f.project_id=? ORDER BY f.created_at, f.id""",
                (project_id,),
            ).fetchall()
        ]
        data["consent"] = bool(
            conn.execute(
                "SELECT 1 FROM consent_records WHERE project_id=? AND owner=? AND accepted=TRUE",
                (project_id, owner),
            ).fetchone()
        )
        return data

    @staticmethod
    def revoke_project_consent(conn, owner: str, project_id: str) -> int:
        cur = conn.execute(
            "DELETE FROM consent_records WHERE project_id=? AND owner=?", (project_id, owner)
        )
        return cur.rowcount

    @staticmethod
    def has_valid_generation_grant(conn, owner: str, job_id: str) -> bool:
        row = conn.execute(
            """SELECT g.grant_id FROM generation_grants g
               JOIN generation_jobs j ON j.id=g.job_id
               WHERE g.job_id=? AND j.owner=? AND g.grant_id IS NOT NULL""",
            (job_id, owner),
        ).fetchone()
        return row is not None
