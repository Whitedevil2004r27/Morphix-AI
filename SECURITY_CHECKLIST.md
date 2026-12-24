# Morphix AI — Deployment Security Checklist

Every control below reflects the actual repository state as of `2026-12-25`.

---

## 1. Verified Local & Repository Controls (`PASSED`)

- [x] **Fail-closed public AI gate:** `MORPHIX_PUBLIC_AI_ENABLED=false` in `.env.staging.example`, `.env.production.example`, `deploy/.env.public.example`, and `docs/RELEASE_GATE_REGISTRY.json`. Even if enabled in `public` mode, `require_ai_enabled()` returns HTTP `503` without valid Ed25519 owner authorization covering exact `G01`–`G13` digests.
- [x] **Anonymous workspace isolation:** 256-bit cryptographically random workspace keys stored as SHA-256 digests (`owner`) only; strict server-issued sessions mandatory in `public` profile; cross-workspace BOLA denied.
- [x] **Proxy IP spoofing fixed (`SEC-01`):** `deploy/nginx.conf` uses `X-Forwarded-For $remote_addr` and `abuse_service.py` walks XFF right-to-left skipping only `MORPHIX_TRUSTED_PROXIES`.
- [x] **PostgreSQL role init escaping fixed (`SEC-02`):** `deploy/postgres-init-roles.sh` uses `psql -v app_pass` + `format(..., %L, :'app_pass')`.
- [x] **Public API docs suppressed (`SEC-03`):** `/docs` and `/openapi.json` are disabled automatically when `MORPHIX_DEPLOYMENT_PROFILE=public`.
- [x] **Cleanup endpoint rate-limited (`SEC-05`):** `POST /api/v1/workspace/cleanup` enforces `4 req/min` per workspace.
- [x] **Mid-job worker lease abort (`BUG-01`):** `WorkerLeaseGuard` calls `on_lease_lost=ev.set` if lease renewal fails.
- [x] **Security response headers:** `CSP`, `Cache-Control: no-store`, `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`, `Permissions-Policy`, `CORP`, and `HSTS` (public mode).
- [x] **Zero secrets/weights tracked in Git:** Verified clean commit (`5983fc5`) with `.gitignore` blocking `.env`, `.onnx`, `.task`, `.sqlite`, `.db`, `.key`, `.pem`, `.log`, and private media.
- [x] **Container CVE scan (`G10 PASSED`):** `0` CRITICAL / `0` HIGH CVEs across all 5 pinned Docker Compose staging images and 3 copied runtime libraries.
- [x] **Lint & unit checks passing:** Ruff (`0` errors), frontend telemetry (`8/8`), Vite build (`944 ms` / `1.37 s`), targeted backend pytest (`99 passed`).

---

## 2. Proposed / Pre-Deploy Actions (Before Opening Private Staging)

- [ ] **Resolve GitHub Dependabot moderate alert:** Inspect `https://github.com/Whitedevil2004r27/Morphix-AI/security/dependabot/1` and patch the flagged dependency.
- [ ] **Slim control-plane container:** Split `cv2`/`av`/`onnxruntime` out of the free-tier hosted backend so it fits inside 512 MB RAM safely without loading unused CV stacks.
- [ ] **Private staging access gate:** Enable **Cloudflare Access** (email allowlist / one-time PIN, free up to 50 users) in front of the staging frontend so uninvited visitors cannot reach the staging UI.
- [ ] **TLS enforcement:** Verify `sslmode=verify-full` on Neon PostgreSQL and `rediss://` TLS on Upstash Redis.
- [ ] **Same-origin cookie boundary:** Route `/api/v1/*` same-origin via custom domain or proxy, **or** disable cookies (`MORPHIX_SESSION_COOKIE_ENABLED=false`) for header-only staging.
- [ ] **Rate-limit fail-closed check:** Confirm stopping/misconfiguring Redis returns HTTP `503` (never silently bypasses limits).
- [ ] **Remove Valkey CLI password (`SEC-06`):** Move `--requirepass` out of `docker-compose.yml` command args into a mounted config/secret file.

---

## 3. Hard Blockers for Public Production (`BLOCKED` / `EXTERNAL_GATES_PENDING`)

- [ ] **`G02` — Model weight licensing:** Obtain written hosted-inference permission for ArcFace R50, GHOST 1.0, and GHOST converter (or clean-room replacements).
- [ ] **`G07` — Real-world consented adult quality:** Populate authorized adult test suite and complete perceptual review.
- [ ] **`G11` — Independent external penetration test:** Complete third-party security assessment and remediate findings.
- [ ] **`G12` — 24h human moderation ops:** Staff abuse triage rota and publish legal takedown contact.
- [ ] **`G13` — Sustainable zero-paywall hosting & funding:** Provision production domain, TLS, managed PG, private S3 + off-site backups, and funded GPU workers.
- [ ] **`G14` — Offline Ed25519 owner launch authorization:** Sign release authorization only after `G01`–`G13` are all `PASSED`.
