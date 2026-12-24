# Morphix AI v1.0.0 — Local Research Preview

**New Face. Same Motion.**

A free, login-free, local-first application for authorized, selected-face video replacement. The React Studio runs on loopback alongside a FastAPI service (local SQLite by default, with live PostgreSQL 16 + private S3 + Valkey staging support). It analyzes source video, maps approved portraits to explicit tracks, renders an AI-labelled MP4 while preserving original timestamps and audio, and plays synchronized comparisons. Included portraits and sample videos are synthetic.

> **Local noncommercial research only (`EXTERNAL_GATES_PENDING`).** Pretrained model weights are excluded from the repository. InsightFace weights restrict use and converted GHOST/SimSwap rights remain unverified. Do not deploy publicly or commercially. Obtain explicit permission for the specific transformation from everyone depicted. Fraud, harassment, unauthorized identity use, deceptive impersonation, and nonconsensual intimate content are prohibited.

---

## Current Status

- **Application License:** Apache-2.0 ([LICENSE](LICENSE), [NOTICE](NOTICE)) — governs application source code separately from third-party AI model weights.
- **Release Lifecycle:** `EXTERNAL_GATES_PENDING` — **8 local engineering gates `PASSED`** (including `G10` container vulnerability scanning with `0` CRITICAL / `0` HIGH CVEs across all 5 images and copied runtime libraries). External prerequisite gates `G02`, `G07`, `G11`, `G12`, `G13`, and `G14` remain open; public AI processing stays fail-closed (`MORPHIX_PUBLIC_AI_ENABLED=false`).
- **Database & Runtime:** Schema 31 across local SQLite (34 tables) and TLS-verified PostgreSQL 16 (32 tables), anonymous 256-bit workspace isolation, fenced single-worker execution (`detection`, `generation`, `export`, `maintenance`), and `MXBK02` AES-256-GCM + scrypt backup/restore.

---

## Quick Start (Local Windows)

Follow the [Windows setup and model guide](backend/README.md) for Python 3.11, Node 24, dependencies, and local weights. From the repository root, double-click **`start-morphix.cmd`** or run:

```powershell
.\check-system.ps1
.\start-morphix.ps1
```

