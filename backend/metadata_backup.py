"""Offline metadata snapshots. Never replace a live database or copy browser keys."""

import sqlite3
from contextlib import closing
from uuid import UUID, uuid4

from app.config import Settings
from app.database import initialize


def copy_verified(source, target):
    if source.resolve() != source or not source.is_file():
        raise ValueError("Missing or unsafe source")
    with source_connection(source) as src:
        with target.open("xb"):
            pass
        try:
            with closing(sqlite3.connect(target)) as dst:
                src.backup(dst)
                if (
                    dst.execute("PRAGMA integrity_check").fetchall() != [("ok",)]
                    or dst.execute("PRAGMA foreign_key_check").fetchone()
                ):
                    raise ValueError("Metadata integrity failure")
        except BaseException:
            target.unlink(missing_ok=True)
            raise


def source_connection(path):
    return closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True))


def snapshot(cfg):
    folder = cfg.storage / "backups"
    folder.mkdir(mode=0o700, exist_ok=True)
    if folder.resolve() != folder:
        raise ValueError("Unsafe backup destination")
    token = uuid4().hex
    copy_verified(cfg.storage / "metadata.sqlite3", folder / (token + ".sqlite3"))
    return token


def recover(cfg, token):
    target = cfg.storage / ("recovery-" + uuid4().hex)
    target.mkdir(mode=0o700)
    copy_verified(
        cfg.storage / "backups" / (UUID(token).hex + ".sqlite3"), target / "metadata.sqlite3"
    )
    initialize(Settings(storage=target))
    return target


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("--recover")
    args = parser.parse_args()
    config = Settings()
    if args.recover:
        print("Isolated metadata directory:", recover(config, args.recover).name)
    else:
        print("Metadata backup ID:", snapshot(config))
