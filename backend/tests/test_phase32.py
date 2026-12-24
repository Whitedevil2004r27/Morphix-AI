"""Phase 3.2 regression tests: crash-consistent publication recovery, signed/expirable
release authorization, real external worker generation & export execution, trusted-proxy CIDR
handling, and SQLite/PostgreSQL runtime parity guards.
"""

from __future__ import annotations

import hashlib
import hmac
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from uuid import UUID, uuid4

from fastapi.testclient import TestClient

from app.config import Settings
from app.database import db, initialize, now
from app.db_adapter import CompatRow
from app.engine.models import load_manifest, verify_release_authorization
from app.main import create_app
from app.repositories import JobRepository, WorkspaceRepository
from app.services.abuse_service import client_ip
from app.services.session_service import hash_workspace_key
from app.services.worker_runtime import WorkerLeaseGuard, reconcile_staged_publications
from app.worker import process_one_queued_job

API = "/api/v1"
ROOT = Path(__file__).resolve().parents[2]
SAMPLE = ROOT / "public" / "original.mp4"
PORTRAIT = ROOT / "public" / "result.webp"


def test_crash_consistent_publication_recovery_all_failure_points(tmp_path):
    cfg = Settings(storage=tmp_path)
    initialize(cfg)
    owner = hash_workspace_key("k" * 64)
    ts = now()
    exp = (datetime.now(UTC) + timedelta(hours=24)).isoformat()
    with db(cfg, True) as c:
        WorkspaceRepository.create_session(c, owner, ts, exp, "csrf-token-1")

    out_dir = cfg.storage / "outputs"
    out_dir.mkdir(exist_ok=True)

    # Case 1: Crash AFTER rename before DB commit (authorized, exact SHA-256) -> finalized idempotently
    j1 = str(uuid4())
    payload1 = b"valid-finalized-mp4-bytes" * 64
    sha1 = hashlib.sha256(payload1).hexdigest()
    (out_dir / f"{j1}.mp4").write_bytes(payload1)
    (out_dir / f"{j1}.part.mp4").write_bytes(b"leftover")
    with db(cfg, True) as c:
        f1 = JobRepository.acquire_fenced_lease(c, job_kind="export", job_id=j1, worker_id="dead-1", ttl_seconds=1)
        c.execute("UPDATE worker_leases SET expires_at=? WHERE job_id=?", ("2020-01-01T00:00:00+00:00", j1))
        JobRepository.record_publication_stage(
            c, job_kind="export", job_id=j1, owner=owner, fence_token=f1,
            storage_key=f"outputs/{j1}.mp4", sha256=sha1, state="staged",
        )

    # Case 2: Crash BEFORE rename (only .part.mp4 exists) -> aborted & temp cleaned
    j2 = str(uuid4())
    (out_dir / f"{j2}.part.mp4").write_bytes(b"incomplete-part")
    with db(cfg, True) as c:
        f2 = JobRepository.acquire_fenced_lease(c, job_kind="export", job_id=j2, worker_id="dead-2", ttl_seconds=1)
        c.execute("UPDATE worker_leases SET expires_at=? WHERE job_id=?", ("2020-01-01T00:00:00+00:00", j2))
        JobRepository.record_publication_stage(
            c, job_kind="export", job_id=j2, owner=owner, fence_token=f2,
            storage_key=f"outputs/{j2}.mp4", sha256="deadbeef", state="staged",
        )

    # Case 3: Active worker holding valid unexpired lease -> MUST NOT be aborted or finalized prematurely
    j3 = str(uuid4())
    (out_dir / f"{j3}.part.mp4").write_bytes(b"still-writing")
    with WorkerLeaseGuard(cfg, job_kind="export", job_id=j3, worker_id="live-3", ttl_seconds=120) as g3:
        with db(cfg, True) as c:
            JobRepository.record_publication_stage(
                c, job_kind="export", job_id=j3, owner=owner, fence_token=g3.fence_token,
                storage_key=f"outputs/{j3}.mp4", sha256="pending", state="staged",
            )
        rec = reconcile_staged_publications(cfg)
        assert rec["finalized_count"] == 1
        assert rec["aborted_count"] == 1
        # Idempotency: second run finds nothing to change
        rec2 = reconcile_staged_publications(cfg)
        assert rec2["finalized_count"] == 0
        assert rec2["aborted_count"] == 0
        with db(cfg) as c:
            assert JobRepository.get_publication_record(c, job_kind="export", job_id=j1)["state"] == "published"
            assert JobRepository.get_publication_record(c, job_kind="export", job_id=j2)["state"] == "aborted"
            assert JobRepository.get_publication_record(c, job_kind="export", job_id=j3)["state"] == "staged"
        assert (out_dir / f"{j1}.mp4").is_file()
        assert not (out_dir / f"{j1}.part.mp4").exists()
        assert not (out_dir / f"{j2}.part.mp4").exists()
        assert (out_dir / f"{j3}.part.mp4").is_file()

    # Case 4: Crash AFTER rename, but workspace suspended before recovery -> final output deleted & aborted
    j4 = str(uuid4())
    payload4 = b"revoked-owner-output" * 32
    sha4 = hashlib.sha256(payload4).hexdigest()
    (out_dir / f"{j4}.mp4").write_bytes(payload4)
    with db(cfg, True) as c:
        f4 = JobRepository.acquire_fenced_lease(c, job_kind="export", job_id=j4, worker_id="dead-4", ttl_seconds=1)
        c.execute("UPDATE worker_leases SET expires_at=? WHERE job_id=?", ("2020-01-01T00:00:00+00:00", j4))
        JobRepository.record_publication_stage(
            c, job_kind="export", job_id=j4, owner=owner, fence_token=f4,
            storage_key=f"outputs/{j4}.mp4", sha256=sha4, state="staged",
        )
        WorkspaceRepository.suspend_workspace(c, owner, "P0 abuse takedown")
    rec4 = reconcile_staged_publications(cfg)
    assert rec4["aborted_count"] >= 1
    assert not (out_dir / f"{j4}.mp4").exists()
    with db(cfg) as c:
        assert JobRepository.get_publication_record(c, job_kind="export", job_id=j4)["state"] == "aborted"


