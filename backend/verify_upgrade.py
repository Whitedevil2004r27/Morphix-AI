"""Read a synthetic Phase 2.7 snapshot without changing it. Test migration twice."""

import os
import tempfile
from pathlib import Path

from app.config import Settings
from app.database import CURRENT_SCHEMA_VERSION, db, initialize
from metadata_backup import copy_verified, recover, snapshot


def counts(cfg):
    with db(cfg) as c:
        assert c.execute("PRAGMA integrity_check").fetchall()[0][0] == "ok"
        assert not c.execute("PRAGMA foreign_key_check").fetchall()
        return {
            t: c.execute(f"SELECT count(*) FROM {t}").fetchone()[0]
            for t in (
                "projects",
                "media",
                "consent_records",
                "face_assignments",
                "detection_jobs",
                "generation_jobs",
                "exports",
            )
        }


if __name__ == "__main__":
    folder = Path(os.environ["LOCALAPPDATA"]) / "MorphixAI/storage/verification"
    cfg = Settings(storage=Path(tempfile.mkdtemp(prefix="migration-", dir=folder / "phase28")))
    copy_verified(
        folder / "phase27/ui-data/metadata.sqlite3", cfg.storage / "metadata.sqlite3"
    )
    before = counts(cfg)
    print("Before", before)
    assert before["projects"]
    initialize(cfg)
    initialize(cfg)
    with db(cfg) as c:
        assert c.execute("PRAGMA user_version").fetchone()[0] == CURRENT_SCHEMA_VERSION
        assert (
            c.execute("SELECT count(*) FROM generation_grants").fetchone()[0]
            == before["generation_jobs"]
        )
    assert before == counts(cfg) == counts(Settings(storage=recover(cfg, snapshot(cfg))))
    print("Migration, repeat, backup and isolated recovery passed")
