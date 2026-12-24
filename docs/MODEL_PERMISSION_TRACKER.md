# Morphix AI — AI Model Permission Tracker (Phase 3.5)

**Last Updated:** 2026-12-22  
**Gate Status (`G02_AI_MODEL_CLEARANCE`):** **`BLOCKED`**  
**Transmission Status:** **ALL EXTERNAL INQUIRIES REMAIN `UNSENT`** (zero emails sent; silence is never treated as permission; no licensing agreement accepted automatically).

---

## 1. Per-Artifact Permission & Inquiry Status

| Model Key | Artifact & Exact Size | SHA-256 (Prefix) | Rightsholder / Primary Contact Channel | Software License | Weight / Hosted-Use Status | Inquiry Draft Status | Gate 2 Disposition |
|---|---|---|---|---|---|---|---|
| `yunet` | `face_detection_yunet_2023mar.onnx` (`232,589 B`) | `8f2383e4...552fa4` | OpenCV Zoo (`github.com/opencv/opencv_zoo`) | MIT | MIT weights — **Public inference permitted** | Not required | **CLEARED** |
| `mediapipe_face_landmarker` | `face_landmarker.task` (`3,758,596 B`) | `64184e22...0bc9ff` | Google MediaPipe (`github.com/google-ai-edge/mediapipe`) | Apache-2.0 | Apache-2.0 weights — **Public inference permitted** | Not required | **CLEARED** |
| `arcface_w600k_r50` | `arcface_w600k_r50.onnx` (`174,388,474 B`) | `f1f79dc3...3270d1` | InsightFace AI Technology Limited (`contact@insightface.ai`, `https://www.insightface.ai/`, `github.com/deepinsight/insightface`) | MIT | **Non-Commercial Research Only** (WebFace600K) | **`DRAFT_READY_FOR_OWNER_REVIEW` (UNSENT)** — Draft 1 in [`MODEL_LICENSING_INQUIRIES.md`](MODEL_LICENSING_INQUIRIES.md) | **BLOCKED** |
| `ghost_1_256` | `ghost_1_256.onnx` (`514,902,950 B`) | `4eac2802...b3e924` | AI-Forever / Sber (`github.com/ai-forever/ghost`) + FaceFusion ONNX conversion provenance | Apache-2.0 | **Unverified weight/ONNX conversion rights + VGGFace2/CelebA-HQ dataset restrictions** | **`DRAFT_READY_FOR_OWNER_REVIEW` (UNSENT)** — Draft 2 in [`MODEL_LICENSING_INQUIRIES.md`](MODEL_LICENSING_INQUIRIES.md) | **BLOCKED** |
| `arcface_converter_ghost` | `arcface_converter_ghost.onnx` (`20,993,559 B`) | `8ab5e21f...212df1` | AI-Forever / GHOST ONNX conversion contributors (`github.com/ai-forever/ghost`) | Apache-2.0 | **Unverified conversion rights + 512-D ArcFace latent dependency** | **`DRAFT_READY_FOR_OWNER_REVIEW` (UNSENT)** — Covered in Draft 2 | **BLOCKED** |

---

## 2. Ten Mandatory Questions Covered in Every Owner-Reviewable Draft

Every draft in [`docs/MODEL_LICENSING_INQUIRIES.md`](MODEL_LICENSING_INQUIRIES.md) requests explicit written confirmation on:
1. Free (`$0`, no-paywall, no-ad) public hosted inference rights.
2. Non-commercial public service operation (distinct from academic offline R&D).
3. Integration into an Apache-2.0 open-source application (with weights kept separate).
4. Self-hosting rights for independent non-commercial users.
5. Model weight redistribution (vs. user-downloaded official source weights).
6. ONNX conversion & format adaptation rights.
7. Fine-tuning / modification rights.
8. Exact attribution & notice wording required.
9. Upstream training-data restrictions (WebFace600K, VGGFace2, CelebA-HQ) affecting public inference.
10. Revocation conditions, term limits, and written authorization artifact format.

## 3. Owner Action Required to Advance Approach A

1. Review Draft 1 (InsightFace) and Draft 2 (AI-Forever) in [`docs/MODEL_LICENSING_INQUIRIES.md`](MODEL_LICENSING_INQUIRIES.md).
2. Explicitly approve and send from the owner's official email address (or decide to proceed solely via Approach B clean-room training in [`docs/CLEAN_ROOM_MODEL_DEVELOPMENT.md`](CLEAN_ROOM_MODEL_DEVELOPMENT.md)).
3. Store any written legal response outside public Git and record verified terms here before updating `manifest.json`.
