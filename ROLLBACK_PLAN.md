# Morphix AI — Rollback & Incident Recovery Plan

This plan covers safe, repeatable rollback procedures for local, private cloud staging, and future production environments while preserving data integrity and fail-closed security invariants.

---

## 1. Rollback Triggers

Initiate rollback immediately if any of the following occur:
- `/api/v1/health` returns non-200 or times out for > 2 minutes.
- Unexpected HTTP `500` spike, database migration error, or authentication/BOLA regression.
- **Any** AI endpoint responds without `503` when `MORPHIX_PUBLIC_AI_ENABLED=false` (fail-closed violation).
- Rate limiter fails open during Redis/Valkey outage.
- Container vulnerability scan flags a new exploitable `CRITICAL` or `HIGH` CVE.

---

## 2. Layer-by-Layer Rollback Procedures

### 2.1 Frontend (Cloudflare Pages)
- **Target RTO:** `< 1 minute`
- **Procedure:** In Cloudflare Pages → **Deployments**, select the previous known-good deployment → **Rollback to this deployment**.
- **Verification:** Confirm page loads over HTTPS with expected CSP/HSTS headers and connects to `/api/v1/health`.

### 2.2 Backend Control Plane (Render Free Web Service)
- **Target RTO:** `< 3 minutes`
- **Procedure:**
  1. In Render Dashboard → **Events / Deploys**, select the last healthy commit → **Rollback to this deploy**.
  2. If the incident involves suspected AI exposure or auth failure, immediately **Suspend Web Service** or verify `MORPHIX_PUBLIC_AI_ENABLED=false` and redeploy.
- **Verification:** Confirm `GET /api/v1/health` returns `{"status":"ok","ai_available":false,"deployment_profile":"public"}`.

### 2.3 Database Schema & Data (PostgreSQL 16 / Neon)
- **Target RTO:** `< 10 minutes` (Neon branch/PITR) or `< 1 minute` (local `MXBK02` drill baseline)
- **Rules:**
  - Prefer **additive, backward-compatible migrations** so rolling back app code does not require destructive schema drops.
  - **Neon Free** retains a **6-hour restore window** for Point-in-Time Recovery (branching from pre-migration timestamp).
  - For durable backups beyond 6 hours, restore an encrypted `MXBK02` archive via `backend/distributed_backup.py` into a **clean, empty** target database, apply post-restore revocation tombstones, verify integrity, and switch `MORPHIX_DATABASE_URL` atomically.
- **Verification:** Run `pg_check_integrity` / `GET /api/v1/health` and confirm revoked workspaces/grants remain revoked.

### 2.4 Redis / Upstash Rate Limiter
- **Procedure:** Rotate credentials or revert `MORPHIX_REDIS_URL` to a healthy instance. Because `MORPHIX_RATE_LIMIT_FAIL_CLOSED=true`, the API safely returns `503` during outages rather than exposing unprotected endpoints.

### 2.5 Local Windows Studio
- **Procedure:**
  1. Run `.\stop-morphix.ps1` (waits for active jobs).
  2. Check out the previous known-good Git commit (`git checkout <sha>`).
  3. Rebuild frontend (`npm run build`) and restart with `.\start-morphix.ps1`.
  4. Automatic pre-migration SQLite backups live under `%LOCALAPPDATA%\MorphixAI\storage\backups\`. Never overwrite a real workspace database without backing it up first.

---

## 3. Post-Rollback Verification Checklist

- [ ] `GET /api/v1/health` returns HTTP `200` with `database: "ok"` and `ai_available: false` (in `public`/staging).
- [ ] `GET /docs` and `GET /openapi.json` return HTTP `404` in `public`/staging.
- [ ] Unauthenticated requests to `/api/v1/projects` return HTTP `401`.
- [ ] Security headers (`CSP`, `HSTS`, `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`) are present.
- [ ] Record root cause, affected commit SHA, duration, and follow-up test case before re-attempting deployment.
