# Morphix AI — Model Provenance Register (Phase 3.3)

**Manifest Schema Version:** `3.3` ([backend/models/manifest.json](../backend/models/manifest.json))
**Audit Date:** 2026-12-21
**Release Gate Status:** **BLOCKED FOR PUBLIC HOSTED INFERENCE** (2 cleared / 3 blocked)

> **Separation Principle:** The Morphix AI application source code is licensed under **Apache License 2.0** ([LICENSE](../LICENSE) / [NOTICE](../NOTICE)). An open-source software license **never** confers public-service or redistribution rights over third-party pretrained neural network weights. Every model artifact below is evaluated independently from primary upstream sources and fails closed whenever weight provenance or hosted-use permissions are restricted or unverified.

---

## 1. Complete 5-Model Artifact Register

| Key | Artifact File | Version | Exact Size (Bytes) | SHA-256 Digest | Eligibility State | Public Eligible |
|---|---|---|---|---|---|---|
| `yunet` | `face_detection_yunet_2023mar.onnx` | `2023mar` | `232,589` | `8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4` | `redistribution_permitted` | **Yes** |
| `mediapipe_face_landmarker` | `face_landmarker.task` | `float16/1` | `3,758,596` | `64184e229b263107bc2b804c6625db1341ff2bb731874b0bcc2fe6544e0bc9ff` | `redistribution_permitted` | **Yes** |
| `arcface_w600k_r50` | `arcface_w600k_r50.onnx` | `3.0.0-onnx` | `174,388,474` | `f1f79dc3b0b79a69f94799af1fffebff09fbd78fd96a275fd8f0cbbea23270d1` | `research_only` | **No (Blocked)** |
| `ghost_1_256` | `ghost_1_256.onnx` | `3.0.0-onnx` | `514,902,950` | `4eac28021ae80128e9262080cf0da850e3190e41862650c9e805f9a516b3e924` | `blocked` | **No (Blocked)** |
| `arcface_converter_ghost` | `arcface_converter_ghost.onnx` | `3.0.0-onnx` | `20,993,559` | `8ab5e21f9779a025e255e42bcaaea23c6d69a7143d2ae91b81d388ddc7212df1` | `blocked` | **No (Blocked)** |

---

## 2. Detailed Primary-Source Audit Per Model

### 2.1 `yunet` (`face_detection_yunet_2023mar.onnx`)
- **Architecture:** Lightweight CNN face detector with 5 facial keypoints (OpenCV YuNet).
- **Original Author / Rightsholder:** Wei Wu / OpenCV Zoo Contributors.
- **Upstream Repository:** `https://github.com/opencv/opencv_zoo`
- **Weight Distribution Source:** `https://github.com/opencv/opencv_zoo/raw/main/models/face_detection_yunet/face_detection_yunet_2023mar.onnx`
- **Software License:** MIT
- **Pretrained Weight License:** MIT (`https://github.com/opencv/opencv_zoo/blob/main/models/face_detection_yunet/LICENSE`)
- **Training-Data Restrictions:** Documented WIDER FACE / OpenCV Zoo training; distributed officially by OpenCV Zoo under MIT.
- **Hosted Inference:** Permitted (with MIT notice).
- **Redistribution / Modification / Conversion:** Permitted with MIT copyright & permission notice.
- **Required Attribution:** `OpenCV Zoo YuNet (MIT License)`.
- **Hardware & Providers:** CPU (`OpenCV CPU` / `CPUExecutionProvider`), optional DirectML (`DmlExecutionProvider`); ~32 MiB memory.

### 2.2 `mediapipe_face_landmarker` (`face_landmarker.task`)
- **Architecture:** MediaPipe Face Landmarker float16 task bundle (478 dense landmarks + 52 blendshapes + 4×4 3D transformation matrix).
- **Original Author / Rightsholder:** Google LLC (Google AI Edge / MediaPipe).
- **Upstream Repository:** `https://github.com/google-ai-edge/mediapipe`
- **Weight Distribution Source:** `https://storage.googleapis.com/mediapipe-models/face_landmarker/face_landmarker/float16/1/face_landmarker.task`
- **Software License:** Apache-2.0
- **Pretrained Weight License:** Apache-2.0 (`https://github.com/google-ai-edge/mediapipe/blob/master/LICENSE`)
- **Training-Data Restrictions:** Official Google MediaPipe task distribution under Apache-2.0.
- **Hosted Inference:** Permitted (with Apache-2.0 notice).
- **Redistribution / Modification:** Permitted with Apache-2.0 license and NOTICE retention.
- **Required Attribution:** `Google MediaPipe Face Landmarker (Apache-2.0)`.
- **Hardware & Providers:** `MediaPipe CPU` (LiteRT XNNPACK delegate); ~64 MiB memory.

