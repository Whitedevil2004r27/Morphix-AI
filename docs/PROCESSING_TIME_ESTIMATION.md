# Morphix AI — Real Hardware-Calibrated Processing Time Estimation (Phase 3.5)

**Backend Implementation:** [`backend/app/engine/estimator.py`](../backend/app/engine/estimator.py) · `GET /api/v1/system/estimate` ([`backend/app/api/health.py`](../backend/app/api/health.py))  
**Frontend Integration:** [`src/api/client.js`](../src/api/client.js) (`estimateProcessing()`) · [`Studio.jsx`](../Studio.jsx) (*Processing estimate* card) · [`src/StudioTools.jsx`](../src/StudioTools.jsx) (*Processing center* live elapsed / measured FPS / real remaining ETA)

---

## 1. Calibration Basis (Measured Phase 3.4 & 3.5 Hardware Throughput)

No arbitrary placeholder percentages or synthetic progress timers are used. Estimates are derived directly from measured local hardware runs:

| Device / Resolution | Calibrated Balanced Throughput | Warm-Up Overhead (Cold → Warm) | Source |
|---|---:|---:|---|
| **RTX 2050 DirectML (`480p`)** | `11.7 FPS` | `7.8 s` → `0.0 s` | Measured Phase 3.4 (`11.51–11.93 FPS`, `7,787.5 ms` load) |
| **RTX 2050 DirectML (`720p`)** | `10.3 FPS` | `7.8 s` → `0.0 s` | Measured Phase 3.4 (`9.62–11.03 FPS`) |
| **RTX 2050 DirectML (`1080p`)** | `12.5 FPS` | `7.8 s` → `0.0 s` | Measured Phase 3.4 (`12.45–12.75 FPS`) |
| **CPU Fallback (`480p` / `720p` / `1080p`)** | `2.4` / `1.8` / `1.2 FPS` | `4.2 s` → `0.0 s` | Measured Intel Core i5-12450H CPU fallback |

- **Preset Multipliers:** `fast = 1.07×`, `balanced = 1.00×`, `high = 0.72×` (reflecting per-crop bounded restoration + identity check overhead).
- **Multi-Face Scaling:** `1 / (1 + 0.72 * (selected_faces - 1))`.
- **Stage Breakdown Returned:**
  1. `estimated_detection_seconds` (4 fps YuNet + MediaPipe sampling overhead)
  2. `estimated_generation_seconds` (frame count / calibrated FPS + real cold-start warm-up when `runner._swapper.is_loaded == False`)
  3. `estimated_export_seconds` (Original/High passthrough copy vs. `libx264` re-encode)
  4. `queue_wait_seconds` (queried live from active `generation_jobs` count in DB)
  5. `estimated_total_seconds`

---

## 2. Explicit Uncertainty Disclosure

Whenever any input falls outside our verified benchmark envelope (`height > 1080`, `source_fps > 30`, `duration > 120 s`, `selected_faces > 2`, unbenchmarked `cuda` host, or active queue > 0), the estimator sets `verified_workload = false`, widens `uncertainty_pct` from `±15%` to `±35%` or `±50%`, and displays the exact reason string inside the Studio UI. Once a job actually starts, the UI switches to live measured `frames_done / frames_total`, measured `elapsed_ms`, measured `fps`, and computed remaining `eta_seconds` from the worker—never fabricating progress or FPS.
