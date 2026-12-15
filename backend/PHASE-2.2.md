# Phase 2.2 delivery • Real Face Detection, Tracking & Reference Validation

The active project is `C:\path\to\Morphix-AI`. Phase 2.2 builds non-destructively on Phase 2.1 while keeping all Phase 2.1 media, project, consent, and workspace security invariants intact. Face replacement and video rendering remain explicitly marked offline for Phase 2.3.

## 1. Verified lightweight models

All models are stored locally under `backend/models/` with a verified `manifest.json` checked by SHA-256 and exact byte size before every load (`backend/app/engine/models.py`).

| Model | Version | License | Size | SHA-256 |
|---|---|---|---|---|
| OpenCV YuNet (`face_detection_yunet_2023mar.onnx`) | `2023mar` | MIT | 232,589 B (227 KB) | `8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4` |
| MediaPipe Face Landmarker (`face_landmarker.task`) | `float16/1` | Apache-2.0 | 3,758,596 B (3.58 MB) | `64184e229b263107bc2b804c6625db1341ff2bb731874b0bcc2fe6544e0bc9ff` |

Total model footprint: **~3.8 MB** (keeping disk impact minimal on the ~14 GB free C: drive).

## 2. Architecture & implemented capabilities

- **Streaming video decoding (`backend/app/engine/video.py`)**: PyAV streaming frame decode (`iter_video_frames`) yields one BGR frame at a time with exact `pts * time_base` timestamps, adaptive frame sampling (`<=12 fps` for short clips, `<=8 fps` for medium clips, `<=5 fps` for long videos), and cooperative cancellation checkpoints.
- **Face detection & landmarks (`backend/app/engine/detector.py`)**:
  - `YuNetDetector` caps inference input dimension to 640 px (preventing duplicate anchor fragmentation on high-res close-ups while projecting boxes and 5 keypoints back to exact source pixels) and applies nested-box suppression.
  - `MediaPipeLandmarker` extracts 478 dense 3D facial landmarks (stored as curated silhouette/feature groups) and 3D head pose (`yaw`, `pitch`, `roll` in degrees) from the 4×4 facial transformation matrix.
  - `validate_reference_portrait` checks face presence, face count, resolution, sharpness (Laplacian variance), exposure, edge clipping, head pose, and dense landmark extraction.
- **Multi-face tracker (`backend/app/engine/tracker.py`)**:
  - Persistent track IDs (`track-1`, `track-2`, …) via optimal Hungarian assignment combining motion-predicted IoU, normalized spatial distance, scale consistency, and a compact 48-D spatial Lab+HSV appearance descriptor.
  - Histogram-based scene-cut detection prevents false identity merges across hard cuts.
  - Tracks uncertainty explicitly (`low_confidence`, `reacquired`, `ambiguous_match`, `scene_cut`), builds temporal timeline segments per track, and captures a single best-quality padded 192×192 JPEG thumbnail crop per confirmed track.
- **Detection API & non-destructive schema (`backend/app/api/detection.py`, `backend/app/services/detection_service.py`, `backend/app/models/schema.sql`)**:
  - Added 5 tables via `CREATE TABLE IF NOT EXISTS`: `detection_jobs`, `detection_events`, `face_tracks`, `face_track_frames`, and `reference_analyses` (existing 9 Phase 2.1 tables untouched).
  - Bounded single-worker `ThreadPoolExecutor(max_workers=1)` protects system RAM (~210 MiB peak RSS).
  - Endpoints under `/api/v1`:
    - `POST /detections` (202 Accepted)
    - `GET /detections/{id}` (status, progress, tracks, landmarks, pose, frame overlays, benchmark)
    - `GET /detections/{id}/events?after=0` (ordered sequence progress events)
    - `POST /detections/{id}/cancel` (cooperative frame-level cancellation)
    - `GET /detections/{id}/tracks/{track_id}/thumbnail` (private workspace-authorized JPEG)
    - `POST /detections/reference` (reference portrait validation)
  - Deleting or expiring a video cascades detection rows and cleans up its private `outputs/thumbnails/<detection_id>` directory.
- **Frontend Studio integration (`Studio.jsx`, `Player.jsx`, `src/api/detection.js`, `src/api/projects.js`, `src/ServerCopies.jsx`, `editor.css`)**:
  - Preserved the existing cinematic dark-only UI and Studio layout.
  - Added real **Analyze video** flow with live progress bar, cancellation button, dynamic workspace-authenticated face thumbnails, real single/multiple track selection, and automatic reference portrait validation feedback.
  - Added synchronized `<canvas>` face detection overlays (boxes, confidence tags, 5 keypoints, keyframe MediaPipe landmarks, uncertainty highlights, and overlay toggle) plus real segmented face track lanes and scene-cut markers on the timeline.

## 3. CPU benchmark results (Intel Core i5-12450H, 16 GB RAM)

Reproducible via `backend/.venv/Scripts/python.exe backend/benchmark_phase22.py`:

| Workload | Frames | Elapsed | Throughput | Avg / frame | Peak RSS | Outcome |
|---|---:|---:|---:|---:|---:|---|
| Reference validation (`original.webp`, 1254×1254) | 1 | 152.8 ms | — | 152.8 ms | ~200 MiB | Valid, 1 face, 478 landmarks, score 0.970 |
| Reference validation (`result.webp`, 1254×1254) | 1 | 109.0 ms | — | 109.0 ms | ~200 MiB | Valid, 1 face, 478 landmarks, score 0.972 |
| Single-face video (`original.mp4`, 768×768 @ 12 fps) | 72 | 3,726.4 ms | 19.32 fps | 51.8 ms | 209.2 MiB | 1 track, 72/72 hits, 0.913 avg conf |
| Single-face video (`original.mp4`, 768×768 @ 24 fps) | 144 | 7,493.1 ms | 19.22 fps | 52.0 ms | 214.1 MiB | 1 track, 144/144 hits, 0.913 avg conf |
| Multi-face + 6-frame occlusion (640×360 @ 12 fps) | 48 | 1,223.5 ms | 39.23 fps | 25.5 ms | 205.4 MiB | 2 tracks, Face 2 reacquired across occlusion (2 segments) |

## 4. Verification summary

- **Backend tests**: 40 passed, 0 failed (`32` Phase 2.1 foundation tests + `8` Phase 2.2 detection, landmarks, multi-face occlusion, scene-cut isolation, blank video, portrait validation, cancellation, and cleanup tests).
- **Linter**: `ruff check app tests benchmark_phase22.py` passed with 0 errors.
- **Frontend build**: `npm run build` succeeded cleanly.
- **Honest capability reporting**: `/api/v1/health` and `/api/v1/system/capabilities` report `detection_available: true`, `landmark_available: true`, `replacement_available: false`, and `ai_available: false`; `/api/v1/jobs` and `/api/v1/exports` remain HTTP 501 until Phase 2.3.
