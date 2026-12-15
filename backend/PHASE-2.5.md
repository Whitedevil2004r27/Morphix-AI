# Morphix AI Phase 2.5 | Local quality evaluation

15 December 2026 · Windows 11 · Synthetic adult demo and controlled fixtures only

Balanced recovered the historical three-frame reference score on this clip. Detail fell slightly. High Quality increased spatial detail and temporal variation. No result demonstrates universal visual improvement. Public or commercial deployment remains blocked.

## Architecture and changes

The loopback React Studio submits a consented workspace project and verified track assignments to FastAPI. One generation worker reuses the existing YuNet, MediaPipe, GHOST 256, converter and ArcFace sessions. The renderer streams frames through alignment, inference, masking and PyAV encoding, retaining original presentation times, audio and mandatory AI disclosure. Each other detected face receives an exclusion region. Job output still requires ownership. No drivers, dependencies, new model weights or frontend framework were installed.

- Studio.jsx and src/api/projects.js map controls to the strict Transform schema. Old snapshots retain v1 defaults and omitted optional fields. The device endpoint advertises supported fields. The generation panel shows device, stage, final skipped frames and quality warnings.
- engine/quality.py supplies preset selection, bounded luminance recovery, drift rejection and foreground estimates. blender.py retains the original native-scale texture pass and changes aligned patch history and broad lighting transfer. swapper.py reuses ArcFace for paired comparisons. renderer.py separates timings and rejects unreliable matches. job_service.py reports withheld enhancements.
- tests/test_phase25.py adds synthetic regression and real inference checks. stress_quality.py, compare_quality.py, quality_eval.py and ablate_quality.py support repeatable measurement. System setup, model metadata and project guides are updated separately. The repository was initially empty, so the initial commit also includes the existing application.

## Controls

| Control | Actual effect |
|---|---|
| Fast | Omits broad spatial lighting correction and aligned patch averaging. Retains global LAB, feature masks, keypoint and color smoothing, native detail and foreground checks. |
| Balanced, default | Adds spatial lighting and motion-gated history outside active features. No extra inference. |
| High Quality | Balanced plus optional Face restoration, initially enabled at 45%. Disabling it gives the Balanced processing path. |
| Restoration strength | Scales a 1.4 px Gaussian luminance residual in the generated crop. Restricted to mask interior, attenuated at active features and strong edges, limited to four levels per channel. Zero bypasses scoring. |
| Identity strength | Mixes generator output with the aligned input. Zero prevents generation. |
| Expression preservation | Scales current eyelid and lip protection using blink and jaw activity and collapsed eye geometry. |
| Skin tone blending and lighting correction | Bounded LAB chroma adjustment and optional luminance matching. Spatial correction fades on small faces. |
| Facial detail enhancement | Transfers a bounded achromatic high band from the target at native resolution, attenuating strong edges and small faces. |
| Motion consistency and flicker reduction | Scale landmark response and history. Flicker reduction enables contour, LAB and eligible patch history. Feature and risk masks restrict reuse. |
| Edge blending | Sets inward feather width relative to facial scale. |
| Occlusion protection | Contrast retains the previous connected disagreement and dark-region mask. Contrast + motion also checks coherent changes, low-variance intrusions and connected dark shapes across the inner upper face. |

Numeric settings use finite values in [0,1]. Boolean switches are strict, presets and occlusion modes are enumerated and unknown fields are rejected. No learned reconstruction or semantic segmentation is advertised. High Quality scores the unchanged and proposed 256 px crops against the same local ArcFace reference before inverse warping. Invalid shape, type, magnitude, nonfinite scores, scoring errors or a cosine loss above 0.010 withhold recovery. This engineering threshold is uncalibrated. It cannot guarantee identity in the final compressed frame. A change in detector alignment, lighting or restored detail can alter the measured score. No comparison vectors are logged or stored.

Track-local buffers are bounded to the current face and recent state. The renderer clears history on cuts, lost or uncertain matches and large keypoint jumps. It rejects abrupt appearance disagreement above 0.42 cosine distance on the existing color descriptor, insufficient confidence, excessive overlap, missing required landmarks, absolute yaw over 60 degrees or absolute pitch over 45 degrees. Color descriptors are weak identity cues. The shot check combines histogram distance with mean absolute change above 44 on a 32 by 24 thumbnail. A sudden flash or rapid pan can trigger resets. Unrecognized occlusions, same-location identity switches and cuts between similar frames remain risks.

