# Morphix AI — Consolidated Master Technical & Handover Report (Phase 3.13)

**Project:** Morphix AI (`New Face. Same Motion.`)  
**Workspace:** `C:\Users\ravik\Morphix AI`  
**Current Edition:** `v1.0.0 Local Research Preview`  
**Application Source License:** Apache License 2.0 ([LICENSE](LICENSE) / [NOTICE](NOTICE) — `Copyright 2026 Morphix AI Contributors`)  
**Current milestone** — Phase 3.13 rebuilt and verified with live local Edge and DirectML. The local test launchers have stopped. Public release remains blocked.
**Release Lifecycle State (`backend/app/release_gates.py`):** **`EXTERNAL_GATES_PENDING`** (`ready_for_owner_authorization=false`; all 8 local engineering gates `G01`, `G03`, `G04`, `G05`, `G06`, `G08`, `G09`, and **`G10`** are genuinely `PASSED`; external/human gates `G02`, `G07`, `G11`, `G12`, `G13` remain open; `G14` remains `BLOCKED` and unsigned)  
**Authoritative 14-Gate Registry Totals (`docs/RELEASE_GATE_REGISTRY.json`):** **`PASSED=8` · `PARTIAL=1` · `BLOCKED=5` · `NOT VERIFIED=0`** (Total = `14` mutually exclusive gates, recomputed programmatically)  
**Canonical G01–G13 Evidence Snapshot SHA-256:** `8ab5868058476ea5a380dc29c6c0faace22122b15a071bfa31d932b9b692f6c1`  
**Public Release Verdict:** **`BLOCKED`** (`MORPHIX_PUBLIC_AI_ENABLED=false`, fail-closed)  
**Last Verified:** `2026-12-23`

