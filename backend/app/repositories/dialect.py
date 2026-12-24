"""Dialect-aware SQL builders isolating SQLite vs. PostgreSQL differences.

Standard ANSI SQL (`ON CONFLICT (...) DO UPDATE / DO NOTHING`, `RETURNING`,
`COALESCE`) is used directly across repositories so both engines share the same
statements wherever possible. Only constructs whose syntax genuinely diverges
between SQLite and PostgreSQL live here.
"""

from __future__ import annotations

_VALID_QUEUE_TABLES = ("detection_jobs", "generation_jobs", "exports")


def sql_delete_jobs_referencing_media(dialect: str = "sqlite") -> str:
    """Return parameterized SQL deleting generation_jobs referencing `media_id`
    either as `video_id` or inside `assignments_json[*].reference_id`.
    """
    if dialect == "postgresql":
        return """DELETE FROM generation_jobs
                  WHERE video_id=%s OR EXISTS (
                      SELECT 1
                      FROM jsonb_array_elements(generation_jobs.assignments_json) AS elem
                      WHERE elem->>'reference_id'=%s
                  )"""
    if dialect == "sqlite":
        return """DELETE FROM generation_jobs
                  WHERE video_id=? OR EXISTS (
                      SELECT 1
                      FROM json_each(generation_jobs.assignments_json)
                      WHERE json_extract(value,'$.reference_id')=?
                  )"""
    raise ValueError(f"Unsupported SQL dialect: {dialect}")


def sql_next_queued_job(table: str, dialect: str = "sqlite") -> str:
    """Return SQL selecting the oldest unclaimed queued job for durable workers."""
    if table not in _VALID_QUEUE_TABLES:
        raise ValueError(f"Unsupported queue table: {table}")
    if dialect == "postgresql":
        return f"""SELECT id, owner FROM {table}
                   WHERE state='queued'
                   ORDER BY created_at ASC
                   FOR UPDATE SKIP LOCKED
                   LIMIT 1"""
    if dialect == "sqlite":
        return f"""SELECT j.id, j.owner FROM {table} j
                   LEFT JOIN worker_leases l
                     ON l.job_id=j.id AND l.job_kind=? AND l.expires_at>?
                   WHERE j.state='queued' AND l.job_id IS NULL
                   ORDER BY j.created_at ASC
                   LIMIT 1"""
    raise ValueError(f"Unsupported SQL dialect: {dialect}")
