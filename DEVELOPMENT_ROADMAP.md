# Morphix AI — Development Roadmap

## Phase 1 — Frontend Foundation (Completed)
- Premium dark-only cinematic landing page, Three.js visualizations, AI Studio, video player, timeline, IndexedDB persistence.

## Phase 2.1 — Backend Foundation (Completed)
- FastAPI loopback API, SQLite schema, private local media storage, workspace key isolation, server-side consent validation, media & project CRUD.

## Phase 2.2 — Real Face Detection, Tracking & Portrait Validation (Completed)
- SHA-256-verified OpenCV YuNet + MediaPipe Face Landmarker (478 landmarks + 3D head pose).
- Streaming PyAV decoding, persistent multi-face tracking with Hungarian assignment, scene-cut guards, occlusion re-acquisition, uncertainty scoring, dynamic private thumbnails, synchronized Studio canvas overlays, timeline face tracks, and reference portrait validation.

## Phase 2.3 — Minimum Viable AI Video Face Replacement (Completed)
- SHA-256-verified GHOST 1.0 (256×256, weight rights unverified) + ArcFace converter (weight rights unverified) + ArcFace R50 encoder (non-commercial R&D) via `onnxruntime-directml`.
- Verified RTX 2050 GPU (`DmlExecutionProvider`) and automatic CPU fallback.
- Landmark-guided masking, LAB skin-tone/lighting blending, confidence-aware temporal smoothing, streaming H.264/AAC MP4 rendering with mandatory AI-generated content disclosure, asynchronous `/api/v1/jobs` API, and live Original vs. Generated comparison + download in Studio.

## Phase 2.4 and 2.5

Adaptive blending, selected-face protection, expression masks, temporal stabilization, presets, optional bounded recovery, foreground heuristics and synthetic benchmarks. See [results](backend/PHASE-2.5.md).

## Phase 2.6 priorities

1. Obtain authorized conversational clips and annotate hands, transparent glasses, teeth, blinks, pose, motion and track ambiguity. Separate real and synthetic reporting.
2. Evaluate licensed semantic segmentation against those annotations. Validate long occlusions and same-position cuts before increasing coverage.
3. Measure motion-compensated flicker and use independent identity review. Profile the detector and GHOST on repeated cold and warm runs.
4. Keep alternative export formats pending. Require verified rights for every weight, stronger authorization and abuse controls, authentication and storage review before considering deployment.
