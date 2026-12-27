"""Simulated/unit tests for multi-instance control-plane service integration helpers.

Verifies helper logic, redaction, environment construction, PostgreSQL Schema 31 DDL
parity, and the full `run_integration_suite` assertion harness using in-process
loopback servers and an injectable rate-limiter double. Does NOT substitute for live
Docker/PostgreSQL/Valkey execution.
"""

from __future__ import annotations

import io
import json
import pathlib
import re
import socket
import subprocess
import sys
import threading
import time
import types
from contextlib import contextmanager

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


class _PgError(Exception):
    def __init__(self, message: str, sqlstate: str | None = None) -> None:
        super().__init__(message)
        self.sqlstate = sqlstate


class _FakeCursor:
    def __init__(self, row: dict | None) -> None:
        self._row = row

    def fetchone(self) -> dict | None:
        return self._row


def _exec_probe_script(
    script: str,
    *,
    monkeypatch: pytest.MonkeyPatch,
    fake_settings_cls: type,
    fake_db_fn,
    stdin_text: str = "",
) -> str:
    """Compile (exec mode) and execute a captured probe payload with stubbed app modules."""
    code = compile(script, "<pg_probe>", "exec")
    fake_config = types.ModuleType("app.config")
    fake_config.Settings = fake_settings_cls
    fake_database = types.ModuleType("app.database")
    fake_database.db = fake_db_fn
    monkeypatch.setitem(sys.modules, "app.config", fake_config)
    monkeypatch.setitem(sys.modules, "app.database", fake_database)
    stdout_buf = io.StringIO()
    monkeypatch.setattr(sys, "stdout", stdout_buf)
    monkeypatch.setattr(sys, "stdin", io.StringIO(stdin_text))
    exec(code, {"__name__": "__main__"})  # noqa: S102
    return stdout_buf.getvalue().strip()


def test_verify_pg_tls_probe_subprocess_argv_compiles_and_parses(monkeypatch):
    captured: dict = {}

    def fake_check_output(cmd, **kwargs):
        captured["cmd"] = cmd
        captured["kwargs"] = kwargs
        return json.dumps(
            {
                "role": "morphix_app",
                "ssl": True,
                "tls_version": "TLSv1.3",
                "ddl_denied": True,
            }
        )

    monkeypatch.setattr(svc.subprocess, "check_output", fake_check_output)
    result = svc.verify_pg_tls_and_role_from_app("morphix-cp-a")

    cmd = captured["cmd"]
    assert cmd[:5] == ["docker", "exec", "morphix-cp-a", "python", "-c"]
    assert len(cmd) == 6
    assert captured["kwargs"]["text"] is True
    assert captured["kwargs"]["timeout"] == 20
    assert captured["kwargs"]["stderr"] == subprocess.PIPE

    # Must compile cleanly under Python 3.11 exec mode (single-line `; with` raises SyntaxError).
    compile(cmd[5], "<pg_tls_role_probe>", "exec")
    assert result == "role=morphix_app, ssl=True, tls_version=TLSv1.3, ddl_denied=True"


