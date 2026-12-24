# Morphix AI • Phase 2.7 local verification

18 December 2026 · Windows 11 · Core i5-12450H · 16 GB installed · RTX 2050 with 4096 MiB dedicated memory · DirectML and CPU. Synthetic adult fixtures only.

## Audit and implementation

The checkout included uncommitted export work and parts of 2.7, including draft storage, player controls, workspace diagnostics and earlier full-rate measurements. This pass preserved that work. The prior detector had its own worker, the timeline seek control covered track selection, and a transformation change on a server project could leave an incompatible preview available. The old browser check expected automatic selection. The updated Studio uses one processing queue, explicit target selection, and job state in place of a second static progress checklist.

- **Projects.** My Projects separates browser drafts from SQLite copies. Drafts autosave, reference-count shared files and retain pending job IDs. Undo and redo cover settings and trim in this session. Generation and Save server copy create SQLite snapshots reusing uploaded files. Server rename and duplicate use the project API. Deletion removes dependent renders, export history and unshared uploads. Opening a snapshot creates a browser draft and can reattach a matching completed master. Consent clears on reopening. The save badge refers to the browser draft.
- **Media.** Drop or select a video, confirm permission, analyze and select an authorized target. The synthetic example offers its portrait after selection. Replacing a portrait clears permission. Validate the chosen face before generation. Confidence, visible intervals, uncertainty, assignments and portrait quality come from the local engine. Single and multiple mapping use explicit choices. Reanalysis clears prior mappings. Removing draft media does not erase separate server copies.
- **Studio.** The properties panel maps to normalized transformation settings and verified providers. Balanced is recommended. Fast reduces spatial and temporal processing. High Quality offers bounded luminance recovery with an identity guard and can increase temporal variation. Occlusion handling remains heuristic. Review skipped intervals, hands and glasses before sharing.
- **Playback.** The source drives the comparison clock and the generated pane follows trim-relative time. Only one audio source is audible. Side by side, adjustable split, generated view and A/B use the same timeline. Controls include speed, mute, volume, loop, fullscreen, stepping, scrub, trim and zoom. A sorted upload packet index supports variable timing. The rate selector is approximate before upload, on index failure or over 120,000 timestamped packets. Missing PTS and multiple frames per packet require further testing. Twelve tiles, up to 220 waveform peaks and 1,200 timeline bins bound visual work. The renderer stores up to 1,024 skipped intervals.
- **Processing.** One shared worker handles detection, portraits, rendering and delivery. The center reads up to 25 recent jobs of each type, prioritizing active work. It displays available stage, frame, timing, provider and warning data. Detection speed while active includes queue time. Retry uses the current draft for matching detection or generation failures. Export retries reuse the recorded master. Reload reattaches in the same browser origin. Server restart marks interrupted work terminal for retry.
- **Delivery.** New generation records retain project settings separately from job overrides. Preview and export check workspace, consent, live inputs, track selection and compatibility. Old jobs lack the settings snapshot. Source, assignment, trim and transformation edits invalidate a draft master. Compression changes keep it. Resolution sets the shorter side. Upscaling cannot recover native facial detail. H.264 output includes disclosure and optional AAC. Downloads above 32 MiB can stream to a browser save picker. Previews and fallback downloads use compressed blobs.
- **Settings.** Health, provider checks, loaded model state, licenses, CPU, RAM, NVIDIA device telemetry where available, disk space, upload retention and cleanup use local data. Storage counts managed inputs and outputs. It excludes the database, browser, temporary files, thumbnails and manual verification copies. Defaults apply to new projects.

## Performance

The bundled source was looped at 24 FPS, square, with 48 kHz stereo AAC. Initial analysis sampled 12 FPS. Rendering checked every frame. The earlier 2.6 Fast, Balanced and High Quality peaks of 4.60, 4.90 and 4.07 FPS came from the 768-square fixture. The table compares identical 480-square inputs in this session. Both tests used the real FastAPI application and local models in isolated storage.

| Six seconds, Balanced | Load s | Generation s | FPS | GHOST s | Detect s | Landmarks s | Progress DB s |
|---|---:|---:|---:|---:|---:|---:|---:|
| Before cold | 3.30 | 22.49 | 6.40 | 5.67 | 2.30 | 2.18 | 0.39 |
| Before warm | 0 | 14.75 | 9.76 | 5.86 | 2.29 | 2.08 | 0.44 |
| After cold | 3.05 | 19.95 | 7.22 | 5.54 | 2.11 | 2.07 | 0.36 |
| After warm | 0 | 15.22 | 9.46 | 5.82 | 2.39 | 2.29 | 0.48 |

All four masters had the same SHA-256. The cold run improved and the warm run slowed slightly. No consistent speedup is established. Warm Fast took 13.82 and 14.99 s (10.42 and 9.61 FPS). High Quality took 18.17 and 18.33 s (7.92 and 7.86 FPS), including 3.44 and 3.38 s of identity checks and 0.16 and 0.14 s of recovery.

