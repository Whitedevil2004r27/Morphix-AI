# Phase 2.1 delivery • 14 December 2026

The active project is C:\path\to\Morphix-AI. FastAPI and Vite run on loopback ports 8000 and 5174. The existing browser editor remains usable without the backend. See the [Windows guide](README.md) for the tested commands.

## 1. Verified hardware and environment

| Item | Observed on this machine |
|---|---|
| Windows | Windows 11 Home Single Language x64, 10.0.26300 |
| CPU | Intel Core i5-12450H, 8 physical cores, 12 logical processors |
| RAM | 15.65 GiB visible, about 4.03 GiB available at inspection |
| Disk | C drive had 14.33 GiB available before installation and about 14.06 GiB at final check |
| Graphics | Intel UHD Graphics and NVIDIA GeForce RTX 2050, 4096 MiB VRAM with 3962 MiB free at check |
| NVIDIA | Driver 610.91, compute capability 8.6, CUDA UMD 13.3 reported by nvidia-smi |
| Compute | No nvcc on PATH. No inference runtime was installed or benchmarked. Phase 2.1 uses CPU. |
| Python | Launcher listed 3.9, 3.11, 3.12.13, 3.14 and two 3.15 prereleases. Default python was 3.14.3. Isolated backend uses 3.11.9. |
| Media | No FFmpeg or ffprobe on PATH. Existing npm FFmpeg is N-92722-gf22fcd4483. Backend uses PyAV with bundled libavcodec 62.28.103, independent of that executable. |
| Frontend | Node 24.14.0, React and React DOM 19.3.1, Vite 8.4.2, Three 0.187.0, idb-keyval 6.3.0, Lucide 1.91.0, Inter 5.3.2, Sharp 0.35.6, Prettier 3.10.2, FFmpeg installer 1.1.0. npm listed three optional transitive entries as extraneous. No frontend dependencies changed. |

## 2–4. Architecture, files and dependencies

- Added backend/app/main.py, config.py and database.py for startup, errors, request IDs, JSON logs, storage, cleanup, CORS and SQLite transactions. The private runtime directory intentionally lives outside the frontend root.
- Added backend/app/api/{health,media,projects,detection,jobs,exports}.py, schemas/contracts.py, models/schema.sql, utils/access.py and services/{media_service,project_service,job_service}.py.
- Added engine/device.py and interface-only detector.py, tracker.py, swapper.py, blender.py and renderer.py. Python packages include __init__.py files.
- Added backend/tests/test_foundation.py, requirements.txt, pyproject.toml, .gitignore, .env.example, README.md and this report. The virtual environment, caches and local verification logs are development artifacts.
- Added src/api/{client,media,projects,detection,jobs,exports}.js, src/ServerCopies.jsx, root .env.example and vite.config.js. The client supports AbortSignal, JSON, multipart, file retrieval, structured API errors and health checks.
- Changed Studio.jsx to preserve the workflow review and export configuration while replacing the prior timed simulation with a real optional server save. Updated main.jsx for the disclosure, server copy list, restore and deletion. Updated root README.md and .gitignore. Rebuilt dist. The homepage, 3D scene, player, CSS and original media assets were unchanged.
- Installed FastAPI 0.168.0, Uvicorn 0.56.0, Starlette 1.10.0, Pydantic 2.14.4, pydantic-settings 2.16.4, python-multipart 0.0.34, Pillow 13.0.0, PyAV 18.1.1, psutil 7.2.2, pytest 9.2.0, httpx2 2.18.1, HTTPX 0.29.0 and Ruff 0.17.7. All installed package versions are pinned in [requirements.txt](requirements.txt).

## 5. API inventory

All paths have prefix /api/v1. Use X-Workspace-Key for the private routes. Health, capabilities and documentation are accessible on loopback without a workspace key.

| Method | Path | Behavior |
|---|---|---|
| GET | /health, /system/capabilities | Database readiness, device information and actual feature support |
| POST | /media?kind=video or reference | Single multipart file, X-Consent true, 201 with metadata and UUID |
| GET | /media/{id} | Metadata or private bytes with ?content=true, including range requests |
| DELETE | /media/{id} | Detach and delete, 204 |
| POST, GET | /projects | Create or list with limit and offset |
| GET, PATCH, DELETE | /projects/{id} | Read, update including partial nested settings, or remove and clean unshared files |
| POST | /detections, /jobs, /exports | Validated future submissions with explicit consent, 501 |
| GET | /jobs/{id}, /jobs/{id}/events, /exports/{id} | Reserved status and event contract, 501 |
| POST | /jobs/{id}/cancel | Reserved cancellation with optional reason, 501 |

