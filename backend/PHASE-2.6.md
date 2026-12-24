# Phase 2.6 — Local MP4 export and render verification

Verified 16 December 2026. Local noncommercial research only. All media in this evaluation came from the bundled synthetic pair. Real conversational validation remains pending.

## Design and use

The Phase 2.5 audit found a functioning PyAV renderer, DirectML and CPU model sessions, project snapshots, authenticated generated previews and an export settings screen backed by 501 responses. The new delivery path starts from the completed AI preview. It never repeats face replacement. The comparison player, generation controls and homepage remain in place.

1. Generate in Studio with Fast, Balanced or High Quality. Review replacement counts and the preview. An uncertain track can leave original frames visible.
2. Open Export in the same workspace, choose resolution and compression, select audio if available and confirm authorization. Change AI presets in Studio and regenerate to change the transformation.
3. History shows project, date, settings, stage, frame counts, elapsed time, speed, warnings and completed output metadata. Encoding ETA requires 24 processed frames and one second. Validation takes additional time. Exact size is known ahead of time only for a copy. History supports cancellation, retry, preview, download and deletion. Refresh reconnects to history. Unstored Studio edits and the active preview selection can be lost on reload.

### Local API

Use the existing X-Workspace-Key header under /api/v1. Example request body for POST /exports

~~~json
{"job_id":"<completed generation UUID>","consent":true,"output":{"resolution":"720p","quality":"High","format":"MP4","preserve_audio":true,"frame_rate":"Original","aspect_ratio":"Original","ai_generated_label":true}}
~~~

| Method and path | Result |
|---|---|
| POST /exports | 202, queued, active duplicate or verified matching result |
| GET /exports?limit=25&offset=0 | Workspace history, newest first |
| GET /exports/{id} | Status and metadata |
| GET /exports/{id}/events?after=0 | Up to 200 ordered changes after a sequence number |
| POST /exports/{id}/cancel | Cancel queued work or signal the worker |
| GET /exports/{id}/download | Authenticated MP4 with byte ranges, add ?inline=true for preview |
| DELETE /exports/{id} | Remove a terminal record and its export, leaving the generation intact |

A new request must reference an owned completed generation with replacements. The service checks the project, consent, trim, video and portrait records, sizes, expiry, track assignment, completed detection and validated face choice. It rechecks authorization during execution, at publication and on file access. The same generation ID and normalized options identify reusable work within one workspace. Completed matches require valid size, availability and SHA-256. New masters also carry a digest. Older masters without one have weaker source integrity checks.

One process shares a single generation and export worker. Up to four outstanding exports can be admitted. SQLite stores state and event history. Streaming uses codec buffers, chunked copies and cancellable checks. Preflight requires space for the master plus 128 MiB. Encoding rechecks free space every 60 frames. Output growth can still exceed available space. The worker writes a sibling .part.mp4, validates it and atomically renames it before recording completion. Failures discard partials. Startup closes interrupted work as failed or cancelled and removes unfinished files. Retry submits the original settings from the beginning. No frame resume. Polling reconnects after transient network failure. Expiry is capped by input retention and the configured window (default seven days). History can report missing, expired or corrupt files. Project deletion may remove dependent history.

### Video and audio

MP4 only, H.264 libx264 yuv420p. Standard uses CRF 24 veryfast, High CRF 20 veryfast and Maximum CRF 16 medium. Original High with unchanged audio copies the master. Other settings encode from that already compressed master. Maximum cannot restore missing detail. Original keeps the rendered orientation and dimensions. 480p, 720p and 1080p scale the short edge with Lanczos and round to even pixels. Bounds are 64 pixels minimum edge, 2560 maximum and 2560 × 1080 maximum pixel count. No 4K, cropping, orientation override, frame conversion or alternate codec. The older draft schema can store broader options. The export request rejects them.

Generation aligns decoded samples to video origin and trim, inserts silence in bounded blocks for late starts, clips excess and encodes AAC at 128 kb/s to support cuts and offsets. Supported rates are retained with 48 kHz fallback, mono or stereo. Export remuxes the master's AAC or omits audio. Only the master-to-export compressed audio is packet identical. Source-to-master audio is lossy.

Every export checks file size, container, codecs, dimensions, orientation, audio presence, AI metadata, burned-in badge template correlation per frame and full paired decoding against the master. It requires increasing timestamps within one 90 kHz tick, matching counts and video duration within 2 ms. A VFR regression exposed a 2.5 ms duration shift. The encoder now derives the tail duration from the remaining stream time. AAC checks cover layout, rate, packet count, bytes, timing and decodability. Badge matching is a heuristic. Users should still review legibility on small screens.

## Measurements

Windows 11, i5-12450H, 16 GB system RAM, RTX 2050 with 4096 MiB, Python 3.11 and ONNX Runtime DirectML. CUDA unavailable. No new weights or driver changes. Timings are per-job wall time excluding upload and separate initial analysis. The six-second source is 768 square at 24 FPS. The 30 and 60 second fixtures loop it at 384 square, 4 FPS and 48 kHz stereo. All 144, 120 or 240 frames respectively were replaced with zero skips. The last two trials test duration at reduced workload. Full-rate minute-long processing remains unverified.

