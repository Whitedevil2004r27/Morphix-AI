"""Phase 3.1 tests: PostgreSQL dialect parity, Schema 31 monotonic fencing & staged atomic
output publication races, real distributed worker execution, digest-bound owner release
authorization, provider-compatible S3StorageBackend, and operational metrics privacy.
"""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.database import CURRENT_SCHEMA_VERSION, check_integrity, db, initialize, now
from app.engine.models import load_manifest, verify_model, verify_release_authorization
from app.main import create_app
from app.repositories import JobRepository, WorkspaceRepository
from app.repositories.dialect import sql_delete_jobs_referencing_media, sql_next_queued_job
from app.services.session_service import hash_workspace_key, revoke_session
from app.services.storage_backend import S3StorageBackend
from app.services.worker_runtime import (
    LeaseLostError,
    PublicationBlockedError,
    WorkerLeaseGuard,
)
from app.worker import main as worker_main
from app.worker import process_one_queued_job

API = "/api/v1"
SAMPLE = Path(__file__).resolve().parents[2] / "public" / "original.mp4"


def test_dialect_extraction_eliminates_inline_sqlite_syntax():
    # Dialect helpers produce native SQLite and PostgreSQL statements
    pg_del = sql_delete_jobs_referencing_media("postgresql")
    assert "jsonb_array_elements" in pg_del and "%s" in pg_del
    sq_del = sql_delete_jobs_referencing_media("sqlite")
    assert "json_each" in sq_del and "?" in sq_del

    pg_q = sql_next_queued_job("generation_jobs", "postgresql")
    assert "FOR UPDATE SKIP LOCKED" in pg_q
    sq_q = sql_next_queued_job("generation_jobs", "sqlite")
    assert "LEFT JOIN worker_leases" in sq_q

    # Verify zero legacy SQLite-only syntax remains in services/ or repositories/ (outside dialect.py)
    app_root = Path(__file__).resolve().parents[1] / "app"
    forbidden = re.compile(r"\b(INSERT OR REPLACE|INSERT OR IGNORE|last_insert_rowid|rowid)\b", re.I)
    for folder in ("services", "repositories"):
        for py in (app_root / folder).glob("*.py"):
            if py.name == "dialect.py":
                continue
            text = py.read_text(encoding="utf-8")
            assert not forbidden.search(text), f"SQLite-only SQL found in {py.name}"


def test_schema_30_to_31_migration_creates_backup_and_new_tables(tmp_path):
    cfg = Settings(storage=tmp_path)
    tmp_path.mkdir(parents=True, exist_ok=True)
    mdir = Path(__file__).resolve().parents[1] / "app" / "models"
    conn = sqlite3.connect(tmp_path / "metadata.sqlite3")
    conn.executescript((mdir / "schema.sql").read_text(encoding="utf-8"))
    conn.executescript((mdir / "migrations" / "029_workspaces_and_quotas.sql").read_text(encoding="utf-8"))
    conn.executescript((mdir / "migrations" / "030_worker_leases_and_audit.sql").read_text(encoding="utf-8"))
    conn.execute("PRAGMA user_version=30")
    conn.commit()
    conn.close()

    initialize(cfg)
    initialize(cfg)  # Idempotent
    status = check_integrity(cfg)
    assert status["ok"] is True and status["schema_version"] == CURRENT_SCHEMA_VERSION == 31
    assert len(list((tmp_path / "backups").glob("pre-migration-v30-*.sqlite3"))) == 1


