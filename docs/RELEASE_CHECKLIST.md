# Morphix AI — Authoritative Pre-Public Release Readiness Checklist (Schema 3.7.0)

**Authoritative Source:** [RELEASE_GATE_REGISTRY.json](RELEASE_GATE_REGISTRY.json) (validated programmatically by `backend/app/release_gates.py`)
**Release Lifecycle State:** **`EXTERNAL_GATES_PENDING`**
**Overall Public Release Status:** **BLOCKED** (`ready_for_owner_authorization=false`)
**Mutually Exclusive Gate Totals (14 Total):** `PASSED=8` · `PARTIAL=1` · `BLOCKED=5` · `NOT VERIFIED=0`
**Canonical G01–G13 Evidence Snapshot SHA-256:** `8ab5868058476ea5a380dc29c6c0faace22122b15a071bfa31d932b9b692f6c1`
**Last Registry Update:** `2026-12-22`

> **Accounting Integrity & Non-Circular Lifecycle Policy:** Every gate carries exactly one mutually exclusive status (`PASSED`, `PARTIAL`, `BLOCKED`, or `NOT VERIFIED`). Prerequisite readiness (`READY_FOR_OWNER_AUTHORIZATION`) is evaluated strictly across `G01`–`G13` independently of `G14`. Moving to `AUTHORIZED_FOR_RELEASE` additionally requires valid offline Ed25519 owner authorization bound to the canonical `evidence_snapshot_sha256`, manifest/model SHA-256s, deployment config identity, scope, key ID, and expiry. Moving to `RELEASED` additionally requires separate deployment approval and verified production configuration.

---

## 14-Gate Authoritative Matrix

| # | Gate ID | Gate | Status | Responsible | External Dependency | Approval Required | Verified |
|---:|---|---|---|---|---|---|---|
| **1** | `G01_APP_LICENSE` | Application Source Open-Source License | **PASSED** | Project Owner | None | Owner approved Apache-2.0 in Phase 3.2 | `2026-12-22` |
| **2** | `G02_AI_MODEL_CLEARANCE` | AI Model Weight Licensing & Provenance Clearance | **BLOCKED** | Project Owner / Legal | InsightFace & AI-Forever written license OR clean-room training grant & consented dataset | Explicit owner approval before sending licensing inquiries or funding clean-room training | `2026-12-21` |
| **3** | `G03_SIGNED_RELEASE_AUTH` | Audited Cryptographic Release Authorization Enforcement | **PASSED** | Engineering / Security | None | None for technical control (actual launch signature is Gate 14) | `2026-12-22` |
| **4** | `G04_ANONYMOUS_ISOLATION` | Free, Login-Free Anonymous Workspace Isolation | **PASSED** | Engineering | None | None | `2026-12-22` |
| **5** | `G05_SCALABLE_DATABASE` | Scalable Dual-Engine Database & Migration Parity (SQLite + PostgreSQL 16) | **PASSED** | Engineering / Database | Future production managed PostgreSQL provisioning (tracked in G13) | None for staging verification | `2026-12-21` |
| **6** | `G06_DISTRIBUTED_SERVICES_AND_HYBRID_GPU` | Hardened Distributed Services & Hybrid DirectML GPU Worker | **PASSED** | Engineering / DevOps | Future production GPU worker cluster (tracked in G13) | None for staging verification | `2026-12-22` |
| **7** | `G07_REAL_WORLD_QUALITY` | Real-World Consented Adult Perceptual Quality Validation | **BLOCKED** | Project Owner / QA | Explicitly consented adult test participants | Written adult participant consent records | `2026-12-21` |
| **8** | `G08_GPU_SUSTAINED_PERFORMANCE` | GPU Pipeline Optimization & Sustained Thermal/Memory Stability | **PASSED** | Engineering / GPU Performance | Re-benchmark on future production cloud GPU once selected | None | `2026-12-21` |
| **9** | `G09_BACKUP_AND_RECOVERY` | Distributed PostgreSQL + S3 Encrypted Backup & Post-Restore Revocation | **PASSED** | Engineering / SRE | Off-site encrypted backup bucket provisioning in production (tracked in G13) | None for staging drill | `2026-12-22` |
| **10** | `G10_CONTAINER_VULN_SCAN` | Container Vulnerability Scanning, Pinning & Supply-Chain Hygiene | **PASSED** | Engineering / Security | Upstream Debian/Alpine/PostgreSQL/Valkey/VersityGW patched container digests | Security sign-off on patched image rebuilds and any documented low-risk waivers | `2026-12-22` |
| **11** | `G11_EXTERNAL_SECURITY_ASSESSMENT` | Independent External Penetration Test & Security Assessment | **BLOCKED** | Project Owner / External Assessor | Independent security firm or OSTIF/NLnet FOSS audit sponsorship | Owner approval to submit OSTIF/NLnet application or fund independent assessment | `2026-12-21` |
| **12** | `G12_ABUSE_AND_MODERATION_OPS` | Consent Enforcement, Mandatory Disclosure & 24h Abuse Moderation Operations | **PARTIAL** | Project Owner / Operations | Human moderation rota & legal abuse contact setup | Owner operational readiness sign-off | `2026-12-21` |
| **13** | `G13_PUBLIC_HOSTING_AND_FUNDING` | Sustainable Zero-Paywall Public Hosting, Domain, TLS & Capacity | **BLOCKED** | Project Owner | Grant award, donations, or owner hosting budget + cloud/domain provider | Explicit owner approval for spending, grant submission, and infrastructure provisioning | `2026-12-21` |
| **14** | `G14_OWNER_LAUNCH_AUTHORIZATION` | Final Owner Offline Ed25519 Public Launch Authorization | **BLOCKED** | Project Owner | Completion of external gates G02, G07, G11, G12, and G13 | Explicit Owner offline Ed25519 launch signature | `2026-12-22` |

