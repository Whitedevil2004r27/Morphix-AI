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
