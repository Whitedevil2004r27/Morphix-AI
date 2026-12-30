"""Dialect-aware database connection adapter supporting SQLite (default) and PostgreSQL 16.

SQLite remains the default, zero-dependency local database (Schema 31).
PostgreSQL runtime support activates automatically when `MORPHIX_DATABASE_URL` uses a
`postgresql://` or `postgres://` DSN and `psycopg` + `psycopg_pool` are installed.
Credentials are never logged or exposed in error messages.
"""

from __future__ import annotations

import json
import re
import threading
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit
from uuid import UUID

# Shared dependency order for SQLite exports and PostgreSQL schema checks.
ORDERED_TABLES: tuple[str, ...] = (
    "workspaces",
    "workspace_suspensions",
    "workspace_retention",
    "media",
    "reference_photographs",
    "reference_analyses",
    "reference_choices",
    "projects",
    "transformation_configs",
    "export_configs",
    "consent_records",
    "detection_jobs",
    "detection_details",
    "detection_events",
    "detection_clocks",
    "face_tracks",
    "face_track_frames",
    "source_frames",
    "face_assignments",
    "assignment_sources",
    "jobs",
    "job_events",
    "generation_jobs",
    "generation_inputs",
    "generation_events",
    "generation_grants",
    "exports",
    "export_events",
    "export_grants",
    "worker_leases",
    "worker_lease_fences",
    "published_outputs",
    "abuse_reports",
    "abuse_report_actions",
)

# Tables whose PostgreSQL schema omits legacy Phase 2.1 tables (`jobs`, `job_events`).
PG_TABLES: tuple[str, ...] = tuple(t for t in ORDERED_TABLES if t not in ("jobs", "job_events"))

def detect_dialect(database_url: str | None) -> str:
    if not database_url:
        return "sqlite"
    scheme = urlsplit(database_url).scheme.lower()
    if scheme in ("postgresql", "postgres"):
        return "postgresql"
    if scheme == "sqlite":
        return "sqlite"
    raise ValueError(f"Unsupported database scheme: {scheme or 'empty'}")


def redact_dsn(database_url: str | None) -> str:
    """Return a log-safe representation of a database URL with password stripped."""
    if not database_url:
        return "sqlite:///<local-private-storage>/metadata.sqlite3"
    u = urlsplit(database_url)
    host = u.hostname or "localhost"
    port = f":{u.port}" if u.port else ""
    user = f"{u.username}:***@" if u.username else ""
    return f"{u.scheme}://{user}{host}{port}{u.path}"


def translate_qmark_to_pyformat(sql: str) -> str:
    """Translate `?` placeholders outside single-quoted literals to PostgreSQL `%s`."""
    out: list[str] = []
    in_single = False
    i = 0
    n = len(sql)
    while i < n:
        ch = sql[i]
        if ch == "'":
            out.append(ch)
            if in_single and i + 1 < n and sql[i + 1] == "'":
                out.append("'")
                i += 2
                continue
            in_single = not in_single
        elif ch == "?" and not in_single:
            out.append("%s")
        else:
            out.append(ch)
        i += 1
    return "".join(out)


def validate_postgres_dsn(dsn: str, *, require_tls: bool = False) -> dict:
    """Validate PostgreSQL DSN syntax, least-privilege expectations, and TLS settings."""
    u = urlsplit(dsn)
    if u.scheme.lower() not in ("postgresql", "postgres") or not u.hostname:
        raise ValueError("Invalid PostgreSQL DSN: require postgresql://user:pass@host:port/db")
    if not u.path or u.path == "/":
        raise ValueError("PostgreSQL DSN must specify a database name")
    query_lower = (u.query or "").lower()
    sslmode_match = re.search(r"(?:^|&)sslmode=([a-z-]+)", query_lower)
    sslmode = sslmode_match.group(1) if sslmode_match else None
    if require_tls and sslmode not in ("require", "verify-ca", "verify-full"):
        raise ValueError(
            "Public PostgreSQL deployment requires sslmode=verify-full (or require/verify-ca)"
        )
    return {
        "dialect": "postgresql",
        "host": u.hostname,
        "port": u.port or 5432,
        "database": u.path.lstrip("/"),
        "sslmode": sslmode or "unspecified",
        "redacted_dsn": redact_dsn(dsn),
    }