---

## Gate Details, Evidence & Revocation Conditions

### Gate 1 — `G01_APP_LICENSE` (Application Source Open-Source License) — **PASSED**
- **Description:** Root open-source license, copyright notice, third-party notices, and SBOM covering application source code separately from third-party AI model weights.
- **Verification Evidence:** Root LICENSE (Apache-2.0), NOTICE (Copyright 2026 Morphix AI Contributors), THIRD_PARTY_NOTICES.md, docs/SBOM.json (144 components), and docs/STAGING_SBOM.json (353 components covering all 5 Phase 3.7 images with exact SHA-256 hashes for copied runtime libraries) verified 2026-12-22.
- **Mandatory Requirements:** Root Apache-2.0 LICENSE and NOTICE present and owner-approved; THIRD_PARTY_NOTICES.md and CycloneDX 1.5 SBOMs up to date including PyCA cryptography==51.0.1; Explicit legal separation between application source code and pretrained AI model weights
- **Revocation Conditions:** Introduction of incompatible copyleft runtime dependency in source distribution; Unattributed third-party package or accidental inclusion of restricted model weights in repository

### Gate 2 — `G02_AI_MODEL_CLEARANCE` (AI Model Weight Licensing & Provenance Clearance) — **BLOCKED**
- **Description:** Verified legal permission for free public hosted inference (and redistribution if bundled) across all required AI models.
- **Verification Evidence:** 2/5 cleared (face_detection_yunet_2023mar.onnx MIT; face_landmarker.task Apache-2.0). 3/5 blocked (arcface_w600k_r50.onnx InsightFace NC-Research; ghost_1_256.onnx and arcface_converter_ghost.onnx unverified ONNX conversion + VGGFace2/CelebA-HQ dataset restrictions). Dated search (2026-12-21) found no cleared MIT/Apache-2.0 swap generator; Approach C geometric compositing evaluated and NOT adopted (docs/MODEL_CLEARANCE_STATUS.md, docs/MODEL_ALTERNATIVES_REPORT.md, docs/GEOMETRIC_COMPOSITING_FEASIBILITY.md).
- **Mandatory Requirements:** Written hosted-inference permission for InsightFace ArcFace R50, GHOST 1.0 generator, and GHOST identity converter OR legally cleared clean-room replacement weights; Verified training-data provenance and ONNX conversion rights; Manifest eligibility states updated to public_inference_permitted only upon documented legal proof
- **Revocation Conditions:** Rightsholder withdrawal of permission or license termination; Discovery of unauthorized training-data provenance or model artifact SHA-256 mismatch

