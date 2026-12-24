# Morphix AI — Infrastructure Failure & Recovery Test Report (Phase 3.2)

**Date:** 2026-12-21  
**Environment:** Live 7-container WSL 2 Docker Compose staging stack (`https://127.0.0.1:8443`, Nginx → `backend-1` + `backend-2` → PostgreSQL 16 TLS + Valkey 8 + VersityGW S3)

## Controlled Failure Drills Executed Live

| Drill | Fault Injected | Observed During Outage | Observed After Recovery | Pass / Fail |
|---|---|---|---|---|
| **1. API Replica Crash (`backend-1`)** | `docker compose stop backend-1` | `GET /api/v1/health` via `https://127.0.0.1:8443` returned **`200`** (Nginx failed over cleanly to `backend-2`) | `backend-1` restarted → `healthy`, `200` | **PASS** |
| **2. Rate-Limiter Outage (`valkey`)** | `docker compose stop valkey` | `POST /api/v1/session` returned **`503`** (fail-closed; abuse protection never silently disabled) | `valkey` restarted → `POST /api/v1/session` returned **`201`** | **PASS** |
| **3. Database Restart (`postgres`)** | `docker compose restart postgres` | Transient reconnect while Postgres restarted | `psycopg_pool` reconnected automatically; `GET /api/v1/health` returned **`200`** | **PASS** |
| **4. Object Storage Restart (`s3`)** | `docker compose restart s3` | Container restarted cleanly | `deploy-s3-1` returned `running` (`healthy`) with persistent `morphix_s3_data` volume intact | **PASS** |
| **5. Stale Worker Lease & Crash-Consistent Publication** | Expired lease + simulated mid-publish crash (SQLite, PostgreSQL, Local FS, VersityGW S3) | Stale worker rejected (`LeaseLostError`); suspended/revoked owner rejected (`PublicationBlockedError`) | `reclaim_stale_leases()` + `reconcile_staged_publications()` finalized valid intact artifacts idempotently and removed/aborted unauthorized or partial files | **PASS** |
| **6. Live PostgreSQL Backup & Isolated Restoration** | `pg_dump -Fc` (`68,757 B`) → isolated `morphix_recovery` DB via `pg_restore` | Live DB untouched | All `32` tables and `4/4` projects restored cleanly; measured **RTO = `11.51 s`** | **PASS** |

## Remaining Failure Scenarios for Future Multi-Host Staging

- Network partition testing (e.g. `tc netem` packet loss / asymmetric split) between physically separate API and GPU worker hosts.
- Cross-region S3 bucket replication and point-in-time WAL archiving (`pgBackRest` / managed cloud PITR) for sub-minute RPO.