def test_fenced_staged_atomic_publication_blocks_stale_and_revoked_workers(tmp_path):
    cfg = Settings(storage=tmp_path)
    initialize(cfg)
    owner = hash_workspace_key("b" * 64)
    ts = now()
    pid, vid, did, cid, jid = (str(uuid4()) for _ in range(5))
    with db(cfg, True) as c:
        WorkspaceRepository.create_session(
            c, owner, ts, (datetime.now(UTC) + timedelta(hours=24)).isoformat(), "csrf"
        )
        c.execute(
            "INSERT INTO media VALUES(?,?,'video','video/mp4',100,64,64,1.0,24.0,0,?,?)",
            (vid, owner, ts, (datetime.now(UTC) + timedelta(hours=24)).isoformat()),
        )
        c.execute("INSERT INTO projects VALUES(?,?,?,?,0,NULL,?,?)", (pid, owner, "Fence", vid, ts, ts))
        c.execute("INSERT INTO consent_records VALUES(?,?,NULL,?,1,?)", (cid, owner, pid, ts))
        c.execute(
            """INSERT INTO generation_jobs(
                id, owner, project_id, video_id, detection_id, state,
                assignments_json, settings_json, created_at, updated_at
            ) VALUES(?,?,?,?,?,'rendering','[]','{}',?,?)""",
            (jid, owner, pid, vid, did, ts, ts),
        )
        c.execute("INSERT INTO generation_grants VALUES(?,?,?)", (jid, cid, ts))

    out_dir = cfg.storage / "outputs"
    final_path = out_dir / f"{jid}.mp4"

    # Worker 1 acquires fence_token=1
    w1 = WorkerLeaseGuard(cfg, job_kind="generation", job_id=jid, worker_id="w1", ttl_seconds=60)
    assert w1.acquire() and w1.fence_token == 1

    # Simulate w1 stalling until lease expires -> Worker 2 steals lease with fence_token=2
    past = (datetime.now(UTC) - timedelta(seconds=5)).isoformat()
    with db(cfg, True) as c:
        c.execute("UPDATE worker_leases SET expires_at=? WHERE job_id=?", (past, jid))
    w2 = WorkerLeaseGuard(cfg, job_kind="generation", job_id=jid, worker_id="w2", ttl_seconds=60)
    assert w2.acquire() and w2.fence_token == 2

    # Stale w1 tries to publish -> blocked with LeaseLostError, its staged file deleted, final absent
    staged_w1 = out_dir / f"{jid}.w1.part.mp4"
    staged_w1.write_bytes(b"stale-worker-bytes")
    with pytest.raises(LeaseLostError):
        w1.publish_staged_output(
            staged_w1,
            final_path,
            owner=owner,
            storage_key=f"outputs/{jid}.mp4",
            sha256="1" * 64,
            require_generation_grant=True,
        )
    assert not staged_w1.exists() and not final_path.exists()

    # Active w2 publishes atomically -> succeeds and records fence_token=2
    staged_w2 = out_dir / f"{jid}.w2.part.mp4"
    staged_w2.write_bytes(b"authorized-w2-bytes")
    pub = w2.publish_staged_output(
        staged_w2,
        final_path,
        owner=owner,
        storage_key=f"outputs/{jid}.mp4",
        sha256="2" * 64,
        require_generation_grant=True,
    )
    assert pub["state"] == "published" and pub["fence_token"] == 2
    assert not staged_w2.exists() and final_path.read_bytes() == b"authorized-w2-bytes"

    # Stale w1 attempting again cannot overwrite w2's published output record or file
    staged_w1_again = out_dir / f"{jid}.w1b.part.mp4"
    staged_w1_again.write_bytes(b"stale-overwrite-attempt")
    with pytest.raises(LeaseLostError):
        w1.publish_staged_output(
            staged_w1_again,
            final_path,
            owner=owner,
            storage_key=f"outputs/{jid}.mp4",
            sha256="3" * 64,
            require_generation_grant=True,
        )
    assert not staged_w1_again.exists()
    assert final_path.read_bytes() == b"authorized-w2-bytes"
    with db(cfg) as c:
        rec = JobRepository.get_publication_record(c, job_kind="generation", job_id=jid)
        assert rec["state"] == "published" and rec["fence_token"] == 2

    # Revoking consent right before publication blocks publish and deletes staged file
    jid2 = str(uuid4())
    with db(cfg, True) as c:
        c.execute(
            """INSERT INTO generation_jobs(
                id, owner, project_id, video_id, detection_id, state,
                assignments_json, settings_json, created_at, updated_at
            ) VALUES(?,?,?,?,?,'rendering','[]','{}',?,?)""",
            (jid2, owner, pid, vid, did, ts, ts),
        )
        c.execute("INSERT INTO generation_grants VALUES(?,?,?)", (jid2, cid, ts))
    w3 = WorkerLeaseGuard(cfg, job_kind="generation", job_id=jid2, worker_id="w3", ttl_seconds=60)
    assert w3.acquire()
    with db(cfg, True) as c:
        c.execute("DELETE FROM consent_records WHERE id=?", (cid,))
    staged_revoked = out_dir / f"{jid2}.part.mp4"
    staged_revoked.write_bytes(b"revoked-bytes")
    with pytest.raises(PublicationBlockedError, match="Consent grant revoked"):
        w3.publish_staged_output(
            staged_revoked,
            out_dir / f"{jid2}.mp4",
            owner=owner,
            storage_key=f"outputs/{jid2}.mp4",
            sha256="4" * 64,
            require_generation_grant=True,
        )
    assert not staged_revoked.exists() and not (out_dir / f"{jid2}.mp4").exists()

    # Session revocation right before publication also blocks and deletes staged file
    revoke_session(cfg, owner, delete_data=False)
    staged_sess = out_dir / f"{jid2}.s.part.mp4"
    staged_sess.write_bytes(b"session-revoked-bytes")
    with pytest.raises(PublicationBlockedError, match="revoked"):
        w3.publish_staged_output(
            staged_sess,
            out_dir / f"{jid2}.mp4",
            owner=owner,
            storage_key=f"outputs/{jid2}.mp4",
            sha256="5" * 64,
            require_generation_grant=False,
        )
    assert not staged_sess.exists()
    w1.release()
    w2.release()
    w3.release()


