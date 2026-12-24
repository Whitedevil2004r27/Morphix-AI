"""Phase 3.0 tests: DB adapter, SQLite->PostgreSQL migration/parity CLI, multi-worker lease
contention/crash/revocation/suspension safety, and triple-lock model release eligibility.
"""

from __future__ import annotations

import hashlib
import json
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app.config import VERSION, Settings
from app.database import db, initialize, now
from app.db_adapter import (
    DatabaseAdapter,
    detect_dialect,
    redact_dsn,
    translate_qmark_to_pyformat,
    validate_postgres_dsn,
)
from app.engine.interfaces import ed25519_public_key, ed25519_sign
from app.engine.models import (
    MANDATORY_RELEASE_GATES,
    canonical_authorization_payload,
    load_manifest,
    public_release_eligibility,
    verify_model,
)
from app.main import create_app
from app.migrate_pg import (
    export_sqlite_bundle,
    inspect_sqlite_source,
    verify_bundle_integrity,
)
from app.migrate_pg import main as migrate_main
from app.repositories import WorkspaceRepository
from app.services.abuse_service import require_ai_enabled
from app.services.session_service import hash_workspace_key, revoke_session
from app.services.worker_runtime import (
    LeaseLostError,
    PublicationBlockedError,
    WorkerLeaseGuard,
    reclaim_stale_leases,
)
from app.worker import run_maintenance_cycle

API = "/api/v1"


def test_db_adapter_dialect_dsn_redaction_and_qmark_translation(tmp_path):
    assert detect_dialect(None) == "sqlite"
    assert detect_dialect("postgresql://morphix_app:supersecret@db.internal:5432/morphix") == "postgresql"
    with pytest.raises(ValueError):
        detect_dialect("mysql://user:pass@host/db")

    redacted = redact_dsn("postgresql://morphix_app:supersecret@db.internal:5432/morphix?sslmode=verify-full")
    assert "supersecret" not in redacted
    assert "morphix_app:***@" in redacted

    assert (
        translate_qmark_to_pyformat("SELECT * FROM projects WHERE owner=? AND name='why?' AND id=?")
        == "SELECT * FROM projects WHERE owner=%s AND name='why?' AND id=%s"
    )

    with pytest.raises(ValueError, match="sslmode"):
        validate_postgres_dsn("postgresql://app:pw@db.internal:5432/morphix", require_tls=True)
    info = validate_postgres_dsn(
        "postgresql://app:pw@db.internal:5432/morphix?sslmode=verify-full", require_tls=True
    )
    assert info["sslmode"] == "verify-full" and "pw" not in info["redacted_dsn"]

    # Local default adapter uses SQLite seamlessly
    cfg = Settings(storage=tmp_path)
    initialize(cfg)
    adapter = DatabaseAdapter(cfg)
    assert adapter.dialect == "sqlite"
    with adapter.session() as c:
        assert c.execute("SELECT 1").fetchone()[0] == 1
    adapter.close()


def test_sqlite_to_postgres_migration_dry_run_export_and_tamper_detection(tmp_path, monkeypatch):
    cfg = Settings(storage=tmp_path)
    with TestClient(
        create_app(cfg),
        base_url="http://127.0.0.1:8000",
        client=("127.0.0.1", 53301),
    ) as c:
        s = c.post(API + "/session").json()
        h = {"X-Workspace-Key": s["workspace_key"]}
        assert c.post(API + "/projects", headers=h, json={"name": "Parity Project"}).status_code == 201

    audit = inspect_sqlite_source(cfg)
    assert audit["ok"] is True
    assert audit["schema_version"] == 31
    assert audit["table_count"] == 34
    assert audit["row_counts"]["projects"] == 1
    assert audit["row_counts"]["workspaces"] == 1
    assert audit["invalid_disclosure"] == 0 and audit["orphan_grants"] == 0

    bundle = export_sqlite_bundle(cfg)
    assert verify_bundle_integrity(bundle) is True
    assert bundle["row_counts"]["projects"] == 1
    # Tampering invalidates SHA-256 digest
    bundle["data"]["projects"][0]["name"] = "Tampered"
    assert verify_bundle_integrity(bundle) is False

    out_file = tmp_path / "export" / "bundle.json"
    monkeypatch.setenv("MORPHIX_STORAGE", str(tmp_path))
    assert migrate_main(["--dry-run"]) == 0
    assert migrate_main(["--export-json", str(out_file)]) == 0
    assert out_file.is_file()


