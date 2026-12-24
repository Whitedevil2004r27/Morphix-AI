# Morphix AI Model Inventory & Licensing Audit (Phase 2.9)

**Manifest:** [backend/models/manifest.json](backend/models/manifest.json) (current schema `3.3`, historical audit schema `2.9`)
**Audited:** 2026-12-19 against official upstream repositories and license documentation.
**Public Deployment Status:** **BLOCKED** — `public_release_eligibility()` fails closed (`eligible: false`, 3 required models blocked). Public AI endpoints return `503` even if `MORPHIX_PUBLIC_AI_ENABLED=true`.

> **Separation of Rights:** Application source code licensing ([docs/OPEN_SOURCE_LICENSE_EVALUATION.md](docs/OPEN_SOURCE_LICENSE_EVALUATION.md)) is legally separate from pretrained AI model weights. Do NOT ship or redistribute restricted or unverified weights with this repository.

## Optional 512 px local research pair

The [FaceFusion models-3.0.0 repository](https://huggingface.co/facefusion/models-3.0.0/tree/main) provides the unofficial SimSwap 512 generator (239,249,034 bytes) and ArcFace-to-SimSwap converter (20,993,559 bytes). [SimSwap upstream](https://github.com/neuralchen/SimSwap) and the third-party ONNX conversion have separate provenance. This project treats the pair as noncommercial local research only, with public and redistribution rights unverified. Both files are ignored by Git. The manifest records hashes and compatibility. The job service refuses SimSwap outside the local profile even if other release gates change. Existing GHOST authorization cannot authorize this pair.

## Five base local research models

| Model | Developer / Official Source | Software License | Pretrained Weight & Data License | Redistribution | Public Service Eligibility | SHA-256 |
|---|---|---|---|---|---|---|
| **OpenCV YuNet** (`face_detection_yunet_2023mar.onnx`, 232,589 B) | Wei Wu / OpenCV Zoo (`github.com/opencv/opencv_zoo`) | MIT | MIT (retain copyright & license notice) | Permitted with notice | **`true` (`permitted`)** | `8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4` |
| **MediaPipe Face Landmarker** (`face_landmarker.task`, 3,758,596 B) | Google MediaPipe (`github.com/google-ai-edge/mediapipe`) | Apache-2.0 | Apache-2.0 (retain license & notices) | Permitted with notice | **`true` (`permitted`)** | `64184e229b263107bc2b804c6625db1341ff2bb731874b0bcc2fe6544e0bc9ff` |
| **GHOST 1.0 Generator** (`ghost_1_256.onnx`, 514,902,950 B) | AI-Forever / Sber AI (`github.com/ai-forever/ghost`); ONNX conversion via `facefusion/models-3.0.0` | Apache-2.0 | **Unverified:** upstream repo is Apache-2.0, but training datasets (VGGFace2 / CelebA-HQ) carry non-commercial research restrictions and third-party ONNX conversion rights are unverified | **Prohibited** | **`false` (`unverified`)** | `4eac28021ae80128e9262080cf0da850e3190e41862650c9e805f9a516b3e924` |
| **GHOST Identity Converter** (`arcface_converter_ghost.onnx`, 20,993,559 B) | AI-Forever / Sber AI; ONNX conversion via `facefusion/models-3.0.0` | Apache-2.0 | **Unverified:** couples to InsightFace ArcFace embedding space; conversion provenance and dataset rights unverified | **Prohibited** | **`false` (`unverified`)** | `8ab5e21f9779a025e255e42bcaaea23c6d69a7143d2ae91b81d388ddc7212df1` |
| **ArcFace WebFace600K R50** (`arcface_w600k_r50.onnx`, 174,388,474 B) | DeepInsight / InsightFace (`github.com/deepinsight/insightface`) | MIT | **Restricted: Non-Commercial Research Only** (WebFace600K pretrained weights require a commercial license from InsightFace AI Technology Limited) | **Prohibited** | **`false` (`restricted_non_commercial_research_only`)** | `f1f79dc3b0b79a69f94799af1fffebff09fbd78fd96a275fd8f0cbbea23270d1` |

## Alternative Model Research (Phase 2.9)

Evaluated candidate replacements for public-service legality, ONNX/DirectML/CPU compatibility, and 4 GiB VRAM fit:

| Candidate | Role | Software / Weight License | Hardware / ONNX Fit | Assessment |
|---|---|---|---|---|
| **OpenCV Zoo SFace** (`face_recognition_sface`) | Identity encoder | **Apache-2.0 (code + ONNX weights)** | Lightweight ONNX, CPU & DirectML compatible | **Cleared for identity verification**, but cannot drop directly into GHOST without retraining an SFace-to-generator converter. |
| **AdaFace** | Identity encoder | MIT code / **Non-commercial research weights** (MSU Technologies license required) | ONNX exportable | **Blocked** — same non-commercial pretrained weight restriction as InsightFace. |
| **InsightFace `inswapper_128`** | Face swap | MIT code / **Non-commercial research weights** | Lightweight ONNX | **Blocked** — explicitly non-commercial research only without paid InsightFace agreement. |
| **SimSwap** | Face swap | **CC-BY-NC 4.0** (non-commercial) | Older GAN | **Blocked** — strictly non-commercial and unmaintained. |
| **GHOST 2.0** (`ai-forever/ghost`) | Head swap / reenactment | Apache-2.0 repo, heavy pipeline (PyTorch3D, DECA, EMOCA) + research datasets | Heavy GPU (>4 GiB VRAM), complex non-ONNX deps | **Unsuitable** as drop-in for 4 GiB DirectML & still inherits non-commercial sub-component/dataset questions. |

### Conclusion
No drop-in, permissively licensed, dataset-cleared, 4 GiB DirectML/ONNX-compatible face-replacement generator + identity pair is currently available off the shelf. Therefore:
1. The existing working local research pipeline is preserved intact for **local noncommercial research only**.
2. Public AI processing remains **fail-closed (`503`)** via `public_release_eligibility()`.
3. Clearing public deployment requires either (a) obtaining an explicit public-service weight license from upstream rightsholders, or (b) training/sourcing an Apache-2.0/MIT generator conditioned on a permissively licensed encoder (such as OpenCV SFace) trained on properly cleared data.