def _normalize_pg_value(val):
    if isinstance(val, UUID):
        return str(val)
    if isinstance(val, datetime):
        return val.isoformat()
    if isinstance(val, (dict, list)):
        return json.dumps(val)
    return val


class CompatRow:
    """sqlite3.Row-compatible mapping+sequence row returned by PostgresCompatCursor."""

    __slots__ = ("_keys", "_values", "_map")

    def __init__(self, columns: tuple[str, ...], raw_values: tuple):
        self._keys = columns
        self._values = tuple(_normalize_pg_value(v) for v in raw_values)
        self._map = dict(zip(columns, self._values, strict=True))

    def __getitem__(self, key):
        if isinstance(key, int):
            return self._values[key]
        return self._map[key]

    def __contains__(self, key) -> bool:
        return key in self._map

    def __len__(self) -> int:
        return len(self._values)

    def __iter__(self):
        return iter(self._values)

    def keys(self) -> tuple[str, ...]:
        return self._keys

    def get(self, key, default=None):
        return self._map.get(key, default)

    def items(self):
        return self._map.items()


class PostgresCompatCursor:
    """Cursor wrapper exposing sqlite3.Cursor-compatible `.fetchone()`, `.fetchall()`, `.rowcount`."""

    def __init__(self, cur):
        self._cur = cur
        self.rowcount = cur.rowcount

    def _columns(self) -> tuple[str, ...]:
        desc = self._cur.description
        return tuple(d.name for d in desc) if desc else ()

    def fetchone(self) -> CompatRow | None:
        row = self._cur.fetchone()
        if row is None:
            return None
        return CompatRow(self._columns(), row)

    def fetchall(self) -> list[CompatRow]:
        cols = self._columns()
        return [CompatRow(cols, r) for r in self._cur.fetchall()]

    def __iter__(self):
        return iter(self.fetchall())


class PostgresCompatConn:
    """Connection wrapper providing SQLite-parity `execute`/`executemany` on PostgreSQL."""

    dialect = "postgresql"

    def __init__(self, raw_conn):
        self._conn = raw_conn

    def execute(self, sql: str, params=()) -> PostgresCompatCursor:
        pg_sql = translate_qmark_to_pyformat(sql)
        cur = self._conn.cursor()
        if params:
            cur.execute(pg_sql, params)
        else:
            cur.execute(pg_sql)
        return PostgresCompatCursor(cur)

    def executemany(self, sql: str, seq_of_params) -> PostgresCompatCursor:
        pg_sql = translate_qmark_to_pyformat(sql)
        cur = self._conn.cursor()
        cur.executemany(pg_sql, list(seq_of_params))
        return PostgresCompatCursor(cur)

    def commit(self) -> None:
        self._conn.commit()

    def rollback(self) -> None:
        self._conn.rollback()


class PostgresConnectionPool:
    """Thin wrapper around optional `psycopg_pool.ConnectionPool` with Neon/PgBouncer safety."""

    def __init__(
        self,
        dsn: str,
        *,
        min_size: int = 1,
        max_size: int = 10,
        statement_timeout_ms: int = 10000,
        connect_timeout_seconds: int = 15,
        prepare_threshold: int | None = None,
        require_tls: bool = False,
    ):
        self.info = validate_postgres_dsn(dsn, require_tls=require_tls)
        self._statement_timeout_ms = int(statement_timeout_ms)
        try:
            import psycopg  # type: ignore[import-not-found]
            from psycopg_pool import ConnectionPool  # type: ignore[import-not-found]
        except ImportError as exc:
            raise RuntimeError(
                "PostgreSQL runtime requires optional 'psycopg[binary]' and 'psycopg-pool' packages."
            ) from exc
        self._psycopg = psycopg
        is_pooler = "-pooler" in (self.info.get("host") or "").lower()
        conn_kwargs: dict = {
            "connect_timeout": int(connect_timeout_seconds),
            "keepalives": 1,
            "keepalives_idle": 30,
            "keepalives_interval": 10,
            "keepalives_count": 3,
            # Keep startup options PgBouncer/Neon-pooler safe (no `statement_timeout`
            # in startup packet, which Neon `-pooler` rejects; enforced via SET LOCAL).
            "options": "-c timezone=UTC",
        }
        if prepare_threshold is not None:
            conn_kwargs["prepare_threshold"] = int(prepare_threshold)
        elif is_pooler:
            conn_kwargs["prepare_threshold"] = None
        self._conn_kwargs = dict(conn_kwargs)
        self._pool = ConnectionPool(
            conninfo=dsn,
            min_size=min_size,
            max_size=max_size,
            timeout=float(connect_timeout_seconds),
            max_idle=120.0,
            open=True,
            check=ConnectionPool.check_connection,
            kwargs=conn_kwargs,
        )

    @contextmanager
    def connection(self, *, write: bool = False):
        with self._pool.connection() as conn:
            try:
                if not write:
                    conn.execute("SET TRANSACTION READ ONLY")
                conn.execute(f"SET LOCAL statement_timeout = {self._statement_timeout_ms}")
                yield PostgresCompatConn(conn)
                conn.commit()
            except BaseException:
                if not getattr(conn, "closed", False):
                    try:
                        conn.rollback()
                    except Exception:
                        pass
                raise

    def stats(self) -> dict:
        return self._pool.get_stats()

    def close(self) -> None:
        self._pool.close()


