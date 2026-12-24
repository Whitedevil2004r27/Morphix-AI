# Morphix AI — Long-Term AI Model Clearance Strategy (Phase 3.1)

**Status:** Public AI processing remains **fail-closed (`503`)** via the Phase 3.1 digest-bound triple-lock gate (`MORPHIX_PUBLIC_AI_ENABLED=true` + digest-bound `MORPHIX_PUBLIC_RELEASE_AUTHORIZATION` JSON/file verified by `verify_release_authorization()` against `manifest.json` SHA-256 and exact cleared model SHA-256s + manifest `public_eligible=true` & `provenance_verified=true`). Bare non-empty strings (e.g. `"true"`) are rejected.
**Eligible Today:** OpenCV YuNet (MIT), MediaPipe Face Landmarker (Apache-2.0).
**Blocked Today:** `arcface_w600k_r50.onnx` (InsightFace Non-Commercial Research Only), `ghost_1_256.onnx` & `arcface_converter_ghost.onnx` (unverified third-party ONNX conversion + VGGFace2/CelebA-HQ non-commercial dataset provenance).

---

## Approach A — Obtain Explicit Public-Service Permissions

### Rightsholders & Required Permissions
1. **InsightFace AI Technology Limited (`contact@insightface.ai`, `github.com/deepinsight/insightface`):**
   - Required right: Non-exclusive license to host `arcface_w600k_r50.onnx` (or a cleared identity encoder weight) on a **completely free, public, non-monetized web service** (and clarification of whether self-hosters must download weights separately).
   - Indicative commercial considerations: Commercial SDK/weight agreements are typically negotiated annually per deployment/seat; verify explicitly whether free public services require a commercial agreement (InsightFace treats public SaaS as commercial even if free).
2. **AI-Forever / Sber AI (`github.com/ai-forever/ghost`) & Dataset Provenance:**
   - Upstream code & repo are Apache-2.0, **but** VGGFace2 / CelebA-HQ training datasets carry academic/non-commercial caveats, and the FaceFusion ONNX conversion lacks an official upstream signed checksum.
   - Required action: Obtain written clarification on whether official AI-Forever weights (converted directly from upstream checkpoints by Morphix rather than third-party mirrors) may be hosted on a free public service, OR transition to Approach B.

### Draft Permission Request Template (For Owner Review — NOT SENT)

> **Subject:** Public Non-Commercial / Free Open-Source Service Weight Licensing Inquiry — Morphix AI
>
> Hello [InsightFace Licensing Team / AI-Forever Maintainers],
>
> We are developing **Morphix AI**, a free, login-free, open-source AI video editing Studio with strict consent controls, revocable grants, abuse reporting, and mandatory visible & metadata AI disclosure on every generated frame. We do not redistribute pretrained weights in our repository.
>
> Before enabling any public-facing demo or free public web hosting, we want to ensure full legal compliance for `[model_filename]` (`SHA-256: ...`). Could you please clarify:
> 1. Whether hosting inference for this model on a completely free, non-monetized public web service requires a commercial weight license.
> 2. Available licensing terms, fees, attribution requirements, and acceptable-use clauses for a free open-source platform.
> 3. Any training-dataset restrictions downstream operators must observe.
>
> Best regards,
> [Project Owner Name & Contact]

---

## Approach B — Legally Cleared Replacement Architecture

### 1. Cleared Identity Encoder: OpenCV Zoo SFace
- **License:** Apache-2.0 (both code and ONNX weights in `opencv/opencv_zoo`).
- **Hardware:** Lightweight ONNX (~38 MB), compatible with CPU, DirectML, and CUDA.
- **Architectural Constraint:** SFace outputs a 128-D normalized embedding in its own latent space — it **cannot** be dropped directly into `ghost_1_256.onnx` (which expects 512-D InsightFace ArcFace latents mapped through `arcface_converter_ghost.onnx`).

### 2. Compatible Generator Architecture & Training Requirements
To pair a generator cleanly with SFace (or another permissively licensed encoder):
- **Architecture:** 256×256 or 512×512 AAD-ResBlk / U-Net style one-shot face swapper conditioned on SFace embeddings + MediaPipe 478-pt / 5-pt alignment, exported cleanly to ONNX FP16/FP32 for CPU, DirectML, and CUDA.
- **Legitimate Training Data:** Must use explicitly consented, commercial-cleared facial datasets (e.g., licensed synthetic multi-view faces + explicitly consented studio actor datasets with signed biometric model-training releases) — **never** unconsented web scrapes or VGGFace2/CelebA-HQ.
- **Estimated Compute & Cost (Order-of-Magnitude Estimate — NOT Executed):**
  - Training data licensing & curation: \$10,000–\$50,000+ (licensed studio/synthetic dataset)
  - GPU training (e.g., 4–8× A100/H100 for 3–7 days at 256²–512²): ~\$2,000–\$8,000 cloud compute
  - Storage & checkpoint versioning: ~2–5 TB object storage (~$50–\$150/month during training)
- **Independent Quality & Safety Validation Criteria:**
  - Evaluate on explicitly consented real adult conversational clips (separated from synthetic fixtures).
  - Measure identity preservation using an **independent** face-recognition evaluator (not the training encoder), temporal flicker, lip-sync/expression fidelity, occlusion preservation (hands, glasses, hair), skin-tone fairness across Fitzpatrick I–VI, and 4 GiB DirectML VRAM budget compliance (<2.5 GiB peak).
