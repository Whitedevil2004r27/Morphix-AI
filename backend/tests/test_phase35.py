"""Phase 3.5 regression, lifecycle, estimator, supply-chain, and security test suite."""

from __future__ import annotations

import copy
import re
from datetime import UTC, datetime, timedelta
from pathlib import Path

from fastapi.testclient import TestClient

from app.config import VERSION, Settings
from app.engine.estimator import estimate_processing_time
from app.engine.interfaces import ed25519_public_key, ed25519_sign
from app.engine.models import (
    MANDATORY_RELEASE_GATES,
    canonical_authorization_payload,
    load_manifest,
    verify_model,
    verify_release_authorization,
)
from app.main import create_app
from app.release_gates import (
    OWNER_AUTH_GATE_ID,
    build_prerequisite_evidence_snapshot,
    determine_release_lifecycle_state,
    load_release_gate_registry,
    summarize_release_gates,
)

ROOT = Path(__file__).resolve().parents[2]


def test_release_lifecycle_non_circular_states_and_evidence_snapshot():
    """Verify G01-G13 evidence snapshot breaks G14 circularity across all 6 lifecycle states."""
    reg = load_release_gate_registry()
    snap = build_prerequisite_evidence_snapshot(reg)
    assert snap["prerequisite_count"] == 13
    assert len(snap["evidence_snapshot_sha256"]) == 64

    # Mutating G14 text must NOT change the G01-G13 prerequisite evidence digest
    reg_g14_changed = copy.deepcopy(reg)
    for g in reg_g14_changed["gates"]:
        if g["id"] == OWNER_AUTH_GATE_ID:
            g["verification_evidence"] = "Updated G14 note without touching G01-G13"
    snap2 = build_prerequisite_evidence_snapshot(reg_g14_changed)
    assert snap2["evidence_snapshot_sha256"] == snap["evidence_snapshot_sha256"]

    # Mutating any G01-G13 evidence MUST change the canonical evidence digest
    reg_g01_changed = copy.deepcopy(reg)
    reg_g01_changed["gates"][0]["verification_evidence"] += " (modified)"
    assert (
        build_prerequisite_evidence_snapshot(reg_g01_changed)["evidence_snapshot_sha256"]
        != snap["evidence_snapshot_sha256"]
    )

    # Explicit suspension overrides everything
    assert (
        determine_release_lifecycle_state(reg, suspended_or_revoked=True)
        == "SUSPENDED_OR_REVOKED"
    )

    # Simulate G01-G13 all PASSED while G14 is still BLOCKED -> READY_FOR_OWNER_AUTHORIZATION
    all_prereqs = copy.deepcopy(reg)
    for g in all_prereqs["gates"]:
        if g["id"] != OWNER_AUTH_GATE_ID:
            g["status"] = "PASSED"
            if g["id"] == "G09_BACKUP_AND_RECOVERY":
                g["distributed_pg_s3_verified"] = True
            if g["id"] == "G10_CONTAINER_VULN_SCAN":
                g["container_scan_clean_verified"] = True
            if g["id"] == "G11_EXTERNAL_SECURITY_ASSESSMENT":
                g["independent_assessor_verified"] = True
        else:
            g["status"] = "BLOCKED"
    assert determine_release_lifecycle_state(all_prereqs) == "READY_FOR_OWNER_AUTHORIZATION"
    s_ready = summarize_release_gates(all_prereqs)
    assert s_ready["ready_for_owner_authorization"] is True
    assert s_ready["public_release_permitted"] is False

    # Passing G14 + valid owner_authorized -> AUTHORIZED_FOR_RELEASE (NOT yet RELEASED)
    all_14 = copy.deepcopy(all_prereqs)
    for g in all_14["gates"]:
        if g["id"] == OWNER_AUTH_GATE_ID:
            g["status"] = "PASSED"
    assert (
        determine_release_lifecycle_state(all_14, owner_authorized=True)
        == "AUTHORIZED_FOR_RELEASE"
    )
    # RELEASED requires separate deployment approval AND verified production config
    assert (
        determine_release_lifecycle_state(
            all_14,
            owner_authorized=True,
            deployment_approved=True,
            production_config_verified=False,
        )
        == "AUTHORIZED_FOR_RELEASE"
    )
    assert (
        determine_release_lifecycle_state(
            all_14,
            owner_authorized=True,
            deployment_approved=True,
            production_config_verified=True,
        )
        == "RELEASED"
    )


