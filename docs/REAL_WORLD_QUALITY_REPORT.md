# Morphix AI — Real-World Quality Validation & Preparation Report (Phase 3.5)

**Audit Date:** 2026-12-22  
**Owner-Confirmed Status (Approval E):** Authorized real-world adult footage is **UNAVAILABLE** (`%LOCALAPPDATA%\MorphixAI\storage\test_media\authorized_adults` remains empty, `0` files). Per Approval E, Morphix AI does **not** request footage again in Phase 3.5, refuses to download unauthorized internet footage, and keeps **Gate 7 (`G07_REAL_WORLD_QUALITY`) strictly `BLOCKED`**.

---

## 0. Phase 3.5 Targeted Synthetic Occlusion & Quality Comparison

To evaluate occlusion protection quantitatively using authorized synthetic assets without fabricating real-world perceptual evidence, Phase 3.5 swept a synthetic foreground bar across the lower face over frames `32–64` of a 96-frame `480p` clip and compared Morphix AI's two cleared algorithmic occlusion modes (`standard` contrast vs. `enhanced` contrast + motion):

| Occlusion Mode | Throughput (FPS) | BG PSNR (dB) | Temporal Flicker Δ MAD | Landmark Consistency NME | Net Change vs. `standard` |
|---|---:|---:|---:|---:|---|
| **`standard`** (Contrast only) | `12.47 FPS` | `67.36 dB` | `0.578` | `0.0864` | Baseline |
| **`enhanced`** (Contrast + Motion, default) | `11.03 FPS` | `67.36 dB` | **`0.454`** | **`0.0687`** | **-21.5% flicker Δ · -20.5% landmark drift** (`-11.5%` FPS) |

*Scope Limitation:* This synthetic test confirms that `enhanced` contrast+motion cues measurably reduce jitter and landmark drift under dark high-contrast occlusions; it does **not** solve skin-toned hand occlusions or prove human perceptual realism on real conversational speech.

---

## 0.5 Ready-to-Use Real-World Validation Protocol & Consent Package (Pending Future Adult Media)

Approval E remains deferred. No recruitment or footage request is authorized. Before a future approved evaluation, verify Forms A–C privately for every depicted adult, clip and portrait. Use the earlier of the consent deadline and 30 days. On withdrawal immediately stop use, revoke access and cancel processing. Within 24 hours verify deletion of inputs, crops, outputs and test copies, retain a private deletion receipt, exclude revoked material from restores and invalidate dependent scores. Record any unresolved deletion privately and keep G07 blocked.

1. **Written Consent Forms (Separate Artifacts Stored Outside Git):**
   - *Form A — Adult Participant Identity & Age Verification:* Confirms participant is ≥18 years old, voluntarily participating, and grants revocable non-commercial testing permission.
   - *Form B — Reference Portrait Authorization:* Names exact portrait SHA-256, permitted target clips, and prohibits redistribution.
   - *Form C — Video Processing Permission & Withdrawal Notice:* Documents exact storage path (`%LOCALAPPDATA%\MorphixAI\storage\test_media\authorized_adults`), `30`-day max retention default, and 24-hour withdrawal erasure right (permanent deletion + SHA-256 deletion receipt).
2. **14-Scenario Human Perceptual Scoring Rubric (1–5 Scale, 100%-Zoom Frame Stepping):**
   - Scenarios: (1) Frontal speech/lip-sync, (2) Rapid blinks & eye gaze, (3) Broad smile/teeth, (4) Left/right ±30° head turn, (5) Hair across brow/cheek, (6) Hand crossing mouth, (7) Eyeglasses glare/frames, (8) Warm/cool lighting shift, (9) Diverse Fitzpatrick skin tones I–VI, (10) Facial hair/beards, (11) Multi-face unselected-person preservation, (12) Fast camera motion blur, (13) Close-up 1080p face (>320 px), (14) Hard scene cut recovery.
   - **Gate 7 Acceptance Thresholds:** Mean human score ≥ `4.0 / 5.0` on frontal/expression/unselected-face preservation; zero severe uncanny mouth/eye failures on standard frontal speech; `0` unselected-face contamination; `100%` visible + metadata AI disclosure legibility; all limitations on >30° pose and skin-tone hands documented openly.

---

## 1. Extended Independent Evaluation Harness (`backend/app/engine/quality_metrics.py`)

In Phase 3.3–3.4, Morphix AI built and extended an **independent evaluation module** (`backend/app/engine/quality_metrics.py`) that uses **zero restricted neural weights** (MIT YuNet + Apache-2.0 MediaPipe Face Landmarker + OpenCV/NumPy/PyAV only), explicitly tagging output with `metric_scope: "pixel_and_landmark_preservation_only"` so automated metrics are **never conflated with human perceptual photorealism**:

