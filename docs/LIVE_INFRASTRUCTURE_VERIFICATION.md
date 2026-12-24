# Morphix AI — Live Infrastructure Verification Report (Phase 3.2)

**Date:** 2026-12-21  
**Host:** Windows 11 Build 26300 · Intel Core i5-12450H (8C/12T) · 15.65 GiB RAM · RTX 2050 4 GiB · WSL 2 `Ubuntu-24.04` (`.wslconfig`: `memory=4GB`, `processors=4`, `swap=2GB`)  
**Container Runtime (Owner-Approved Option B):** Docker Engine `29.10.2` (`build 57d3ebd`, `systemd` cgroup driver) · Docker Compose `v5.8.1`

## 1. Live 7-Container Hardened Stack (`deploy/docker-compose.yml`)

All 7 containers built cleanly and reached `healthy` status simultaneously on **~454 MiB combined RAM**:

| Service | Image / License | Non-Root / Hardening | Measured RAM / Limit | Health Status |
|---|---|---|---:|---|
| `frontend` | `deploy-frontend` (`nginxinc/nginx-unprivileged:1.27-alpine`, BSD-2) | UID 101, `no-new-privileges`, `cap_drop: [ALL]`, TLS 1.2/1.3 on `127.0.0.1:8443` | `11.57 MiB / 192 MiB` | **Healthy** |
| `backend-1` | `morphix-backend:staging` (`python:3.11-slim`, Apache-2.0 app) | UID 10001 (`morphix`), `no-new-privileges`, `cap_drop: [ALL]` | `112.6 MiB / 512 MiB` | **Healthy** |
| `backend-2` | `morphix-backend:staging` | UID 10001 (`morphix`), `no-new-privileges`, `cap_drop: [ALL]` | `109.6 MiB / 512 MiB` | **Healthy** |
| `maintenance` | `morphix-backend:staging` (`python -m app.worker --role maintenance`) | UID 10001 (`morphix`), `no-new-privileges`, `cap_drop: [ALL]` | `99.3 MiB / 384 MiB` | **Healthy** |
| `postgres` | `postgres:16-alpine` (PostgreSQL License) | `ssl=on`, Schema 31 (`morphix_migrator`), least-privilege `morphix_app`, `internal` net | `53.14 MiB / 512 MiB` | **Healthy** |
| `valkey` | `valkey/valkey:8-alpine` (BSD-3-Clause) | UID `999:999`, `no-new-privileges`, `cap_drop: [ALL]`, `internal` net | `5.90 MiB / 192 MiB` | **Healthy** |
| `s3` | `versity/versitygw:latest` v1.12.0 (**Apache-2.0**) | Private POSIX-backed S3 API on `:9000`, `no-new-privileges`, `internal` net | `12.41 MiB / 256 MiB` | **Healthy** |

> **S3 Provider Selection Note:** Docker Hub returned pull-access denial for legacy `minio/minio` images. **VersityGW (`versity/versitygw` v1.12.0)** was selected instead: Apache-2.0 licensed (no AGPL-3.0 copyleft obligations), lightweight (~12 MiB RAM), and full AWS S3 API compatible.

## 2. Live PostgreSQL 16 Verification

- **TLS Negotiation:** Verified via `SELECT ssl FROM pg_stat_ssl WHERE pid = pg_backend_pid()` → **`True`** (`sslmode=require`).
- **Least-Privilege Role Separation:** Verified runtime role `current_user = 'morphix_app'`; attempted `CREATE TABLE forbidden_ddl_probe (id INT)` → **rejected (`least_privilege_ddl_denied: true`)**.
- **Schema 31 & Application Parity:** Verified `32` PostgreSQL tables (`check_integrity` `ok=True`), full anonymous session CRUD, cross-workspace `404` isolation, abuse reports, monotonic fenced worker leases, stale-fence rejection, workspace suspension (`403`) blocking both API and publication, session revocation (`401`), and crash-consistent publication recovery.
- **Real Bugs Caught & Fixed by Live PG 16:**
  1. Unquoted reserved column `end` in `projects` (`project_service.py`, `media_service.py`) → double-quoted as `"end"` (valid in both SQLite and PostgreSQL).
  2. SQLite `strftime()` in `api/detection.py`, `accepted=1` / `cancel=1` integer-vs-boolean predicates, and `(? IS NULL OR ...)` indeterminate types → refactored to portable `TRUE`/`FALSE` + explicit conditional queries.
- **SQLite Schema 31 → PostgreSQL 16 Migration (`migrate_pg.py`):** Verified `34` SQLite source tables → `32` PG-targeted tables (intentionally excluding legacy `jobs`/`job_events`), SHA-256 tamper rejection (`tamper_rejected: true`), transactional import, and idempotent re-import (`projects_after_import: 4`).
- **Live PostgreSQL Backup & Isolated Restoration:** `pg_dump -Fc` (`68,757` bytes) → restored into fresh `morphix_recovery` DB via `pg_restore` → exact table (`32`) and row (`4` projects) parity verified; measured **`RTO = 11.51 s` (`11,510 ms`)**.

## 3. Live Valkey 8 (Redis-Compatible) Rate Limiter Verification

- Verified atomic Lua sliding-window script (`ZREMRANGEBYSCORE`, `ZCARD`, `ZRANGE`, `ZADD`, `PEXPIRE`) against live `valkey/valkey:8-alpine`:
  - Burst of 5 against limit 3 → `[True, True, True, False, False]`, `Retry-After = 2 s`, recovered `True` after 2.2 s TTL expiry.
  - Unreachable endpoint & live container-stop drill → **fail-closed `503`** (never silently disables rate limiting).

## 4. Live Private S3-Compatible Storage (`versity/versitygw`) Verification

- Created private bucket `morphix-private-staging`; verified unauthenticated HTTP `GET` returns **`403`** (private by default).
- Verified actual `S3StorageBackend` (`acl=None`, `sse=None` for VersityGW compatibility): `put_file_atomic`, `exists`, `download_to_file`, SHA-256 round-trip integrity, `delete`, and S3 crash-consistent publication recovery (`s3_crash_recovery_finalized: 1`).
- Measured 8 MiB × 5 throughput: **`80.7 MiB/s` median write**, **`236.3 MiB/s` median read**.

## 5. Live HTTPS Staging Edge & Multi-Browser Verification

- Verified `https://127.0.0.1:8443` through non-root Nginx → 2 FastAPI replicas: TLS 1.2/1.3, HSTS (`max-age=63072000; includeSubDomains`), CSP, `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`, `HttpOnly; Secure; SameSite=strict` cookies, CSRF `403`/`201`, minimized `/health`, `/system/capabilities` `403`, AI `503`.
- Verified in **Microsoft Edge** AND **Google Chrome** across both desktop (`1440×900`) and mobile (`390×844`) viewports with zero page/console errors; caught and fixed first-visit strict-session bootstrapping in `src/api/client.js`.