def test_release_authorization_binds_evidence_snapshot_config_and_scope(monkeypatch):
    """Verify Ed25519 owner authorization binds evidence_snapshot_sha256, deployment_config_id, and scope."""
    import hashlib

    specs = load_manifest()
    req_keys = tuple(k for k, s in specs.items() if s.required_for_replacement)
    manifest_sha = hashlib.sha256(
        (ROOT / "backend" / "models" / "manifest.json").read_bytes()
    ).hexdigest()
    snap_sha = build_prerequisite_evidence_snapshot(load_release_gate_registry())[
        "evidence_snapshot_sha256"
    ]

    seed = bytes.fromhex("33" * 32)
    pub = ed25519_public_key(seed).hex()
    monkeypatch.setenv("MORPHIX_RELEASE_AUTHORIZATION_PUBKEYS", f"k-p35:{pub}")
    monkeypatch.delenv("MORPHIX_RELEASE_AUTHORIZATION_REVOKED_KEY_IDS", raising=False)

    rec = {
        "approved_by": "project-owner",
        "approved_at": datetime.now(UTC).isoformat(),
        "expires_at": (datetime.now(UTC) + timedelta(days=14)).isoformat(),
        "release_version": VERSION,
        "key_id": "k-p35",
        "gates_cleared": list(MANDATORY_RELEASE_GATES),
        "manifest_sha256": manifest_sha,
        "cleared_models": {k: specs[k].sha256 for k in req_keys},
        "evidence_snapshot_sha256": snap_sha,
        "deployment_config_id": "prod-eu-west-1-v1",
        "authorization_scope": "public-beta-v1",
    }
    canonical = canonical_authorization_payload(rec, manifest_sha256=manifest_sha, keys=req_keys)
    rec["signature"] = ed25519_sign(seed, canonical).hex()

    import json

    raw = json.dumps(rec)
    ok = verify_release_authorization(
        raw,
        require_signature=True,
        require_gates=True,
        expected_evidence_snapshot_sha256=snap_sha,
        expected_deployment_config_id="prod-eu-west-1-v1",
        expected_scope="public-beta-v1",
    )
    assert ok["authorized"] is True
    assert ok["evidence_snapshot_sha256"] == snap_sha
    assert ok["deployment_config_id"] == "prod-eu-west-1-v1"
    assert ok["authorization_scope"] == "public-beta-v1"

    # Mismatched evidence snapshot, config ID, or scope must fail closed
    assert (
        verify_release_authorization(
            raw,
            require_signature=True,
            require_gates=True,
            expected_evidence_snapshot_sha256="0" * 64,
        )["authorized"]
        is False
    )
    assert (
        verify_release_authorization(
            raw,
            require_signature=True,
            require_gates=True,
            expected_deployment_config_id="wrong-cluster",
        )["authorized"]
        is False
    )
    assert (
        verify_release_authorization(
            raw,
            require_signature=True,
            require_gates=True,
            expected_scope="staging-only",
        )["authorized"]
        is False
    )


def test_hardware_calibrated_processing_time_estimator_and_endpoint(tmp_path):
    """Verify measured throughput estimator scales accurately and flags unverified workloads."""
    warm_480 = estimate_processing_time(
        duration_seconds=30.0,
        width=854,
        height=480,
        source_fps=24.0,
        selected_faces=1,
        quality_preset="balanced",
        device="dml",
        model_warm=True,
        queue_depth=0,
    )
    cold_high_multi = estimate_processing_time(
        duration_seconds=30.0,
        width=854,
        height=480,
        source_fps=24.0,
        selected_faces=3,
        quality_preset="high",
        device="dml",
        model_warm=False,
        queue_depth=2,
        export_reencode=True,
    )
    assert warm_480.verified_workload is True
    assert warm_480.warmup_seconds == 0.0
    assert warm_480.uncertainty_pct == 15
    assert cold_high_multi.verified_workload is False
    assert cold_high_multi.warmup_seconds > 0
    assert cold_high_multi.queue_wait_seconds > 0
    assert cold_high_multi.estimated_total_seconds > warm_480.estimated_total_seconds * 2

    # Unverified 4K / 60fps / 300s workload must flag high uncertainty explicitly
    extreme = estimate_processing_time(
        duration_seconds=300.0,
        width=3840,
        height=2160,
        source_fps=60.0,
        selected_faces=1,
        quality_preset="balanced",
        device="dml",
    )
    assert extreme.verified_workload is False
    assert extreme.uncertainty_pct == 50
    assert "uncertainty" in extreme.uncertainty_note.lower()

    # Live FastAPI endpoint check
    cfg = Settings(storage=tmp_path / "st")
    app = create_app(cfg)
    with TestClient(app, base_url="http://127.0.0.1:8000", client=("127.0.0.1", 50000)) as client:
        resp = client.get(
            "/api/v1/system/estimate",
            params={
                "duration_seconds": 30,
                "width": 1280,
                "height": 720,
                "source_fps": 24,
                "selected_faces": 1,
                "quality_preset": "balanced",
            },
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["total_frames"] == 720
        assert body["estimated_total_seconds"] > 0
        assert body["estimated_detection_seconds"] > 0
        assert body["estimated_generation_seconds"] > 0
        assert body["estimated_export_seconds"] > 0


def test_supply_chain_dockerfiles_pinned_and_no_embedded_secrets():
    """Verify every external FROM in deploy/Dockerfile.* uses an immutable @sha256 digest & no secrets exist."""
    deploy_dir = ROOT / "deploy"
    dockerfiles = sorted(deploy_dir.glob("Dockerfile.*"))
    assert len(dockerfiles) >= 5

    for df in dockerfiles:
        text = df.read_text(encoding="utf-8")
        for line in text.splitlines():
            s = line.strip()
            if s.upper().startswith("FROM "):
                base = s.split()[1]
                if base.lower() == "scratch":
                    continue
                assert "@sha256:" in base, f"Unpinned base image in {df.name}: {line}"

    # Verify zero hardcoded private keys or production passwords inside backend/app or deploy/
    secret_patterns = [
        re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----"),
        re.compile(r"MORPHIX_PG_(?:APP|MIGRATOR)_PASSWORD=[A-Za-z0-9]{12,}"),
        re.compile(r"MORPHIX_VALKEY_PASSWORD=[A-Za-z0-9]{12,}"),
    ]
    for folder in (ROOT / "backend" / "app", deploy_dir):
        for p in folder.rglob("*"):
            if not p.is_file() or p.suffix in (".pyc", ".onnx", ".task", ".png", ".webp"):
                continue
            content = p.read_text(encoding="utf-8", errors="ignore")
            for pat in secret_patterns:
                assert not pat.search(content), f"Potential secret leak in {p}"

    # Verify all 5 local models still pass SHA-256 integrity
    for key in load_manifest():
        verify_model(key)
