# Morphix AI — Hybrid Windows RTX 2050 DirectML GPU Worker Verification (Phase 3.3, 3.6 & Fresh Phase 3.7)

**Fresh Phase 3.7 Verification Timestamp:** `2026-12-21T21:09:32Z` (`2026-12-22 02:39 IST`, PostgreSQL-only Distroless backend `sha256:5ba2c3fcb469...`)  
**Previous Phase 3.6 / Phase 3.3 Baselines:** `2026-12-21T20:37:17Z` (`14.72 FPS`) / `2026-12-21` (`13.45 FPS`)  
**Architecture Verified:** Native Windows 11 RTX 2050 DirectML GPU Worker (`DmlExecutionProvider`, `max_workers=1`) connected over private loopback to the **Phase 3.6 hardened 7-container WSL 2 Ubuntu 24.04 staging stack**:
- **PostgreSQL 16.16 (`0`-CVE 2-stage `su-exec`)** (`127.0.0.1:5432`, `sslmode=verify-full` against private CA, TLSv1.3 `TLS_AES_256_GCM_SHA384`, least-privilege `morphix_app` DDL denied)
- **Valkey 8.1.13 (`0`-CVE, `--requirepass`)** (`127.0.0.1:6379`, unauthenticated `PING` rejected with `AuthenticationError`, authenticated `PING` succeeded)
- **VersityGW v1.12.0 (`0`-CVE Go `1.27.5` + `x/net v0.64.0`)** (`127.0.0.1:9000`, private S3 bucket `morphix-private-staging`, unauthenticated GET returns `403 Forbidden`)
- **Nginx `alpine-slim` (`0`-CVE) + 2 Distroless FastAPI Public Replicas (`SHELL_EXISTS=False`, `read_only: true`)** (`https://127.0.0.1:8443`, **`MORPHIX_PUBLIC_AI_ENABLED=false` maintained throughout!**)

> **Strict Separation of Profiles & CI Transparency:** The public-profile staging API (`backend-1`, `backend-2`) remained **100% fail-closed (`ai_available=false`, HTTP `503` on `/api/v1/detections`)** throughout this verification. Because hybrid GPU execution runs natively on Windows RTX 2050 outside headless `verify-release.ps1`, `hybrid_gpu_verification` remains explicitly marked `SKIPPED` inside `verify-release.ps1` and is recorded with its own dated verification evidence here.

---

## 1. Fresh Phase 3.7 vs. Historical Phase 3.6 / Phase 3.3 15-Step Lifecycle Comparison