def test_release_authorization_expiry_revocation_and_hmac_signature(tmp_path, monkeypatch):
    models_dir = Path(__file__).resolve().parents[1] / "models"
    manifest_sha = hashlib.sha256((models_dir / "manifest.json").read_bytes()).hexdigest()
    specs = load_manifest(models_dir)
    cleared = {k: s.sha256 for k, s in specs.items() if s.required_for_replacement}

    base = {
        "approved_by": "project-owner",
        "approved_at": datetime.now(UTC).isoformat(),
        "expires_at": (datetime.now(UTC) + timedelta(days=30)).isoformat(),
        "manifest_sha256": manifest_sha,
        "cleared_models": cleared,
    }

    # 1. Revoked record fails closed
    revoked = verify_release_authorization(json.dumps({**base, "revoked": True}), models_dir)
    assert revoked["authorized"] is False
    assert "revoked" in revoked["reason"].lower()

    # 2. Expired record fails closed
    expired_payload = {**base, "expires_at": "2020-01-01T00:00:00+00:00"}
    expired = verify_release_authorization(json.dumps(expired_payload), models_dir)
    assert expired["authorized"] is False
    assert "expired" in expired["reason"].lower()

    # 3. HMAC signing enforced when MORPHIX_RELEASE_AUTHORIZATION_KEY is configured
    secret = "test-owner-hmac-signing-key-32bytes"
    monkeypatch.setenv("MORPHIX_RELEASE_AUTHORIZATION_KEY", secret)
    unsigned = verify_release_authorization(json.dumps(base), models_dir)
    assert unsigned["authorized"] is False
    assert "hmac" in unsigned["reason"].lower()

    canonical = json.dumps(
        {
            "approved_by": base["approved_by"],
            "approved_at": base["approved_at"],
            "expires_at": base["expires_at"],
            "manifest_sha256": manifest_sha,
            "cleared_models": {k: cleared[k].lower() for k in sorted(cleared)},
        },
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    sig = hmac.new(secret.encode("utf-8"), canonical, hashlib.sha256).hexdigest()

    signed_ok = verify_release_authorization(json.dumps({**base, "signature": sig}), models_dir)
    assert signed_ok["authorized"] is True
    assert signed_ok["signed"] is True

    tampered = verify_release_authorization(
        json.dumps({**base, "approved_by": "attacker", "signature": sig}), models_dir
    )
    assert tampered["authorized"] is False


def test_external_worker_executes_real_generation_and_export_jobs(tmp_path):
    cfg = Settings(storage=tmp_path, device="cpu")
    with TestClient(
        create_app(cfg),
        base_url="http://127.0.0.1:8000",
        client=("127.0.0.1", 53600),
    ) as c:
        s = c.post(API + "/session").json()
        key = s["workspace_key"]
        owner = hash_workspace_key(key)
        h = {"X-Workspace-Key": key}
        vid = c.post(
            API + "/media?kind=video",
            headers={**h, "X-Consent": "true"},
            files={"file": ("sample.mp4", SAMPLE.read_bytes(), "video/mp4")},
        ).json()["id"]
        ref = c.post(
            API + "/media?kind=reference",
            headers={**h, "X-Consent": "true"},
            files={"file": ("ref.webp", PORTRAIT.read_bytes(), "image/webp")},
        ).json()["id"]
        val = c.post(
            API + "/detections/reference",
            headers=h,
            json={"media_id": ref, "consent": True, "face_index": 0},
        )
        assert val.status_code == 200 and val.json()["valid"]

        # Queue detection job & run via external worker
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
                (did, "queued", json.dumps({"start": 0, "end": 1.0, "min_face": 16, "max_dim": 480, "device": "cpu", "score_threshold": 0.62})),
            )
        det_res = process_one_queued_job(cfg, "detection", worker_id="ext-det-32")
        assert det_res is not None and det_res["fence_token"] == 1
        tracks = c.get(API + f"/detections/{did}", headers=h).json()["tracks"]
        assert len(tracks) >= 1
        tid = tracks[0]["track_id"]

        # Create consented project bound to detected track + validated portrait
        proj_resp = c.post(
            API + "/projects",
            headers=h,
            json={
                "name": "External Worker Gen Test",
                "consent": True,
                "video_id": vid,
                "start": 0,
                "end": 0.5,
                "assignments": [
                    {"track_id": tid, "reference_id": ref, "detection_id": did, "face_index": 0}
                ],
            },
        )
        assert proj_resp.status_code == 201, proj_resp.text
        proj = proj_resp.json()
        pid = proj["id"]

        # Insert queued generation job + grant + input snapshot and execute via external worker
        jid = str(uuid4())
        ts2 = now()
        with db(cfg, True) as conn:
            grant_id = conn.execute(
                "SELECT id FROM consent_records WHERE owner=? AND project_id=? AND accepted=TRUE ORDER BY created_at DESC LIMIT 1",
                (owner, pid),
            ).fetchone()[0]
            conn.execute(
                """INSERT INTO generation_jobs(
                    id, owner, project_id, video_id, detection_id, state,
                    assignments_json, settings_json, start_sec, end_sec, preserve_audio,
                    requested_device, frames_done, created_at, updated_at
                ) VALUES(?,?,?,?,?,'queued',?,?,?,?,?,?,0,?,?)""",
                (
                    jid, owner, pid, vid, did,
                    json.dumps(proj["assignments"]),
                    json.dumps(proj["settings"]),
                    0.0, 0.5, True, "cpu", ts2, ts2,
                ),
            )
            conn.execute(
                "INSERT INTO generation_inputs(job_id, settings) VALUES(?,?)",
                (jid, json.dumps(proj["settings"])),
            )
            conn.execute(
                "INSERT INTO generation_grants(job_id, grant_id, attested_at) VALUES(?,?,?)",
                (jid, grant_id, ts2),
            )
            conn.execute(
                "INSERT INTO generation_events(job_id, state, frames_done, frames_total, message, created_at) VALUES(?,?,?,?,?,?)",
                (jid, "queued", 0, None, "Queued for external worker", ts2),
            )

        gen_res = process_one_queued_job(cfg, "generation", worker_id="ext-gen-32")
        assert gen_res is not None and gen_res["job_id"] == jid and gen_res["fence_token"] == 1
        job_state = c.get(API + f"/jobs/{jid}", headers=h).json()
        assert job_state["state"] == "completed"
        assert job_state["replaced_frames"] > 0

        # Insert queued export job and execute via external worker
        from app.engine.export import description

        master_path = cfg.storage / "outputs" / f"{jid}.mp4"
        assert master_path.is_file()
        exp_opts = {
            "resolution": "480p",
            "quality": "Standard",
            "preserve_audio": True,
            "ai_generated_label": True,
        }
        exp_meta = description(master_path, exp_opts)
        eid = str(uuid4())
        ts3 = now()
        exp_until = (datetime.now(UTC) + timedelta(hours=24)).isoformat()
        with db(cfg, True) as conn:
            conn.execute(
                """INSERT INTO exports(
                    id, owner, job_id, project_name, options, details, state,
                    created_at, updated_at, expires_at
                ) VALUES(?,?,?,?,?,?,'queued',?,?,?)""",
                (eid, owner, jid, proj["name"], json.dumps(exp_opts, sort_keys=True), json.dumps(exp_meta), ts3, ts3, exp_until),
            )
            conn.execute("INSERT INTO export_grants VALUES(?,?)", (eid, ts3))
            conn.execute(
                "INSERT INTO export_events(export_id, state, frames_done, created_at) VALUES(?,?,?,?)",
                (eid, "queued", 0, ts3),
            )

        exp_res = process_one_queued_job(cfg, "export", worker_id="ext-exp-32")
        assert exp_res is not None and exp_res["job_id"] == eid and exp_res["fence_token"] == 1
        dl = c.get(API + f"/exports/{eid}/download", headers=h)
        assert dl.status_code == 200 and len(dl.content) > 1000


