# Morphix AI — Phase 3.2 Engineering & Verification Report

**Version:** `v1.0.0 Local Research Preview` (Phase 3.2 — Approved Live Infrastructure Integration, Hybrid WSL Architecture, Crash-Consistent Publication, Application License Adoption & Release Validation)  
**Overall Phase 3.2 Status:** **LIVE LOCAL STAGING INFRASTRUCTURE VERIFIED; PUBLIC BETA RELEASE REMAINS BLOCKED ON DEFERRED EXTERNAL GATES** (AI model weight clearance, real-world adult conversational footage, independent penetration test, public-beta funding/staffing).

## 1. Owner Approvals Executed vs. Deferred

- **Approved & Executed (Free Local Actions — Items 1–5):**
  1. Installed headless **Docker Engine `29.10.2`** and **Docker Compose `v5.8.1`** from the official Docker apt repository inside WSL 2 `Ubuntu-24.04`.
  2. Applied approved `4 GiB` RAM / `4` CPU / `2 GiB` swap cap in `%USERPROFILE%\.wslconfig` (verified active: `MemTotal=4108902400`, `NCPU=4`).
  3. Built and ran the live 7-container isolated private staging stack (PostgreSQL 16 TLS, Valkey 8 BSD-3-Clause, VersityGW v1.12.0 Apache-2.0 S3, 2 FastAPI replicas, maintenance worker, non-root Nginx TLS 1.2/1.3 on `127.0.0.1:8443`).
  4. Adopted root **`LICENSE`** (Apache License 2.0) and **`NOTICE`** (`Copyright 2026 Morphix AI Contributors`) for application source code only (model weights remain strictly separate).
- **Explicitly Deferred (Potentially Paid / External Actions — Items 6–8):**
  - Model licensing outreach emails (none sent), independent external penetration test (none commissioned), public-beta cloud hosting/staffing (zero spend).

## 2. Engineering Deliverables & Real Bugs Caught by Live Infrastructure

1. **True Runtime PostgreSQL 16 Support (`db_adapter.py`, `database.py`):**
   - Built `CompatRow`, `PostgresCompatCursor`, `PostgresCompatConn`, cached `PostgresConnectionPool`, `pg_initialize()`, and `pg_check_integrity()` so the entire FastAPI application runs natively on PostgreSQL 16 with `sslmode=require` and least-privilege `morphix_app`.
   - Live PostgreSQL testing caught and fixed real dialect bugs missed by static checks: unquoted reserved keyword `end` in `projects`, SQLite `strftime()` in `api/detection.py`, `accepted=1`/`cancel=1` boolean predicates, and `(? IS NULL OR ...)` indeterminate parameter typing.
2. **Crash-Consistent Output Publication (`worker_runtime.py`):**
   - Added idempotent `reconcile_staged_publications(cfg, storage=None)` handling crashes before/after rename or S3 upload across SQLite, PostgreSQL, local storage, and VersityGW S3 (`docs/PUBLICATION_RECOVERY_REPORT.md`).
3. **Hardened Release Authorization (`engine/models.py`):**
   - Added `revoked: true` denial, `expires_at` enforcement, POSIX world-writable file checks, and optional HMAC-SHA256 signing (`MORPHIX_RELEASE_AUTHORIZATION_KEY`).
4. **Full External Worker Execution (`test_phase32.py`):**
   - Verified real external `app.worker` execution across **all three** executable roles (`detection`, `generation` with real GHOST 1.0 + ArcFace + PyAV MP4 + disclosure, and `export` with real MP4 download).
5. **Strict-Session Public Staging Frontend Bootstrap (`src/api/client.js`):**
   - Live Edge & Chrome testing against `https://127.0.0.1:8443` caught a first-visit strict-session `401` deadlock; fixed with deduplicated first-visit `POST /api/v1/session` bootstrapping + automatic `X-CSRF-Token` forwarding, verified across **Microsoft Edge** and **Google Chrome** on desktop (`1440×900`) and mobile (`390×844`) viewports with zero errors.
6. **Hardened Container Stack & Staging Drivers (`requirements-staging.txt`, `deploy/`):**
   - Resolved real `botocore`/`python-dateutil` conflict in `Dockerfile.backend`; replaced retired `minio/minio` Hub image with Apache-2.0 `versity/versitygw:latest`; switched `frontend` to non-root `nginxinc/nginx-unprivileged:1.27-alpine` and `valkey` to non-root UID `999:999` with `cap_drop: [ALL]`; added `deploy/postgres-init-roles.sh` and `deploy/docker-compose.hybrid.yml`.

## 3. Fresh Verification Summary

- **Live Infrastructure Verification:** All 7 containers healthy (~454 MiB RAM), PostgreSQL 16 TLS + `morphix_app` DDL denial, SQLite Schema 31 → PG 16 migration parity + tamper check + idempotency, Valkey 8 Lua sliding window + fail-closed `503`, VersityGW S3 private `403` + `80.7` W / `236.3` R MiB/s + crash recovery, PostgreSQL `pg_dump`/`pg_restore` (`RTO 11.51 s`), HTTPS 2-replica load (**`207.51 req/s`**, `38.07 ms` median, `138.86 ms` p95), and all 4 controlled failover drills passed.
- **Fresh Security Audits (2026-12-21):** Live `pip-audit` (`0` vulns on `requirements.txt` AND `requirements-staging.txt`), live `npm audit` & `npm audit --omit=dev` (`0` vulns).
- **Local Regression & Browser E2E:** Verified in the final Phase 3.2 local run (`pytest`, Ruff, `pip check`, Vite build, `check-system.ps1`, and 27-step live Microsoft Edge E2E).
