"""Simulated/unit tests for multi-instance control-plane service integration helpers.

Verifies helper logic, redaction, environment construction, PostgreSQL Schema 31 DDL
parity, and the full `run_integration_suite` assertion harness using in-process
loopback servers and an injectable rate-limiter double. Does NOT substitute for live
Docker/PostgreSQL/Valkey execution.
"""

from __future__ import annotations

import pathlib
import re
import socket
import sys
import threading
import time

import pytest
import uvicorn
from fastapi import HTTPException

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import run_control_plane_services_test as orch  # noqa: E402
import test_control_plane_services as svc  # noqa: E402

from app.config import Settings  # noqa: E402
from app.control_plane import create_control_plane_app  # noqa: E402
from app.services.abuse_service import RateLimiter  # noqa: E402


class _SwitchableSharedLimiter:
    """In-memory shared limiter double simulating Valkey sharing, expiry, and outage."""

    def __init__(self) -> None:
        self._inner = RateLimiter(window_seconds=60.0)
        self.down = False

    def check(self, bucket: str, principal: str, limit: int) -> tuple[bool, int]:
        if self.down:
            raise HTTPException(503, "Rate-limit service temporarily unavailable. Retry shortly.")
        return self._inner.check(bucket, principal, limit)

    def expire_all(self) -> None:
        with self._inner._lock:
            self._inner._buckets.clear()


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _start_uvicorn_thread(app, port: int):
    config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="critical", access_log=False)
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 10.0
    while not server.started and time.monotonic() < deadline:
        time.sleep(0.05)
    assert server.started, "local uvicorn test server failed to start"
    return server, thread


def test_redact_text_hides_all_credentials():
    raw = "postgresql://morphix_app:s3cr3tPG@postgres:5432/morphix redis://:vkP4ss@valkey:6379/0"
    out = orch.redact_text(raw, ["s3cr3tPG", "vkP4ss", ""])
    assert "s3cr3tPG" not in out
    assert "vkP4ss" not in out
    assert out.count("[REDACTED]") == 2


def test_build_control_plane_env_enforces_security_invariants():
    args = orch.build_control_plane_env(
        pg_app_pass="p1", valkey_pass="v1", trusted_proxy_ip="172.29.0.1", session_limit=3
    )
    env_map = {}
    for i in range(0, len(args), 2):
        assert args[i] == "-e"
        k, v = args[i + 1].split("=", 1)
        env_map[k] = v

    assert env_map["MORPHIX_DEPLOYMENT_PROFILE"] == "public"
    assert env_map["MORPHIX_PUBLIC_AI_ENABLED"] == "false"
    assert env_map["MORPHIX_STRICT_SESSIONS"] == "true"
    assert env_map["MORPHIX_SESSION_COOKIE_ENABLED"] == "true"
    assert env_map["MORPHIX_SESSION_COOKIE_SECURE"] == "true"
    assert env_map["MORPHIX_RATE_LIMIT_BACKEND"] == "redis"
    assert env_map["MORPHIX_RATE_LIMIT_FAIL_CLOSED"] == "true"
    assert env_map["MORPHIX_RATE_LIMIT_SESSIONS_PER_MIN"] == "3"
    assert env_map["MORPHIX_TRUSTED_PROXIES"] == '["127.0.0.1","172.29.0.1"]'
    assert "sslmode=verify-full" in env_map["MORPHIX_DATABASE_URL"]
    assert "morphix_app:" in env_map["MORPHIX_DATABASE_URL"]
    assert env_map["MORPHIX_ORIGINS"] == '["https://staging.example.org"]'
    assert env_map["MORPHIX_ALLOWED_HOSTS"] == '["127.0.0.1","localhost"]'


def test_verify_retry_after_header_validation():
    assert svc.verify_retry_after_header({"retry-after": "15"}) == 15
    assert svc.verify_retry_after_header({"retry-after": "60"}) == 60
    with pytest.raises(AssertionError):
        svc.verify_retry_after_header({})
    with pytest.raises(AssertionError):
        svc.verify_retry_after_header({"retry-after": "0"})
    with pytest.raises(AssertionError):
        svc.verify_retry_after_header({"retry-after": "61"})
    with pytest.raises(AssertionError):
        svc.verify_retry_after_header({"retry-after": "abc"})


