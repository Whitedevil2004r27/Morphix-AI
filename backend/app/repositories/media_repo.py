"""Media metadata and expiry repository."""

from __future__ import annotations

from ..database import now
from .dialect import sql_delete_jobs_referencing_media


class MediaRepository:
    """Parameterized SQL operations for owner-scoped media records."""

    @staticmethod
    def delete_jobs_referencing_media(conn, media_id: str, *, dialect: str | None = None) -> int:
        eff_dialect = dialect or getattr(conn, "dialect", "sqlite")
        sql = sql_delete_jobs_referencing_media(eff_dialect)
        cur = conn.execute(sql, (str(media_id), str(media_id)))
        return cur.rowcount

    @staticmethod
    def get_active(conn, owner: str, media_id: str, *, kind: str | None = None) -> dict | None:
        row = conn.execute(
            "SELECT * FROM media WHERE id=? AND owner=? AND expires_at>?",
            (str(media_id), owner, now()),
        ).fetchone()
        if not row or (kind and row["kind"] != kind):
            return None
        return dict(row)

    @staticmethod
    def has_consent(conn, owner: str, media_id: str) -> bool:
        return bool(
            conn.execute(
                "SELECT 1 FROM consent_records WHERE media_id=? AND owner=? AND accepted=TRUE",
                (str(media_id), owner),
            ).fetchone()
        )

    @staticmethod
    def list_expired(conn, cutoff_iso: str | None = None) -> list[tuple[str, str]]:
        ts = cutoff_iso or now()
        return [
            (r[0], r[1])
            for r in conn.execute(
                "SELECT id, kind FROM media WHERE expires_at<=?", (ts,)
            ).fetchall()
        ]
