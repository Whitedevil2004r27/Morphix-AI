# Morphix AI — Clean-Room AI Model Development Plan (Approach B — Phase 3.5)

**Status:** `RESEARCH_AND_PLANNING_COMPLETE` (Zero training initiated; zero unauthorized datasets collected; zero external spend)  
**Target Architecture:** 100% Apache-2.0 / MIT legally cleared identity encoder + one-shot neural face replacement generator running within **4 GiB VRAM** on Windows DirectML (`DmlExecutionProvider`), Linux CUDA, and CPU fallback via ONNX Runtime.

---

## 1. Target Pipeline Architecture (Modular Plug-In to Existing `ModelRegistry`)

| Component | Target Architecture | Cleared Status | ONNX / DirectML / CPU | Target Size & VRAM | Notes |
|---|---|---|---|---|---|
| **Face Detection** | OpenCV Zoo YuNet (`2023mar`) | **Already Cleared (MIT)** | Yes / Yes / Yes | `0.23 MB` / `~32 MiB` | Retained unchanged |
| **478-pt Landmarks & Blendshapes** | Google MediaPipe Face Landmarker | **Already Cleared (Apache-2.0)** | LiteRT CPU | `3.76 MB` / `~64 MiB` | Retained unchanged |
| **Clean-Room Identity Encoder** | MobileFaceNet-512 or ResNet-34-512 (ArcMargin / CosFace) | **Clean-Room Target** | ONNX Opset 17 (FP32/FP16) | `~35–95 MB` / `~180 MiB` | Outputs normalized `512`-D vector compatible with `IdentityEncoderProtocol` |
| **Clean-Room Face Generator** | Lightweight 256×256 UNet/AEI-Net with AdaIN identity injection & expression skip-connections (~35–65M params) | **Clean-Room Target** | ONNX Opset 17 (FP32/FP16) | `~140–260 MB` / `~1,100 MiB` | Directly implements `FaceGeneratorProtocol`; fits comfortably inside RTX 2050 4 GiB VRAM (`<1.6 GiB` total pipeline VRAM) |
| **Occlusion & Segmentation** | MediaPipe 478-pt mask + OpenCV contrast/motion heuristic (optional lightweight Apache-2.0 BiSeNet trained only on cleared masks later) | **Cleared algorithmic baseline** | CPU / ONNX | `0 MB` (`~40 MB` optional) | Preserves unselected faces & foreground objects |
| **Restoration & Stabilization** | Morphix bounded luminance recovery + EMA `TemporalStabilizer` | **Cleared (Apache-2.0)** | CPU | `0 MB` | Zero restricted GFPGAN/CodeFormer weights |

---

## 2. Consent-Based & Synthetic Training-Data Strategy (Zero Scraping)

Morphix AI will **NEVER** scrape public social media, celebrity photos, or datasets with ambiguous/academic-only terms (e.g., VGGFace2, CelebA-HQ, MS-Celeb-1M, FFHQ without clean commercial/public-service biometric rights).

1. **Tier 1 — Licensed / Open-Cleared 3D Synthetic Multi-View Identities:** Generate or license procedurally rendered 3D multi-view, multi-lighting, multi-expression human head datasets (~50,000–150,000 synthetic identities with explicit Apache-2.0/CC0 asset provenance) for identity-encoder pretraining and multi-pose geometric invariance.
2. **Tier 2 — Explicitly Consented Adult Studio Video Dataset:** Partner with academic ethics-board (IRB) / public-interest media studios or commission opt-in consented adult talking-head recordings (~300–500 hours, written model release explicitly permitting open-source neural model training and free public-service inference, with participant withdrawal ledger prior to weight freeze).
3. **Dataset Governance:** Maintain an immutable provenance ledger (consent form ID, license grant, SHA-256 manifest, exclusion of minors, demographic diversity audit across skin tones, ages, facial hair, glasses, and lighting).

---

## 3. Realistic Compute, Cost, Milestone & Maintenance Estimates *(Estimates Only — Unverified Until Grant Execution)*

| Milestone | Scope | Estimated Compute | Est. Commercial Cloud Cost | Grant / Academic Path | Duration |
|---|---|---|---:|---:|---|
| **M1 — Data Provenance & Synthetic Generator** | Ethics/legal dataset sign-off + synthetic multi-view pipeline + clean-room loader | `200` A100-hr (rendering/prep) | `\$400–\$1,000` | `\$0` (NLnet / academic compute) | 6–8 weeks |
| **M2 — Clean-Room Identity Encoder (512-D)** | Train MobileFaceNet/ResNet-34 on synthetic + consented faces; ONNX export & parity check | `300–600` A100-hr | `\$600–\$1,800` | `\$0` (grant) | 4–6 weeks |
| **M3 — Clean-Room 256×256 Generator** | Train identity-conditioned UNet/AEI-Net (perceptual + identity + landmark + temporal losses) | `1,200–2,500` A100-hr | `\$2,400–\$6,500` | `\$0` (grant) | 8–12 weeks |
| **M4 — ONNX Quantization, DirectML & Quality Gate** | FP32/FP16 ONNX export, RTX 2050 4 GiB VRAM verification, 14-scenario consented adult review (`G07`) | Local RTX 2050 + `100` A100-hr | `\$200–\$400` | `\$0` | 4–6 weeks |
| **Total Estimated Program** | End-to-end clean-room Apache-2.0 weights | **`~1,800–3,400` A100-hr** | **`\$3,600–\$9,700` compute** (+ consented studio capture `\$5k–\$25k` if commissioned) | **Eligible under NLnet €5k–€50k+ / academic partnership** | **~6–8 months** |

---

## 4. Distribution, Integration & Long-Term Maintenance

- **Zero API/UI Rewrite Needed:** New weights register in `backend/models/manifest.json` with `weight_license: "Apache-2.0"`, `provenance_verified: true`, `public_service_rights: "permitted"`, `eligibility_state: "public_inference_permitted"`, and verified SHA-256 digests; `ModelRegistry.check_pipeline_compatibility()` validates exact `512`-D matching and provider support automatically.
- **Weight Distribution:** Published separately from application source (e.g., Hugging Face / Zenodo with signed SHA-256 manifests and dataset provenance cards).
- **Maintenance:** Annual security/bias re-evaluation, revocation support via `ModelRegistry`, and strict preservation of mandatory visible + metadata AI disclosure.