_POOL_LOCK = threading.Lock()
_POOLS: dict[tuple, PostgresConnectionPool] = {}


def get_postgres_pool(cfg) -> PostgresConnectionPool:
    """Return a cached PostgreSQL connection pool for `cfg`."""
    require_tls = cfg.deployment_profile == "public"
    connect_timeout = int(getattr(cfg, "db_connect_timeout_seconds", 15))
    prepare_threshold = getattr(cfg, "db_prepare_threshold", None)
    key = (
        str(cfg.database_url),
        int(cfg.db_pool_min_size),
        int(cfg.db_pool_max_size),
        int(cfg.db_statement_timeout_ms),
        connect_timeout,
        prepare_threshold,
        require_tls,
    )
    with _POOL_LOCK:
        pool = _POOLS.get(key)
        if pool is None:
            pool = PostgresConnectionPool(
                cfg.database_url,
                min_size=cfg.db_pool_min_size,
                max_size=cfg.db_pool_max_size,
                statement_timeout_ms=cfg.db_statement_timeout_ms,
                connect_timeout_seconds=connect_timeout,
                prepare_threshold=prepare_threshold,
                require_tls=require_tls,
            )
            _POOLS[key] = pool
        return pool


def close_postgres_pools() -> None:
    with _POOL_LOCK:
        for pool in _POOLS.values():
            try:
                pool.close()
            except Exception:
                pass
        _POOLS.clear()


def _schema_status(conn: PostgresCompatConn) -> dict:
    """Check the application table manifest and the latest recorded version."""
    from .database import CURRENT_SCHEMA_VERSION

    tables = {
        row["table_name"]
        for row in conn.execute(
            """SELECT table_name FROM information_schema.tables
               WHERE table_schema='public' AND table_type='BASE TABLE'"""
        ).fetchall()
    }
    missing = sorted(set(PG_TABLES) - tables)
    has_migrations = "schema_migrations" in tables
    versions = []
    if has_migrations:
        versions = [
            int(row["version"])
            for row in conn.execute(
                "SELECT version FROM public.schema_migrations ORDER BY version ASC"
            ).fetchall()
        ]
    return {
        "ok": not missing and max(versions, default=None) == CURRENT_SCHEMA_VERSION,
        "table_count": len(tables),
        "missing_tables": missing,
        "has_schema_migrations": has_migrations,
        "applied_versions": versions,
    }


def pg_apply_schema(target_dsn: str, *, require_tls: bool = False, note: str = "") -> dict:
    """Apply PostgreSQL Schema 31 DDL idempotently and record version in `schema_migrations`.

    Intended to be executed ONLY with the migrator/owner role (e.g., Neon `neondb_owner`),
    never by the least-privilege runtime `morphix_app` role.
    """
    from .database import CURRENT_SCHEMA_VERSION

    ddl = Path(__file__).with_name("models").joinpath("postgres_schema.sql").read_text(
        encoding="utf-8"
    )
    pool = PostgresConnectionPool(
        target_dsn,
        min_size=0,
        max_size=2,
        connect_timeout_seconds=15,
        require_tls=require_tls,
    )
    try:
        with pool.connection(write=True) as conn:
            conn._conn.execute(ddl)
            conn.execute(
                """CREATE TABLE IF NOT EXISTS public.schema_migrations (
                       version INTEGER PRIMARY KEY,
                       applied_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                       note TEXT NOT NULL DEFAULT ''
                   )"""
            )
            conn.execute(
                """INSERT INTO public.schema_migrations (version, note)
                   VALUES (?, ?)
                   ON CONFLICT (version) DO NOTHING""",
                (CURRENT_SCHEMA_VERSION, note or "schema_31_baseline"),
            )
            status = _schema_status(conn)
            if not status["ok"]:
                # Raise before leaving the write context so DDL and ledger roll back together.
                raise RuntimeError("PostgreSQL schema validation failed during apply")
    finally:
        pool.close()
    return {
        **status,
        "target": redact_dsn(target_dsn),
        "schema_version": CURRENT_SCHEMA_VERSION,
    }