### 2.3 `arcface_w600k_r50` (`arcface_w600k_r50.onnx`) — **BLOCKED (`research_only`)**
- **Architecture:** ResNet-50 ArcFace identity encoder (`112×112` RGB -> `512`-D latent vector).
- **Original Author / Rightsholder:** DeepInsight / InsightFace AI Technology Limited.
- **Upstream Repository:** `https://github.com/deepinsight/insightface`
- **Weight Distribution Source:** `https://huggingface.co/facefusion/models-3.0.0/resolve/main/arcface_w600k_r50.onnx` (third-party ONNX mirror of InsightFace `w600k_r50`).
- **Software License:** MIT (InsightFace Python library code only).
- **Pretrained Weight License:** **InsightFace Non-Commercial Research Only.** Official InsightFace README explicitly states that pretrained models and datasets are available strictly for non-commercial research purposes; public/hosted or commercial service operation requires a separate license from InsightFace (`contact@insightface.ai`).
- **Training-Data Restrictions:** Trained on WebFace600K (academic/non-commercial research dataset).
- **Hosted Inference:** **PROHIBITED** without written license from InsightFace (even for a 100% free public web service — "free to end users" is not guaranteed to qualify as private academic research).
- **Redistribution / Conversion:** **PROHIBITED** in public repositories or distributable container images.
- **Compatibility:** `input_size=112`, `output_latent_dim=512`.
- **Hardware & Providers:** `DmlExecutionProvider` (batch=1 only on DirectML), `CUDAExecutionProvider`, `CPUExecutionProvider`; ~350 MiB VRAM.

### 2.4 `ghost_1_256` (`ghost_1_256.onnx`) — **BLOCKED (`blocked`)**
- **Architecture:** GHOST 1.0 AEI-Net / UNet face replacement generator (`256×256` aligned RGB + `512`-D converted identity latent -> `256×256` RGB).
- **Original Author / Rightsholder:** AI-Forever / Sber AI (upstream PyTorch); FaceFusion `models-3.0.0` (third-party ONNX conversion).
- **Upstream Repository:** `https://github.com/ai-forever/ghost`
- **Weight Distribution Source:** `https://huggingface.co/facefusion/models-3.0.0/resolve/main/ghost_1_256.onnx`
- **Software License:** Apache-2.0 (upstream PyTorch source repository).
- **Pretrained Weight License:** **UNVERIFIED / BLOCKED.** Three independent blockers prevent public clearance:
  1. Upstream training relies on **VGGFace2** and **CelebA-HQ** (academic/non-commercial dataset terms) plus InsightFace/ArcFace supervision during training.
  2. The `.onnx` file in use is a **third-party conversion** (`facefusion/models-3.0.0`) lacking an official upstream rightsholder checksum or weight-redistribution grant.
  3. AI-Forever has not confirmed in writing whether hosted public inference of the converted ONNX weights is permitted.
- **Hosted Inference / Redistribution / Conversion:** **UNVERIFIED — TREATED AS BLOCKED.**
- **Compatibility:** `input_size=256`, `requires_latent_dim=512`, `requires_converter=arcface_converter_ghost`.
- **Hardware & Providers:** `DmlExecutionProvider`, `CUDAExecutionProvider`, `CPUExecutionProvider`; ~1,400 MiB VRAM.

### 2.5 `arcface_converter_ghost` (`arcface_converter_ghost.onnx`) — **BLOCKED (`blocked`)**
- **Architecture:** Linear/MLP latent space adapter mapping `512`-D ArcFace vectors into GHOST 1.0's `512`-D style space.
- **Original Author / Rightsholder:** AI-Forever / Sber AI (upstream PyTorch); FaceFusion `models-3.0.0` (third-party ONNX conversion).
- **Upstream Repository:** `https://github.com/ai-forever/ghost`
- **Weight Distribution Source:** `https://huggingface.co/facefusion/models-3.0.0/resolve/main/arcface_converter_ghost.onnx`
- **Software License:** Apache-2.0 (upstream code).
- **Pretrained Weight License:** **UNVERIFIED / BLOCKED** — inherits the same third-party conversion provenance gap and direct coupling to InsightFace ArcFace `512`-D latent representations.
- **Compatibility:** `input_latent_dim=512`, `output_latent_dim=512`.
- **Hardware & Providers:** `DmlExecutionProvider`, `CUDAExecutionProvider`, `CPUExecutionProvider`; ~128 MiB VRAM.

---

## 3. Enforcement in Code

`backend/app/engine/models.py` enforces explicit `ELIGIBILITY_STATES`:
- `research_only`
- `verification_pending`
- `public_inference_permitted`
- `redistribution_permitted`
- `blocked`
- `revoked`

`public_release_eligibility()` requires EVERY model marked `required_for_replacement=true` to pass:
1. Exact file size & SHA-256 verification on disk.
2. `revoked == False` and `eligibility_state != "revoked"`.
3. `eligibility_state in {"public_inference_permitted", "redistribution_permitted"}`.
4. `public_eligible == True`, `provenance_verified == True`, and `public_service_rights == "permitted"`.

In `deployment_profile="public"`, `require_ai_enabled()` additionally enforces a **mandatory cryptographically signed** owner release authorization (`Ed25519` or `HMAC-SHA256`) bound to the manifest SHA-256, model SHA-256s, exact `release_version`, non-expired `expires_at`, and all mandatory release gates. No UI toggle or environment variable can override legal eligibility.
