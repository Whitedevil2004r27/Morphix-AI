"""Phase 2.9 regression tests: model eligibility gate, public health minimization,
strict public sessions, repository layer, worker leases, distributed Redis rate
limiter (fail-closed), storage backend abstraction, operator triage/suspension,
and Schema 29 -> 30 migration.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app.admin import main as admin_main
from app.config import VERSION, Settings
from app.database import CURRENT_SCHEMA_VERSION, check_integrity, db, initialize
from app.engine.interfaces import ed25519_public_key, ed25519_sign
from app.engine.models import (
    MANDATORY_RELEASE_GATES,
    canonical_authorization_payload,
    load_manifest,
    public_release_eligibility,
    verify_model,
)
from app.main import create_app
from app.repositories import (
    JobRepository,
    MediaRepository,
    ProjectRepository,
    WorkspaceRepository,
)
from app.services.abuse_service import RedisRateLimiter, require_ai_enabled
from app.services.session_service import hash_workspace_key
from app.services.storage_backend import LocalStorageBackend, S3StorageBackend

API = "/api/v1"


def test_model_public_release_eligibility_fails_closed(tmp_path, monkeypatch, synthetic_release):
    deployment, bindings = synthetic_release
    # Real bundled manifest has restricted InsightFace R50 + unverified GHOST weights
    real_elig = public_release_eligibility()
    assert real_elig["eligible"] is False
    assert set(real_elig["blocked_models"]) >= {
        "arcface_w600k_r50",
        "ghost_1_256",
        "arcface_converter_ghost",
    }

    # Even if MORPHIX_PUBLIC_AI_ENABLED=True, public mode MUST still reject AI processing!
    pub_cfg = Settings(
        storage=tmp_path / "pub_gate",
        deployment_profile="public",
        strict_sessions=True,
        origins=["https://app.example.com"],
        allowed_hosts=["api.example.com"],
        public_ai_enabled=True,
        public_release_authorization="OWNER-TEST-AUTH",
    )
    with pytest.raises(HTTPException) as exc:
        require_ai_enabled(pub_cfg)
    assert exc.value.status_code == 503

    # Synthetic manifest where all required models are verified + explicitly cleared passes
    mdir = tmp_path / "cleared_models"
    mdir.mkdir()
    blob = b"synthetic-cleared-model-bytes"
    blob_sha = hashlib.sha256(blob).hexdigest()
    (mdir / "cleared.onnx").write_bytes(blob)
    manifest_bytes = json.dumps(
        {
            "models": {
                "cleared": {
                    "name": "Synthetic Cleared",
                    "role": "face_detection",
                    "filename": "cleared.onnx",
                    "version": "1.0",
                    "license": "MIT",
                    "commercial_use": "permitted",
                    "public_service_rights": "permitted",
                    "provenance_verified": True,
                    "public_eligible": True,
                    "required_for_replacement": True,
                    "source_url": "https://example.org/cleared.onnx",
                    "size_bytes": len(blob),
                    "sha256": blob_sha,
                }
            }
        }
    ).encode("utf-8")
    (mdir / "manifest.json").write_bytes(manifest_bytes)
    auth_record = {
        "approved_by": "Morphix Owner",
        "approved_at": datetime.now(UTC).isoformat(),
        "expires_at": (datetime.now(UTC) + timedelta(days=30)).isoformat(),
        "release_version": VERSION,
        **bindings,
        "gates_cleared": list(MANDATORY_RELEASE_GATES),
        "manifest_sha256": hashlib.sha256(manifest_bytes).hexdigest(),
        "cleared_models": {"cleared": blob_sha},
    }
    seed = b"morphix-test-ed25519-seed-000001"
    pubkey = ed25519_public_key(seed)
    canonical = canonical_authorization_payload(
        auth_record, manifest_sha256=auth_record["manifest_sha256"], keys=("cleared",)
    )
    auth_record["signature"] = ed25519_sign(seed, canonical).hex()
    auth_json = json.dumps(auth_record)
    cleared_cfg = Settings(
        storage=tmp_path / "pub_cleared",
        deployment_profile="public",
        strict_sessions=True,
        origins=["https://app.example.com"],
        allowed_hosts=["api.example.com"],
        public_ai_enabled=True,
        **deployment,
        public_release_authorization=auth_json,
    )
    load_manifest.cache_clear()
    verify_model.cache_clear()
    try:
        assert public_release_eligibility(mdir)["eligible"] is True
        # Without signing pubkey configured, public mode MUST still fail closed!
        monkeypatch.delenv("MORPHIX_RELEASE_AUTHORIZATION_PUBKEY", raising=False)
        monkeypatch.delenv("MORPHIX_RELEASE_AUTHORIZATION_KEY", raising=False)
        with pytest.raises(HTTPException) as exc_unsigned:
            require_ai_enabled(cleared_cfg, models_dir=mdir)
        assert exc_unsigned.value.status_code == 503
        # With valid Ed25519 pubkey configured, signed approval succeeds
        monkeypatch.setenv("MORPHIX_RELEASE_AUTHORIZATION_PUBKEY", pubkey.hex())
        require_ai_enabled(cleared_cfg, models_dir=mdir)
    finally:
        load_manifest.cache_clear()
        verify_model.cache_clear()


def test_public_profile_strict_sessions_and_health_minimization(tmp_path):
    # Public profile must refuse strict_sessions=False at startup
    with pytest.raises(ValueError, match="strict_sessions=True"):
        Settings(
            storage=tmp_path / "bad_strict",
            deployment_profile="public",
            strict_sessions=False,
            origins=["https://app.example.com"],
            allowed_hosts=["api.example.com"],
        )

    pub_cfg = Settings(
        storage=tmp_path / "pub_min",
        deployment_profile="public",
        strict_sessions=True,
        origins=["https://app.example.com"],
        allowed_hosts=["api.example.com"],
        public_ai_enabled=True,  # Still blocked by fail-closed model eligibility!
    )
    with TestClient(
        create_app(pub_cfg),
        base_url="https://api.example.com",
        client=("198.51.100.20", 51000),
        headers={"Origin": "https://app.example.com"},
    ) as c:
        h = c.get(API + "/health")
        assert h.status_code == 200
        body = h.json()
        assert body["status"] == "ok"
        assert body["ai_available"] is False
        assert body["public_release_eligible"] is False
        # Sensitive hardware/provider fields must NOT leak in public mode
        for hidden in ("active_device", "active_execution_provider", "detection_available"):
            assert hidden not in body

        # Hardware capabilities endpoint must be blocked in public mode
        caps = c.get(API + "/system/capabilities")
        assert caps.status_code == 403

        # Arbitrary client key rejected in strict public mode
        assert c.get(API + "/projects", headers={"X-Workspace-Key": "9" * 64}).status_code == 401

        # Server-issued session works for project CRUD, but AI routes still fail closed (503)
        s = c.post(API + "/session")
        assert s.status_code == 201
        key = s.json()["workspace_key"]
        assert c.get(API + "/projects", headers={"X-Workspace-Key": key}).status_code == 200
        det = c.post(
            API + "/detections",
            headers={"X-Workspace-Key": key},
            json={"video_id": str(uuid4()), "consent": True},
        )
        assert det.status_code == 503


def test_worker_leases_and_repository_operations(tmp_path):
    cfg = Settings(storage=tmp_path)
    initialize(cfg)
    jid = str(uuid4())
    with db(cfg, True) as c:
        assert JobRepository.acquire_lease(c, job_kind="generation", job_id=jid, worker_id="w1", ttl_seconds=60)
        # Second worker cannot steal active lease
        assert not JobRepository.acquire_lease(c, job_kind="generation", job_id=jid, worker_id="w2", ttl_seconds=60)
        # Same worker can renew lease
        assert JobRepository.renew_lease(c, job_kind="generation", job_id=jid, worker_id="w1", ttl_seconds=90)
        assert not JobRepository.renew_lease(c, job_kind="generation", job_id=jid, worker_id="w2", ttl_seconds=90)
        # Simulate stale/expired lease -> w2 can atomically reclaim it
        past = (datetime.now(UTC) - timedelta(seconds=10)).isoformat()
        c.execute("UPDATE worker_leases SET expires_at=? WHERE job_id=?", (past, jid))
        assert len(JobRepository.list_expired_leases(c)) == 1
        assert JobRepository.acquire_lease(c, job_kind="generation", job_id=jid, worker_id="w2", ttl_seconds=60)
        assert JobRepository.release_lease(c, job_kind="generation", job_id=jid, worker_id="w2") == 1

        # Operational metrics never expose PII or raw keys
        metrics = JobRepository.operational_metrics(c)
        assert metrics["active_jobs_total"] == 0
        assert metrics["active_leases"] == 0

        # Media & Project repository sanity
        assert MediaRepository.get_active(c, "nobody", str(uuid4())) is None
        assert ProjectRepository.get_owned(c, "nobody", str(uuid4())) is None


def test_redis_rate_limiter_sliding_window_and_fail_closed():
    class FakeRedis:
        def __init__(self):
            self.zsets: dict[str, list[tuple[str, int]]] = {}

        def eval(self, script, numkeys, key, now_ms, window_ms, limit, member):
            cutoff = now_ms - window_ms
            entries = [(m, s) for m, s in self.zsets.get(key, []) if s > cutoff]
            if len(entries) >= limit:
                self.zsets[key] = entries
                return [0, 5]
            entries.append((member, now_ms))
            self.zsets[key] = entries
            return [1, 0]

    limiter = RedisRateLimiter(client=FakeRedis(), fail_closed=True)
    assert limiter.check("global", "127.0.0.1", 2) == (True, 0)
    assert limiter.check("global", "127.0.0.1", 2) == (True, 0)
    allowed, retry = limiter.check("global", "127.0.0.1", 2)
    assert allowed is False and retry >= 1

    class BrokenRedis:
        def eval(self, *args, **kwargs):
            raise ConnectionError("redis unreachable")

    broken = RedisRateLimiter(client=BrokenRedis(), fail_closed=True)
    with pytest.raises(HTTPException) as exc:
        broken.check("global", "127.0.0.1", 10)
    assert exc.value.status_code == 503


def test_storage_backend_abstraction_and_traversal_protection(tmp_path):
    for d in ("uploads", "references", "temporary", "outputs"):
        (tmp_path / d).mkdir()
    local = LocalStorageBackend(tmp_path)
    oid = str(uuid4())
    src = tmp_path / "temporary" / str(uuid4())
    src.write_bytes(b"hello-private")
    key = local.put_file_atomic(src, "outputs", oid, ".mp4")
    assert key == f"outputs/{oid}.mp4"
    assert local.exists("outputs", oid, ".mp4") is True
    assert local.delete("outputs", oid, ".mp4") is True
    assert local.exists("outputs", oid, ".mp4") is False

    with pytest.raises(ValueError):
        local.object_key("outside", oid)
    with pytest.raises(ValueError):
        local.object_key("outputs", "not-a-uuid")
    with pytest.raises(ValueError):
        local.object_key("outputs", oid, "/../evil")

    s3 = S3StorageBackend(bucket="morphix-private-test", prefix="tenant-a")
    assert s3.object_key("uploads", oid) == f"tenant-a/uploads/{oid}"
    with pytest.raises(ValueError):
        S3StorageBackend(bucket="bad bucket name")


def test_operator_abuse_triage_and_workspace_suspension(tmp_path, monkeypatch):
    cfg = Settings(storage=tmp_path, strict_sessions=True)
    with TestClient(
        create_app(cfg),
        base_url="http://127.0.0.1:8000",
        client=("127.0.0.1", 53200),
    ) as c:
        s = c.post(API + "/session").json()
        key = s["workspace_key"]
        owner = hash_workspace_key(key)
        h = {"X-Workspace-Key": key}
        assert c.get(API + "/projects", headers=h).status_code == 200

        rep = c.post(
            API + "/reports",
            headers=h,
            json={
                "category": "harassment",
                "resource_kind": "general",
                "summary": "Synthetic operator workflow verification test report.",
            },
        )
        assert rep.status_code == 201
        rid = rep.json()["id"]

        monkeypatch.setenv("MORPHIX_STORAGE", str(tmp_path))
        assert admin_main(["triage-report", rid, "--status", "reviewed", "--notes", "Escalated"]) == 0
        assert admin_main(["suspend-workspace", owner, "--reason", "Pending abuse review"]) == 0
        assert admin_main(["metrics"]) == 0
        assert admin_main(["verify-models"]) == 0

        # Suspended workspace is immediately blocked with 403
        assert c.get(API + "/projects", headers=h).status_code == 403

        # Unsuspending restores access
        assert admin_main(["unsuspend-workspace", owner]) == 0
        assert c.get(API + "/projects", headers=h).status_code == 200

        with db(cfg) as conn:
            reports = WorkspaceRepository.list_abuse_reports(conn, status="reviewed")
            assert len(reports) == 1 and reports[0]["id"] == rid


def test_schema_29_to_30_migration_backup_and_preservation(tmp_path):
    cfg = Settings(storage=tmp_path)
    tmp_path.mkdir(parents=True, exist_ok=True)
    models_dir = Path(__file__).resolve().parents[1] / "app" / "models"
    schema_v28 = (models_dir / "schema.sql").read_text(encoding="utf-8")
    mig_029 = (models_dir / "migrations" / "029_workspaces_and_quotas.sql").read_text(encoding="utf-8")

    conn = sqlite3.connect(tmp_path / "metadata.sqlite3")
    conn.executescript(schema_v28)
    conn.executescript(mig_029)
    conn.execute(
        "INSERT INTO workspaces VALUES('w_legacy','2026-01-01T00:00:00+00:00','2026-01-01T00:00:00+00:00','2027-01-01T00:00:00+00:00',NULL,'csrf123')"
    )
    conn.execute("PRAGMA user_version=29")
    conn.commit()
    conn.close()

    initialize(cfg)
    initialize(cfg)  # Idempotent

    status = check_integrity(cfg)
    assert status["ok"] is True
    assert status["schema_version"] == CURRENT_SCHEMA_VERSION == 31
    backups = list((tmp_path / "backups").glob("pre-migration-v29-*.sqlite3"))
    assert len(backups) == 1
    with db(cfg) as c:
        assert c.execute("SELECT csrf_token FROM workspaces WHERE owner='w_legacy'").fetchone()[0] == "csrf123"
        tables = {
            r[0]
            for r in c.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
            ).fetchall()
        }
        assert len(tables) == 34
        assert {
            "worker_leases",
            "worker_lease_fences",
            "published_outputs",
            "workspace_suspensions",
            "abuse_report_actions",
        } <= tables
