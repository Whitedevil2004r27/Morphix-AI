"""Phase 2.7 Extended security, anonymous session, quota, migration, and concurrency tests."""

import io
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

import av
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app.admin import main as admin_main
from app.config import Settings
from app.database import CURRENT_SCHEMA_VERSION, check_integrity, db, initialize
from app.main import create_app
from app.services.session_service import hash_workspace_key, purge_expired_workspaces

API = "/api/v1"


def _png():
    out = io.BytesIO()
    Image.new("RGB", (64, 64), (80, 120, 160)).save(out, format="PNG")
    return out.getvalue()


def _mp4(frames=24, fps=24):
    out = io.BytesIO()
    with av.open(out, "w", format="mp4") as container:
        stream = container.add_stream("mpeg4", rate=fps)
        stream.width = 64
        stream.height = 48
        stream.pix_fmt = "yuv420p"
        for i in range(frames):
            frame = av.VideoFrame.from_image(Image.new("RGB", (64, 48), (i % 255, 40, 80)))
            for pkt in stream.encode(frame):
                container.mux(pkt)
        for pkt in stream.encode():
            container.mux(pkt)
    return out.getvalue()


def _client(cfg, headers=None):
    return TestClient(
        create_app(cfg),
        base_url="http://127.0.0.1:8000",
        client=("127.0.0.1", 53111),
        headers=headers or {},
    )


def test_anonymous_session_lifecycle_and_strict_mode(tmp_path):
    cfg = Settings(storage=tmp_path, strict_sessions=True, session_ttl_hours=2)
    with _client(cfg) as c:
        # Unissued key rejected in strict mode
        unissued = "c" * 64
        r = c.get(API + "/projects", headers={"X-Workspace-Key": unissued})
        assert r.status_code == 401

        # Issue anonymous session (no login/registration)
        s = c.post(API + "/session")
        assert s.status_code == 201
        data = s.json()
        key = data["workspace_key"]
        assert len(key) == 64
        assert data["workspace_id"] == hash_workspace_key(key)
        assert data["csrf_token"]
        assert data["ttl_hours"] == 2

        h = {"X-Workspace-Key": key}
        assert c.get(API + "/session", headers=h).status_code == 200
        assert "workspace_key" not in c.get(API + "/session", headers=h).json()
        assert c.get(API + "/projects", headers=h).status_code == 200

        # Upload media + create project under anonymous session
        up = c.post(
            API + "/media?kind=reference",
            headers={**h, "X-Consent": "true"},
            files={"file": ("ref.png", _png(), "image/png")},
        )
        assert up.status_code == 201
        mid = up.json()["id"]
        proj = c.post(API + "/projects", headers=h, json={"name": "Anon Proj"})
        assert proj.status_code == 201
        pid = proj.json()["id"]

        # Second anonymous session cannot read/modify/delete resources of first
        s2 = c.post(API + "/session").json()
        h2 = {"X-Workspace-Key": s2["workspace_key"]}
        assert c.get(f"{API}/media/{mid}", headers=h2).status_code == 404
        assert c.get(f"{API}/media/{mid}?content=true", headers=h2).status_code == 404
        assert c.delete(f"{API}/media/{mid}", headers=h2).status_code == 404
        assert c.get(f"{API}/projects/{pid}", headers=h2).status_code == 404
        assert c.patch(f"{API}/projects/{pid}", headers=h2, json={"name": "Hijack"}).status_code == 404
        assert c.delete(f"{API}/projects/{pid}", headers=h2).status_code == 404

        # Revocation with data deletion requires explicit confirm="DELETE"
        bad = c.request("DELETE", API + "/session", headers=h, json={"delete_data": True})
        assert bad.status_code == 422
        ok = c.request(
            "DELETE",
            API + "/session",
            headers=h,
            json={"delete_data": True, "confirm": "DELETE"},
        )
        assert ok.status_code == 200
        assert ok.json()["revoked"] is True and ok.json()["data_deleted"] is True

        # Revoked session cannot access anything afterwards
        assert c.get(API + "/session", headers=h).status_code == 401
        assert c.get(API + "/projects", headers=h).status_code == 401
        with db(cfg) as conn:
            assert conn.execute("SELECT COUNT(*) FROM projects WHERE id=?", (pid,)).fetchone()[0] == 0
            assert conn.execute("SELECT COUNT(*) FROM media WHERE id=?", (mid,)).fetchone()[0] == 0