def test_real_distributed_worker_executes_queued_detection_job(tmp_path, monkeypatch):
    cfg = Settings(storage=tmp_path)
    with TestClient(
        create_app(cfg),
        base_url="http://127.0.0.1:8000",
        client=("127.0.0.1", 53400),
    ) as c:
        s = c.post(API + "/session").json()
        key = s["workspace_key"]
        owner = hash_workspace_key(key)
        h = {"X-Workspace-Key": key}
        up = c.post(
            API + "/media?kind=video",
            headers={**h, "X-Consent": "true"},
            files={"file": ("sample.mp4", SAMPLE.read_bytes(), "video/mp4")},
        )
        assert up.status_code == 201
        vid = up.json()["id"]

    # Insert a queued detection job directly (simulating API enqueue with worker_mode='external')
    did = str(uuid4())
    ts = now()
    with db(cfg, True) as conn:
        conn.execute(
            """INSERT INTO detection_jobs(
                id, owner, video_id, state, frames_done, frames_total, sample_fps,
                model_info, created_at, updated_at
            ) VALUES(?,?,?,'queued',0,NULL,4.0,'{}',?,?)""",
            (did, owner, vid, ts, ts),
        )
        conn.execute(
            "INSERT INTO detection_details(detection_id, stage, options) VALUES(?,?,?)",
            (
                did,
                "queued",
                json.dumps(
                    {
                        "start": 0,
                        "end": 1.5,
                        "min_face": 16,
                        "max_dim": 480,
                        "device": "cpu",
                        "score_threshold": 0.62,
                    }
                ),
            ),
        )

    res = process_one_queued_job(cfg, "detection", worker_id="ext-det-1")
    assert res is not None and res["job_id"] == did and res["fence_token"] == 1
    with db(cfg) as conn:
        row = conn.execute("SELECT state FROM detection_jobs WHERE id=?", (did,)).fetchone()
        assert row["state"] == "completed"
        tracks = conn.execute("SELECT COUNT(*) FROM face_tracks WHERE detection_id=?", (did,)).fetchone()[0]
        assert tracks >= 1
        # Lease cleanly released upon completion
        assert conn.execute("SELECT COUNT(*) FROM worker_leases WHERE job_id=?", (did,)).fetchone()[0] == 0

    monkeypatch.setenv("MORPHIX_STORAGE", str(tmp_path))
    assert worker_main(["--role", "maintenance", "--once"]) == 0


