# Morphix AI — Sustainable Free Public Beta Capacity Model (Phase 3.4)

**Prepared:** 2026-12-21  
**Policy:** 100% free, login-free, registration-free, subscription-free, paywall-free, zero paid queue priority. All capacity math below is derived directly from **measured sustained Phase 3.4 throughput** (`docs/GPU_SUSTAINED_PERFORMANCE.md`) and **measured live staging control-plane throughput** (`207.51 req/s` across 2 FastAPI replicas).

---

## 1. Per-Worker Processing Budget (Derived from Measured Sustained FPS)

Using the conservative measured sustained throughput of one entry-level 4 GiB RTX 2050 DirectML worker (`Balanced` preset, `0` skipped frames, `1,956 MiB` VRAM, single-GPU concurrency):

| Typical User Job Profile | Input Frames | Measured Sustained FPS | Processing Time / Job | Max Jobs / Hour / Worker (85% util) | Max Jobs / Day / Worker |
|---|---:|---:|---:|---:|---:|
| **Short 480p clip (`15 s @ 24 fps`)** | 360 | `11.51 FPS` | `~31 s` (+ `~5 s` detect/mux = `36 s`) | **~85 jobs/hr** | **~2,040 jobs/day** |
| **Standard 720p clip (`30 s @ 30 fps`)** | 900 | `9.62 FPS` | `~94 s` (+ `~8 s` detect/mux = `102 s`) | **~30 jobs/hr** | **~720 jobs/day** |
| **Long 720p clip (`60 s @ 24 fps`)** | 1,440 | `11.03 FPS` | `~131 s` (+ `~10 s` detect/mux = `141 s`) | **~21 jobs/hr** | **~520 jobs/day** |
| **Max-limit 1080p clip (`30 s @ 24 fps`)** | 720 | `12.45 FPS` | `~58 s` (+ `~10 s` detect/mux = `68 s`) | **~45 jobs/hr** | **~1,080 jobs/day** |

*On a cloud entry-tier CUDA GPU (e.g., NVIDIA L4 / T4 / RTX 4000 Ada with 16–24 GiB VRAM and 8+ vCPUs), full-pipeline throughput scales primarily with CPU landmark/encoding threads (~1.8×–3× faster than a 4 GiB laptop RTX 2050).*

---

## 2. Fair-Use Quotas (Protecting Free Shared Capacity Without Paywalls)

Rather than charging money or creating paid fast-lanes, the beta plan proposes identical fair-use limits across all anonymous sessions via Valkey 8 (`--requirepass`, fail-closed Lua sliding window) and server-side quotas:

| Safeguard | Proposed Public Beta Default | Rationale |
|---|---|---|
| **Max Upload Size** | `150 MiB` per video / `15 MiB` per reference portrait | Prevents storage/bandwidth exhaustion while supporting 1080p 30–60s H.264 clips |
| **Max Video Duration** | `60 s` (beta tier 1) / `120 s` (expanded tier) | Bounds worst-case single-job GPU occupancy to ~2–4 minutes per worker |
| **Max Concurrent Active Jobs per Workspace** | `1` generation/export job | Prevents a single visitor from monopolizing the FIFO queue |
| **Global Queue Depth Cap** | `25 × active_gpu_workers` | Returns graceful `429` with `Retry-After` rather than multi-hour backlog pileups |
| **Anonymous Workspace Storage Quota & Retention** | `500 MiB` per workspace · `24 h` automatic TTL purge | 500 full quotas require 250,000 MiB (244.14 GiB) before overhead or backups. The proposed 100 GiB tier needs lower occupancy, admission limits or more storage. |
| **Queue Fairness Policy** | Strict FIFO per-workspace round-robin (NO paid priority) | Guarantees every visitor receives equal service at `$0` cost |

---

## 3. Infrastructure Sizing Tiers (Future Public Beta — Zero-Spend Planning Only)

| Beta Tier | Concurrent Visitors (API) | GPU Workers | Est. Daily 720p 30s Jobs | Control Plane + PG + Valkey + S3 | Est. Monthly Infra Cost (Ref: `docs/OPERATING_COSTS.md`) |
|---|---:|---:|---:|---|---:|
| **Tier 0 — Private Staging (Current)** | Loopback dev/QA | 1 native Windows RTX 2050 | Local research only | WSL 2 Docker (`~454 MiB` RAM) | **\$0 / mo** |
| **Tier 1 — Invite / Soft Public Beta** | Up to `150 req/s` | 1× L4 / RTX-class worker | `~700–1,200` jobs/day | 2× API + Managed PG 16 + Valkey + 100 GiB Private S3 | **\$220–\$450 / mo** (grant/donation funded) |
| **Tier 2 — Open Community Beta** | Up to `400 req/s` | 3× L4 / RTX-class workers | `~2,100–3,600` jobs/day | 3× API + HA PG 16 + Valkey + 500 GiB Private S3 + WAF | **\$700–\$1,400 / mo** (grant/sponsor funded) |

> **Honest Capacity Constraint:** Running free public video AI inference on consumer hardware without funding is not sustainable at viral traffic. Morphix AI must launch only after Gate 13 confirms sustainable grant/donation/owner funding **and** hard queue-depth/fair-use admission caps are enabled so traffic spikes degrade gracefully into polite queue limits instead of runaway cloud bills.