## Matched six-second demo

Both source files were checked against each job by SHA-256. Input was public/original.mp4 with public/result.webp, 768 by 768 at 24 FPS. Identity 85%, expression 95%, skin matching 70%, detail 55%, motion 90%, edge blending 75%. The historical Phase 2.4 figures were reproduced before editing. Each output replaced 144 of 144 frames with zero skips, zero maximum PTS error, 44.1 kHz AAC correlation 0.99999 and 265,216 decoded samples per compared channel including padding. High Quality withheld no crops. Audio was re-encoded.

| Measure | 2.4 reproduced | Fast | Balanced | High Quality |
|---|---:|---:|---:|---:|
| Reference cosine | 0.68410 | 0.68411 | 0.69210 | 0.68447 |
| Core Laplacian variance | 30.011 | 31.676 | 29.509 | 36.197 |
| Cheek variance | 22.492 | 24.401 | 21.692 | 25.872 |
| Eye variance | 48.390 | 49.793 | 48.093 | 57.840 |
| Mouth variance | 26.157 | 26.147 | 25.810 | 34.727 |
| Temporal residual change | 3.2746 | 3.4576 | 3.2539 | 3.4297 |
| Boundary residual gradient | 2.0861 | 2.0933 | 2.0845 | 2.0978 |
| Background absolute error | 1.0405 | 1.0381 | 1.0393 | 1.0386 |

The original reference comparison scored 0.33754. The same encoder used by generation scored the re-detected output at frames 0, 24 and 48. This sparse regression measure is neither independent nor a verification of identity. quality_eval.py uses the original fixed ellipse, rim and cheek regions with frame zero initializing the 143 differences. compare_quality.py adds fixed eye and mouth rectangles across all 144 frames. Source eye and mouth variance was 140.34 and 66.53. The contact sheet at 1, 3 and 5 seconds shows persistent softness around lashes and teeth. Extra contrast is visible in High Quality. Variance can increase from noise. Residual changes include motion and compression. The tiny Balanced boundary change does not establish a visible improvement.

### Identity investigation

Phase 2.3 measured 0.692 before Phase 2.4 introduced more texture, color matching, temporal and expression protection. A separate CPU experiment re-detected unencoded individual frames 0, 24 and 48 with no history. Mean similarity was 0.67944 with Balanced, 0.67772 without texture, 0.67934 without expression protection, 0.68951 without luminance correction, 0.67625 without chroma matching and 0.67902 with recovery. This implicates luminance transfer as a possible contributor. It does not isolate the historical cause. Local lighting gain was reduced from 0.45 to 0.32 and motion-gated history increased from 0.60 to 0.78. The final Balanced improvement cannot be assigned to either change alone.

## Performance

Intel i5-12450H, 16 GB installed RAM, RTX 2050 with 4096 MiB VRAM, Python 3.11.9, ONNX Runtime DirectML 1.24.4. CPU and DML were available. CUDA was unavailable. Generator-only profiles used 16 repeated forwards and recorded provider kernels. CPU averaged 404.87 ms, p95 492.71 ms, 2.47 FPS and 1336 MiB RSS. DirectML averaged 182.48 ms, p95 196.43 ms, 5.48 FPS and 1539 MiB RSS. The standalone profiler runs with the server resident. These rates exclude the rest of generation and vary considerably with machine load. DirectML remains preferred on this machine.

| Production job | Load seconds | Elapsed seconds | FPS | Sampled process MiB | Device-wide MiB |
|---|---:|---:|---:|---:|---:|
| 2.4 historical | 2.57 | 19.85 | 7.26 | 1191 | 1957 |
| 2.4 reproduced warm | 0 | 16.30 | 8.84 | 1083 | 1957 |
| Fast warm | 0 | 25.04 | 5.75 | 1181 | 1957 |
| Balanced cold | 3.28 | 29.31 | 4.91 | 1198 | 1957 |
| Balanced cold after strand revision | 2.67 | 28.67 | 5.02 | 1203 | 1957 |
| Balanced warm after strand revision | 0 | 27.67 | 5.20 | 1183 | 1957 |
| High Quality warm | 0 | 31.11 | 4.63 | 1181 | 1957 |

