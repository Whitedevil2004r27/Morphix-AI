# Morphix AI — Cleared AI Model Alternatives & Independence Research (Phase 3.4)

**Audit Dates:** 2026-12-21 (Phase 3.3 initial survey; Phase 3.4 reproducible search update & clean-room feasibility plan)  
**Headline Finding:** **No publicly verified MIT/Apache-2.0 pretrained one-shot neural face-replacement ONNX generator with documented clean training-data provenance and unrestricted free public hosted inference rights was found in our dated search.** *(We explicitly do not claim no model could exist privately or emerge later; this finding is bounded to the documented dated search record below.)*

Morphix AI therefore maintains its fail-closed public AI gate (`MORPHIX_PUBLIC_AI_ENABLED=false`) while providing modular, replaceable engine interfaces (`backend/app/engine/interfaces.py`), a compatibility-enforcing `ModelRegistry` (`backend/app/engine/models.py`), and an isolated non-neural geometric research benchmark (`docs/GEOMETRIC_COMPOSITING_FEASIBILITY.md`).

---

## 0. Dated Reproducible Search Record (2026-12-21)

| Search Source / Registry | Exact Query / Scope | Candidates Inspected | Observed License & Provenance Blocker |
|---|---|---|---|
| **OpenCV Model Zoo (`opencv/opencv_zoo`)** | Face detection, recognition, landmarks | `face_detection_yunet_2023mar.onnx` (MIT), `face_recognition_sface_2021dec.onnx` (Apache-2.0) | YuNet CLEARED. SFace weights are Apache-2.0 (128-D), but paper cites MS-Celeb-1M/CASIA-WebFace/VGGFace2 and has no compatible swap generator. |
| **Google MediaPipe Tasks** | Face Landmarker & Selfie/Face Segmenter | `face_landmarker.task` (Apache-2.0) | CLEARED for landmarks, 3D pose, blendshapes, and segmentation masks. No face-replacement generator offered. |
| **Hugging Face Hub & GitHub** | `open source face swap ONNX permissive license MIT Apache-2.0 pretrained weights` | InsightFace `inswapper_128`, GHOST 1.0, SimSwap, BlendFace, FaceDancer, DiffSwap, LivePortrait, HyperSwap | All inspected neural swap weights are either explicitly Non-Commercial Research Only (InsightFace/SimSwap), lack clear weight+dataset licenses (FaceFusion/GHOST ONNX mirrors), or depend on restricted datasets (VGGFace2, CelebA-HQ, FFHQ, WebFace, VoxCeleb). |
| **Restoration Ecosystem** | `GFPGAN CodeFormer license commercial public` | GFPGAN (Apache-2.0 code + BSD/NC pretrained caveats), CodeFormer (S-Lab License 1.0 — Non-Commercial Only) | Excluded from public pipeline; Morphix retains its zero-restricted-weight OpenCV bounded luminance restoration (`quality.py`). |

---

## 1. Stage-by-Stage Alternative Evaluation Matrix

