# Morphix AI — Approach C: Legally Cleared Experimental Geometric Face Compositing Feasibility (Phase 3.4)

**Module:** `backend/app/engine/experimental_geometric.py`
**Status:** **ISOLATED EXPERIMENTAL RESEARCH ONLY (`EXPERIMENTAL_RESEARCH_ONLY = True`, `PUBLIC_RELEASE_ELIGIBLE = False`)**
**Public API Exposure:** **NONE** — intentionally isolated from all Studio and public API routes.

---

## 1. Architecture (100% Legally Cleared Components Only)

- **Face Detection:** OpenCV Zoo YuNet (`MIT` license, `face_detection_yunet_2023mar.onnx`).
- **Facial Mesh:** Google MediaPipe Face Landmarker 478-pt (`Apache-2.0`, `face_landmarker.task`), using a curated 68-landmark triangulation subset (face oval, brows, eyes, nose bridge/tip, outer lips).
- **Geometric Warping & Blending:** OpenCV `cv2.Subdiv2D` Delaunay triangulation + piecewise-affine triangle warping (`cv2.getAffineTransform` + `cv2.warpAffine`), temporal landmark EMA (`0.65/0.35`), feathered `distanceTransform` inner-oval alpha mask, CIE-LAB lighting/skin-tone transfer, and mandatory visible & metadata AI disclosure.
- **Zero Restricted Weights:** Zero InsightFace ArcFace, zero GHOST 1.0, zero GPU VRAM required (pure CPU execution).

---

## 2. Comparable Benchmark vs. Neural GHOST 1.0 (Bundled Synthetic `public/original.mp4` + `public/result.webp`, 4s / 96 Frames)

Measured with the extended independent evaluator (`backend/app/engine/quality_metrics.py`, zero restricted weights):

| Metric | Experimental Geometric (Approach C, CPU) | Neural GHOST 1.0 (RTX 2050 DirectML) | Engineering Interpretation |
|---|---:|---:|---|
| **Throughput** | **7.77 FPS** (pure CPU, 0 VRAM) | **11.48–12.47 FPS** (RTX 2050 DirectML) | Geometric runs cleanly on CPU without GPU |
| **Replaced / Skipped Frames** | `96 / 0` | `96 / 0` | Frontal synthetic clip stays within `±35°` yaw |
| **Background PSNR** | `60.04 dB` | `60.13 dB` | Identical background preservation |
| **Unselected Preservation MAD** | `0.0483` | `0.0482` | Identical unselected-pixel preservation |
| **Temporal Flicker Δ MAD** | `-0.183` | `-0.250` | Slightly more temporal texture drift than neural stabilizer |
| **Skin Tone LAB ΔE** | `0.54` | `0.70` | Global LAB transfer matches mean tone well |
| **Landmark Consistency NME** | `0.0115` | `0.0248` | Geometric warping pins vertices onto target landmarks — **does NOT prove photorealism!** |
| **Lip-Sync Aperture MAE** | `0.0096` | `0.0086` | Slightly less accurate inner lip motion than neural synthesis |
| **Blink Preservation MAE** | `0.0153` | `0.0389` | Geometric warp tracks eyelid polygon tightly |
| **Expression Preservation MAE** | `0.0060` | `0.0052` | Comparable coarse blendshapes on frontal synthetic test |

---

## 3. Critical Visual & Structural Limitations (Why Approach C Is NOT Adopted for Public Release)

1. **Not Equivalent to Neural Identity Replacement:** 2D piecewise-affine texture warping stretches a flat reference photograph across triangles — it **cannot** synthesize unseen 3D nose/cheek occlusions, realistic skin specular highlights, directional shadows, or plausible hair/eyebrow transitions.
2. **Severe Pose Ceiling (`±35°` Yaw):** Beyond ~`30°–35°` head yaw, flat reference triangles collapse or stretch visibly, forcing aggressive frame skips (`max_yaw_deg=35.0`).
3. **Speech, Teeth & Inner-Mouth Artifacts:** Stretching closed/semi-open portrait lip pixels across wide speech openings smears teeth and produces uncanny "mask-like" deformation on real conversational footage.
4. **Adoption Decision:** **DO NOT enable on public endpoints** merely because it avoids restricted weights. Retain strictly as an isolated, legally cleared research benchmark while pursuing Approach A (rightsholder licensing) or Approach B (clean-room neural training) for public release quality.
