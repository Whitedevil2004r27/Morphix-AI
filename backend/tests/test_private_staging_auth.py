"""Regression & security tests for API-level private staging auth, Neon pooling, and control-plane hardening."""

from __future__ import annotations

import base64
import json
import sys
import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from fastapi.testclient import TestClient

from app.config import Settings
from app.control_plane import _parse_host_header, create_control_plane_app
from app.db_adapter import PostgresConnectionPool
from app.services.abuse_service import RateLimiter, client_ip

HEAVY_MODULES = ("numpy", "cv2", "av", "PIL", "mediapipe", "onnxruntime", "torch")
TEST_EDGE_SECRET = "a" * 48
TEST_TEAM = "morphix-staging.cloudflareaccess.com"
TEST_AUD = "aud-morphix-staging-001"


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _int_to_b64url(value: int) -> str:
    length = max(1, (value.bit_length() + 7) // 8)
    return _b64url(value.to_bytes(length, "big"))


def _make_rsa_jwk_pair(kid: str = "cf-key-1"):
    priv = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    nums = priv.public_key().public_numbers()
    jwks = json.dumps(
        {
            "keys": [
                {
                    "kid": kid,
                    "kty": "RSA",
                    "alg": "RS256",
                    "use": "sig",
                    "n": _int_to_b64url(nums.n),
                    "e": _int_to_b64url(nums.e),
                }
            ]
        }
    )
    return priv, jwks


def _sign_rs256_jwt(priv, claims: dict, *, kid: str = "cf-key-1", alg: str = "RS256") -> str:
    header = _b64url(json.dumps({"alg": alg, "kid": kid, "typ": "JWT"}).encode("utf-8"))
    payload = _b64url(json.dumps(claims).encode("utf-8"))
    signing_input = f"{header}.{payload}".encode("ascii")
    sig = priv.sign(signing_input, padding.PKCS1v15(), hashes.SHA256())
    return f"{header}.{payload}.{_b64url(sig)}"


def _base_public_kwargs(tmp_path, **overrides) -> dict:
    kw = {
        "storage": tmp_path / "storage",
        "deployment_profile": "public",
        "public_ai_enabled": False,
        "worker_mode": "external",
        "origins": ["https://staging.example.org"],
        "allowed_hosts": ["testserver", "staging.example.org", "morphix-staging.onrender.com"],
        "trusted_proxies": ["10.0.0.0/8", "172.16.0.0/12"],
        "strict_sessions": True,
        "session_cookie_enabled": True,
        "session_cookie_secure": True,
        "session_cookie_samesite": "strict",
    }
    kw.update(overrides)
    return kw


class TestHostedPostgresSettings(unittest.TestCase):
    url = (
        "postgresql://morphix_app@ep-demo-pooler.invalid/staging"
        "?sslmode=verify-full&sslrootcert=system"
    )

    def setUp(self):
        super().setUp()
        root = TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.storage = Path(root.name) / "storage"
        # Isolate these tests from workstation credentials and local .env files.
        env = patch.dict("os.environ", {"MORPHIX_REQUIRE_POSTGRES": "true"}, clear=True)
        env.start()
        self.addCleanup(env.stop)

    def settings(self, **kwargs):
        return Settings(_env_file=None, storage=self.storage, **kwargs)

    def test_no_sqlite_fallback(self):
        with self.assertRaisesRegex(ValueError, "MORPHIX_DATABASE_URL"):
            self.settings()
        for value in ("", "  ", "sqlite:///scratch.db", " " + self.url):
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, "MORPHIX_DATABASE_URL"):
                self.settings(database_url=value)
        self.assertFalse(self.storage.exists())

    def test_enforce_role_pooler_database_and_tls(self):
        for value in (
            self.url.replace("morphix_app", "neondb_owner"),
            self.url.replace("-pooler", ""),
            self.url.replace("/staging", "/"),
            self.url.replace("verify-full", "require"),
            self.url.split("&")[0],
            self.url + "&sslmode=require",
            self.url + "&user=neondb_owner",
            self.url + "&host=other.invalid",
            self.url.replace(".invalid/", ".invalid:bad/"),
        ):
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, "MORPHIX_DATABASE_URL"):
                self.settings(database_url=value)

    def test_staging_url_from_environment(self):
        for value in (self.url, self.url + "&channel_binding=require"):
            with patch.dict("os.environ", {"MORPHIX_DATABASE_URL": value}):
                cfg = self.settings()
                self.assertTrue(cfg.require_postgres)
                self.assertEqual(cfg.database_url, value)

    def test_local_and_migration_defaults(self):
        with patch.dict("os.environ", {}, clear=True):
            self.assertFalse(self.settings().require_postgres)
            self.assertIsNone(self.settings().database_url)
            direct = self.url.replace("-pooler", "").replace("morphix_app", "neondb_owner")
            self.assertEqual(self.settings(database_url=direct).database_url, direct)

    def test_invalid_url_is_not_printed(self):
        marker = "SYNTHETIC_MARKER"
        value = self.url.replace("morphix_app@", f"neondb_owner:{marker}@")
        with self.assertRaisesRegex(ValueError, "MORPHIX_DATABASE_URL") as caught:
            self.settings(database_url=value)
        self.assertNotIn(marker, str(caught.exception))
        self.assertNotIn(marker, repr(self.settings(database_url=value, require_postgres=False)))