| Source s | AI | Generation s | FPS | RSS MiB | Export | Delivery s | Encode or copy s | Validate s | Export RSS MiB | Bytes |
|---|---|---|---|---|---|---|---|---|---|---|
| 6 | balanced | 53.95 | 2.67 | 1186 | Original High | 1.703 | 0.043 | 1.585 | 1018 | 969,699 |
| 6 | fast | 39.75 | 3.62 | 1175 | 480p Standard | 2.453 | 1.569 | 0.812 | 1045 | 188,676 |
| 6 | high | 38.96 | 3.7 | 1174 | 720p High | 2.172 | 1.408 | 0.677 | 1069 | 709,280 |
| 6 | high | 35.42 | 4.07 | 1177 | 1080p Maximum | 8.562 | 6.624 | 1.815 | 1230 | 3,027,261 |
| 6 | fast | 31.33 | 4.6 | 1176 | Original High | 1.062 | 0.026 | 0.982 | 1019 | 1,066,665 |
| 6 | balanced | 29.38 | 4.9 | 1177 | 480p Standard | 1.547 | 0.919 | 0.548 | 1056 | 180,444 |
| 30 | balanced | 20.63 | 5.82 | 1128 | 480p High | 1.375 | 0.826 | 0.484 | 1040 | 1,304,353 |
| 60 | balanced | 70.30 | 3.41 | 1131 | 480p High | 7.250 | 4.873 | 2.248 | 1044 | 2,644,881 |

RSS is sampled process memory including resident sessions. GPU samples reached 1956 MiB device-wide during generation. Samples can miss transient peaks. Export uses CPU and has no separate GPU allocation measurement. All eight exports passed validation with zero maximum video PTS deviation. Each repeated submission returned the existing ID and each range request returned 206.

### Generation stages in seconds

| Stage | Balanced cold | Fast 1 | High 1 | High 2 | Fast 2 | Balanced warm | 30 s | 60 s |
|---|---|---|---|---|---|---|---|---|
| decode | 4.330 | 3.245 | 3.194 | 2.689 | 2.260 | 2.243 | 1.303 | 4.223 |
| detect | 10.305 | 8.989 | 7.682 | 6.307 | 6.127 | 5.768 | 1.656 | 6.940 |
| landmarks | 5.567 | 4.762 | 4.448 | 3.811 | 3.720 | 3.504 | 2.561 | 9.766 |
| track | 0.827 | 0.776 | 0.680 | 0.636 | 0.582 | 0.590 | 0.174 | 0.517 |
| align | 0.217 | 0.186 | 0.165 | 0.139 | 0.135 | 0.130 | 0.103 | 0.399 |
| swap | 11.826 | 12.102 | 8.442 | 8.395 | 10.065 | 9.458 | 6.271 | 17.277 |
| occlusion | 1.417 | 1.212 | 1.062 | 0.912 | 0.943 | 0.876 | 0.718 | 2.673 |
| restoration | 0.000 | 0.000 | 0.227 | 0.192 | 0.000 | 0.000 | 0.000 | 0.000 |
| identity check | 0.000 | 0.000 | 5.207 | 5.066 | 0.000 | 0.000 | 0.000 | 0.000 |
| mask | 0.490 | 0.409 | 0.363 | 0.313 | 0.334 | 0.304 | 0.257 | 0.977 |
| blend | 3.424 | 2.775 | 2.779 | 2.444 | 2.228 | 2.199 | 0.928 | 3.292 |
| temporal | 0.324 | 0.027 | 0.252 | 0.213 | 0.019 | 0.195 | 0.174 | 0.717 |
| encode | 1.520 | 1.478 | 1.325 | 1.249 | 1.156 | 1.135 | 0.458 | 1.409 |
| audio | 0.393 | 0.247 | 0.154 | 0.188 | 0.137 | 0.146 | 3.400 | 17.118 |
| finalize | 0.215 | 0.225 | 0.149 | 0.149 | 0.137 | 0.143 | 0.110 | 0.147 |
| telemetry | 0.916 | 0.654 | 0.629 | 0.553 | 0.457 | 0.369 | 0.197 | 1.064 |
| total | 43.408 | 38.569 | 37.915 | 34.591 | 29.678 | 28.422 | 19.202 | 68.887 |

Stage counters measure renderer work. Total wall time also includes initialization, reference extraction, orchestration and uninstrumented overhead. The first Balanced model load took 5.34 s. The warm Balanced run spent 9.46 s in replacement, 5.77 s detecting and 3.50 s on landmarks. High Quality added about five seconds of identity validation, far more than the restoration filter itself. Optimizations limit OpenCV thread contention, reuse conversion and reference work and reduce mask operations. Confidence, identity and occlusion checks remain active.

Phase 2.5 measured Fast 5.75, Balanced 5.20 and High Quality 4.63 FPS. None of the comparable six-second trials matched those figures or the historical 7.26 FPS target. Later trials ran faster across several stages. Thermal and background load were uncontrolled. These data identify costs but cannot isolate a single cause or prove a speedup.

