# Morphix AI — Independent External Security Test & Penetration Testing Scope

> **Honest Status Notice (Phase 3.4):** Internal automated and 14-control live staging security verification has been performed (`docs/INTERNAL_SECURITY_ASSESSMENT.md`) and real Trivy `0.77.0` container scans have been run (`docs/CONTAINER_VULNERABILITY_REPORT.md`). **No independent third-party penetration test or security certification has occurred yet.** Per `docs/RELEASE_GATE_REGISTRY.json`, Gate 11 (`G11_EXTERNAL_SECURITY_ASSESSMENT`) remains **`BLOCKED`** (`independent_assessor_verified: false`) until an accredited independent assessor completes testing and retest verification. Zero-cost FOSS sponsorship paths (OSTIF & NLnet) are drafted in [GRANT_APPLICATION_DRAFTS.md](GRANT_APPLICATION_DRAFTS.md).

## 1. Engagement Objective

Validate that Morphix AI's login-free anonymous workspace architecture, media ingestion parsers, worker/publication boundaries, and containerized staging stack enforce strict tenant isolation, abuse resistance, and data minimization before any public beta launch.

## 2. In-Scope Targets (Isolated Staging Environment Only)

| Component | Target Details |
|---|---|
| **Reverse Proxy & TLS** | Nginx (`deploy/nginx.conf`), TLS 1.2/1.3 cipher suites, HSTS, CSP, `X-Frame-Options`, `X-Content-Type-Options`, request body size & upload timeouts |
| **Anonymous Session & AuthZ** | `POST/GET/DELETE /api/v1/session`, 256-bit workspace keys, SHA-256 server-side hashing, `Secure`/`HttpOnly`/`SameSite=Strict` cookies, `X-CSRF-Token` validation, strict public session enforcement, sliding expiry, revocation |
| **Object-Level Authorization (BOLA/IDOR)** | Cross-workspace access attempts across `/projects`, `/media`, `/detections`, `/jobs`, `/exports`, thumbnails, previews, and downloads using predicted/stolen UUIDs |
| **Media Ingestion & Native Parsers** | `POST /api/v1/media` (PyAV/FFmpeg container demuxers, Pillow/EXIF image parsers, OpenCV decoders): polyglots, decompression bombs, corrupt H.264/MP4 atoms, oversized chunked streams, SSRF/redirect payloads, path traversal filenames |
| **Cryptographic Release Gate & Backups** | PyCA `cryptography==51.0.1` Ed25519 signature verification, multi-key rotation & revocation (`MORPHIX_RELEASE_AUTHORIZATION_PUBKEYS`/`REVOKED_KEY_IDS`), `MXBK02` AES-256-GCM + scrypt KDF bounds + AAD header authentication (`media_backup.py` & `distributed_backup.py`) |
| **Consent, Disclosure & Release Gates** | Attempted generation/export without consent, stale consent replay after media/assignment change, grant revocation races during worker publication, attempts to bypass `public_release_eligibility()` or `verify_release_authorization()` |
| **Abuse & Rate Limiting** | Distributed `RedisRateLimiter` bypasses against Valkey 8 (`--requirepass` authenticated), exact proxy IP trust boundary (`MORPHIX_TRUSTED_PROXIES=["127.0.0.1","172.28.0.10"]`, static Nginx edge IP `172.28.0.10`), concurrency races, session flooding, storage/job quota exhaustion, abuse report flooding |
| **Data & Secret Isolation** | Public `/api/v1/health` minimization, `/api/v1/system/capabilities` 403 enforcement in public mode, error sanitization, log redaction, VersityGW private S3 bucket access controls, PostgreSQL 16 `sslmode=verify-full` + least-privilege role separation, zero backend host ports, container non-root & internal network isolation |

## 3. Explicitly Out of Scope

- Production/public internet infrastructure (none deployed).
- Developer personal workstations or non-staging networks.
- Volumetric DDoS testing against third-party networks or shared hosting providers.
- Real non-consensual human media or unauthorized copyrighted datasets (testers must use synthetic media or explicitly consented tester-owned portraits only).

## 4. Test Environment Prerequisites

Before engaging an independent assessor:
1. Provision the isolated staging stack (`docs/INFRASTRUCTURE_INSTALLATION.md`) with PostgreSQL, Redis/Valkey, private S3-compatible storage, and Nginx TLS.
2. Confirm `MORPHIX_DEPLOYMENT_PROFILE=public` and `MORPHIX_TRUSTED_PROXIES` match the staging proxy only.
3. Provide the assessor with synthetic test fixtures, OpenAPI schema, `docs/SECURITY_AUDIT.md`, and `docs/SBOM.json`.

## 5. Exit Criteria for Public Beta Clearance

- **Zero Critical or High** unresolved findings.
- Every Medium finding either remediated and retested or explicitly risk-accepted with documented compensating controls by the project owner.
- Written executive summary and retest attestation stored outside public source control, with redacted completion metadata recorded in `docs/RELEASE_CHECKLIST.md`.