def test_staging_auth_config_fails_closed(tmp_path):
    # Short edge secret rejected
    with pytest.raises(ValueError, match="MORPHIX_STAGING_EDGE_SECRET"):
        Settings(**_base_public_kwargs(tmp_path, staging_auth_mode="edge_secret", staging_edge_secret="short"))

    # Invalid Cloudflare team domain rejected
    with pytest.raises(ValueError, match="MORPHIX_CF_ACCESS_TEAM_DOMAIN"):
        Settings(
            **_base_public_kwargs(
                tmp_path,
                staging_auth_mode="cloudflare_access",
                cf_access_team_domain="https://evil.example.com",
                cf_access_aud=TEST_AUD,
            )
        )

    # Missing AUD rejected
    with pytest.raises(ValueError, match="MORPHIX_CF_ACCESS_AUD"):
        Settings(
            **_base_public_kwargs(
                tmp_path,
                staging_auth_mode="cloudflare_access",
                cf_access_team_domain=TEST_TEAM,
                cf_access_aud="",
            )
        )

    # Pool min_size > max_size rejected, min_size=0 accepted (Neon scale-to-zero)
    cfg_zero = Settings(**_base_public_kwargs(tmp_path, db_pool_min_size=0, db_pool_max_size=5))
    assert cfg_zero.db_pool_min_size == 0
    with pytest.raises(ValueError, match="db_pool_min_size"):
        Settings(**_base_public_kwargs(tmp_path, db_pool_min_size=6, db_pool_max_size=5))


@pytest.mark.parametrize("mode", ["cloudflare_access", "both"])
def test_access_requires_explicit_emails(tmp_path, monkeypatch, mode):
    monkeypatch.delenv("MORPHIX_CF_ACCESS_ALLOWED_EMAILS", raising=False)
    kwargs = _base_public_kwargs(
        tmp_path,
        _env_file=None,
        staging_auth_mode=mode,
        staging_edge_secret=TEST_EDGE_SECRET,
        cf_access_team_domain=TEST_TEAM,
        cf_access_aud=TEST_AUD,
    )
    with pytest.raises(ValueError, match="MORPHIX_CF_ACCESS_ALLOWED_EMAILS"):
        Settings(**kwargs)
    for invalid in ([], [" "], ["*"], ["*@example.org"], ["invalid"], ["owner@example.org", ""]):
        with pytest.raises(ValueError, match="MORPHIX_CF_ACCESS_ALLOWED_EMAILS"):
            Settings(**kwargs, cf_access_allowed_emails=invalid)

    monkeypatch.setenv(
        "MORPHIX_CF_ACCESS_ALLOWED_EMAILS", '[" Owner@Example.ORG ", "owner@example.org"]'
    )
    assert Settings(**kwargs).cf_access_allowed_emails == ["owner@example.org"]


