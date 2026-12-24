# Morphix AI — AI Model Clearance Status (Phase 3.4)

**Audit Date:** 2026-12-21  
**Overall Public AI Release Gate (`G02_AI_MODEL_CLEARANCE`):** **BLOCKED (Fail-Closed `503`)**  
**Zero-Spend Policy:** No external rightsholder emails have been transmitted, no model licenses or datasets have been purchased, and no restricted model weights are redistributed in source control or container images.

---

## 1. Five-Model Inventory & Provenance Status (`backend/models/manifest.json` Schema `3.3`)

| Model | Size | SHA-256 Verified | Software License | Weight License & Provenance | Explicit State | Public Eligibility |
|---|---:|---|---|---|---|---|
| `face_detection_yunet_2023mar.onnx` | 232,589 B | Yes | MIT | MIT (OpenCV Zoo official) | `public_inference_permitted` | **CLEARED** |
| `face_landmarker.task` | 3,758,596 B | Yes | Apache-2.0 | Apache-2.0 (Google MediaPipe official) | `public_inference_permitted` | **CLEARED** |
| `arcface_w600k_r50.onnx` | 174,388,474 B | Yes | MIT | **InsightFace Non-Commercial Research Only** (`WebFace600K`) | `research_only` | **BLOCKED** |
| `ghost_1_256.onnx` | 514,902,950 B | Yes | Apache-2.0 | **Unverified FaceFusion ONNX conversion + VGGFace2/CelebA-HQ dataset restrictions** | `verification_pending` | **BLOCKED** |
| `arcface_converter_ghost.onnx` | 20,993,559 B | Yes | Apache-2.0 | **Unverified conversion + 512-D ArcFace latent dependency** | `verification_pending` | **BLOCKED** |

> **Application vs. Weight Separation:** Root `LICENSE` (Apache-2.0) and `NOTICE` apply strictly to Morphix AI's application source code. They confer **zero** public-service or redistribution rights over the three blocked pretrained model artifacts.

---

## 2. Phase 3.4 Cryptographic Release Authorization (`verify_release_authorization()`)

Hardened in `backend/app/engine/interfaces.py` and `backend/app/engine/models.py` (verified in `tests/test_phase34.py`):
- **Audited PyCA `cryptography==51.0.1` Ed25519** replaces the Phase 3.3 custom pure-Python Ed25519 implementation.
- **Multi-key rotation & revocation:** Supports `MORPHIX_RELEASE_AUTHORIZATION_PUBKEYS` (key-ID map) and `MORPHIX_RELEASE_AUTHORIZATION_REVOKED_KEY_IDS`, binding `key_id` into the canonical signed payload.
- **Strict fail-closed enforcement:** Missing keys, unsigned approvals, invalid hex lengths, non-canonical encodings, revoked keys/approvals, expired timestamps, manifest/model digest drift, or any incomplete required gate (`1..13`) immediately return `eligible=False` (`503`).

---

## 3. Three Strategic Approaches Evaluated in Phase 3.4

| Approach | Summary | Current Status |
|---|---|---|
| **Approach A — Existing Model Licensing** | Owner-ready unsent permission inquiries (`docs/MODEL_LICENSING_INQUIRIES.md`) to InsightFace AI Technology Limited (`insightface.ai`) and AI-Forever / Sber (`ai-forever/ghost`) covering free public hosted inference, non-commercial public operation, self-hosting, ONNX conversion, and dataset restrictions. | **Prepared, NOT sent** (awaiting owner approval; silence never equals permission). |
| **Approach B — Clean-Room Replacement** | Reproducible dated literature/registry search (`docs/MODEL_ALTERNATIVES_REPORT.md`, 2026-12-21) confirmed no verified MIT/Apache-2.0 one-shot neural face-swap ONNX generator exists with clean commercial/public weight + dataset rights. Full clean-room training feasibility plan + NLnet grant draft (`docs/GRANT_APPLICATION_DRAFTS.md`) prepared. | **Feasibility & grant drafts ready** (zero spend incurred). |
| **Approach C — Legally Cleared Experimental Geometric Compositing** | Implemented isolated CPU-only Delaunay mesh-warping prototype (`backend/app/engine/experimental_geometric.py`, MIT YuNet + Apache-2.0 MediaPipe only, `PUBLIC_RELEASE_ELIGIBLE = False`) and benchmarked head-to-head against GHOST 1.0 (`docs/GEOMETRIC_COMPOSITING_FEASIBILITY.md`). | **NOT ADOPTED for public release** (preserves landmarks well on frontal frames, but cannot synthesize relighting, skin texture, teeth/interior-mouth geometry, or >25° head pose; clearly inferior to neural face replacement). |