Keep the window open. The launcher verifies installed packages, model checksums, free disk space, and both ports (`127.0.0.1:5174` frontend, `127.0.0.1:8000` backend), builds the browser bundle, checks backend health, and opens [Morphix AI](http://127.0.0.1:5174/). Pass `-NoBrowser` to skip opening a tab.

To stop cleanly (waits for active work without killing unrelated processes):

```powershell
.\stop-morphix.ps1
```

You can also press `Ctrl+C` in the foreground launcher. Use the same browser profile and exact origin when reopening drafts.

### Optional Staging & Release Verification

```powershell
.\check-staging.ps1
.\start-staging.ps1
.\stop-staging.ps1
.\verify-release.ps1 -Mode Local|Staging|Security|Release -RunTrivy
```

---

## Verification & Testing

Run checks from the repository root:

```powershell
# Backend lint
.\backend\.venv\Scripts\ruff.exe check backend\app backend\tests

# Backend tests (pythonpath = ["."] is configured in backend/pyproject.toml)
.\backend\.venv\Scripts\python.exe -m pytest -c backend\pyproject.toml backend\tests -q

# Frontend telemetry unit tests
node --test src\processingTelemetry.test.mjs

# Production frontend build
npm.cmd run build
```

---

## Studio Walkthrough

1. **Home & Story:** Switch portraits on [Home](http://127.0.0.1:5174/) or open **Watch Transformation**. The six scenes use synthetic artwork, modeled depth, and synchronized sample clips. Without WebGL, portrait controls fall back to still images.
2. **Try a Sample or Upload Media:** Open [Studio](http://127.0.0.1:5174/#studio) and choose **Try synthetic sample**, or go to **My Projects → New project** and drop a local video into Media. Confirm permission and run face analysis.
3. **Assign & Validate:** Explicitly select an authorized face track, attach a portrait, renew permission, and validate. If a portrait contains multiple faces, select the intended face index.
4. **Configure & Generate:** Choose **Fast**, **Balanced**, or **High Quality** (High Quality adds optional local restoration with a per-crop identity check). Check the listed face assignments when approving generation. Review the full comparison before downloading — skipped frames retain the original content.
5. **Playback Shortcuts:** When focus is outside a control: `Space` plays/pauses, `←`/`→` steps frames, `M` mutes, `L` loops, and `C` switches comparison views. Source PTS uses the uploaded packet index when available; waveforms decode in the browser below 80 MB and 10 minutes.
6. **Drafts vs. Server Copies:** Drafts autosave in IndexedDB (wait for **Saved locally** before closing; permission clears on reopen). **Save server copy** and generation create separate **server project snapshots** (SQLite locally, PostgreSQL 16 in staging) sharing uploaded assets and their original expiry. Clearing browser data loses the anonymous workspace key.
7. **Export:** After generation, open **Export** and choose `Original`, `480p`, `720p`, or `1080p` and `Standard`, `High`, or `Maximum` quality. Confirm permission and select **Export MP4**. `Original` at `High` with unchanged audio copies the master directly; other combinations re-encode from the completed render.

---

## Recent Hardening & Quality Updates

- **Proxy & API security:** Replaced `$proxy_add_x_forwarded_for` with `$remote_addr` in `deploy/nginx.conf` and switched `client_ip()` to right-to-left parsing; escaped `morphix_app` password creation in `deploy/postgres-init-roles.sh`; hid `/docs` and `/openapi.json` in `public` mode; rate-limited `POST /api/v1/workspace/cleanup`; captured optional workspace ownership on `POST /api/v1/reports`.
- **Reliability & worker safety:** Added `on_lease_lost` cooperative abort handling in `WorkerLeaseGuard` / `app.worker`; fixed full-video (`end === null`) job revalidation in `main.jsx`; isolated per-track thumbnail failures during draft restore; standardized low-disk errors to HTTP `507`; added `pythonpath = ["."]` to `backend/pyproject.toml`.
- **Performance:** Added stat-keyed `verified_digest()` caching for repeated MP4 `Range` reads; debounced active-job IndexedDB autosave; backed off `/workspace` polling when idle or hidden.
- **UI/UX & accessibility:** Updated outdated Features page copy; replaced hardcoded SQLite snapshot labels with backend-neutral wording; null-guarded diagnostics JSON export; added missing `alt` attributes, controlled sort `<select>`, and safe scroll math in `Home.jsx`.

---

## Source Layout

| Path | Responsibility |
| --- | --- |
| `main.jsx` | Routing, projects list, drafts autosave, preview revalidation, preferences |
| `Home.jsx`, `Face.jsx`, `scene.js` | Landing page, interactive 3D portrait, Features page |
| `Studio.jsx`, `Player.jsx` | Upload, detection, portrait assignment, generation, comparison player, timeline, export |
| `src/` | API client (`src/api/`), IndexedDB drafts (`src/drafts.js`), `ServerCopies.jsx`, `StudioTools.jsx`, telemetry helpers |
| `backend/app/` | FastAPI routes (`api/`), services (`services/`), repositories (`repositories/`), AI/video engine (`engine/`), fenced worker (`worker.py`), operator CLI (`admin.py`) |
| `deploy/` | Hardened Dockerfiles (including PG-only Distroless backend), `docker-compose*.yml`, `nginx.conf`, PG role initialization |

Run `npm run samples` only to rebuild the included MP4 samples from the two synthetic WebP portraits.

---

## Documentation Index

### Overview, Legal & Release Governance
[FINAL_REPORT.md](FINAL_REPORT.md) · [LICENSE](LICENSE) · [NOTICE](NOTICE) · [RELEASE_NOTES.md](RELEASE_NOTES.md) · [PRIVACY.md](PRIVACY.md) · [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) · [CONTRIBUTING.md](CONTRIBUTING.md) · [MODEL_LICENSES.md](MODEL_LICENSES.md) · [14-gate registry](docs/RELEASE_GATE_REGISTRY.json) · [Release lifecycle](docs/RELEASE_LIFECYCLE.md) · [Release checklist](docs/RELEASE_CHECKLIST.md) · [Local CI pipeline](docs/LOCAL_CI_PIPELINE.md)

### Security & Operations
[SECURITY.md](SECURITY.md) · [Security audit](docs/SECURITY_AUDIT.md) · [Internal security assessment](docs/INTERNAL_SECURITY_ASSESSMENT.md) · [External pentest scope](docs/EXTERNAL_SECURITY_TEST_SCOPE.md) · [Security assessment workflow](docs/SECURITY_ASSESSMENT_SUBMISSION_WORKFLOW.md) · [External submission tracker](docs/EXTERNAL_SUBMISSION_TRACKER.md) · [Release authorization security](docs/RELEASE_AUTHORIZATION_SECURITY.md) · [Cryptographic review](docs/CRYPTOGRAPHIC_SECURITY_REVIEW.md) · [Anonymous sessions](docs/ANONYMOUS_SESSIONS.md) · [Container security](docs/CONTAINER_SECURITY_REPORT.md) · [Container CVE report](docs/CONTAINER_VULNERABILITY_REPORT.md) · [Container remediation](docs/CONTAINER_REMEDIATION_REPORT.md) · [Supply-chain security](docs/SUPPLY_CHAIN_SECURITY.md) · [Abuse response](docs/ABUSE_RESPONSE.md) · [Incident response](docs/INCIDENT_RESPONSE.md) · [Backup & recovery](docs/BACKUP_RECOVERY.md) · [Media backup & recovery](docs/MEDIA_BACKUP_RECOVERY.md) · [Distributed PG+S3 recovery](docs/DISTRIBUTED_BACKUP_RECOVERY.md)

### Architecture, Infrastructure & Performance
[Database architecture](docs/DATABASE_ARCHITECTURE.md) · [Database parity](docs/DATABASE_PARITY_REPORT.md) · [PostgreSQL integration](docs/POSTGRESQL_INTEGRATION.md) · [Redis/Valkey integration](docs/REDIS_INTEGRATION.md) · [Object storage](docs/OBJECT_STORAGE.md) · [Worker architecture](docs/WORKER_ARCHITECTURE.md) · [Distributed worker verification](docs/DISTRIBUTED_WORKER_VERIFICATION.md) · [Publication crash recovery](docs/PUBLICATION_RECOVERY_REPORT.md) · [Hybrid worker architecture](docs/HYBRID_WORKER_ARCHITECTURE.md) · [Hybrid GPU verification](docs/HYBRID_GPU_VERIFICATION.md) · [GPU optimization](docs/GPU_OPTIMIZATION_REPORT.md) · [Sustained GPU performance](docs/GPU_SUSTAINED_PERFORMANCE.md) · [Extended video benchmarks](docs/EXTENDED_VIDEO_BENCHMARKS.md) · [Processing time estimation](docs/PROCESSING_TIME_ESTIMATION.md) · [Infrastructure installation](docs/INFRASTRUCTURE_INSTALLATION.md) · [Live infrastructure verification](docs/LIVE_INFRASTRUCTURE_VERIFICATION.md) · [Infrastructure failure tests](docs/INFRASTRUCTURE_FAILURE_TESTS.md) · [Staging deployment](docs/STAGING_DEPLOYMENT.md) · [Staging capacity](docs/STAGING_CAPACITY_REPORT.md) · [Self-hosting guide](docs/SELF_HOSTING.md) · [Public deployment](docs/PUBLIC_DEPLOYMENT.md) · [Public beta operations](docs/PUBLIC_BETA_OPERATIONS.md) · [Public beta capacity](docs/PUBLIC_BETA_CAPACITY.md) · [Free hosting research](docs/FREE_HOSTING_RESEARCH.md) · [Operating costs](docs/OPERATING_COSTS.md) · [Grant drafts](docs/GRANT_APPLICATION_DRAFTS.md)

### Models & Quality
[Model provenance register](docs/MODEL_PROVENANCE_REGISTER.md) · [Model alternatives](docs/MODEL_ALTERNATIVES_REPORT.md) · [Model licensing inquiries](docs/MODEL_LICENSING_INQUIRIES.md) · [Model strategy](docs/MODEL_STRATEGY.md) · [Model clearance status](docs/MODEL_CLEARANCE_STATUS.md) · [Model permission tracker](docs/MODEL_PERMISSION_TRACKER.md) · [Clean-room model plan](docs/CLEAN_ROOM_MODEL_DEVELOPMENT.md) · [Geometric compositing feasibility](docs/GEOMETRIC_COMPOSITING_FEASIBILITY.md) · [Real-world media guide](docs/REAL_WORLD_MEDIA_COLLECTION.md) · [Real-world quality status](docs/REAL_WORLD_QUALITY_REPORT.md)

### Phase Reports
[Phase 2.5](backend/PHASE-2.5.md) · [Phase 2.6](backend/PHASE-2.6.md) · [Phase 2.7](backend/PHASE-2.7.md) · [Phase 2.8](backend/PHASE-2.8.md) · [Phase 2.9](backend/PHASE-2.9.md) · [Phase 3.0](backend/PHASE-3.0.md) · [Phase 3.1](backend/PHASE-3.1.md) · [Phase 3.2](backend/PHASE-3.2.md) · [Phase 3.3](backend/PHASE-3.3.md) · [Phase 3.4](backend/PHASE-3.4.md) · [Phase 3.5](backend/PHASE-3.5.md) · [Phase 3.6](backend/PHASE-3.6.md) · [Phase 3.7](backend/PHASE-3.7.md)