def test_pg_tls_probe_payload_accepts_only_sqlstate_42501_and_rolls_back(monkeypatch):
    captured_scripts: list[str] = []

    def capture_only(cmd, **kwargs):
        captured_scripts.append(cmd[5])
        return '{"role":"morphix_app","ssl":true,"tls_version":"TLSv1.3","ddl_denied":true}'

    monkeypatch.setattr(svc.subprocess, "check_output", capture_only)
    svc.verify_pg_tls_and_role_from_app("morphix-cp-a")
    script = captured_scripts[0]

    class _FakeSettings:
        database_url = "postgresql://morphix_app:pw@postgres:5432/morphix?sslmode=verify-full"

    def make_fake_db(ddl_behavior: str, tracker: dict):
        class _FakeConn:
            def execute(self, sql: str, params=()):
                if "pg_stat_ssl" in sql:
                    return _FakeCursor({"usr": "morphix_app", "ssl_on": True, "tls_ver": "TLSv1.3"})
                if "CREATE TABLE" in sql:
                    tracker["ddl_attempted"] += 1
                    if ddl_behavior == "42501":
                        raise _PgError("permission denied for schema public", sqlstate="42501")
                    if ddl_behavior == "08006":
                        raise _PgError("connection failure", sqlstate="08006")
                    if ddl_behavior == "runtime":
                        raise RuntimeError("transient transport reset")
                    return _FakeCursor(None)
                raise AssertionError(f"Unexpected SQL: {sql}")

            def rollback(self) -> None:
                tracker["conn_rollbacks"] += 1

        @contextmanager
        def _fake_db(_cfg, write: bool = False):
            conn = _FakeConn()
            try:
                yield conn
                if write:
                    tracker["write_commits"] += 1
            except BaseException:
                if write:
                    tracker["ctx_rollbacks"] += 1
                raise

        return _fake_db

    # 1. SQLSTATE 42501 satisfies the least-privilege assertion cleanly.
    t_ok = {"ddl_attempted": 0, "conn_rollbacks": 0, "ctx_rollbacks": 0, "write_commits": 0}
    out = _exec_probe_script(
        script,
        monkeypatch=monkeypatch,
        fake_settings_cls=_FakeSettings,
        fake_db_fn=make_fake_db("42501", t_ok),
    )
    assert json.loads(out) == {
        "role": "morphix_app",
        "ssl": True,
        "tls_version": "TLSv1.3",
        "ddl_denied": True,
    }
    assert t_ok["ddl_attempted"] == 1
    assert t_ok["ctx_rollbacks"] == 1
    assert t_ok["write_commits"] == 0

    # 2. Unrelated PostgreSQL error (non-42501 SQLSTATE) must propagate and NOT satisfy check.
    t_conn = {"ddl_attempted": 0, "conn_rollbacks": 0, "ctx_rollbacks": 0, "write_commits": 0}
    with pytest.raises(_PgError, match="connection failure"):
        _exec_probe_script(
            script,
            monkeypatch=monkeypatch,
            fake_settings_cls=_FakeSettings,
            fake_db_fn=make_fake_db("08006", t_conn),
        )
    assert t_conn["ctx_rollbacks"] == 1
    assert t_conn["write_commits"] == 0

    # 3. Unrelated Python exception must propagate and NOT satisfy check.
    t_rt = {"ddl_attempted": 0, "conn_rollbacks": 0, "ctx_rollbacks": 0, "write_commits": 0}
    with pytest.raises(RuntimeError, match="transient transport reset"):
        _exec_probe_script(
            script,
            monkeypatch=monkeypatch,
            fake_settings_cls=_FakeSettings,
            fake_db_fn=make_fake_db("runtime", t_rt),
        )
    assert t_rt["ctx_rollbacks"] == 1
    assert t_rt["write_commits"] == 0

    # 4. Unexpected CREATE TABLE success must roll back explicitly and fail with AssertionError.
    t_esc = {"ddl_attempted": 0, "conn_rollbacks": 0, "ctx_rollbacks": 0, "write_commits": 0}
    with pytest.raises(AssertionError, match="unexpectedly permitted CREATE TABLE"):
        _exec_probe_script(
            script,
            monkeypatch=monkeypatch,
            fake_settings_cls=_FakeSettings,
            fake_db_fn=make_fake_db("allow", t_esc),
        )
    assert t_esc["ddl_attempted"] == 1
    assert t_esc["conn_rollbacks"] == 1
    assert t_esc["ctx_rollbacks"] == 1
    assert t_esc["write_commits"] == 0


