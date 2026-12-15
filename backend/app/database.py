import sqlite3
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4


def now():
    return datetime.now(UTC).isoformat()


def uid():
    return str(uuid4())


@contextmanager
def db(settings, write=False):
    conn = sqlite3.connect(settings.storage / "metadata.sqlite3", timeout=10)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        yield conn
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    finally:
        conn.close()


def initialize(settings):
    root = settings.storage
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    for folder in ("uploads", "references", "temporary", "outputs"):
        dst = root / folder
        dst.mkdir(exist_ok=True, mode=0o700)
        if dst.resolve().parent != root or dst.is_symlink():
            raise ValueError("Unsafe storage directory")
    with db(settings) as conn:
        conn.executescript(
            Path(__file__).with_name("models").joinpath("schema.sql").read_text()
        )