### Gate 3 — `G03_SIGNED_RELEASE_AUTH` (Audited Cryptographic Release Authorization Enforcement) — **PASSED**
- **Description:** Technical enforcement of audited Ed25519 signature verification, key rotation/revocation, manifest/model digest binding, and fail-closed startup gating (distinct from issuing launch approval in G14).
- **Verification Evidence:** Migrated backend/app/engine/interfaces.py and backend/app/engine/models.py to PyCA cryptography==51.0.1 Ed25519 with multi-key rotation, revocation, non-circular G01-G13 evidence_snapshot_sha256 + deployment_config_id + authorization_scope bindings, and lifecycle regression tests in tests/test_phase34.py & tests/test_phase35.py (docs/CRYPTOGRAPHIC_SECURITY_REVIEW.md, docs/RELEASE_LIFECYCLE.md).
- **Mandatory Requirements:** Audited PyCA cryptography==51.0.1 Ed25519 verification replacing custom pure-Python primitives; Multi-key rotation (MORPHIX_RELEASE_AUTHORIZATION_PUBKEYS) and key revocation (MORPHIX_RELEASE_AUTHORIZATION_REVOKED_KEY_IDS); Unsigned, expired, revoked, malformed, or digest-drifted approvals fail closed (503)
- **Revocation Conditions:** Compromise of offline Ed25519 signing key; Critical vulnerability in PyCA cryptography library or regression bypassing fail-closed check

### Gate 4 — `G04_ANONYMOUS_ISOLATION` (Free, Login-Free Anonymous Workspace Isolation) — **PASSED**
- **Description:** Strict server-issued 256-bit anonymous sessions, cookie + CSRF protection, cross-workspace BOLA isolation, instant session revocation, and zero login/paywall friction.
- **Verification Evidence:** Verified across 198 backend pytest tests, 14 live Phase 3.7 staging security controls (docs/INTERNAL_SECURITY_ASSESSMENT.md), fresh Phase 3.7 27-step live Microsoft Edge E2E (2026-12-21T21:06:53Z, 62.7 s, 3.71 ms drift, zero errors/leaks), and fresh Phase 3.7 Edge+Chrome hardened PostgreSQL-only Distroless staging UI verification.
- **Mandatory Requirements:** Zero login, registration, OAuth, subscriptions, credits, or paid priority; Strict server-issued sessions in public profile with Secure/HttpOnly/SameSite=Strict cookies and X-CSRF-Token; Cross-workspace reads/writes/downloads denied (404/401) and revoked sessions immediately invalidated
- **Revocation Conditions:** Any BOLA/IDOR cross-workspace data exposure or CSRF bypass; Introduction of mandatory accounts, login walls, or paid tiers

### Gate 5 — `G05_SCALABLE_DATABASE` (Scalable Dual-Engine Database & Migration Parity (SQLite + PostgreSQL 16)) — **PASSED**
- **Description:** Schema 31 versioned migrations across local SQLite (34 tables) and live TLS-verified PostgreSQL 16 (32 tables) with least-privilege runtime role, pooling, and verified SQLite-to-PG migration.
- **Verification Evidence:** Live PostgreSQL 16.16 staging with TLSv1.3 sslmode=verify-full, 32-table Schema 31 DDL, migrate_pg.py parity drill, and PG restart recovery (11.51 s) verified (docs/LIVE_INFRASTRUCTURE_VERIFICATION.md, docs/DATABASE_PARITY_REPORT.md).
- **Mandatory Requirements:** PostgreSQL 16 with sslmode=verify-full, separate migrator and least-privilege morphix_app role; Connection pooling with check_connection health checks and TCP keepalives; Transactional migrate_pg.py parity and automatic pre-migration backups
- **Revocation Conditions:** Schema drift between SQLite and PostgreSQL DDL; Loss of TLS verification or least-privilege role separation

