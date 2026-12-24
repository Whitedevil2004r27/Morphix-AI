# Morphix AI — Authorized Real-World Adult Media Collection & Evaluation Guide (Phase 3.3)

**Current Status of `%LOCALAPPDATA%\MorphixAI\storage\test_media\authorized_adults`:** **EMPTY (0 files)** — verified on 2026-12-21.
**Policy:** Morphix AI **never** downloads celebrity clips, social media videos, stock footage without explicit synthetic-face-replacement permission, or unconsented portraits. Real-world perceptual quality validation remains **BLOCKED** until consented adult footage is supplied by the project owner.

---

## 1. Mandatory Consent & Privacy Rules Before Recording

1. **Adults Only (18+):** Every person appearing anywhere in a source video or reference photograph—including background passersby—must be a consenting adult.
2. **Explicit Written Scope:** A UI checkbox is **not** sufficient. Record written consent outside the Git checkout specifying:
   - Participant identifier (pseudonymized, e.g., `participant_A`),
   - Exact filenames covered,
   - Explicit authorization for **local non-commercial AI face-replacement quality testing**,
   - Retention deadline and right to immediate deletion upon request.
3. **Storage Boundary:** Place all authorized test media **strictly outside the Git repository** under:
   ```text
   %LOCALAPPDATA%\MorphixAI\storage\test_media\authorized_adults\
     ├── consent_log.txt          (private, never committed)
     ├── source_videos\           (.mp4 / .mov, H.264 + AAC)
     └── reference_portraits\     (.jpg / .png / .webp, sharp front-facing)
   ```
4. **Never Upload or Commit:** Private test media, intermediate crops, face thumbnails, or rendered test outputs must never be copied into `C:\Users\ravik\Morphix AI` or pushed to any remote repository.

---

## 2. Recommended 14-Scenario Recording Protocol (10–20s per Clip, 720p/1080p, 24–30 FPS)

| # | Scenario | What to Capture | Primary Quality Risks Evaluated |
|---|---|---|---|
| 1 | **Frontal Conversation** | Natural speaking directly to camera, neutral indoor light | Lip articulation, teeth artifacts, jaw alignment, audio sync |
| 2 | **Side Profiles & Head Turns** | Smooth left/right yaw (`±30°`, `±45°`, `±60°`) and pitch nods | Profile edge bleed, yaw guard threshold (`>60°` skip), cheek seam |
| 3 | **Natural Blinking & Eye Gaze** | Regular blinks, looking left/right/up/down | Eyelid closure preservation, iris alignment, double-eyelash ghosting |
| 4 | **Rapid Speech & Expressions** | Smiling, laughing, frowning, raised eyebrows, surprised expression | Expression preservation mask (`eyeBlink`, `jawOpen`), nasolabial crease naturalness |
| 5 | **Diverse Skin Tones & Undertones** | At least 3–4 Fitzpatrick skin tone ranges across source/reference pairs | CIE-LAB color/lighting transfer accuracy, unnatural hue shifts |
| 6 | **Changing Lighting & Shadows** | Moving light source, side-lit half-shadow, warm/cool light shift | Local light-field blending, temporal LAB smoothing, shadow continuity |
| 7 | **Hair Occlusion** | Bangs or loose strands moving across forehead/cheek | `_guard_occlusions` dark-strand preservation vs. face bleed |
| 8 | **Hand Occlusion** | Hand passing briefly in front of mouth/chin/cheek | `foreground()` intrusion mask (note: skin-colored hand heuristic limits!) |
| 9 | **Eyeglasses & Reflections** | Clear prescription frames and subtle lens glare | `crossing_objects` dark-rim retention, frame continuity |
| 10 | **Multi-Face Scene (2+ Consented Adults)** | Two consented adults side-by-side; select **only one** target track | Unselected person pixel preservation (`unselected_preservation_mad` ≈ 0), close-overlap guard |
| 11 | **Scene Cut / Camera Angle Switch** | Hard cut between two angles or indoor/outdoor shots | Scene-cut detector reset, zero temporal smear across cut |
| 12 | **Low-Light / Motion Blur** | Dim indoor room + brisk head motion | Noise consistency, YuNet confidence floor (`0.70`), graceful frame skip |
| 13 | **Reference Portrait Variations** | Soft diffused vs. directional reference lighting | Identity consistency without importing reference shadows |
| 14 | **Long-Duration Clip (60–120s)** | Continuous 1–2 minute monologue with AAC audio | Sustained FPS, thermal stability, zero A/V drift, zero memory leak |

---

**Coverage check.** Map each recording by scenario name to the [14 scoring rows](REAL_WORLD_QUALITY_REPORT.md#05-ready-to-use-real-world-validation-protocol--consent-package-pending-future-adult-media). The two lists use different numbering. Explicitly check facial hair, a 1080p close-up above 320 px and coverage of the rubric’s skin-tone ranges. Reference variations and duration tests cannot fill missing rows. Leave incomplete scenarios pending.

## 3. Repeatable Evaluation Procedure (Once Media Is Placed)

1. Run Morphix AI in **Local Research Preview** mode (`.\start-morphix.ps1`) on `Fast`, `Balanced`, and `High Quality` presets using the RTX 2050 DirectML device.
2. Run the independent, legally cleared evaluator (`backend/app/engine/quality_metrics.py`, zero restricted weights) on every `(source, generated)` pair to measure:
   - `background_psnr_db` (target `≥ 45 dB` outside face ROI & disclosure badge),
   - `unselected_preservation_mad` (target `≤ 0.5` pixel delta on unselected faces/background),
   - `temporal_flicker_delta_mad` (target near `0.0`, no severe jitter amplification),
   - `boundary_seam_ratio` (target `0.85–1.35`, no hard oval halo),
   - `skin_tone_lab_delta_e` (target low cheek-to-jaw discontinuity).
3. Perform structured human visual inspection at 100% zoom and frame-step through blinks, speech syllables, hand/hair occlusions, and scene cuts; record concrete pass/fail notes and limitations in [REAL_WORLD_QUALITY_REPORT.md](REAL_WORLD_QUALITY_REPORT.md).
4. Delete temporary test outputs once inspection completes if requested by participant retention terms.
