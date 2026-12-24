# Morphix AI — Database Architecture (Phase 2.9)

## Current Implementation: SQLite (Schema Version 30 — 32 Tables)

Morphix AI uses SQLite in WAL mode (`PRAGMA journal_mode=WAL`) with strict foreign-key enforcement (`PRAGMA foreign_keys=ON`), a 10-second busy timeout (`PRAGMA busy_timeout=10000`), transactional reads (`BEGIN`), and serialized write transactions (`BEGIN IMMEDIATE`).

> **Correction from Phase 2.7 Extended:** An earlier table count listed 21 tables; empirical inspection of `sqlite_master` verified **29 application tables in Schema 29** and **32 application tables in Schema 30** (after adding `worker_leases`, `workspace_suspensions`, and `abuse_report_actions`).

Media binaries (uploads, reference photos, generated masters, exports, thumbnails) are **never** stored in relational tables; they reside in private UUID-named directories outside the web root (`backend/app/services/storage_backend.py`). Facial identity embeddings are transient in memory and never persisted in SQLite.

### Verified Schema 30 Tables (32 Tables)

| Domain | Tables (Exact Count) |
|---|---|
| Anonymous workspaces & safety (4) | `workspaces`, `workspace_suspensions`, `workspace_retention`, `abuse_reports`, `abuse_report_actions` *(5 tables)* |
| Media & references (4) | `media`, `reference_photographs`, `reference_analyses`, `reference_choices` |
| Projects & assignments (5) | `projects`, `face_assignments`, `assignment_sources`, `transformation_configs`, `export_configs` |
| Consent & revocable grants (3) | `consent_records`, `generation_grants`, `export_grants` |
| Detection & tracking (7) | `detection_jobs`, `detection_details`, `detection_events`, `detection_clocks`, `face_tracks`, `face_track_frames`, `source_frames` |
| Generation & legacy jobs (5) | `generation_jobs`, `generation_inputs`, `generation_events`, `jobs`, `job_events` |
| Exports & worker leases (3) | `exports`, `export_events`, `worker_leases` |
| **Total** | **32 verified tables** (`test_schema_29_to_30_migration_backup_and_preservation`) |

## Repository Abstraction (`backend/app/repositories/`)

Phase 2.9 extracted parameterized data-access logic into focused repository modules:
- `WorkspaceRepository` (`workspace_repo.py`): anonymous sessions, sliding updates, suspensions, retention, quota aggregates, abuse report intake & triage actions.
- `ProjectRepository` (`project_repo.py`): owner-scoped project listing/reads, consent revocation, grant validation.
- `MediaRepository` (`media_repo.py`): active/unexpired media lookup, consent checks, expiry listing.
- `JobRepository` (`job_repo.py`): active-job counts, atomic `worker_leases` (`acquire_lease`, `renew_lease`, `release_lease`, `list_expired_leases`), and privacy-safe `operational_metrics()`.

## Versioned Migrations & Automatic Pre-Migration Backups

- `CURRENT_SCHEMA_VERSION = 30` (`backend/app/database.py`).
- Migrations live in `backend/app/models/migrations/`:
  - `029_workspaces_and_quotas.sql`
  - `030_worker_leases_and_audit.sql`
- Upgrading any Schema 28 or 29 database automatically creates a verified SQLite Online Backup (`PRAGMA integrity_check` + `PRAGMA foreign_key_check`) at `<storage>/backups/pre-migration-v<N>-<uuid>.sqlite3` before executing incremental migrations in `BEGIN IMMEDIATE ... COMMIT`.
- Unknown schema versions fail closed at startup.

## PostgreSQL Production Support Status

- **Prepared:** Complete reference PostgreSQL 16 DDL matching all Schema 30 tables, composite owner FKs, `JSONB`/`TIMESTAMPTZ`/`BOOLEAN`/`BIGSERIAL` types, `SKIP LOCKED`-friendly partial queue index, and least-privilege `morphix_migrator` vs. `morphix_app` role design is checked in at [backend/app/models/postgres_schema.sql](../backend/app/models/postgres_schema.sql) and wired into `deploy/docker-compose.yml`.
- **Not Yet Operational:** `psql` and Docker were not installed on the development host, so live PostgreSQL execution and query-driver integration (`psycopg`) remain **pending** until an isolated PostgreSQL test instance is provisioned.