def test_session_expiration_and_purge(tmp_path):
    cfg = Settings(storage=tmp_path, strict_sessions=True)
    with _client(cfg) as c:
        key = c.post(API + "/session").json()["workspace_key"]
        owner = hash_workspace_key(key)
        h = {"X-Workspace-Key": key}
        assert c.post(API + "/projects", headers=h, json={"name": "Expiring"}).status_code == 201
        past = (datetime.now(UTC) - timedelta(minutes=5)).isoformat()
        with db(cfg, True) as conn:
            conn.execute("UPDATE workspaces SET expires_at=? WHERE owner=?", (past, owner))
        assert c.get(API + "/projects", headers=h).status_code == 401
        assert purge_expired_workspaces(cfg) == 1
        with db(cfg) as conn:
            assert conn.execute("SELECT COUNT(*) FROM projects WHERE owner=?", (owner,)).fetchone()[0] == 0


def test_cookie_session_and_csrf_protection(tmp_path):
    cfg = Settings(
        storage=tmp_path,
        strict_sessions=True,
        session_cookie_enabled=True,
        session_cookie_secure=False,
    )
    with _client(cfg) as c:
        res = c.post(API + "/session")
        assert res.status_code == 201
        csrf = res.json()["csrf_token"]
        assert cfg.session_cookie_name in res.cookies
        # GET works via HttpOnly cookie without X-Workspace-Key
        assert c.get(API + "/projects").status_code == 200
        # POST via cookie without CSRF token is rejected with 403
        assert c.post(API + "/projects", json={"name": "No CSRF"}).status_code == 403
        assert (
            c.post(
                API + "/projects",
                headers={"X-CSRF-Token": "wrong"},
                json={"name": "Bad CSRF"},
            ).status_code
            == 403
        )
        # POST via cookie WITH valid CSRF token succeeds
        ok = c.post(
            API + "/projects",
            headers={"X-CSRF-Token": csrf},
            json={"name": "With CSRF"},
        )
        assert ok.status_code == 201


def test_rate_limiting_and_retry_after(tmp_path):
    cfg = Settings(storage=tmp_path, rate_limit_requests_per_min=5)
    with _client(cfg) as c:
        statuses = [c.get(API + "/health").status_code for _ in range(6)]
        assert statuses[:5] == [200] * 5
        assert statuses[5] == 429
        r = c.get(API + "/health")
        assert r.status_code == 429
        assert int(r.headers["Retry-After"]) >= 1


def test_workspace_quotas_and_duration_limit(tmp_path):
    cfg = Settings(
        storage=tmp_path,
        workspace_max_projects=2,
        workspace_max_media=2,
        workspace_storage_quota_bytes=5000,
        max_video_duration_seconds=1,
    )
    with _client(cfg, headers={"X-Workspace-Key": "d" * 64}) as c:
        # Project quota
        assert c.post(API + "/projects", json={"name": "P1"}).status_code == 201
        assert c.post(API + "/projects", json={"name": "P2"}).status_code == 201
        assert c.post(API + "/projects", json={"name": "P3"}).status_code == 429

        # Media count + storage quota
        img = _png()
        assert (
            c.post(
                API + "/media?kind=reference",
                headers={"X-Consent": "true"},
                files={"file": ("a.png", img, "image/png")},
            ).status_code
            == 201
        )
        assert (
            c.post(
                API + "/media?kind=reference",
                headers={"X-Consent": "true"},
                files={"file": ("b.png", img, "image/png")},
            ).status_code
            == 201
        )
        assert (
            c.post(
                API + "/media?kind=reference",
                headers={"X-Consent": "true"},
                files={"file": ("c.png", img, "image/png")},
            ).status_code
            == 429
        )

    # Video duration cap (2-second clip vs 1-second cap)
    cfg2 = Settings(storage=tmp_path / "dur", max_video_duration_seconds=1)
    with _client(cfg2, headers={"X-Workspace-Key": "e" * 64}) as c:
        r = c.post(
            API + "/media?kind=video",
            headers={"X-Consent": "true"},
            files={"file": ("long.mp4", _mp4(frames=48, fps=24), "video/mp4")},
        )
        assert r.status_code == 415


