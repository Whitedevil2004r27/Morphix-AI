# Morphix AI — Durable Background Worker Architecture (Phase 3.0)

## Local Single-GPU Mode (Preserved & Verified)

On the RTX 2050 (4 GiB VRAM) development laptop, `MORPHIX_WORKER_MODE=inline` runs a single shared FIFO `ThreadPoolExecutor(max_workers=1)` across detection, portrait validation, generation, and export — guaranteeing deterministic VRAM usage (~2.0 GiB peak device-wide).

## Durable Fenced Multi-Worker Runtime (`worker_runtime.py`, `worker.py`, Schema 31)

- **Atomic Fenced Leases (`worker_leases` + `worker_lease_fences`):** `WorkerLeaseGuard` atomically acquires `(job_kind, job_id)` and allocates a strictly monotonic `fence_token` (`1, 2, 3...`). Verified via multi-worker claim and stale-worker race tests (`test_phase30.py`, `test_phase31.py`).
- **Heartbeat Renewal:** Active workers renew `heartbeat_at` and `expires_at` on a background daemon thread.
- **Staged Atomic Publication (`publish_staged_output` + `published_outputs`):** Before promoting `.part.mp4` via `os.replace`, the worker re-verifies five invariants inside a `BEGIN IMMEDIATE` transaction: active lease ownership, matching monotonic `fence_token`, workspace not suspended, session not revoked/expired, and intact `generation_grants`. On any failure, the staged file is unlinked and marked `aborted` without clobbering any newer worker's `published` record.
- **Real Distributed Worker Execution (`app.worker`):** `python -m app.worker --role detection|generation|export|maintenance|all` atomically claims and executes real queued jobs with graceful `SIGINT`/`SIGTERM` shutdown. See `docs/DISTRIBUTED_WORKER_VERIFICATION.md`.
