"""Synthetic deployment context used exclusively by public authorization tests."""

import pytest

from app.release_gates import build_prerequisite_evidence_snapshot, load_release_gate_registry


@pytest.fixture
def synthetic_release(monkeypatch):
    registry = load_release_gate_registry()
    for gate in registry["gates"]:
        gate["status"] = "PASSED"
        if gate["gate_number"] == 11:
            gate["independent_assessor_verified"] = True
    monkeypatch.setattr(
        "app.services.abuse_service.load_release_gate_registry", lambda: registry
    )
    target = {"deployment_config_id": "fixture", "authorization_scope": "test-only"}
    return (
        {**target, "deployment_approved": True, "production_config_verified": True},
        {
            **target,
            "key_id": "default",
            "evidence_snapshot_sha256": build_prerequisite_evidence_snapshot(registry)[
                "evidence_snapshot_sha256"
            ],
        },
    )