| Step | Stage | Phase 3.6 Historical | **Phase 3.7 Fresh (`2026-12-21T21:09:32Z`, PG-Only Distroless + Go 1.27.5 S3)** |
|---:|---|---|---|
| **1** | Anonymous Session & Project Creation | PASS | **PASS** (`POST https://127.0.0.1:8443/api/v1/session` + `/projects`, HttpOnly/Secure/SameSite=Strict + CSRF) |
| **2** | Anonymous Workspace Authorization | PASS (`ae2b8757c1f1`) | **PASS** (`owner_hash_prefix=8db6d78d8303`) |
| **3** | Private Media Upload (Go `1.27.5` VersityGW S3 + PG 16) | PASS (`365.3 ms`) | **PASS** (`244.5 ms`, synthetic `public/original.mp4` + `public/result.webp`) |
| **4** | Private S3 Object Retrieval (Windows Worker) | PASS (`62.1 ms`) | **PASS** (`74.5 ms`, exact SHA-256 verified) |
| **5** | Fenced Worker Lease Acquisition (PG 16) | PASS (`fence_token=1`) | **PASS** (`worker_id=win-rtx2050-dml-1`, `fence_token=1`) |
| **6** | **Real RTX 2050 DirectML GPU Execution** | PASS (`48/48`, `14.72 FPS`, `3.26 s`) | **PASS** (`DmlExecutionProvider`, **`48/48` replaced, `0` skipped, `14.68 FPS` in `3.27 s`**) |
| **7** | Lease Heartbeat Renewal | PASS | **PASS** (`renewed=true` on live PG 16) |
| **8** | Progress & Event Reporting | PASS (`22` updates) | **PASS** (`22` live PG 16 `generation_jobs` & `generation_events` updates) |
| **9** | Output Staging | PASS (`331,748 B`) | **PASS** (`331,748 B`, visible + metadata AI disclosure, `sha256:d6743420...`) |
| **10** | Consent & Session Revalidation | PASS | **PASS** (`require_generation_grant=true` verified on PG 16) |
| **11** | Monotonic Fenced Atomic Publication | PASS (`published`, `fence=1`) | **PASS** (`state=published`, `fence_token=1`) |
| **12** | Private Output S3 Storage & Unauth Denial | PASS (`403`) | **PASS** (Go `1.27.5` VersityGW unauthenticated HTTP GET returned **`403 Forbidden`**) |
| **13** | 480p H.264/AAC Export Execution | PASS (`136,377 B`) | **PASS** (`136,377 B`, audio + AI disclosure preserved, uploaded to private S3) |
| **14** | Authorized Download Integrity | PASS (`sha256_match=true`) | **PASS** (`136,377 B`, `sha256_match=true`) |
| **15** | Clean Teardown & Cleanup | PASS (`4` S3 objs, session revoked) | **PASS** (`4` S3 objects removed, synthetic session revoked, PG test rows & temp dir deleted) |

---

## 2. Historical Live Staging Security Controls (14/14 PASS)

The retained file and its phase field say 3.6. Its timestamp (2026-12-21 21:09:32 UTC), 48/48 frames and 14.68 FPS match the Phase 3.7 record above. The artifact alone cannot identify the image. The 14 recorded checks ran against the Distroless backend + Go `1.27.5` VersityGW + PostgreSQL 16 `su-exec` TLS + Valkey 8 `--requirepass` stack (`%TEMP%\morphix-p36-bench\hybrid_and_security_p36.json`):
1. `health_minimized_and_ai_fail_closed` (`ai_available=false`, `public_release_eligible=false`) — **PASS**
2. `security_headers` (CSP, `nosniff`, `DENY`, `no-referrer`, HSTS, `no-store`) — **PASS**
3. `capabilities_restricted_403` (`403`) — **PASS**
4. `forged_workspace_key_rejected` (`401`) — **PASS**
5. `cookie_flags_httponly_secure_samesite_strict` — **PASS**
6. `csrf_missing_token_rejected` (`403`) — **PASS**
7. `bola_cross_workspace_blocked` (`404`) — **PASS**
8. `public_ai_endpoint_blocked_503` (`503`) — **PASS**
9. `sqli_probe_blocked` (`422`) — **PASS**
10. `untrusted_cors_origin_blocked` (`403`) — **PASS**
11. `malformed_media_and_traversal_rejected` (`415`) — **PASS**
12. `session_revocation_blocks_replay` (`401`) — **PASS**
13. `postgresql_verify_full_tls_and_least_privilege` (TLSv1.3 `TLS_AES_256_GCM_SHA384`, `ddl_denied_for_morphix_app=true`) — **PASS**
14. `valkey_8_requirepass_and_ping` (`unauth_rejected=true`, `auth_ping=true`) — **PASS**

---

## 3. Operational Boundaries Confirmed

- **Single-GPU Concurrency:** Enforced (`max_workers=1`) on the 4 GiB RTX 2050.
- **No DirectML in Linux Containers:** DirectML executes natively on Windows 11 while WSL 2 Linux containers run the stateless Distroless API, PostgreSQL 16, Valkey 8, Go `1.27.5` VersityGW S3, and maintenance workers.
- **Clean `backend/.venv`:** Optional PostgreSQL/Valkey/S3 client drivers load from `%TEMP%\morphix-hybrid-drivers` so `backend/.venv` remains 100% single-OpenCV verified.