def test_postgres_schema_contains_schema_31_tables_and_control_plane_columns():
    pg_sql = (REPO_ROOT / "backend" / "app" / "models" / "postgres_schema.sql").read_text(encoding="utf-8")
    tables = set(re.findall(r"CREATE TABLE IF NOT EXISTS\s+([a-zA-Z0-9_]+)", pg_sql, re.I))
    assert len(tables) == 32
    for required in (
        "workspaces",
        "workspace_suspensions",
        "workspace_retention",
        "projects",
        "media",
        "detection_jobs",
        "generation_jobs",
        "exports",
        "abuse_reports",
        "abuse_report_actions",
        "worker_leases",
        "worker_lease_fences",
        "published_outputs",
    ):
        assert required in tables, f"Missing table {required} in postgres_schema.sql"


def test_integration_suite_logic_against_simulated_dual_instances(tmp_path):
    """Exercise all 7 checks in `run_integration_suite` via real loopback HTTP (simulated backend)."""
    shared_storage = tmp_path / "shared_storage"
    shared_limiter = _SwitchableSharedLimiter()

    def make_app():
        cfg = Settings(
            storage=shared_storage,
            deployment_profile="public",
            origins=["https://staging.example.org"],
            allowed_hosts=["127.0.0.1", "localhost"],
            trusted_proxies=["127.0.0.1"],
            strict_sessions=True,
            session_cookie_enabled=True,
            session_cookie_secure=True,
            session_cookie_samesite="strict",
            public_ai_enabled=False,
            worker_mode="external",
            rate_limit_enabled=True,
            rate_limit_requests_per_min=300,
            rate_limit_sessions_per_min=3,
        )
        app = create_control_plane_app(cfg)
        app.state.rate_limiter = shared_limiter
        # Keep the shared limiter after lifespan init
        orig_lifespan = app.router.lifespan_context

        from contextlib import asynccontextmanager

        @asynccontextmanager
        async def _patched_lifespan(a):
            async with orig_lifespan(a):
                a.state.rate_limiter = shared_limiter
                yield

        app.router.lifespan_context = _patched_lifespan
        return app

    port_a = _free_port()
    port_b = _free_port()
    srv_a, th_a = _start_uvicorn_thread(make_app(), port_a)
    srv_b, th_b = _start_uvicorn_thread(make_app(), port_b)
    restarted_servers = []

    def sim_restart_a() -> str:
        srv_a.should_exit = True
        th_a.join(timeout=5)
        new_port = _free_port()
        nsrv, nth = _start_uvicorn_thread(make_app(), new_port)
        restarted_servers.append((nsrv, nth))
        return f"http://127.0.0.1:{new_port}"

    def sim_query_ws(ws_id: str) -> dict:
        from app.database import db as app_db

        cfg = Settings(storage=shared_storage)
        with app_db(cfg) as c:
            row = c.execute(
                "SELECT (revoked_at IS NOT NULL) AS is_revoked FROM workspaces WHERE owner=?",
                (ws_id,),
            ).fetchone()
            return {"exists": row is not None, "revoked": bool(row["is_revoked"]) if row else False}

    def sim_sleep(seconds: float) -> None:
        if seconds > 1.0:
            shared_limiter.expire_all()

    seen_tls_containers: list[str] = []
    try:
        results = svc.run_integration_suite(
            url_a=f"http://127.0.0.1:{port_a}",
            url_b=f"http://127.0.0.1:{port_b}",
            container_a="sim-a",
            container_b="sim-b",
            valkey_container="sim-vk",
            session_limit=3,
            restart_a_fn=sim_restart_a,
            stop_valkey_fn=lambda: setattr(shared_limiter, "down", True),
            start_valkey_fn=lambda: setattr(shared_limiter, "down", False),
            verify_pg_tls_fn=lambda c: seen_tls_containers.append(c) or f"{c}:simulated-tls-ok",
            query_pg_ws_fn=sim_query_ws,
            sleep_fn=sim_sleep,
        )
        failed = [(n, d) for n, ok, d in results if not ok]
        assert not failed, f"Simulated integration checks failed: {failed}"
        assert len(results) == 7
        assert seen_tls_containers == ["sim-a", "sim-b"]
    finally:
        srv_a.should_exit = True
        srv_b.should_exit = True
        for s, _ in restarted_servers:
            s.should_exit = True
        th_a.join(timeout=5)
        th_b.join(timeout=5)
        for _, t in restarted_servers:
            t.join(timeout=5)