| Pipeline Role | Current Local Research Asset | Legally Cleared Candidate(s) | Weight License | Dataset Provenance | Hosted Public Use | ONNX / DirectML / CPU | Size & VRAM | Verdict |
|---|---|---|---|---|---|---|---|---|
| **Face Detection** | `face_detection_yunet_2023mar.onnx` | **OpenCV Zoo YuNet** (already integrated) | MIT | WIDER FACE / OpenCV Zoo | **Permitted** | Yes / Yes / Yes | 0.23 MB / ~32 MiB | **CLEARED — Keep** |
| **Facial Landmarks (478-pt + 3D pose + blendshapes)** | `face_landmarker.task` | **Google MediaPipe Face Landmarker** (already integrated) | Apache-2.0 | Google MediaPipe task | **Permitted** | TFLite/LiteRT CPU | 3.76 MB / ~64 MiB | **CLEARED — Keep** |
| **Identity Encoder** | `arcface_w600k_r50.onnx` (InsightFace NC-Research) | **OpenCV Zoo SFace** (`face_recognition_sface_2021dec.onnx`) | Apache-2.0 (repo & weight) | **CAVEAT:** Paper trained on MS-Celeb-1M / CASIA-WebFace / VGGFace2 | **Requires dataset-provenance sign-off** | Yes / Yes / Yes | 36.9 MB / ~120 MiB | **INCOMPATIBLE WITH GHOST** (128-D vs 512-D latent space); needs retrained generator + clean dataset audit |
| **Identity Encoder (Alt 2)** | — | **Clean-room MobileFaceNet / ResNet-50** trained on synthetic/consented datasets (e.g., DCFace/DigiFace-1M — verify license before use) | Custom / Apache-2.0 if trained cleanly | Synthetic / explicitly consented | **Permitted if trained cleanly** | Yes / Yes / Yes | ~40–175 MB / ~250 MiB | **Viable only with clean-room generator training** |
| **Face Generator (One-Shot Swap)** | `ghost_1_256.onnx` (unverified ONNX + VGGFace2/CelebA-HQ) | InsightFace `inswapper_128`, SimSwap, BlendFace, DiffSwap, FaceDancer, Roop/LivePortrait | NC-Research / CC-BY-NC / Academic-only / Unverified | VGGFace2, CelebA-HQ, FFHQ, WebFace, VoxCeleb | **NONE CLEARED** | Varies | 250–1,200 MB | **BLOCKER — No cleared MIT/Apache-2.0 pretrained swap weights exist** |
| **Face Segmentation / Masking** | MediaPipe 478-pt convex/oval + distance-transform feathering | **MediaPipe Selfie/Face Segmenter** or current landmark oval (already Apache-2.0 / OpenCV) | Apache-2.0 | Google MediaPipe / algorithmic | **Permitted** | CPU / OpenCV | 0–4 MB | **CLEARED — Current approach needs zero restricted weights** |
| **Occlusion Detection** | OpenCV morphological & aligned motion cues (`quality.py`, `blender.py`) | Current OpenCV heuristic engine (zero neural weights) | Apache-2.0 (Morphix + OpenCV) | None (algorithmic) | **Permitted** | CPU | 0 MB | **CLEARED — Keep** |
| **Facial Restoration** | Bounded mid-band luminance recovery (`quality.py`) + **ArcFace drift check** | Decouple drift check from InsightFace R50 (use cleared identity encoder once available; GFPGAN/CodeFormer are BSD/S-Lab NC-restricted!) | Algorithmic Apache-2.0 | None (luminance) | **Permitted once drift scorer uses cleared encoder** | CPU | 0 MB | **Partially blocked only by ArcFace scorer in High preset** |
| **Temporal Stabilization** | `TemporalStabilizer` (OpenCV/NumPy optical/confidence EMA) | Current implementation (zero neural weights) | Apache-2.0 | None | **Permitted** | CPU | 0 MB | **CLEARED — Keep** |
| **Video Decode / Encode** | PyAV / FFmpeg (`libx264` + AAC) | Note: `libx264` is GPL-2.0+; for strict Apache-2.0 binary redistribution use OpenH264 (BSD-2-Clause) or keep source-only distribution (`THIRD_PARTY_NOTICES.md`) | LGPL/GPL (PyAV bundle) / BSD (OpenH264) | None | **Permitted (source-only distribution)** | CPU | N/A | **CLEARED for source-only hosting** |

---

## 2. Why OpenCV SFace Cannot Directly Replace InsightFace ArcFace in GHOST 1.0

1. **Vector Dimension & Latent Geometry Mismatch:**
   - `face_recognition_sface_2021dec.onnx` outputs a **128-dimensional** MobileFaceNet identity vector trained with Sigmoid-constrained hypersphere loss.
   - `ghost_1_256.onnx` + `arcface_converter_ghost.onnx` strictly expect a **512-dimensional** InsightFace ArcFace ResNet-50 latent vector trained on WebFace600K.
   - `ModelRegistry.check_pipeline_compatibility()` in `backend/app/engine/models.py` explicitly verifies `identity_encoder.output_latent_dim == identity_converter.input_latent_dim == face_generator.requires_latent_dim` and **rejects** incompatible pairings (tested in `test_phase33.py`).