@pytest.mark.parametrize("mode", ["cloudflare_access", "both"])
def test_access_checks_identity_even_with_empty_runtime_list(tmp_path, mode):
    priv, jwks = _make_rsa_jwk_pair()
    cfg = Settings(
        **_base_public_kwargs(
            tmp_path,
            _env_file=None,
            staging_auth_mode=mode,
            staging_edge_secret=TEST_EDGE_SECRET,
            cf_access_team_domain=TEST_TEAM,
            cf_access_aud=TEST_AUD,
            cf_access_jwks_json=jwks,
            cf_access_allowed_emails=["owner@example.org"],
        )
    )

    def headers(**identity):
        claims = {
            "iss": f"https://{TEST_TEAM}",
            "aud": [TEST_AUD],
            "exp": int(time.time()) + 300,
            "sub": "test-user",
            **identity,
        }
        return {
            "X-Morphix-Edge-Secret": TEST_EDGE_SECRET,
            "Cf-Access-Jwt-Assertion": _sign_rs256_jwt(priv, claims),
        }

    path = "/api/v1/health"
    with TestClient(create_control_plane_app(cfg)) as client:
        assert client.get(path, headers=headers(email="OWNER@example.org")).status_code == 200
        assert client.get(path, headers=headers()).status_code == 403
        for invalid in (None, " ", ["owner@example.org"], "other@example.org"):
            assert client.get(path, headers=headers(email=invalid)).status_code == 403

    # Even an unvalidated settings copy must never turn the identity check off.
    empty = cfg.model_copy(update={"cf_access_allowed_emails": []})
    with TestClient(create_control_plane_app(empty)) as client:
        assert client.get(path, headers=headers(email="owner@example.org")).status_code == 403


def test_edge_secret_blocks_direct_origin_bypass_and_allows_livez(tmp_path):
    loaded_before = {m for m in HEAVY_MODULES if m in sys.modules}
    cfg = Settings(
        **_base_public_kwargs(
            tmp_path,
            staging_auth_mode="edge_secret",
            staging_edge_secret=TEST_EDGE_SECRET,
        )
    )
    with TestClient(create_control_plane_app(cfg)) as client:
        # DB-free liveness works without staging auth and discloses zero metadata
        live = client.get("/api/v1/livez")
        assert live.status_code == 200
        assert live.json() == {"status": "ok"}

        # Direct unauthenticated calls (simulating curl to *.onrender.com without Origin) fail closed
        assert client.get("/api/v1/health").status_code == 401
        assert client.post("/api/v1/session").status_code == 401
        assert (
            client.post(
                "/api/v1/reports",
                json={"category": "other", "summary": "Unauthorized direct-origin spam attempt."},
            ).status_code
            == 401
        )
        # Wrong edge secret -> 403
        assert (
            client.get("/api/v1/health", headers={"X-Morphix-Edge-Secret": "wrong" * 10}).status_code
            == 403
        )

        # Valid edge secret unlocks authorized staging flow while keeping AI disabled
        auth_hdr = {"X-Morphix-Edge-Secret": TEST_EDGE_SECRET}
        health = client.get("/api/v1/health", headers=auth_hdr)
        assert health.status_code == 200
        assert health.json()["ai_available"] is False
        assert health.json()["public_release_eligible"] is False

        created = client.post("/api/v1/session", headers=auth_hdr)
        assert created.status_code == 201

        # AI routes still fail closed with 503 (including HEAD)
        assert client.head("/api/v1/jobs", headers=auth_hdr).status_code == 503

    newly_loaded = {m for m in HEAVY_MODULES if m in sys.modules} - loaded_before
    assert not newly_loaded, f"Heavy modules unexpectedly imported: {sorted(newly_loaded)}"