def test_trusted_proxy_cidr_and_spoofing_protection(tmp_path):
    cfg = Settings(storage=tmp_path, trusted_proxies=["127.0.0.1", "172.16.0.0/12"])
    req_docker = SimpleNamespace(
        client=SimpleNamespace(host="172.18.0.4"),
        headers={"x-forwarded-for": "203.0.113.42, 172.18.0.1"},
    )
    assert client_ip(req_docker, cfg) == "203.0.113.42"

    req_untrusted = SimpleNamespace(
        client=SimpleNamespace(host="198.51.100.9"),
        headers={"x-forwarded-for": "127.0.0.1"},
    )
    assert client_ip(req_untrusted, cfg) == "198.51.100.9"


def test_postgres_compat_row_and_boolean_sql_parity():
    uid_val = uuid4()
    dt_val = datetime(2026, 12, 21, 15, 0, 0, tzinfo=UTC)
    row = CompatRow(
        ("id", "created_at", "settings", "accepted"),
        (uid_val, dt_val, {"a": 1}, True),
    )
    assert isinstance(uid_val, UUID)
    assert row["id"] == str(uid_val)
    assert row[0] == str(uid_val)
    assert row["created_at"] == dt_val.isoformat()
    assert json.loads(row["settings"]) == {"a": 1}
    assert dict(row)["accepted"] is True

    app_dir = Path(__file__).resolve().parents[1] / "app"
    for p in app_dir.rglob("*.py"):
        text = p.read_text(encoding="utf-8")
        assert "strftime(" not in text, f"SQLite strftime() found in {p}"
        assert "accepted=1" not in text, f"SQLite accepted=1 found in {p}"
        assert "cancel=1" not in text, f"SQLite cancel=1 found in {p}"
