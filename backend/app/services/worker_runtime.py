"""Durable worker lease orchestration, monotonic fencing tokens, and staged atomic output publication.

Guarantees:
1. Only one worker can claim and execute a given `(job_kind, job_id)` at a time, receiving
   a monotonically increasing `fence_token`.
2. Active workers periodically renew leases via background heartbeat threads bound to `fence_token`.
3. Stale or crashed workers' expired leases can be reclaimed cleanly with a strictly higher `fence_token`.
4. Staged atomic output publication (`publish_staged_output`) revalidates `fence_token`, lease ownership,
   workspace suspension, session validity, and consent grant inside a serialized `BEGIN IMMEDIATE`
   transaction before promoting the staged file (`os.replace`) and marking `published_outputs.state='published'`.
   Any failure marks the publication `'aborted'` and immediately unlinks the staged file.
"""

from __future__ import annotations

import os
import socket
import threading
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from ..database import db, now
from ..repositories import JobRepository, ProjectRepository, WorkspaceRepository


class LeaseLostError(RuntimeError):
    """Raised when a worker loses its lease or holds a stale fence_token."""


class PublicationBlockedError(RuntimeError):
    """Raised when workspace suspension, revocation, or consent revocation blocks publication."""


def default_worker_id(role: str = "inline") -> str:
    return f"{role}-{socket.gethostname()}-{uuid4().hex[:8]}"