| Stage seconds over 144 frames | Fast | Balanced first cold | High Quality |
|---|---:|---:|---:|
| Decode | 2.111 | 2.544 | 2.323 |
| Detect | 4.020 | 4.064 | 4.012 |
| Track and scene checks | 0.572 | 0.582 | 0.568 |
| Landmark extraction | 2.983 | 2.957 | 3.096 |
| Alignment | 0.114 | 0.108 | 0.115 |
| GHOST | 7.365 | 7.155 | 7.851 |
| Occlusion | 1.315 | 1.392 | 1.337 |
| Restoration and paired scoring | 0 | 0 | 4.799 |
| Masking | 0.354 | 0.355 | 0.356 |
| Blend and native detail | 1.767 | 2.017 | 1.936 |
| Keypoint and patch stabilization | 0.020 | 0.232 | 0.225 |
| Encode | 1.156 | 1.177 | 1.102 |
| Audio | 0.168 | 0.237 | 0.122 |

Job timing includes loading, reference processing and validation, excluding initial upload and track analysis. Contour and LAB smoothing are included with mask and blend. Telemetry, callbacks, validation and setup account for additional time. Device use is sampled and includes other processes. The synthetic stress harness running alongside idle loaded sessions can consume more device memory. GHOST was the largest stage followed by detection or paired restoration. Even common stages ran slower than in the warm baseline, which took 0.848 s to decode and 5.809 s for GHOST. The extra foreground check also costs time. No isolated speedup is claimed.

## Licenses and safeguards

