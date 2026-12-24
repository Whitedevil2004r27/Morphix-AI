# Morphix AI — Advanced Internal Security Assessment Report (Phase 3.3)

**Assessment Date:** 2026-12-21
**Scope:** Controlled internal security testing against the live hardened 7-container HTTPS staging stack (`https://127.0.0.1:8443`, `deployment_profile=public`, 2 FastAPI replicas, PostgreSQL 16 `sslmode=verify-full`, Valkey 8, VersityGW S3) plus automated unit/integration security regression tests (`test_phase29.py`–`test_phase33.py`).
**Important Disclosure:** This is a **controlled internal engineering assessment**, NOT an independent third-party penetration test. Independent external penetration testing remains a mandatory unresolved release gate (Gate 11 in [RELEASE_CHECKLIST.md](RELEASE_CHECKLIST.md), scoped in [EXTERNAL_SECURITY_TEST_SCOPE.md](EXTERNAL_SECURITY_TEST_SCOPE.md)).

---

## 1. Live Staging Control Verification Matrix (14/14 PASS)

| # | Security Control / Attack Vector | Target / Method | Measured Result | Verdict |
|---:|---|---|---|---|
| 1 | **Public `/health` Minimization & AI Fail-Closed** | `GET /api/v1/health` | HTTP `200`, `ai_available=false`, `public_release_eligible=false`, zero hardware/model/embedding leakage | **PASS** |
| 2 | **Security Response Headers** | `GET /api/v1/health` via Nginx TLS | `CSP`, `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`, `HSTS max-age=63072000; includeSubDomains`, `Cache-Control: no-store` | **PASS** |
| 3 | **Operator Diagnostics Restriction** | `GET /api/v1/system/capabilities` | HTTP `403 Forbidden` | **PASS** |
| 4 | **Forged Client Workspace Key / Session Fixation** | `GET /api/v1/projects` with client-invented 64-hex key | HTTP `401 Unauthorized` (`strict_sessions=true`) | **PASS** |
| 5 | **Anonymous Session Cookie Hardening** | `POST /api/v1/session` `Set-Cookie` header | `HttpOnly`, `Secure`, `SameSite=Strict` verified | **PASS** |
| 6 | **CSRF Enforcement** | Cookie-authenticated `POST /api/v1/projects` without `X-CSRF-Token` | HTTP `403 Forbidden` | **PASS** |
| 7 | **Broken Object-Level Authorization (BOLA)** | Workspace B reads Workspace A's private project UUID | HTTP `404 Not Found` (zero cross-workspace access or existence leak) | **PASS** |
| 8 | **Public AI Endpoint Triple-Lock Gate** | Valid session + CSRF + consent `POST /api/v1/detections` | HTTP `503 Service Unavailable` | **PASS** |
| 9 | **SQL Injection Probe** | `GET /api/v1/projects/'%20OR%20'1'='1` | HTTP `422 Unprocessable Entity` (parameterized queries + UUID validation, zero 500s) | **PASS** |
| 10 | **Untrusted CORS Origin Rejection** | `OPTIONS /api/v1/projects` with `Origin: https://evil.attacker.example` | HTTP `403`, no `Access-Control-Allow-Origin` header | **PASS** |
| 11 | **Path Traversal & Malformed Media Upload** | Multipart upload `filename="../../evil.mp4"` with bogus bytes | HTTP `415 Unsupported Media Type`, zero files written | **PASS** |
| 12 | **Session Revocation & Replay Denial** | `DELETE /api/v1/session` then immediate replay of revoked key | HTTP `401 Unauthorized` immediately | **PASS** |
| 13 | **PostgreSQL `sslmode=verify-full` & Least-Privilege Role** | `pg_stat_ssl` + `CREATE TABLE` probe as `morphix_app` | `ssl=True`, `TLSv1.3` (`TLS_AES_256_GCM_SHA384`), `InsufficientPrivilege` DDL denied | **PASS** |
| 14 | **Private S3 Unauthenticated Object Access** | Direct HTTP GET to VersityGW object URL | HTTP `403 Forbidden` | **PASS** |

---

## 2. Automated Cryptographic & Architectural Security Tests Verified (`test_phase33.py`)

- **RFC 8032 Ed25519 Mandatory Release Authorization:** Verified official RFC 8032 test vector #1, tamper rejection, missing signing key fail-closed, `release_version` mismatch fail-closed, missing/expired `expires_at` fail-closed, missing `gates_cleared` fail-closed, `revoked: true` fail-closed, and Windows/POSIX file ACL checks.
- **Narrowed Proxy CIDR Anti-Spoofing (`172.28.0.0/24`):** Verified `client_ip()` honors `X-Forwarded-For` from Nginx (`172.28.0.10`) while ignoring spoofed `X-Forwarded-For` headers from default bridge containers (`172.17.0.5`).
- **Post-Restore Revocation Enforcement (`media_backup.py`):** Verified encrypted `MXBK01` archive authentication rejects wrong passphrases and 1-bit ciphertext flips, and post-backup revocation tombstones permanently purge revoked/deleted media during isolated restore.

---

## 3. Residual Risks & Non-Waivable External Gaps

1. **No Independent External Pentest Yet:** Required before any public internet exposure (Gate 11; candidate sponsorship via OSTIF / NLnet documented in [FREE_HOSTING_RESEARCH.md](FREE_HOSTING_RESEARCH.md)).
2. **No Container OS CVE Scanner Installed Locally:** `trivy`/`grype` should run automatically in future CI pipelines against the `@sha256`-pinned images and [STAGING_SBOM.json](STAGING_SBOM.json).
3. **Self-Signed Staging Nginx Cert:** Loopback private staging uses a self-signed certificate; public deployment requires automated ACME/Let's Encrypt certificates behind a hardened CDN/WAF edge.
4. **Determined Abuse & Self-Attested Consent:** Anonymous rate limits and quotas deter opportunistic abuse but cannot stop distributed botnets alone; anonymous self-attestation cannot legally prove third-party consent by itself.
