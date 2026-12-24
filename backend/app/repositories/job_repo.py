"""Background job query, fenced lease, staged publication, and heartbeat repository."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from ..database import now
from .dialect import sql_next_queued_job

_KIND_TO_TABLE = {
    "detection": "detection_jobs",
    "generation": "generation_jobs",
    "export": "exports",
}


class JobRepository:
    """Parameterized SQL operations for job counts, fenced leases, heartbeats, and staged outputs."""

    @staticmethod
    def count_active(conn, owner: str | None = None) -> int:
        total = 0
        for table in ("generation_jobs", "detection_jobs", "exports"):
            if owner is None:
                row = conn.execute(
                    f"""SELECT COUNT(*) FROM {table}
                        WHERE state NOT IN ('completed','cancelled','failed','expired','missing','corrupt')"""
                ).fetchone()
            else:
                row = conn.execute(
                    f"""SELECT COUNT(*) FROM {table} WHERE owner=?
                        AND state NOT IN ('completed','cancelled','failed','expired','missing','corrupt')""",
                    (owner,),
                ).fetchone()
            total += int(row[0])
        return total

    @staticmethod
    def acquire_fenced_lease(
        conn, *, job_kind: str, job_id: str, worker_id: str, ttl_seconds: int = 120
    ) -> int | None:
        """Atomically claim or steal an expired lease and return its monotonic fence_token."""
        ts = now()
        exp = (datetime.now(UTC) + timedelta(seconds=ttl_seconds)).isoformat()
        existing = conn.execute(
            "SELECT worker_id, expires_at FROM worker_leases WHERE job_kind=? AND job_id=?",
            (job_kind, job_id),
        ).fetchone()
        if existing is not None:
            if existing["worker_id"] != worker_id and existing["expires_at"] > ts:
                return None
            conn.execute(
                """UPDATE worker_leases SET worker_id=?, leased_at=?, heartbeat_at=?, expires_at=?
                   WHERE job_kind=? AND job_id=?""",
                (worker_id, ts, ts, exp, job_kind, job_id),
            )
        else:
            conn.execute(
                """INSERT INTO worker_leases(job_kind, job_id, worker_id, leased_at, heartbeat_at, expires_at)
                   VALUES(?,?,?,?,?,?)""",
                (job_kind, job_id, worker_id, ts, ts, exp),
            )
        fence_row = conn.execute(
            """INSERT INTO worker_lease_fences(job_kind, job_id, fence_token, updated_at)
               VALUES(?,?,1,?)
               ON CONFLICT(job_kind, job_id) DO UPDATE
               SET fence_token=worker_lease_fences.fence_token + 1, updated_at=excluded.updated_at
               RETURNING fence_token""",
            (job_kind, job_id, ts),
        ).fetchone()
        return int(fence_row[0])

    @staticmethod
    def acquire_lease(
        conn, *, job_kind: str, job_id: str, worker_id: str, ttl_seconds: int = 120
    ) -> bool:
        """Backward-compatible bool wrapper around `acquire_fenced_lease`."""
        return (
            JobRepository.acquire_fenced_lease(
                conn,
                job_kind=job_kind,
                job_id=job_id,
                worker_id=worker_id,
                ttl_seconds=ttl_seconds,
            )
            is not None
        )

    @staticmethod
    def current_fence_token(conn, *, job_kind: str, job_id: str) -> int | None:
        row = conn.execute(
            "SELECT fence_token FROM worker_lease_fences WHERE job_kind=? AND job_id=?",
            (job_kind, job_id),
        ).fetchone()
        return int(row[0]) if row else None

    @staticmethod
    def renew_lease(
        conn,
        *,
        job_kind: str,
        job_id: str,
        worker_id: str,
        ttl_seconds: int = 120,
        fence_token: int | None = None,
    ) -> bool:
        if fence_token is not None:
            cur_fence = JobRepository.current_fence_token(conn, job_kind=job_kind, job_id=job_id)
            if cur_fence != fence_token:
                return False
        ts = now()
        exp = (datetime.now(UTC) + timedelta(seconds=ttl_seconds)).isoformat()
        cur = conn.execute(
            """UPDATE worker_leases SET heartbeat_at=?, expires_at=?
               WHERE job_kind=? AND job_id=? AND worker_id=?""",
            (ts, exp, job_kind, job_id, worker_id),
        )
        return cur.rowcount > 0

    @staticmethod
    def release_lease(conn, *, job_kind: str, job_id: str, worker_id: str | None = None) -> int:
        if worker_id is not None:
            cur = conn.execute(
                "DELETE FROM worker_leases WHERE job_kind=? AND job_id=? AND worker_id=?",
                (job_kind, job_id, worker_id),
            )
        else:
            cur = conn.execute(
                "DELETE FROM worker_leases WHERE job_kind=? AND job_id=?", (job_kind, job_id)
            )
        return cur.rowcount

    @staticmethod
    def claim_next_queued_job(
        conn,
        *,
        job_kind: str,
        worker_id: str,
        ttl_seconds: int = 120,
        dialect: str | None = None,
    ) -> dict | None:
        """Atomically claim the oldest unclaimed queued job of `job_kind` with a monotonic fence token."""
        eff_dialect = dialect or getattr(conn, "dialect", "sqlite")
        table = _KIND_TO_TABLE[job_kind]
        sql = sql_next_queued_job(table, eff_dialect)
        ts = now()
        row = (
            conn.execute(sql, (job_kind, ts)).fetchone()
            if eff_dialect == "sqlite"
            else conn.execute(sql).fetchone()
        )
        if not row:
            return None
        jid, owner = row["id"], row["owner"]
        fence = JobRepository.acquire_fenced_lease(
            conn, job_kind=job_kind, job_id=jid, worker_id=worker_id, ttl_seconds=ttl_seconds
        )
        if fence is None:
            return None
        return {"job_kind": job_kind, "job_id": jid, "owner": owner, "fence_token": fence}

    @staticmethod
    def record_publication_stage(
        conn,
        *,
        job_kind: str,
        job_id: str,
        owner: str,
        fence_token: int,
        storage_key: str,
        sha256: str,
        state: str,
    ) -> None:
        ts = now()
        conn.execute(
            """INSERT INTO published_outputs(job_kind, job_id, owner, fence_token, storage_key, sha256, state, updated_at)
               VALUES(?,?,?,?,?,?,?,?)
               ON CONFLICT(job_kind, job_id) DO UPDATE SET
                   fence_token=excluded.fence_token,
                   storage_key=excluded.storage_key,
                   sha256=excluded.sha256,
                   state=excluded.state,
                   updated_at=excluded.updated_at""",
            (job_kind, job_id, owner, fence_token, storage_key, sha256, state, ts),
        )

    @staticmethod
    def get_publication_record(conn, *, job_kind: str, job_id: str) -> dict | None:
        row = conn.execute(
            "SELECT * FROM published_outputs WHERE job_kind=? AND job_id=?",
            (job_kind, job_id),
        ).fetchone()
        return dict(row) if row else None

    @staticmethod
    def list_expired_leases(conn, cutoff_iso: str | None = None) -> list[dict]:
        ts = cutoff_iso or now()
        return [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM worker_leases WHERE expires_at<=? ORDER BY expires_at ASC", (ts,)
            ).fetchall()
        ]

    @staticmethod
    def operational_metrics(conn) -> dict:
        """Privacy-safe operational counts (never includes owner keys, titles, or IDs)."""
        counts = {}
        for table in ("detection_jobs", "generation_jobs", "exports"):
            rows = conn.execute(
                f"SELECT state, COUNT(*) AS n FROM {table} GROUP BY state"
            ).fetchall()
            counts[table] = {r["state"]: int(r["n"]) for r in rows}
        pub_rows = conn.execute(
            "SELECT state, COUNT(*) AS n FROM published_outputs GROUP BY state"
        ).fetchall()
        return {
            "active_jobs_total": JobRepository.count_active(conn),
            "jobs_by_state": counts,
            "published_outputs_by_state": {r["state"]: int(r["n"]) for r in pub_rows},
            "active_leases": int(
                conn.execute("SELECT COUNT(*) FROM worker_leases WHERE expires_at>?", (now(),)).fetchone()[0]
            ),
            "expired_leases": int(
                conn.execute("SELECT COUNT(*) FROM worker_leases WHERE expires_at<=?", (now(),)).fetchone()[0]
            ),
            "workspaces_total": int(conn.execute("SELECT COUNT(*) FROM workspaces").fetchone()[0]),
            "workspaces_suspended": int(
                conn.execute("SELECT COUNT(*) FROM workspace_suspensions").fetchone()[0]
            ),
            "projects_total": int(conn.execute("SELECT COUNT(*) FROM projects").fetchone()[0]),
            "media_total": int(conn.execute("SELECT COUNT(*) FROM media").fetchone()[0]),
            "media_bytes_total": int(
                conn.execute("SELECT coalesce(sum(size),0) FROM media").fetchone()[0]
            ),
            "open_abuse_reports": int(
                conn.execute("SELECT COUNT(*) FROM abuse_reports WHERE status='open'").fetchone()[0]
            ),
        }