### Gate 6 — `G06_DISTRIBUTED_SERVICES_AND_HYBRID_GPU` (Hardened Distributed Services & Hybrid DirectML GPU Worker) — **PASSED**
- **Description:** Authenticated Valkey 8 fail-closed rate limiting, exact reverse-proxy IP trust boundary, private VersityGW S3 storage, zero exposed backend ports, and fenced hybrid GPU worker execution.
- **Verification Evidence:** Phase 3.7 hardened 7-container PostgreSQL-only Distroless + Go 1.27.5 VersityGW staging verified live (2026-12-21T21:08:28Z): both Distroless API replicas (backend-1, backend-2) and maintenance worker healthy with zero libsqlite3/libuuid files, Valkey rejects unauthenticated PING (AuthenticationError) and accepts authenticated PING, Nginx edge pinned to 172.28.0.10, backend host ports null, VersityGW private S3 returns 403 unauth, and fresh Phase 3.7 15/15 hybrid Windows RTX 2050 DirectML GPU worker lifecycle passed (48/48 frames replaced, 0 skipped, 14.68 FPS in 3.27 s, docs/HYBRID_GPU_VERIFICATION.md).
- **Mandatory Requirements:** Valkey 8 enforces --requirepass authentication and fail-closed Lua sliding windows; Nginx edge pinned to static IP 172.28.0.10 with narrowed MORPHIX_TRUSTED_PROXIES and zero host ports on backend replicas; Private VersityGW S3 bucket and 15-step hybrid Windows RTX 2050 DirectML worker lifecycle verified
- **Revocation Conditions:** Unauthenticated Valkey/S3 access or spoofable X-Forwarded-For proxy trust; Stale worker fencing or crash-consistent publication regression

### Gate 7 — `G07_REAL_WORLD_QUALITY` (Real-World Consented Adult Perceptual Quality Validation) — **BLOCKED**
- **Description:** Human perceptual review and independent metric validation across 14 real-world scenarios using explicitly consented adult footage.
- **Verification Evidence:** Independent quality_metrics.py extended in Phase 3.4 with Apache-2.0 MediaPipe landmark NME, lip-sync aperture MAE, blink MAE, and expression MAE on synthetic clips, but %LOCALAPPDATA%\MorphixAI\storage\test_media\authorized_adults remains EMPTY (0 files) (docs/REAL_WORLD_QUALITY_REPORT.md).
- **Mandatory Requirements:** Explicitly consented adult test media stored in %LOCALAPPDATA%\MorphixAI\storage\test_media\authorized_adults with documented consent; Independent pixel + Apache-2.0 MediaPipe landmark/lip-sync/blink metrics plus 100%-zoom human visual inspection across all 14 scenarios; Zero use of unconsented celebrity, social-media, or scraped footage
- **Revocation Conditions:** Participant consent withdrawal; Model swap requiring re-validation on consented real-world footage

### Gate 8 — `G08_GPU_SUSTAINED_PERFORMANCE` (GPU Pipeline Optimization & Sustained Thermal/Memory Stability) — **PASSED**
- **Description:** Diagnosed sustained RTX 2050 DirectML throughput, VRAM/RSS bounds, power/thermal clock behavior, audio sync, and idle resource release.
- **Verification Evidence:** Phase 3.3 pipelined optimization (+48.6% to +71.9% throughput) and Phase 3.4 sustained RTX 2050 DirectML power/thermal/clock diagnostic & 30s/120s/30fps/1080p stability suite + idle resource release verified (docs/GPU_OPTIMIZATION_REPORT.md, docs/GPU_SUSTAINED_PERFORMANCE.md).
- **Mandatory Requirements:** Pipelined DirectML optimization preserving zero skipped frames and zero audio drift; Sustained multi-minute benchmark telemetry diagnosing clock scaling (power vs thermal) across 480p, 720p, and 1080p; Verified VRAM/RSS idle release via swapper.unload() and single-GPU concurrency enforcement
- **Revocation Conditions:** OOM/VRAM leak over repeated runs or skipped frames/audio desync regression; Unsafe modification of hardware power/voltage controls

