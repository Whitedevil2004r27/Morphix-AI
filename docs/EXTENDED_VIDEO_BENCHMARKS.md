# Morphix AI — Extended Video & GPU Endurance Benchmarks (Phase 3.5)

**Benchmark Date:** 2026-12-22  
**Hardware:** Intel Core i5-12450H (8C/12T), 15.65 GiB RAM, NVIDIA GeForce RTX 2050 Laptop GPU (4 GiB VRAM), ONNX Runtime DirectML `1.24.4` (`DmlExecutionProvider`, `load_ms = 2,758.5 ms`), Python `3.11.9` (`backend/.venv`)  
**Policy:** Zero modification of GPU firmware, voltage, or power limits; source frame rate preserved verbatim (`0` dropped frames); public beta caps remain unchanged (`docs/PUBLIC_BETA_CAPACITY.md`).

---

## 1. Extended Multi-Minute & High-Frame-Rate Benchmark Results (`Balanced` Preset, Full Export & Disclosure Validation)

| Workload | Frames (Replaced / Skipped) | Audio & Exact Duration | Detection | Generation (`FPS`) | Export + Full Validation (`max_pts_error`) | Total Elapsed | Avg Clock | Peak Temp | Avg Power | Avg GPU / CPU Util | Peak VRAM | Peak RSS |
|---|---:|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| **1080p @ 24 fps · 60 s** | `1,440 / 0` | AAC OK (`60.00 s`) | `6.60 s` | `117.59 s` (**`12.25 FPS`**) | `30.12 s` (`0.0 s` PTS err) | `154.31 s` | `1,588 MHz` | `67°C` | `24.9 W` | `48.1% / 51.2%` | `1,956 MiB` | `1,240.6 MiB` |
| **1080p @ 30 fps · 60 s** | `1,800 / 0` | AAC OK (`60.00 s`) | `11.48 s` | `210.40 s` (**`8.56 FPS`**) | `33.50 s` (`0.0 s` PTS err) | `255.38 s` | `1,547 MHz` | `59°C` | `19.3 W` | `54.1% / 63.5%` | `1,956 MiB` | `1,238.0 MiB` |
| **1080p @ 60 fps · 15 s** | `900 / 0` | AAC OK (`15.00 s`) | `3.56 s` | `98.03 s` (**`9.18 FPS`**) | `13.60 s` (`0.0 s` PTS err) | `115.19 s` | `1,598 MHz` | `59°C` | `20.2 W` | `52.2% / 66.1%` | `1,956 MiB` | `1,233.5 MiB` |
| **480p @ 24 fps · 300 s (5 min)** | `7,200 / 0` | AAC OK (`300.00 s`) | `25.42 s` | `682.77 s` (**`10.55 FPS`**) | `42.07 s` (`0.0 s` PTS err) | `750.26 s` | `1,475 MHz` | `61°C` | `19.6 W` | `51.1% / 51.2%` | `1,956 MiB` | `358.4 MiB` |

---

## 2. Cancellation Responsiveness & Idle Resource Release

- **Mid-Render Cancellation Latency:** Triggering `should_cancel` on frame 24 of a `720p 15s` render aborted cleanly with `CancelledError` in **`34.2 ms`** (leaving zero published partial artifacts).
- **Zero VRAM Leak Across 11,340 Continuous Frames:** Peak VRAM remained completely flat at **`1,956 MiB`** across the entire 23.6-minute endurance suite (`67°C` max peak temp).
- **Idle Resource Release (`swapper.unload()` + `landmarker.close()` + `gc.collect()`):** VRAM dropped from **`1,954 MiB` → `49 MiB`** (**97.5% reclaimed**); RSS settled at **`255.9–277.6 MiB`**.

---

## 3. Explicitly Skipped Optional Workloads (Honest Scope Record)

- **`720p 5 min @ 24 fps` (`7,200` frames):** Deferred to keep single-session laptop runtime bounded (note `720p 2 min @ 24 fps` was verified at `11.03 FPS` in Phase 3.4 [`GPU_SUSTAINED_PERFORMANCE.md`](GPU_SUSTAINED_PERFORMANCE.md), and `480p 5 min @ 24 fps` verified `7,200`-frame endurance at `10.55 FPS` above).
- **`1080p 5 min @ 60 fps` (`18,000` frames):** Marked optional in Phase 3.5 Section 19 and skipped to respect safe laptop session duration limits (`~30+ min` single run); representative `1080p 60 fps` frame-rate preservation was verified on the `15 s` (`900`-frame) workload with `0` skipped frames and `0.0 s` PTS error.

*Raw telemetry JSON is stored outside Git at `%TEMP%\morphix-p35-bench\extended_p35.json`.*