def test_cloudflare_access_jwt_and_both_mode_enforcement(tmp_path):
    priv, jwks = _make_rsa_jwk_pair(kid="cf-k1")
    other_priv, _ = _make_rsa_jwk_pair(kid="cf-k1")
    now = int(time.time())

    def make_token(overrides=None, *, key=priv, alg="RS256", kid="cf-k1"):
        claims = {
            "iss": f"https://{TEST_TEAM}",
            "aud": [TEST_AUD],
            "sub": "user-owner-1",
            "email": "owner@example.org",
            "exp": now + 300,
            "nbf": now - 10,
        }
        if overrides:
            claims.update(overrides)
        return _sign_rs256_jwt(key, claims, kid=kid, alg=alg)

    cfg = Settings(
        **_base_public_kwargs(
            tmp_path,
            staging_auth_mode="both",
            staging_edge_secret=TEST_EDGE_SECRET,
            cf_access_team_domain=TEST_TEAM,
            cf_access_aud=TEST_AUD,
            cf_access_jwks_json=jwks,
            cf_access_allowed_emails=["owner@example.org"],
        )
    )
    with TestClient(create_control_plane_app(cfg)) as client:
        edge_only = {"X-Morphix-Edge-Secret": TEST_EDGE_SECRET}
        valid_jwt = make_token()

        # Edge secret alone is rejected in `both` mode
        assert client.get("/api/v1/health", headers=edge_only).status_code == 401

        # JWT alone without edge secret is rejected in `both` mode
        assert (
            client.get("/api/v1/health", headers={"Cf-Access-Jwt-Assertion": valid_jwt}).status_code
            == 401
        )

        # Invalid tokens fail closed
        for bad_jwt in (
            make_token({"exp": now - 120}),  # expired
            make_token({"aud": ["wrong-aud"]}),  # wrong audience
            make_token({"iss": "https://other.cloudflareaccess.com"}),  # wrong issuer
            make_token(key=other_priv),  # tampered signature
            make_token(alg="none"),  # alg=none downgrade
            make_token(kid="unknown-kid"),  # unknown key id
        ):
            res = client.get(
                "/api/v1/health",
                headers={**edge_only, "Cf-Access-Jwt-Assertion": bad_jwt},
            )
            assert res.status_code == 401

        # Valid JWT for non-allowlisted email -> 403
        other_email_jwt = make_token({"email": "stranger@example.org"})
        assert (
            client.get(
                "/api/v1/health",
                headers={**edge_only, "Cf-Access-Jwt-Assertion": other_email_jwt},
            ).status_code
            == 403
        )

        # Valid edge secret + valid allowlisted Cloudflare Access JWT -> 200
        ok = client.get(
            "/api/v1/health",
            headers={**edge_only, "Cf-Access-Jwt-Assertion": valid_jwt},
        )
        assert ok.status_code == 200
        assert ok.json()["status"] == "ok"


def test_host_header_strict_parsing_and_413_security_headers(tmp_path):
    assert _parse_host_header("staging.example.org") == "staging.example.org"
    assert _parse_host_header("staging.example.org:443") == "staging.example.org"
    assert _parse_host_header("[::1]:8000") == "[::1]"
    assert _parse_host_header("staging.example.org:garbage") is None
    assert _parse_host_header("staging.example.org:0") is None
    assert _parse_host_header("staging.example.org:70000") is None
    assert _parse_host_header("[::1]evil") is None

    cfg = Settings(**_base_public_kwargs(tmp_path))
    with TestClient(create_control_plane_app(cfg)) as client:
        # Malformed port in Host rejected
        assert client.get("/api/v1/health", headers={"Host": "staging.example.org:bad"}).status_code == 403
        # Oversized body still includes security headers
        big = client.post("/api/v1/reports", content=b"x" * 70000)
        assert big.status_code == 413
        assert big.headers["x-content-type-options"] == "nosniff"
        assert big.headers["x-frame-options"] == "DENY"
        assert "strict-transport-security" in big.headers


