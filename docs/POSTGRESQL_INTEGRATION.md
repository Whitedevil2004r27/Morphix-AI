# Morphix AI — PostgreSQL Runtime & Migration Guide (Phase 3.1)

**Status:**
- **Implemented & Unit-Tested:** Complete SQLite-to-ANSI/PostgreSQL dialect extraction (`backend/app/repositories/dialect.py`, zero SQLite-only inline SQL in `app/services/` or `app/repositories/`, guarded by `test_phase31.py`), `backend/app/db_adapter.py` (`DatabaseAdapter`, `PostgresConnectionPool`, DSN TLS validation, password redaction, `?`→`%s` translator), `backend/app/migrate_pg.py` (Schema 31 dry-run audit, SHA-256 bundle export across 32 PG tables, transactional PG import + row parity check), and `backend/app/models/postgres_schema.sql` (Schema 31 mirror). See `docs/DATABASE_PARITY_REPORT.md`.
- **Pending Live Server Execution:** `psql` and Docker are not installed on the Windows development host (`docs/INFRASTRUCTURE_INSTALLATION.md`); live PostgreSQL integration tests remain pending until owner approves installation.

## SQLite-Specific SQL Audit (Phase 3.1 Complete)

All SQLite-specific constructs previously inside runtime services and repositories were extracted in Phase 3.1:
1. `PRAGMA` statements are confined to `backend/app/database.py` (SQLite bootstrap only).
2. `INSERT OR REPLACE` / `INSERT OR IGNORE` replaced with portable `INSERT ... ON CONFLICT (...) DO UPDATE / DO NOTHING`.
3. `last_insert_rowid()` replaced with `INSERT ... RETURNING sequence`; `ORDER BY rowid` replaced with deterministic `ORDER BY created_at, id/track_id`.
4. `json_each(...)` and queue claiming centralized in `backend/app/repositories/dialect.py` (`jsonb_array_elements` and `FOR UPDATE SKIP LOCKED` on PostgreSQL).

## Safe Migration Workflow (Non-Destructive)

```powershell
Set-Location backend
# 1. Dry-run schema, FK, JSON, UTC timestamp, and disclosure parity audit on SQLite
.\.venv\Scripts\python.exe -m app.migrate_pg --dry-run

# 2. Export verified SHA-256 metadata bundle (leaves live SQLite untouched)
.\.venv\Scripts\python.exe -m app.migrate_pg --export-json D:\private\morphix-bundle.json

# 3. Import transactionally into isolated PostgreSQL 16 (requires psycopg[binary] + psycopg-pool)
.\.venv\Scripts\python.exe -m app.migrate_pg --target-dsn "postgresql://morphix_migrator:***@db.internal:5432/morphix?sslmode=verify-full" --require-tls
```

## Installing PostgreSQL Locally (Optional — Owner Action Required)

Do not install without approval. Options on this Windows 11 + WSL 2 (`Ubuntu-24.04`) host:
- Inside WSL 2 Ubuntu: `sudo apt update && sudo apt install -y postgresql-16`
- Or via Docker Desktop (`deploy/docker-compose.yml` includes `postgres:16-alpine` on an internal-only network).
- Then install optional Python drivers in a staging venv: `pip install "psycopg[binary]" psycopg-pool`.
