"""Regression checks for the authoritative registry and local/public boundaries."""

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.release_gates import (
    ReleaseGateValidationError,
    load_release_gate_registry,
    summarize_release_gates,
)
from app.services import abuse_service


def passed_registry():
    registry = load_release_gate_registry()
    for gate in registry["gates"]:
        gate["status"] = "PASSED"
        if gate["gate_number"] == 11:
            gate["independent_assessor_verified"] = True
    return registry


@pytest.mark.parametrize(
    "field, value",
    [
        ("id", "G02_UNKNOWN"),
        ("gate_number", 2.5),
        ("verification_evidence", " "),
    ],
)
def test_invalid_prerequisite_cannot_disappear(field, value):
    registry = passed_registry()
    for gate in registry["gates"]:
        if gate["gate_number"] in (2, 14):
            gate["status"] = "BLOCKED"
        if gate["gate_number"] == 2:
            gate[field] = value
    with pytest.raises(ReleaseGateValidationError):
        summarize_release_gates(registry)


@pytest.mark.parametrize("number", [9, 10, 11])
def test_verification_requires_json_true(number):
    registry = passed_registry()
    gate = next(g for g in registry["gates"] if g["gate_number"] == number)
    key = next(k for k in gate if k.endswith("_verified"))
    gate[key] = "false"
    with pytest.raises(ReleaseGateValidationError):
        summarize_release_gates(registry)


@pytest.mark.parametrize("number", range(1, 14))
def test_every_open_prerequisite_blocks_owner_authorization(number):
    registry = passed_registry()
    for gate in registry["gates"]:
        if gate["gate_number"] in (number, 14):
            gate["status"] = "BLOCKED"
    summary = summarize_release_gates(
        registry,
        owner_authorized=True,
        deployment_approved=True,
        production_config_verified=True,
    )
    assert not summary["ready_for_owner_authorization"]
    assert not summary["public_release_permitted"]
    assert summary["lifecycle_state"] in {"ENGINEERING_IN_PROGRESS", "EXTERNAL_GATES_PENDING"}


def test_authorization_does_not_approve_deployment():
    registry = passed_registry()
    assert not summarize_release_gates(registry, owner_authorized=True)[
        "public_release_permitted"
    ]
    assert summarize_release_gates(
        registry,
        owner_authorized=True,
        deployment_approved=True,
        production_config_verified=True,
    )["public_release_permitted"]


def test_local_health_reports_effective_switch(tmp_path):
    with TestClient(
        create_app(Settings(storage=tmp_path, public_ai_enabled=False)),
        base_url="http://127.0.0.1:8000",
        client=("127.0.0.1", 50000),
    ) as client:
        assert client.get("/api/v1/health").json()["public_ai_enabled"] is False


def test_public_processing_checks_registry_even_with_eligible_models(tmp_path, monkeypatch):
    registry = passed_registry()
    for gate in registry["gates"]:
        if gate["gate_number"] in (2, 14):
            gate["status"] = "BLOCKED"
    monkeypatch.setattr(abuse_service, "load_release_gate_registry", lambda: registry)
    cfg = Settings(
        storage=tmp_path,
        deployment_profile="public",
        strict_sessions=True,
        origins=["https://example.test"],
        public_ai_enabled=True,
        deployment_config_id="synthetic",
        authorization_scope="synthetic",
        deployment_approved=True,
        production_config_verified=True,
    )
    monkeypatch.setattr(
        abuse_service,
        "verify_release_authorization",
        lambda *a, **kw: {"authorized": True, "signature_scheme": "ed25519"},
    )
    monkeypatch.setattr(
        abuse_service, "public_release_eligibility", lambda: {"eligible": True}
    )
    with pytest.raises(HTTPException) as exc:
        abuse_service.require_ai_enabled(cfg)
    assert exc.value.status_code == 503


def test_unavailable_registry_is_fail_closed(tmp_path, monkeypatch):
    def unavailable():
        raise FileNotFoundError

    monkeypatch.setattr(abuse_service, "load_release_gate_registry", unavailable)
    cfg = Settings(
        storage=tmp_path,
        deployment_profile="public",
        strict_sessions=True,
        origins=["https://example.test"],
        public_ai_enabled=True,
        deployment_config_id="synthetic",
        authorization_scope="synthetic",
    )
    with pytest.raises(HTTPException) as exc:
        abuse_service.require_ai_enabled(cfg)
    assert exc.value.status_code == 503
