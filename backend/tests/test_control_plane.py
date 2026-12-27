"""Verification tests for the slim fail-closed control-plane ASGI app."""

import sys

from fastapi.testclient import TestClient

from app.config import Settings
from app.control_plane import create_control_plane_app

HEAVY_MODULES = ("numpy", "cv2", "av", "PIL", "mediapipe", "onnxruntime", "torch")


def _make_client(tmp_path, *, profile="public"):
    kwargs = {
        "storage": tmp_path / "storage",
        "deployment_profile": profile,
        "public_ai_enabled": False,
        "worker_mode": "external",
    }
    if profile == "public":
        kwargs.update(
            origins=["https://staging.example.org"],
            allowed_hosts=["testserver", "staging.example.org"],
            trusted_proxies=["172.28.0.10"],
            strict_sessions=True,
            session_cookie_enabled=True,
            session_cookie_secure=True,
            session_cookie_samesite="strict",
        )
    return TestClient(create_control_plane_app(Settings(**kwargs)))


def test_control_plane_has_no_heavy_imports():
    loaded_before = {m for m in HEAVY_MODULES if m in sys.modules}
    # Ensure importing interfaces, abuse_service, session_service, and media_service
    # does not trigger heavy CV/AI/media imports in the slim control plane.
    import app.control_plane  # noqa: F401
    import app.engine.interfaces  # noqa: F401
    import app.services.media_service  # noqa: F401
    import app.services.session_service  # noqa: F401

    newly_loaded = {m for m in HEAVY_MODULES if m in sys.modules} - loaded_before
    assert not newly_loaded, f"Heavy modules unexpectedly imported: {sorted(newly_loaded)}"


def test_control_plane_health_and_docs_hidden_in_public(tmp_path):
    with _make_client(tmp_path, profile="public") as client:
        res = client.get("/api/v1/health")
        assert res.status_code == 200
        body = res.json()
        assert body["status"] == "ok"
        assert body["mode"] == "control_plane"
        assert body["ai_available"] is False
        assert body["public_release_eligible"] is False
        assert res.headers["x-content-type-options"] == "nosniff"
        assert res.headers["x-frame-options"] == "DENY"
        assert "strict-transport-security" in res.headers
        assert client.get("/docs").status_code == 404
        assert client.get("/openapi.json").status_code == 404


def test_control_plane_ai_and_media_routes_fail_closed(tmp_path):
    with _make_client(tmp_path, profile="public") as client:
        for method, path in (
            ("POST", "/api/v1/media"),
            ("POST", "/api/v1/detections"),
            ("POST", "/api/v1/jobs"),
            ("POST", "/api/v1/exports"),
            ("GET", "/api/v1/system/capabilities"),
            ("GET", "/api/v1/jobs/00000000-0000-0000-0000-000000000000"),
        ):
            res = client.request(method, path)
            assert res.status_code == 503, f"{method} {path} returned {res.status_code}"


def test_control_plane_session_lifecycle_and_abuse_report(tmp_path):
    with _make_client(tmp_path, profile="public") as client:
        # Unauthenticated session read fails closed
        assert client.get("/api/v1/session").status_code == 401

        # Create anonymous session
        created = client.post("/api/v1/session")
        assert created.status_code == 201
        data = created.json()
        key = data["workspace_key"]
        csrf = data["csrf_token"]
        headers = {"X-Workspace-Key": key, "X-CSRF-Token": csrf}

        # Read session
        info = client.get("/api/v1/session", headers={"X-Workspace-Key": key})
        assert info.status_code == 200
        assert info.json()["workspace_id"] == data["workspace_id"]

        # Submit abuse report WITH workspace header -> owner should be recorded
        rep = client.post(
            "/api/v1/reports",
            json={
                "category": "impersonation",
                "resource_kind": "general",
                "summary": "Synthetic test abuse report for staging verification.",
            },
            headers={"X-Workspace-Key": key},
        )
        assert rep.status_code == 201

        # Revoke session
        rev = client.delete("/api/v1/session", headers=headers)
        assert rev.status_code == 200
        assert rev.json()["revoked"] is True

        # Revoked session cannot be reused
        assert client.get("/api/v1/session", headers={"X-Workspace-Key": key}).status_code == 401


def test_control_plane_session_revoke_with_data_deletion(tmp_path):
    loaded_before = {m for m in HEAVY_MODULES if m in sys.modules}
    with _make_client(tmp_path, profile="public") as client:
        created = client.post("/api/v1/session")
        assert created.status_code == 201
        data = created.json()
        key = data["workspace_key"]
        csrf = data["csrf_token"]
        headers = {"X-Workspace-Key": key, "X-CSRF-Token": csrf}

        # Missing confirm=DELETE must fail validation (422)
        bad_del = client.request(
            "DELETE",
            "/api/v1/session",
            headers=headers,
            json={"delete_data": True},
        )
        assert bad_del.status_code == 422

        # Confirmed deletion exercises media_service.sweep() without importing PyAV/Pillow
        ok_del = client.request(
            "DELETE",
            "/api/v1/session",
            headers=headers,
            json={"delete_data": True, "confirm": "DELETE"},
        )
        assert ok_del.status_code == 200
        body = ok_del.json()
        assert body["revoked"] is True
        assert body["data_deleted"] is True

        # Revoked session cannot be reused
        assert client.get("/api/v1/session", headers={"X-Workspace-Key": key}).status_code == 401

    newly_loaded = {m for m in HEAVY_MODULES if m in sys.modules} - loaded_before
    assert not newly_loaded, f"Session deletion imported heavy modules: {sorted(newly_loaded)}"


def test_control_plane_blocks_disallowed_origin(tmp_path):
    with _make_client(tmp_path, profile="public") as client:
        bad = client.get("/api/v1/health", headers={"Origin": "https://evil.example.com"})
        assert bad.status_code == 403