def test_security_headers_sqli_xss_and_public_profile(tmp_path):
    cfg = Settings(storage=tmp_path)
    with _client(cfg, headers={"X-Workspace-Key": "f" * 64}) as c:
        r = c.get(API + "/health")
        assert r.headers["X-Content-Type-Options"] == "nosniff"
        assert r.headers["X-Frame-Options"] == "DENY"
        assert r.headers["Referrer-Policy"] == "no-referrer"
        assert "camera=()" in r.headers["Permissions-Policy"]
        assert "default-src 'none'" in r.headers["Content-Security-Policy"]

        # SQL injection payloads in project name are stored literally via parameterized queries
        sqli = "'; DROP TABLE projects; --"
        created = c.post(API + "/projects", json={"name": sqli})
        assert created.status_code == 201
        assert created.json()["name"] == sqli
        assert len(c.get(API + "/projects").json()) == 1

        # XSS payload returned as JSON with nosniff and strict CSP
        xss = "<script>alert(1)</script>"
        x = c.post(API + "/projects", json={"name": xss})
        assert x.status_code == 201
        assert x.headers["content-type"].startswith("application/json")

    # Public deployment profile enforces HTTPS origins, HSTS, allowed_hosts, and AI licensing gate
    with pytest.raises(ValueError):
        Settings(
            storage=tmp_path / "bad_pub",
            deployment_profile="public",
            origins=["http://example.com"],
            allowed_hosts=["api.example.com"],
        )
    with pytest.raises(ValueError):
        Settings(
            storage=tmp_path / "bad_cookie",
            deployment_profile="public",
            origins=["https://app.example.com"],
            allowed_hosts=["api.example.com"],
            session_cookie_enabled=True,
            session_cookie_secure=False,
        )
    pub_cfg = Settings(
        storage=tmp_path / "pub",
        deployment_profile="public",
        strict_sessions=True,
        origins=["https://app.example.com"],
        allowed_hosts=["api.example.com"],
        public_ai_enabled=False,
    )
    with TestClient(
        create_app(pub_cfg),
        base_url="https://api.example.com",
        client=("198.51.100.10", 44444),
        headers={"Origin": "https://app.example.com"},
    ) as c:
        h = c.get(API + "/health")
        assert h.status_code == 200
        assert "Strict-Transport-Security" in h.headers
        assert h.json()["ai_available"] is False
        # Wrong host rejected
        bad_host = c.get(API + "/health", headers={"Host": "evil.example.net"})
        assert bad_host.status_code == 403
        # Issue a strict anonymous session, then verify AI detection route is gated
        s_key = c.post(API + "/session").json()["workspace_key"]
        det = c.post(
            API + "/detections",
            headers={"X-Workspace-Key": s_key},
            json={"video_id": "00000000-0000-4000-8000-000000000001", "consent": True},
        )
        assert det.status_code == 503


def test_abuse_reporting_and_operator_cli(tmp_path, monkeypatch):
    cfg = Settings(storage=tmp_path)
    with _client(cfg) as c:
        r = c.post(
            API + "/reports",
            json={
                "category": "impersonation",
                "resource_kind": "general",
                "summary": "Synthetic test report verifying abuse triage pipeline.",
            },
        )
        assert r.status_code == 201
        assert r.json()["status"] == "open"
    monkeypatch.setenv("MORPHIX_STORAGE", str(tmp_path))
    assert admin_main(["integrity"]) == 0
    assert admin_main(["reports"]) == 0
    assert admin_main(["purge-expired"]) == 0


def test_v28_to_v29_migration_creates_backup_and_preserves_data(tmp_path):
    cfg = Settings(storage=tmp_path)
    tmp_path.mkdir(parents=True, exist_ok=True)
    # Build a genuine v28 database first
    from pathlib import Path

    schema_v28 = (
        Path(__file__).resolve().parents[1] / "app" / "models" / "schema.sql"
    ).read_text(encoding="utf-8")
    conn = sqlite3.connect(tmp_path / "metadata.sqlite3")
    conn.executescript(schema_v28)
    conn.execute(
        "INSERT INTO projects VALUES('p1','owner1','Legacy',NULL,0,NULL,'2026-01-01T00:00:00+00:00','2026-01-01T00:00:00+00:00')"
    )
    conn.execute(
        "INSERT INTO transformation_configs VALUES('p1','{}','2026-01-01T00:00:00+00:00')"
    )
    conn.execute(
        'INSERT INTO export_configs VALUES(\'p1\',\'{"ai_generated_label":true}\',\'2026-01-01T00:00:00+00:00\')'
    )
    conn.execute("PRAGMA user_version=28")
    conn.commit()
    conn.close()

    initialize(cfg)
    # Second run is idempotent
    initialize(cfg)

    status = check_integrity(cfg)
    assert status["ok"] is True
    assert status["schema_version"] == CURRENT_SCHEMA_VERSION
    backups = list((tmp_path / "backups").glob("pre-migration-v28-*.sqlite3"))
    assert len(backups) == 1
    with db(cfg) as c:
        assert c.execute("SELECT name FROM projects WHERE id='p1'").fetchone()[0] == "Legacy"
        tables = {
            r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }
        assert {"workspaces", "abuse_reports"} <= tables


def test_concurrent_anonymous_requests(tmp_path):
    cfg = Settings(storage=tmp_path, rate_limit_enabled=False)
    with _client(cfg) as c:
        keys = [c.post(API + "/session").json()["workspace_key"] for _ in range(5)]

        def work(idx):
            h = {"X-Workspace-Key": keys[idx]}
            r = c.post(API + "/projects", headers=h, json={"name": f"Concurrent {idx}"})
            assert r.status_code == 201
            listing = c.get(API + "/projects", headers=h)
            assert listing.status_code == 200
            return len(listing.json())

        with ThreadPoolExecutor(max_workers=5) as pool:
            counts = list(pool.map(work, range(5)))
        assert counts == [1, 1, 1, 1, 1]