2. **Training-Data Provenance Caveat:**
   - Although OpenCV Zoo publishes `face_recognition_sface_2021dec.onnx` under Apache-2.0, the underlying SFace research paper used MS-Celeb-1M / CASIA-WebFace / VGGFace2. For strict legal compliance in a public biometric service, dataset provenance must still be verified rather than assuming Apache-2.0 weight distribution clears upstream dataset terms.

---

## 3. Clean-Room Replacement Architecture & Training Requirements (Approach B)

If the project owner chooses full legal independence rather than licensing existing models (Approach A), building a clean-room replacement requires:

1. **Legally Cleared Training Data (Zero Unauthorized Scraping):**
   - Synthetic identity-preserving multi-view datasets (e.g., licensed synthetic 3D-rendered faces) combined with explicitly consented, model-released adult studio video datasets.
   - Minimum scale for competitive 256×256 expression-preserving one-shot swapping: ~50,000–200,000 distinct consented/synthetic identities + ~500+ hours of consented talking-head video.
2. **Two-Model Clean Architecture:**
   - **Identity Encoder:** MobileFaceNet or ResNet-50 outputting normalized `512`-D vectors trained purely on cleared data (ONNX FP32/FP16, <180 MB, <350 MiB VRAM).
   - **Generator:** Lightweight AEI-Net / UNet-style 256×256 generator (~50–90M params, ONNX FP32/FP16, <350 MB, <1.4 GiB VRAM on RTX 2050 DirectML + CPU fallback).
3. **Estimated Compute & Cost (Zero-Spend Mode — NOT Executed):**
   - Identity encoder training: ~4–8× A100-80GB for 2–4 days (~200–750 GPU-hours, approx. \$300–\$1,500 on spot/academic cloud or \$0 via academic/OSS compute grant).
   - One-shot 256×256 generator training & iteration: ~8× A100-80GB for 1–2 weeks (~1,300–2,700 GPU-hours, approx. \$2,000–\$6,000 commercial cloud or \$0 via OSS research grant).
   - Storage & checkpoints: ~1–2 TB NVMe temporary dataset/checkpoint storage.
   - **RTX 2050 (4 GiB VRAM) Feasibility:** Suitable for **inference and micro-sanity checks only**; wholly insufficient for full-scale generator training.
4. **Independent Quality & Safety Validation Criteria:**
   - Must match or exceed baseline independent metrics (`backend/app/engine/quality_metrics.py`: background PSNR, temporal flicker delta, boundary seam ratio, CIE-LAB skin delta) on **authorized real-world adult footage** across diverse skin tones, expressions, blinks, speech, head turns, hair/hand occlusions, glasses, and multi-face scenes before clearing Gate 2 & Gate 7 in [RELEASE_CHECKLIST.md](RELEASE_CHECKLIST.md).

---

## 4. Recommended Path Forward

- **Short-Term (Lowest Cost & Fastest Path to Free Public Beta):** Approach A — send the owner-reviewed inquiries in [MODEL_LICENSING_INQUIRIES.md](MODEL_LICENSING_INQUIRIES.md) to confirm whether a non-commercial/free-public-service license is available (or apply for an NLnet grant in [FREE_HOSTING_RESEARCH.md](FREE_HOSTING_RESEARCH.md) to fund clean licensing or clean-room training).
- **Long-Term (Full Open-Source Model Independence):** Approach B — pursue an open-source research grant (NLnet / academic compute allocation) to train an Apache-2.0 clean-room identity encoder + 256×256 generator on explicitly consented/synthetic data and plug it directly into Morphix AI's modular `IdentityEncoderProtocol` and `FaceGeneratorProtocol`.