### Gate 9 — `G09_BACKUP_AND_RECOVERY` (Distributed PostgreSQL + S3 Encrypted Backup & Post-Restore Revocation) — **PASSED**
- **Description:** Audited AES-256-GCM + scrypt (MXBK02) backup and isolated disaster recovery across BOTH local SQLite and live distributed PostgreSQL 16 + private S3 storage with post-restore revocation tombstones.
- **Verification Evidence:** Fresh Phase 3.7 live distributed drill passed on PostgreSQL-only Distroless + Go 1.27.5 VersityGW + PG 16 su-exec TLS + Valkey --requirepass stack (2026-12-22): MXBK02 AES-256-GCM backup in 0.878 s caller / 876.6 ms internal (4 active objects included, 4 revoked/expired/unpublished excluded), restore RTO 0.297 s caller / 295.3 ms internal, 3 post-backup revoked/deleted objects blocked from S3, 1 orphan purged, truncated/tampered/wrong-passphrase/non-empty-target all rejected; local SQLite preservation also verified via fresh Phase 3.7 27-step Edge E2E (docs/DISTRIBUTED_BACKUP_RECOVERY.md).
- **Mandatory Requirements:** MXBK02 authenticated encryption (PyCA AES-256-GCM + scrypt + AAD header + DoS bounds) with controlled MXBK01 migration; Live isolated PostgreSQL 16 + VersityGW S3 backup and restore drill verifying row/object parity, negative tamper/truncation rejection, orphan pruning, and non-empty target refusal; Post-restore revocation tombstones prevent revoked workspaces, revoked grants, or deleted media from reappearing in PG or S3
- **Revocation Conditions:** Failure of automated restore drill or cryptographic integrity check; Reappearance of revoked or deleted media after restore

### Gate 10 — `G10_CONTAINER_VULN_SCAN` (Container Vulnerability Scanning, Pinning & Supply-Chain Hygiene) — **PASSED**
- **Description:** Immutable @sha256 OCI pinning, CycloneDX 1.5 SBOMs, live application dependency audits, AND live container OS/package vulnerability scanning with zero unwaived Critical/High CVEs.
- **Verification Evidence:** Phase 3.7 PostgreSQL-only Distroless backend (sha256:5ba2c3fcb469..., 1.32 GB, SHELL_EXISTS=False) cleanly omitted unneeded libsqlite3.so.0, _sqlite3*.so, libuuid.so.1, _uuid*.so, libglib-2.0.so.0, and six additional legacy extension patterns (_crypt*, _curses*, _dbm*, _gdbm*, _tkinter*, readline* in lib-dynload, exact removed .so count unverified) (0 unresolved dynamic links; full local Windows SQLite preserved) while shipping the 3 required copied libraries (libffi8@3.4.8-2, libbz2-1.0@1.0.8-6, liblzma5@5.8.1-1+deb13u2) WITH /var/lib/dpkg/status.d/ metadata and /etc/morphix/copied_libs_manifest.json. Authoritative 5-image Trivy 0.77.0 scan (DB 2026-12-21 13:07:03 UTC) + copied-library SHA-256/SBOM reconciliation via backend/container_scan.py verified: 0 CRITICAL, 0 HIGH (scanner AND copied libraries), 0 fixable HIGH, 0 Python/Go/npm app CVEs, 4/5 images at literal 0/0/0/0 CVEs (frontend, postgres 16 su-exec, valkey 8, Go 1.27.5 + x/net v0.64.0 versitygw s3), morphix-backend:staging at 30 MED / 12 LOW / 3 UNK (45 total, 24 unique unfixed Debian 13 base advisories), 3/3 copied libs SHA-256 reconciled against 353-component docs/STAGING_SBOM.json (g10_clean_eligible=True), zero ignore rules, zero owner exceptions (docs/CONTAINER_REMEDIATION_REPORT.md, docs/CONTAINER_VULNERABILITY_REPORT.md).
- **Mandatory Requirements:** All staging container images pinned to immutable @sha256 digests with complete 5-image SBOM (353 components) and exact copied-library SHA-256 reconciliation; Zero known CVEs in live pip-audit and npm audit for Morphix application dependencies; Authoritative 5-image Trivy scan (including morphix-staging-s3:latest and all copied runtime shared libraries via /var/lib/dpkg/status.d/) with zero CRITICAL or HIGH CVEs
- **Revocation Conditions:** New unpatched CRITICAL or exploitable HIGH CVE in any deployed image or dependency; Unpinned floating container tag introduced into deploy/docker-compose.yml