| Balanced input | Analysis s | Generation s | FPS | Replaced / skipped | RSS MiB | GPU MiB | Export s | Export bytes |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 480² × 6 s cold | 2.396 | 19.95 | 7.22 | 144 / 0 | 1171.3 | 1956 | 0.297 | 327577 |
| 480² × 6 s warm | shared | 15.22 | 9.46 | 144 / 0 | 1136.7 | 1956 | 0.797 | 157510 |
| 480² × 15 s | 5.405 | 35.19 | 10.23 | 360 / 0 | 1137.9 | 1956 | 0.594 | 894216 |
| 480² × 30 s | 10.007 | 68.61 | 10.49 | 720 / 0 | 1140.6 | 1995 | 1.187 | 1789731 |
| 480² × 60 s | 21.282 | 264.56 | 5.44 | 1440 / 0 | 1143.0 | 1956 | 1.922 | 3631258 |
| 720² × 6 s | 3.566 | 17.85 | 8.07 | 144 / 0 | 466.9 | 1956 | 0.609 | 707078 |

Generation timing includes model setup and reference preparation, excluding upload, initial analysis and export. The table uses Original resolution and High compression except the warm six-second export at Standard. The 720 case followed the 480 trials and the harness memory and space checks. RSS is sampled process working set during generation. The unusually low 720 RSS is unsuitable for capacity planning. GPU samples are device-wide and include other processes. Transient peaks may be higher. Cancellation of a running job on the 15 s input reached cancelled in 0.297 s including polling.

Available RAM measured 1,644 MiB during the minute trial. The job fell below the 7.26 FPS target. It spent 74.33 s on GHOST, 64.45 detecting, 45.30 on landmarks, 19.75 blending, 13.77 checking occlusion, 13.27 decoding, 5.70 encoding, 5.15 masking, 4.80 processing audio, 3.46 stabilizing, 3.42 tracking and 2.41 aligning. Progress writes took 7.30 s over 344 writes. Background telemetry took 6.16 s, overlapping processing. Counters are not additive. Some local checks overlapped the trials. Memory pressure may have contributed. Power, thermal state and other workloads were uncontrolled.

The engine retains session reuse, bounded crop history, reference deduplication inside jobs, cached validated portrait choices and PyAV converter reuse. Changes include direct RGB plane writes to contiguous model input, in-place output normalization, a shared grayscale crop across foreground checks and event lookup indexes. Confidence, overlap, pose, identity drift, occlusion and disclosure checks remain active.

### Isolated GHOST profiles

Each row used a fresh process and a profiled first forward followed by 16 warm forwards. The browser and test suite were stopped for these runs.

| Provider | Init s | First s | Warm mean ms | p95 ms | Warm FPS | RSS MiB |
|---|---:|---:|---:|---:|---:|---:|
| DirectML 1 | 5.017 | 0.063 | 37.89 | 38.81 | 26.39 | 1029 |
| CPU 1 | 4.264 | 0.350 | 282.06 | 317.16 | 3.55 | 1336 |
| DirectML 2 | 3.735 | 0.076 | 37.90 | 39.40 | 26.38 | 1024 |
| CPU 2 | 4.018 | 0.313 | 295.06 | 316.93 | 3.39 | 1336 |

Earlier profiles overlapping other checks ranged from 7.51 to 26.02 FPS on DirectML and 2.58 to 3.16 FPS on CPU. Isolated inference cannot predict complete job throughput.

### Media validation

Ten new jobs and two baseline jobs passed file checks. Maximum source-to-master and master-to-export video PTS error was zero. Validation decoded all output frames, checked the H.264 streams and disclosure, and compared AAC packets and timestamps to the master. First-channel correlation was 0.99997–0.99999 in one-second windows at the start, midpoint and end. Peak lag was zero samples within a ±20 ms search. This measures synthetic signal alignment. Real speech remains untested. Benchmark submissions also checked reuse of the existing export ID and HTTP 206 range reads.

## Verification and changed files

- 111 backend tests passed in 97.09 s including the 101 prior cases. Ruff passed. Added coverage includes retention bounds and cleanup, workspace isolation, source timing, shared files and duplicate snapshots, diagnostics, queued cancellation and slot release, redacted errors, settings invalidation and permission revocation. The export lifecycle test exercises restart, failure, retry, range reads, integrity and deletion.
- The production Vite build passed. Before this pass the existing dist entry was 254,966 bytes and the scene was 532,934 bytes. The new entry is 238.55 kB plus an 8.96 kB preloaded runtime, approximately 247.51 kB combined (3% less). The Studio chunk is 61.85 kB. Home is 7.70 kB. Server copies load separately. Three.js now loads in 355.44 and 179.43 kB chunks on the cinematic route, avoiding the size warning. Their combined size increased slightly. The two Lucide module-level "use client" directive warnings remain in this browser-only build. The hero preload no longer runs on every route.
- The genuine Edge production journey used a fresh profile, loopback Vite preview and Uvicorn. It created a project, used bundled files, analyzed the source, verified no automatic selection, validated a selected portrait, configured Balanced and checked consent. It exercised stepping, scrubbing, trim, undo, redo, reset and zoom. The test inspected real progress, refreshed during generation and downloaded the recovered preview. It exercised split, side by side, toggle and generated modes. A playing sample at half speed differed by 19.8 ms in the first complete run. The paused A/B check required less than 5 ms. These are spot checks.
- Export permission was required. The test requested 1080p Maximum, cancelled, retried, refreshed, played the authorized history item and downloaded it. Deletion persisted on reload. Changing AI settings invalidated the draft preview. Duplicate, rename, deletion and reopening of a shared SQLite snapshot restored the surviving master. Checks included a 1500 × 960 viewport and width checks at 1280, 820 and 390 pixels. This is browser layout coverage only.
- The first completed Edge download was 2,889,757 bytes, 1080 × 1080, 144 frames. The actual browser master and export passed the same disclosure, timestamp and AAC checks. The three sampled correlations were 0.99999, 0.99999 and 0.99998 with zero measured lag.