| GHOST only, 16 warm calls per run | Init s | First call s | Warm mean ms | Warm FPS | RSS MiB |
|---|---|---|---|---|---|
| CPU 1 | 4.799 | 0.816 | 392.80 | 2.55 | 1338 |
| CPU 2 | 4.409 | 0.507 | 277.25 | 3.61 | 1338 |
| DirectML 1 | 4.813 | 0.067 | 39.01 | 25.63 | 1026 |
| DirectML 2 | 4.431 | 0.070 | 38.45 | 26.00 | 1029 |

DirectML remains the default with CPU fallback. These isolated timings exclude tracking, blending and I/O. No end-to-end CPU throughput claim.

### Regression and audio evidence

The Balanced master matched the Phase 2.5 SHA-256 on this fixture. Using the same scoring method, reference cosine was 0.69210, core sharpness 29.509, cheek texture 21.692, temporal variation 3.2539 and boundary gradient 2.0845. All agree with the rounded baseline. Cosine samples cover frames 0, 24 and 48 only. This verifies repeatability on one synthetic sample. Identity accuracy in conversation and quality after every transcode remain unproven.

The six-second 44.1 kHz source and Balanced render decoded to 265216 samples each with correlation 0.99999. Across eight exports, first-channel correlation in the first and last seconds was 0.99997–0.99999 with zero measured sample lag in a ±20 ms search. These windows cannot exclude every transient artifact. Trim fixtures at 32, 44.1 and 48 kHz tested mono, stereo, offset, shorter and longer audio, with onset and end errors below 3 ms and no clipping of the test signal. Silent, muted and variable-rate cases passed.

## Verification and files

- Full pytest run passed 101 cases in 130.24 s. All 82 earlier cases remain. Two foundation expectations changed for the implemented API, 19 to 22 OpenAPI paths and 501 to 404 for absent jobs and exports. Missing consent still returns 403. The 19 new cases cover streaming configurations, timing, disclosure, isolation, malformed options, cancellation, restart, retry, storage, simulated encoder failure, cleanup, range access, corruption, revocation and deletion.
- Ruff passed. Production Vite build passed in 1.57 s with dependency directive and bundle size warnings.
- Headless Edge ran the production app with a new synthetic project, consent gating, real generation, 1080p Maximum, cancellation, retry, refresh during processing, playback, MP4 download and persistent deletion. Desktop 1500 × 960 and mobile viewport 390 × 844 were captured. No page errors or mobile horizontal overflow. The mobile check uses desktop Edge emulation.
- From backend with the loopback API running, run benchmark_phase26.py then verify_phase26_audio.py with the virtual environment. These create private synthetic test jobs and replace local evidence summaries. Run verify_export_ui.py with Playwright and Edge against the Vite preview at 127.0.0.1 port 4173. See %LOCALAPPDATA%/MorphixAI/storage/verification/phase26/INDEX.md for individual outputs and measurements. Managed MP4s expire in storage/outputs. Delete separate verification copies manually.

### Created and modified files

Paths relative to project root.

- Created `backend/PHASE-2.6.md`, `backend/app/engine/export.py`, `backend/app/services/export_service.py`, `backend/benchmark_phase26.py`, `backend/tests/test_exports.py`, `backend/verify_export_ui.py`, `backend/verify_phase26_audio.py`
- Modified `AGENTS.md`, `DEVELOPMENT_ROADMAP.md`, `DEVELOPMENT_STATUS.md`, `PROJECT_CONTEXT.md`, `README.md`, `Studio.jsx`, `backend/README.md`, `backend/app/api/exports.py`, `backend/app/api/health.py`, `backend/app/engine/blender.py`, `backend/app/engine/quality.py`, `backend/app/engine/renderer.py`, `backend/app/engine/video.py`, `backend/app/main.py`, `backend/app/models/schema.sql`, `backend/app/schemas/contracts.py`, `backend/app/services/job_service.py`, `backend/app/services/media_service.py`, `backend/app/services/project_service.py`, `backend/tests/test_foundation.py`, `editor.css`, `main.jsx`, `src/api/exports.js`

## Remaining work for Phase 2.7

1. Repeat randomized full-rate trials under controlled power and temperature, instrument DirectML transfers, and evaluate CPU detection and landmark scheduling without reducing track protection.
2. Add portrait, rotated, extreme aspect, full-rate long VFR and multi-speaker stress tests. Test physical GPU faults, abrupt power loss and network interruptions separately. Current recovery tests simulate interruptions and encoder errors.
3. Stream authenticated browser downloads to disk where supported. The backend streams, while the current browser retains a full compressed blob. Restore active generation selection after refresh and add broader accessibility checks.
4. Obtain specifically authorized adult conversational footage and report those results separately. A checkbox cannot independently verify permission from everyone depicted. Keep private media, keys, models and evidence outside version control. InsightFace pretrained weights remain restricted to noncommercial research and converted GHOST commercial rights remain unverified. Keep loopback and workspace protections in place. Public and commercial deployment remain blocked.
