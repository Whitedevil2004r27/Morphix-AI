from contextlib import closing, contextmanager
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

CURRENT_SCHEMA_VERSION = 31


def _require_sqlite3():
    """Lazy-load Python's stdlib sqlite3 only for local SQLite deployments."""
    try:
        import sqlite3
    except ModuleNotFoundError as exc:
        raise RuntimeError(
            "SQLite runtime is intentionally omitted from PostgreSQL-only staging containers; "
            "configure MORPHIX_DATABASE_URL=postgresql://..."
        ) from exc
    return sqlite3


def now():
    return datetime.now(UTC).isoformat()


def uid():
    return str(uuid4())


def _check_metadata_paths(path: Path):
    # SQLite creates and removes its WAL and SHM siblings as connections
    # overlap. On Windows resolving a vanishing sibling can yield a short
    # path, so inspect the entry itself without following reparse points.
    import stat

    if path.parent.resolve() != path.parent:
        raise ValueError("Unsafe storage root")
    for suffix in ("", "-wal", "-shm", "-journal"):
        entry = path.with_name(path.name + suffix)
        try:
            info = entry.lstat()
        except FileNotFoundError:
            continue
        if (
            not stat.S_ISREG(info.st_mode)
            or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
        ):
            raise ValueError("Unsafe metadata path")


def _is_postgres(settings) -> bool:
    url = getattr(settings, "database_url", None)
    return bool(url and str(url).lower().startswith(("postgresql://", "postgres://")))


@contextmanager
def db(settings, write=False):
    if _is_postgres(settings):
        from .db_adapter import get_postgres_pool

        pool = get_postgres_pool(settings)
        with pool.connection(write=write) as conn:
            yield conn
        return
    sqlite3 = _require_sqlite3()
    path = settings.storage / "metadata.sqlite3"
    _check_metadata_paths(path)
    conn = sqlite3.connect(path, timeout=10)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("PRAGMA busy_timeout=10000")
        conn.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        yield conn
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    finally:
        conn.close()


def _backup_before_migration(settings, from_version: int) -> Path | None:
    src_path = settings.storage / "metadata.sqlite3"
    if not src_path.is_file() or src_path.stat().st_size == 0:
        return None
    backups = settings.storage / "backups"
    backups.mkdir(mode=0o700, exist_ok=True)
    if backups.resolve() != backups:
        raise ValueError("Unsafe backup destination")
    sqlite3 = _require_sqlite3()
    dst_path = backups / f"pre-migration-v{from_version}-{uuid4().hex}.sqlite3"
    with closing(sqlite3.connect(src_path.as_uri() + "?mode=ro", uri=True)) as src:
        with dst_path.open("xb"):
            pass
        try:
            with closing(sqlite3.connect(dst_path)) as dst:
                src.backup(dst)
                if (
                    dst.execute("PRAGMA integrity_check").fetchall() != [("ok",)]
                    or dst.execute("PRAGMA foreign_key_check").fetchone()
                ):
                    raise ValueError("Pre-migration backup failed integrity check")
        except BaseException:
            dst_path.unlink(missing_ok=True)
            raise
    return dst_path


def _migrations_dir() -> Path:
    return Path(__file__).with_name("models").joinpath("migrations")


def _apply_versioned_migrations(conn, current_version: int) -> int:
    mdir = _migrations_dir()
    if not mdir.is_dir():
        return current_version
    files = sorted(mdir.glob("*.sql"))
    for mf in files:
        prefix = mf.name.split("_", 1)[0]
        if not prefix.isdigit():
            continue
        target = int(prefix)
        if target <= current_version:
            continue
        if target > CURRENT_SCHEMA_VERSION:
            raise ValueError("Unknown migration target version")
        sql = mf.read_text(encoding="utf-8")
        conn.executescript(f"BEGIN IMMEDIATE;\n{sql}\nPRAGMA user_version={target};\nCOMMIT;")
        current_version = target
    return current_version


def check_integrity(settings) -> dict:
    if _is_postgres(settings):
        from .db_adapter import pg_check_integrity

        return pg_check_integrity(settings)
    with db(settings) as conn:
        integrity = [r[0] for r in conn.execute("PRAGMA integrity_check").fetchall()]
        fk_issues = [dict(r) for r in conn.execute("PRAGMA foreign_key_check").fetchall()]
        version = conn.execute("PRAGMA user_version").fetchone()[0]
        journal = conn.execute("PRAGMA journal_mode").fetchone()[0]
    return {
        "ok": integrity == ["ok"] and not fk_issues,
        "dialect": "sqlite",
        "schema_version": version,
        "journal_mode": journal,
        "integrity_check": integrity,
        "foreign_key_issues": fk_issues,
    }


def initialize(settings):
    root = settings.storage
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    for folder in ("uploads", "references", "temporary", "outputs"):
        dst = root / folder
        dst.mkdir(exist_ok=True, mode=0o700)
        if dst.resolve() != dst or dst.is_symlink():
            raise ValueError("Unsafe storage directory")
    if _is_postgres(settings):
        from .db_adapter import pg_initialize

        pg_initialize(settings)
        return
    with db(settings) as conn:
        ver = conn.execute("PRAGMA user_version").fetchone()[0]
        if ver not in (0, 28, 29, 30, CURRENT_SCHEMA_VERSION):
            raise ValueError("Unknown database version. Use the matching Morphix release.")
    if ver in (28, 29, 30) and ver < CURRENT_SCHEMA_VERSION:
        _backup_before_migration(settings, ver)
    with db(settings) as conn:
        if ver in (0, 28):
            schema = Path(__file__).with_name("models").joinpath("schema.sql").read_text(
                encoding="utf-8"
            )
            conn.executescript(
                schema.replace(
                    "PRAGMA journal_mode=WAL;", "PRAGMA journal_mode=WAL; BEGIN IMMEDIATE;"
                )
            )
            conn.execute("PRAGMA user_version=28")
            ver = 28
        if ver < CURRENT_SCHEMA_VERSION:
            ver = _apply_versioned_migrations(conn, ver)
        if conn.execute("PRAGMA foreign_key_check").fetchone():
            raise ValueError(
                "Metadata relationships failed verification. Restore a verified backup."
            )
        if ver != CURRENT_SCHEMA_VERSION:
            conn.execute(f"PRAGMA user_version={CURRENT_SCHEMA_VERSION}")