def test_query_pg_workspace_state_stdin_compiles_and_executes(monkeypatch):
    ws_id = "a" * 64
    captured: dict = {}

    def fake_check_output(cmd, **kwargs):
        captured["cmd"] = cmd
        captured["kwargs"] = kwargs
        return '{"exists": true, "revoked": false}'

    monkeypatch.setattr(svc.subprocess, "check_output", fake_check_output)
    parsed = svc.query_pg_workspace_state("morphix-cp-a", ws_id)

    cmd = captured["cmd"]
    assert cmd[:6] == ["docker", "exec", "-i", "morphix-cp-a", "python", "-c"]
    assert len(cmd) == 7
    assert captured["kwargs"]["input"] == ws_id
    assert captured["kwargs"]["text"] is True
    assert captured["kwargs"]["timeout"] == 15
    assert captured["kwargs"]["stderr"] == subprocess.PIPE
    # Workspace identifier must never appear in argv or source payload.
    assert all(ws_id not in part for part in cmd)
    assert parsed == {"exists": True, "revoked": False}

    script = cmd[6]
    compile(script, "<pg_ws_state_probe>", "exec")

    seen_queries: list[tuple[str, tuple]] = []

    class _FakeSettings:
        pass

    def make_ws_db(row_result: dict | None):
        class _Conn:
            def execute(self, sql: str, params=()):
                seen_queries.append((sql, tuple(params)))
                return _FakeCursor(row_result)

        @contextmanager
        def _db(_cfg, _write: bool = False):
            yield _Conn()

        return _db

    out_active = _exec_probe_script(
        script,
        monkeypatch=monkeypatch,
        fake_settings_cls=_FakeSettings,
        fake_db_fn=make_ws_db({"is_revoked": False}),
        stdin_text=ws_id,
    )
    assert json.loads(out_active) == {"exists": True, "revoked": False}
    assert seen_queries[-1][1] == (ws_id,)
    assert "WHERE owner=?" in seen_queries[-1][0]

    out_revoked = _exec_probe_script(
        script,
        monkeypatch=monkeypatch,
        fake_settings_cls=_FakeSettings,
        fake_db_fn=make_ws_db({"is_revoked": True}),
        stdin_text=ws_id,
    )
    assert json.loads(out_revoked) == {"exists": True, "revoked": True}

    out_missing = _exec_probe_script(
        script,
        monkeypatch=monkeypatch,
        fake_settings_cls=_FakeSettings,
        fake_db_fn=make_ws_db(None),
        stdin_text=ws_id,
    )
    assert json.loads(out_missing) == {"exists": False, "revoked": False}


def test_pg_probe_errors_are_concise_and_redacted(monkeypatch):
    secret_ws = "f" * 64
    secret_pw = "PgS3cr3tPass!"

    def fail_tls(cmd, **kwargs):
        raise subprocess.CalledProcessError(
            returncode=1,
            cmd=cmd,
            stderr=f"Traceback...\nRuntimeError: connect postgresql://morphix_app:{secret_pw}@pg:5432/db failed",
        )

    monkeypatch.setattr(svc.subprocess, "check_output", fail_tls)
    with pytest.raises(RuntimeError) as tls_exc:
        svc.verify_pg_tls_and_role_from_app("morphix-cp-a")
    tls_msg = str(tls_exc.value)
    assert secret_pw not in tls_msg
    assert "pg_stat_ssl" not in tls_msg
    assert "exit=1" in tls_msg

    def fail_ws(cmd, **kwargs):
        raise subprocess.CalledProcessError(
            returncode=1,
            cmd=cmd,
            stderr=f"Traceback...\nRuntimeError: lookup failed for {secret_ws}",
        )

    monkeypatch.setattr(svc.subprocess, "check_output", fail_ws)
    with pytest.raises(RuntimeError) as ws_exc:
        svc.query_pg_workspace_state("morphix-cp-a", secret_ws)
    ws_msg = str(ws_exc.value)
    assert secret_ws not in ws_msg
    assert "SELECT (revoked_at" not in ws_msg
    assert "exit=1" in ws_msg
