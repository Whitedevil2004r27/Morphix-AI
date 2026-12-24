# Morphix AI — Live Staging Capacity & Benchmark Comparison Report (Phase 3.2)

> **Methodology Warning:** Laptop & WSL 2 staging numbers are measured directly on this host (`Intel Core i5-12450H`, `15.65 GiB RAM`, `4 GiB WSL 2 cap`, `NVIDIA RTX 2050 4 GiB`). They establish verified relative architecture performance and are **NOT** extrapolated directly into public cloud capacity guarantees.

## 1. API & Database Comparison (Measured Live)

| Stack Configuration | Workload | Throughput | Median | p95 | p99 | Errors |
|---|---|---:|---:|---:|---:|---:|
| SQLite Schema 30 · 2 Uvicorn processes (Phase 3.0) | 10 sessions, 90 reqs | `31.85 req/s` | `121.92 ms` | `255.97 ms` | — | `0` |
| SQLite Schema 31 · 2 Uvicorn processes (Phase 3.1) | 10 sessions, 90 reqs | `52.81 req/s` | `77.75 ms` | `187.58 ms` | — | `0` |
| **PostgreSQL 16 (TLS + `morphix_app`) direct TestClient (Phase 3.2)** | 8 threads, 60 reqs | **`55.10 req/s`** | `140.56 ms` | `202.92 ms` | `211.53 ms` | `0` (`pool_size=7/10`) |
| **Full 7-Container HTTPS Staging (Nginx → 2 FastAPI replicas → PG 16 TLS + Valkey 8) (Phase 3.2)** | 10 sessions, 90 reqs | **`207.51 req/s`** | **`38.07 ms`** | **`138.86 ms`** | **`152.62 ms`** | **`0`** |

## 2. Storage Throughput Comparison (8 MiB Blobs × 5 Iterations)

| Storage Backend | Write Median | Read Median | Notes |
|---|---:|---:|---|
| `LocalStorageBackend` (NVMe, Phase 3.1) | `1,303.3 MiB/s` | `387.0 MiB/s` | Atomic `os.replace`, UUID-only paths |
| **`S3StorageBackend` → Live VersityGW v1.12.0 (Phase 3.2)** | **`80.7 MiB/s`** | **`236.3 MiB/s`** | Private S3 API over Docker internal bridge (`403` unauth) |

## 3. Worker & GPU Benchmarks

- **External Worker (`app.worker`, Phase 3.1 & 3.2):**
  - Maintenance cycle: `18.93 ms` cold / `16.13 ms` warm.
  - External `detection` (`public/original.mp4`, 1.5 s @ 4 FPS): `1,559.1 ms` cold / `1,114.8 ms` warm.
  - External `generation` + `export` (real GHOST 1.0 + ArcFace + PyAV MP4 + 480p export, CPU, 0.5 s trim, `test_phase32.py`): end-to-end detection + validation + generation + export completed in `< 19.7 s` total test wall time (`fence_token=1`).
  - Staged atomic publication (`publish_staged_output`): `27.80 ms` avg (10 runs).
- **Native Windows RTX 2050 DirectML GPU (Historical Verified Baseline — Unchanged):**
  - Isolated GHOST inference: `26.39 FPS`.
  - Full pipeline: `480×480` 60 s = `7.18 FPS`; `720×720` 60 s = `5.02 FPS`; peak `1,171 MiB` RAM / `1,995 MiB` VRAM (1 concurrent GPU worker).

## 4. Container Resource Footprint (7 Healthy Containers Idle/Active)

- **Combined Staging Stack RAM:** `~454 MiB` across all 7 containers (`backend-1` 112.6 MiB, `backend-2` 109.6 MiB, `maintenance` 99.3 MiB, `postgres` 53.1 MiB, `s3` 12.4 MiB, `frontend` 11.6 MiB, `valkey` 5.9 MiB) — well inside the `4 GiB` WSL 2 `.wslconfig` cap.
