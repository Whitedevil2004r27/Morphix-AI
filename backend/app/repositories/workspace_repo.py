"""Workspace sessions, suspensions, retention, quotas, and abuse report persistence."""

from __future__ import annotations

from ..database import now, uid


class WorkspaceRepository:
    """Parameterized SQL operations for anonymous workspaces, quotas, and abuse reports."""

    @staticmethod
    def get_session(conn, owner: str) -> dict | None:
        row = conn.execute(
            """SELECT owner, created_at, last_seen_at, expires_at, revoked_at, csrf_token
               FROM workspaces WHERE owner=?""",
            (owner,),
        ).fetchone()
        return dict(row) if row else None

    @staticmethod
    def create_session(conn, owner: str, created_at: str, expires_at: str, csrf_token: str) -> None:
        conn.execute(
            """INSERT INTO workspaces(owner, created_at, last_seen_at, expires_at, revoked_at, csrf_token)
               VALUES(?,?,?,?,NULL,?)""",
            (owner, created_at, created_at, expires_at, csrf_token),
        )

    @staticmethod
    def ensure_session(conn, owner: str, ts: str, expires_at: str, csrf_token: str) -> dict:
        conn.execute(
            """INSERT INTO workspaces(owner, created_at, last_seen_at, expires_at, revoked_at, csrf_token)
               VALUES(?,?,?,?,NULL,?)
               ON CONFLICT(owner) DO NOTHING""",
            (owner, ts, ts, expires_at, csrf_token),
        )
        row = conn.execute(
            """SELECT owner, created_at, last_seen_at, expires_at, revoked_at, csrf_token
               FROM workspaces WHERE owner=?""",
            (owner,),
        ).fetchone()
        return dict(row)

    @staticmethod
    def touch_session(conn, owner: str, ts: str, expires_at: str) -> None:
        conn.execute(
            "UPDATE workspaces SET last_seen_at=?, expires_at=? WHERE owner=?",
            (ts, expires_at, owner),
        )

    @staticmethod
    def revoke_session(conn, owner: str, ts: str, fallback_csrf: str) -> None:
        exists = conn.execute("SELECT 1 FROM workspaces WHERE owner=?", (owner,)).fetchone()
        if exists:
            conn.execute("UPDATE workspaces SET revoked_at=? WHERE owner=?", (ts, owner))
        else:
            conn.execute(
                """INSERT INTO workspaces(owner, created_at, last_seen_at, expires_at, revoked_at, csrf_token)
                   VALUES(?,?,?,?,?,?)""",
                (owner, ts, ts, ts, ts, fallback_csrf),
            )

    @staticmethod
    def get_suspension(conn, owner: str) -> dict | None:
        row = conn.execute(
            "SELECT owner, suspended_at, reason FROM workspace_suspensions WHERE owner=?",
            (owner,),
        ).fetchone()
        return dict(row) if row else None

    @staticmethod
    def suspend_workspace(conn, owner: str, reason: str) -> dict:
        ts = now()
        clean = reason.strip()
        conn.execute(
            """INSERT INTO workspace_suspensions(owner, suspended_at, reason) VALUES(?,?,?)
               ON CONFLICT(owner) DO UPDATE SET suspended_at=excluded.suspended_at, reason=excluded.reason""",
            (owner, ts, clean),
        )
        return {"owner": owner, "suspended_at": ts, "reason": clean}

    @staticmethod
    def unsuspend_workspace(conn, owner: str) -> bool:
        cur = conn.execute("DELETE FROM workspace_suspensions WHERE owner=?", (owner,))
        return cur.rowcount > 0

    @staticmethod
    def delete_owned_data(conn, owner: str) -> None:
        for table in ("projects", "media", "workspace_retention"):
            conn.execute(f"DELETE FROM {table} WHERE owner=?", (owner,))

    @staticmethod
    def list_expired_or_revoked(conn, cutoff_iso: str) -> list[str]:
        return [
            r["owner"]
            for r in conn.execute(
                "SELECT owner FROM workspaces WHERE expires_at<=? OR revoked_at IS NOT NULL",
                (cutoff_iso,),
            ).fetchall()
        ]

    @staticmethod
    def has_owned_data(conn, owner: str) -> bool:
        return bool(
            conn.execute(
                """SELECT 1 FROM projects WHERE owner=?
                   UNION ALL SELECT 1 FROM media WHERE owner=?
                   UNION ALL SELECT 1 FROM workspace_retention WHERE owner=? LIMIT 1""",
                (owner, owner, owner),
            ).fetchone()
        )

    @staticmethod
    def media_usage(conn, owner: str) -> tuple[int, int]:
        row = conn.execute(
            "SELECT COUNT(*), coalesce(sum(size),0) FROM media WHERE owner=?", (owner,)
        ).fetchone()
        return int(row[0]), int(row[1])

    @staticmethod
    def project_count(conn, owner: str) -> int:
        return int(
            conn.execute("SELECT COUNT(*) FROM projects WHERE owner=?", (owner,)).fetchone()[0]
        )

    @staticmethod
    def get_retention_hours(conn, owner: str) -> int | None:
        row = conn.execute(
            "SELECT hours FROM workspace_retention WHERE owner=?", (owner,)
        ).fetchone()
        return int(row[0]) if row else None

    @staticmethod
    def set_retention_hours(conn, owner: str, hours: int) -> None:
        conn.execute(
            """INSERT INTO workspace_retention(owner, hours) VALUES(?,?)
               ON CONFLICT(owner) DO UPDATE SET hours=excluded.hours""",
            (owner, hours),
        )

    @staticmethod
    def create_abuse_report(
        conn,
        *,
        owner: str | None,
        category: str,
        resource_kind: str,
        resource_id: str | None,
        summary: str,
    ) -> dict:
        rid = uid()
        ts = now()
        conn.execute(
            """INSERT INTO abuse_reports(id, owner, category, resource_kind, resource_id, summary, status, created_at)
               VALUES(?,?,?,?,?,?,'open',?)""",
            (rid, owner, category, resource_kind, resource_id, summary.strip(), ts),
        )
        return {"id": rid, "status": "open", "created_at": ts}

    @staticmethod
    def list_abuse_reports(conn, *, status: str | None = None, limit: int = 100) -> list[dict]:
        if status:
            rows = conn.execute(
                """SELECT id, category, resource_kind, resource_id, status, created_at
                   FROM abuse_reports WHERE status=? ORDER BY created_at DESC LIMIT ?""",
                (status, limit),
            ).fetchall()
        else:
            rows = conn.execute(
                """SELECT id, category, resource_kind, resource_id, status, created_at
                   FROM abuse_reports ORDER BY created_at DESC LIMIT ?""",
                (limit,),
            ).fetchall()
        return [dict(r) for r in rows]

    @staticmethod
    def triage_abuse_report(
        conn, report_id: str, *, status: str, action: str, notes: str = ""
    ) -> dict | None:
        row = conn.execute("SELECT id FROM abuse_reports WHERE id=?", (report_id,)).fetchone()
        if not row:
            return None
        ts = now()
        conn.execute("UPDATE abuse_reports SET status=? WHERE id=?", (status, report_id))
        aid = uid()
        conn.execute(
            "INSERT INTO abuse_report_actions(id, report_id, action, notes, created_at) VALUES(?,?,?,?,?)",
            (aid, report_id, action, notes.strip(), ts),
        )
        return {"id": report_id, "status": status, "action_id": aid, "updated_at": ts}
