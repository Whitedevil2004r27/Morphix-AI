# Morphix AI Phase 2.3 — local replacement verification

Verified on 14 December 2026 in `C:\path\to\Morphix-AI`. The existing frontend and backend remain in place. This is a local, noncommercial research build.

## What was already working

The [Phase 2.2 workflow](PHASE-2.2-VERIFICATION.md) supplies authorized video, sampled track observations and validated reference assignments. The installed engine already performed actual model inference. Studio already submitted jobs and Player already synchronized original, generated, split and slider views. No new AI framework, model download, paid service or driver change was necessary.

- The swapper aligns the selected reference to 112×112, extracts a 512-dimensional ArcFace representation, converts it to the GHOST input space and reuses it for that job. It aligns each matched target to 256×256 and runs the generator on that face.
- The blender applies a face oval, edge erosion and feathering, LAB color and lighting correction, inverse alignment and per-track temporal smoothing. Other regions retain the original scene except for disclosure and codec changes.
- The renderer streams frames into a private MP4, marks each frame and adds AI-generated metadata. The jobs service already had cancellation, progress events, storage and authenticated retrieval.
- POST `/api/v1/jobs` requires project consent, workspace ownership and validated assignments. GET `/api/v1/jobs/{id}` and `/events` under that job expose progress. POST `/api/v1/jobs/{id}/cancel` requests cancellation. GET `/api/v1/jobs/{id}/output?download=true` downloads the completed MP4. Studio uses the authenticated output blob. The separate future `/api/v1/exports` endpoints still return 501. They are unnecessary for this MP4 path.

## Model provenance and restrictions