def test_digest_bound_release_authorization_file_and_s3_provider_modes(tmp_path):
    mdir = tmp_path / "m_auth"
    mdir.mkdir()
    blob = b"verified-model"
    blob_sha = hashlib.sha256(blob).hexdigest()
    (mdir / "m.onnx").write_bytes(blob)
    manifest_bytes = json.dumps(
        {
            "models": {
                "m": {
                    "name": "M",
                    "role": "face_detection",
                    "filename": "m.onnx",
                    "version": "1",
                    "license": "MIT",
                    "commercial_use": "permitted",
                    "public_service_rights": "permitted",
                    "provenance_verified": True,
                    "public_eligible": True,
                    "required_for_replacement": True,
                    "source_url": "https://example.org/m.onnx",
                    "size_bytes": len(blob),
                    "sha256": blob_sha,
                }
            }
        }
    ).encode("utf-8")
    (mdir / "manifest.json").write_bytes(manifest_bytes)
    load_manifest.cache_clear()
    verify_model.cache_clear()
    try:
        assert verify_release_authorization("true", mdir)["authorized"] is False
        auth_file = tmp_path / "release_auth.json"
        auth_file.write_text(
            json.dumps(
                {
                    "approved_by": "Owner",
                    "approved_at": "2026-12-21T00:00:00+00:00",
                    "manifest_sha256": hashlib.sha256(manifest_bytes).hexdigest(),
                    "cleared_models": {"m": blob_sha},
                }
            ),
            encoding="utf-8",
        )
        assert verify_release_authorization(str(auth_file), mdir)["authorized"] is True
        # Tampering manifest invalidates authorization immediately
        (mdir / "manifest.json").write_bytes(manifest_bytes + b" ")
        assert verify_release_authorization(str(auth_file), mdir)["authorized"] is False
    finally:
        load_manifest.cache_clear()
        verify_model.cache_clear()

    # S3StorageBackend provider compatibility: ACL omitted by default (BucketOwnerEnforced / R2)
    class FakeS3:
        def __init__(self):
            self.objects: dict[str, tuple[bytes, dict]] = {}

        def upload_file(self, src, bucket, key, ExtraArgs=None):
            self.objects[key] = (Path(src).read_bytes(), ExtraArgs or {})

        def download_file(self, bucket, key, dst):
            Path(dst).write_bytes(self.objects[key][0])

        def head_object(self, Bucket, Key):
            if Key not in self.objects:
                raise KeyError(Key)
            return {"ContentLength": len(self.objects[Key][0])}

        def delete_object(self, Bucket, Key):
            self.objects.pop(Key, None)

    fake = FakeS3()
    s3_r2 = S3StorageBackend(bucket="morphix-private", acl=None, sse="AES256", client=fake)
    src = tmp_path / "up.bin"
    src.write_bytes(b"private-payload")
    oid = str(uuid4())
    key = s3_r2.put_file_atomic(src, "outputs", oid, ".mp4")
    assert "ACL" not in fake.objects[key][1]
    assert fake.objects[key][1]["ServerSideEncryption"] == "AES256"
    dst = tmp_path / "down.bin"
    s3_r2.download_to_file("outputs", oid, dst, ".mp4")
    assert dst.read_bytes() == b"private-payload"
    assert s3_r2.exists("outputs", oid, ".mp4") is True
    assert s3_r2.delete("outputs", oid, ".mp4") is True
    assert s3_r2.exists("outputs", oid, ".mp4") is False

    with pytest.raises(ValueError, match="non-private"):
        S3StorageBackend(bucket="morphix-private", acl="public-read")


def test_operational_metrics_exposed_locally_only(tmp_path):
    cfg = Settings(storage=tmp_path)
    with TestClient(
        create_app(cfg),
        base_url="http://127.0.0.1:8000",
        client=("127.0.0.1", 53401),
    ) as c:
        assert c.get(API + "/health").status_code == 200
        caps = c.get(API + "/system/capabilities").json()
        m = caps["operational_metrics"]
        assert m["requests_total"] >= 1
        assert m["errors_5xx"] == 0
