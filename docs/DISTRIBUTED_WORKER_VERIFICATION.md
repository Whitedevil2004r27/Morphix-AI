# Morphix AI — Distributed Worker & Atomic Publication Verification (Phase 3.1)

## 1. Architecture Summary

Phase 3.1 upgrades the background worker CLI (`backend/app/worker.py`) and lease runtime (`backend/app/services/worker_runtime.py`) from lease-claiming foundations to full fenced job execution and recoverable staged atomic publication while preserving **single-GPU concurrency (1 worker)** on the local RTX 2050 laptop.

### Supported Worker Roles (`python -m app.worker --role <role>`)
- `detection`: Atomically claims the oldest unleased `queued` detection job, acquires a fenced `WorkerLeaseGuard` with periodic heartbeat renewal, executes `DetectionRunner._run_job`, and releases the lease on exit.
- `generation`: Atomically claims a `queued` generation job, verifies active workspace authorization and generation grant, executes `GenerationRunner._run_job` (single-GPU serialized), and releases the lease.
- `export`: Atomically claims a `queued` export job, verifies active workspace authorization and master integrity, executes `ExportRunner.run`, and releases the lease.
- `maintenance`: Reclaims expired leases (`reclaim_stale_leases`), purges expired anonymous workspaces (`purge_expired_workspaces`), and sweeps expired/orphan media (`sweep`).
- `all`: Runs maintenance followed by one claimed job per executable queue (`detection`, `generation`, `export`), honoring `SIGINT`/`SIGTERM` graceful shutdown.

## 2. Monotonic Fencing & Staged Atomic Output Publication

To eliminate race conditions between lease expiration, workspace suspension, session revocation, consent revocation, and output publication:

1. **Monotonic Fence Token (`worker_lease_fences`):** Every lease acquisition for `(job_kind, job_id)` atomically increments `last_fence_token` (`1 → 2 → 3 ...`) inside `BEGIN IMMEDIATE`. A stale worker holding fence `1` can never masquerade as the active owner once worker 2 acquires fence `2`.
2. **Staged Publication (`WorkerLeaseGuard.publish_staged_output`):**
   - Worker writes output to a temporary staged path (`.part.mp4`).
   - Before promoting the staged file, `publish_staged_output()` records stage `staging` in `published_outputs` and opens a `BEGIN IMMEDIATE` transaction that re-verifies ALL five invariants atomically:
     1. Current lease belongs to `self.worker_id` and has not expired.
     2. `worker_lease_fences.last_fence_token == self.fence_token`.
     3. Workspace is not suspended (`workspace_suspensions`).
     4. Anonymous session has not been revoked or expired (`workspaces`).
     5. Generation grant is still intact (when `require_generation_grant=True`).
   - Only if all five checks pass does it perform `os.replace(staged_path, final_path)` and update `published_outputs.stage = 'published'`.
   - If any check fails, the staged file is unlinked immediately and `published_outputs` is marked `aborted` **only if** no newer fence has already published the job — preventing a stale worker from clobbering a healthy replacement worker's record.

## 3. Verified Race-Condition & Failure Tests (`tests/test_phase30.py` & `tests/test_phase31.py`)

| Scenario | Test | Verified Result |
|---|---|---|
| Dual-worker simultaneous claim race | `test_phase30.py::test_multi_worker_race_heartbeat_crash_and_revocation_guards` | Exactly 1 worker claims lease; second receives `False` |
| Stale lease reclamation after crash | `test_phase30.py` + `test_phase31.py` | `reclaim_stale_leases` reclaims expired lease; new worker receives `fence_token=2` |
| Stale worker attempts staged publication after fence advance | `test_phase31.py::test_fenced_staged_atomic_publication_blocks_stale_and_revoked_workers` | Raises `LeaseAuthorizationError`; staged file unlinked; newer worker's published output intact |
| Consent grant revoked immediately before publication | `test_phase31.py` | Publication aborted; staged file unlinked; final output never created |
| Workspace suspended during processing | `test_phase30.py` + `test_phase31.py` | `verify_before_publish` / `publish_staged_output` rejects with `LeaseAuthorizationError` |
| Session revoked during processing | `test_phase30.py` + `test_phase31.py` | Publication blocked; subsequent output downloads return `401`/`403` |
| Real external worker detection execution | `test_phase31.py::test_real_distributed_worker_executes_queued_detection_job` | Claims queued job, runs YuNet + MediaPipe on `public/original.mp4`, completes with `fence_token=1` and persisted tracks |

## 4. Measured Phase 3.1 Worker Benchmarks (RTX 2050 Laptop · SQLite Schema 31)

Measured via `bench_worker_p31.py` on synthetic `public/original.mp4` (1.5 s trim, 4.0 FPS sampling = 6 sampled frames, CPU detection):

| Benchmark | Measured Result |
|---|---|
| `run_maintenance_cycle` (cold / warm) | `18.93 ms` / `16.13 ms` |
| External worker `detection` claim + execute + release (cold) | `1,559.1 ms` (`6 frames`, `1 track`, `fence_token=1`, `completed`) |
| External worker `detection` claim + execute + release (warm) | `1,114.8 ms` (`6 frames`, `1 track`, `fence_token=1`, `completed`) |
| Fenced staged atomic publication (`publish_staged_output`, 10 runs) | `min 24.11 ms` · `avg 27.80 ms` · `max 32.71 ms` |

## 5. Remaining Distributed Limitations

- **Multi-node PostgreSQL `FOR UPDATE SKIP LOCKED` & S3 staged-copy publication** are implemented in code (`dialect.py`, `storage_backend.py`) and verified via unit/in-memory tests, but **live multi-host container verification is pending** local Docker/PostgreSQL/Redis/MinIO approval (`docs/INFRASTRUCTURE_INSTALLATION.md`).
- **Single-GPU laptop constraint:** Never set worker concurrency >1 for `generation` on a 4 GiB VRAM RTX 2050.