### File inventory

The following paths include the integrated work found in the checkout. No remote operations, model downloads, package installations or public deployment were performed.

| Area | Paths |
|---|---|
| Editor and loading | main.jsx, Studio.jsx, Player.jsx, index.html, style.css, editor.css, scene.js, vite.config.js |
| Local state and services | src/ServerCopies.jsx, src/StudioTools.jsx, src/drafts.js, src/blank.js, src/api/client.js, projects.js, media.js and exports.js under src/api |
| API and data | backend/app/main.py, api/health.py, api/workspace.py, api/projects.py, api/jobs.py, api/media.py, api/exports.py, models/schema.sql, schemas/contracts.py |
| Processing | backend/app/services/detection_service.py, job_service.py, media_service.py, project_service.py, export_service.py and backend/app/engine/blender.py, quality.py, device.py, renderer.py, swapper.py, video.py, export.py |
| Tests and evidence tools | backend/tests/test_foundation.py, backend/tests/test_exports.py, backend/verify_phase27.py, backend/verify_phase27_media.py, backend/verify_export_ui.py and existing benchmark_phase26.py, benchmark_generator.py, verify_phase26_audio.py |
| Guides | README.md, AGENTS.md, PROJECT_CONTEXT.md, DEVELOPMENT_STATUS.md, DEVELOPMENT_ROADMAP.md, backend/README.md and backend/PHASE-2.7.md |

### Local evidence and reproduction

Private evidence is under %LOCALAPPDATA%\MorphixAI\storage\verification\phase27 outside version control. The browser directory contains assignment.png, processing.png, split.png, studio.png, studio-1280.png, studio-820.png, studio-390.png, settings.png, export.png, master.mp4, export.mp4 and validation.json. Diagnostic failure captures are separate from successful screenshots. The baseline and rerun directories contain isolated SQLite databases, inputs, reports in verification/phase27 and managed MP4s in outputs. Use the run JSON job and export IDs to locate files. The root contains validation JSON and logs for tests, the build and profiles. These private verification copies require separate local cleanup.

From the checkout build the frontend. In backend use .venv\Scripts\python.exe -m pytest -q and .venv\Scripts\ruff.exe check . for the backend suite. Run python verify_phase27.py with local Playwright and Edge installed and ports 4173 and 8000 free. It starts and stops both servers. Use .venv\Scripts\python.exe verify_phase27_media.py browser for the downloaded files. Use benchmark_generator.py dml and benchmark_generator.py cpu twice each with the backend interpreter. To repeat the full-rate matrix, set MORPHIX_STORAGE to a fresh private directory for both the local API and benchmark_phase26.py --full-rate. Never overwrite previous evidence. The reported matrix used an in-process FastAPI test client with real requests, storage, inference and export. The separate browser run used HTTP without intercepted responses.

## Limits and Phase 2.8

Keep loopback-only operation, workspace-key protection, private storage, permission checks, retention, path validation and visible and metadata disclosure. Browser drafts remain on this browser profile until deleted. Self-attestation cannot establish everyone's consent, identity or permitted use. Never share the workspace key. InsightFace pretrained weights are limited to noncommercial research. Commercial rights for converted GHOST weights remain unverified. Public and commercial deployment remain blocked.

The sample repeats a short synthetic motion sequence. No real conversational footage, long 720p trial, mobile GPU, sustained 24 FPS throughput or general identity fidelity has been established. Obtain authorized adult conversational fixtures, annotate occlusions and track ambiguity, and independently review identity and flicker. Repeat controlled thermal and power trials, test long variable-rate landscape and portrait inputs, page frame metadata and stream authenticated previews. Test large browser save-picker downloads and recovery after low storage. Preserve the quality and consent gates.

### Final Edge rerun

After the laptop layout and processing panel adjustments, the expanded Edge journey passed. It rejected a broken MP4, removed the source, handled a genuine drop event using the bundled synthetic media, and later removed the portrait and invalidated the recovered output. The side-by-side clocks differed by 0.237 ms at the sampled time. The final MP4 repeated the file size and timing results above. The negative-input run logged a missing resource and a GET was aborted during navigation. No uncaught page exception or failed final media check was observed. A prior run reached the editor before the API was ready. The test now waits for the device indicator. Generation time estimates include startup and can overestimate remaining work early during a cold load.