def pg_verify_schema(target_dsn: str, *, require_tls: bool = False) -> dict:
    """Read-only verification of PostgreSQL tables and `schema_migrations` version."""
    from .database import CURRENT_SCHEMA_VERSION

    pool = PostgresConnectionPool(
        target_dsn,
        min_size=0,
        max_size=2,
        connect_timeout_seconds=15,
        require_tls=require_tls,
    )
    try:
        with pool.connection(write=False) as conn:
            status = _schema_status(conn)
    finally:
        pool.close()
    return {
        **status,
        "target": redact_dsn(target_dsn),
        "expected_schema_version": CURRENT_SCHEMA_VERSION,
    }


def pg_initialize(cfg) -> None:
    """Ensure PostgreSQL Schema 31 tables exist (apply DDL if missing and permitted)."""
    pool = get_postgres_pool(cfg)
    with pool.connection(write=False) as conn:
        exists = conn.execute(
            "SELECT to_regclass('public.workspaces') AS tbl"
        ).fetchone()
    if exists and exists["tbl"]:
        return
    ddl = Path(__file__).with_name("models").joinpath("postgres_schema.sql").read_text(
        encoding="utf-8"
    )
    with pool.connection(write=True) as conn:
        conn._conn.execute(ddl)


def pg_check_integrity(cfg) -> dict:
    """Verify PostgreSQL Schema 31 tables, grant integrity, and disclosure invariant."""
    from .database import CURRENT_SCHEMA_VERSION

    pool = get_postgres_pool(cfg)
    with pool.connection(write=False) as conn:
        tables = [
            r["table_name"]
            for r in conn.execute(
                """SELECT table_name FROM information_schema.tables
                   WHERE table_schema='public' AND table_type='BASE TABLE'
                   ORDER BY table_name"""
            ).fetchall()
        ]
        orphan_grants = int(
            conn.execute(
                """SELECT COUNT(*) FROM generation_grants g
                   LEFT JOIN generation_jobs j ON j.id=g.job_id WHERE j.id IS NULL"""
            ).fetchone()[0]
        )
        invalid_disclosure = int(
            conn.execute(
                "SELECT COUNT(*) FROM export_configs WHERE (settings->>'ai_generated_label')::boolean IS NOT TRUE"
            ).fetchone()[0]
        )
    ok = len(tables) >= 32 and orphan_grants == 0 and invalid_disclosure == 0
    return {
        "ok": ok,
        "dialect": "postgresql",
        "schema_version": CURRENT_SCHEMA_VERSION,
        "table_count": len(tables),
        "orphan_grants": orphan_grants,
        "invalid_disclosure": invalid_disclosure,
        "pool_stats": pool.stats(),
    }


class DatabaseAdapter:
    """Unified database entrypoint defaulting to SQLite Schema 31."""

    def __init__(self, cfg):
        self.cfg = cfg
        self.dialect = detect_dialect(cfg.database_url)
        self._pg_pool: PostgresConnectionPool | None = None
        if self.dialect == "postgresql":
            self._pg_pool = get_postgres_pool(cfg)

    @contextmanager
    def session(self, *, write: bool = False):
        if self.dialect == "postgresql":
            assert self._pg_pool is not None
            with self._pg_pool.connection(write=write) as conn:
                yield conn
        else:
            from .database import db as sqlite_db

            with sqlite_db(self.cfg, write=write) as conn:
                yield conn

    def close(self) -> None:
        if self._pg_pool is not None:
            close_postgres_pools()
            self._pg_pool = None
