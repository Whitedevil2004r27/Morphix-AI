# Morphix AI — Crash-Consistent Output Publication Recovery Report (Phase 3.2)

## 1. Threat & Crash Model

A relational database commit (`SQLite` / `PostgreSQL`) and a filesystem rename (`os.replace`) or S3 object upload (`upload_file`) cannot participate in a single cross-system atomic transaction. A worker process can crash at any boundary:
1. Before staging output creation (`.part.mp4`).
2. After writing `.part.mp4`, before authorization revalidation.
3. After recording `published_outputs.state = 'staged'`, before `os.replace` / S3 upload.
4. **After `os.replace` / S3 upload, before DB commit of `state = 'published'`.**
5. After DB commit (normal completion).
6. During cleanup following a concurrent consent revocation, session revocation, workspace suspension, or lease expiration.

## 2. Implemented Recoverable Protocol (`worker_runtime.py`)

- **Forward Path (`WorkerLeaseGuard.publish_staged_output`):**
  1. Verifies staged file safety and opens a write transaction (`BEGIN IMMEDIATE` on SQLite / serialized transaction on PostgreSQL).
  2. Revalidates unexpired lease, matching monotonic `fence_token`, non-suspended workspace, non-revoked/unexpired session, and valid `generation_grants`.
  3. Writes `published_outputs.state = 'staged'`, promotes the output, and updates `state = 'published'`.
  4. On any lease/auth failure, immediately unlinks the staged file and marks `aborted` without overwriting any newer worker's `published` row.
- **Crash Recovery Path (`reconcile_staged_publications(cfg, storage=None)`):**
  - Invoked automatically by `reclaim_stale_leases(cfg, storage=...)` at API startup, in the background janitor, and in `python -m app.worker --role maintenance`.
  - Scans `published_outputs WHERE state='staged'`:
    - Skips any row whose worker still holds an active, unexpired lease at the matching `fence_token`.
    - Revalidates fence monotonicity (`cur_fence <= fence`), workspace suspension, session state, and generation grant.
    - If authorized AND the final artifact exists with exact matching SHA-256 (local FS) or verified remote S3 object (`storage.exists("outputs", jid, ".mp4")`), cleans any leftover `.part.mp4` and idempotently marks `state = 'published'`.
    - If unauthorized OR the final artifact is missing/corrupt, removes both `.part.mp4` and any unauthorized final artifact/S3 object and marks `state = 'aborted'`.

## 3. Verified Crash Scenarios Across Backends

| Failure Point | SQLite + Local FS (`test_phase32.py`) | PostgreSQL 16 + Local FS (`verify_live_staging_p32.py`) | PostgreSQL 16 + VersityGW S3 (`verify_live_staging_p32.py`) |
|---|---|---|---|
| Crash before rename (only `.part.mp4`) | Aborted, `.part.mp4` deleted | Verified via shared reconciler | Verified via shared reconciler |
| Crash after rename/upload before DB commit (authorized, valid SHA-256) | Finalized idempotently (`published`), 2nd pass = 0 ops | Finalized (`crash_recovery_finalized=1`) | Finalized (`s3_crash_recovery_finalized=1`) |
| Crash after rename when workspace suspended / consent revoked | Final output deleted, marked `aborted` | Verified (`suspension_blocked_publish=true`) | Unauthorized S3 object deleted & aborted |
| Active worker still holding valid lease | Untouched (`state='staged'` preserved) | Verified | Verified |
| Stale `fence_token` superseded by newer worker | Rejected (`LeaseLostError`), newer output preserved | Rejected (`stale_fence_blocked=true`) | Verified |