Interactive schemas are in [Swagger](http://127.0.0.1:8000/docs). Errors use an error object with code, message, fields and request_id. Invalid requests may fail validation before the 501 boundary. There are no fabricated job IDs, percentages, generated media or downloadable renders.

## 6. Database and migration

[SQLite schema](app/models/schema.sql) uses foreign keys and write transactions. Nine tables cover projects, media, reference_photographs, face_assignments, transformation_configs, export_configs, consent_records, jobs and job_events. Project and media owners are checked against a hash of the workspace capability. UUIDs identify objects, timestamps use UTC, and events use an increasing sequence. Media bytes remain on disk. Numeric settings are strict values in [0,1], boolean switches are strict, defaults are materialized, and the AI disclosure flag must remain true. The supported transformation field list is currently empty.

Worker-side code validates queued → validating → detecting → tracking → processing → rendering → completed. Failed and cancelled states are terminal. Frame progress, cancellation requests and ordered events are persisted transactionally. No service currently consumes a queue. Progress reporting will require an authenticated event stream and recovery policy.

Old IndexedDB rows are unchanged. Explicit copy uploads only selected assets and maps UI percentages, labels and export defaults into stable fields. Server snapshots use media UUIDs and placeholder sample track IDs. Reopen reconstructs browser files without overwriting an existing IndexedDB row. Future automatic synchronization should add a versioned local-to-server ID mapping after successful upload, detect revisions, support retry and rollback, and retain the original draft until the user confirms migration. Avoid automatic upload of historical files.

## 7–9. Validation results

- 32 pytest tests passed in 8.33 seconds, with no warnings on the final run. Ruff and pip check passed. The initial Windows CPU name was empty and now resolves from the Windows processor registry entry. The Starlette test client warning was resolved by installing httpx2.
- Synthetic JPEG, PNG, WebP, MP4, MOV and WebM passed. File contents determined media type even with misleading names and MIME headers. Unsupported, damaged, empty, oversize and chunked oversize cases were rejected. Size-limit tests used lower configured thresholds instead of transferring a 500 MiB file.
- Tests also covered startup, docs, system capabilities, remote peer rejection, CORS, isolated workspaces, path safety, retention, defaults, configuration errors, consent, project CRUD, shared assets, range retrieval, job state transitions, cancellation and all 501 endpoints.
- Live PowerShell submitted the bundled MP4 and WebP, created a project, listed it, updated identity strength to 0.8, retrieved it and deleted it. Video metadata showed 1,418,633 bytes, 768 × 768, six seconds, 24 fps and audio.
- The browser round trip used a separate synthetic QA project. The restored video, portrait, 0.04-second trim and 84% strength were present, with consent cleared. Deletion succeeded. Checked compact controls and desktop layout with no logged browser errors. No full visual regression suite exists.
- Vite production build passed in 1.80 seconds. Main bundle 272.94 kB, 87.17 kB gzip. Lazy scene 532.93 kB, 132.44 kB gzip. Existing bundle-size and Lucide module-directive warnings remain.

## 10. Limits

Only trusted local use is supported. Workspace keys are bearer capabilities held in browser storage. There is no account authentication, encryption at rest, proof of consent, quota system or public deployment. Server media expires after 168 hours by default. Project metadata remains. Browser storage and API copies have distinct deletion controls. Upload validation checks container, basic dimensions, duration, FPS and first-frame decoding rather than exhaustively decoding the source. Limit large-file testing until adequate free disk space is available.

## 11–12. Model candidates and next phases

1. Phase 2.2 should benchmark [OpenCV YuNet](https://github.com/opencv/opencv_zoo/tree/main/models/face_detection_yunet) as a lightweight CPU face detector, then evaluate [MediaPipe Face Landmarker](https://ai.google.dev/edge/mediapipe/solutions/vision/face_landmarker) for geometry, expressions and pose. Use synthetic fixtures, record selected model version, checksum and usage rights, and test missed faces, occlusions, scene cuts, multi-person track continuity, latency and memory. Replace sample IDs only after real detection works.
2. Keep CPU fallback. Benchmark one stream at a time with reduced-resolution detection, bounded frame buffers and full-resolution timestamps. Separately verify the chosen GPU runtime on the 4 GiB device before enabling acceleration. Driver telemetry alone cannot establish runtime compatibility.
3. For replacement, evaluate a separately licensed compact model or a model trained on authorized data only after the license review. [InsightFace](https://github.com/deepinsight/insightface#license) distinguishes its code license from restrictions on pretrained models. No replacement model was approved, downloaded or tested.
4. Subsequent work needs isolated workers, durable queue claiming, immutable job inputs, cancellation checkpoints, real event delivery, timestamp-aware audio and video rendering, provenance labeling, quality tests and abuse controls. Require authentication, access policy, consent revocation, data deletion audits and privacy review before any public deployment.