### Gate 11 — `G11_EXTERNAL_SECURITY_ASSESSMENT` (Independent External Penetration Test & Security Assessment) — **BLOCKED**
- **Description:** Third-party independent penetration test and remediation retest against the isolated staging environment covering anonymous sessions, media parsers, cryptography, worker fencing, and container boundaries.
- **Verification Evidence:** Internal 14-control staging verification passed (docs/INTERNAL_SECURITY_ASSESSMENT.md) and external test scope + OSTIF/NLnet sponsorship drafts prepared (docs/EXTERNAL_SECURITY_TEST_SCOPE.md, docs/GRANT_APPLICATION_DRAFTS.md), but NO independent external penetration test has occurred yet.
- **Mandatory Requirements:** Independent third-party assessor (e.g., OSTIF-sponsored or commissioned firm) executes testing against staging; Zero unresolved Critical or High findings; all Medium findings remediated or risk-accepted; Redacted attestation and retest evidence recorded
- **Revocation Conditions:** Major architectural, cryptographic, or authentication change invalidating prior assessment; Discovery of critical security defect post-assessment

### Gate 12 — `G12_ABUSE_AND_MODERATION_OPS` (Consent Enforcement, Mandatory Disclosure & 24h Abuse Moderation Operations) — **PARTIAL**
- **Description:** Technical enforcement of explicit revocable consent, visible + metadata AI disclosure, abuse reporting API, operator CLI, AND staffed 24-hour human moderation/takedown operations.
- **Verification Evidence:** All technical controls and runbooks verified (docs/ABUSE_RESPONSE.md, docs/INCIDENT_RESPONSE.md, docs/PUBLIC_BETA_OPERATIONS.md); human 24-hour moderation staffing and legal takedown inbox remain pending prior to any public launch.
- **Mandatory Requirements:** Technical controls verified: explicit consent, revocable grants, visible + container metadata disclosure, abuse reporting API, app.admin suspension CLI, incident runbook; Staffed human 24-hour abuse triage on-call rota and published takedown contact prior to public launch; Periodic tabletop drill of incident response & mass-revocation procedures
- **Revocation Conditions:** Unstaffed abuse queue exceeding 24h SLA; Regression in consent enforcement or mandatory AI disclosure

### Gate 13 — `G13_PUBLIC_HOSTING_AND_FUNDING` (Sustainable Zero-Paywall Public Hosting, Domain, TLS & Capacity) — **BLOCKED**
- **Description:** Funded non-commercial public hosting infrastructure, public domain, automated ACME TLS, WAF/DDoS edge, and sustainable GPU capacity without introducing logins, ads, or paywalls.
- **Verification Evidence:** Free hosting & grant drafts (NLnet Restack/CodeSupply rolling odd-month calls, OSTIF) and realistic capacity sizing completed under zero-spend mode (docs/FREE_HOSTING_RESEARCH.md, docs/GRANT_APPLICATION_DRAFTS.md, docs/PUBLIC_BETA_CAPACITY.md); no domain, hosting, or cloud GPUs purchased or provisioned.
- **Mandatory Requirements:** Sustainable zero-paywall funding (grants, donations, or owner budget) verified against docs/PUBLIC_BETA_CAPACITY.md and docs/OPERATING_COSTS.md; Production domain, ACME TLS, managed PostgreSQL, private S3 + off-site backups, and GPU worker capacity provisioned; Zero introduction of accounts, paywalls, credits, or paid queue priority
- **Revocation Conditions:** Exhaustion of sustainable funding or violation of free/no-paywall policy; Unmitigated volumetric abuse threatening shared infrastructure

### Gate 14 — `G14_OWNER_LAUNCH_AUTHORIZATION` (Final Owner Offline Ed25519 Public Launch Authorization) — **BLOCKED**
- **Description:** Explicit offline Ed25519-signed release authorization artifact issued by the project owner ONLY after Gates 1–13 are all PASSED.
- **Verification Evidence:** Public AI remains fail-closed (MORPHIX_PUBLIC_AI_ENABLED=false) and NO owner launch authorization artifact has been issued because external prerequisite gates G02, G07, G11, G12, and G13 are not yet PASSED (all 8 local engineering gates including G10 are now PASSED; lifecycle state = EXTERNAL_GATES_PENDING).
- **Mandatory Requirements:** All prerequisite gates G01 through G13 verified PASSED; Offline Ed25519-signed release authorization JSON generated covering exact release_version, manifest_sha256, cleared_models digests, and bounded expires_at; Explicit owner go-live decision
- **Revocation Conditions:** Any prerequisite gate transitioning out of PASSED; Owner revocation via revoked=true, MORPHIX_RELEASE_AUTHORIZATION_REVOKED_KEY_IDS, or expiration
