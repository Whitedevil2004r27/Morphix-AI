# Morphix AI — Future Production Public Deployment Blueprint (Phase 3.4)

> **Status: Staging Architecture Hardened & Verified — Public AI Launch Remains `BLOCKED` (`MORPHIX_PUBLIC_AI_ENABLED=false`).**  
> Do **NOT** deploy Morphix AI publicly until every single one of the 14 gates in [RELEASE_GATE_REGISTRY.json](RELEASE_GATE_REGISTRY.json) / [RELEASE_CHECKLIST.md](RELEASE_CHECKLIST.md) is `PASSED`. Even if `MORPHIX_PUBLIC_AI_ENABLED=true` is set in `deployment_profile=public`, the fail-closed `public_release_eligibility()` gate returns HTTP `503` unless valid, unrevoked, unexpired PyCA Ed25519 owner-signed release authorization covers the exact manifest + model SHA-256 digests and all gates `G01`–`G13` pass.

---

## 1. Production Reference Architecture (100% Free, Login-Free, Private by Default)

```text
Internet (HTTPS/443, TLS 1.2/1.3)
   │
   ▼
[ Edge Reverse Proxy — Non-Root Nginx / Caddy (Static IP on edge net: 172.28.0.10) ]
   │  Strict CSP, HSTS, X-Frame-Options: DENY, 512 MiB streaming upload, exact trusted-proxy IP
   ▼
[ Stateless FastAPI Control Plane Replicas (2+ non-root containers, zero public ports) ]
   │  256-bit anonymous sessions, Secure/HttpOnly/SameSite=Strict cookies, X-CSRF-Token
   │  MORPHIX_DEPLOYMENT_PROFILE=public, MORPHIX_STRICT_SESSIONS=true, fail-closed AI gate
   ├──────────────────────────┬──────────────────────────┐
   ▼ (internal net, TLS)      ▼ (internal net, auth)     ▼ (internal net, SigV4)
[ PostgreSQL 16 ]          [ Valkey 8 (--requirepass) ] [ Private S3 Object Storage ]
  sslmode=verify-full        Atomic Lua sliding window    Private bucket, zero public URLs
  Least-privilege app role   Fail-closed (503) on outage  24h lifecycle + quota caps
  Separate migration role    Per-IP & per-workspace caps  Encrypted MXBK02 backups
   ▲
   │ (Private WireGuard / VPC tunnel, least-privilege worker role + S3 IAM)
[ Dedicated GPU Worker Pool (Single-GPU concurrency per 4 GiB VRAM node) ]
  Fenced WorkerLeaseGuard, heartbeat renewal, crash-consistent staged publication,
  consent/suspension revalidation immediately before publication & download
```

---

## 2. Verified Reference Templates (`deploy/`)

- [`deploy/Dockerfile.backend`](../deploy/Dockerfile.backend) — Non-root Linux API & maintenance image (`morphix`, UID/GID `10001`), includes `media_backup.py` and `distributed_backup.py`, zero bundled model weights.
- [`deploy/Dockerfile.frontend`](../deploy/Dockerfile.frontend) — Multi-stage Vite build served by `nginxinc/nginx-unprivileged` on port `8443` with same-origin `/api/v1` proxy.
- [`deploy/nginx.conf`](../deploy/nginx.conf) — TLS 1.2/1.3, strict CSP, `Referrer-Policy: no-referrer`, `X-Content-Type-Options: nosniff`, `proxy_request_buffering off` for streaming media uploads.
- [`deploy/docker-compose.yml`](../deploy/docker-compose.yml) — Live-verified 7-container `@sha256`-pinned stack (`frontend` pinned to `172.28.0.10`, `backend-1`, `backend-2`, `maintenance`, `postgres` with `sslmode=verify-full`, `valkey` with `--requirepass`, private `s3` VersityGW).
- [`deploy/docker-compose.hybrid.yml`](../deploy/docker-compose.hybrid.yml) — Loopback-only (`127.0.0.1`) overlay for native Windows RTX 2050 DirectML worker integration.
- [`deploy/.env.public.example`](../deploy/.env.public.example) — Hardened public-profile environment template (all secrets injected out-of-band, never committed).

---

## 3. Mandatory Pre-Launch Operational Checklist

1. **Secrets & Key Management:** Store PostgreSQL CA/TLS keys, Valkey password, S3 IAM keys, backup passphrases, and Ed25519 **offline** release-signing private key outside source control and outside runtime API containers (API containers receive only the Ed25519 public key(s) in `MORPHIX_RELEASE_AUTHORIZATION_PUBKEYS`).
2. **Container Image Patching (Gate 10):** Rebuild and re-scan all images with `aquasec/trivy` until zero unwaived `CRITICAL` or exploitable `HIGH` CVEs remain (see [CONTAINER_VULNERABILITY_REPORT.md](CONTAINER_VULNERABILITY_REPORT.md)).
3. **Backup & Disaster Recovery (Gate 9):** Schedule automated encrypted `MXBK02` (`AES-256-GCM` + `scrypt`) backups via `backend/distributed_backup.py` into a separate encrypted backup bucket, with periodic isolated restore + post-restore revocation tombstone drills (see [DISTRIBUTED_BACKUP_RECOVERY.md](DISTRIBUTED_BACKUP_RECOVERY.md)).
4. **Incident & Abuse Operations (Gate 12):** Confirm 24-hour human moderation coverage for `POST /api/v1/reports` and `python -m app.admin` suspension/revocation runbooks ([ABUSE_RESPONSE.md](ABUSE_RESPONSE.md), [INCIDENT_RESPONSE.md](INCIDENT_RESPONSE.md)).
5. **Sustainable Zero-Paywall Capacity (Gate 13):** Provision funded/grant-backed GPU + control-plane capacity sized per [PUBLIC_BETA_CAPACITY.md](PUBLIC_BETA_CAPACITY.md) and [OPERATING_COSTS.md](OPERATING_COSTS.md) without introducing logins, subscriptions, credits, or paid queue priority.
