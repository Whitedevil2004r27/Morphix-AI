# Morphix AI — Private HTTPS & Container Staging Guide (Phase 3.0)

## 1. Verified Live Private HTTPS Staging (Loopback TLS — 2026-12-19)

Using WSL 2 `/usr/bin/openssl` (ephemeral self-signed SAN `IP:127.0.0.1,DNS:localhost` cert) and Uvicorn (`--ssl-keyfile` + `--ssl-certfile`) on `https://127.0.0.1:8443` with `MORPHIX_DEPLOYMENT_PROFILE=public`, `MORPHIX_STRICT_SESSIONS=true`, `MORPHIX_SESSION_COOKIE_ENABLED=true`, `MORPHIX_SESSION_COOKIE_SECURE=true`, `MORPHIX_PUBLIC_AI_ENABLED=false`, we verified live:
- TLS handshake + `Strict-Transport-Security: max-age=63072000; includeSubDomains` + `X-Frame-Options: DENY` + strict CSP.
- Minimized `GET /api/v1/health` (`ai_available: false`, zero hardware/provider fields) and `403` on `GET /api/v1/system/capabilities`.
- `POST /api/v1/session` sets `HttpOnly; Secure; SameSite=strict` cookie.
- Cookie-backed `POST /api/v1/projects` fails `403` without `X-CSRF-Token` and succeeds `201` with valid `X-CSRF-Token`.
- Hostile `Host` and `Origin` headers rejected `403`; AI routes fail closed `503`.

## 2. Verified Live 2-Process Multi-Instance API Verification (Phase 3.0 & Phase 3.1)

Ran two separate Uvicorn processes (`127.0.0.1:8011` and `127.0.0.1:8012`) against a shared isolated SQLite WAL database:
- Anonymous sessions created on Process A worked immediately on Process B (`200`).
- Cross-workspace isolation returned `404` across processes.
- Operator suspension blocked BOTH processes immediately (`403`); revocation on Process B invalidated Process A immediately (`401`).
- **Phase 3.0 baseline** (Schema 30, 10 concurrent sessions, 90 requests): `31.85 req/s` (`2.825 s` wall, `121.92 ms` median, `255.97 ms` p95, `358.84 ms` max, 0 SQLite lock errors).
- **Phase 3.1 re-verification** (Schema 31, 10 concurrent sessions, 90 requests): **`52.81 req/s`** (`1.704 s` wall, `77.75 ms` median, **`187.58 ms` p95**, `311.61 ms` max, 0 SQLite lock errors).

## 3. Hardened Docker Compose Staging Stack (`deploy/docker-compose.yml`)

Prepared (non-root containers, `no-new-privileges: true`, resource limits, healthchecks, `depends_on: condition: service_healthy`, internal-only `postgres` + `redis` + `minio` network, dedicated `maintenance` worker, `MORPHIX_PUBLIC_AI_ENABLED=false`).
**Pending Owner Approval:** Docker Desktop / Docker Engine is not installed on this Windows host. See `docs/INFRASTRUCTURE_INSTALLATION.md` for Option A vs. Option B (recommended: headless Docker Engine inside WSL 2 `Ubuntu-24.04`) vs. Option C comparison and exact commands to run after owner approval.