class WorkerLeaseGuard:
    """Context manager managing atomic fenced lease claim, heartbeat renewal, and staged publish."""

    def __init__(
        self,
        cfg,
        *,
        job_kind: str,
        job_id: str,
        worker_id: str | None = None,
        ttl_seconds: int = 120,
        heartbeat_interval: float = 30.0,
        existing_fence_token: int | None = None,
        on_lease_lost=None,
    ):
        self.cfg = cfg
        self.job_kind = job_kind
        self.job_id = str(job_id)
        self.worker_id = worker_id or default_worker_id(job_kind)
        self.ttl_seconds = ttl_seconds
        self.heartbeat_interval = max(0.05, min(heartbeat_interval, ttl_seconds / 2))
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.fence_token: int | None = existing_fence_token
        self.acquired = existing_fence_token is not None
        self._on_lease_lost = on_lease_lost

    def start_heartbeat(self) -> None:
        self._stop.clear()
        self._thread = threading.Thread(
            target=self._heartbeat_loop,
            name=f"lease-{self.job_kind}-{self.job_id[:8]}",
            daemon=True,
        )
        self._thread.start()

    def acquire(self) -> bool:
        with db(self.cfg, True) as c:
            token = JobRepository.acquire_fenced_lease(
                c,
                job_kind=self.job_kind,
                job_id=self.job_id,
                worker_id=self.worker_id,
                ttl_seconds=self.ttl_seconds,
            )
        self.fence_token = token
        self.acquired = token is not None
        if self.acquired:
            self.start_heartbeat()
        return self.acquired

    def _heartbeat_loop(self) -> None:
        while not self._stop.wait(self.heartbeat_interval):
            try:
                with db(self.cfg, True) as c:
                    renewed = JobRepository.renew_lease(
                        c,
                        job_kind=self.job_kind,
                        job_id=self.job_id,
                        worker_id=self.worker_id,
                        ttl_seconds=self.ttl_seconds,
                        fence_token=self.fence_token,
                    )
                if not renewed:
                    if self._on_lease_lost is not None:
                        self._on_lease_lost()
                    return
            except Exception:
                continue

    def _verify_in_tx(self, conn, *, owner: str, require_generation_grant: bool = False) -> None:
        ts = now()
        lease = conn.execute(
            "SELECT worker_id, expires_at FROM worker_leases WHERE job_kind=? AND job_id=?",
            (self.job_kind, self.job_id),
        ).fetchone()
        cur_fence = JobRepository.current_fence_token(
            conn, job_kind=self.job_kind, job_id=self.job_id
        )
        if (
            not lease
            or lease["worker_id"] != self.worker_id
            or lease["expires_at"] <= ts
            or self.fence_token is None
            or cur_fence != self.fence_token
        ):
            raise LeaseLostError(
                f"Worker {self.worker_id} (fence={self.fence_token}) lost lease for {self.job_kind}:{self.job_id} (current_fence={cur_fence})"
            )
        if WorkspaceRepository.get_suspension(conn, owner) is not None:
            raise PublicationBlockedError("Workspace suspended during processing")
        session = WorkspaceRepository.get_session(conn, owner)
        if session is not None and (
            session["revoked_at"] is not None or session["expires_at"] <= ts
        ):
            raise PublicationBlockedError("Workspace session revoked or expired during processing")
        if require_generation_grant and not ProjectRepository.has_valid_generation_grant(
            conn, owner, self.job_id
        ):
            raise PublicationBlockedError("Consent grant revoked during processing")

    def verify_before_publish(self, *, owner: str, require_generation_grant: bool = False) -> None:
        """Fail closed if lease/fence was lost or if workspace/consent was revoked mid-job."""
        with db(self.cfg) as c:
            self._verify_in_tx(c, owner=owner, require_generation_grant=require_generation_grant)

    def publish_staged_output(
        self,
        staged_path: Path,
        final_path: Path,
        *,
        owner: str,
        storage_key: str,
        sha256: str,
        require_generation_grant: bool = False,
    ) -> dict:
        """Recoverable staged atomic publication protocol.

        1. Verifies paths are safe and staged file exists.
        2. Inside a single serialized `BEGIN IMMEDIATE` transaction, revalidates the worker's
           monotonic `fence_token`, unexpired lease, workspace suspension, session state, and
           consent grant.
        3. On ANY authorization/lease failure: records `state='aborted'` (only if this worker
           still owns or no newer worker published), unlinks `staged_path`, and raises.
        4. On success: records `state='staged'`, atomically promotes `os.replace(staged_path, final_path)`,
           and commits `state='published'`.
        """
        if not staged_path.is_file() or staged_path.is_symlink():
            raise FileNotFoundError("Staged output file missing or unsafe")
        if final_path.is_symlink() or final_path.parent.resolve() != final_path.parent:
            raise ValueError("Unsafe final publication path")

        try:
            with db(self.cfg, True) as c:
                self._verify_in_tx(
                    c, owner=owner, require_generation_grant=require_generation_grant
                )
                assert self.fence_token is not None
                JobRepository.record_publication_stage(
                    c,
                    job_kind=self.job_kind,
                    job_id=self.job_id,
                    owner=owner,
                    fence_token=self.fence_token,
                    storage_key=storage_key,
                    sha256=sha256,
                    state="staged",
                )
                os.replace(staged_path, final_path)
                JobRepository.record_publication_stage(
                    c,
                    job_kind=self.job_kind,
                    job_id=self.job_id,
                    owner=owner,
                    fence_token=self.fence_token,
                    storage_key=storage_key,
                    sha256=sha256,
                    state="published",
                )
        except (LeaseLostError, PublicationBlockedError):
            staged_path.unlink(missing_ok=True)
            # Only record 'aborted' if no newer fence_token has already published!
            with db(self.cfg, True) as c:
                existing = JobRepository.get_publication_record(
                    c, job_kind=self.job_kind, job_id=self.job_id
                )
                if existing is None or (
                    self.fence_token is not None and existing["fence_token"] <= self.fence_token
                ):
                    JobRepository.record_publication_stage(
                        c,
                        job_kind=self.job_kind,
                        job_id=self.job_id,
                        owner=owner,
                        fence_token=self.fence_token or 1,
                        storage_key=storage_key,
                        sha256=sha256,
                        state="aborted",
                    )
            raise
        except BaseException:
            staged_path.unlink(missing_ok=True)
            raise

        return {
            "job_kind": self.job_kind,
            "job_id": self.job_id,
            "fence_token": self.fence_token,
            "storage_key": storage_key,
            "sha256": sha256,
            "state": "published",
        }

    def release(self) -> None:
        self._stop.set()
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=2.0)
        if self.acquired:
            try:
                with db(self.cfg, True) as c:
                    JobRepository.release_lease(
                        c,
                        job_kind=self.job_kind,
                        job_id=self.job_id,
                        worker_id=self.worker_id,
                    )
            finally:
                self.acquired = False

    def __enter__(self) -> WorkerLeaseGuard:
        if not self.acquired:
            if not self.acquire():
                raise LeaseLostError(
                    f"Job {self.job_kind}:{self.job_id} is already leased by another worker"
                )
        elif self._thread is None:
            self.start_heartbeat()
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.release()


