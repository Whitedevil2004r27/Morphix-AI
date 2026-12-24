# Morphix AI — Deployment-First Strategy & Plan

**Budget Constraint:** Strict **₹0 / \$0** (no credit card surprises, no paid subscriptions)  
**Repository:** `https://github.com/Whitedevil2004r27/Morphix-AI.git`  
**Strategy:** Establish a secure, private, hosted **control-plane staging environment** before adding new features, while keeping **GPU AI inference strictly local** on Windows RTX 2050 and **public AI strictly disabled** (`MORPHIX_PUBLIC_AI_ENABLED=false`).

---

## 1. Status Legend

| Tag | Meaning |
| --- | --- |
| **VERIFIED** | Directly tested in this repository or confirmed from official primary sources |
| **PROPOSED** | Local configuration/template prepared; requires owner approval before provisioning |
| **BLOCKER** | Technical, legal, or budget constraint preventing live activation right now |
| **UNTESTED** | Not yet exercised against live external cloud services |

---

## 2. Deployable Service Inventory (From Actual Repository)

| Service | Source / Dockerfile | Dependencies | Local Mode | Hosted ₹0 Staging Role |
| --- | --- | --- | --- | --- |
| **Frontend (React 19 + Vite 8 SPA)** | `main.jsx`, `Studio.jsx`, `Player.jsx`, `Home.jsx`, `deploy/Dockerfile.frontend` | Node 24 (build only), static assets | `127.0.0.1:5174` via `local_launcher.py` | **Cloudflare Pages** (static SPA, ₹0, no card) behind **Cloudflare Access** for private staging |
| **Backend Control Plane (FastAPI)** | `backend/app/main.py`, `deploy/Dockerfile.backend` (Distroless PG-only) | Python 3.11, `fastapi`, `psycopg[binary]`, `redis`, `cryptography`, `boto3` *(currently also imports `cv2`, `av`, `onnxruntime`)* | `127.0.0.1:8000` (SQLite + DirectML) | **Render Free Web Service** (₹0, no card, 512 MB RAM) **AFTER** control-plane dependency split (**BLOCKER**, see §4) |
| **PostgreSQL 16 Database** | `backend/app/models/postgres_schema.sql`, `backend/app/migrate_pg.py`, `deploy/Dockerfile.postgres` | Schema 31 (32 PG tables), `morphix_migrator` + `morphix_app` roles | SQLite 34 tables (default local) | **Neon PostgreSQL Free** (₹0, no card, 1 GB, 100 CU-hrs/mo, TLS `sslmode=verify-full`) |
| **Rate Limiter / Coordination (Redis/Valkey)** | `backend/app/services/abuse_service.py` (`RedisRateLimiter`), `deploy/Dockerfile.valkey` | Lua sliding window, fail-closed `503` on outage | In-memory limiter | **Upstash Redis Free** (₹0, no card, 250 MB, 500K commands/mo, `rediss://`) |
| **Private Object Storage (S3)** | `backend/app/services/storage_backend.py`, `deploy/Dockerfile.s3` (VersityGW) | Private bucket, zero public URLs, `DeleteObject`, `MXBK02` backups | Local filesystem (`%LOCALAPPDATA%\MorphixAI\storage`) | **Deferred / Local-only** — Cloudflare R2 requires a payment card on file (**BLOCKER** under no-card ₹0 policy) |
| **AI Inference Worker (GPU)** | `backend/app/worker.py`, `backend/app/engine/*` | YuNet, MediaPipe, ArcFace R50, GHOST 1.0, SimSwap 512, RTX 2050 DirectML | Local Windows (`start-morphix.ps1`) | **STRICTLY LOCAL** — no free legal cloud GPU hosting exists; public AI remains disabled |
| **Maintenance Worker** | `python -m app.worker --role maintenance` | DB lease reclamation, expired workspace purge, storage sweep | Lifespan janitor thread inside FastAPI | Scheduled job / cron hook once external DB is attached |

---

## 3. Target Architecture (Hybrid ₹0 Private Staging)

```text
Authorized Tester (Private Staging Only — Cloudflare Access / Zero-Trust Gate)
        │
        ▼  HTTPS (TLS 1.2/1.3)
[ Cloudflare Pages — Vite React SPA ]  (₹0, no card, unlimited static bandwidth)
        │  /api/v1/* (HTTPS, strict CORS + SameSite/CSRF or same-origin proxy)
        ▼
[ Render Free Web Service — FastAPI Control Plane ]  (₹0, no card, 512 MB RAM)
        │  MORPHIX_DEPLOYMENT_PROFILE=public
        │  MORPHIX_PUBLIC_AI_ENABLED=false  (fail-closed HTTP 503 on AI routes)
        │  MORPHIX_STRICT_SESSIONS=true, Secure/HttpOnly/SameSite=Strict cookies
        ├──► [ Neon PostgreSQL Free ]  (1 GB, TLS sslmode=verify-full, morphix_app role)
        └──► [ Upstash Redis Free ]    (250 MB, 500K cmds/mo, rediss://, fail-closed)

--- AIR-GAPPED / LOCAL ONLY (NEVER EXPOSED PUBLICLY) ---
[ Windows Laptop — RTX 2050 DirectML Studio ]
        ├── start-morphix.ps1 (127.0.0.1:5174 + 127.0.0.1:8000)
        ├── SQLite Schema 31 + Local private media storage
        └── Local pretrained AI model weights (5 checksum-verified files)
```