def test_reports_cookie_csrf_enforcement_and_bounded_rate_limiter(tmp_path):
    # Bounded memory rate limiter caps cardinality
    rl = RateLimiter(window_seconds=60.0, max_keys=5)
    for idx in range(20):
        allowed, _ = rl.check("global", f"198.51.100.{idx}", 10)
        assert allowed is True
    assert len(rl._buckets) <= 5

    # Multi-header X-Forwarded-For walks all headers right-to-left
    class _Headers:
        def getlist(self, name):
            if name.lower() == "x-forwarded-for":
                return ["203.0.113.9", "198.51.100.42, 10.0.0.5"]
            return []

        def get(self, name, default=""):
            vals = self.getlist(name)
            return vals[0] if vals else default

    fake_req = SimpleNamespace(client=SimpleNamespace(host="10.0.0.9"), headers=_Headers())
    cfg_xff = SimpleNamespace(trusted_proxies=["10.0.0.0/8"])
    assert client_ip(fake_req, cfg_xff) == "198.51.100.42"

    # Cookie-only abuse report without X-CSRF-Token must NOT attribute to victim session
    cfg = Settings(**_base_public_kwargs(tmp_path))
    with TestClient(create_control_plane_app(cfg)) as client:
        created = client.post("/api/v1/session")
        assert created.status_code == 201
        # TestClient now holds the session cookie; omit X-Workspace-Key and X-CSRF-Token
        rep = client.post(
            "/api/v1/reports",
            json={
                "category": "other",
                "resource_kind": "general",
                "summary": "Cookie-only abuse report without CSRF header must stay anonymous.",
            },
        )
        assert rep.status_code == 201
        # Verify stored abuse report has owner=NULL because CSRF failed on cookie fallback
        from app.database import db

        with db(cfg) as c:
            row = c.execute("SELECT owner FROM abuse_reports WHERE id=?", (rep.json()["id"],)).fetchone()
            assert row is not None and row["owner"] is None


def test_neon_pooler_connection_kwargs_omit_statement_timeout_from_startup(monkeypatch):
    """Verify PostgresConnectionPool never sends `statement_timeout` in startup options (Neon -pooler safe)."""
    captured = {}

    class _FakePool:
        def __init__(self, **kwargs):
            captured.update(kwargs)

        def close(self):
            pass

        def get_stats(self):
            return {}

        def connection(self):
            executed = []

            class _FakeConn:
                closed = False

                def execute(self, sql, *args):
                    executed.append(sql)

                def commit(self):
                    executed.append("COMMIT")

                def rollback(self):
                    executed.append("ROLLBACK")

            from contextlib import contextmanager

            @contextmanager
            def _cm():
                c = _FakeConn()
                captured["executed"] = executed
                yield c

            return _cm()

        @staticmethod
        def check_connection(conn):
            return None

    import types

    fake_psycopg = types.ModuleType("psycopg")
    fake_pool_mod = types.ModuleType("psycopg_pool")
    fake_pool_mod.ConnectionPool = _FakePool
    monkeypatch.setitem(sys.modules, "psycopg", fake_psycopg)
    monkeypatch.setitem(sys.modules, "psycopg_pool", fake_pool_mod)

    dsn = "postgresql://morphix_app:secret@ep-demo-pooler.us-east-2.aws.neon.tech/neondb?sslmode=verify-full&sslrootcert=system"
    pool = PostgresConnectionPool(
        dsn,
        min_size=0,
        max_size=5,
        statement_timeout_ms=9000,
        connect_timeout_seconds=15,
        require_tls=True,
    )
    assert captured["min_size"] == 0
    assert captured["max_size"] == 5
    assert captured["timeout"] == 15.0
    assert captured["max_idle"] == 120.0
    conn_kwargs = captured["kwargs"]
    assert conn_kwargs["connect_timeout"] == 15
    assert conn_kwargs["prepare_threshold"] is None
    assert "statement_timeout" not in conn_kwargs["options"]
    assert "timezone=UTC" in conn_kwargs["options"]

    with pool.connection(write=False):
        pass
    assert captured["executed"][0] == "SET TRANSACTION READ ONLY"
    assert captured["executed"][1] == "SET LOCAL statement_timeout = 9000"
    pool.close()