[Manifest](models/manifest.json) records the FaceFusion 3.0.0 ONNX sources, byte lengths and SHA-256 digests. Startup and inference checks verified the installed GHOST 1.0 generator (514,902,950 bytes), GHOST converter (20,993,559) and w600k R50 encoder (174,388,474). The [published generator digest](https://huggingface.co/facefusion/models-3.0.0/blob/728b9659bd9691bf32cbf7f61af478d94b7ba81e/ghost_1_256.onnx) matches the local manifest.

[Upstream GHOST](https://github.com/ai-forever/ghost) publishes Apache-2.0 code. Separate commercial rights to the converted generator and converter weights remain unconfirmed. The [InsightFace pretrained model terms](https://github.com/deepinsight/insightface#license) restrict the encoder to noncommercial research. Do not deploy commercially without clearance for all weights. The local consent declaration cannot independently establish that everyone shown agreed. Keep this build on trusted loopback workspaces and use only authorized material.

## Changes

| File relative to project root | Work |
|---|---|
| Studio.jsx | Added render provider selection, research notice, explicit feedback for zero strength, cancellation confirmation via polling, stale preview clearing on regeneration and MP4 decoding before success |
| backend/app/engine/device.py | Required a provider probe with CPU fallback disabled |
| backend/app/engine/swapper.py | Sequential DirectML sessions without memory patterns, explicit fallback and correct reused load timing |
| backend/app/engine/renderer.py | Shared rotated, timestamp-aware streaming decoder, exclusive trim end, sample-level audio trim, audio validation, conservative overlap and geometry checks, zero-replacement rejection and cancellation checkpoints |
| backend/app/services/job_service.py | Bounded queue with one generation worker and three waiting jobs, track matching window based on sampling, live provider updates, stale job recovery and reduced error logging |
| backend/app/main.py | Run recovery at startup in the single API process |
| backend/models/manifest.json | Removed unsupported commercial permissions for converted weights |
| backend/benchmark_generator.py | New isolated provider benchmark with first-pass profiling |
| backend/verify_render.py | New synthetic-only verification of source hashes, audio, timestamp alignment and comparative face similarity |
| backend/tests/test_render_contract.py | New CPU render, timing, no-replacement cleanup, overlap, uncertainty and stale observation tests |
| backend/PHASE-2.3.md | Replaced earlier estimates and license assumptions with this audit |

## Measurements

Windows 11, i5-12450H, 16 GB RAM, RTX 2050 4 GB installed, Python 3.11.9 and ONNX Runtime DirectML 1.24.4. CUDA EP unavailable. The selected automatic replacement provider on this host is DirectML. Detection retains the Phase 2.2 CPU default. The graph profile confirms provider execution without independently identifying the physical adapter. Initialization includes provider resolution and model integrity checks. The first forward includes profiling. Sustained results measure 16 subsequent single-face generator calls excluding alignment, detection and compositing. RSS is sampled process memory.

| Provider | Cold load | First forward | Mean warm | Warm p95 | Faces/s | RSS MiB |
|---|---:|---:|---:|---:|---:|---:|
| CPU | 6.934 s | 403 ms | 387.30 ms | 420.62 ms | 2.58 | 1,362 |
| DirectML | 7.509 s | 168 ms | 49.77 ms | 62.73 ms | 20.09 | 1,011 |

The full browser job ran for **86.98 seconds** including 10.80 seconds of model loading. It processed 144/144 frames at 1.66 fps without fallback. Sampled peak process RSS was 1,182 MiB. NVIDIA telemetry peaked at 1,957 MiB across the device, which includes other applications. Phase timings included 13.49 s detection, 9.54 s alignment, 13.04 s inference, 21.33 s blending and 3.00 s video encoding. Total includes additional I/O, audio, monitoring and validation work.

## Output and comparison

The Studio project was named **Morphix synthetic QA 2.3**. Only the bundled synthetic original.mp4 and result.webp were used. The output is a 944,393-byte, 768×768, six-second 24 fps MP4 with visible disclosure and embedded metadata. It remains subject to local storage retention and project deletion.

- [Original video](../public/original.mp4)

All 144 source and output presentation timestamps matched. Both AAC decodes returned 265,216 samples on the inspected channel at 44.1 kHz including codec padding. Correlation was 0.99999. Audio was re-encoded. Mean ArcFace cosine similarity to the synthetic reference increased from 0.338 to 0.692 across frames 0, 24 and 48. This uses the same encoder family as the pipeline and is only a comparative regression check. No identity vectors are saved. Visual inspection at one second shows changed facial features, preserved hair, collar and background, softer eyes and reduced skin detail.

## Verification and reproduction

All 52 prior tests plus two new tests passed in 183.55 seconds. Existing coverage includes genuine CPU and GPU comparison, selected-face-only replacement, preservation of the second face, cancellation, workspace isolation, consent, disclosure and MP4 playback. Ruff passed across the backend. The Vite production build passed with dependency directive warnings. The live browser workflow showed detection, validated mapping, generation progress, DirectML, completed preview, side-by-side playback through six seconds and an MP4 download event.

Run in the backend directory using the existing virtual environment.

```powershell
.venv\Scripts\python.exe -m pytest -q
.venv\Scripts\ruff.exe check .
.venv\Scripts\python.exe benchmark_generator.py cpu
.venv\Scripts\python.exe benchmark_generator.py dml
.venv\Scripts\python.exe verify_render.py $syntheticJobId
```

Use `npm.cmd run build` from the project root. The verifier expects the exact synthetic files and a retained full-length job. Its two extracted JPEGs are separate private verification artifacts.

## Limitations and Phase 2.4

1. Resolve commercial weight rights and strengthen consent evidence before expanding beyond trusted local evaluation.
2. Prioritize faster region-only blending and alignment. Benchmark sustained throughput on longer, high-motion and multi-person clips.
3. Add explicit hand, glasses and hair occlusion segmentation and review tools for ambiguous segments. Current overlap, pose, geometry and confidence checks can skip valid frames or miss occlusions.
4. Evaluate licensed detail restoration with temporal consistency checks. The 256-pixel model softens close-ups. Expression, gaze and jaw motion can drift. Separate expression strength, restoration and detail enhancement controls remain disabled.
5. Expand export options, persistent preview recovery and coverage for unusual audio layouts. The preview preserves the first audio stream when enabled and uses even dimensions for chroma subsampling.