def test_multi_worker_race_heartbeat_crash_and_revocation_guards(tmp_path):
    cfg = Settings(storage=tmp_path)
    initialize(cfg)
    jid = str(uuid4())

    # 1. Six concurrent workers race to claim the exact same job -> exactly 1 wins
    def try_claim(idx: int) -> bool:
        guard = WorkerLeaseGuard(
            cfg, job_kind="generation", job_id=jid, worker_id=f"w-{idx}", ttl_seconds=60
        )
        ok = guard.acquire()
        if ok:
            time.sleep(0.15)
            guard.release()
        return ok

    with ThreadPoolExecutor(max_workers=6) as pool:
        winners = list(pool.map(try_claim, range(6)))
    assert sum(winners) == 1

    # 2. Heartbeat renewal updates heartbeat_at while active
    g = WorkerLeaseGuard(
        cfg, job_kind="generation", job_id=jid, worker_id="hb-worker", ttl_seconds=10, heartbeat_interval=0.05
    )
    with g:
        with db(cfg) as c:
            hb1 = c.execute(
                "SELECT heartbeat_at FROM worker_leases WHERE job_id=?", (jid,)
            ).fetchone()[0]
        time.sleep(0.15)
        with db(cfg) as c:
            hb2 = c.execute(
                "SELECT heartbeat_at FROM worker_leases WHERE job_id=?", (jid,)
            ).fetchone()[0]
        assert hb2 >= hb1

    # 3. Stale/crashed worker lease expires -> reclaimed, and stale worker blocked from publishing
    raw_key = "a" * 64
    owner = hash_workspace_key(raw_key)
    ts = now()
    pid = str(uuid4())
    vid = str(uuid4())
    did = str(uuid4())
    cid = str(uuid4())
    with db(cfg, True) as c:
        WorkspaceRepository.create_session(
            c, owner, ts, (datetime.now(UTC) + timedelta(hours=24)).isoformat(), "csrf"
        )
        c.execute(
            "INSERT INTO media VALUES(?,?,'video','video/mp4',100,64,64,1.0,24.0,0,?,?)",
            (vid, owner, ts, (datetime.now(UTC) + timedelta(hours=24)).isoformat()),
        )
        c.execute(
            "INSERT INTO projects VALUES(?,?,?,'" + vid + "',0,NULL,?,?)",
            (pid, owner, "Worker Test", ts, ts),
        )
        c.execute("INSERT INTO consent_records VALUES(?,?,NULL,?,1,?)", (cid, owner, pid, ts))
        c.execute(
            """INSERT INTO generation_jobs(
                id, owner, project_id, video_id, detection_id, state,
                assignments_json, settings_json, created_at, updated_at
            ) VALUES(?,?,?,?,?,'replacing_faces','[]','{}',?,?)""",
            (jid, owner, pid, vid, did, ts, ts),
        )
        c.execute("INSERT INTO generation_grants VALUES(?,?,?)", (jid, cid, ts))

    stale_guard = WorkerLeaseGuard(cfg, job_kind="generation", job_id=jid, worker_id="stale-w", ttl_seconds=60)
    assert stale_guard.acquire()
    # Valid right now:
    stale_guard.verify_before_publish(owner=owner, require_generation_grant=True)

    # Simulate workspace suspension mid-job -> publication blocked!
    with db(cfg, True) as c:
        WorkspaceRepository.suspend_workspace(c, owner, "Abuse review mid-job")
    with pytest.raises(PublicationBlockedError, match="suspended"):
        stale_guard.verify_before_publish(owner=owner, require_generation_grant=True)
    with db(cfg, True) as c:
        WorkspaceRepository.unsuspend_workspace(c, owner)

    # Simulate consent revocation mid-job -> ON DELETE SET NULL clears generation_grants -> blocked!
    with db(cfg, True) as c:
        c.execute("DELETE FROM consent_records WHERE id=?", (cid,))
    with pytest.raises(PublicationBlockedError, match="Consent grant revoked"):
        stale_guard.verify_before_publish(owner=owner, require_generation_grant=True)

    # Simulate session revocation mid-job -> blocked!
    revoke_session(cfg, owner, delete_data=False)
    with pytest.raises(PublicationBlockedError, match="revoked"):
        stale_guard.verify_before_publish(owner=owner, require_generation_grant=False)

    # Simulate crash / expired lease -> maintenance reclaims job and marks it failed
    past = (datetime.now(UTC) - timedelta(seconds=5)).isoformat()
    with db(cfg, True) as c:
        c.execute("UPDATE worker_leases SET expires_at=? WHERE job_id=?", (past, jid))
    with pytest.raises(LeaseLostError):
        stale_guard.verify_before_publish(owner=owner, require_generation_grant=False)

    reclaimed = reclaim_stale_leases(cfg)
    assert reclaimed["reclaimed_count"] == 1
    with db(cfg) as c:
        assert c.execute("SELECT state FROM generation_jobs WHERE id=?", (jid,)).fetchone()[0] == "failed"
    stale_guard.release()

    # Maintenance worker cycle runs cleanly
    maint = run_maintenance_cycle(cfg)
    assert maint["role"] == "maintenance"


