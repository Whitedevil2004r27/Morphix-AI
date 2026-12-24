"""Dedicated distributed background worker & maintenance CLI entrypoint.

Executes real authorized background jobs (`detection`, `generation`, `export`,
`maintenance`, `all`) under fenced `WorkerLeaseGuard` leases with heartbeat
renewal, graceful shutdown, and pre-publication authorization checks — while
preserving single-GPU concurrency on the RTX 2050 laptop.

Usage (from backend/):
  python -m app.worker --role maintenance --once
  python -m app.worker --role detection --once
  python -m app.worker --role export --once
  python -m app.worker --role all --interval 2
"""

from __future__ import annotations

import argparse
import json
import signal
import sys
import threading
import time

from .config import Settings
from .database import db, initialize
from .repositories import JobRepository
from .services.detection_service import DetectionRunner
from .services.export_service import ExportRunner
from .services.job_service import GenerationRunner
from .services.media_service import sweep
from .services.session_service import purge_expired_workspaces
from .services.worker_runtime import (
    WorkerLeaseGuard,
    default_worker_id,
    reclaim_stale_leases,
)


def run_maintenance_cycle(cfg: Settings) -> dict:
    reclaimed = reclaim_stale_leases(cfg)
    purged = purge_expired_workspaces(cfg)
    sweep(cfg)
    return {
        "role": "maintenance",
        "reclaimed_leases": reclaimed["reclaimed_count"],
        "purged_workspaces": purged,
    }


def process_one_queued_job(
    cfg: Settings,
    role: str,
    *,
    worker_id: str | None = None,
    ttl_seconds: int = 120,
    stop_event: threading.Event | None = None,
) -> dict | None:
    """Atomically claim and execute one real queued job for `detection`, `generation`, or `export`."""
    wid = worker_id or default_worker_id(role)
    with db(cfg, True) as c:
        claim = JobRepository.claim_next_queued_job(
            c, job_kind=role, worker_id=wid, ttl_seconds=ttl_seconds
        )
    if not claim:
        return None

    jid = claim["job_id"]
    owner = claim["owner"]
    fence = claim["fence_token"]
    ev = stop_event or threading.Event()
    started = time.perf_counter()

    with WorkerLeaseGuard(
        cfg,
        job_kind=role,
        job_id=jid,
        worker_id=wid,
        ttl_seconds=ttl_seconds,
        existing_fence_token=fence,
        on_lease_lost=ev.set,
    ) as guard:
        guard.verify_before_publish(owner=owner, require_generation_grant=(role == "generation"))
        if role == "detection":
            with db(cfg) as c:
                row = c.execute(
                    "SELECT video_id, sample_fps FROM detection_jobs WHERE id=?", (jid,)
                ).fetchone()
                det = c.execute(
                    "SELECT options FROM detection_details WHERE detection_id=?", (jid,)
                ).fetchone()
            opts = json.loads(det["options"]) if det and det["options"] else {}
            runner = DetectionRunner()
            runner._slots.acquire()
            try:
                runner._run_job(
                    cfg,
                    owner,
                    jid,
                    row["video_id"],
                    row["sample_fps"],
                    opts.get("score_threshold", 0.62),
                    ev,
                    opts,
                )
            finally:
                runner.shutdown()
        elif role == "generation":
            with db(cfg) as c:
                row = c.execute("SELECT * FROM generation_jobs WHERE id=?", (jid,)).fetchone()
            assignments = json.loads(row["assignments_json"])
            ref_indices = {
                a["track_id"]: int(a["face_index"])
                for a in assignments
                if "track_id" in a and a.get("face_index") is not None
            }
            runner = GenerationRunner()
            try:
                runner._run_job(
                    cfg,
                    owner,
                    jid,
                    row["video_id"],
                    row["detection_id"],
                    assignments,
                    json.loads(row["settings_json"]),
                    float(row["start_sec"] or 0.0),
                    row["end_sec"],
                    bool(row["preserve_audio"]),
                    row["requested_device"],
                    ref_indices,
                    ev,
                )
            finally:
                runner.shutdown()
        elif role == "export":
            gen = GenerationRunner()
            exp = ExportRunner(cfg, gen)
            try:
                exp.run(owner, jid)
            finally:
                gen.shutdown()
        else:
            raise ValueError(f"Unsupported executable role: {role}")

    elapsed_ms = round((time.perf_counter() - started) * 1000, 1)
    return {
        "role": role,
        "job_id": jid,
        "worker_id": wid,
        "fence_token": fence,
        "elapsed_ms": elapsed_ms,
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Morphix AI distributed background worker")
    parser.add_argument(
        "--role",
        choices=("detection", "generation", "export", "maintenance", "all"),
        default="maintenance",
    )
    parser.add_argument("--once", action="store_true", help="Run one cycle and exit")
    parser.add_argument("--interval", type=float, default=5.0, help="Idle poll interval in seconds")
    parser.add_argument("--worker-id", default=None, help="Optional explicit worker identifier")
    args = parser.parse_args(argv)

    cfg = Settings()
    initialize(cfg)
    stop_event = threading.Event()

    def _handle_stop(signum, frame):
        stop_event.set()

    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            signal.signal(sig, _handle_stop)
        except (ValueError, OSError):
            pass

    wid = args.worker_id or default_worker_id(args.role)
    exec_roles = (
        ("detection", "generation", "export")
        if args.role == "all"
        else (() if args.role == "maintenance" else (args.role,))
    )

    while not stop_event.is_set():
        processed = []
        for role in exec_roles:
            if stop_event.is_set():
                break
            res = process_one_queued_job(cfg, role, worker_id=wid, stop_event=stop_event)
            if res is not None:
                processed.append(res)
        maint = (
            run_maintenance_cycle(cfg)
            if args.role in ("maintenance", "all")
            else None
        )
        print(
            json.dumps(
                {
                    "selected_role": args.role,
                    "worker_id": wid,
                    "processed": processed,
                    "maintenance": maint,
                }
            ),
            flush=True,
        )
        if args.once:
            return 0
        if not processed:
            stop_event.wait(max(0.5, args.interval))
    return 0


if __name__ == "__main__":
    sys.exit(main())
