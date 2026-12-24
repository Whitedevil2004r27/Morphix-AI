# Morphix AI — Project Context

- **Project:** Morphix AI (`New Face. Same Motion.`)
- **Directory:** `C:\path\to\Morphix-AI`
- **Frontend:** React 19, Vite 8, Three.js, Lucide React, IndexedDB (`idb-keyval`), HTML5 Video/Canvas, running on `http://127.0.0.1:5174`
- **Backend:** Python 3.11.9 (`backend/.venv`), FastAPI, Uvicorn, SQLite, PyAV (`libx264` + `aac`), Pillow, OpenCV (`FaceDetectorYN`), MediaPipe (`FaceLandmarker`), ONNX Runtime DirectML (`1.24.4`), running on `http://127.0.0.1:8000`
- **Private Storage:** `%LOCALAPPDATA%\MorphixAI\storage` (`uploads/`, `references/`, `temporary/`, `outputs/`, `metadata.sqlite3`)
- **Verified Models (`backend/models/manifest.json`):**
  - `face_detection_yunet_2023mar.onnx` (MIT, 227 KB)
  - `face_landmarker.task` (Apache-2.0, 3.58 MB)
  - `ghost_1_256.onnx` (converted weight rights unverified, 515 MB)
  - `arcface_converter_ghost.onnx` (converted weight rights unverified, 21 MB)
  - `arcface_w600k_r50.onnx` (InsightFace Non-Commercial Research Only, 174 MB)
- **Target Dev Hardware:** Windows 11 Home 64-bit, Intel Core i5-12450H (8C/12T), 16 GiB RAM, NVIDIA GeForce RTX 2050 4 GiB VRAM (Driver 610.91, DirectX 12 DirectML verified at ~1.96 GiB peak VRAM).
- **Design & Security Principles:** Dark-only cinematic UI; local loopback-only binding; workspace key isolation (`X-Workspace-Key`); explicit consent required for uploads, detection, validation, and generation; mandatory visible & metadata AI-generated content disclosure; never fabricate AI outputs or progress.


## Generation

Studio maps percentages to strict normalized settings through src/api/projects.js. Project snapshots and generation requests use the same Transform contract. JobService runs one worker and reuses verified model sessions. The renderer streams frames, checks track confidence and pose, then runs the swapper and blender. Quality presets and the optional enhancement guard live in backend/app/engine/quality.py. PyAV encodes the labelled MP4. Workspace ownership protects the job and output routes. See [Phase 2.5](backend/PHASE-2.5.md).

## Phase 2.6 delivery

Export Studio uses src/api/exports.js. The workspace key scopes SQLite exports and export_events. ExportRunner shares the generation executor and rechecks project inputs and permissions before publishing private MP4s. A retry starts from the generation master. Export history survives refresh. See [implementation and evidence](backend/PHASE-2.6.md).

## Phase 2.7 local Studio

The hash router lazy-loads Home, Studio, diagnostics and server copies. IndexedDB stores per-workspace drafts, referenced assets and pending job IDs. SQLite owns authorized snapshots, media retention and job history. Editing generation inputs drops the draft's master reference. Compression changes preserve it. New jobs capture the project's transformation values independently of job overrides. The API checks these on preview and export. Analysis shares the worker with rendering and delivery. See [the test report](backend/PHASE-2.7.md).

## Phase 2.8 · Local Research Preview

The foreground Windows supervisor serves a production build on loopback after health verification. SQLite schema 28 links generation to revocable project grants. Expiry and deletion detach affected renders. Browser drafts, server snapshots, externally saved downloads and private backups have different lifetimes. See [the privacy guide](PRIVACY.md).

## Phase 2.7 Extended – Phase 3.1 · Schema 31, Fenced Workers, Dialect Parity & Staging Readiness

SQLite Schema 31 (**34 verified tables**) adds versioned migrations (`029_workspaces_and_quotas.sql`, `030_worker_leases_and_audit.sql`, `031_fencing_and_publication.sql`), automatic verified pre-migration backups, anonymous workspace sessions + suspensions, monotonic fenced leases (`worker_leases` + `worker_lease_fences`) and staged atomic publication (`published_outputs` + `WorkerLeaseGuard.publish_staged_output()`), real distributed `app.worker` job execution, `abuse_reports` + `abuse_report_actions`, portable dialect-extracted repositories (`backend/app/repositories/` + `dialect.py`), dialect-aware `db_adapter.py`, and non-destructive SQLite → PostgreSQL migration CLI (`migrate_pg.py`). Public deployment profile enforces strict server-issued sessions, minimized `/health` responses, blocked `/system/capabilities`, local-only `OperationalMetrics`, digest-bound fail-closed `public_release_eligibility()` + `verify_release_authorization()`, provider-compatible `S3StorageBackend`, and optional fail-closed `RedisRateLimiter`. Loopback private HTTPS staging (`https://127.0.0.1:8443`) and 2-process multi-instance load testing (`52.81 req/s`) verified live. See [FINAL_REPORT.md](FINAL_REPORT.md).
