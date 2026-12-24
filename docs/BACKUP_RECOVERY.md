# Morphix AI — Backup, Migration Rollback & Disaster Recovery

## What Backups Contain

- **`metadata_backup.py` and automatic pre-migration snapshots (`<storage>/backups/*.sqlite3`):** Contain **SQLite metadata only** (workspace hashes, projects, media IDs, tracks, landmarks, consent grants, job/export histories, abuse reports). They **do NOT** contain uploaded videos, portraits, generated MP4s, model weights, or browser workspace keys.
- **Privacy & Retention Rule:** Treat metadata backups with the exact same private filesystem controls (`0700`, encrypted disk/BitLocker, outside cloud-synced folders) as live storage. Prune old backups on a schedule matching `MORPHIX_RETENTION_HOURS` so deleted or expired user metadata is not retained indefinitely!

## Routine Backup & Integrity Check

Stop the launcher (`.\stop-morphix.ps1`) before taking offline backups:

```powershell
Set-Location backend
.\.venv\Scripts\python.exe -m app.admin integrity
.\.venv\Scripts\python.exe metadata_backup.py
```

## Isolated Recovery Procedure

Recovery ALWAYS writes to a fresh isolated directory (`<storage>/recovery-<uuid>/`) and never overwrites the live database or mixes WAL/SHM files:

```powershell
Set-Location backend
.\.venv\Scripts\python.exe metadata_backup.py --recover <BACKUP_ID>
```

1. Inspect the recovered directory with `MORPHIX_STORAGE=<recovered_dir> python -m app.admin integrity`.
2. If restoring media alongside metadata, copy only matching, still-authorized UUID files into `uploads/`, `references/`, and `outputs/` while offline.
3. Recovery cannot extend expired media deadlines or restore revoked consent grants.

## Automatic Pre-Migration Rollback (Schema 28 → 29 → 30 → 31)

When `initialize()` upgrades an existing Schema 28, 29, or 30 database, it automatically writes a verified SQLite online backup (`PRAGMA integrity_check` + `PRAGMA foreign_key_check`) to `<storage>/backups/pre-migration-v<N>-<uuid>.sqlite3` before executing incremental SQL migrations inside `BEGIN IMMEDIATE ... COMMIT`. To roll back to an earlier release binary, stop the app, move the upgraded database aside, and restore from the matching pre-migration backup in a clean directory.

## Python Environment Rollback Procedure

When switching from the legacy `.venv` to the clean single-OpenCV environment:
1. Keep the previous environment backed up at `backend/.venv-legacy-backup` during verification (or recreate from git history if ever needed).
2. To roll back immediately: stop the launcher, rename `backend/.venv` → `backend/.venv-clean-tmp`, and rename `backend/.venv-legacy-backup` → `backend/.venv`.
3. Once confident in the clean environment, delete `backend/.venv-legacy-backup` to reclaim disk space.