No additional model was installed. [GFPGAN](https://github.com/TencentARC/GFPGAN#license-and-acknowledgement) publishes Apache-2.0 code. The [v1.4 checkpoint](https://github.com/TencentARC/GFPGAN/releases/tag/v1.3.0) is 348,632,874 bytes. [CodeFormer](https://github.com/sczhou/CodeFormer/blob/master/LICENSE) uses noncommercial S-Lab terms and its [checkpoint](https://github.com/sczhou/CodeFormer/releases/tag/v0.1.0) is 376,637,898 bytes. File size does not establish working memory. Neither candidate was cleared for the intended weights, conversion and hardware path. DirectML and CPU latency, memory, anatomy, temporal behavior and identity fidelity for these candidates remain unmeasured. [MediaPipe segmentation](https://ai.google.dev/edge/mediapipe/solutions/vision/image_segmenter) provides hair and body categories but does not establish reliable foreground ordering or hand separation from face skin. The existing OpenCV and NumPy path adds no weights. [InsightFace pretrained terms](https://github.com/deepinsight/insightface#license) limit the encoder to noncommercial research. [GHOST](https://github.com/ai-forever/ghost) code terms do not establish commercial rights to converted weights.

The Studio declaration explicitly covers the transformation and prohibits fraud, deceptive impersonation and nonconsensual intimate use. Server consent, private storage, workspace checks, cleanup and visible and metadata disclosure remain required. Self-attestation cannot verify every person's agreement or prevent deliberate misuse. Do not expose this server or deploy commercially. No real footage was downloaded or used. The separately managed private test_media/authorized_adults directory is reserved for future approved adult footage. Real conversational and real occlusion testing remain pending.

## Foreground and movement stress tests

The local six-second, 12 FPS stress clip uses eight frames per condition with synthetic overlays, a second face, in-plane rotation up to 35 degrees with directional blur, rapid exit and return, and vertical translation. The smaller two-face layout also tests a change of scale. The source, Phase 2.4 and Phase 2.5 all decoded to 72 frames with zero PTS deviation. Both runs replaced 67 frames and skipped five. Detected cuts increased from zero to one. These transitions are not an exhaustive cut recall test. The standalone final stress pass took 20.18 s inside the renderer, sampled 1602 MiB process RSS and 3401 MiB device-wide with the API loaded.

| Mean absolute BGR error from original, eight frames per region | Phase 2.4 | Phase 2.5 |
|---|---:|---:|
| Dark glasses region | 19.16 | 3.58 |
| Dark hair region | 32.96 | 3.02 |
| Skin-colored fingers | 19.15 | 2.03 |
| Microphone | 8.83 | 2.00 |
| Covering | 19.05 | 2.00 |
| Second face | 1.997 | 1.997 |

Regions are defined in compare_quality.py. The two dark regions use source-only thresholding, which can include eyes, brows and shadows. The remaining rectangles sample interiors. Encoding contributes to error. These values measure preservation in synthetic regions, not segmentation accuracy. The original motion mask missed the strand and parts of both rims. A connected dark-shape check with inner forehead support subsequently fired on all 16 prop frames and zero of 144 clean frames in a raw-alignment check. The paired sheet shows visibly more continuous rims and hair, and the opaque covering no longer shows the mouth at the inspected timestamp. Similar skin colors, real fingers, transparent glasses, narrow strands and obstructions present from frame one remain difficult.

The bundled animation has subtle rotation and lighting variation. Controlled eye closure and jaw cycling were tested separately with polygon geometry, including a 64-step sequence. Injected yaw at 34 and 65 degrees and pitch at plus and minus 48 degrees exercise the guard without pretending to be captured profiles. Three of six controlled poses were skipped as expected. No natural conversation, extreme real pose, eyebrow performance, smile, visible teeth or lip synchronization was validated. Tracking jitter and mask transitions were exercised in unit tests, without human annotations.

Mean frame-to-frame absolute changes of average OpenCV LAB cheek channels were 0.369 / 0.183 / 0.224 at baseline and 0.383 / 0.176 / 0.224 for Balanced. The corresponding change in cheek L-channel Laplacian standard deviation was 0.501 at baseline, 0.533 Fast, 0.488 Balanced and 0.522 High Quality. Measurements use the same cheek rectangles across 143 transitions. Luminance stability did not uniformly improve.

## Verification and reproduction

Use the [backend guide](README.md) for installation and model verification. Run the production frontend on localhost port 4173 after building. Use Try synthetic sample and the same assigned reference and defaults for each preset. Record each job ID privately. The score script requires matching source and reference uploads. A historical Phase 2.4 working copy or archived outputs are necessary for a true before comparison. Changing the stress label alone does not switch implementations.

~~~powershell
.\.venv\Scripts\python.exe quality_eval.py $syntheticJobId
.\.venv\Scripts\python.exe stress_quality.py after
.\.venv\Scripts\python.exe compare_quality.py $baseline $fast $balanced $high
.\.venv\Scripts\python.exe ablate_quality.py
.\.venv\Scripts\python.exe benchmark_generator.py cpu
.\.venv\Scripts\python.exe benchmark_generator.py dml
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\ruff.exe check .
~~~

The full backend suite passed all 62 original and 20 additional tests (82 passed in 101.21s (0:01:41)). Ruff passed across the backend. Coverage includes consent, workspace isolation, cancellation, CPU and DirectML inference, model integrity, per-track memory, expression guards, occlusions, audio and timestamps.

Edge verified all three production presets with analysis, reference validation, generation, two advancing six-second videos and actual downloads of 1,066,665 / 969,699 / 1,032,575 bytes in Fast / Balanced / High order. Screenshots include 1500 by 960 desktop and 390 by 844 mobile layouts. A development-server High Quality attempt lost Studio state even though the server completed the job. The subsequent production flow passed. The Vite production build succeeded with chunk-size and dependency directive warnings.

The three Balanced outputs before and after the final strand adjustment had identical SHA-256 hashes. The preset table uses the first production sequence. The last warm Balanced render took 27.67 seconds, missing the 7.26 FPS target. Earlier development iterations ranged from 2.47 FPS High to 7.82 FPS Balanced with different expression settings and load. No single timing is a hardware guarantee.

Public source excludes all verification images, synthetic run outputs, models and job IDs. The private index is %LOCALAPPDATA%\MorphixAI\storage\verification\phase25\INDEX.md. The matched sheet shows source, Phase 2.4, Fast, Balanced and High at 1, 3 and 5 seconds. The stress sheet shows source, Phase 2.4 and Phase 2.5. API-managed videos can expire. Separately retained diagnostic copies require manual cleanup.

## Phase 2.6

Prioritize authorized adult conversation and annotated real foreground boundaries. Validate smaller and darker faces, natural hands, rapid motion, pitch, crossing tracks and same-position cuts. Measure repeated warm and cold timings under stable power and load, then optimize detection, GHOST and optional paired scoring. Evaluate motion-compensated detail flicker and independent identity review before increasing restoration strength. Resolve all weight rights and consent limitations before considering deployment.