def test_model_eligibility_triple_gate_requires_provenance_and_owner_auth(tmp_path, monkeypatch, synthetic_release):
    deployment, bindings = synthetic_release
    mdir = tmp_path / "models_triple"
    mdir.mkdir()
    blob = b"synthetic-cleared-weights"
    (mdir / "ok.onnx").write_bytes(blob)

    # Missing provenance_verified fails closed even with public_eligible=True
    (mdir / "manifest.json").write_text(
        json.dumps(
            {
                "models": {
                    "ok": {
                        "name": "Unprovenanced",
                        "role": "face_detection",
                        "filename": "ok.onnx",
                        "version": "1.0",
                        "license": "MIT",
                        "commercial_use": "permitted",
                        "public_service_rights": "permitted",
                        "provenance_verified": False,
                        "public_eligible": True,
                        "required_for_replacement": True,
                        "source_url": "https://example.org/ok.onnx",
                        "size_bytes": len(blob),
                        "sha256": hashlib.sha256(blob).hexdigest(),
                    }
                }
            }
        ),
        encoding="utf-8",
    )
    load_manifest.cache_clear()
    verify_model.cache_clear()
    try:
        assert public_release_eligibility(mdir)["eligible"] is False

        # Now mark provenance_verified=True, but omit owner release authorization -> still 503!
        raw = json.loads((mdir / "manifest.json").read_text(encoding="utf-8"))
        raw["models"]["ok"]["provenance_verified"] = True
        (mdir / "manifest.json").write_text(json.dumps(raw), encoding="utf-8")
        load_manifest.cache_clear()
        assert public_release_eligibility(mdir)["eligible"] is True

        no_owner_auth = Settings(
            storage=tmp_path / "no_auth",
            deployment_profile="public",
            strict_sessions=True,
            origins=["https://app.example.com"],
            allowed_hosts=["api.example.com"],
            public_ai_enabled=True,
            public_release_authorization=None,
        )
        with pytest.raises(HTTPException) as exc:
            require_ai_enabled(no_owner_auth, models_dir=mdir)
        assert exc.value.status_code == 503

        # Bare non-empty string must STILL fail closed (prevents accidental activation)!
        bare_str_auth = Settings(
            storage=tmp_path / "bare_auth",
            deployment_profile="public",
            strict_sessions=True,
            origins=["https://app.example.com"],
            allowed_hosts=["api.example.com"],
            public_ai_enabled=True,
            public_release_authorization="OWNER-APPROVED-2026-12-19",
        )
        with pytest.raises(HTTPException) as exc_bare:
            require_ai_enabled(bare_str_auth, models_dir=mdir)
        assert exc_bare.value.status_code == 503

        # Valid signed, expirable, gate-bound owner release authorization matches manifest & model SHA-256
        m_bytes = (mdir / "manifest.json").read_bytes()
        m_sha = hashlib.sha256(m_bytes).hexdigest()
        auth_rec = {
            "approved_by": "Project Owner",
            "approved_at": datetime.now(UTC).isoformat(),
            "expires_at": (datetime.now(UTC) + timedelta(days=30)).isoformat(),
            "release_version": VERSION,
            **bindings,
            "gates_cleared": list(MANDATORY_RELEASE_GATES),
            "manifest_sha256": m_sha,
            "cleared_models": {"ok": hashlib.sha256(blob).hexdigest()},
        }
        seed = b"morphix-test-ed25519-seed-000002"
        pubkey = ed25519_public_key(seed)
        canonical = canonical_authorization_payload(auth_rec, manifest_sha256=m_sha, keys=("ok",))
        auth_rec["signature"] = ed25519_sign(seed, canonical).hex()
        monkeypatch.setenv("MORPHIX_RELEASE_AUTHORIZATION_PUBKEY", pubkey.hex())
        valid_auth = json.dumps(auth_rec)
        with_owner_auth = Settings(
            storage=tmp_path / "with_auth",
            deployment_profile="public",
            strict_sessions=True,
            origins=["https://app.example.com"],
            allowed_hosts=["api.example.com"],
            public_ai_enabled=True,
            **deployment,
            public_release_authorization=valid_auth,
        )
        require_ai_enabled(with_owner_auth, models_dir=mdir)
        for change in ({"authorization_scope": "other"}, {"deployment_config_id": "other"},
                       {"deployment_approved": False}, {"production_config_verified": False}):
            with pytest.raises(HTTPException) as rejected:
                require_ai_enabled(with_owner_auth.model_copy(update=change), models_dir=mdir)
            assert rejected.value.status_code == 503
    finally:
        load_manifest.cache_clear()
        verify_model.cache_clear()
