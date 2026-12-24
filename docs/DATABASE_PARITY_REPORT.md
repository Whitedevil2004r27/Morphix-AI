# Morphix AI — Database Dialect Extraction & Parity Report (Phase 3.1)

## 1. Summary

Phase 3.1 completed full SQLite-to-ANSI/PostgreSQL dialect extraction across all runtime services and repositories (`backend/app/services/` and `backend/app/repositories/`), advancing the schema to **Schema 31 (34 tables)** with matching SQLite migration (`031_fencing_and_publication.sql`), PostgreSQL DDL (`postgres_schema.sql`), and `migrate_pg.py` bundle parity.

- **SQLite Runtime Status:** Verified live (167/167 backend tests, Schema 30→31 automatic backup & migration, 2-process Uvicorn load test at `52.81 req/s` / `187.58 ms` p95 with zero lock errors).
- **PostgreSQL Runtime Status:** **Code & DDL ready; live PostgreSQL integration tests PENDING** until owner approves local PostgreSQL/Docker installation (`docs/INFRASTRUCTURE_INSTALLATION.md`). PostgreSQL runtime support is NOT claimed operational until live PostgreSQL tests pass.

## 2. Eliminated SQLite-Only Constructs

Every runtime SQL statement outside `backend/app/database.py` (SQLite bootstrap/PRAGMAs), `backend/app/models/migrations/` (SQLite DDL migrations), `backend/app/migrate_pg.py` (SQLite source inspector), and `backend/app/repositories/dialect.py` (centralized dialect SQL provider) was audited and refactored:

| File | Previous SQLite-Specific Construct | Phase 3.1 Portable Replacement |
|---|---|---|
| `repositories/workspace_repo.py` | `INSERT OR IGNORE INTO workspaces ...` | `INSERT INTO workspaces(...) VALUES(...) ON CONFLICT(owner) DO NOTHING` |
| `repositories/workspace_repo.py` | `INSERT OR REPLACE INTO workspace_retention ...` | `INSERT INTO workspace_retention(...) VALUES(...) ON CONFLICT(owner) DO UPDATE SET hours=excluded.hours, updated_at=excluded.updated_at` |
| `repositories/workspace_repo.py` | `INSERT OR REPLACE INTO workspace_suspensions ...` | `INSERT INTO workspace_suspensions(...) VALUES(...) ON CONFLICT(owner) DO UPDATE SET ...` |
| `repositories/project_repo.py` | `ORDER BY f.rowid` | `ORDER BY f.created_at, f.id` |
| `services/project_service.py` | `ORDER BY f.rowid` | `ORDER BY f.created_at, f.id` |
| `services/project_service.py` | `INSERT OR REPLACE INTO transformation_configs/export_configs` | `INSERT INTO ... ON CONFLICT(project_id) DO UPDATE SET settings=excluded.settings, updated_at=excluded.updated_at` |
| `services/detection_service.py` | `last_insert_rowid()` for `detection_events` sequence | `INSERT INTO detection_events(...) VALUES(...) RETURNING sequence` |
| `services/detection_service.py` | `ORDER BY rowid` on `face_tracks` | `ORDER BY created_at, track_id` |
| `services/detection_service.py` | `INSERT OR REPLACE INTO reference_photographs/reference_analyses/reference_choices` | Explicit `ON CONFLICT(...) DO UPDATE SET ...` upserts |
| `services/media_service.py` | Inline `json_each(assignments_json)` delete query | Delegated to `MediaRepository.delete_jobs_referencing_media()` → `dialect.sql_delete_jobs_referencing_media(dialect)` (`json_each` on SQLite, `jsonb_array_elements` on PostgreSQL) |
| `repositories/job_repo.py` | Inline SQLite queue claim SQL | Delegated to `dialect.sql_next_queued_job(table, dialect)` (`LEFT JOIN worker_leases` on SQLite, `FOR UPDATE SKIP LOCKED` on PostgreSQL) |

Automated regression guard: `tests/test_phase31.py::test_dialect_extraction_eliminates_inline_sqlite_syntax` scans all files in `app/services/` and `app/repositories/` (excluding `dialect.py`) and fails if `INSERT OR REPLACE`, `INSERT OR IGNORE`, `last_insert_rowid`, `ORDER BY ... rowid`, or inline `json_each` is reintroduced.

## 3. Schema 31 Table Inventory (34 SQLite Tables / 32 PostgreSQL Tables)

New tables added in Schema 31 (`031_fencing_and_publication.sql` + `postgres_schema.sql`):
1. `worker_lease_fences(job_kind, job_id, last_fence_token, updated_at)` — monotonic fencing counter preventing stale workers from overwriting or publishing after lease expiration/reclamation.
2. `published_outputs(job_kind, job_id, owner, worker_id, fence_token, stage, storage_key, sha256, updated_at)` — tracks staged → published/aborted publication transitions for atomic, crash-recoverable media publication.

Total table accounting:
- **SQLite Schema 31:** 34 tables (`32` active + `2` legacy Phase 2.1 compatibility tables `jobs`, `job_events`).
- **PostgreSQL Schema 31 (`postgres_schema.sql`):** 32 tables (omits legacy Phase 2.1 `jobs`, `job_events`).

## 4. Verified Migration & Bundle Parity (`migrate_pg.py`)

Measured on an isolated synthetic Schema 31 database in Phase 3.1:
- `inspect_sqlite_source(cfg)`: `ok=true`, `schema_version=31`, `table_count=34`, `missing_tables=[]`, `extra_tables=[]`, `json_errors=[]`, `timestamp_errors=[]`, `orphan_grants=0`, `invalid_disclosure=0`.
- `export_sqlite_bundle(cfg)`: exported all `32` PostgreSQL-targeted tables (`87` rows in synthetic fixture) in foreign-key dependency order with canonical SHA-256 digest (`verify_bundle_integrity == True`).
- Tamper detection verified in `test_phase30.py`: modifying any exported row invalidates SHA-256 and blocks import.
- Schema 30 → 31 automatic pre-migration backup verified in `test_phase31.py`: creates `metadata.sqlite3.pre_v31.<timestamp>.bak` before applying `031_fencing_and_publication.sql` and preserves existing rows.

## 5. Remaining Live PostgreSQL Verification Gates

Before marking PostgreSQL production-operational, the following tests MUST execute against a live PostgreSQL 16 instance (pending owner approval of `docs/INFRASTRUCTURE_INSTALLATION.md`):
- [ ] Apply `postgres_schema.sql` with dedicated migration role (`morphix_migrator`) and run API with least-privilege runtime role (`morphix_app`).
- [ ] Run `python -m app.migrate_pg --target-dsn <pg_dsn>` against synthetic SQLite Schema 31 bundle and verify exact row-count, FK, ownership, consent, and grant parity.
- [ ] Verify duplicate-import idempotency and forced-error transaction rollback.
- [ ] Run full API workflow (session, upload, detection, project, abuse report, suspension, revocation, cleanup) against live PostgreSQL.
- [ ] Benchmark SQLite vs. PostgreSQL latency and connection-pool saturation under concurrent load.