[Open local Studio (when launcher started)](http://127.0.0.1:5174/#studio) · [API health (when launcher started)](http://127.0.0.1:8000/api/v1/health) · [Latest Edge audit and priorities](#79-local-edge-verification-and-remaining-work)

**Preview and licensing status.** The current production bundle completed two synthetic browser workflows in isolated storage. Both licensing options remain open and unsent.

Section 84 measures CPU detection and landmark processing. Section 83 compares mixed and full precision on the RTX 2050. Section 81 compares SimSwap 512 with GHOST 256. Keep this report private.

---

## 1. Executive Summary

Morphix AI is a **100% free, open-source (Apache-2.0 source), login-free, registration-free, subscription-free, paywall-free, privacy-focused** AI video studio engineered around anonymous 256-bit workspace isolation, explicit revocable consent grants, and mandatory visible + metadata AI disclosure on every rendered frame.

Under **Phase 3.7** (strict `₹0 / $0` spend, no GitHub requirement, zero remote Git operations, zero logins/paywalls, `MORPHIX_PUBLIC_AI_ENABLED=false`, zero external submissions, zero cloud trials):

- **Resolved Remaining SQLite & Copied-Library Security Findings (`G10`: `PARTIAL → PASSED`):**
  - Inspected Phase 3.6 `libsqlite3.so.0 -> libsqlite3.so.0.8.6` (`1,571,096 B`, `sha256:317d80bf...`) and verified via `apt-cache policy libsqlite3-0` + official Debian Security Tracker (`security-tracker.debian.org`, `<no-dsa>` / Bug `#1152790`) that Debian 13 `3.46.1-7+deb13u2` has no patched candidate yet for the 6 FTS5/session/CLI HIGH CVEs. Full ELF reference audit across all 13 previously copied `.so` files also caught `libuuid.so.1` (`libuuid1` `2.41.5-0+deb13u1`, `4` unfixed HIGH CVEs) referenced only by Python's optional `_uuid` extension, plus 5 zero-reference `.so` files (`libglib-2.0`, `libpcre2-8`, `libexpat`, `libmpdec`, `libatomic`).
  - Made `sqlite3` cleanly lazy in `backend/app/database.py`, `backend/app/main.py` (also adding `psycopg.errors.IntegrityError` 409 handling), `backend/media_backup.py`, and `backend/app/migrate_pg.py` — **preserving 100% full SQLite functionality on Windows/local**.
  - Rebuilt ONLY `morphix-backend:staging` (`sha256:5ba2c3fcb469...`, `1.32 GB`) as a **PostgreSQL-only Distroless `cc-debian13:nonroot`** image (`SHELL_EXISTS=False`) cleanly omitting `libsqlite3.so.0*`, `_sqlite3*.so`, `libuuid.so.1*`, `_uuid*.so`, `libglib-2.0.so.0*`, `libexpat.so.1*`, SQLite-only `metadata_backup.py`, and six additional Python extension patterns (`_crypt*.so`, `_curses*.so`, `_dbm*.so`, `_gdbm*.so`, `_tkinter*.so`, `readline*.so`), proving **`MISSING_SO_IN_PYTHON_DYNLOAD: []`** (zero unresolved shared-library links).
  - Shipped ONLY the **3 required non-Distroless runtime libraries** (`libffi8@3.4.8-2`, `libbz2-1.0@1.0.8-6`, `liblzma5@5.8.1-1+deb13u2`) WITH BOTH `/var/lib/dpkg/status.d/<pkg>` entries (eliminating Trivy blind spots!) AND `/etc/morphix/copied_libs_manifest.json` (SHA-256 reconciled against the refreshed `353`-component `docs/STAGING_SBOM.json`).
  - **Authoritative 5-Image Trivy `0.77.0` Scan (DB `2026-12-21 13:07:03 UTC`) + Copied-Library Reconciliation:** **`0` CRITICAL, `0` HIGH (scanner AND copied libraries), `0` fixable HIGH, `0` Python/Go/npm app CVEs, `4/5` staging images at literal `0/0/0/0` CVEs, `morphix-backend:staging` at `30 MED / 12 LOW / 3 UNK = 45` (`24` unique unfixed Debian 13 base advisories), `g10_clean_eligible=True`** — zero ignore rules, zero owner exceptions!
- **Extended CI Dependency Verification & Regression Suite:** Upgraded [`backend/container_scan.py`](backend/container_scan.py) and [`verify-release.ps1`](verify-release.ps1) (`--reconcile-copied-libs --sbom-path docs/STAGING_SBOM.json`) and added 7 regression tests in [`backend/tests/test_phase37.py`](backend/tests/test_phase37.py) proving untracked libraries, missing versions, image ID/file/SBOM hash mismatches, missing dpkg status/evidence, or unresolved additional HIGH advisories all fail loudly.
- **Closed Browser Evidence Gap (Fresh Phase 3.7 27-Step Microsoft Edge E2E):** Ran `verify_e2e_phase30.py` (`2026-12-21T21:06:53Z` → `21:07:56Z`, `62.7 s`, isolated synthetic workspace, `MORPHIX_PUBLIC_AI_ENABLED=false`) — **PASSED** (`3.71 ms` playing drift, full analyze/consent/generation/refresh/comparison/export/cancel/retry/download/deletion/SQLite copies/abuse-report/revocation/cross-workspace-isolation/suspension/cleanup, `ZERO_ERRORS_AND_ZERO_LEAKS_OK`).
- **Full 7-Service Staging, Recovery, Hybrid GPU & Release CI:** Verified all 7 services (both Distroless API replicas + maintenance worker confirmed zero-SQLite, `~494 MiB` total RAM), fresh distributed backup/recovery (`0.878 s` caller / `876.6 ms` internal backup; `0.297 s` caller / `295.3 ms` internal RTO), fresh 15-step hybrid Windows RTX 2050 DirectML GPU worker (`14.68 FPS`, `48/48` frames) + 14/14 live staging security controls, fresh Edge + Chrome staging UI checks, and **`verify-release.ps1 -Mode Release -RunTrivy`: 12/12 executed checks PASSED (`198/198` pytest, Ruff `0`, `pip check` clean, live `pip-audit`/`npm audit` `0` vulns, Vite `1.12 s` `0` warnings, 5/5 live Trivy + copied-lib reconciliation PASS)**. Temporary staging stopped cleanly (volumes preserved); local Studio remains running cleanly on `http://127.0.0.1:5174/#studio` and `http://127.0.0.1:8000` (`MORPHIX_PUBLIC_AI_ENABLED=false`).

---

## 2. Complete Development History

| Phase | Milestone | Verified Highlights |
|---|---|---|
| **Phases 1–2.8** | Frontend, Local AI Engine, Studio & Local Preview | Cinematic React/Three.js UI, FastAPI/SQLite, YuNet + MediaPipe 478-pt, GHOST 1.0 + ArcFace DirectML/CPU, adaptive blending, H.264/AAC export, Windows launcher, 111+ tests |
| **Phases 2.7 Ext–3.1** | Anonymous Sessions, Clean Env, Schema 31 & Fenced Workers | 256-bit sessions, cookies+CSRF, single-OpenCV `backend/.venv`, SQLite Schema 31 (34 tables) / PG DDL (32 tables), `dialect.py`, fenced `WorkerLeaseGuard`, `app.worker`, 167 tests |
| **Phase 3.2** | Approved Live Staging & Apache-2.0 | WSL Docker `29.10.2` (`4 GiB` cap), Apache-2.0 `LICENSE`/`NOTICE`, live 7-container staging (`207.51 req/s`, PG 16 TLS + Valkey 8 + VersityGW S3), crash-consistent `reconcile_staged_publications()`, 172 tests |
| **Phase 3.3** | Model Independence, Pipelined GPU Opt & Media Backup | Modular protocols, `ModelRegistry` v3.3, `quality_metrics.py`, pipelined RTX 2050 DirectML (`+48.6%` to `+71.9%`), `media_backup.py`, `@sha256` images, PG `sslmode=verify-full`, 15-step hybrid GPU worker, 14/14 live security tests, 178 tests |
| **Phase 3.4** | Release Governance, PyCA Crypto, Distributed Recovery & Trivy | Authoritative 14-gate `RELEASE_GATE_REGISTRY.json`, PyCA `cryptography==51.0.1` Ed25519 + `MXBK02` AES-256-GCM/scrypt, live PG+S3 recovery (`distributed_backup.py`), Valkey `--requirepass`, static Nginx IP `172.28.0.10`, live Trivy `0.77.0` baseline (`5` CRIT / `186` HIGH / `659` total), sustained 120s GPU diagnostics, `verify-release.ps1`, 184 tests |
| **Phase 3.5** | Approved Container Remediation, Non-Circular Lifecycle, Estimator & Endurance | `0` CRITICAL CVEs (`5→0`), `3/5` images at `0` total CVEs, multi-stage headless-OpenCV backend (`-470 MB`, `0` Python CVEs), `read_only: true`, 420-component `STAGING_SBOM.json`, 6-state non-circular lifecycle & G01–G13 evidence snapshot, Studio estimator (`GET /api/v1/system/estimate`), 480p24 for 5 min (7,200 frames) and 1080p60 for 15 s (900 frames) (`0.0 s` PTS error, `34.2 ms` cancel), multi-mode `verify-release.ps1 -RunTrivy`, unsent Model/Grant/OSTIF packages, `188/188` pytest |
| **Phase 3.6** | Distroless Backend, Go 1.27.5 VersityGW S3, 5-Image CI & Evidence Reconciliation | `4/5` staging images at literal `0` CVEs (`s3` Go `1.27.5` + `x/net v0.64.0`), Distroless `cc-debian13:nonroot` backend (`230 -> 41`), authoritative 5-image `backend/container_scan.py`, reconciled recovery timing (`0.314 s` / `312.0 ms`), fresh hybrid GPU (`14.72 FPS`), `191/191` pytest |
| **Phase 3.7** | PostgreSQL-Only Distroless (`G10 PASSED`), Copied-Lib CI & Fresh 27-Step Edge E2E | **All 8 local engineering gates `PASSED` (`EXTERNAL_GATES_PENDING`, `PASSED=8, PARTIAL=1, BLOCKED=5`)**: omitted unneeded `libsqlite3.so.0` + `libuuid.so.1` + six additional Python extension patterns from PostgreSQL-only Distroless backend (`sha256:5ba2c3fcb469...`, `1.32 GB`, `0` unresolved dynload links, full local Windows SQLite preserved), shipped 3 needed copied libs (`libffi8`, `libbz2-1.0`, `liblzma5`) with `/var/lib/dpkg/status.d/` + SHA-256 manifest, **`0` CRIT / `0` HIGH across all 5 images AND copied libs** (`g10_clean_eligible=True`), `353`-component `STAGING_SBOM.json`, fresh 27-step live Edge E2E (`62.7 s`, `3.71 ms` drift), fresh 7-service staging + recovery (`0.297 s` / `295.3 ms` RTO) + hybrid GPU (`14.68 FPS`) + Edge/Chrome UI, `198/198` pytest |

---

## 3. Owner-Approved Execution Scope

Executed strictly within **Owner Decisions A–G**:
- **Approval A (Container Refresh):** Executed — refreshed base digests, multi-stage backend, `su-exec` PG 16, `alpine-slim` Nginx, rebuilt staging preserving volumes, live Trivy rescan, updated `STAGING_SBOM.json`, saved rollback snapshot.
- **Approval B (Model Strategy):** Executed — both Approach A (unsent permission drafts & tracker) and Approach B (clean-room 4 GiB VRAM plan) prepared in parallel; zero emails sent; zero agreements accepted.
- **Approval C (Grants):** Preparation only — `DRAFT_READY_FOR_OWNER_REVIEW`; zero applications submitted.
- **Approval D (External Security Assessment):** Workflow preparation only — 14-item OSTIF package `SUBMISSION_WORKFLOW_READY`; zero transmissions.
- **Approval E (Real-World Adult Media):** Unavailable — not re-requested; `G07` kept `BLOCKED`; consent/scoring workflow prepared; synthetic verification continued.
- **Approval F (Budget):** Strict `₹0 / $0` spent.
- **Approval G (Public Release):** Not authorized — `MORPHIX_PUBLIC_AI_ENABLED=false`; zero public exposure; zero remote Git operations.

---

## 4. Phase 3.5–3.7 Implementation

1. **PostgreSQL-Only Distroless Backend & Zero-Blind-Spot Copied-Library Manifest (Phase 3.7):**
   - Made `sqlite3` lazy in `backend/app/database.py`, `backend/app/main.py` (adding `psycopg.errors.IntegrityError` `409` handling alongside `sqlite3.IntegrityError`), `backend/media_backup.py`, and `backend/app/migrate_pg.py` (preserving 100% SQLite functionality on Windows/local).
   - Updated `deploy/Dockerfile.backend` to omit `libsqlite3.so.0*`, `_sqlite3*.so`, `sqlite3`, `libuuid.so.1*`, `_uuid*.so`, `libglib-2.0.so.0*`, `libexpat.so.1*`, `metadata_backup.py`, and six additional Python extension patterns (`_crypt*.so`, `_curses*.so`, `_dbm*.so`, `_gdbm*.so`, `_tkinter*.so`, `readline*.so`), shipping only the 3 required non-Distroless libs (`libffi8`, `libbz2-1.0`, `liblzma5`) WITH `/var/lib/dpkg/status.d/<pkg>` + `/etc/morphix/copied_libs_manifest.json`.
2. **Authoritative 5-Image + Copied-Library Reconciliation CI (Phase 3.6–3.7):** Extended [`backend/container_scan.py`](backend/container_scan.py) (`reconcile_copied_libraries_and_evidence()`, `inspect_backend_copied_libs()`), wired `verify-release.ps1 -Mode Release -RunTrivy` (`--reconcile-copied-libs --sbom-path docs/STAGING_SBOM.json`), and added [`backend/tests/test_phase37.py`](backend/tests/test_phase37.py) alongside `test_phase36.py`.
3. **Go 1.27.5 VersityGW S3, Non-Circular Release Lifecycle & Estimator (Phase 3.5–3.6, preserved in Phase 3.7):** `deploy/Dockerfile.s3` (`v1.12.0` + Go `1.27.5` + `x/net v0.64.0`), `backend/app/release_gates.py`, `backend/app/engine/models.py`, `backend/app/engine/estimator.py`, `GET /api/v1/system/estimate`, `src/api/client.js`, `Studio.jsx`.

---

## 5. Phase 3.7 project status

- **Local Research Edition (`127.0.0.1:5174` / `8000`):** Fully operational (**RUNNING** cleanly at handoff with `MORPHIX_PUBLIC_AI_ENABLED=false`), `198/198` pytest, fresh Phase 3.7 27-step live Edge E2E (`62.7 s`, `3.71 ms` drift) green.
- **Private Staging Stack (`https://127.0.0.1:8443`):** Fully operational on Phase 3.7 PostgreSQL-only Distroless (`sha256:5ba2c3fcb469...`) + Go `1.27.5` VersityGW 7-container architecture (`ai_available=false`, `~494 MiB` total RAM), fresh Phase 3.7 distributed backup/recovery, 15-step hybrid DirectML worker + 14/14 live security controls, and Edge/Chrome UI verified; temporary staging containers **STOPPED** cleanly with persistent volumes preserved.
- **Public Launch Readiness:** **`BLOCKED`** (`EXTERNAL_GATES_PENDING`, **`PASSED=8, PARTIAL=1, BLOCKED=5, NOT VERIFIED=0`** — all 8 local engineering gates cleared; only external/owner gates remain).

---

## 6. System Architecture

- **Frontend:** React `19.3.1` + Vite `8.4.2` + Three.js `0.187.0` dark cinematic SPA (`Home.jsx`, `Studio.jsx`, `Player.jsx`, `StudioTools.jsx`) with zero logins/paywalls, first-visit anonymous session bootstrap, CSRF forwarding, and real processing time estimation; served by non-root `read_only` Nginx (`alpine-slim`, `0` CVEs, static IP `172.28.0.10`).
- **Control Plane:** 2 stateless non-root `read_only` FastAPI replicas (`backend-1`, `backend-2`, zero host ports) + `maintenance` worker, enforcing strict anonymous sessions, authenticated Valkey 8 (`0` CVEs) fail-closed Lua rate limits, abuse reporting, and non-circular Ed25519 release-authorization gating.
- **Data & Storage:** Dual SQLite Schema 31 (`34` tables) + live PostgreSQL 16 (`32` tables, `sslmode=verify-full`, `0` CVEs via 2-stage `su-exec`, least-privilege `morphix_app`), private VersityGW S3, and `MXBK02` AES-256-GCM + scrypt backups.
- **Hybrid AI Worker:** Native Windows RTX 2050 DirectML engine (`DmlExecutionProvider`, `max_workers=1`, fenced leases, crash-consistent staged publication).

---

## 7. Host Environment

- **OS:** Windows 11 (x64) + WSL 2 `Ubuntu-24.04` (`4GB` RAM cap, `4` vCPU, `2GB` swap)
- **CPU / RAM:** Intel Core i5-12450H (8C/12T), `16,024.5 MiB` RAM (`~3.3–3.6 GiB` free at test time)
- **GPU:** NVIDIA GeForce RTX 2050 Laptop GPU (`4 GiB` VRAM), `onnxruntime-directml==1.24.4`
- **Free Disk Space:** `166.6–170.0 GiB` free on `C:\`
- **Tooling:** Python `3.11.9` (`backend/.venv`, single `opencv-contrib-python==5.1.0.95`), Node.js `24.14.0`, Docker `29.10.2`, Compose `v5.8.1`, digest-pinned `aquasec/trivy` (`0.77.0`), Microsoft Edge & Google Chrome (Firefox/WebKit Playwright binaries not installed).

---

## 8. Baseline Verification

- Pre-change baseline verified clean before modifications: `184/184` Phase 3.4 pytest, `check-staging.ps1` OK, `170.01 GiB` free disk, persistent staging volumes (`morphix-staging_morphix_pgdata`, `morphix-staging_morphix_s3_data`, `morphix-staging_morphix_private_storage`) intact, pre-change `deploy/` files and baseline image digests backed up outside Git at `%TEMP%\morphix-p35-rollback\`.

---

## 9. Release Lifecycle

Documented in [docs/RELEASE_LIFECYCLE.md](docs/RELEASE_LIFECYCLE.md) and enforced in [backend/app/release_gates.py](backend/app/release_gates.py):
- Six distinct states: `ENGINEERING_IN_PROGRESS` → `EXTERNAL_GATES_PENDING` → `READY_FOR_OWNER_AUTHORIZATION` (`G01`–`G13` all `PASSED`) → `AUTHORIZED_FOR_RELEASE` (`G01`–`G14` + valid offline Ed25519 owner signature bound to canonical `evidence_snapshot_sha256`, `deployment_config_id`, `authorization_scope`, `release_version`, `manifest_sha256`, model SHA-256s, `key_id`, `expires_at`) → `RELEASED` (separate deployment approval + verified production config) | `SUSPENDED_OR_REVOKED`.
- Current state: **`EXTERNAL_GATES_PENDING`** (`evidence_snapshot_sha256 = 8ab5868058476ea5a380dc29c6c0faace22122b15a071bfa31d932b9b692f6c1`).

---

## 10. Authoritative Release Gate Registry

Validated programmatically from [docs/RELEASE_GATE_REGISTRY.json](docs/RELEASE_GATE_REGISTRY.json) (`PASSED=8`, `PARTIAL=1`, `BLOCKED=5`, `NOT VERIFIED=0`, sum=`14`, zero hardcoded completion percentages):

| # | Gate ID | Status | Key Evidence / Remaining Blocker |
|---:|---|---|---|
| **1** | `G01_APP_LICENSE` | **PASSED** | Apache-2.0 `LICENSE`/`NOTICE`, `THIRD_PARTY_NOTICES.md`, SBOMs (`144`/`353`) |
| **2** | `G02_AI_MODEL_CLEARANCE` | **BLOCKED** | 2/5 cleared; 3/5 blocked; Approach A unsent drafts + Approach B clean-room plan ready |
| **3** | `G03_SIGNED_RELEASE_AUTH` | **PASSED** | PyCA Ed25519 rotation/revocation + non-circular `evidence_snapshot_sha256`/`deployment_config_id`/`authorization_scope` bindings |
| **4** | `G04_ANONYMOUS_ISOLATION` | **PASSED** | Login-free 256-bit sessions, CSRF, BOLA `404`, instant revocation `401` (`198/198` pytest + fresh Phase 3.7 27-step Edge E2E + Edge/Chrome staging UI) |
| **5** | `G05_SCALABLE_DATABASE` | **PASSED** | SQLite Schema 31 (`34` tables) + live PG 16 TLS `verify-full` (`32` tables, `morphix_app`) |
| **6** | `G06_DISTRIBUTED_SERVICES_AND_HYBRID_GPU` | **PASSED** | Authenticated Valkey 8, Go `1.27.5` private VersityGW S3 (`403` unauth), exact proxy IP `172.28.0.10`, PG-only Distroless replicas + maintenance, fresh Phase 3.7 15/15 hybrid DirectML worker (`14.68 FPS`) |
| **7** | `G07_REAL_WORLD_QUALITY` | **BLOCKED** | Adult footage unavailable per Approval E (`0` files); consent & 14-scenario rubric ready |
| **8** | `G08_GPU_SUSTAINED_PERFORMANCE` | **PASSED** | Phase 3.4 sustained + Phase 3.5 480p24 for 5 min (7,200 frames) and 1080p60 for 15 s (900 frames), `34.2 ms` cancel, `1,954 -> 49 MiB` unload |
| **9** | `G09_BACKUP_AND_RECOVERY` | **PASSED** | `MXBK02` AES-256-GCM fresh Phase 3.7 live PG+S3 drill (`0.878 s` caller / `876.6 ms` internal backup, `0.297 s` caller / `295.3 ms` internal RTO, tombstones + orphan purge) |
| **10** | `G10_CONTAINER_VULN_SCAN` | **PASSED** | Phase 3.7 PostgreSQL-only Distroless backend (`sha256:5ba2c3fcb469...`, `libsqlite3`/`libuuid` omitted, `0` unresolved dynload links) + 5/5 Trivy `0.77.0` + copied-lib SHA-256/dpkg/SBOM reconciliation: **`0` CRITICAL, `0` HIGH (scanner AND copied libs), `0` app CVEs, `4/5` images literal `0/0/0/0` CVEs, `g10_clean_eligible=True`** (zero ignore rules, zero exceptions) |
| **11** | `G11_EXTERNAL_SECURITY_ASSESSMENT` | **BLOCKED** | 14-item OSTIF workflow `SUBMISSION_WORKFLOW_READY` (unsent); `independent_assessor_verified=false` |
| **12** | `G12_ABUSE_AND_MODERATION_OPS` | **PARTIAL** | Technical controls & synthetic tabletop verified; human 24h moderation staffing pending |
| **13** | `G13_PUBLIC_HOSTING_AND_FUNDING` | **BLOCKED** | Zero-paywall grant/hosting plans ready (`₹0 / $0` spent); no hosting/domain provisioned |
| **14** | `G14_OWNER_LAUNCH_AUTHORIZATION` | **BLOCKED** | Offline Ed25519 owner signature unissued; requires `G01`–`G13` all `PASSED` |

---

## 11. Container Vulnerability Baseline

Phase 3.4 Trivy `0.77.0` baseline across the 5 staging images: **`5 CRITICAL`, `186 HIGH`, `279 MEDIUM`, `168 LOW`, `21 UNKNOWN` = `659` total findings**. Phase 3.5 reduced this to `0 CRIT / 57 HIGH / 90 MED / 71 LOW / 20 UNK = 238` (`3/5` images at `0` CVEs). Phase 3.6 reduced this to `0 CRIT / 0* HIGH (+6 unfixed libsqlite3.so.0 outside dpkg) / 29 MED / 12 LOW = 41` (`4/5` images at `0` CVEs).

---

## 12. Container Remediation & SQLite Decision (Phase 3.7)

Full 4-phase breakdown in [docs/CONTAINER_REMEDIATION_REPORT.md](docs/CONTAINER_REMEDIATION_REPORT.md) (Trivy `0.77.0`, DB `2026-12-21 13:07:03 UTC`, authoritative 5-image scan + copied-library reconciliation via `backend/container_scan.py`):
- **SQLite Resolution Decision:** Official Debian 13 (`trixie`) records (`apt-cache policy libsqlite3-0` & `security-tracker.debian.org`, `<no-dsa>` / Bug `#1152790`) confirmed `3.46.1-7+deb13u2` has no patched Debian candidate yet for the 6 FTS5/session/CLI HIGH CVEs. Full ELF audit proved ONLY `_sqlite3.cpython-311-*.so` linked `libsqlite3.so.0` (and ONLY `_uuid.cpython-311-*.so` linked `libuuid.so.1`, which carried 4 unfixed HIGH CVEs). Because staging runs PostgreSQL 16, making `sqlite3` lazy in Python and cleanly omitting `libsqlite3.so.0*`, `_sqlite3*.so`, `libuuid.so.1*`, `_uuid*.so`, `libglib-2.0.so.0*`, `libexpat.so.1*`, and six additional Python extension patterns produced a verified PostgreSQL-only Distroless backend with **`0` unresolved links** (`MISSING_SO_IN_PYTHON_DYNLOAD: []`), **100% preserved local Windows SQLite**, and **zero scanner blind spots** (all 3 needed copied libs — `libffi8@3.4.8-2`, `libbz2-1.0@1.0.8-6`, `liblzma5@5.8.1-1+deb13u2` — ship with official `/var/lib/dpkg/status.d/<pkg>` AND `/etc/morphix/copied_libs_manifest.json`).
- **`morphix-staging-frontend:latest`:** **`0/0/0/0` CVEs** (`52.2 MB`).
- **`morphix-staging-postgres:16`:** **`0/0/0/0` CVEs** (`431 MB`, existing PG 16 volume preserved).
- **`morphix-staging-valkey:8`:** **`0/0/0/0` CVEs** (`64.0 MB`).
- **`morphix-staging-s3:latest`:** **`0/0/0/0` CVEs** (`86.1 MB`, Go `1.27.5` + `x/net v0.64.0`).
- **`morphix-backend:staging` (Phase 3.7):** **`0` CRITICAL, `0` HIGH (scanner AND copied libs), `0` Python CVEs, `30` MED, `12` LOW, `3` UNK = `45` findings (`24` unique)** (`1.32 GB`, `SHELL_EXISTS=False`).

---

## 13. Remaining Critical Vulnerabilities

**`0` (ZERO)** across all 5 staging container images, all copied runtime libraries, Python requirements, and npm production dependencies.

---

## 14. Remaining High Vulnerabilities

**`0` (ZERO)** across all 5 staging container images AND all copied runtime shared libraries (verified live by Trivy `0.77.0` with native `/var/lib/dpkg/status.d/` scanning of `libffi8`, `libbz2-1.0`, `liblzma5`, plus SHA-256 reconciliation in `backend/container_scan.py`: `additional_unresolved_high=0`, `g10_clean_eligible=True`).

---

## 15. Before-and-After Vulnerability Comparison

| Metric | Phase 3.4 Baseline | Phase 3.5 | Phase 3.6 | **Phase 3.7 Final (5/5 + Copied Libs)** | Delta vs. Phase 3.4 |
|---|---:|---:|---:|---:|---:|
| **CRITICAL** | `5` | `0` | `0` | **`0`** | **`-100.0%`** |
| **HIGH (Scanner + Copied Libs)** | `186` | `57` (`6` fixable) | `0` scanner + `6` `libsqlite3` + `4` `libuuid` | **`0` (ZERO anywhere)** | **`-100.0%`** |
| **MEDIUM** | `279` | `90` | `29` | **`30`** (incl. `libbz2-1.0` scanned natively) | **`-89.2%`** |
| **LOW** | `168` | `71` | `12` | **`12`** | **`-92.9%`** |
| **UNKNOWN** | `21` | `20` | `0` | **`3`** (`liblzma5` scanned natively) | **`-85.7%`** |
| **TOTAL FINDINGS** | **`659`** | `238` | `41` (`+10` un-scanned HIGHs) | **`45` (`24` unique, `0` blind spots)** | **`-93.2%`** |
| **Python / Go App CVEs** | `10` Py + `9` Go | `0` Py + `6` Go | `0` Py + `0` Go | **`0` Py + `0` Go** | **`-100.0%`** |
| **Zero-CVE Staging Images** | `0 / 5` | `3 / 5` | `4 / 5` | **`4 / 5`** (`frontend`, `postgres`, `valkey`, `s3`) | **`+4`** |

---

## 16. Image Digest Inventory (Phase 3.7 Immutable IDs)

- `node:24-alpine@sha256:deb5d6677935319519001805859a80efb24b45a7e9e291f574809f3b938eba6f` (frontend builder)
- `nginxinc/nginx-unprivileged:alpine-slim@sha256:a8cb0f33d51fa107c96fd2bd3a71aaf564ec131e9d2bdf8700944f0ed8b170d7` → built `morphix-staging-frontend:latest` (`sha256:1b30e2c7ba97ccd3d23170b28ee727fb7822b737d33ba77c1857ba4235d57077`, `52.2 MB`)
- `python:3.11-slim@sha256:d53230baf257e695b3d3096b8bfe47bb24ebde171eb74b9d3c5164cf017849cf` (backend builder) + `gcr.io/distroless/cc-debian13@sha256:147226966a55b5d45e282d5c504872f2b0abcc2ef2a3a7eba44f8e175f872bdd` (runtime) → built `morphix-backend:staging` (`sha256:5ba2c3fcb4698f1f228f542e41cd290c6eb5b16ffb5ac2fde9d3e5984058d595`, `1.32 GB`)
- `postgres:16-alpine@sha256:e7642ac3e515e24afb33f63eb6a21f3326e4c0ae6110129f5ef206ee48502c93` → built `morphix-staging-postgres:16` (`sha256:c5928ed3292dfa234303ca44057b18e5f7ac1be8006ba28fffada2dcaab4505c`, `431 MB`)
- `valkey/valkey:8-alpine@sha256:bed06242130285d540e3ab29a3a4128b72a05aeef0753d89320d5c1bd9a3998f` → built `morphix-staging-valkey:8` (`sha256:577e5a0668a9ab46a2f529110f94495f2c99cac3612c89c61fe63ae2963da031`, `64.0 MB`)
- `golang:alpine@sha256:8a75a689dd0c842764e6df05ff6d8a06fd2c2824f3668352f747bef28e6b39fa` (Go `1.27.5` builder) + `versity/versitygw@sha256:6c597c8e9f7aa4ea25ebc1c414349949d1b385a08eac84705e1ec2a876bb8158` (`FROM scratch` final) → built `morphix-staging-s3:latest` (`sha256:815172817e4448c04eef8c86bc2c78f4efa894663322cbe2378302e640cf1d3c`, `86.1 MB`)
- `aquasec/trivy@sha256:6c905f47039ccead7e05e9c452b9a880e02d5a410d7eb6b70fa71fd9f7f54a36` (scanner, Trivy `0.77.0`, DB `2026-12-21 13:07:03 UTC`)

---

## 17. Container Rollback Procedures

Pre-change Phase 3.7 `deploy/*` files and Phase 3.6 image IDs are preserved outside Git at `%TEMP%\morphix-p37-rollback\` (Phase 3.5 & 3.6 rollbacks also preserved). Non-destructive rollback steps: (1) `.\stop-staging.ps1` (preserves `morphix_pgdata`, `morphix_s3_data`, `morphix_private_storage`), (2) restore `deploy\*` from `%TEMP%\morphix-p37-rollback\`, (3) rebuild `backend-1` & `.\start-staging.ps1`. Zero volume deletion commands are ever executed.

---

## 18. Supply-Chain Security

Full matrix in [docs/SUPPLY_CHAIN_SECURITY.md](docs/SUPPLY_CHAIN_SECURITY.md): exact `==` Python pins, `npm ci` lockfile, automated test enforcing `@sha256` pinning on every external `FROM` across all 5 Dockerfiles, verified upstream commit pin (`830eaa9e09dc69ac2c9305d27bc1682d264f83c9`) on VersityGW `v1.12.0`, automated copied-library SHA-256 / dpkg-status / SBOM reconciliation (`backend/container_scan.py` + `test_phase37.py`), automated secret-leak regex scan (`0` hits), model SHA-256 verification, and explicit distinction between OCI content digest verification vs. cryptographic publisher signatures (Cosign not installed locally).

---

## 19. Updated SBOMs

- **Host Application SBOM ([docs/SBOM.json](docs/SBOM.json)):** CycloneDX `1.5`, **`144` components** (`54` Python + `90` npm), `0` CVEs.
- **Phase 3.7 5-Image Staging SBOM ([docs/STAGING_SBOM.json](docs/STAGING_SBOM.json)):** CycloneDX `1.5`, **`353` components** exported directly from all 5 actual images via digest-pinned Trivy (including `libffi8`, `libbz2-1.0`, `liblzma5` via native `/var/lib/dpkg/status.d/` with attached exact binary SHA-256 hashes) + merged with host components.

---

## 20. Dependency Changes

- **Host (`backend/.venv` / `package.json`):** Zero host dependency changes (`cryptography==51.0.1` & single `opencv-contrib-python==5.1.0.95` preserved; `pip check` clean; live `pip-audit` & `npm audit --omit=dev` `0` vulns).
- **Linux Staging Backend Only (`deploy/Dockerfile.backend`):** Omitted `libsqlite3.so.0*`, `_sqlite3*.so`, `sqlite3`, `libuuid.so.1*`, `_uuid*.so`, `libglib-2.0.so.0*`, `libexpat.so.1*`, `metadata_backup.py`, and six additional Python extension patterns; retained only `libffi8@3.4.8-2`, `libbz2-1.0@1.0.8-6`, `liblzma5@5.8.1-1+deb13u2` with official `/var/lib/dpkg/status.d/` metadata and SHA-256 manifest.

---

## 21. Expanded Local CI

Upgraded [verify-release.ps1](verify-release.ps1) with separated `-Mode Local|Staging|Security|Release`, authoritative 5-image Trivy + copied-library SHA-256/dpkg/SBOM reconciliation (`backend/container_scan.py --fail-on-fixable-high --reconcile-copied-libs --sbom-path docs/STAGING_SBOM.json`), and explicit skipped-check reporting ([docs/LOCAL_CI_PIPELINE.md](docs/LOCAL_CI_PIPELINE.md)). Latest Phase 3.7 run (`.\verify-release.ps1 -Mode Release -RunTrivy`, `2026-12-21T21:18:35Z`): **`CI Status: PASS (12/12 executed checks passed, mandatory_failures=0, elapsed=179.5s)`** — explicitly noting `ci_status: PASS` never implies public release approval.

---

## 22. AI Model Inventory

- **Cleared (2/5):** `yunet` (`face_detection_yunet_2023mar.onnx`, `232,589 B`, MIT), `mediapipe_face_landmarker` (`face_landmarker.task`, `3,758,596 B`, Apache-2.0).
- **Blocked (3/5):** `arcface_w600k_r50` (`174,388,474 B`, `research_only`), `ghost_1_256` (`514,902,950 B`, `blocked`), `arcface_converter_ghost` (`20,993,559 B`, `blocked`). All 5 SHA-256 checksums re-verified in Phase 3.5.

---

## 23. Model Provenance

Maintained in [docs/MODEL_PROVENANCE_REGISTER.md](docs/MODEL_PROVENANCE_REGISTER.md) and [docs/MODEL_PERMISSION_TRACKER.md](docs/MODEL_PERMISSION_TRACKER.md): exact SHA-256 digests, upstream repositories (`opencv/opencv_zoo`, `google-ai-edge/mediapipe`, `deepinsight/insightface`, `ai-forever/ghost`), and WebFace600K/VGGFace2/CelebA-HQ dataset provenance restrictions preserved accurately.

---

## 24. Model Licensing Status

**Gate 2 (`G02_AI_MODEL_CLEARANCE`) remains `BLOCKED`.** Apache-2.0 root `LICENSE` governs application source only; restricted pretrained weights remain excluded from Git and container images and fail-closed (`503`) in public mode.

---

## 25. Existing Model Permission Drafts

Owner-reviewable permission inquiry drafts for **InsightFace** (`contact@insightface.ai`) and **AI-Forever** (`github.com/ai-forever/ghost`) covering all 10 required legal/hosted-use/conversion/dataset/revocation questions are tracked in [docs/MODEL_LICENSING_INQUIRIES.md](docs/MODEL_LICENSING_INQUIRIES.md) and [docs/MODEL_PERMISSION_TRACKER.md](docs/MODEL_PERMISSION_TRACKER.md). Status: **`DRAFT_READY_FOR_OWNER_REVIEW` (UNSENT)**.

---

## 26. Clean-Room Model Research

Complete 4 GiB VRAM technical & operational plan published in [docs/CLEAN_ROOM_MODEL_DEVELOPMENT.md](docs/CLEAN_ROOM_MODEL_DEVELOPMENT.md): clean-room 512-D MobileFaceNet/ResNet-34 encoder + lightweight 256×256 UNet/AEI-Net generator (`<1.6 GiB` total pipeline VRAM on DirectML/CUDA/CPU ONNX), zero-scraping synthetic + IRB-consented adult training data strategy, estimated `~1,800–3,400` A100-hr (`~\$3,600–\$9,700` commercial estimate or `\$0` via grant), modular drop-in via `ModelRegistry`. Zero training initiated.

---

## 27. Grant Application Drafts

Prepared privately in [docs/GRANT_APPLICATION_DRAFTS.md](docs/GRANT_APPLICATION_DRAFTS.md) — all marked **`DRAFT_READY_FOR_OWNER_REVIEW`** (zero submitted):
1. **NLnet `Restack` / `CodeSupply` Proposal Reference Outline** (explicitly noting NLnet's mandatory **human-authored prose policy** and **Horizon Europe dimension rule**).
2. **Academic / Public-Interest GPU Compute Partnership Brief**.
3. **OSTIF Independent Audit Sponsorship** cross-linked to Section 29.

---

## 28. Historical grant research

The earlier handover recorded these dates on 2026-12-22. Recheck current rules, availability, costs and deadlines before use.
- **NLnet `Restack` & `CodeSupply` (`https://nlnet.nl/propose/`):** Rolling deadlines on the **3rd of every odd month at 12:00 CET** — recorded target **`2027-01-03 12:00 CET`** (followed by `2027-03-03`, `2027-05-03`; €5,000–€50,000 initial grants).
- **OSTIF (`https://ostif.org/get-an-audit/`, `contactus@ostif.org`):** Rolling open-source security audit intake.

---

## 29. Independent Security Assessment Submission Workflow

The private 14-item OSTIF submission package is in [docs/SECURITY_ASSESSMENT_SUBMISSION_WORKFLOW.md](docs/SECURITY_ASSESSMENT_SUBMISSION_WORKFLOW.md) (security overview, threat model, architecture, inventory, updated SBOMs, container remediation evidence, crypto review, internal tests, known vulnerabilities, scope, remediation/retest plan, copy-ready unsent inquiry, manual submission steps, owner checklist). Status: **`SUBMISSION_WORKFLOW_READY`** (zero transmitted; **`G11` stays `BLOCKED`**).

---

## 30. External Communication Status

Audited in [docs/EXTERNAL_SUBMISSION_TRACKER.md](docs/EXTERNAL_SUBMISSION_TRACKER.md): **`0` emails sent, `0` grant forms submitted, `0` security audit intakes sent, `0` remote Git operations executed.**

---

## 31. Real-World Quality Preparation

Per **Owner Approval E**, real-world adult footage is unavailable (`0` files) and was NOT re-requested; **`G07` remains `BLOCKED`**. Published ready-to-use adult consent Forms A–C, withdrawal erasure protocol, 14-scenario 100%-zoom perceptual scoring rubric, and acceptance thresholds in [docs/REAL_WORLD_QUALITY_REPORT.md](docs/REAL_WORLD_QUALITY_REPORT.md).

---

## 32. Synthetic Quality Results

- **Historical Phase 3.3–3.4 Preserved:** `60.99–66.68 dB` BG PSNR across 480p/720p/1080p presets; Neural GHOST 1.0 landmark NME `0.0248`, lip-sync MAE `0.0086`, blink MAE `0.0389`, expression MAE `0.0052`; isolated Approach C geometric compositing benchmarked (`7.77 FPS`) and explicitly NOT adopted.
- **Fresh Phase 3.5 Synthetic Occlusion Benchmark:** `67.36 dB` BG PSNR, `0` skipped frames, exact duration/audio.

---

## 33. Targeted AI Quality Improvements

Measured head-to-head on a 96-frame `480p` synthetic moving-bar foreground-occlusion fixture ([docs/REAL_WORLD_QUALITY_REPORT.md](docs/REAL_WORLD_QUALITY_REPORT.md)):
- **`standard` (Contrast):** `17.71 FPS`, `67.36 dB` PSNR, flicker Δ `0.578`, landmark NME `0.0864`, lip-sync MAE `0.0851`.
- **`enhanced` (Contrast + Motion, default):** `16.33 FPS`, `67.36 dB` PSNR, flicker Δ **`0.454` (-21.5%)**, landmark NME **`0.0687` (-20.5%)**, lip-sync MAE **`0.0724` (-14.9%)**, skin LAB ΔE `0.75 → 0.63`. Explicitly notes heuristic limits on skin-toned hands and real conversational footage.

---

## 34. GPU Performance

RTX 2050 Laptop (4 GiB VRAM, DirectML `1.24.4`, `DmlExecutionProvider`, zero hardware modification): cold load `2.76–7.79 s`, sustained active clocks `1,475–1,660 MHz`, peak temperature `59–67°C`, `0.0%` thermal/power throttling, flat `1,956 MiB` VRAM across 11,340 continuous frames, **`34.2 ms` mid-render cancellation latency**, and **`1,954 → 49 MiB` VRAM release** (`97.5%` reclaimed) on `swapper.unload()`.

---

## 35. Extended Video Benchmarks

Fresh Phase 3.5 measurements ([docs/EXTENDED_VIDEO_BENCHMARKS.md](docs/EXTENDED_VIDEO_BENCHMARKS.md), `Balanced` preset, `0` skipped frames, exact AAC duration, full frame & AI disclosure export validation):

| Workload | Frames (`Skip`) | Detection | Generation (`FPS`) | Export + Validation (`max_pts_err`) | Total | Avg Clock / Peak Temp | Peak VRAM / RSS |
|---|---:|---:|---:|---:|---:|---:|---:|
| **1080p 24fps · 60 s** | `1,440 (0)` | `6.60 s` | `117.59 s` (**`12.25 FPS`**) | `30.12 s` (`0.0 s`) | `154.31 s` | `1,588 MHz` / `67°C` | `1,956` / `1,240.6 MiB` |
| **1080p 30fps · 60 s** | `1,800 (0)` | `11.48 s` | `210.40 s` (**`8.56 FPS`**) | `33.50 s` (`0.0 s`) | `255.38 s` | `1,547 MHz` / `59°C` | `1,956` / `1,238.0 MiB` |
| **1080p 60fps · 15 s** | `900 (0)` | `3.56 s` | `98.03 s` (**`9.18 FPS`**) | `13.60 s` (`0.0 s`) | `115.19 s` | `1,598 MHz` / `59°C` | `1,956` / `1,233.5 MiB` |
| **480p 24fps · 300 s (5m)** | `7,200 (0)` | `25.42 s` | `682.77 s` (**`10.55 FPS`**) | `42.07 s` (`0.0 s`) | `750.26 s` | `1,475 MHz` / `61°C` | `1,956` / `358.4 MiB` |

*Skipped Optional Workloads (Honest Record):* `720p 5 min @ 24 fps` (deferred; `720p 2 min` verified at `11.03 FPS` in Phase 3.4) and optional `1080p 5 min @ 60 fps` (`18,000` frames; skipped to respect safe laptop session limits).

---

## 36. Processing Time Estimator

Implemented in [backend/app/engine/estimator.py](backend/app/engine/estimator.py), `GET /api/v1/system/estimate`, [src/api/client.js](src/api/client.js), and [Studio.jsx](Studio.jsx) ([docs/PROCESSING_TIME_ESTIMATION.md](docs/PROCESSING_TIME_ESTIMATION.md)): uses measured Phase 3.4/3.5 DirectML & CPU throughput, real cold/warm swapper state, live DB queue depth, preset & multi-face scaling, displays stage-by-stage detection/generation/export/total times + explicit uncertainty notes (`±15%` verified vs `±35–50%` unverified envelopes), and switches to live worker `frames_done`/`fps`/`elapsed`/`eta_seconds` during execution without fabricating progress.

---

## 37. Database Verification

- Local SQLite Schema 31 (`34` tables) verified across all `191` pytest tests.
- Remediated 2-stage PostgreSQL 16 (`morphix-staging-postgres:16`, `0` CVEs via `su-exec`) booted cleanly on existing persistent `morphix_pgdata` volume with TLS `sslmode=verify-full` (TLSv1.3 `TLS_AES_256_GCM_SHA384`), least-privilege `morphix_app` DDL denial, and passed fresh Phase 3.6 isolated backup/restore parity (`27` active tables, `19` rows).

---

## 38. Valkey Verification

- Remediated `morphix-staging-valkey:8` (`0` CVEs, `read_only: true`) re-verified live in Phase 3.6 rejecting unauthenticated `PING` (`AuthenticationError`), accepting authenticated `PING`, and enforcing shared fail-closed sliding-window rate limits across both Distroless API replicas.

---

## 39. Private S3 Verification

- Rebuilt Phase 3.6 `morphix-staging-s3:latest` (verified upstream VersityGW `v1.12.0` compiled with Go `1.27.5` + `golang.org/x/net@v0.64.0`, **`0` CVEs**, `86.1 MB`) verified live on internal network + hybrid loopback drill: unauthenticated HTTP GET returns **`403 Forbidden`**, atomic uploads/downloads + exact SHA-256 verified, orphan reconciliation & purge verified, existing `morphix_s3_data` volume preserved.

---

## 40. Distributed Worker Verification

- Monotonic fenced `WorkerLeaseGuard`, heartbeat renewal, stale-lease recovery, consent-revocation pre-publication blocking, and crash-consistent `reconcile_staged_publications()` preserved and verified across `198` pytest tests.
- **Fresh Phase 3.7 15-Step Hybrid Windows RTX 2050 DirectML GPU Worker (`2026-12-21T21:09:32Z`, [docs/HYBRID_GPU_VERIFICATION.md](docs/HYBRID_GPU_VERIFICATION.md)):** Executed end-to-end against the Phase 3.7 PostgreSQL-only Distroless (`sha256:5ba2c3fcb469...`) + Go `1.27.5` VersityGW + PostgreSQL 16 `su-exec` TLS + Valkey `--requirepass` staging stack using synthetic fixtures (`public/original.mp4` + `public/result.webp`) — **`DmlExecutionProvider`, `48/48` frames replaced (`0` skipped), `14.68 FPS` (`3.27 s`)**, `22` live PG progress updates, fenced atomic publication, Go `1.27.5` VersityGW `403` unauth denial, 480p export round-trip SHA-256 verified, and clean teardown (historical Phase 3.6 / 3.3 baselines: `14.72 FPS` / `13.45 FPS`). `hybrid_gpu_verification` remains explicitly marked `SKIPPED` inside headless `verify-release.ps1`.

---

## 41. Backup Scalability

Documented in [docs/DISTRIBUTED_BACKUP_RECOVERY.md](docs/DISTRIBUTED_BACKUP_RECOVERY.md): `MXBK02` (`AES-256-GCM` + `scrypt(N=32768, r=8, p=1)`) enforces strict `MAX_ARCHIVE_BYTES = 2 GiB`, `MAX_SCRYPT_N = 2**18`, and `MAX_HEADER_BYTES = 65,536 B` DoS bounds, with a documented scale-out path (>1 GiB S3) separating `<50 MiB` encrypted PG metadata snapshots from streaming SSE-KMS S3 replication while preserving independent durable revocation tombstones.

---

## 42. Recovery Verification

- **Fresh Phase 3.7 Live Drill (`2026-12-22`, PostgreSQL-only Distroless + Go `1.27.5` VersityGW + PG 16 `su-exec` TLS + Valkey `--requirepass`):** **`0.878 s` caller / `876.6 ms` internal** `MXBK02` backup (`4,533,667 B`, `27` tables, `19` rows, `4` active objects included, `4` revoked/expired/unpublished excluded), **`0.297 s` caller / `295.3 ms` internal** isolated restore RTO, `3` post-backup revoked/deleted objects blocked by tombstones, `1` orphan purged, `4/4` negative checks (truncated, tampered, wrong passphrase, non-empty target) rejected.
- **Historical Baselines Preserved:** Phase 3.6 (`0.709 s` / `708.4 ms` backup; `0.314 s` / `312.0 ms` RTO); Phase 3.5 (`0.961 s` / `959.0 ms` backup; `0.425 s` caller / `421.6 ms` internal RTO).

---

## 43. Internal Security Findings

- **Fresh Phase 3.7 `14/14` live staging controls PASSED** against the PostgreSQL-only Distroless + Go `1.27.5` VersityGW + PG 16 TLS + Valkey `--requirepass` stack, plus `0` CRITICAL / `0` HIGH across all 5 images AND all 3 copied runtime libraries, `0` unresolved dynload links, `SHELL_EXISTS=False`, and automated copied-library SHA-256/dpkg/SBOM reconciliation (`test_phase37.py`). Explicitly distinguished from independent external penetration testing (`G11 BLOCKED`).

---

## 44. Privacy Safeguards

Login-free 256-bit anonymous workspace isolation, hashed tokens, `Secure`/`HttpOnly`/`SameSite=Strict` cookies + CSRF, ephemeral memory-only embeddings, private S3/local storage with zero public URLs, TTL retention sweeps, DSN secret redaction, and backup/restore revocation tombstones.

---

## 45. Abuse Prevention

Explicit revocable consent grants bound to media/assignments, mandatory visible + container metadata AI disclosure validated on every exported frame, authenticated Valkey fail-closed per-IP/per-workspace rate limits, quotas, `/api/v1/reports`, and `python -m app.admin` suspension/triage CLI.

---

## 46. Moderation Readiness

Zero-cost moderation plan & escalation/appeals workflow published in [docs/PUBLIC_BETA_OPERATIONS.md](docs/PUBLIC_BETA_OPERATIONS.md) prioritizing NCII, minor exploitation, impersonation, fraud, and harassment, backed by synthetic incident-response exercise verification. Zero personnel fabricated; **`G12` remains `PARTIAL`** until human operators are staffed.

---

## 47. Incident Response

Maintained in [docs/INCIDENT_RESPONSE.md](docs/INCIDENT_RESPONSE.md): P0–P3 SLAs, immediate `MORPHIX_PUBLIC_AI_ENABLED=false` kill-switch, Ed25519 `key_id` revocation, `app.admin` emergency suspension & grant revocation, credential rotation, and tombstone-enforced recovery.

---

## 48. Free Hosting Research

Updated in [docs/FREE_HOSTING_RESEARCH.md](docs/FREE_HOSTING_RESEARCH.md) (`G13 BLOCKED`): explains why Colab/HF free tiers cannot host production Morphix AI, verifies current NLnet `Restack`/`CodeSupply` & OSTIF programs, academic GPU allocations, voluntary zero-paywall sponsorships, and self-hosting first. Zero cloud accounts, payment cards, or domains created; owner laptop never exposed publicly.

### Optional Managed Cloud Services Decision Table (Verified `2026-12-22`, Research Only — Self-Hosted Stack Remains Default)

| Candidate | Core Compatibility Verdict | Free-Tier Limits (`2026-12-22`) | Cost Triggers & Unverified Terms | Privacy & Operational Gaps | Self-Hosted Fallback |
|---|---|---|---|---|---|
| **Vercel** | **Static UI only (NOT same-origin API without separate public HTTPS backend).** CLI (`vercel --prod`, ≤100 MB) deploys without GitHub; rewrites must never point at the Windows laptop, and cross-origin calls weaken `SameSite=Strict` cookies. | Hobby `\$0/mo` (**non-commercial/personal only**); `100 GB` transfer, `1M` CDN reqs, `1M` function invocations, `100` deploys/day, `1 h` logs. | Exceeding limits pauses features until 30-day reset; org/commercial use triggers Pro (`\$20+/seat/mo`). Streaming `150–500 MB` multipart uploads via rewrites is **unverified**/unsuitable. | Edge terminates TLS & logs HTTP metadata (`1 h`); cannot run FastAPI GPU/PyAV workers. | Non-root Nginx (`deploy/Dockerfile.frontend`, `0` CVEs, `512M` streaming proxy). |
| **Supabase PostgreSQL** | **Compatible server-side only (no Supabase Auth or browser DB access).** Standard Schema 31, `psycopg3`, custom `morphix_app`, and **Postgres SSL Enforcement** work once PostgREST public schema/`anon` grants are locked down. | Free `\$0/mo`: `500 MB` DB, shared CPU (~`500 MB` RAM), `5 GB` egress, `2` projects; **auto-pauses after 7 days inactivity**. | >`500 MB`, IPv4 direct PG, dedicated PgBouncer, or PITR require Pro (`\$25+/mo`). Free direct PG is **IPv6-only**; IPv4 needs Supavisor **Session Mode (`5432`)** (Transaction `6543` breaks prepared statements); Supavisor `sslmode=verify-full` CA pinning needs pre-trial check. | Multi-tenant cloud DB; PostgREST must be disabled/revoked so no browser key accesses tables; no VPC peering on Free tier. | 2-stage PostgreSQL 16 (`deploy/Dockerfile.postgres`, `0` CVEs, `sslmode=verify-full`, internal net). |
| **Cloudflare Turnstile** | **Compatible as optional additive abuse gate.** Zero user accounts; server-side `POST https://challenges.cloudflare.com/turnstile/v0/siteverify` layers strictly on top of Valkey rate limits without weakening them. | Free (`\$0/mo`) unlimited verifications; `20` widgets, `10` hostnames/widget, `7`-day analytics; independent of Cloudflare DNS/CDN. | Enterprise branding removal or >20 widgets requires paid Enterprise quote. | GDPR/CCPA privacy-first (no ad cookies), but sends browser/network telemetry & optional `remoteip` to Cloudflare (must disclose in `PRIVACY.md` & keep disabled offline); adds external dependency. | Authenticated Valkey 8 (`deploy/Dockerfile.valkey`, `0` CVEs) fail-closed Lua rate limits & quotas. |
| **Cloudflare R2** | **Strongest optional cloud storage fit.** S3 SigV4 API works directly with `S3StorageBackend` (`s3_acl=""`), private buckets, backend-proxied downloads, `DeleteObject`, `24h` lifecycle rules, and preserves `distributed_backup.py` restore-time revocations. | Free monthly: `10 GB` storage, `1M` Class A ops, `10M` Class B ops, **`\$0` egress**. | **Requires a payment card on file to activate R2 even on the free tier** (prohibited under ₹0 / no-card policy); overages `~\$0.015–\$0.0185/GB-mo`, `\$4.50/M` Class A, `\$0.36/M` Class B. SSE-KMS parity & ~24h purge lag require pre-trial check. | Private user videos rest on Cloudflare infrastructure (DPA/`PRIVACY.md` update required); ~24h lifecycle lag still needs backend TTL janitor `DeleteObject`. | Private VersityGW (`deploy/Dockerfile.s3`, Apache-2.0, internal net) or `LocalStorageBackend`. |

*None of the four candidates provides free public GPU inference; GPU worker funding remains a Gate 13 prerequisite.*

---

## 49. Operating Cost Estimates

Order-of-magnitude estimates only (`₹0 / $0` spent; [docs/OPERATING_COSTS.md](docs/OPERATING_COSTS.md)): Private staging `\$0/mo`; Tier-1 Small Free Beta (`1× L4/T4 GPU` + 2 API + managed PG + Valkey + zero-egress S3) est. `~\$380–\$825/mo`; Tier-2 Growing Free Beta (`4× GPU`) est. `~\$1,440–\$3,040/mo` (excl. human moderation staffing & external audits).

---

## 50. Sustainable Capacity

Calibrated from measured sustained FPS ([docs/PUBLIC_BETA_CAPACITY.md](docs/PUBLIC_BETA_CAPACITY.md)): `~85` short 480p jobs/hr (`~2,040/day`), `~30` 720p 30s jobs/hr (`~720/day`), `~45` 1080p 30s jobs/hr (`~1,080/day`) per entry-level GPU worker under strict FIFO fairness (zero paid priority) and hard fair-use quotas (`150 MiB` upload, `60 s` beta cap, `1` active job/workspace, `24h` TTL).

---

## 51. Frontend Improvements

Added live hardware-calibrated *Processing estimate* card in [Studio.jsx](Studio.jsx) wired via `estimateProcessing()` in [src/api/client.js](src/api/client.js), preserving dark violet/cyan cinematic design, zero logins/paywalls, and warning-free Vite build (`1.38–2.88 s`).

---

## 52. Backend Improvements

- Non-circular 6-state lifecycle & canonical `G01`–`G13` evidence snapshotter (`backend/app/release_gates.py`).
- Bound `evidence_snapshot_sha256`, `deployment_config_id`, and `authorization_scope` checks (`backend/app/engine/models.py`).
- Hardware-calibrated processing estimator (`backend/app/engine/estimator.py`, `GET /api/v1/system/estimate`).

---

## 53. Accessibility

Verified in live Edge & Chrome across desktop & mobile viewports: keyboard Tab focus reaches interactive links (`A`), `aria-live="polite"` on the new Processing estimate panel, `prefers-reduced-motion` honored (`reduced_motion_matched: true`), zero horizontal overflow (`home_overflow: false`, `studio_overflow: false`), zero password inputs.

---

## 54. Created Files (Phase 3.5–3.7)

- **Phase 3.7:** `backend/tests/test_phase37.py`, `backend/PHASE-3.7.md`
- **Phase 3.6:** `backend/container_scan.py`, `backend/tests/test_phase36.py`, `backend/PHASE-3.6.md`
- **Phase 3.5:** `backend/app/engine/estimator.py`, `backend/tests/test_phase35.py`, `backend/PHASE-3.5.md`, `deploy/Dockerfile.postgres`, `deploy/Dockerfile.valkey`, `deploy/Dockerfile.s3`, `docs/RELEASE_LIFECYCLE.md`, `docs/CONTAINER_REMEDIATION_REPORT.md`, `docs/SUPPLY_CHAIN_SECURITY.md`, `docs/MODEL_PERMISSION_TRACKER.md`, `docs/CLEAN_ROOM_MODEL_DEVELOPMENT.md`, `docs/SECURITY_ASSESSMENT_SUBMISSION_WORKFLOW.md`, `docs/EXTERNAL_SUBMISSION_TRACKER.md`, `docs/EXTENDED_VIDEO_BENCHMARKS.md`, `docs/PROCESSING_TIME_ESTIMATION.md`

---

## 55. Modified Files (Phase 3.7)

- `backend/app/database.py`, `backend/app/main.py`, `backend/media_backup.py`, `backend/app/migrate_pg.py`
- `deploy/Dockerfile.backend`, `backend/container_scan.py`, `verify-release.ps1`
- `docs/RELEASE_GATE_REGISTRY.json`, `docs/RELEASE_CHECKLIST.md`, `docs/RELEASE_LIFECYCLE.md`, `docs/STAGING_SBOM.json`, `docs/CONTAINER_REMEDIATION_REPORT.md`, `docs/CONTAINER_VULNERABILITY_REPORT.md`, `docs/DISTRIBUTED_BACKUP_RECOVERY.md`, `docs/HYBRID_GPU_VERIFICATION.md`
- `AGENTS.md`, `FINAL_REPORT.md`

---

## 56. Removed Files

None.

---

## 57. Automated Test Results (Phase 3.7 record)

**`.\verify-release.ps1 -Mode Release -RunTrivy` (Phase 3.7, `2026-12-21T21:18:35Z`):** **12/12 executed checks PASSED (`mandatory_failures=0`, `179.5 s`):**
- `system_preflight` (`5.98 s`), `ruff_lint` (`0.06 s`, `0` errors), `pip_check` (`1.43 s`), **`backend_pytest` (`118.51 s`, `198/198 passed`)**, `vite_production_build` (`2.26 s` / `1.12 s`, `0` warnings), `sbom_artifacts_valid` (`144` / `353`), `pip_audit_live` (`6.36 s`, `0` vulns), `npm_audit_prod` (`2.37 s`, `0` vulns), `supply_chain_and_secret_scan` (`4.94 s`), **`trivy_container_scan_live` (`30.73 s`, `5/5` images + copied-library SHA-256/dpkg/SBOM reconciliation: `CRIT=0`, `HIGH=0`, `fixable=0`, `TOT=45`, `UNIQUE_ALL=24`, `COPIED_LIBS_RECONCILED verified=3`, `additional_unresolved_high=0`, `g10_clean_eligible=True`)**, `staging_preflight` (`6.32 s`), `release_gate_lifecycle` (`0.22 s`, `EXTERNAL_GATES_PENDING`, `PASSED=8, PARTIAL=1, BLOCKED=5, NOT VERIFIED=0`).
- Explicitly logged as `SKIPPED` inside `verify-release.ps1` (all three freshly executed and verified separately in Phase 3.7): `browser_e2e`, `distributed_backup_drill`, `hybrid_gpu_verification`.

---

## 58. Browser Verification (Phase 3.7 record)

- **Fresh Phase 3.7 27-Step Live Microsoft Edge E2E (`verify_e2e_phase30.py`, `2026-12-21T21:06:53Z` → `21:07:56Z`, `62.7 s`, isolated synthetic workspace, `MORPHIX_PUBLIC_AI_ENABLED=false`):** **PASSED** (`LIVE_LAUNCHER_OK`, `created, analyzed, selected, validated, stepped, trimmed and reset`, `real job resumed on refresh`, `playing drift 0.00371 s [3.71 ms]`, `export consent, cancel, retry, refresh, preview, download and deletion passed`, `corrupt input recovery`, `shared draft and SQLite copies`, `JOURNEY_CORE_OK`, `SETTINGS_AND_ABUSE_REPORT_OK`, `CONSENT_REVOKE_BLOCKS_OUTPUT_OK`, `CROSS_WORKSPACE_ISOLATION_OK`, `OPERATOR_SUSPENSION_AND_RESTORE_OK`, `DELETE_CLEANUP_AND_SESSION_REVOKE_OK`, `ZERO_ERRORS_AND_ZERO_LEAKS_OK`, `LAUNCHER_STOPPED_CLEANLY`).
- **Fresh Phase 3.7 Microsoft Edge + Google Chrome (PostgreSQL-Only Distroless Staging Stack `https://127.0.0.1:8443`, `2026-12-21T21:09:45Z`):** **PASSED** across desktop & mobile reduced-motion viewports (`0` console/page errors, `0` overflow, `public_banner_ok: true`, keyboard Tab focus `A`, `reduced_motion_matched: true`, zero password fields).
- **Live Local Studio at Handoff (`http://127.0.0.1:5174/#studio` & `http://127.0.0.1:8000/api/v1/health`):** Restarted cleanly after Release CI with `MORPHIX_PUBLIC_AI_ENABLED=false` and confirmed live (`HTTP 200` on both `5174` and `8000`, `DmlExecutionProvider`, `public_release_eligible: false`).
- **Firefox / WebKit:** Not installed locally (honestly recorded; not installed without approval).

---

## 59. Infrastructure Verification (Phase 3.7 record)

- All 7/7 Phase 3.7 containers (PostgreSQL-only Distroless `backend-1`/`backend-2`/`maintenance` confirmed zero-SQLite, `0`-CVE `frontend`, `0`-CVE `postgres 16 su-exec`, `0`-CVE `valkey 8 --requirepass`, `0`-CVE Go `1.27.5` `s3` VersityGW) booted **7/7 Healthy** on existing persistent volumes (`~494 MiB` total active RAM across all 7 containers), `ai_available=false` confirmed fail-closed, fresh Phase 3.7 distributed backup/recovery (`0.878 s` caller / `876.6 ms` internal backup, `0.297 s` caller / `295.3 ms` internal RTO), fresh 15-step hybrid RTX 2050 DirectML worker (`14.68 FPS`) + 14/14 live security controls, and fresh Edge+Chrome staging UI checks all passed; temporary staging containers are cleanly **STOPPED** leaving staging ports (`8443`, `5432`, `6379`, `9000`) free with persistent volumes intact.
- **Final Service State at Handoff:** Local Morphix AI Studio (`start-morphix.ps1 -NoBrowser` with `MORPHIX_PUBLIC_AI_ENABLED=false`) is **RUNNING** on `http://127.0.0.1:5174/#studio` and `http://127.0.0.1:8000` for immediate user access; private WSL staging stack is **STOPPED**. Zero disagreements remain between live code, `docs/RELEASE_GATE_REGISTRY.json`, `backend/PHASE-3.7.md`, and `FINAL_REPORT.md`.

---

## 60. Tools Actually Used (Phase 3.7 record)

- File tools (`read_file`, `write_file`, `edit_file`)
- PowerShell terminal (`run_command`, `manage_task`) running Docker/Compose/Trivy inside WSL 2, `pytest`, `ruff`, `pip`, `pip-audit`, `npm`, Vite, `nvidia-smi`, Playwright Edge & Chrome, and PG/Valkey/S3 drills
- Web search (`search_web`) verifying current NLnet `Restack`/`CodeSupply` rules/deadlines, OSTIF intake, and InsightFace/AI-Forever contacts
- Progress UI (`update_steps`, `update_focus`)

---

## 61. MCP servers

The original entry covered Phase 3.5 only. No Phase 3.7 usage is inferred. See section 73 for this session.

---

## 62. Plugins

The original entry covered Phase 3.5 only. No Phase 3.7 usage is inferred. See section 73 for this session.

---

## 63. Skills

The original entry covered Phase 3.5 only. No Phase 3.7 usage is inferred. See section 73 for this session.

---

## 64. Specialized Agents Actually Used (Phase 3.7 record)

- `browser` subagent (`Studio Browser Verifier`, `Model: "flash"`) used during the final handoff session to navigate, inspect, and visually verify `http://127.0.0.1:8000/api/v1/health`, `http://127.0.0.1:5174/`, and `http://127.0.0.1:5174/#studio` (host-verified screenshot & origins).

---

## 65. External Expenditure

**`₹0 / $0`** (zero cloud services, licenses, domains, datasets, or audits purchased; zero paid trials activated).

---

## 66. Installation Instructions

1. Follow [backend/README.md](backend/README.md) for Python `3.11.9` (`backend/.venv` with single `opencv-contrib-python==5.1.0.95` + `pip install -r backend/requirements.txt`), Node.js `24.14.0` (`npm install`), and SHA-256-verified local research models in `backend/models/`.
2. For optional private WSL 2 staging, follow [docs/INFRASTRUCTURE_INSTALLATION.md](docs/INFRASTRUCTURE_INSTALLATION.md) (headless Docker Engine + Compose Plugin in `Ubuntu-24.04`, `4 GiB` `.wslconfig`, private secrets/certs in `/root/morphix-staging/`).

---

## 67. Local Startup Instructions

Reuse an already healthy local launcher. For a stopped instance check port ownership first. Run the following from PowerShell only if both ports are free and the local profile is confirmed.

```powershell
Set-Location -LiteralPath 'C:\Users\ravik\Morphix AI'
$env:MORPHIX_PUBLIC_AI_ENABLED = 'false'
$env:npm_config_offline = 'true'
.\check-system.ps1
if ($LASTEXITCODE -eq 0) { .\start-morphix.ps1 -NoBrowser }
```

Only the owner should request a drain with `.\stop-morphix.ps1` when processing has finished. Local CI needs free ports and a new report filename. The historical Release command in section 57 includes network and staging actions outside the current scope.

---

## 68. Private staging reference only (leave stopped)

```powershell
.\check-staging.ps1
.\start-staging.ps1          # Private loopback HTTPS gateway: https://127.0.0.1:8443
.\start-staging.ps1 -Hybrid  # Adds loopback-only PG/Valkey/S3 for Windows GPU worker drills
.\stop-staging.ps1           # Stops containers safely (preserves persistent volumes)
```

---

## 69. Remaining Blockers

6 non-passed external/owner gates in [docs/RELEASE_GATE_REGISTRY.json](docs/RELEASE_GATE_REGISTRY.json) (`1 PARTIAL`, `5 BLOCKED`; **all 8 local engineering gates including `G10` are now `PASSED`**):
1. `G02_AI_MODEL_CLEARANCE` (`BLOCKED`) — Written rightsholder permission OR clean-room trained Apache-2.0 weights.
2. `G07_REAL_WORLD_QUALITY` (`BLOCKED`) — Explicitly consented adult footage (unavailable per Approval E) + 14-scenario perceptual review.
3. `G11_EXTERNAL_SECURITY_ASSESSMENT` (`BLOCKED`) — Actual independent external penetration test & retest attestation.
4. `G12_ABUSE_AND_MODERATION_OPS` (`PARTIAL`) — Named human 24-hour moderation operators & takedown inbox.
5. `G13_PUBLIC_HOSTING_AND_FUNDING` (`BLOCKED`) — Funded zero-paywall public infrastructure, domain, ACME TLS.
6. `G14_OWNER_LAUNCH_AUTHORIZATION` (`BLOCKED`) — Offline Ed25519 owner signature bound to canonical `G01`–`G13` `evidence_snapshot_sha256` after `G01`–`G13` all pass.

---

## 70. Known Limitations

- Local research models (`arcface_w600k_r50`, `ghost_1_256`, `arcface_converter_ghost`) remain non-commercial/unverified (`256×256` native resolution); heuristic occlusion protection can miss fast skin-toned hands.
- `morphix-backend:staging` (PostgreSQL-only Distroless) carries `45` unfixed upstream Debian 13 `MEDIUM` (`30`) / `LOW` (`12`) / `UNKNOWN` (`3`) base runtime findings (`24` unique) and `0` CRITICAL / `0` HIGH; all `4` other staging images (`frontend`, `postgres`, `valkey`, `s3`) are at literal `0` CVEs.
- Optional `720p 5 min @ 24fps` and `1080p 5 min @ 60fps` benchmarks skipped to keep single-session laptop runtime bounded.
- Firefox/WebKit Playwright browsers not installed locally (tested on Edge & Chrome).

---

## 71. Pending Owner Approvals

1. Approve manual transmission of Approach A model licensing inquiries ([docs/MODEL_LICENSING_INQUIRIES.md](docs/MODEL_LICENSING_INQUIRIES.md)).
2. Review/rewrite in human prose and submit NLnet `Restack`/`CodeSupply` grant (verify Horizon Europe eligibility; historical target to recheck `2027-01-03 12:00 CET`; [docs/GRANT_APPLICATION_DRAFTS.md](docs/GRANT_APPLICATION_DRAFTS.md)).
3. Optionally publish clean Apache-2.0 source (zero GitHub requirement) and approve submitting the 14-item OSTIF independent audit workflow ([docs/SECURITY_ASSESSMENT_SUBMISSION_WORKFLOW.md](docs/SECURITY_ASSESSMENT_SUBMISSION_WORKFLOW.md)).
4. Future human moderation staffing (`G12`), zero-paywall public hosting (`G13`), consented adult media (`G07`), and final offline Ed25519 launch signature (`G14`).

---

## 72. Public Release Verdict

**PUBLIC RELEASE VERDICT: `BLOCKED` (DO NOT DEPLOY PUBLICLY).**  
Phase 3.7 completes **100% of all local engineering gates (`8/8 PASSED`: `G01`, `G03`, `G04`, `G05`, `G06`, `G08`, `G09`, `G10`)** at `₹0 / $0` spend, advancing the lifecycle cleanly to **`EXTERNAL_GATES_PENDING`** with `0` CRITICAL and `0` HIGH container CVEs across all 5 images AND all 3 copied runtime libraries, zero unresolved dynload links, fresh 27-step Edge E2E (`62.7 s`, `3.71 ms` drift), fresh distributed recovery (`0.297 s` / `295.3 ms` RTO), and fresh 15-step hybrid RTX 2050 DirectML GPU worker verification (`14.68 FPS`). Public AI MUST remain fail-closed (`MORPHIX_PUBLIC_AI_ENABLED=false`) until the 6 remaining external/owner gates (`G02`, `G07`, `G11`, `G12`, `G13`, `G14`) are genuinely cleared.

---

## 73. Phase 3.8 · 2026-12-22

### Local result and release decision

**Local verification passed. Public release remains BLOCKED.** [Studio](http://127.0.0.1:5174/#studio) and [API health](http://127.0.0.1:8000/api/v1/health) returned HTTP 200 after the launcher process detached. Both listeners belonged to one process on `127.0.0.1` only. At 14:10 IST the API reported version 1.0.0, `local`, database OK, `DmlExecutionProvider`, `public_ai_enabled=false` and `public_release_eligible=false`. No WSL distribution was running and no listener occupied 8443, 5432, 6379 or 9000. Staging volumes were left untouched.

The existing Windows application pairs the React/Vite/Three.js editor with FastAPI, local SQLite, private file storage and one processing worker. Anonymous workspaces, revocable consent, explicit face selection, source timing and audio, unselected faces, visible and metadata disclosure, and encrypted recovery remain in scope. The isolated staging design uses PostgreSQL, Valkey and private S3-compatible storage. No models, dependencies, user settings, data migrations or licensing terms were changed. The application stays free, login-free and subscription-free. Actual spend **₹0**. No remote Git, accounts, trials, external messages, submissions, publishing, owner signatures or deployment.

### Registry reconciliation

The validator reproduced the handover digest `78f9e12e6d205c2bf30e0de8fac29e428eea2f15641ad23287dbe5425f35ea07` before editing. The current canonical G01–G13 digest is `8ab5868058476ea5a380dc29c6c0faace22122b15a071bfa31d932b9b692f6c1`. Only the G10 evidence string changed. The text now counts Dockerfile patterns, which changes the evidence hash even though the image and gate decisions did not change. The digest covers canonical registry fields including evidence text. It does not hash linked files recursively. All 14 IDs and numbers matched and 33 distinct file references in evidence text resolved, including backend-relative paths and the retained build manifest. The generated [checklist](docs/RELEASE_CHECKLIST.md) matched the renderer before and after the change.

| Registry outcome | Gates |
|---|---|
| Passed (8) | G01 source license, G03 authorization controls, G04 anonymous isolation, G05 database, G06 distributed services, G08 GPU endurance, G09 recovery, G10 scan |
| Partial (1) | G12 moderation operations |
| Blocked (5) | G02 weights, G07 real-world quality, G11 independent assessment, G13 funding and hosting, G14 owner authorization |
| Not verified (0) | None |

The lifecycle is `EXTERNAL_GATES_PENDING`. Both `ready_for_owner_authorization` and `public_release_permitted` are false. Passing the local suite carries no authority to deploy.

### Implementation and discrepancies resolved

- The validator previously accepted an unknown replacement ID, a fractional gate number, blank evidence and string verification flags. With only a renamed prerequisite outstanding, the lifecycle could return ready. It now checks exact ID and number pairs, evidence and date presence, and literal JSON true for G09–G11 verification. The tests exercise each open prerequisite in isolation.
- An owner authorization alone previously set the summary permission flag. Only the released state now does so. Public health and AI processing share a guard requiring the validated registry, current digest, an Ed25519 result, deployment identity, scope, explicit deployment approval, verified configuration and eligible models. The two new operator attestations default to false and target strings default to empty. No approval values were installed. The current staging image lacks a bundled registry and would stay closed. Any future public build needs independently verified evidence provisioning. Local health exposes the effective switch, keeping public diagnostics minimal.
- [Extended benchmark evidence](docs/EXTENDED_VIDEO_BENCHMARKS.md) and the retained 22 December `extended_p35.json` separate **480p at 24 fps for 300 s (7,200 frames)** from **1080p at 60 fps for 15 s (900 frames)**. Both show zero skipped frames and zero reported export timestamp error. The 18,000-frame five-minute 1080p60 job was skipped. No endurance run was repeated.
- [Dockerfile](deploy/Dockerfile.backend) targets `_sqlite3*.so` and `_uuid*.so` separately, plus six families `_crypt*.so`, `_curses*.so`, `_dbm*.so`, `_gdbm*.so`, `_tkinter*.so` and `readline*.so`. The `sqlite3` package and omitted `metadata_backup.py` are separate. The curses wildcard could also match `_curses_panel`. The retained manifest verifies the three copied libraries, with no pre-removal list to establish a seventh individual file. The Phase 3.7 scan found 0 critical/high and 30 medium, 12 low, 3 unknown on the backend. This remains dated evidence for that image.
- Local commands already resolve their root dynamically. The staging wrappers now use a separate working directory argument for paths with spaces. The status check queries the Compose project label and propagates Docker errors. No staging command ran. The historical venv creation command remains in generated metadata. The actual Python and Ruff executables worked at the new root.

### Commands and evidence from this session

| Check | Verified result |
|---|---|
| `git rev-parse --show-toplevel`, `git status --short --branch`, repository and dependency review | Confirmed `C:\Users\ravik\Morphix AI`, branch `main`, existing modified and untracked files. Git warned about two missing optional skill paths. No reset, clean, stash, commit or remote operation. |
| Backend venv, `app.release_gates` load, validate, summarize and render | Original and updated snapshots reproduced. The structured comparison used explicit UTF-8 after a default-encoding comparison misread a dash in G14. Only G10 evidence differs. |
| Targeted pytest for phases 2.9, 3.0, 3.5 and 3.8 | Initial 9 failures and 16 passes including missing local health visibility. After fixes 25 passed, 12 deselected. Added a missing-registry case before full CI. Only synthetic approvals in isolated test fixtures. |
| `.\verify-release.ps1 -Mode Local -ReportPath <unique-local-path>` with offline npm and pip | **6/6 PASS**, zero mandatory failures in 207.37 s, report timestamp 2026-12-22 08:35:16 UTC. Preflight verified all five model checksums and dependencies. Ruff clean. `pip check` clean. `python -m pytest -q -p no:cacheprovider` **221 passed in 187.23 s**. `npm.cmd run build` succeeded in 1.84 s of Vite build time. CycloneDX counts 144 local and 353 staging. |
| Separate `backend/verify_phase28.py` via `test_ui()` with the existing `verify_phase27` journey | Headless Edge, isolated synthetic storage and fresh profile. Verified duplicate-start refusal, analysis, selection, portrait validation, editing, consent, generation across refresh, comparison drift 30.407 ms below 85 ms, responsive widths, export cancellation/retry, preview, download, deletion, drafts, server copies, redacted diagnostics and offline recovery. Two clean shutdowns. Three SQLite project and preview restores after restart. |
| PowerShell parser, `.\check-system.ps1` and `.\start-morphix.ps1 -NoBrowser` | Three staging wrappers, local startup and CI scripts parsed. Free ports and local settings confirmed before launch. The ordinary launcher remained healthy on a separate follow-up request. |

Machine evidence is outside Git at `%LOCALAPPDATA%\Temp\morphix-p38-review-1356\local-ci.json`. Both the synthetic browser workspace and rollback copies are private temporary files. Tools actually used were Codex shell and file operations, PowerShell, Git locally, ripgrep, Python, pytest, Ruff, pip, npm, Vite, Playwright with Edge, WSL status and two read-only review agents for handover and external evidence. No external MCP service, plugin or skill was invoked.

**Historical separation.** The preserved Phase 3.7 Release report at 2026-12-21 21:18:35 UTC has 12 executed passes including 198 tests, plus three skips. The 27-step Edge run at 21:06:53–21:07:56 UTC, distributed recovery on 22 December local time and hybrid GPU run at 21:09:32 UTC on 21 December were separate. The retained hybrid artifact’s filename and phase field say 3.6. Its timestamp and 14.68 FPS match the 3.7 record but cannot alone identify an image. This session’s Local mode skipped browser, distributed recovery and hybrid GPU. Only the separate Edge journey above was rerun. No live package audits, Trivy, staging, recovery or hybrid GPU drills were repeated because they require network access or a separate environment outside this local scope. No real-world evaluation or external program lookup took place.

### Owner decisions and proposed Phase 3.9

**First decision — G02.** Decide whether to pursue written rights for the three restricted files using the [two unsent inquiries](docs/MODEL_LICENSING_INQUIRIES.md), or keep research local while assessing independently cleared alternatives. Reviewing a draft does not approve transmission. The [private tracker](docs/EXTERNAL_SUBMISSION_TRACKER.md) identifies evidence, suppliers and approval boundaries.

| Gate | Verified or reviewed locally | Required next evidence and approval |
|---|---|---|
| G02 | Five files, 714,276,168 bytes. Corrected three abbreviated hashes against manifest 3.3 and provenance. YuNet and MediaPipe cleared in the manifest. | InsightFace R50 needs written hosted-use rights. GHOST generator and converter need rightsholder, conversion and training-data clearance. Apache-2.0 application code does not clear weights. Owner to choose route and authorize any contact separately. |
| G07 | Synthetic results only. Recording and scoring lists differ. Map by name and include facial hair, skin-tone coverage and 1080p close-ups. | Approval E deferred. Evaluator unassigned. Future explicit adult consent for every participant and artifact, independent metrics and 14-scenario human evaluation, required means ≥4/5, no severe mouth/eye failures or bystander contamination, complete disclosure. Stop on withdrawal, erase within 24 h, retain private receipt, exclude restores and invalidate scores. No footage requested. |
| G11 | Private 14-item checklist links checked, historical test, scope, schema, SBOM and vulnerability references corrected. | Assessor unassigned. Owner approval for scope, access and any contact. Independent assessment, remediation, medium dispositions and written retest with no open critical/high findings. No package shared. |
| G12 | Intake and runbooks reviewed against actual CLI. Triage, suspension and deletion are separate. Verify subject independently and drain active jobs before deletion. | Primary and backup unassigned. Approve shift coverage and test intake, escalation under 1/4/24 h for P0/P1/P2, second-operator appeals within 48 h and handoffs. A working legal/takedown inbox and a dated rehearsal are missing. |
| G13 | Single-GPU estimates differ across capacity ($220–450), operating costs ($380–825) and operations ($495–775 per month). Clip duration, active job limits and staffing assumptions differ. 500 full 500 MiB quotas need 244.14 GiB before overhead. | Funding and infrastructure owners unassigned. Reconcile capacity and cost, verify sustained free access, domain, TLS, traffic protection, private storage, recovery and staffing. Recheck historical NLnet 3 January 2027 noon CET target, eligibility, human authorship, costs and OSTIF intake before decisions. No budget committed. |
| G14 | Prerequisites open, unsigned. | Owner alone after all 13 prerequisites pass. Bind the then-current digest, models, manifest, release, target, scope, key and expiry offline. Deployment approval and production verification remain separate. |

### Project files and rollback

Created `backend/tests/conftest.py` and `backend/tests/test_phase38.py`. The following existing files were updated in place.

- **Root** — `check-staging.ps1`, `DEVELOPMENT_ROADMAP.md`, `DEVELOPMENT_STATUS.md`, `FINAL_REPORT.md`, `MODEL_LICENSES.md`, `start-staging.ps1`, `stop-staging.ps1`.
- **Backend** — `backend/app/api/health.py`, `backend/app/config.py`, `backend/app/release_gates.py`, `backend/app/services/abuse_service.py`, `backend/PHASE-3.1.md`, `backend/PHASE-3.7.md`, `backend/tests/test_phase29.py`, `backend/tests/test_phase30.py`.
- **Documentation** — `docs/CONTAINER_REMEDIATION_REPORT.md`, `docs/EXTERNAL_SECURITY_TEST_SCOPE.md`, `docs/EXTERNAL_SUBMISSION_TRACKER.md`, `docs/GRANT_APPLICATION_DRAFTS.md`, `docs/HYBRID_GPU_VERIFICATION.md`, `docs/INCIDENT_RESPONSE.md`, `docs/INFRASTRUCTURE_INSTALLATION.md`, `docs/LOCAL_CI_PIPELINE.md`, `docs/MODEL_PERMISSION_TRACKER.md`, `docs/PUBLIC_BETA_CAPACITY.md`, `docs/PUBLIC_BETA_OPERATIONS.md`, `docs/PUBLIC_DEPLOYMENT.md`, `docs/REAL_WORLD_MEDIA_COLLECTION.md`, `docs/REAL_WORLD_QUALITY_REPORT.md`, `docs/RELEASE_AUTHORIZATION_SECURITY.md`, `docs/RELEASE_CHECKLIST.md`, `docs/RELEASE_GATE_REGISTRY.json`, `docs/RELEASE_LIFECYCLE.md`, `docs/SECURITY_ASSESSMENT_SUBMISSION_WORKFLOW.md`.

Vite regenerated ignored `dist/` assets. Pre-edit copies of existing edited files are under `%LOCALAPPDATA%\Temp\morphix-p38-review-1356` at matching relative paths while retained. To roll back, drain only the owned local launcher after active jobs finish. Compare each copy with the live file and reverse only this session’s changes, preserving later work. Treat both new test files as additions. Keep registry, checklist and digest aligned, rerun validation and offline Local CI with a fresh report path, and recheck local health. Keep public AI disabled throughout. No database, model or volume restore is needed.

### Complete continuation prompt

```text
Continue Morphix AI “New Face. Same Motion.” v1.0.0 Local Research Preview in C:\Users\ravik\Morphix AI. Begin with AGENTS.md, FINAL_REPORT.md section 73, the release registry, lifecycle and checklist, backend/app/release_gates.py, backend/app/services/abuse_service.py, the model manifest, permission and provenance trackers, and docs/EXTERNAL_SUBMISSION_TRACKER.md. Verify the root and inspect local Git changes. Preserve all uncommitted work. Never reset, stash, publish or use remote Git.

Phase 3.8 observed 221 passing backend tests, 6 Local checks and a separate synthetic Edge journey. Recompute the registry and compare the current digest to section 73. Do not force counts or restore a digest. The baseline is EXTERNAL_GATES_PENDING, 8 passed, G12 partial, G02/G07/G11/G13/G14 blocked. Keep MORPHIX_PUBLIC_AI_ENABLED=false. Verify the actual local health response at http://127.0.0.1:8000/api/v1/health and Studio at http://127.0.0.1:5174/#studio. Reuse a healthy launcher. Only if stopped and safe, follow section 67. Keep staging stopped and preserve all volumes.

For Phase 3.9, check for an explicit owner decision on G02. Review newly supplied evidence privately against the exact files and permitted uses. Without a decision, leave inquiries unsent and report the open choice. Keep G07 deferred and do not request footage. Never contact third parties, submit forms, accept terms, spend funds, create accounts, train or download models, issue authorization or deploy. Preserve login-free and subscription-free access, revocable consent, mandatory disclosure, workspace isolation, one local worker, SQLite, PostgreSQL-only staging and encrypted recovery. Use approved isolated synthetic fixtures only.

Make only supported corrections. Reproduce any defect, add regression coverage, run affected tests and applicable offline checks without displacing healthy services. Preserve separate historical dates for staging, browser, security, GPU and recovery results. Update only the consolidated root handover for session reporting. Record changed files, evidence digest, tests, skipped work, service status, rollback, spending, pending decisions and next prompt. Stop at the first required owner decision.
```

---

## 74. Phase 3.9 model licensing comparison

**22 December 2026 · Private local review · G02 blocked · Owner choice pending**

**Recommendation.** Start with Option A as a private evidence review. It preserves a working pipeline and can identify a decisive blocker before any integration work. First ask whether the existing documentation identifies an authorized source for **each** file, especially the converter. It does not yet. Keep both drafts unsent. If the owner prefers independence from those suppliers, or an essential grant is unavailable, paid, ambiguous or incompatible with the service, favor Option B’s paper review. **Neither route has documented ₹0 clearance for hosted use today.** Keeping the Studio local is the current operating decision under either option.

### What would count as clearance

The target is a free, login-free, consent-based public video editor. Morphix would run inference on its servers, with revocable consent and visible and metadata disclosure. It would distribute application source separately and would not ship these weights. [G02](docs/RELEASE_GATE_REGISTRY.json) requires evidence covering every required model, its training provenance and ONNX conversion. The application’s Apache-2.0 license, a matching checksum, participant consent and a free service each address different questions.

| Requirement | A · Seek written confirmation for the installed files | B · Keep research local and evaluate replacements |
|---|---|---|
| Rights coverage | Obtain file-specific authority for the encoder, generator and adapter together. Confirm existing exports and all upstream conditions. | Establish independent rights for every retained and new dependency, including training inputs and teachers. Remove dependence on every uncleared file. |
| Missing evidence | No complete grant, no original-to-export chain for all three and no confirmed adapter author. | No complete matched replacement with verified weights, data, export rights and quality. The clean-room design is a proposal. |
| ₹0 constraint | Private review costs ₹0. Response, terms, fees and legal review costs are unknown. Any required payment fails this budget. | Paper screening costs ₹0. Acquisition, lawful data, compute, engineering, evaluation and maintenance are unfunded. A possible grant supplies no current budget. |
| Engineering effort | Lowest if the identical files are covered. A required re-export or checkpoint substitution triggers a new integration and verification cycle. | Higher. Replace coupled components, recalibrate identity checks and change provider probes, readiness checks and model reporting. |
| Outside dependencies | Requires useful responses from authorized licensors and the export or adapter authors. Any unresolved link keeps G02 closed. | Better tolerance of missing **current** permissions. Depends instead on candidate evidence or cleared data, qualified staff and compute. |
| RTX 2050, 4 GiB | Existing batch-one path works. Registry estimate 1,878 MiB for the three ONNX models. Historical full-run peak 1,956 MiB. | No replacement measured here. The proposed sub-1.6 GiB footprint is an estimate. Verify operator support, peak allocations, sustained runs, unload and CPU fallback. |
| Quality and safety | Lowest regression risk with identical files. Existing occlusion, large-face detail and real-world evidence gaps remain. | New identity space can affect likeness, gaze, speech, seams, bystanders and temporal stability. A lighter model may lose detail. |
| Required validation | Check authority, scope, hashes, conversion chain, notice and expiry obligations. Recheck release guards, normal workflows and G07 separately. | Same evidence checks plus model parity, similarity thresholds, independent quality evaluation, throughput, memory and full consent/export regression. |
| Reversibility | Stop after review without changing the application. Recheck terms after any revocation or material change. | Keep experiments separate if later approved. The current local baseline remains recoverable. Data collection and training effort cannot be recovered by reverting code. |

### Private evidence for the three blocked files

The [manifest](backend/models/manifest.json) records all three as `3.0.0-onnx` under `facefusion/models-3.0.0/resolve/main/` on Hugging Face. That identifies a distribution source. The publisher may differ from the checkpoint owner, exporter and author of the identity adapter. Full SHA-256 values below were recomputed from the local files. No model data or digest was submitted externally.

| Manifest ID, bytes and SHA-256 | Verified use and recorded lineage | Missing proof and relevant draft |
|---|---|---|
| `arcface_w600k_r50` · 174,388,474 B<br>`f1f79dc3b0b79a69f94799af1fffebff09fbd78fd96a275fd8f0cbbea23270d1` | [Register §2.3](docs/MODEL_PROVENANCE_REGISTER.md) identifies InsightFace WebFace600K ResNet-50. MIT library code, research-only checkpoint in the records. The mirror supplies the ONNX encoder. It extracts reference identity and scores High-preset restoration. Export metadata says PyTorch 1.9. | [Draft A](docs/MODEL_LICENSING_INQUIRIES.md) names the matching digest. InsightFace AI Technology Limited is the recorded first licensing contact. Confirm its authority for this R50 checkpoint, official checksum, mirror or export history, WebFace600K conditions and free hosting including the similarity check. Exporter and separate grant unverified. |
| `ghost_1_256` · 514,902,950 B<br>`4eac28021ae80128e9262080cf0da850e3190e41862650c9e805f9a516b3e924` | [Register §2.4](docs/MODEL_PROVENANCE_REGISTER.md) attributes GHOST 1.0 to AI-Forever/Sber. It generates a 256 px patch from the aligned target and converted identity. PyTorch 2.0.1 export. [Phase 2.3](backend/PHASE-2.3.md) records a published digest match at FaceFusion revision `728b9659…`. | [Draft B](docs/MODEL_LICENSING_INQUIRIES.md) covers the generator. Ask the authorized upstream owner to identify the original checkpoint, hash and terms, including VGGFace2, CelebA-HQ and ArcFace supervision. Seek the exporter, script revision, transforms and input/output checksums. Apache-2.0 repository code and a mirror match leave this export unverified. |
| `arcface_converter_ghost` · 20,993,559 B<br>`8ab5e21f9779a025e255e42bcaaea23c6d69a7143d2ae91b81d388ddc7212df1` | [Register §2.5](docs/MODEL_PROVENANCE_REGISTER.md) attributes the family to AI-Forever/Sber via FaceFusion. This separate parameterized ONNX graph maps R50 features to GHOST conditioning and serves as a GPU probe. PyTorch 2.4.0 export, nine initializers, one Div, four Gemm layers and three LeakyRelu operations. | Draft B names the adapter, but evidence does not establish that GHOST maintainers created or control it. Identify the actual author, source checkpoint, training or derivation data, teachers, exporter and terms. A **third source** may be needed. FaceFusion is the first provenance lead, with no assumed power to license upstream or adapter weights. |

The three ONNX graphs declare opset 15. Their producer strings describe tooling. None of the inspected model-level documentation or custom metadata identified a person, license or source checkpoint. The adapter’s matrices span 512 → 1,024 → 2,048 → 1,024 → 512. This is a distinct parameterized transformation. Its training history cannot be inferred from those shapes.

**Other two files.** YuNet `2023mar` (232,589 B, OpenCV Zoo, MIT) supplies detection and five points. MediaPipe `float16/1` (3,758,596 B, Google, Apache-2.0) supplies landmarks and blendshapes on CPU. Both retain the manifest’s `redistribution_permitted` state with notices. No identity or source URL changes appeared against local Git HEAD for any of the five. The working manifest has evolved from schema 2.5 to 3.3. All five match [MODEL_LICENSES.md](MODEL_LICENSES.md), the [provenance register](docs/MODEL_PROVENANCE_REGISTER.md), [tracker abbreviations](docs/MODEL_PERMISSION_TRACKER.md) and live inventory. Those two cleared entries provide no permission for the other three.

**Supplied public leads, dated 22 December, not reopened.** The [InsightFace zoo](https://github.com/deepinsight/insightface/blob/master/python-package/docs/model_zoo.md) and [licensing page](https://www.insightface.ai/solutions/face-recognition-licensing) suggest separate terms. The supplied description of a 15 January 2024 collaborator comment in [GHOST issue 88](https://github.com/ai-forever/ghost/issues/88) calls a model Apache-2.0. It leaves the exact checkpoint, ONNX export, adapter and R50 unidentified. [SFace](https://github.com/opencv/opencv_zoo/blob/main/models/face_recognition_sface/README.md) and [SimSwap](https://github.com/neuralchen/SimSwap/blob/main/README.md#license) are candidate leads only. This review reports the local evidence and open questions without making an independent legal determination.

### A · Proposed edits for future owner review only

Both [drafts](docs/MODEL_LICENSING_INQUIRIES.md) belong to Option A. The [submission tracker](docs/EXTERNAL_SUBMISSION_TRACKER.md) lists both as unsent. The permission tracker describes ten questions, but the actual drafts have five and four numbered questions with different coverage. Draft A already discusses price and self-hosting but assumes an official ONNX file. Draft B groups two artifacts and asks about a future conversion. Neither fully covers expiry, revocation or funded operation. Keep proposed changes here only.

1. **Identify authority.** Request a separate answer for each filename and version. Ask which entity may grant the rights and whether it recognizes this specific mirror conversion. Obtain authoritative hashes for private comparison. Keep the private report and hashes out of proposed correspondence.
2. **Separate uses.** Ask about existing noncommercial local research, private self-hosting by others and server-only free public inference separately. Specify consent, disclosure, no ads or paid priority, no user-data sales and no weight distribution. Ask whether later donations, grants or sponsorship change the answer while user access remains free.
3. **Resolve upstream conditions.** Ask which datasets, teachers, auxiliary weights and third-party terms apply. Request evidence for existing ONNX exports separately from permission to convert official checkpoints, optimize or modify them. Ask about file redistribution only if bundling is proposed later.
4. **Obtain actionable terms.** Request exact attribution and notices, permitted territory and usage limits, one-time, recurring, per-instance and per-use fees, term, renewal, withdrawal, termination and required shutdown or deletion steps. Ask for dated written authority covering the identified files. Silence, a general repository reply or an unaffordable offer leaves the gate blocked.

### B · Smallest viable replacement and candidate review

**With today’s evidence, remove all three blocked dependencies from any proposed hosted path.** Keep YuNet, MediaPipe and the existing non-neural processing where compatible. The smallest documented neural design is a cleared encoder paired with a generator trained for its output, eliminating the standalone converter. This replaces three roles using two models. A joint model could combine roles only if it also supplies a validated identity check. No such complete set is established here. If R50 alone were later cleared, a cleared generator conditioned directly on that exact representation could replace both GHOST files. If only the adapter remained unresolved, an independently cleared, compatible adapter could suffice after validating both ends. No partial substitution by itself clears the other files.

**Actual integration contract.** [Loader and registry](backend/app/engine/models.py) validate paths, size, SHA-256 and revocation. Public eligibility separately checks declared rights, provenance, state and public flags. The compatibility helper checks declared dimensions, required converter identity and provider overlap. It does not inspect learned semantics, fully check the adapter output, run a parity test or measure peak memory.

- [GhostFaceSwapper](backend/app/engine/swapper.py) validates the selected portrait, warps five points to the ArcFace 112 template, converts BGR to RGB, scales pixels by `(x − 127.5) / 127.5` and uses float32 NCHW batch one. The encoder’s raw `[1,512]` output goes directly to the adapter without a Python L2 normalization step. A normalized 512-vector from another encoder can have different scale, orientation and identity meaning. Padding a shorter vector cannot reproduce the training relationship.
- A separate five-point GHOST alignment supplies `target [1,3,256,256]` with the same pixel scaling. Converted `source [1,512]` conditions the generator. The app requests only output `0`, checks finite values and shape, scales back to BGR, mixes identity strength and composites in the original frame. [Renderer](backend/app/engine/renderer.py), [blender](backend/app/engine/blender.py) and [quality checks](backend/app/engine/quality.py) also use the R50 cosine score for High restoration. A drop over 0.01 rejects enhancement. Recalibrate this check independently for a new encoder.
- [Device selection](backend/app/engine/device.py) uses the converter for a zero-input GPU probe. [Job service](backend/app/services/job_service.py) constructs the named swapper and reports GHOST. [Launcher](backend/local_launcher.py) requires all five IDs. Readiness, diagnostics, [Studio labels](Studio.jsx), notices and tests also need review. The [protocols](backend/app/engine/interfaces.py) help define interfaces, but a manifest edit cannot implement this migration. Keep a single worker, batch one, sequential DirectML sessions and verified CPU fallback.

| Candidate or design | What it could replace | Unresolved evidence and candidate-specific tests |
|---|---|---|
| OpenCV SFace | Encoder and potentially the restoration scorer | Earlier inventory favors Apache-2.0. The [later alternatives review](docs/MODEL_ALTERNATIVES_REPORT.md) flags training provenance. Verify exact weights, datasets, export and hosted scope. Its reported 128-D space needs a matched generator or independently validated adapter. Test alignment, similarity calibration and conditioning. |
| AdaFace | Encoder only | Local review reports research restrictions. Obtain specific rights and verify preprocessing, vector distribution and paired generation. Neither GHOST file is cleared by this change. |
| SimSwap or InsightFace inswapper_128 | Alternative swap engine | Local evidence flags academic or research limits. Confirm the exact model, encoder, data, auxiliary weights, ONNX and hosted rights. Test crop resolution, identity fidelity, expression and GPU memory. No complete cleared pair identified. |
| GHOST 2.0 or other swap leads such as BlendFace and FaceDancer | Generator or larger pipeline | Unresolved checkpoints, third-party dependencies and datasets. Verify each dependency and permitted deployment. Heavy non-ONNX components pose a 4 GiB risk. Require export parity, pose, throughput and memory measurements. |
| Matched clean-room encoder and generator | All three roles, with no separate adapter | Control every input, teacher, loss network, data grant, withdrawal policy and export. Prove the absence of restricted dependencies. Test paired identity conditioning, CPU and DirectML, independent scoring and the complete workflow. |
| Existing [geometric experiment](docs/GEOMETRIC_COMPOSITING_FEASIBILITY.md) | Avoids the three neural files in a separate benchmark | Retain as research. Relighting, unseen surfaces, mouth geometry and pose are inadequate for equivalent functionality. Its public eligibility remains false. |

**Cost and feasibility.** The [clean-room plan](docs/CLEAN_ROOM_MODEL_DEVELOPMENT.md) sketches a MobileFaceNet or ResNet-34 encoder and a directly conditioned 256 px generator. It assumes 50,000–150,000 synthetic identities and 300–500 hours of specifically authorized adult material. Earlier alternatives research gives different scales and architecture variants. Neither is a validated minimum. The plan’s four stages total an estimated 1,800–3,400 A100-hours, USD 3,600–9,700 in compute and roughly 6–8 months, plus USD 5,000–25,000 for capture if commissioned. Data clearance, storage, engineering, independent assessment and maintenance still require staffing. No funding, donated compute, schedule, performance or weight license is assured. The laptop is an inference target. No training or data collection is proposed under the current budget.

**Before any future switch.** Require an unbroken evidence chain for every model, including embedded dependencies and permission for its precise use. With separate approval, compare against the frozen baseline at identical timestamps using approved synthetic fixtures. Measure cold and warm latency, peak VRAM, fallback, release, frame skips and audiovisual timing. Check likeness independently, flicker, seams, lip motion, blinks, occlusions and unselected faces. Test cancellation, grant withdrawal, isolation, storage cleanup, export and both disclosures. [Pixel and landmark metrics](backend/app/engine/quality_metrics.py) cannot establish human likeness. G07 remains deferred and separately requires the approved 14-scenario evaluation. No personal footage requested.

### Verification and handover

| Fresh offline check | Result |
|---|---|
| `git rev-parse --show-toplevel`, `git status --short --branch`, relevant `git diff` and local `git show HEAD:backend/models/manifest.json` | Confirmed `C:\Users\ravik\Morphix AI` on `main`. Preserved existing edits and untracked work. Git reported two unavailable optional skill paths. All requested evidence documents were present. |
| Backend venv, `load_manifest`, `verify_model`, independent `hashlib.file_digest` SHA-256, read-only ONNX metadata and `ModelRegistry.check_pipeline_compatibility` | 5/5 matched, 714,276,168 bytes. DirectML and CPU declarations passed individually. Omitting the converter failed compatibility as expected. `public_release_eligibility()` rejected the same three files. |
| `load_release_gate_registry`, `summarize_release_gates` and `render_checklist_markdown` | Validated all 14 gates. Rendered checklist matches disk. `EXTERNAL_GATES_PENDING`, **8 passed, 1 partial (G12), 5 blocked (G02, G07, G11, G13, G14), 0 unverified**. Both owner readiness and public permission are false. |
| `npm.cmd ls --offline --depth=0` and `npm.cmd run build -- --outDir <fresh temporary folder>` | Both succeeded. npm listed `@emnapi/runtime`, `@img/sharp-wasm32` and `tslib` as extraneous. No dependency cleanup. Vite built 2,234 modules in 1.73 s. Its external output warning was expected. Live `dist/` stayed in place. |
| Backend `ruff.exe check --no-cache app tests media_backup.py distributed_backup.py container_scan.py`, `python -m pip check`, `python -m pytest -q -p no:cacheprovider --tb=line` | Ruff and dependencies passed. **221 passed in 214.95 s** using isolated temporary storage and approved fixtures. CycloneDX inventory counts remained 144 and 353. |
| Windows loopback requests, `Get-NetTCPConnection` and `wsl.exe --list --running --quiet` | Reused the same launcher. [Studio](http://127.0.0.1:5174/#studio) and [health](http://127.0.0.1:8000/api/v1/health) returned 200. Local profile, database OK, public AI false, public eligibility false. Local settings select SQLite, local storage and inline processing. Capabilities reported RTX 2050, 4,096 MiB, ONNX Runtime 1.24.4 and verified DirectML. Both ports bound only to 127.0.0.1. No running WSL distro or staging listeners. |

The recomputed G01–G13 evidence digest is `8ab5868058476ea5a380dc29c6c0faace22122b15a071bfa31d932b9b692f6c1`. It matches section 73 because the covered registry evidence is unchanged. [Public processing](backend/app/services/abuse_service.py) still requires all gates, bound Ed25519 authorization, verified deployment and eligible models. The older provenance guide’s HMAC reference does not describe the current public guard. Historical diagnostic labels in [clearance status](docs/MODEL_CLEARANCE_STATUS.md) also differ from the current manifest without changing any decision.

**Skipped deliberately.** The Local wrapper’s free-port preflight conflicts with the healthy launcher. The separate Edge restart journey also owns these ports. Neither was repeated. Section 73’s 6/6 wrapper and browser pass are prior evidence. No new GPU endurance or replacement benchmarks, staging, recovery drills, live audits or web requests to external sites. The historical 1,956 MiB peak comes from [existing benchmarks](docs/EXTENDED_VIDEO_BENCHMARKS.md).

**Changes and rollback.** Only `FINAL_REPORT.md` changed in the project. No application, model, manifest, gate, permission, inquiry, service configuration or staging volume changes. Spending ₹0. No external communication, remote Git, submissions, downloads, training, terms accepted, owner signatures or deployment. A private pre-edit copy is in `%LOCALAPPDATA%\Temp\morphix-p39-a20b2708ec334e71ad5bfb0842574b5a\FINAL_REPORT.before-3.9.md` while retained. To roll back, compare with that copy and reverse just section 74 and the header update. Preserve later edits. No runtime rollback is needed.

### Continuation prompts after an owner choice

**A · Current pipeline**

> Continue in C:\Users\ravik\Morphix AI. Read AGENTS.md and FINAL_REPORT.md sections 73–74. The owner chose a private review of the current pipeline. Check any newly supplied evidence against all three exact files, authority, conversion chain, upstream conditions, fees, term and revocation. Prepare proposed questions privately for each missing link. Keep drafts unsent, hashes private, Studio running locally, public AI false and G02 blocked pending complete proof. Preserve local changes, consent and disclosure. Spend ₹0. No outreach, downloads, accepted terms, model changes, signatures, remote Git or deployment. Revalidate offline and report the next decision.

**B · Independent replacements**

> Continue in C:\Users\ravik\Morphix AI. Read AGENTS.md and FINAL_REPORT.md sections 73–74. The owner chose an offline replacement feasibility review. Screen documented candidates against all three roles, provenance and hosted rights, paired embeddings, restoration scoring, GPU probe, 4 GiB DirectML and CPU fallback. Compare a matched existing pair with the clean-room plan. Keep current models and service unchanged, preserve local edits and safeguards, leave G07 deferred, public AI false and G02 blocked. Spend ₹0. No downloads, training, footage requests, outreach, agreements, remote Git, signatures or deployment. Report gaps and seek separate approval before changes.

**Owner decision pending.** Choose A for lower engineering risk or B for greater independence from unresolved permissions. Choosing a direction grants no authority to transmit an inquiry, change a model or launch.

---

## 75. Phase 3.10 · Local Studio Improvements

**Completed:** `2026-12-22` · **Spend:** `₹0 / $0` · **Public AI:** `false` · **Public Release Eligibility:** `false` · **Licensing Options A & B:** Both explicitly open and undecided (both inquiry drafts remain unsent).

### User-visible Studio improvements

1. **Video-first layout & mobile/landscape safety (`Studio.jsx`, `Player.jsx`, `editor.css`):**
   - Replaced the fixed site header in Studio on narrow viewports (`≤970px`) and short landscape phones (`≤500px` height) with a static safe-area-aware top header (`padding-top: max(6px, env(safe-area-inset-top))`), eliminating the fixed-header overlap over timeline/trim controls caught in portrait mobile inspection and freeing vertical viewport height on `844×390` landscape phones.
   - Added desktop `scroll-padding-top: 64px` and widened project-name input sizing (`min-width: 145px` at `≤970px`, `120px` at `≤520px`) so the project title remains readable without truncation at 200% browser zoom (`720×450`) and on narrow phones.
   - Preserved near-black cinema surfaces, dark violet/cyan accent hierarchy, `object-fit: contain` full aspect ratio for portrait/square/landscape clips, compact top bar (project name, local DirectML/CPU status pill, semantic save-state indicator, undo/redo, processing center, save draft, export), compact right-hand `Media` / `Settings` inspector with collapsed `Fine adjustments`, and helpful empty import stage showing local formats and limits without preselecting any face or auto-granting consent.
2. **Comparison & timeline precision (`Player.jsx`, `editor.css`):**
   - Added crisp, non-interactive `ORIGINAL` and `RESULT` corner badges in `Slider` and `Side by side` comparison modes positioned clear of both the center subject and the mandatory `AI-generated` disclosure badge in the review bar.
   - Added explicit accessible labeling (`role="group" aria-label="Comparison view"`) and disabled-reason tooltips (`"Generate a preview to compare"`) on comparison mode buttons and `Toggle A/B`.
   - Fixed accidental boxy borders inherited from global `input` styles on `.trim-rail .handle` range inputs and added a centered hairline trim track (`::before`), styled hover/focus states on trim brackets and the preview divider handle, and framed the `Source PTS` / frame-step status indicator as a subtle pill chip.
   - Maintained unified transport (play/pause, elapsed/duration, seek, source-PTS frame stepping, keyboard/mouse/touch trim start/end, reset, selected duration), single audio stream, nonzero trim offset sync (`max playing drift 0.0424 s`, `paused drift 0.0000 s`), and view-switch state preservation.
3. **Trustworthy progress, validation & micro-animations (`Studio.jsx`, `editor.css`, `main.jsx`, `src/drafts.js`):**
   - Fixed portrait validation displaying `"Valid portrait · 0% quality"` when a numeric quality score is absent or zero (now displays `"Valid portrait"` unless `quality.score > 0`).
   - Added `running: "Processing frames"` and a `formatStage()` fallback to `STAGE_LABELS` so raw lowercase API states (e.g. `running`) render cleanly while preserving real stage messages, stale/waiting telemetry, cancellation-requested vs confirmed states, duplicate-submission prevention, and safe retry.
   - Added semantic status dot indicators on `.save-indicator` (`saved`, `saving`, `unsaved`, `error`, `idle`) without changing accessible text (`Saved locally`, `Unsaved changes`, `Saving…`, `Save failed`), styled `<progress>` tracks with violet-to-cyan gradient fills, refined ghost-danger hover styling on `Remove`, and scoped short compositor-only hover/enter transitions (`120–160 ms`) strictly outside `@media (prefers-reduced-motion: reduce)` and `body.reduced` (verified `0` active animations under reduced motion).

### Files changed in Phase 3.10

- [`Studio.jsx`](Studio.jsx) — Stage label humanization (`STAGE_LABELS.running`, `formatStage`), semantic `data-save-state` indicator attribute, fixed zero/missing portrait quality label, plus Phase 3.10 Studio workflow, estimator, duplicate-submission, stale-telemetry, revocation, and focus management improvements.
- [`Player.jsx`](Player.jsx) — Non-interactive `ORIGINAL` / `RESULT` comparison source tags, `Comparison view` accessible group, disabled comparison tooltips, `clock-pill` badge, plus Phase 3.10 unified transport, draggable/keyboard preview divider, nonzero trim sync, and `Toggle A/B` controls.
- [`editor.css`](editor.css) — Static safe-area mobile/landscape Studio header fix, 200%-zoom project name sizing, clean trim rail without accidental input border, comparison source badges, progress bar styling, save-state status dots, restrained reduced-motion-safe micro-transitions, and responsive layout rules.
- Preserved accompanying Phase 3.10 workspace updates in [`main.jsx`](main.jsx), [`src/drafts.js`](src/drafts.js), and [`backend/verify_studio310.py`](backend/verify_studio310.py), plus this update to [`FINAL_REPORT.md`](FINAL_REPORT.md). No backend application code, AI model weights, manifests, release gate files, licensing inquiry drafts, or staging volumes were modified.

### Fresh verification commands & results (`2026-12-22`)

| Check | Command | Fresh result |
|---|---|---|
| Baseline ("before") capture on read-only live `dist/` | `C:\Python314\python.exe backend\verify_studio310.py dist "%LOCALAPPDATA%\Temp\morphix-p310-evidence\before" --baseline` | **PASS** — `empty []`, `editing []`, `processing []`, `completed []` (8 before screenshots at `360×800` and `1440×900`) |
| Offline Vite production build to fresh temporary `--outDir` | `npm_config_offline=true npm.cmd run build -- --outDir "%LOCALAPPDATA%\Temp\morphix-p310-final-build" --emptyOutDir` | **PASS** — built in **888 ms**, **0 warnings**, **0 errors**; live `dist/` untouched |
| Full offline Edge Studio regression (`after` build) | `C:\Python314\python.exe backend\verify_studio310.py "%LOCALAPPDATA%\Temp\morphix-p310-final-build" "%LOCALAPPDATA%\Temp\morphix-p310-evidence\after"` | **PASS** — `empty []`, `editing []`, `processing []`, `completed []`; `max playing drift 0.04242 s`, `paused drift 0`; `PASS recovery, permissions, deletion, workspace isolation`; **0 console/page/network errors**; 23 after screenshots visually inspected |
| Backend linter | `backend\.venv\Scripts\ruff.exe check --no-cache app tests media_backup.py distributed_backup.py container_scan.py` | **PASS** — `All checks passed!` (0 errors) |
| Python dependency consistency | `backend\.venv\Scripts\python.exe -m pip check` | **PASS** — `No broken requirements found.` |
| Full backend test suite | `backend\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider` | **PASS** — **221 passed in 123.79 s** |
| SBOM inventory validation | Offline JSON component count check on `docs/SBOM.json` and `docs/STAGING_SBOM.json` | **PASS** — `SBOM=144`, `STAGING_SBOM=353` |
| Release gate validator & canonical digest | `load_release_gate_registry()` + `summarize_release_gates()` | **PASS** — `EXTERNAL_GATES_PENDING`, **`PASSED=8`, `PARTIAL=1` (`G12`), `BLOCKED=5` (`G02`, `G07`, `G11`, `G13`, `G14`), `NOT VERIFIED=0`**, `public_release_permitted=false`, `evidence_snapshot_sha256=8ab5868058476ea5a380dc29c6c0faace22122b15a071bfa31d932b9b692f6c1` |
| Live host loopback & port audit | Read-only socket check (`5174`, `8000`, `8443`, `5432`, `6379`, `9000`) + `GET http://127.0.0.1:5174/` + `GET http://127.0.0.1:8000/api/v1/health` | **PASS** — `5174` HTTP 200, `8000` health `ok` (`deployment_profile=local`, `public_ai_enabled=false`, `public_release_eligible=false`, `ai_available=true`, `DmlExecutionProvider`); staging ports `8443`, `5432`, `6379`, `9000` all free |

### Test coverage by viewport & scenario

| Category | Verified scope (`verify_studio310.py` + visual screenshot review) | Outcome |
|---|---|---|
| Layout & viewports | `360×800`, `390×844`, `768×1024`, landscape phone `844×390`, desktop `1440×900` across `empty`, `editing`, `processing`, `completed` states; `720×450` (200% zoom equivalent); long filename (`164`-char `.mp4`); portrait (`270×480`) and landscape (`480×270`) clips (`object-fit: contain`); reduced-motion (`0` active animations); `Escape` focus return on Playback options popover & Processing dialog | **PASS** (0 horizontal overflow, 0 clipped actions, 0 sticky header overlap) |
| Editing & sync | Invalid file rejection (`bad.txt`), synthetic sample load (no auto-consent, no preselected face), analysis, face selection, trim boundary clamping (`Home`/`End`/`PageUp`/`PageDown`), Undo/Redo, source-PTS next-frame step (`1/24 s`), nonzero trim (`1–5 s`) comparison in `Slider`, `Side by side`, `Generated`, `Original`, keyboard & mouse drag on `Preview divider`, keyboard `Toggle A/B` while playing, single audible audio stream, `max playing drift 0.0424 s`, `paused drift 0` | **PASS** |
| Job lifecycle & recovery | Rapid double-click deduplication (`state["posts"] == 1` before cancel/retry), stale telemetry waiting message, page refresh during processing with consent cleared and trim restored, missing frame telemetry (`Waiting for frame data`), offline 503 → `Reconnect generation`, cancel requested vs confirmed (`Generation cancelled`), failure → `Retry generation`, export submit/cancel/retry/preview/download/delete, draft restoration after reload | **PASS** |
| Privacy & isolation | Consent withdrawal (`Withdraw snapshot permission`) clearing preview and download controls; `403`, `404`, and `410` preview access expiry clearing stale output; IndexedDB scan confirming zero `Blob`, `blob:`, `data:`, `token`, `embedding`, or `csrf` entries; cross-workspace isolation on fresh storage key | **PASS** |

### Private evidence & tested preview build locations (outside Git)

- **Before screenshots (8 PNGs from read-only live `dist/`):** `%LOCALAPPDATA%\Temp\morphix-p310-evidence\before\`
- **After screenshots (23 PNGs from tested Phase 3.10 build):** `%LOCALAPPDATA%\Temp\morphix-p310-evidence\after\`
- **Tested Phase 3.10 preview build (`--outDir`):** `%LOCALAPPDATA%\Temp\morphix-p310-final-build\`
- **Pre-edit rollback backup:** `%LOCALAPPDATA%\Temp\morphix-p310-rollback\`

### Failures & skipped checks

- **Failures:** None in any executed check.
- **Deliberately skipped checks:**
  - `verify-release.ps1 -Mode Local` was skipped because `check-system.ps1` requires ports `5174` and `8000` to be free and its `vite_production_build` step overwrites live `dist/`, which is actively served by the healthy local launcher (`PID 27884` / `27168`). Every offline component check (`ruff`, `pip check`, `pytest`, offline Vite build to temp `--outDir`, SBOM validation, and `release_gates`) was executed directly instead.
  - `backend/verify_phase28.py` and `backend/verify_e2e_phase30.py` were not invoked because both launch/stop `start-morphix.ps1` on occupied ports `5174`/`8000` and execute live GPU inference against the single RTX 2050 worker. Instead, Phase 3.10 Studio flows were verified deterministically offline via `backend/verify_studio310.py` with synthetic ffmpeg fixtures and full network interception. Live end-to-end RTX 2050 generation through the updated Studio bundle remains to be run once the owner activates the new `dist/` build.
  - Staging containers, live `pip-audit`/`npm audit`, Trivy scans, external outreach, and real-world footage (`G07`) remain untouched/deferred under zero-spend local-only scope.

### Local URL, served build & owner-controlled activation steps

- **Running local Studio URL:** `http://127.0.0.1:5174/#studio` (API: `http://127.0.0.1:8000/api/v1/health`, launcher processes `PID 27884` / `27168`, loopback-only).
- **Currently served build:** `C:\Users\ravik\Morphix AI\dist` (prior Phase 3.9 build dated `2026-12-22 14:09:40` — untouched so no active work or running launcher was disrupted).
- **Tested Phase 3.10 build:** `%LOCALAPPDATA%\Temp\morphix-p310-final-build` (contains all Phase 3.10 improvements verified above).
- **Safe owner-controlled activation (run only after any active local Studio jobs finish):**
  ```powershell
  cd "C:\Users\ravik\Morphix AI"
  .\stop-morphix.ps1
  $env:npm_config_offline = "true"
  npm.cmd run build
  .\start-morphix.ps1
  ```
- **Rollback instructions:** Restore the pre-Phase-3.10-edit copies of `Studio.jsx`, `Player.jsx`, `editor.css`, `main.jsx`, `src/drafts.js`, `backend/verify_studio310.py`, and `FINAL_REPORT.md` from `%LOCALAPPDATA%\Temp\morphix-p310-rollback\` (or inspect `git diff` against `HEAD`) and rebuild `dist/` after stopping the launcher if you had already activated the new build. If you have not activated the new build yet, the running Studio already serves the prior `dist/` build with no runtime rollback needed.

### Next continuation prompt

> Continue in `C:\Users\ravik\Morphix AI`. Read `AGENTS.md` and `FINAL_REPORT.md` sections 73–75. Keep `MORPHIX_PUBLIC_AI_ENABLED=false`, public release eligibility false, `G02` blocked, `G07` deferred, staging stopped, spending ₹0, and both licensing options (A and B) open with both inquiries unsent unless the owner explicitly provides a decision or activation approval. If the owner confirms no local Studio jobs are active and approves rebuilding live `dist/`, safely run `stop-morphix.ps1`, offline `npm.cmd run build`, and `start-morphix.ps1`, then execute one fresh live RTX 2050 local end-to-end verification (`verify_phase28.py` / live DirectML generation & export timing check) against the activated Phase 3.10 Studio build and record the measured results in `FINAL_REPORT.md`. Otherwise, proceed only with owner-requested local Studio polish or licensing-option research without touching live `dist/` or running a second GPU worker.

---

## 76. Phase 3.11 · Live Studio Activation & RTX 2050 Verification

**Completed:** `2026-12-22` · **Spend:** `₹0 / $0` · **Public AI:** `false` · **Public Release Eligibility:** `false` · **Licensing Options A & B:** Both explicitly open and undecided (both inquiry drafts remain unsent) · **External Actions:** None (`0` external requests, `0` remote Git operations, `0` downloads/installs/signatures/deployments).

### Authorization, build identities, changes & rollback

- **Activation authorization:** Pre-activation inspection (Sections 1–2) and all safe offline regressions (Section 5) completed first without disturbing the running local Studio (`PID 27884`). The owner was then asked verbatim whether all edits were saved and jobs finished and whether a brief local Studio restart, rebuilding served files, and running one synthetic RTX 2050 generation and export test were approved. The owner replied **`yes`** (`2026-12-22 15:56 IST`), after which port ownership (`127.0.0.1:5174` / `8000` -> `PID 27884`, matching `launcher.json`) and SQLite idle state (`active_jobs=0`) were rechecked immediately before stopping the launcher.
- **Before vs. after live build identities (`dist/`):**

| Artifact | Before (live Phase 3.9 `dist/`, 24 files, `4,655,415 B`) | After (activated Phase 3.10/3.11 `dist/`, 26 files) |
|---|---|---|
| `index.html` | `858 B` · `sha256:973c480b2ebccbb895767b27c1e175eb8848e29832214dc8d5c6896e3d00fb72` | `858 B` · `sha256:8823a6254af1ac881ba2a34a4d3e9e1dea8debda1b46ab1be5362b9d194bde1d` |
| Main JS chunk | `assets/index-C7dQJws1.js` (`240,343 B`, `sha256:a981e124...`) | `assets/index-Ckydq0zC.js` (`244,342 B`, `sha256:206f552f...`) |
| Main CSS bundle | `assets/index-tnjrasTG.css` (`25,890 B`, `sha256:de0b2edf...`) | `assets/index-BgmH-LhW.css` (`42,467 B`, `sha256:405118fc...`) |
| Studio chunk | `assets/Studio-B8EtDStD.js` (`63,848 B`, `sha256:abadb16e...`) | `assets/Studio-cthQxRGO.js` (`71,960 B`, `sha256:df6795b1...`) |
| UI markers in live uncached Edge DOM | `Comparison view=0`, `source-original/result=false`, `Processing frames=false`, `data-save-state=0`, `clock-pill=0` | `Comparison view=1`, `source-original/result=true`, `Processing frames=true`, `data-save-state='idle'`, `clock-pill=1` |

- **Workspace changes:** Rebuilt ignored `dist/` offline (`npm.cmd run build` with `npm_config_offline=true`; exact 26/26 bit-for-bit SHA-256 parity with the isolated candidate build) and updated only root [`FINAL_REPORT.md`](FINAL_REPORT.md). Zero changes to application source (`Studio.jsx`, `Player.jsx`, `editor.css`, `main.jsx`, `src/`, `backend/`), AI model weights, manifests, release gate registry/checklist, licensing inquiry drafts, real user SQLite storage, or stopped staging volumes.
- **Private rollback artifacts & procedure (outside Git):**
  - Complete SHA-256-verified backup of prior `dist/` (`24` files, `4,655,415 B`): `%LOCALAPPDATA%\Temp\morphix-p311-20261222-154317\dist-rollback\` with inventory manifest `dist-rollback-manifest.json` (`157.06 GiB` free verified before backup).
  - Pre-edit copy of `FINAL_REPORT.md`: `%LOCALAPPDATA%\Temp\morphix-p311-20261222-154317\FINAL_REPORT.before-3.11.md`.
  - To roll back the served bundle only: drain the idle launcher with `.\stop-morphix.ps1`, restore `dist/` from `dist-rollback\` (verifying hashes against `dist-rollback-manifest.json`), and note that `local_launcher.py start` runs `npm.cmd run build --offline` on startup — so permanently reverting the UI requires reverting Phase 3.10 source edits before starting `local_launcher.py`.

### Tools, MCP servers, plugins & skills audit

| Category | Item | Status | Purpose & outcome |
|---|---|---|---|
| Built-in agent tools | `read_file`, `write_file`, `edit_file`, `run_command`, `update_steps`, `update_focus` | **Used** | Read handover/scripts/code, inspected desktop/mobile PNG screenshots, ran offline PowerShell/Python/Node/Playwright checks, updated `FINAL_REPORT.md`. |
| Local runtimes & CLI | `backend\.venv\Scripts\python.exe` (`3.11.9`), `ruff.exe`, `pip`, `pytest`, `onnxruntime 1.24.4` (`DmlExecutionProvider`), `PyAV`/`libavcodec 62.28.103`, `OpenCV`, `psutil` | **Used** | Preflight, lint, dependency check, 221-test suite, release gate & SBOM validation, PyAV stream/PTS/audio correlation, `app.engine.export.validate` disclosure check, SQLite inspection. |
| Local browser & media | `C:\Python314\python.exe` (`3.14.3`) + Playwright + headless Microsoft Edge (ephemeral isolated context, `service_workers="block"`), Node `v24.14.0`, `npm 11.19.0`, Vite `8.4.2`, `@ffmpeg-installer/ffmpeg` | **Used** | Uncached before/after live hash & DOM checks, simulated candidate verification (`verify_studio310.py`), live RTX 2050 E2E journey, desktop/mobile screenshot capture. |
| Local GPU & host telemetry | `nvidia-smi` (RTX 2050, driver `610.91`), `Get-NetTCPConnection`, `Get-CimInstance`, local `git`, read-only `wsl.exe` / `docker ps` / `docker volume ls` | **Used** | Verified GPU idle state before/after (`0 MiB` -> `39 MiB` / `0%` util), port ownership, Git cleanliness, and zero running staging containers with all 7 Morphix volumes intact. |
| Unavailable local tools | `ffprobe` on PATH; `backend/verify_e2e_phase30.py` | **Unavailable** | `ffprobe` is not on PATH; replaced with PyAV (`av.open`) and `app.engine.export.validate`. `verify_e2e_phase30.py` does not exist in the repository; used `verify_studio310.py` (simulated) and a private scratch live harness against `start-morphix.ps1` / `stop-morphix.ps1`. |
| Local MCP servers | `chrome-devtools-mcp`, `sequential-thinking` | **Available / Skipped** | `chrome-devtools-mcp` was deliberately skipped after confirming `127.0.0.1:9222` is occupied by an active host process (`PID 22356`), preserving strict isolation from the user's browser profile; ephemeral Playwright Edge was used instead. |
| External MCP servers & plugins | Cloud/SaaS/domain MCPs & plugins (`vercel`, `supabase`, `firebase`, `figma`, `canva`, `tavily`, `parallel-search`, `sinch`, `clerk`, `miro`, `mobbin`, `framer`, `mongodb`, `braintrust`, `sitepeel`, `spacefast`, `stitch`, `subframe`, `tripo-3d`, `wixel`, `whywontai`, `mint`, `cad`, `endor-labs`, `google-health`, `google-home`, `scientific-literature`, `structural-biology`, etc.) | **Available / Skipped** | Deliberately skipped under strict offline, private, local-only `₹0` scope; no external services contacted or accounts authorized. |
| Local rules & skills | Root `AGENTS.md` (applied); workspace/plugin skills (`design-taste-frontend`, `taste-copywriting`, `systematic-debugging`, `verification-before-completion`) | **Available / Rules followed** | Followed all `AGENTS.md` safeguards; no UI redesign or source edits were required. |

### Separated verification results (`2026-12-22`)

#### A. Offline regressions & release gate recomputation

| Check | Command / scope | Result |
|---|---|---|
| Git & workspace status | `git rev-parse --show-toplevel`, `git status --short --branch` | **PASS** — `C:\Users\ravik\Morphix AI`, `main`, preserved all uncommitted work (same 2 benign warnings on missing `.claude/skills/*` paths). |
| Preflight (ports free) | `.\check-system.ps1` (`MORPHIX_PUBLIC_AI_ENABLED=false`, `npm_config_offline=true`, `PIP_NO_INDEX=1`) | **PASS** — Python `3.11.9`, 5/5 model checksums verified, dependencies verified, ports available. |
| Backend linter | `ruff.exe check --no-cache app tests media_backup.py distributed_backup.py container_scan.py` | **PASS** — `All checks passed!` (`0` errors). |
| Python & Node dependencies | `python -m pip check`; `requirements.txt` specifier check; `npm.cmd ls --offline --depth=0` | **PASS** — `0` broken pip requirements, `0` version mismatches, `npm ls` exit `0` (same 3 extraneous optional packages: `@emnapi/runtime`, `@img/sharp-wasm32`, `tslib`). |
| Full backend test suite | `backend\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider` | **PASS** — **221 passed in 146.53 s** (`0` failures). |
| SBOM & model inventory | `docs/SBOM.json`, `docs/STAGING_SBOM.json`, `model_inventory()`, `public_release_eligibility()` | **PASS** — CycloneDX `144` local / `353` staging components; 5/5 local models verified; 3 restricted models remain blocked for public release (`eligible=false`). |
| 14-gate release validator | `load_release_gate_registry()`, `validate_release_gate_registry()`, `summarize_release_gates()`, checklist parity | **PASS** — `0` validation errors, `docs/RELEASE_CHECKLIST.md` matches renderer, **`EXTERNAL_GATES_PENDING`**, **`PASSED=8`, `PARTIAL=1` (`G12`), `BLOCKED=5` (`G02`, `G07`, `G11`, `G13`, `G14`), `NOT VERIFIED=0`**, `ready_for_owner_authorization=false`, `public_release_permitted=false`, canonical G01–G13 digest **`8ab5868058476ea5a380dc29c6c0faace22122b15a071bfa31d932b9b692f6c1`** (identical to Phase 3.10). |

#### B. Isolated simulated preview (`verify_studio310.py` — intercepted API responses)

- **Candidate offline build:** `npm.cmd run build -- --outDir %LOCALAPPDATA%\Temp\morphix-p311-20261222-154317\candidate-build --emptyOutDir` — **PASS** (`1.58 s`, `2,234` modules, `0` warnings, `26` files).
- **Simulated Edge regression:** `C:\Python314\python.exe backend\verify_studio310.py <candidate-build> <studio310-evidence>` — **PASS** (`0` console/page/network/overflow errors across `360×800`, `390×844`, `768×1024`, `844×390`, `1440×900`, and `720×450` 200%-zoom equivalent; reduced-motion `0` animations; nonzero trim `1–5 s` simulated sync **`max playing drift 71.32 ms`** `< 85 ms`, **`paused drift 0.00 ms`**, single audible track; keyboard comparison, recovery, withdrawal, 403/404/410 stale access expiry, IndexedDB privacy scan, and workspace isolation verified; desktop and mobile screenshots visually inspected). **Label: SIMULATED** (uses intercepted API responses).

#### C. Live RTX 2050 DirectML inference & export (real API, real GPU worker, rebuilt `dist/`, disposable storage)

Executed once against the rebuilt `dist/` served by `start-morphix.ps1 -NoBrowser` with disposable `MORPHIX_STORAGE` (`%LOCALAPPDATA%\Temp\morphix-p311-20261222-154317\live-verify\ui-data`, zero network interception, real bundled synthetic `public/original.mp4` [`768×768`, `6.00 s`, `24 fps`, H.264 + AAC 44.1 kHz mono] + `public/result.webp`, single selected face `track-1`, nonzero trim **`1.00–5.00 s`** [`96` frames]):

| Verification area | Live measured evidence & verdict |
|---|---|
| **Interface** | **PASS** — Every asset served from `http://127.0.0.1:5174/` matched rebuilt `dist/` (`Studio-cthQxRGO.js`, `index-BgmH-LhW.css`, `Cache-Control: no-store`). `Comparison view` group, `clock-pill`, `data-save-state`, `ORIGINAL`/`RESULT` tags, and `AI-generated` badge verified. Consent defaulted unchecked (`Analyze video` disabled), `0` faces preselected after YuNet+MediaPipe detection (`48/48` frames, `4.79 s`, `10.02 fps`, `OpenCV CPU` + `MediaPipe CPU`), portrait validated (`Valid portrait · 97% quality`, `635×840 px`, `478` landmarks, yaw `-2°`), explicit consent & dialog confirmed. Zero horizontal overflow and zero hidden actions on desktop (`1440×900`) and phones (`390×844`, `360×800`); screenshots visually inspected. |
| **Generation (RTX 2050 DirectML)** | **PASS (LIVE GPU VERIFIED)** — Job `aa2e19bb-ea00-4ead-9696-f4951f5a67ab` traversed real states (`queued` -> `validating` -> `loading_model` -> `preparing_reference` -> `decoding` -> `replacing_faces` -> `rendering` -> `validating_output` -> `completed`). Completed **`96/96` frames replaced (`0` skipped, `0` uncertain)** on `active_device="dml"`, `execution_provider="DmlExecutionProvider"` (`session.disable_fallback()` enabled, `fallback_reason=null`). **Job-tied hardware VRAM proof:** engine benchmark recorded **`peak_gpu_used_mib = 1,957 MiB`** during this exact job (vs `0 MiB` idle baseline). Cold model load `4,514.35 ms`, reference extract `252.20 ms`, total cold wall `15,352.31 ms` (`6.25 fps`), active render window `9,530.67 ms` (**`11.13 fps`**, `swap_ms=55.66 ms/frame`, `detect_ms=50.25 ms/frame`, `blend_ms=12.26 ms/frame`, `encode_ms=14.62 ms/frame`), `peak_rss=1,178.2 MiB`, `master.mp4` `635,020 B` (`max source[1..5s]-vs-master PTS error = 0.000000000 s`). |
| **Comparison (nonzero trim `1.0 s`)** | **PASS (with numeric logging limitation noted below)** — Live assertions against real `original.mp4` and generated `master.mp4` at trim offset `1.0 s` passed: `paused_before < 5 ms`, `paused_after < 5 ms`, `max_playing_drift < 85 ms` across 8 samples, single audible track (`!a.muted && b.muted`), `Slider`/`Side by side`/`Generated`/`Original` playhead stability at `2.0 s` (`< 15 ms`), `AI-generated` badge visible on non-Original views, `Preview divider` keyboard step (`50 -> 51`), and `Toggle A/B` continuity during playback. *Limitation:* the harness's raw float `max_playing_drift_ms` and external `nvidia-smi` time-series were not flushed to JSON because the test script hit a header-name typo (`X-Morphix-Workspace` vs `X-Workspace-Key`) on its final post-withdrawal `fetch` call; no duplicate GPU run was triggered. |
| **Export & disclosure validation** | **PASS** — Export `d019816e-41ad-432e-a2df-c801abba0163` (`720p`, `High`, `preserve_audio=true`, `passthrough=false`) completed in **`1.531 s`** (`encode_s=0.992 s`, `validate_s=0.489 s`), previewed in-browser (`720×720`), and downloaded locally (`472,079 B`). Independent PyAV + `app.engine.export.validate(master.mp4, export.mp4, meta)` confirmed: H.264 `720×720`, `96/96` frames, **`4.000000 s` actual vs `4.000000 s` expected**, **`max_pts_error = 0.0`**, AAC `44100 Hz` mono (`177,152` samples), MP4 metadata `comment="AI-generated content (Morphix AI)"`, visible burned-in AI disclosure badge verified on **all `96/96` frames**, and shifted audio correlation against `original.mp4[1..5s]` = `0.99979 / 0`, `0.99999 / 0`, `0.99999 / 0` (Pearson / lag samples). |
| **Withdrawal & cleanup** | **PASS** — Clicking `Withdraw snapshot permission` sent `PATCH /api/v1/projects/e41a4cff-...` (`HTTP 200`), immediately cleared UI preview and `.generated-pane`, and nulled `generation_grants.grant_id` in SQLite. Post-withdrawal access verification against the disposable DB via FastAPI `TestClient` on `127.0.0.1:8000` confirmed `HTTP 403` (`"Permission changed. Review assignments and generate again."`) on preview `access_only`, preview download, and export download, and export history state `unavailable`. Disposable launcher stopped cleanly via `stop-morphix.ps1`, disposable `ui-data` deleted, zero orphan workers/listeners remained, and real user SQLite storage confirmed intact (`25` projects, `26` media, `27` generation jobs, `20` exports, `0` active jobs). |

#### D. Final served build & live Studio health

- **Running local Studio URL:** [http://127.0.0.1:5174/#studio](http://127.0.0.1:5174/#studio)
- **Local API health:** [http://127.0.0.1:8000/api/v1/health](http://127.0.0.1:8000/api/v1/health) — HTTP `200`, `status="ok"`, `version="1.0.0"`, `edition="Local Research Preview"`, `deployment_profile="local"`, `database="ok"`, `public_ai_enabled=false`, `public_release_eligible=false`, `active_device="dml"`, `active_execution_provider="DmlExecutionProvider"`, `ai_available=true`, `public_blocked_models=["ghost_1_256","arcface_converter_ghost","arcface_w600k_r50"]`.
- **Port ownership & worker state:** Both `127.0.0.1:5174` and `127.0.0.1:8000` are owned exclusively by the normal Morphix launcher (`PID 15368`, matching `%LOCALAPPDATA%\MorphixAI\storage\launcher.json`), single FIFO worker, `active_jobs=0`, RTX 2050 idle (`0 MiB` used / `3,962 MiB` free, `0%` utilization, `43°C`). Staging ports (`8443`, `5432`, `6379`, `9000`) closed; zero Docker containers running; all 7 Morphix volumes intact.
- **Final served asset verification:** Fresh uncached Edge fetch of `http://127.0.0.1:5174/#studio` confirmed **`ALL SERVED ASSETS MATCH DIST: True`** and **`Final dist == candidate build bit-for-bit: True`** across all 26 files (`Studio-cthQxRGO.js`, `index-Ckydq0zC.js`, `index-BgmH-LhW.css`, `index.html`, `Cache-Control: no-store`), visually verified in `%LOCALAPPDATA%\Temp\morphix-p311-20261222-154317\live-5174-after-activation.png`.

### Failures, skips & remaining limitations

- **Test-harness failure & resolution:** The scratch live harness hit `TypeError: Failed to fetch` on its final post-withdrawal `fetch()` call because it used header `X-Morphix-Workspace` (rejected by CORS preflight `400`) instead of `X-Workspace-Key`. Because the live generation, comparison assertions, export, download, UI withdrawal, and SQLite grant revocation had already completed, no second GPU render was run; post-withdrawal HTTP `403` enforcement was verified directly against the disposable SQLite database via FastAPI `TestClient` on `127.0.0.1:8000` before deleting disposable storage. Consequently, exact floating-point live playing drift (`< 85 ms` asserted) and external `nvidia-smi` time-series were not serialized to JSON, though engine-recorded `peak_gpu_used_mib=1,957 MiB` and all per-stage timings were captured verbatim from SQLite.
- **Deliberately skipped checks:** `verify-release.ps1 -Mode Local` (conflicts with active launcher ports and rebuilds `dist/`; all offline components executed directly instead), `verify_phase28.py` (launches/stops twice and resets trim to `0`; replaced by the single nonzero-trim live RTX 2050 journey), staging stack/Trivy/live `pip-audit`/`npm audit`, external outreach, and real-world media (`G07`).
- **Remaining public-release blockers (unchanged):** 6 non-passed external/owner gates in `docs/RELEASE_GATE_REGISTRY.json`: `G02_AI_MODEL_CLEARANCE` (`BLOCKED`), `G07_REAL_WORLD_QUALITY` (`BLOCKED`, deferred), `G11_EXTERNAL_SECURITY_ASSESSMENT` (`BLOCKED`), `G12_ABUSE_AND_MODERATION_OPS` (`PARTIAL`), `G13_PUBLIC_HOSTING_AND_FUNDING` (`BLOCKED`), and `G14_OWNER_LAUNCH_AUTHORIZATION` (`BLOCKED`).
- **Pending owner decisions:** Choose licensing direction **Option A** (private evidence review / future written permissions for current files) or **Option B** (offline independent replacement feasibility review) for `G02`; both options remain open and undecided and both inquiry drafts remain unsent.

### Next Antigravity continuation prompt

```text
Continue Morphix AI “New Face. Same Motion.” v1.0.0 Local Research Preview in C:\Users\ravik\Morphix AI. Read AGENTS.md and FINAL_REPORT.md sections 67 and 73–76. Verify workspace root, local Git status, running local Studio at http://127.0.0.1:5174/#studio (expected activated Phase 3.10/3.11 bundle Studio-cthQxRGO.js / index-BgmH-LhW.css) and API health at http://127.0.0.1:8000/api/v1/health without interrupting a healthy launcher or replacing live dist/ unless the owner explicitly approves. Preserve all uncommitted work, real user SQLite projects, stopped staging volumes, ₹0 spending, MORPHIX_PUBLIC_AI_ENABLED=false, public_release_eligible=false, G02 blocked, G07 deferred, single local GPU worker, login-free/subscription-free access, explicit revocable consent, visible+metadata disclosure, and encrypted recovery. Never run remote Git, install integrations, authorize accounts, contact external parties, download/train models, accept terms, sign releases, or deploy.

Discover and log all relevant local tools, MCP servers, plugins, and skills actually available, used, unavailable, or skipped while keeping all files, media, hashes, and logs private and offline (do not share the user's browser profile).

Check for an explicit owner decision on G02 (Option A private current-pipeline evidence review vs. Option B offline independent replacement feasibility review) or any owner-requested local Studio/backend bugfix. Without an explicit G02 choice, keep both options open and both inquiry drafts unsent. Recompute all 14 release gates and the canonical G01–G13 digest (baseline EXTERNAL_GATES_PENDING, PASSED=8, PARTIAL=1 [G12], BLOCKED=5 [G02/G07/G11/G13/G14], NOT VERIFIED=0, digest 8ab5868058476ea5a380dc29c6c0faace22122b15a071bfa31d932b9b692f6c1) and run only non-conflicting offline regressions unless a restart is approved. Consolidate results into a new dated Section 77 of FINAL_REPORT.md (preserving sections 73–76) with updated summary, tool/MCP audit, evidence, blockers, and the next Antigravity continuation prompt.
```

---

## 77. Phase 3.12 · Verification Repair & Performance Reconciliation

**Completed:** `2026-12-22` · **Spend:** `₹0 / $0` · **Public AI:** `false` · **Public Release Eligibility:** `false` · **Running Studio:** Untouched (`PID 15368`, zero downtime, zero live `dist/` replacement, zero extra GPU jobs) · **Licensing Options A & B:** Both explicitly open and undecided (both inquiry drafts remain unsent).

### 1. Phase 3.11 performance reconciliation (`11.13 fps` fully explained)

Tracing clock boundaries and counters directly across [`backend/app/engine/renderer.py`](backend/app/engine/renderer.py) (`lines 391–413, 822–906`), [`backend/app/services/job_service.py`](backend/app/services/job_service.py) (`lines 405, 617–644`), and the Phase 3.11 benchmark record for job `aa2e19bb-ea00-4ead-9696-f4951f5a67ab` reconciles all five metrics cleanly. Section 76's original observations are preserved verbatim; this table clarifies their exact clock scopes without treating any derived rate as newly measured GPU performance:

| Metric | Value | Exact formula & code clock boundary | Scope & distinction |
|---|---|---|---|
| **Output video stream rate** | `24.00 fps` | `96 frames / 4.000 s` trim `[1.0, 5.0]` | Playback frame rate of the MP4 stream — **not** processing throughput. |
| **Video frame loop window (`windows[0].fps`)** | **`11.13 fps`** (measured) | `round((96 - 0) / (stamp - t_total_start), 2)` in `renderer.py:406`, invoked at `renderer.py:822` (`stamp - t_total_start ≈ 8.6253 s`) | Covers **only** the 96-frame pipelined decode/detect/swap/blend/encode loop **before** H.264 encoder flush (`64.41 ms` = `1,467.64 - 14.617×96`), AAC audio mux (`408.85 ms`), MP4 container close, and full-frame output validation (`finalize_ms = 382.07 ms`). Confirmed directly in the Phase 3.11 JSON where `windows[0].ms_per_frame["audio_ms"] = 0.0` and `["finalize_ms"] = 0.0`; post-window overhead (`~905.3 ms`) explains the exact `9,530.67 - 8,625.3 = 905.3 ms` delta. |
| **Full `render_video_replacement()` (`timing_ms.total_ms`)** | **`10.07 fps`** *(derived)* | `96 / (9,530.67 / 1000) = 10.0727 fps` (`renderer.py:391–906`) | **Derived rate** (not stored as an engine FPS field; not a new GPU measurement). Covers the video frame loop (`~8.625 s`) **plus** H.264 flush (`64.41 ms`), AAC mux (`408.85 ms`), container close, progress DB writes (`672.0 ms`), and output validation/finalize (`382.07 ms`). |
| **Cold job wall time (`elapsed_ms`)** | **`6.25 fps`** (measured) | `round(96 / (15,352.31 / 1000), 2)` (`job_service.py:405–618`) | End-to-end cold job wall time including DirectML model load (`4,514.35 ms`), reference portrait extraction (`252.20 ms`), pre-render DB/MediaPipe setup (`~1,055 ms`), and full render (`9,530.67 ms`). |
| **Export delivery (`export.elapsed_ms`)** | `1.531 s` (`62.70 fps` *derived*) | `96 / (1,531.0 / 1000)` (`export_service.py`) | Separate `720p` High CPU `libx264` re-encode (`0.992 s`) + AAC packet copy + `validate()` (`0.489 s`). |

### 2. Verification workflow repairs & evidence preservation

- **Reusable evidence checkpointer & timing reconciler ([`backend/tests/verification_evidence.py`](backend/tests/verification_evidence.py)):**
  - Enforces unique private run directories strictly outside the Git checkout (raises `ValueError` if inside repo).
  - Writes stage-by-stage redacted checkpoints atomically via temp file + `fsync()` + `os.replace()` and flushes before cleanup; an interrupted write (`OSError`) leaves the previous valid `checkpoint.json` byte-for-byte intact and deletes stray `.tmp` files.
  - Records build identity, test mode (`live_browser_http` / `disposable_browser_http` / `in_process_testclient` / `simulated`), stage, status, elapsed ms, counters, units, actual drift samples & max drift, provider, and GPU telemetry (**strictly separating `engine_peak_vram_mib` from `external_nvidia_smi`** and storing missing/zero values as `"unavailable"`).
  - Redacts workspace keys, `X-Workspace-Key`, `X-CSRF-Token`, `Cookie`, `Authorization`, `data:`/`blob:` URIs, embeddings, private model hashes, raw DB rows, and binary payloads.
  - Preserves the historical Phase 3.11 live drift explicitly as **`below 85 ms`** without substituting the simulated `71.32 ms` value.
- **Repaired scratch live harness (`live_p311_verify.py`, private scratch directory):** Replaced the broken `X-Morphix-Workspace` header with the canonical `X-Workspace-Key` / `X-CSRF-Token` contract matching [`src/api/client.js`](src/api/client.js) (`credentials: "omit"`, `cache: "no-store"`, `redirect: "error"`), added before-withdrawal + missing/wrong workspace + after-withdrawal probes, integrated `EvidenceCheckpointer` and `reconcile_generation_timing`, and left production CORS (`backend/app/main.py`) and authorization (`backend/app/utils/access.py`) completely unchanged. Not executed live in Phase 3.12 (no restart / no extra GPU job).

### 3. Browser HTTP vs. in-process backend vs. simulated results

| Verification layer | Execution mode & isolation | Exact verified outcomes |
|---|---|---|
| **Real Browser HTTP (disposable loopback)** | Ephemeral headless Microsoft Edge (`C:\Python314\python.exe`, `service_workers="block"`) hitting a **worker-disabled** FastAPI + static origin server (`0` worker threads, `submit()` disabled, OS-assigned free loopback ports, disposable temp storage outside repo and user storage) | **PASS (`18 s`, exit `0`)** — (1) `X-Morphix-Workspace` rejected by real browser CORS preflight (`TypeError`, `81.13 ms`); (2) Before withdrawal with `X-Workspace-Key`: preview probe `204`, preview download `200`, export download `200`, `/exports` `200` (`state="completed"`); (3) Missing workspace: `401` on all 4 endpoints; wrong 64-hex workspace: `404` on preview/export and `items: []` on `/exports`; (4) Real browser `PATCH /api/v1/projects/{id}` (`{"consent": false}`): `200`, followed immediately for the exact same workspace by `403`, `403`, `403`, and `/exports` `state="unavailable"`. Zero workspace keys leaked into `checkpoint.json`. |
| **Forced late-failure recovery (browser drill + pytest)** | `EvidenceCheckpointer` with a late `RuntimeError` after earlier stage passed | **PASS** — Earlier stage metrics (`max_playing_drift_ms=29.8` / `31.1`, `engine_peak_vram_mib=1957`) preserved in `checkpoint.json`, `status="failed"`, original `RuntimeError` re-raised, and ONLY test-owned resources closed in LIFO order. |
| **In-process FastAPI `TestClient`** | [`backend/tests/test_phase312_verification.py`](backend/tests/test_phase312_verification.py) (`12` tests, isolated `tmp_path`, zero GPU jobs) | **PASS (`12/12` in `10.91 s`)** — Verified Phase 3.11 timing reconciliation, zero/missing durations (`unavailable`), multi-window rolling chunks, late failed request, interrupted atomic write (`os.replace` `OSError` preserving prior valid `checkpoint.json`), missing GPU sampler, redaction & outside-Git guard, synthetic run lifecycle, `src/api/client.js` contract, CORS `OPTIONS` (`200` for `X-Workspace-Key`, `400` for `X-Morphix-Workspace`), before/after withdrawal (`204/200/200/completed` -> `403/403/403/unavailable`), missing/wrong workspace (`401`/`404`/`[]`), and strict cookie + `X-CSRF-Token` withdrawal enforcement. |
| **Simulated preview (historical Phase 3.11)** | `backend/verify_studio310.py` (intercepted API responses) | Preserved separately as **simulated** (`71.32 ms` simulated drift); never substituted for live drift (`below 85 ms`). |

### 4. Full offline validation without downtime (`2026-12-22`)

| Check | Command / scope | Fresh Phase 3.12 result |
|---|---|---|
| Backend linter | `backend\.venv\Scripts\ruff.exe check --no-cache app tests media_backup.py distributed_backup.py container_scan.py` | **PASS** — `All checks passed!` (`0` errors, including new Phase 3.12 modules). |
| Python & Node dependencies | `python -m pip check`; `requirements.txt` specifier check; `npm.cmd ls --offline --depth=0` | **PASS** — `0` broken pip requirements, `0` version mismatches, `npm ls` exit `0` (same 3 extraneous optional packages). |
| SBOM & model inventory | `docs/SBOM.json`, `docs/STAGING_SBOM.json`, `model_inventory()`, `public_release_eligibility()` | **PASS** — CycloneDX `144` local / `353` staging; `5/5` models verified; `public_release_eligibility=False` (same 3 restricted models blocked). |
| 14-gate release validator | `load_release_gate_registry()`, `validate_release_gate_registry()`, `summarize_release_gates()`, checklist comparison | **PASS** — `0` errors, `docs/RELEASE_CHECKLIST.md` matches renderer, **`EXTERNAL_GATES_PENDING`**, **`PASSED=8`, `PARTIAL=1` (`G12`), `BLOCKED=5` (`G02`, `G07`, `G11`, `G13`, `G14`), `NOT VERIFIED=0`**, `ready_for_owner_authorization=false`, `public_release_permitted=false`, canonical G01–G13 digest **`8ab5868058476ea5a380dc29c6c0faace22122b15a071bfa31d932b9b692f6c1`** (identical to Section 76). |
| Full isolated backend pytest suite | `MORPHIX_DEVICE=cpu MORPHIX_PUBLIC_AI_ENABLED=false backend\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider` | **PASS** — **`233 passed in 319.31 s`** (`221` prior + `12` new Phase 3.12 tests; `0` failures; `0` GPU jobs). |
| Running Studio & host check | Read-only socket, HTTP hash, GPU, and WSL Docker inspection | **PASS** — Launcher `PID 15368` untouched on `127.0.0.1:5174` & `127.0.0.1:8000`; `Studio-cthQxRGO.js` & `index-BgmH-LhW.css` match `dist/` (`ALL_LIVE_ASSETS_INTACT=True`); `public_ai_enabled=false`, `public_release_eligible=false`, `DmlExecutionProvider`; RTX 2050 idle (`0 MiB` used / `3,962 MiB` free, `0%` util, `41°C`); staging stopped (`0` containers, `7` volumes intact). |

- **Tools, MCP servers, plugins & skills used vs. skipped:**
  - **Used:** built-in file/search/edit/terminal tools, PowerShell, local Git, `backend\.venv\Scripts\python.exe` (`3.11.9`), `ruff.exe`, `pip`, `pytest`, `PyAV`, FastAPI `TestClient`, Uvicorn (worker-disabled disposable loopback fixture), `C:\Python314\python.exe` (`3.14.3`) + Playwright ephemeral headless Microsoft Edge (`service_workers="block"`), `npm.cmd`, `nvidia-smi`, read-only `wsl.exe` / Docker volume check, and root `AGENTS.md` rules.
  - **Unavailable / skipped:** `backend/verify_e2e_phase30.py` (absent from checkout), `ffprobe` on PATH (PyAV used), `chrome-devtools-mcp` (skipped because host port `127.0.0.1:9222` is occupied — never attached to owner browser/debug port), all external/cloud MCP servers and plugins (skipped under offline `₹0` scope), `verify-release.ps1` / `check-system.ps1` / live `dist/` rebuild / `verify_phase28.py` / live RTX 2050 rerun (skipped to keep running Studio undisturbed and avoid an extra GPU job), and staging/Trivy/live audits/outreach/`G07` real-world media.

### 5. Changed files, rollback & pending owner decisions

- **Created in workspace:** [`backend/tests/verification_evidence.py`](backend/tests/verification_evidence.py), [`backend/tests/test_phase312_verification.py`](backend/tests/test_phase312_verification.py).
- **Modified in workspace:** [`FINAL_REPORT.md`](FINAL_REPORT.md) (summary + Section 77; Sections 73–76 preserved). Zero production backend, frontend, `dist/`, model, manifest, gate registry, or licensing draft changes.
- **Private temporary artifacts (outside Git):** repaired scratch live harness, worker-disabled disposable browser HTTP test pair, private checkpoint outputs under `%LOCALAPPDATA%\Temp\morphix-p312-*`, and pre-edit report backup at `%LOCALAPPDATA%\Temp\morphix-p312-rollback\FINAL_REPORT.before-3.12.md`.
- **Rollback:** Delete `backend/tests/verification_evidence.py` and `backend/tests/test_phase312_verification.py`, and restore `FINAL_REPORT.md` from `%LOCALAPPDATA%\Temp\morphix-p312-rollback\FINAL_REPORT.before-3.12.md`. No service restart, `dist/` rollback, or database restore is needed.
- **Pending decisions:**
  1. **G02 Licensing (primary blocker):** Choose **Option A** (private evidence review / future written permissions for the 3 restricted models) or **Option B** (offline independent replacement feasibility review); both options remain open and undecided and both drafts remain unsent.
  2. **Optional serialized live drift / external GPU telemetry rerun (low priority, pending):** Historical Phase 3.11 live drift is verified `below 85 ms` and engine peak VRAM is recorded as `1,957 MiB`. Capturing exact serialized floating-point live playing drift samples and external `nvidia-smi` time-series with the repaired checkpointed harness requires a separate owner-approved local restart + single RTX 2050 run and remains **pending**.

### Next Antigravity continuation prompt

```text
Continue Morphix AI “New Face. Same Motion.” v1.0.0 Local Research Preview in C:\Users\ravik\Morphix AI. Read AGENTS.md and FINAL_REPORT.md sections 67 and 73–77. Keep running local Studio at http://127.0.0.1:5174/#studio (PID 15368, Studio-cthQxRGO.js / index-BgmH-LhW.css) and API health at http://127.0.0.1:8000/api/v1/health untouched unless the owner explicitly approves a restart or live GPU run. Preserve all uncommitted work, real user SQLite storage, stopped staging volumes, ₹0 spend, MORPHIX_PUBLIC_AI_ENABLED=false, public_release_eligible=false, G02 blocked, G07 deferred, single worker, explicit consent/withdrawal, and mandatory disclosure. Never run remote Git, install/connect external services, attach to the owner's browser/debug port, download/train models, send outreach, sign releases, or deploy.

Check for an explicit owner decision on G02 (Option A private current-pipeline evidence review vs. Option B offline independent replacement feasibility review), an owner-approved rerun of the repaired checkpointed live RTX 2050 harness for serialized floating-point live drift/external GPU telemetry, or any targeted local bugfix. Without an explicit decision, keep both licensing options open and both inquiry drafts unsent. Run only compatible offline regressions (baseline 233 CPU-only backend tests, Ruff, pip/npm checks, 14-gate validator with EXTERNAL_GATES_PENDING and digest 8ab5868058476ea5a380dc29c6c0faace22122b15a071bfa31d932b9b692f6c1) and consolidate results into Section 78 of FINAL_REPORT.md with tool/MCP audit, evidence, blockers, and the next continuation prompt.
```

---

## 78. Phase 3.13 · Studio Processing Speed, Progress & Time-Remaining UX

**Completed:** `2026-12-23` · **Spend:** `₹0 / $0` · **Public AI:** `false` · **Public Release Eligibility:** `false` · **Live `dist/` & Launcher State:** **UNTOUCHED** (`dist/` retains `Studio-cthQxRGO.js` `71,960 B` / `index-BgmH-LhW.css` `42,467 B`; **new preview has NOT been activated**; no launcher started/restarted; zero GPU jobs run) · **Licensing Options A & B:** Both explicitly open and undecided (both inquiry drafts remain unsent).

### 1. Summary of Studio UX & Telemetry Changes (Source + Isolated Candidate Build)

Implemented Phase 3.13 improvements cleanly across [`src/processingTelemetry.js`](src/processingTelemetry.js), [`src/StudioTools.jsx`](src/StudioTools.jsx), [`Studio.jsx`](Studio.jsx), and [`editor.css`](editor.css), with unit tests in [`src/processingTelemetry.test.mjs`](src/processingTelemetry.test.mjs), while keeping every existing Studio safety, consent, disclosure, audio, trim, comparison sync, keyboard/reduced-motion, and `verify_studio310.py` compatibility contract intact:

1. **Pre-generation estimate (`summarizeEstimate` + `.estimate-card` + footer):**
   - Groups preview duration, single-worker queue assumption (`queue_depth` / `queue_wait_seconds`), cold-load warmup note (`warmup_seconds`), and uncertainty (`±uncertainty_pct%` + `uncertainty_note`) directly from `GET /api/v1/system/estimate`.
   - **Excludes separate MP4 export duration** unless explicitly requested (`includeExport=false`), stating `"Export encoding runs separately only when requested."`
   - Expanded dependency array on trim (`p.start`, `p.end`, `clipDuration`), resolution/fps, selected faces (`estFaces`, `p.multiple`, `activeTrackId`), detection state, and quality preset with immediate stale-estimate clearing (`setTimeEstimate(null)`) plus monotonic `estimateSeq` counter so delayed out-of-order responses never overwrite the active selection.
2. **During active processing (`formatLiveProgress` + `.job-info` + `Processing` modal):**
   - Elevates **Current stage headline → Confirmed completed/total frames → Scoped time remaining (`~X s left (frame processing)` vs `~X s left (MP4 encoding)` vs `~X s left (analysis)`)** to the primary hierarchy, styled with `font-variant-numeric: tabular-nums`.
   - Uses explicit processing throughput labels (`~X frames/s processing`, `X frames/s avg`, `X frames/s encode`) and reserves `playback` specifically for media metadata (`24.00 fps playback`).
   - Enforces a strict **no-extrapolation clock boundary**: renders an indeterminate `<progress>` when waiting/loading or when total frames are pending/unknown (`0`), preserves last confirmed progress bar & frame count while marking `is-stale` and hiding live rate/countdown if updates stall `>= 5 s` (preserving `"Waiting"` in `#readiness` for `verify_studio310.py` compatibility and clearing stale automatically on fresh same-job telemetry), and switches to finalizing/output-validation copy cleanly when the last frame completes (`rendering` / `validating_output`).
   - Uses a dedicated screen-reader `aria-live="polite"` stage-only announcer (`.sr-only`) so frame-by-frame counter updates are not read aloud on every tick.
3. **Post-completion breakdown (`buildCompletionBreakdown` + `TimingBreakdown`):**
   - Keeps `Download preview` and `Export MP4` prominent and offers an expandable `<details class="timing-breakdown">` (both compact footer summary and Settings card) showing ONLY grounded user-facing metrics (`Processed frames`, `Total generation time`, `Overall generation rate`, `Model startup`, `Reference prep`, `Full render stage`, `Frame loop speed`, `Audio preservation`, `Output playback check`, `Execution device`, and `MP4 export: Separate step`) — omitting absent fields and never exposing internal diagnostics (`peak_rss_bytes`, `peak_gpu_used_mib`, `progress_db_ms`, hashes).
   - Hardened `generateVideo` (`genRunSeq`, `activeGenId`) and inaccessible-resource clearing (`401`/`403`/`404`/`410`).

### 2. Service Status Before vs. After (Zero Downtime / Zero Live Activation Violation)

| Target | Before Phase 3.13 | After Phase 3.13 |
|---|---|---|
| Local launcher ports `5174` & `8000` | `0` listeners (prior `PID 15368` stopped by host restart; stale `launcher.json` left untouched) | `0` listeners (not started or restarted without approval; zero GPU jobs run) |
| Live [`dist/`](dist/) bundle | Phase 3.10/3.11 (`index.html` `858 B`, `Studio-cthQxRGO.js` `71,960 B`, `index-BgmH-LhW.css` `42,467 B`) | **Byte-for-byte identical** (`index.html` SHA-256 `8823A6254AF1AC881BA2A34A4D3E9E1DEA8DEBDA1B46AB1BE5362B9D194BDE1D`); **candidate preview NOT activated** |
| WSL Docker staging & volumes | Stopped (`0` running containers, `7` persistent volumes) | Stopped (`0` running containers, all `7` persistent volumes intact) |
| Real storage (`%LOCALAPPDATA%\MorphixAI\storage`) | Untouched | Untouched (all disposable HTTP/Edge runs used isolated temp directories outside checkout) |

### 3. Fresh Verification Results (`2026-12-23`, Strict `₹0 / $0` Spend)

| Verification Layer | Command / Mode | Outcome |
|---|---|---|
| **Unit tests (`processingTelemetry.js`)** | `node --test src\processingTelemetry.test.mjs` | **PASS (`7/7` tests)** — hardware mapping, non-96 & 96-frame estimates (export excluded unless requested), waiting/unknown-total indeterminate progress, `>=5s` stall masking + recovery, last-frame finalization, and Phase 3.11 `11.13` vs `6.25` completion breakdown with internal diagnostic omission. |
| **Isolated candidate build** | `$env:npm_config_offline='true'; npm.cmd run build -- --outDir C:\Users\ravik\AppData\Local\Temp\morphix-p313-20261223-001632\candidate-build --emptyOutDir` | **PASS (`2.62 s`, `2,235` modules)** — `Studio-Dj4pe59O.js` (`73.28 kB`), `index-69ptdUXN.css` (`44.26 kB`). Live `dist/` untouched. |
| **Full Playwright Edge regression (`verify_studio310.py`)** | `C:\Python314\python.exe backend\verify_studio310.py ...\candidate-build ...\after-screenshots` | **PASS (exit `0`, `0` console/page errors)** — verified full workflow across desktop & mobile (`360×800`, `390×844`, `768×1024`, `844×390`, `1440×900`, `720×450` zoom), `reduced-motion`, comparison playback drift (`max playing drift 0.064288 s`, `paused 0`), recovery, cancellation, retry, export lifecycle, withdrawal, `403/404/410` access loss cleanup, and workspace isolation; `23` candidate screenshots captured. Baseline pre-edit run on untouched `dist/` (`--baseline`) also captured `8` "before" screenshots (`0` errors). |
| **Phase 3.13 Edge telemetry suite (`verify_phase313_telemetry.py`)** | `C:\Python314\python.exe C:\Users\ravik\AppData\Local\Temp\morphix-p313-20261223-001632\verify_phase313_telemetry.py` | **PASS (exit `0`, `0` errors)** — verified pre-generation estimate excluding export, out-of-order stale preset response rejection (`balanced` delayed `700 ms` never overwrote `fast`), waiting/loading & unknown-total indeterminate bars, active `~11.13 frames/s processing`, stage-only `aria-live` (`replacing_count == 1`), `>=5s` stall amber state & same-job recovery, `Processing` center `Export (separate)` + `~22.5 frames/s processing`, last-frame finalization, expandable `Timing breakdown` keyboard toggle & internal field omission, second non-96-frame `480×270` (`72 frames`) clip estimate reset, `tabular-nums`, `reduced-motion`, and zero horizontal overflow across all 6 viewports (`13` Phase 3.13 state/viewport screenshots captured + redacted `EvidenceCheckpointer` `checkpoint.json`). |
| **Visual before/after inspection** | Directly inspected baseline & Phase 3.13 PNGs (`before-screenshots\*.png`, `after-screenshots\processing-1440.png`, `completed-1440.png`, `processing-360.png`, `completed-360.png`, `phase313-*.png`) via `read_file` | **PASS** — Zero overflow, zero overlapped controls, preserved dark violet/cyan cinema theme, clear stage/frame/ETA readability and expandable breakdown across desktop, mobile `360×800`, and `720×450` zoom. |
| **Disposable worker-disabled HTTP + Edge sanity** | `C:\Python314\python.exe C:\Users\ravik\AppData\Local\Temp\morphix-p313-20261223-001632\verify_disposable_http_p313.py` (free OS ports `58915`/`58916`, `worker_enabled=False`, `public_ai_enabled=False`) | **PASS (exit `0`)** — real `GET /api/v1/health` (`200`), `GET /api/v1/system/capabilities` (`200`), and `GET /api/v1/system/estimate` (`200`, `16 ms`) verified end-to-end with `candidate-build` in headless Edge (`checkpoint.json` recorded). |
| **Backend linter, deps & SBOM** | `ruff check --no-cache backend\app backend\tests`; `python -m pip check`; `npm.cmd ls --offline --depth=0`; SBOM/model/checklist Python check | **PASS** — Ruff `All checks passed!`, `No broken requirements found.`, `npm ls` exit `0`, CycloneDX `144` local / `353` staging components, `5/5` models (`public_release_eligibility=False`, same 3 models blocked). *(Note: running Ruff on legacy `backend/verify_studio310.py` reports 22 pre-existing E701/I001 style items in that untouched script.)* |
| **Full isolated CPU backend `pytest`** | `MORPHIX_DEVICE=cpu MORPHIX_PUBLIC_AI_ENABLED=false backend\.venv\Scripts\python.exe -m pytest backend\tests -q` | **PASS (`233 passed in 252.17 s`, `0` failures, `0` GPU jobs)**. |
| **14-gate release evaluator (`backend/app/release_gates.py`)** | `summarize_release_gates(load_release_gate_registry())` + `docs/RELEASE_CHECKLIST.md` parity | **PASS** — **`EXTERNAL_GATES_PENDING`**, **`PASSED=8`, `PARTIAL=1` (`G12`), `BLOCKED=5` (`G02`, `G07`, `G11`, `G13`, `G14`), `NOT VERIFIED=0`**, `overall_release_status="BLOCKED"`, `ready_for_owner_authorization=false`, `public_release_permitted=false`, canonical G01–G13 digest **`8ab5868058476ea5a380dc29c6c0faace22122b15a071bfa31d932b9b692f6c1`** (`checklist_digest_match=True`). |

- **Tools, MCP servers, plugins & skills used vs. skipped:**
  - **Used:** Workspace/file tools, PowerShell, Git, `.agents/skills/design-taste-frontend/SKILL.md` & `.agents/skills/taste-copywriting/SKILL.md`, Node `node --test`, Vite offline `--outDir`, `backend\.venv\Scripts\python.exe` (`ruff`, `pip`, `pytest`, `uvicorn`, `app.release_gates`), `C:\Python314\python.exe` + Playwright headless Microsoft Edge (`service_workers="block"`), `@ffmpeg-installer/ffmpeg`, read-only WSL Docker check, and `EvidenceCheckpointer`.
  - **Skipped / not applicable:** External/cloud MCP servers (Canvas, Figma, Vercel, Railway, Supabase, Tavily, etc. — zero-spend offline task), `chrome-devtools-mcp` (never attach to owner browser/debug port), `verify-release.ps1` / live `npm run build` (writes live `dist/`), live launcher start (`start-morphix.ps1`), live GPU runs, staging/Trivy rebuild, and G02/G07/G11–G14 outreach/actions.

### 4. Changed Files, Isolated Preview Location & Rollback

- **Created in workspace:** [`src/processingTelemetry.js`](src/processingTelemetry.js), [`src/processingTelemetry.test.mjs`](src/processingTelemetry.test.mjs).
- **Modified in workspace:** [`src/StudioTools.jsx`](src/StudioTools.jsx), [`Studio.jsx`](Studio.jsx), [`editor.css`](editor.css), [`FINAL_REPORT.md`](FINAL_REPORT.md) (summary + Section 78; Sections 73–77 preserved). Zero backend application, `dist/`, model, manifest, gate registry, or licensing draft changes.
- **Isolated preview & evidence directory (outside Git):** `C:\Users\ravik\AppData\Local\Temp\morphix-p313-20261223-001632\` containing `candidate-build\`, `before-screenshots\` (`8` PNGs), `after-screenshots\` (`36` PNGs), `verify_phase313_telemetry.py`, `verify_disposable_http_p313.py`, redacted `EvidenceCheckpointer` run dirs (`p313-edge-20261222-192221-61650e2f-hvbf5vuo\checkpoint.json`, `p313-http-20261222-193141-0fed7bf3-ngt4e5lp\checkpoint.json`), and `FINAL_REPORT.before-3.13.md`.
- **Safe next step to review & activate (when owner is ready):** Inspect `C:\Users\ravik\AppData\Local\Temp\morphix-p313-20261223-001632\after-screenshots\` or serve `candidate-build\` separately; to promote into live `dist/`, explicitly approve running `npm run build` and starting the launcher.
- **Rollback:** Revert [`Studio.jsx`](Studio.jsx), [`src/StudioTools.jsx`](src/StudioTools.jsx), and [`editor.css`](editor.css); delete [`src/processingTelemetry.js`](src/processingTelemetry.js) and [`src/processingTelemetry.test.mjs`](src/processingTelemetry.test.mjs); restore `FINAL_REPORT.md` from `C:\Users\ravik\AppData\Local\Temp\morphix-p313-20261223-001632\FINAL_REPORT.before-3.13.md`. Live `dist/` was never touched so no `dist/` rollback is needed.

### Next Antigravity continuation prompt

```text
Continue Morphix AI “New Face. Same Motion.” v1.0.0 Local Research Preview in C:\Users\ravik\Morphix AI. Read AGENTS.md and FINAL_REPORT.md sections 67 and 73–78. Preserve all uncommitted Phase 3.13 source files (src/processingTelemetry.js, src/processingTelemetry.test.mjs, src/StudioTools.jsx, Studio.jsx, editor.css), real user SQLite storage, stopped staging volumes, ₹0 spend, MORPHIX_PUBLIC_AI_ENABLED=false, public_release_eligible=false, G02 blocked, G07 deferred, single worker, explicit consent/withdrawal, and mandatory disclosure. Do not overwrite live dist/ or start/restart local Studio unless the owner explicitly approves activating the Phase 3.13 build. Never run remote Git, install/connect external services, attach to the owner's browser/debug port, download/train models, send outreach, sign releases, or deploy.

First check whether the owner explicitly approves (a) activating the Phase 3.13 candidate build into dist/ and starting local Studio, (b) an owner-approved live RTX 2050 verification run with the Phase 3.12 checkpointed harness, or (c) an explicit G02 licensing direction (Option A private current-pipeline evidence review vs. Option B offline independent replacement feasibility review). Without an explicit G02 choice, keep both licensing options open and both inquiry drafts unsent. Run only compatible offline regressions (node --test src\processingTelemetry.test.mjs, Ruff, pip/npm checks, 233 CPU-only pytest tests, 14-gate validator expecting EXTERNAL_GATES_PENDING and digest 8ab5868058476ea5a380dc29c6c0faace22122b15a071bfa31d932b9b692f6c1) and record results cleanly in Section 79 of FINAL_REPORT.md with the next continuation prompt.
```

---

## 79. Local Edge verification and remaining work

23 December 2026 · Windows · Core i5-12450H · 16,024 MiB RAM · GeForce RTX 2050 4 GiB · driver 610.91 · DirectML · Python 3.11.9

**The local production build completed both browser workflows.** The generated face looks softer around the eyes than the source. The exported files passed frame, timing, audio and disclosure checks. A short synthetic example cannot establish performance on real conversations.

### Browser and media results

The production launcher ran on 127.0.0.1 ports 5174 and 8000 with a single worker. The tests used disposable Microsoft Edge profiles and separate synthetic SQLite storage. All launchers stopped cleanly. The current build remains in `dist/` as `Studio-Dj4pe59O.js` (73,282 bytes). No real workspace was reset. No assets were uploaded to an external service.

| Live Edge test | Observed result |
|---|---|
| Manual upload and drag-and-drop | Rejected a corrupt file. Loaded `public/original.mp4`, required permission and explicit target selection, then validated `public/result.webp` after renewed permission. |
| Full six-second clip, Balanced, 768 × 768 at 24 fps | Generated 144/144 replacements with zero skips and zero uncertain frames. Generation took 12.78 s including 2.43 s of model loading. Average throughput was 11.27 fps. |
| Preview and recovery | The job resumed after refresh. Side-by-side playback differed by 5.0 ms at the sampled instant. The comparison, slider and A/B controls worked. The saved preview reopened three times after launcher restart. |
| Export and cleanup | Cancelled, retried, refreshed, previewed and downloaded a 1080 × 1080 Maximum MP4 of 2,848,210 bytes. Deleted the output and verified it stayed deleted after refresh. Draft and server-copy management, redacted diagnostics and offline recovery passed. |
| Built-in sample, trimmed from 1 to 5 seconds | Edge fetched the same pair through Try synthetic sample. Cancelled active generation, ran again and replaced 96/96 frames in 10.3 s. The maximum observed trim-adjusted drift was 64.6 ms across 18 playback samples. Only one pane was audible. |
| Reuse and withdrawal | Submitting the same export twice returned the same ID with one history entry. Withdrawing permission removed the preview and export download controls. No partial MP4 or temporary files remained in either test workspace. |

Both downloaded exports passed full decoding against their respective masters, including visible disclosure checks on every frame, metadata, and matching AAC packet bytes and timestamps. Maximum master-to-export video timestamp error was zero. Full-length source-to-master timing also matched exactly. Audio correlation at 0, 3 and 5 seconds was at least 0.99998 with zero sample lag. Source audio is re-encoded during generation. The trim retained four seconds and 96 frames with source-relative timestamp error below one 90 kHz tick.

### Quality and repeatability

At 0, 2, 2.5, 4 and 5 seconds the generated master showed less fine detail around the eyes. At 2.5 seconds the mean grayscale Laplacian variance across two 96 × 48 eye regions fell from 216.7 to 97.1. Each image used its own detected eye centers. This metric also responds to differences in identity, contrast and compression. The loss is visible before export. Compare the aligned 256 × 256 GHOST patch, the blended frame and the encoded master at those same times to isolate the cause. Increasing export dimensions cannot recover missing detail.

The independent evaluator examined 144 frames and 36 landmark pairs. Background PSNR was 39.66 dB using source face boxes. Mean normalized landmark error was 0.0229. These measures describe preservation and do not establish identity likeness.

| Separate six-second 480 × 480 repeat benchmark | Load included (s) | Generation (s) | FPS | Replaced / skipped |
|---|---:|---:|---:|---:|
| Balanced cold | 4.68 | 14.47 | 9.95 | 144 / 0 |
| Balanced warm | 0 | 12.69 | 11.35 | 144 / 0 |
| High warm | 0 | 15.49 | 9.30 | 144 / 0 |
| Balanced warm | 0 | 15.88 | 9.07 | 144 / 0 |

All three Balanced masters had identical file hashes and matched decoded pixels at 0, 2, 4 and 5 seconds. All four exports passed media validation. Backend tests overlapped part of the benchmark. These times include varying system load and exclude initial analysis and export. They do not establish a consistent warm speedup.

### Engineering checks and practical priorities

1. **Preserve the tested working tree before syncing.** At inspection 49 tracked files were modified. Essential files including the launcher, engine and frontend modules were untracked. The cached `origin/main` was one commit ahead and adds a different `SECURITY.md` at the path of the local untracked policy. Reconcile the two versions before pulling and review which source files belong in version control. No Git changes were staged or fetched.
2. **Improve eye detail and review motion.** Use the fixed-frame comparison above. Test other subjects only with separately documented authorization. This pass used one synthetic pair in two workflows.
3. **Repair browser coverage in local CI.** In `verify-release.ps1` the `-IncludeBrowser` switch only suppresses the skipped entry. It never invokes a browser. The two scripts named in that entry are absent. Wire the current Edge test into the switch with isolated storage and propagate its exit code. The actual live test here ran separately with `verify_phase28.py` followed by a separate trim and reuse check.
4. **Clean up the offline test script.** Backend-wide `ruff check .` found 21 E701 statements and one I001 import-order issue, all in `backend/verify_studio310.py`. The narrower release-script Ruff scope passed. Format that file, sort imports and rerun the offline Edge regression.

The full backend suite passed 233/233 on Windows in 148.07 s. An initial sandbox attempt terminated in MediaPipe with Windows error `0xc0000008`. The crash did not recur on the host. All seven Node tests, the Vite production build, dependency and five model checks passed. The offline Edge regression with simulated API responses passed separately. The copied synthetic Phase 2.7 database passed migration, repeat migration, backup and recovery. The browser database passed SQLite integrity checking at schema 31.

The registry still reports **EXTERNAL_GATES_PENDING**. G02 model clearance, G07 real-world evaluation, G11 external security assessment, G13 hosting and funding, and G14 owner authorization remain blocked. G12 moderation operations remains partial. Live PostgreSQL/S3 staging, dependency vulnerability scans and container scans were outside this local run. Keep use local and noncommercial. Evidence remains private outside the checkout.

## 80. Eye detail and rendering speed follow-up

The updated Balanced and High paths enhance generated luminance edges before the inverse warp. The existing detail setting controls gain. The adjustment fades at protected expression regions, small faces and mask edges, with a maximum change of 12 intensity levels per channel at the aligned patch. Fast skips it. The original texture transfer uses an OpenCV lookup table. For single matches, the existing bounded encoder queue now completes the independent warp and blend while the next frame is processed. Tracking and temporal state remain serial. The encoder adds disclosure after compositing. A failed consumer no longer leaves the producer waiting on a full queue.

On the same RTX 2050 and DirectML setup as section 79, the isolated repeat harness used an unchanged copy of the bundled 768 × 768 video and the same reference. Each build ran one cold and two warm Balanced jobs. The three masters for each build matched that build's Edge download byte for byte. Each replaced 144 frames with zero skips.

| Measurement | Before | After |
|---|---:|---:|
| Cold generation including model loading | 13.81 s | 12.68 s |
| Model load within that run | 3.29 s | 2.66 s |
| Warm generation | 9.48 / 9.45 s | 8.17 / 8.46 s |
| Mean warm throughput | 15.22 fps | 17.33 fps |
| Separate live Edge six-second job | 12.78 s | 13.20 s |
| Live Edge four-second trim | 10.3 s | 9.2 s |

The warm gain was about 14%. Cold times varied. The new Edge run overlapped other tests. These short runs do not establish sustained throughput.

At 0, 2, 2.5, 4 and 5 seconds, eye-region Laplacian variance measured by the section 79 method changed from 93.9, 106.1, 97.1, 111.2 and 71.7 to 163.0, 165.2, 150.5, 165.6 and 112.0. This measures local contrast. True missing detail and identity accuracy remain unverified. On 144 frames, temporal difference increased from 2.534 to 2.772 against 2.803 in the source. Background PSNR stayed at 39.66 dB. Normalized landmark error over 36 sampled frames moved from 0.0229 to 0.0226. Inspect for over-sharpening and flicker on other authorized clips.

Windows pytest passed 235/235 including two new regressions. Backend-wide Ruff, seven Node tests, the production build and the reformatted offline Edge suite passed. Local CI with `-IncludeBrowser -SkipPytest` now ran the live Edge journey and downloaded MP4 validator as a mandatory step. Pytest ran separately. The full and trimmed downloads passed disclosure, timestamps and AAC checks. The trim replaced 96/96 frames with 25.3 ms maximum sampled playback drift. Cancellation, retry, restart recovery, export reuse, deletion and permission withdrawal passed. Test launchers stopped cleanly.

The Git reconciliation issue in section 79 and external release gates remain open. No real media, remote uploads, license changes or deployment were involved.

## 81. Native 512 px local research option

Studio now offers Settings → Face model → SimSwap · 512 px (unofficial). GHOST remains the faster default and preserves the behavior of existing drafts. The engine samples the source directly at 512 × 512, normalizes the identity from the matching converter, and runs native 512 × 512 ONNX inference. A 256 px proxy supplies protection masks and color and temporal adjustments. Only correction deltas are enlarged before the native face is warped back to the output. A synthetic alternating-column test verifies that fine native detail survives. Only one model pipeline is resident on the shared worker at a time. Switching models incurs startup time. GHOST estimates are suppressed for SimSwap.

Both optional files matched the published SHA-256 hashes in the [FaceFusion repository](https://huggingface.co/facefusion/models-3.0.0/tree/main). The files remain outside Git. Both submit and execution paths restrict SimSwap to local use. No model clearance, staging verification or public deployment is implied. The modified manifest would require new deployment-specific authorization before any eligible future release.

### Comparison on the same synthetic pair

Balanced, 768 × 768, six seconds at 24 fps, NVIDIA RTX 2050 4 GiB, DirectML. Section 80 provides the earlier GHOST measurements. Three new SimSwap masters had the same hash as the new Edge download. All replaced 144 frames with zero skips. Timing excludes initial detection and export.

| Measurement | GHOST 256 | SimSwap 512 |
|---|---:|---:|
| Cold generation | 12.68 s | 28.52 s |
| Included model loading | 2.66 s | 3.01 s |
| Warm generation | 8.17 / 8.46 s | 23.92 / 23.92 s |
| Mean warm throughput | 17.33 fps | 6.02 fps |
| Separate browser generation | 13.20 s | 68.95 s |
| Mean eye-region Laplacian variance | 151.26 | 227.88 |
| Landmark normalized error, 36 frames | 0.0226 | 0.0181 |
| Temporal difference, 144 frames | 2.772 | 2.916 |
| Background PSNR | 39.66 dB | 39.66 dB |

The 512 browser job included 3.22 s of loading. A GPU reading during that run showed 240 MHz at 100% utilization. The repeat benchmark ran separately. Clocks and power were uncontrolled. The browser timings are observations from different runs and cannot isolate the model's cost.

At 0, 2, 2.5, 4 and 5 seconds the new eye contrast scores were 269.7, 226.2, 236.2, 244.0 and 163.3. Eyelashes and brows look more distinct. At 2.5 seconds gaze differs visibly. Local contrast is sensitive to lighting and eye geometry. The change of generator and identity converter prevents attributing the gain to resolution alone. Temporal difference was slightly above the source value of 2.803. Inspect motion before choosing the slower model. No general realism or identity guarantee follows from this pair.

Windows pytest passed 236/236, Node tests 7/7, Ruff and Vite passed. The first browser attempts exposed a race in the draft-save wait and an inaccessible exact selector. After the fixes, Edge submitted the 512 setting, resumed the job after reload and measured a 7.52 ms comparison offset at the sampled time. Export cancellation, retry, preview, download, deletion, project management and diagnostics passed.

The second launch restored the project and preview three times. Both launches stopped cleanly. The downloaded 1080 × 1080 MP4 (3,421,327 bytes) passed all 144 frame and disclosure checks, with zero maximum video timestamp error and identical master-to-export AAC packets and timestamps. Audio lag measured zero samples at 0, 3 and 5 seconds.

## 82. RTX 2050 performance and output parity

The 68.95 s measurement was generation time recorded by the worker, including model startup. It excludes upload, initial analysis, browser interaction and export. SimSwap took 52.87 s for inference and tensor handling. A single sample during that run showed 240 MHz at 100% GPU utilization. The unchanged build took only 19.50 s on confirmed AC power. Inference dropped to 13.02 s and overlapping detection dropped from 21.91 s to 4.74 s. Low GPU clocks and slower CPU work explain the delay. The original power source and limit flags were not continuously recorded, so battery throttling, heat and competing load cannot be separated retrospectively. No system power or driver settings changed.

Local SimSwap now runs target mask preparation on the existing landmark thread alongside DirectML, limits DirectML CPU thread spinning and evaluates component thresholds in an array operation. One worker still owns generation and delivery. The Studio adds a battery hint and completion details for inference and sampled NVIDIA graphics clocks. Clock display excludes startup, low utilization and multiple GPUs. No change to model weights, precision, native crop, frame selection or export settings.

### Identical synthetic runs

Windows, i5-12450H, laptop RTX 2050 4 GB, DirectML, SimSwap 512 Balanced. The bundled original.mp4 and result.webp produced 144 replacements at 768 × 768, 24 fps over six seconds, zero skips. Timings below are seconds. Stages overlap.

| Edge run | Generation | Startup | SimSwap | Frames/s |
| --- | ---: | ---: | ---: | ---: |
| Historical | 68.95 | 3.22 | 52.87 | 2.09 |
| Unchanged on AC | 19.50 | 1.63 | 13.02 | 7.39 |
| Intermediate on AC | 25.71 | 2.83 | 14.55 | 5.60 |
| Final on AC | 18.80 | 1.59 | 12.99 | 7.66 |

The intermediate run recorded 14.56 s in detection. CPU work varied substantially. Separate AC benchmarks with one model load and two warm runs measured 20.38 / 17.10 / 17.04 s before and 19.28 / 17.10 / 16.87 s after. Mean warm time fell from 17.07 to 16.99 s, about 0.5%, within observed variation. Model startup fell from 1.83 to 1.38 s in those first runs. The large historical improvement cannot be credited to code alone.

The final run sampled 1,650 MHz at 82% utilization on frame 94. The paired Edge generation time fell 3.6% on AC. One run per build cannot establish a repeatable speedup. The benchmark times apply only to this pair and hardware.

All four Edge masters matched SHA-256 aa6be98126721ed0b083752f0bd47a446b30f74d6c24c65cd71b95d4792cdac9, as did all nine benchmark masters. Every decoded frame and timestamp matched between historical and final, including 0, 2, 2.5, 4 and 5 seconds. The four 1080 × 1080 exports were also byte-identical. Existing gaze and expression limitations remain.

Edge passed refresh, cancellation and retry, preview, download, deletion, restart and recovery. The final export passed disclosure checks on 144 frames, video timestamp error was zero and AAC packets and timestamps were preserved. Both launcher sessions shut down cleanly. Synthetic evidence stays outside the checkout. Local noncommercial preview only. External gates remain pending.

The full Windows rerun passed 240/240 in 189.94 seconds, including unselected-face preservation. The first run encountered a multi-face timeout during an interruption and a float comparison error in a new test. The rerun retained the original timeout and used an absolute tolerance of 0.000001 for the blurred mask test. All eight frontend telemetry tests, Ruff and the Vite production build passed.

## 83. Native 512 mixed precision on the RTX 2050

This Windows local preview can compile an optional, pinned DirectML execution cache from the existing verified SimSwap generator. Both the original and derived hashes must match. The offline builder requires ONNX 1.17.0 and the project runtime 1.24.4. The graph uses FP16 for convolutions and adjacent spatial operations. The identity networks, residuals, normalization and final output use FP32. Converting the entire graph to half precision produced unacceptable errors on a synthetic tensor and was rejected. The installed cache remains private and excluded from version control. The same local research restrictions apply.

The single job worker overlaps independent session initialization and loads the cache by path after streaming verification. This avoids retaining another 132 MiB Python copy. Missing, corrupt or unsupported cache files fall back to the verified original on initialization. Set MORPHIX_SIMSWAP_FP32=1 before starting the app for a full precision comparison. Timing details show the selected precision.

### Measured speed

The test paired public/original.mp4 with public/result.webp at Balanced, 768 × 768, 6 seconds and 24 fps. Hardware was the i5-12450H with 16 GB RAM and RTX 2050 Laptop GPU with 4 GB VRAM, using DirectML on AC power. Startup is included in first generation. The application reports generation separately from source analysis, browser interactions and export. Stages overlap.

The previous FP32 Edge run took 18.80 s and two warm backend runs averaged 16.99 s. The initial mixed-precision prototype took 14.02 s on its first backend generation, then 9.02 and 9.24 s with the sessions resident. These are synthetic backend measurements. The initial mixed Edge run took 23.39 s, including 2.65 s loading, with 14.63 s in CPU detection and 8.35 s in SimSwap. System load varied substantially. A separate GPU detection experiment hit the resource guard at 596 MiB available and 98.5% CPU. A GPU detection retry took 22.42 s, then a DirectML error on the next generation caused CPU fallback. That experimental job was cancelled and no partial video remained. The production render path retains CPU detection.

### Paired Edge runs with the same inputs

Each configuration was tested in its own fresh production launcher and browser profile on AC power. Each submitted three real jobs, with consent confirmed for every generation and a separate download for each result. Configurations ran sequentially with mixed precision first. System load, GPU clocks and thermals varied. No driver or power-plan adjustments were made.

| Edge measurement | Original FP32 | Mixed |
| --- | ---: | ---: |
| First generation | 25.74 s | 19.83 s |
| Model load included above | 3.17 s | 2.37 s |
| Warm run 1 | 21.15 s | 16.16 s |
| Warm run 2 | 20.81 s | 16.00 s |
| Mean warm generation | 20.98 s | 16.08 s |
| Mean warm SimSwap | 13.91 s | 7.39 s |
| Mean warm detection | 11.78 s | 12.15 s |

Warm elapsed time dropped by 23.3% in the paired test. The earlier 18.80 s first generation was faster than the new paired cold run. Its CPU detection took only 4.91 s. The tests do not establish a repeatable sub-10-second browser result.

The final production launcher check after all benchmarks took 19.34 s cold (2.40 s startup, 6.80 s SimSwap and 11.95 s overlapping face detection). It matched the mixed master hash and passed refresh, export cancellation and retry, download, deletion, offline diagnostics and three project restores after restart. Both launches shut down cleanly. All 242 backend tests, eight frontend tests, Ruff and the Vite production build passed. Synthetic evidence remains outside the checkout. Local noncommercial preview only.

### Quality and delivery

All six Edge jobs replaced 144 frames with zero skips. Each precision produced identical hashes across its own three downloads. The FP32 master matched section 82. The mixed master matched the prototype, with SHA-256 f3b773223981a7066cb5f0444da29e092bb84604237233b7b79073efc6c97aed. All timestamps matched. Both exports passed per-frame and disclosure validation, with zero maximum timestamp error and zero measured audio lag at 0, 3 and 5 seconds.

Computed luminance SSIM on all 144 frames using the FP32 face box and paired 96 × 48 eye windows, refreshing positions every 12 frames. Mean similarity was 0.961 for faces and 0.954 for eyes. Average eye Laplacian variance was 219.8 before and 220.9 after. Eye SSIM at 0, 2, 2.5, 4 and 5 seconds was 0.969, 0.954, 0.952, 0.947 and 0.961. The 2.5 s close-up showed similar detail. This measures similarity to the earlier generated output. It cannot certify gaze, identity, realism or unchanged detail on other clips. Minor pixel differences remain.

## 84. CPU detection and landmark timing for SimSwap 512

The same local Edge speed test ran with public/original.mp4 and public/result.webp, 768 × 768, 24 fps, Balanced, on AC power with the i5-12450H, 16 GB and RTX 2050 4 GB. The native 512 DirectML mixed graph and all face, landmark and export resolutions stayed unchanged. Edge requested three new authorized generations and downloaded all three. Times are the worker's generation duration observed for the browser jobs. The first includes model loading. Analysis, browser setup and export are separate.

| Edge measurement | Previous mixed run | CPU changes |
| --- | ---: | ---: |
| First generation | 19.83 s | 9.49 s |
| Included model startup | 2.37 s | 1.07 s |
| First warm generation | 16.16 s | 7.60 s |
| Second warm generation | 16.00 s | 7.91 s |
| Mean warm generation | 16.08 s | 7.76 s |
| Mean warm CPU detection | 12.15 s | 3.41 s |
| Mean warm wait for landmark work | 1.00 s | 0.009 s |
| Mean warm SimSwap | 7.39 s | 5.30 s |
| Skipped frames per generation | 0 | 0 |

These stages overlap. Landmark wait excludes work completed during alignment and inference. The render loop still runs the full 478-point model on selected targets. On this Windows host the OpenCV pool now uses four threads, leaving capacity for MediaPipe, the codec and driver. The single FIFO reuses the portrait landmark model, clearing expression state between jobs. One sorted set of detections now serves portrait validation and identity extraction. Mask and landmark preparation starts before the native 512 warp. No cached output or frame skipping is used.

In an 18-frame standalone timing, two, four and six threads averaged 21.53, 15.61 and 15.44 ms for YuNet. In a separate backend control with the new code, two threads gave 10.48 s cold and 7.96 / 7.98 s warm. Four threads gave 10.38 s cold and 14.05 / 14.02 s warm. Detector time in that four-thread process increased from 3.05 to over 10 s while inference also slowed. A separate earlier four-thread trial recorded 8.23 / 8.03 s warm. Timing is sensitive to machine load and clocks. The earlier and later Edge timings cannot isolate the effect of code alone and the ten-second goal is not guaranteed.

The six browser masters (three previous and three updated) matched the mixed SHA-256 in section 83. All 144 decoded frames matched pixel for pixel with identical timestamps, including 0, 2, 2.5, 4 and 5 seconds. The 1080 × 1080 exports were byte-identical (SHA-256 aeae98f0f266754d2a8dd3e03451e1b907f240dd1a310a5eaf1948659469b4c2). The speed test passed export cancellation, retry, refresh and deletion. All disclosure and timestamp checks passed. Measured audio lag was zero at 0, 3 and 5 seconds. These results apply to this synthetic pair.

The independent Phase 2.8 production launch took 9.959 s for generation including 1.269 s model startup. It recorded 3.640 s detection, 0.021 s waiting for landmarks, 5.595 s SimSwap and zero skips. Its master and export matched the speed test. Both launcher sessions shut down cleanly after refresh, cancellation, export, deletion, diagnostics and three successful project restores. All 244 backend tests, eight frontend telemetry tests, Ruff and the Vite production build passed. Evidence remains private outside the checkout. Local noncommercial restrictions and external release gates are unchanged.