- **Pixel & Background Metrics:** `background_psnr_db`, `unselected_preservation_mad`, `temporal_flicker_orig_mad` / `gen_mad` / `delta_mad`, `boundary_seam_ratio`, `skin_tone_lab_delta_e`.
- **Phase 3.4 Facial Geometry & Expression Metrics (`include_landmarks=True`, Apache-2.0 MediaPipe 478-pt):**
  - `landmark_consistency_nme`: Inter-ocular normalized mean Euclidean error across inner facial landmarks (eyes, brows, nose, mouth) between original and generated frames.
  - `lip_sync_aperture_mae`: Normalized mouth vertical/horizontal aperture error (quantifies speech/lip-sync motion preservation).
  - `blink_preservation_mae`: Normalized eye-aspect-ratio (EAR) error across blinks.
  - `expression_preservation_mae`: Mean absolute error across MediaPipe expression blendshapes (or geometric brow/smile proxies when blendshapes are unavailable).

### Phase 3.4 Synthetic Landmark & Approach C vs. Neural Comparison (96-frame `public/original.mp4` + `public/result.webp`)

| Pipeline | Speed (FPS) | BG PSNR (dB) | Unselected MAD | Flicker Δ MAD | Skin LAB ΔE | Landmark NME | Lip-Sync MAE | Blink MAE | Expression MAE |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| **Neural GHOST 1.0 (RTX 2050 DirectML, Balanced)** | 11.48+ | 60.13 dB | 0.0482 | -0.250 | 0.70 | 0.0248 | 0.0086 | 0.0389 | 0.0052 |
| **Approach C Experimental Geometric (CPU-only, Cleared)** | 7.77 | 60.04 dB | 0.0483 | -0.183 | 0.54 | 0.0115 | 0.0096 | 0.0153 | 0.0060 |

> **Critical Interpretation Warning (PSNR ≠ Photorealism):** High background PSNR (`>60 dB`) and low landmark NME prove that background pixels, audio timing, and geometric motion tracks are preserved without drift. They do **NOT** prove convincing human identity transfer, skin lighting realism, teeth/mouth interior synthesis, or artifact-free side profiles. As documented in [GEOMETRIC_COMPOSITING_FEASIBILITY.md](GEOMETRIC_COMPOSITING_FEASIBILITY.md), Approach C achieves lower landmark NME simply because affine triangle warping pins landmarks verbatim—yet produces visible texture stretching and fails under head rotation (>25°), so it is **NOT** adopted for public release.

---

## 2. Synthetic Baseline Measurements (Bundled `public/original.mp4` + `public/result.webp`, RTX 2050 DirectML)

| Resolution & Preset | Frames Evaluated | Background PSNR (dB) | Unselected MAD | Temporal Flicker Δ MAD | Boundary Seam Ratio | Skin Tone LAB ΔE | Audio Sync (6.00 s clip) |
|---|---:|---:|---:|---:|---:|---:|---:|
| **480p Fast** | 48 | 65.65 dB | 0.0103 | +0.132 | 1.141 | 1.39 | 6.00 s (0 skipped) |
| **480p Balanced** | 48 | 65.88 dB | 0.0099 | +0.037 | 1.238 | 1.03 | 6.00 s (0 skipped) |
| **480p High** | 48 | 65.66 dB | 0.0104 | +0.096 | 1.208 | 1.02 | 6.00 s (0 skipped) |
| **720p Fast** | 48 | 60.99 dB | 0.0229 | +0.336 | 0.930 | 0.81 | 6.00 s (0 skipped) |
| **720p Balanced** | 48 | 62.38 dB | 0.0178 | +0.211 | 0.956 | 0.48 | 6.00 s (0 skipped) |
| **720p High** | 48 | 62.29 dB | 0.0180 | +0.277 | 0.673 | 0.48 | 6.00 s (0 skipped) |
| **1080p Balanced** | 48 | 66.68 dB | 0.0085 | +0.107 | 0.931 | 0.46 | 6.00 s (0 skipped) |

---

## 3. Explicit Limitations & What Synthetic Metrics CANNOT Prove

1. **No Real-World Conversational Proof Yet:** Synthetic fixtures (`public/original.mp4` + `public/result.webp`) verify pipeline math, disclosure burning, audio sync, background preservation, and regression parity—they **cannot** establish perceptual photorealism on real human speech, blinking, teeth articulation, diverse skin tones, moving hair/hand occlusions, eyeglasses reflections, or challenging indoor/outdoor lighting.
2. **Heuristic Occlusion Limits:** Morphix AI's OpenCV morphological occlusion guard catches dark strands, glasses rims, and flat intrusions, but skin-colored hands passing rapidly across the mouth/cheek can still be partially missed without a semantic parser.
3. **256×256 Native Generator Resolution:** GHOST 1.0 synthesizes faces at `256×256` before inverse-warping into 720p/1080p frames; large close-up faces (>320 px wide) rely on bounded luminance detail transfer (`_restore_detail`) and will look softer than native 1080p cameras.
4. **Next Step Required to Clear Gate 7:** Place explicitly consented adult test clips into `%LOCALAPPDATA%\MorphixAI\storage\test_media\authorized_adults` following [REAL_WORLD_MEDIA_COLLECTION.md](REAL_WORLD_MEDIA_COLLECTION.md) and run both `quality_metrics.py` and 100%-zoom human frame-stepping review across all 14 scenarios.