def _sha256_file(path: Path) -> str:
    import hashlib

    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def reconcile_staged_publications(cfg, *, storage=None) -> dict:
    """Crash-consistent, idempotent recovery for orphaned `'staged'` publication rows.

    Handles crashes between filesystem rename / object-storage upload and DB commit:
    - Skips rows whose worker still holds an active unexpired lease with matching fence_token.
    - If a staged publication's owner is suspended, session revoked/expired, or generation grant
      revoked (or its artifact is missing/corrupt), removes any staged/final artifact and marks
      the row `'aborted'`.
    - If the final artifact exists with exact SHA-256 AND authorization + fence_token are still
      intact, completes recovery idempotently by marking the row `'published'`.
    """
    ts = datetime.now(UTC).isoformat()
    finalized: list[dict] = []
    aborted: list[dict] = []
    with db(cfg, True) as c:
        staged_rows = c.execute(
            "SELECT * FROM published_outputs WHERE state='staged' ORDER BY updated_at ASC"
        ).fetchall()
        for row in staged_rows:
            kind = row["job_kind"]
            jid = row["job_id"]
            owner = row["owner"]
            fence = int(row["fence_token"])
            key = row["storage_key"]
            expected_sha = row["sha256"]

            # Skip if an active worker still holds an unexpired lease at this fence
            lease = c.execute(
                "SELECT expires_at FROM worker_leases WHERE job_kind=? AND job_id=?",
                (kind, jid),
            ).fetchone()
            cur_fence = JobRepository.current_fence_token(c, job_kind=kind, job_id=jid)
            if lease is not None and lease["expires_at"] > ts and cur_fence == fence:
                continue

            # Revalidate authorization & fence monotonicity before deciding finalize vs abort
            auth_ok = True
            if cur_fence is not None and cur_fence > fence:
                auth_ok = False
            if auth_ok and WorkspaceRepository.get_suspension(c, owner) is not None:
                auth_ok = False
            if auth_ok:
                sess = WorkspaceRepository.get_session(c, owner)
                if sess is not None and (sess["revoked_at"] is not None or sess["expires_at"] <= ts):
                    auth_ok = False
            if auth_ok and kind == "generation":
                if not ProjectRepository.has_valid_generation_grant(c, owner, jid):
                    auth_ok = False

            # Check storage/filesystem presence & integrity
            final_ok = False
            if storage is not None and getattr(storage, "backend_name", None) == "s3":
                if auth_ok and storage.exists("outputs", jid, ".mp4"):
                    final_ok = True
                elif not auth_ok and storage.exists("outputs", jid, ".mp4"):
                    storage.delete("outputs", jid, ".mp4")
            else:
                final_path = cfg.storage / key
                staged_part = final_path.with_suffix(".part.mp4")
                if auth_ok and final_path.is_file() and not final_path.is_symlink():
                    if _sha256_file(final_path) == expected_sha:
                        final_ok = True
                        staged_part.unlink(missing_ok=True)
                if not final_ok:
                    staged_part.unlink(missing_ok=True)
                    if not auth_ok and final_path.is_file() and not final_path.is_symlink():
                        final_path.unlink(missing_ok=True)

            if auth_ok and final_ok:
                JobRepository.record_publication_stage(
                    c,
                    job_kind=kind,
                    job_id=jid,
                    owner=owner,
                    fence_token=fence,
                    storage_key=key,
                    sha256=expected_sha,
                    state="published",
                )
                finalized.append({"job_kind": kind, "job_id": jid, "fence_token": fence})
            else:
                JobRepository.record_publication_stage(
                    c,
                    job_kind=kind,
                    job_id=jid,
                    owner=owner,
                    fence_token=fence,
                    storage_key=key,
                    sha256=expected_sha,
                    state="aborted",
                )
                aborted.append({"job_kind": kind, "job_id": jid, "fence_token": fence})

    return {
        "finalized_count": len(finalized),
        "aborted_count": len(aborted),
        "finalized": finalized,
        "aborted": aborted,
    }


def reclaim_stale_leases(cfg, *, storage=None) -> dict:
    """Release expired worker leases, reconcile staged publications, and mark orphaned jobs failed."""
    ts = datetime.now(UTC).isoformat()
    reclaimed: list[dict] = []
    table_map = {
        "detection": ("detection_jobs", "error_message"),
        "generation": ("generation_jobs", "error_message"),
        "export": ("exports", "error"),
    }
    with db(cfg, True) as c:
        expired = JobRepository.list_expired_leases(c, ts)
        for lease in expired:
            kind = lease["job_kind"]
            jid = lease["job_id"]
            table, err_col = table_map[kind]
            c.execute(
                f"""UPDATE {table} SET state='failed', {err_col}='Worker lease expired before completion. Retry safely.', updated_at=?
                    WHERE id=? AND state NOT IN ('completed','cancelled','failed','expired','missing','corrupt')""",
                (ts, jid),
            )
            JobRepository.release_lease(c, job_kind=kind, job_id=jid)
            reclaimed.append({"job_kind": kind, "job_id": jid, "previous_worker": lease["worker_id"]})
    pub_recovery = reconcile_staged_publications(cfg, storage=storage)
    return {
        "reclaimed_count": len(reclaimed),
        "items": reclaimed,
        "publication_recovery": pub_recovery,
    }