---

## 4. Critical Deployment Blockers & Required Work Before Live Cloud Hosting

1. **RESOLVED (Phase 1) — 512 MB RAM Free-Tier Fit:**
   - **Verified:** The full Distroless backend (`deploy/Dockerfile.backend`, `1.32 GB`) bundles `opencv`, `mediapipe`, `onnxruntime`, and `av`.
   - **Implemented:** Added dedicated lightweight entrypoint [`backend/app/control_plane.py`](backend/app/control_plane.py), [`backend/requirements-control-plane.txt`](backend/requirements-control-plane.txt), and [`deploy/Dockerfile.control-plane`](deploy/Dockerfile.control-plane) with **zero** `cv2`/`av`/`mediapipe`/`onnxruntime`/`matplotlib`/`sympy` imports (`SLIM_CONTROL_PLANE_ZERO_HEAVY_IMPORTS_OK`). All local Windows Studio / DirectML AI code in `app.main:app` remains untouched.
2. **BLOCKER — Same-Origin API Proxy vs. Cross-Origin Cookies:**
   - **Verified:** In `deployment_profile=public`, `session_cookie_samesite=strict` and `session_cookie_secure=true` are enforced. Hosting frontend on `*.pages.dev` and backend on `*.onrender.com` puts them on different sites (`SameSite=Strict` cookies will **not** be sent cross-site).
   - **Proposed Fix:** Route `/api/v1/*` through a same-origin Cloudflare Pages Function proxy (or custom domain subdomains `app.<domain>` + `api.<domain>` under the same parent site), or use header-based `X-Workspace-Key` (`session_cookie_enabled=false`) in staging until a domain is configured.
3. **BLOCKER — Card-Free Private S3 Object Storage:**
   - **Verified:** Cloudflare R2 offers `10 GB` / `0` egress free tier **but requires a payment card on file** to activate.
   - **Impact:** Media uploads/downloads in hosted staging cannot be durably shared across replicas without a card or grant-funded S3 bucket. Keep `MORPHIX_STORAGE_BACKEND=local` for control-plane testing only and keep real media processing on local Windows Studio.
4. **BLOCKER — Full S3 Wiring in API Paths (`BUG-03` from Audit):**
   - **Verified:** `api/media.py`, `api/jobs.py`, `api/exports.py`, and `media_service.py` still use local filesystem helpers (`path_for`/`output_path`) directly rather than `app.state.storage_backend`.
5. **BLOCKER — External Public Release Gates (`G02`, `G07`, `G11`, `G12`, `G13`, `G14`):**
   - **Verified:** Per [docs/RELEASE_GATE_REGISTRY.json](docs/RELEASE_GATE_REGISTRY.json), `G02` (model weight licensing), `G07` (consented adult real-world quality), `G11` (external pentest), `G12` (24h human moderation), `G13` (sustainable public hosting/funding), and `G14` (offline Ed25519 owner authorization) remain open. **Public AI stays disabled.**

---

## 5. Phased Execution Plan

| Phase | Scope | Approval Needed? | Status |
| --- | --- | --- | --- |
| **Phase 0 (Local Prep)** | CI workflow (`.github/workflows/ci.yml`), env templates (`.env.staging.example`, `.env.production.example`), 6 strategy docs, local security/build/test checks | No (local files only) | **READY / DONE** |
| **Phase 1 (Control-Plane Slim)** | Dedicated `backend/app/control_plane.py`, `backend/requirements-control-plane.txt`, `deploy/Dockerfile.control-plane` (zero `cv2`/`av`/`mediapipe`/`onnxruntime` imports), and `test_control_plane.py` | No (local code only) | **VERIFIED & DONE** |
| **Phase 2 (External ₹0 Provisioning)** | Create free Neon PG, Upstash Redis, Render Free Web Service, Cloudflare Pages + Access private staging gate; apply `postgres_schema.sql` & `morphix_app` role | **Explicit Approval Required** | **PENDING** |
| **Phase 3 (Smoke & Fail-Closed Tests)** | Verify `/api/v1/health`, anonymous session CRUD, rate limiting (`429`), Redis outage fail-closed (`503`), AI routes blocked (`503`), TLS, CSP/HSTS headers, backup/restore drill | **Explicit Approval Required** | **PENDING** |
| **Phase 4 (CI/CD Automation)** | Enable GitHub Environment `staging` protection + secrets, deploy on push to `staging`, automated smoke checks + rollback runbook | **Explicit Approval Required** | **PENDING** |
| **Phase 5 (Production Readiness)** | Clear `G02`, `G07`, `G11`, `G12`, `G13`, `G14` before ever setting `MORPHIX_PUBLIC_AI_ENABLED=true` | **Explicit Owner Ed25519 Signature** | **BLOCKED** |

---

## 6. Explicit Approval Gate

No external cloud accounts, databases, services, domains, Git pushes, or payment methods have been created or modified. Approve **Phase 1** (slim control-plane image + lazy imports) and/or **Phase 2** (provisioning Neon + Upstash + Render + Cloudflare Pages under ₹0 no-card tiers) before proceeding.
