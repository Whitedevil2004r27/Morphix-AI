"""Unit and negative regression tests for scripts/verify_full_stack_https.py.

Tests static validation, CLI input checks, HTML-disguised-as-API rejection, wrong status/JSON
field assertions, missing replica evidence, timeout handling, log redaction, partial startup
and cleanup failure handling, and strict TLS negative verification.

These are isolated mock/unit tests and do NOT substitute for live Docker container execution.
"""

from __future__ import annotations

import hashlib
import json
import secrets
import shutil
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

SCRIPTS_DIR = Path(__file__).resolve().parent
REPO_ROOT = SCRIPTS_DIR.parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import verify_frontend_docker as fe_docker
import verify_full_stack_https as fsh

SAMPLE_INDEX_HTML = (
    b'<!doctype html><html><head><title>Morphix AI</title>'
    b'<script type="module" src="/assets/index-abc.js"></script>'
    b'<link rel="stylesheet" href="/assets/index-def.css"></head>'
    b'<body><div id="root"></div></body></html>'
)
SAMPLE_BUILT_ASSETS = fe_docker.extract_built_html_assets(SAMPLE_INDEX_HTML.decode("utf-8"))


class _FakeClock:
    def __init__(self, start: float = 1000.0) -> None:
        self.now = start
        self.sleeps: list[float] = []

    def monotonic(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += max(0.0, seconds)


class _FakeFullStackProxy:
    """In-memory state machine simulating Nginx + 2 replicas + PostgreSQL + Valkey."""

    def __init__(self, *, session_limit: int = 4, clock: _FakeClock | None = None) -> None:
        self.session_limit = session_limit
        self.clock = clock or _FakeClock()
        self.replicas_up = {"backend-1": True, "backend-2": True}
        self.valkey_up = True
        self.sessions: dict[str, dict] = {}  # owner_hash -> {id, csrf, revoked}
        self.session_create_timestamps: list[float] = []
        self.corrupt_health_html = False
        self.corrupt_health_ai_enabled = False
        self.corrupt_missing_api_html = False
        self.fail_when_only_replica: str | None = None
        self.restart_cost_seconds: float = 0.0

    def stop_replica(self, alias: str) -> None:
        self.replicas_up[alias] = False

    def start_replica(self, alias: str) -> None:
        self.clock.now += self.restart_cost_seconds
        self.replicas_up[alias] = True

    def stop_valkey(self) -> None:
        self.valkey_up = False

    def start_valkey(self) -> None:
        self.valkey_up = True

    def _json_resp(
        self,
        status: int,
        payload: dict,
        *,
        extra_headers: dict[str, str] | None = None,
        set_cookies: list[str] | None = None,
    ) -> fsh.HttpResponse:
        hdrs = {"content-type": "application/json", "x-request-id": "req-test-1"}
        if extra_headers:
            hdrs.update(extra_headers)
        return fsh.HttpResponse(
            status=status,
            headers=hdrs,
            set_cookies=set_cookies or [],
            body=json.dumps(payload).encode("utf-8"),
        )

    def request(
        self,
        method: str,
        path: str,
        *,
        headers: dict[str, str] | None = None,
        json_body: dict | None = None,
        use_https: bool = True,
        port: int | None = None,
        host: str = "frontend",
        timeout: float = 10.0,
    ) -> fsh.HttpResponse:
        hdrs = {k.lower(): v for k, v in (headers or {}).items()}
        if not use_https:
            return fsh.HttpResponse(
                status=301,
                headers={"location": f"{fsh.ALLOWED_ORIGIN}{path}"},
                set_cookies=[],
                body=b"",
            )

        # Static SPA & asset routes handled by Nginx directly
        if not path.startswith("/api/v1/"):
            if path == "/assets/index-abc.js":
                return fsh.HttpResponse(
                    200, {"content-type": "application/javascript"}, [], b"console.log('ok');"
                )
            if path == "/assets/index-def.css":
                return fsh.HttpResponse(200, {"content-type": "text/css"}, [], b"body{margin:0}")
            return fsh.HttpResponse(
                200, {"content-type": "text/html; charset=utf-8"}, [], SAMPLE_INDEX_HTML
            )

        # API routes require at least one running replica
        active = [r for r, up in self.replicas_up.items() if up]
        if not active:
            return fsh.HttpResponse(502, {"content-type": "text/html"}, [], b"<html>502</html>")
        if len(active) == 1 and active[0] == self.fail_when_only_replica:
            return fsh.HttpResponse(502, {"content-type": "text/html"}, [], b"<html>502</html>")

        origin = hdrs.get("origin")
        if origin is not None and origin != fsh.ALLOWED_ORIGIN:
            return self._json_resp(403, {"error": {"code": "forbidden", "message": "denied"}})

        if not self.valkey_up:
            return self._json_resp(
                503, {"error": {"code": "service_unavailable", "message": "rate limiter down"}}
            )

        if path == "/api/v1/health" and method == "GET":
            if self.corrupt_health_html:
                return fsh.HttpResponse(200, {"content-type": "text/html"}, [], SAMPLE_INDEX_HTML)
            return self._json_resp(
                200,
                {
                    "status": "ok",
                    "mode": "control_plane",
                    "database": "ok",
                    "ai_available": self.corrupt_health_ai_enabled,
                    "public_release_eligible": False,
                },
            )

        if path == "/api/v1/session":
            if method == "POST":
                now_t = self.clock.monotonic()
                cutoff = now_t - 60.0
                self.session_create_timestamps = [
                    ts for ts in self.session_create_timestamps if ts > cutoff
                ]
                if len(self.session_create_timestamps) >= self.session_limit:
                    oldest = self.session_create_timestamps[0]
                    retry = max(1, int(60.0 - (now_t - oldest) + 0.999))
                    return self._json_resp(
                        429,
                        {"error": {"code": "rate_limited", "message": "slow down"}},
                        extra_headers={"retry-after": str(retry)},
                    )
                self.session_create_timestamps.append(now_t)
                raw_key = secrets.token_hex(32)
                owner = hashlib.sha256(raw_key.encode()).hexdigest()
                csrf = secrets.token_hex(16)
                self.sessions[owner] = {"id": owner, "csrf": csrf, "revoked": False}
                cookie = (
                    f"morphix_ws={raw_key}; HttpOnly; Max-Age=604800; "
                    "Path=/api/v1; SameSite=strict; Secure"
                )
                return self._json_resp(
                    201,
                    {"workspace_key": raw_key, "workspace_id": owner, "csrf_token": csrf},
                    set_cookies=[cookie],
                )

            raw_hdr = hdrs.get("x-workspace-key")
            cookie_hdr = hdrs.get("cookie", "")
            used_cookie = False
            raw_key = raw_hdr
            if not raw_key and "morphix_ws=" in cookie_hdr:
                raw_key = cookie_hdr.split("morphix_ws=", 1)[1].split(";", 1)[0].strip()
                used_cookie = True
            if not raw_key:
                return self._json_resp(
                    401, {"error": {"code": "workspace_required", "message": "key required"}}
                )
            owner = hashlib.sha256(raw_key.encode()).hexdigest()
            rec = self.sessions.get(owner)
            if not rec or rec["revoked"]:
                return self._json_resp(
                    401, {"error": {"code": "workspace_required", "message": "revoked"}}
                )
            if method == "GET":
                return self._json_resp(200, {"workspace_id": owner, "revoked": False})
            if method == "DELETE":
                if used_cookie and hdrs.get("x-csrf-token") != rec["csrf"]:
                    return self._json_resp(
                        403, {"error": {"code": "forbidden", "message": "csrf required"}}
                    )
                body = json_body or {}
                if body.get("delete_data") and body.get("confirm") != "DELETE":
                    return self._json_resp(
                        422, {"error": {"code": "validation", "message": "confirm DELETE"}}
                    )
                rec["revoked"] = True
                return self._json_resp(
                    200, {"revoked": True, "data_deleted": bool(body.get("delete_data"))}
                )

        for _, disabled_prefix in fsh.DISABLED_AI_ROUTES:
            if path == disabled_prefix or path.startswith(disabled_prefix + "/"):
                return self._json_resp(
                    503, {"error": {"code": "service_unavailable", "message": "AI disabled"}}
                )

        if self.corrupt_missing_api_html:
            return fsh.HttpResponse(200, {"content-type": "text/html"}, [], SAMPLE_INDEX_HTML)
        return self._json_resp(404, {"error": {"code": "not_found", "message": "Not Found"}})


class TestVerifyFullStackHttps(unittest.TestCase):
    def test_static_stack_validation_passes_on_repo(self) -> None:
        info = fsh.validate_static_stack(REPO_ROOT)
        self.assertGreaterEqual(info["frontend_copy_inputs"], 15)
        self.assertGreaterEqual(info["control_plane_copy_inputs"], 2)
        self.assertEqual(info["required_files"], 12)

    def test_invalid_inputs_rejected_by_validators_and_cli(self) -> None:
        for bad_id in ("", "has space", "../escape", "bad;cmd", "-leading-dash", "a" * 49):
            with self.assertRaises(ValueError):
                fsh.validate_run_id(bad_id)
        self.assertEqual(fsh.validate_run_id("run-12345_1.ok"), "run-12345_1.ok")

        for bad_limit in (0, 1, -3, 31, True):
            with self.assertRaises(ValueError):
                fsh.validate_session_limit(bad_limit)  # type: ignore[arg-type]

        rc = fsh.main(["--run-id", "../bad", "--static-only"])
        self.assertEqual(rc, 2)
        rc2 = fsh.main(["--run-id", "ok-1", "--session-limit", "1", "--static-only"])
        self.assertEqual(rc2, 2)

    def test_build_full_stack_api_env_and_subnet_selection(self) -> None:
        args = fsh.build_full_stack_api_env(
            pg_app_pass="pg-pw",
            valkey_pass="vk-pw",
            nginx_ip="172.30.40.10",
            session_limit=4,
        )
        env_map = {}
        for i in range(0, len(args), 2):
            self.assertEqual(args[i], "-e")
            k, v = args[i + 1].split("=", 1)
            env_map[k] = v

        self.assertEqual(env_map["MORPHIX_DEPLOYMENT_PROFILE"], "public")
        self.assertEqual(env_map["MORPHIX_ORIGINS"], '["https://frontend:8443"]')
        self.assertEqual(env_map["MORPHIX_ALLOWED_HOSTS"], '["127.0.0.1", "localhost", "frontend"]')
        self.assertEqual(env_map["MORPHIX_TRUSTED_PROXIES"], '["172.30.40.10"]')
        self.assertEqual(env_map["MORPHIX_PUBLIC_AI_ENABLED"], "false")
        self.assertEqual(env_map["MORPHIX_RATE_LIMIT_FAIL_CLOSED"], "true")
        self.assertEqual(env_map["MORPHIX_SESSION_COOKIE_SECURE"], "true")
        self.assertIn("sslmode=verify-full", env_map["MORPHIX_DATABASE_URL"])

        cidr, prefix = fsh.choose_unused_subnet(used_cidrs={"172.30.40.0/24", "172.30.41.0/24"})
        self.assertEqual(cidr, "172.30.42.0/24")
        self.assertEqual(prefix, "172.30.42")

    def test_html_disguised_as_api_success_fails(self) -> None:
        html_resp = fsh.HttpResponse(
            200, {"content-type": "application/json"}, [], b"<!doctype html><html><body>SPA</body></html>"
        )
        with self.assertRaises(AssertionError) as ctx:
            fsh.parse_json_response(html_resp, expected_status=200, context="GET /api/v1/health")
        self.assertIn("HTML fallback/error page", str(ctx.exception))

        # Scenario 1 fails if missing /api/v1/* returns SPA HTML
        fake = _FakeFullStackProxy()
        fake.corrupt_missing_api_html = True
        results = fsh.run_full_stack_scenarios(
            request_fn=fake.request,
            expected_index_html=SAMPLE_INDEX_HTML,
            built_assets=SAMPLE_BUILT_ASSETS,
            stop_replica_fn=fake.stop_replica,
            start_replica_fn=fake.start_replica,
            stop_valkey_fn=fake.stop_valkey,
            start_valkey_fn=fake.start_valkey,
            session_limit=4,
            fail_timeout_wait=0.0,
            clock_fn=fake.clock.monotonic,
            sleep_fn=fake.clock.sleep,
        )
        self.assertFalse(results[0][1])
        self.assertIn("HTML", results[0][2])

    def test_wrong_status_or_json_fields_and_bad_cookie_fail(self) -> None:
        fake = _FakeFullStackProxy()
        fake.corrupt_health_ai_enabled = True
        results = fsh.run_full_stack_scenarios(
            request_fn=fake.request,
            expected_index_html=SAMPLE_INDEX_HTML,
            built_assets=SAMPLE_BUILT_ASSETS,
            stop_replica_fn=fake.stop_replica,
            start_replica_fn=fake.start_replica,
            stop_valkey_fn=fake.stop_valkey,
            start_valkey_fn=fake.start_valkey,
            session_limit=4,
            fail_timeout_wait=0.0,
            clock_fn=fake.clock.monotonic,
            sleep_fn=fake.clock.sleep,
        )
        self.assertFalse(results[0][1])
        self.assertIn("ai_available=false", results[0][2])

        raw_key = "a" * 64
        with self.assertRaises(AssertionError):
            fsh.assert_secure_session_cookie([f"morphix_ws={raw_key}; HttpOnly; Path=/api/v1; SameSite=strict"])
        with self.assertRaises(AssertionError):
            fsh.assert_secure_session_cookie([f"morphix_ws={raw_key}; Secure; Path=/api/v1; SameSite=strict"])
        with self.assertRaises(AssertionError):
            fsh.assert_secure_session_cookie([f"morphix_ws={raw_key}; HttpOnly; Secure; Path=/; SameSite=strict"])

    def test_all_seven_scenarios_pass_against_full_mock_and_detect_missing_replica(self) -> None:
        fake = _FakeFullStackProxy(session_limit=4)
        secret_sink: list[str] = []
        results = fsh.run_full_stack_scenarios(
            request_fn=fake.request,
            expected_index_html=SAMPLE_INDEX_HTML,
            built_assets=SAMPLE_BUILT_ASSETS,
            stop_replica_fn=fake.stop_replica,
            start_replica_fn=fake.start_replica,
            stop_valkey_fn=fake.stop_valkey,
            start_valkey_fn=fake.start_valkey,
            session_limit=4,
            fail_timeout_wait=0.0,
            clock_fn=fake.clock.monotonic,
            sleep_fn=fake.clock.sleep,
            secret_sink=secret_sink,
        )
        self.assertEqual(len(results), 7)
        failed = [(n, d) for n, ok, d in results if not ok]
        self.assertEqual(failed, [])
        # Ensure zero issued secrets appear in any scenario summary
        for _, _, detail in results:
            for sec in secret_sink:
                self.assertNotIn(sec, detail)

        # Now break backend-1 isolation -> Scenario 4 MUST fail!
        fake_broken = _FakeFullStackProxy(session_limit=4)
        fake_broken.fail_when_only_replica = "backend-1"
        with mock.patch.object(fsh, "safe_read_retry", side_effect=lambda fn, **_: fn()):
            res_broken = fsh.run_full_stack_scenarios(
                request_fn=fake_broken.request,
                expected_index_html=SAMPLE_INDEX_HTML,
                built_assets=SAMPLE_BUILT_ASSETS,
                stop_replica_fn=fake_broken.stop_replica,
                start_replica_fn=fake_broken.start_replica,
                stop_valkey_fn=fake_broken.stop_valkey,
                start_valkey_fn=fake_broken.start_valkey,
                session_limit=4,
                fail_timeout_wait=0.0,
                clock_fn=fake_broken.clock.monotonic,
                sleep_fn=fake_broken.clock.sleep,
            )
        self.assertFalse(res_broken[3][1], "Scenario 4 must fail when backend-1 cannot serve via Nginx")

    def test_rate_limit_aging_out_handles_fast_and_slow_restarts_with_fake_clock(self) -> None:
        # Case A: fast restarts (< 60s elapsed after ws2) -> ages out remaining margin, then 4x201 + 429 + 201
        fast_clock = _FakeClock(start=2000.0)
        fast_proxy = _FakeFullStackProxy(session_limit=4, clock=fast_clock)
        fast_proxy.restart_cost_seconds = 5.0  # 2 restarts in Scenario 5 = 10s + 2*11s = 32s < 60s
        res_fast = fsh.run_full_stack_scenarios(
            request_fn=fast_proxy.request,
            expected_index_html=SAMPLE_INDEX_HTML,
            built_assets=SAMPLE_BUILT_ASSETS,
            stop_replica_fn=fast_proxy.stop_replica,
            start_replica_fn=fast_proxy.start_replica,
            stop_valkey_fn=fast_proxy.stop_valkey,
            start_valkey_fn=fast_proxy.start_valkey,
            session_limit=4,
            fail_timeout_wait=11.0,
            clock_fn=fast_clock.monotonic,
            sleep_fn=fast_clock.sleep,
        )
        self.assertEqual([(n, d) for n, ok, d in res_fast if not ok], [])
        self.assertIn("aged_out(30.0s)->burst(4x201)->#5=429 (Retry-After=60s)", res_fast[5][2])

        # Case B: slow restarts (> 60s elapsed after ws2) -> zero age-out wait needed, still deterministic 4x201 + 429 + 201
        slow_clock = _FakeClock(start=5000.0)
        slow_proxy = _FakeFullStackProxy(session_limit=4, clock=slow_clock)
        slow_proxy.restart_cost_seconds = 25.0  # 2 restarts in Scenario 5 = 50s + 2*11s = 72s > 62s
        res_slow = fsh.run_full_stack_scenarios(
            request_fn=slow_proxy.request,
            expected_index_html=SAMPLE_INDEX_HTML,
            built_assets=SAMPLE_BUILT_ASSETS,
            stop_replica_fn=slow_proxy.stop_replica,
            start_replica_fn=slow_proxy.start_replica,
            stop_valkey_fn=slow_proxy.stop_valkey,
            start_valkey_fn=slow_proxy.start_valkey,
            session_limit=4,
            fail_timeout_wait=11.0,
            clock_fn=slow_clock.monotonic,
            sleep_fn=slow_clock.sleep,
        )
        self.assertEqual([(n, d) for n, ok, d in res_slow if not ok], [])
        self.assertIn("aged_out(0.0s)->burst(4x201)->#5=429 (Retry-After=60s)", res_slow[5][2])

    def test_timeout_handling_and_log_redaction(self) -> None:
        with self.assertRaises(RuntimeError) as ctx:
            fsh.safe_read_retry(
                lambda: (_ for _ in ()).throw(TimeoutError("socket timed out")),
                deadline_seconds=0.05,
                sleep_fn=lambda _: None,
            )
        self.assertIn("did not recover", str(ctx.exception))

        with mock.patch.object(
            subprocess, "run", side_effect=subprocess.TimeoutExpired(cmd=["docker"], timeout=5)
        ):
            with self.assertRaises(RuntimeError) as t_ctx:
                fsh._run_cmd(["docker", "ps"], timeout=5, label="docker ps")
            self.assertIn("timed out", str(t_ctx.exception))

        ws_key = "b" * 64
        csrf = "csrf-secret-xyz"
        raw = (
            "-----BEGIN PRIVATE KEY-----\n"
            f"err postgresql://morphix_app:S3cr3t!@postgres:5432/morphix "
            f"Cookie: morphix_ws={ws_key}; X-Workspace-Key: {ws_key} X-CSRF-Token: {csrf}"
        )
        redacted = fsh.redact_output(raw, extra_secrets=(csrf,))
        self.assertNotIn("S3cr3t!", redacted)
        self.assertNotIn(ws_key, redacted)
        self.assertNotIn(csrf, redacted)

    def test_partial_startup_and_cleanup_failure_handling(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            d1 = Path(td) / "ephemeral"
            d1.mkdir()
            (d1 / "ca.crt").write_text("dummy", encoding="utf-8")
            inv = fsh.ResourceInventory(
                containers=["c-pg", "c-fe"],
                networks=["net-1"],
                volumes=["vol-1"],
                images=["img-1"],
                temp_dirs=[d1],
            )

            removed: set[tuple[str, str]] = set()

            def fake_run(cmd, **kwargs):
                # Inspect returns 0 until removed, then 1
                if len(cmd) >= 4 and cmd[2] == "inspect":
                    key = (cmd[1], cmd[3])
                    return subprocess.CompletedProcess(cmd, 1 if key in removed else 0, "", "")
                if cmd[1] == "rm":
                    removed.add(("container", cmd[-1]))
                    return subprocess.CompletedProcess(cmd, 0, "", "")
                if cmd[1] == "network" and cmd[2] == "rm":
                    removed.add(("network", cmd[-1]))
                    return subprocess.CompletedProcess(cmd, 0, "", "")
                if cmd[1] == "volume" and cmd[2] == "rm":
                    # Simulate stubborn volume failure (still exists on re-inspect)
                    return subprocess.CompletedProcess(cmd, 1, "", "volume in use")
                if cmd[1] == "rmi":
                    removed.add(("image", cmd[-1]))
                    return subprocess.CompletedProcess(cmd, 0, "", "")
                return subprocess.CompletedProcess(cmd, 0, "", "")

            rc, leftovers = fsh.cleanup_inventory(inv, run_fn=fake_run)
            self.assertNotEqual(rc, 0)
            self.assertEqual(leftovers, ["volume:vol-1"])
            self.assertFalse(d1.exists())
            # Preserves original failure AND fails otherwise-passing run when cleanup fails
            self.assertEqual(fe_docker.combine_exit_codes(2, rc), 2)
            self.assertEqual(fe_docker.combine_exit_codes(0, rc), rc)

        # Partial startup failure must still run cleanup_inventory
        cleanup_called: list[fsh.ResourceInventory] = []
        with (
            mock.patch.object(fsh, "_check_required_tools"),
            mock.patch.object(fsh, "validate_static_stack", return_value={"frontend_copy_inputs": 15, "control_plane_copy_inputs": 2}),
            mock.patch.object(fsh.svc_orch, "generate_test_tls_bundle", side_effect=RuntimeError("openssl boom")),
            mock.patch.object(
                fsh,
                "cleanup_inventory",
                side_effect=lambda inv: cleanup_called.append(inv) or (0, []),
            ),
        ):
            rc_partial = fsh.run_live_full_stack(REPO_ROOT, "partial-test-1", session_limit=4)
        self.assertEqual(rc_partial, 1)
        self.assertEqual(len(cleanup_called), 1)
        self.assertEqual(len(cleanup_called[0].temp_dirs), 1)
        # Clean up the mock-intercepted temp dir we created in the test
        for td in cleanup_called[0].temp_dirs:
            shutil.rmtree(td, ignore_errors=True)

    def test_negative_tls_enforces_strict_context_and_propagates_verification_error(self) -> None:
        # Missing CA must always be rejected
        with self.assertRaises(ValueError):
            fsh.perform_direct_request(
                host="127.0.0.1", port=8443, method="GET", path="/", use_https=True, ca_file=None
            )

        captured_ctx: list[ssl.SSLContext] = []

        class _RejectingHTTPSConn:
            def __init__(self, host, port, *, timeout, context):
                captured_ctx.append(context)

            def request(self, method, path, body=None, headers=None):
                raise ssl.SSLCertVerificationError(1, "certificate verify failed: Hostname mismatch")

            def close(self):
                pass

        real_ctx = ssl.create_default_context()
        with (
            mock.patch.object(fsh.ssl, "create_default_context", return_value=real_ctx) as mk_ctx,
            mock.patch.object(fsh.http.client, "HTTPSConnection", _RejectingHTTPSConn),
            self.assertRaises(ssl.SSLCertVerificationError),
        ):
            fsh.perform_direct_request(
                host="frontend",
                port=8443,
                method="GET",
                path="/api/v1/health",
                use_https=True,
                ca_file="/tmp/fake-ca.crt",
                timeout=3.0,
            )
        mk_ctx.assert_called_once_with(cafile="/tmp/fake-ca.crt")
        self.assertEqual(len(captured_ctx), 1)
        self.assertTrue(captured_ctx[0].check_hostname)
        self.assertEqual(captured_ctx[0].verify_mode, ssl.CERT_REQUIRED)

    def test_tls_cert_generation_positive_frontend_san_and_negative_rejections(self) -> None:
        if shutil.which("openssl") is None:
            self.skipTest("openssl binary not installed locally for loopback TLS handshake test")

        with tempfile.TemporaryDirectory() as td:
            d1 = Path(td) / "ca1"
            d2 = Path(td) / "ca2"
            ca1, srv1_crt, srv1_key = fsh.generate_frontend_tls_bundle(d1, hostname="frontend")
            ca2, _, _ = fsh.generate_frontend_tls_bundle(d2, hostname="other")

            srv_ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            srv_ctx.load_cert_chain(certfile=str(srv1_crt), keyfile=str(srv1_key))

            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock.bind(("127.0.0.1", 0))
            port = int(sock.getsockname()[1])
            sock.listen(8)

            stop_flag = threading.Event()

            def _serve() -> None:
                sock.settimeout(0.5)
                while not stop_flag.is_set():
                    try:
                        conn, _ = sock.accept()
                    except TimeoutError:
                        continue
                    except OSError:
                        break
                    try:
                        with srv_ctx.wrap_socket(conn, server_side=True) as tls_conn:
                            tls_conn.recv(1024)
                            tls_conn.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\nok")
                    except (ssl.SSLError, OSError):
                        pass
                    finally:
                        conn.close()

            th = threading.Thread(target=_serve, daemon=True)
            th.start()
            try:
                # 1. Trusted POSITIVE handshake for DNS:frontend with CERT_REQUIRED + check_hostname
                cli_ctx = ssl.create_default_context(cafile=str(ca1))
                cli_ctx.check_hostname = True
                cli_ctx.verify_mode = ssl.CERT_REQUIRED
                with (
                    socket.create_connection(("127.0.0.1", port), timeout=3.0) as raw_s,
                    cli_ctx.wrap_socket(raw_s, server_hostname="frontend") as tls_s,
                ):
                    peer = tls_s.getpeercert()
                    san = peer.get("subjectAltName", ()) if peer else ()
                    self.assertIn(("DNS", "frontend"), san)
                    tls_s.sendall(b"GET / HTTP/1.1\r\nHost: frontend:8443\r\n\r\n")
                    reply = tls_s.recv(1024)
                    self.assertIn(b"200 OK", reply)

                # 2. Trusted POSITIVE handshake via perform_direct_request for DNS:localhost
                ok_resp = fsh.perform_direct_request(
                    host="localhost",
                    port=port,
                    method="GET",
                    path="/",
                    use_https=True,
                    ca_file=str(ca1),
                    timeout=3.0,
                )
                self.assertEqual(ok_resp.status, 200)
                self.assertEqual(ok_resp.body, b"ok")

                # 3. Negative: untrusted CA (ca2 does not sign srv1_crt) MUST fail
                with self.assertRaises(ssl.SSLCertVerificationError):
                    fsh.perform_direct_request(
                        host="127.0.0.1",
                        port=port,
                        method="GET",
                        path="/",
                        use_https=True,
                        ca_file=str(ca2),
                        timeout=3.0,
                    )

                # 4. Negative: trusted CA (ca3) but wrong hostname MUST fail
                d3 = Path(td) / "ca3"
                ca3, _, _ = fsh.svc_orch.generate_test_tls_bundle(d3, hostname="only-other.invalid")
                srv_ctx.load_cert_chain(certfile=str(d3 / "server.crt"), keyfile=str(d3 / "server.key"))
                with self.assertRaises(ssl.SSLCertVerificationError):
                    fsh.perform_direct_request(
                        host="127.0.0.1",
                        port=port,
                        method="GET",
                        path="/",
                        use_https=True,
                        ca_file=str(ca3),
                        timeout=3.0,
                    )
            finally:
                stop_flag.set()
                sock.close()
                th.join(timeout=3.0)

    def test_browser_opt_in_static_and_cli_validation(self) -> None:
        # Default static validation does NOT require browser runner
        info_default = fsh.validate_static_stack(REPO_ROOT)
        self.assertNotIn("browser_runner", info_default)

        # Opt-in --browser static validation verifies all isolated runner inputs
        info_browser = fsh.validate_static_stack(REPO_ROOT, include_browser=True)
        self.assertIn("browser_runner", info_browser)
        self.assertEqual(info_browser["browser_runner"]["runner_files"], 7)

        self.assertEqual(fsh.main(["--static-only"]), 0)
        self.assertEqual(fsh.main(["--static-only", "--browser"]), 0)
        self.assertEqual(fsh.main(["--static-only", "--browser", "--browser-timeout", "10"]), 2)
        self.assertEqual(fsh.main(["--static-only", "--browser", "--browser-timeout", "9999"]), 2)

        with self.assertRaises(ValueError):
            fsh.validate_browser_timeout(29)
        with self.assertRaises(ValueError):
            fsh.validate_browser_timeout(True)  # type: ignore[arg-type]

    def test_browser_runner_rejects_missing_ca_private_key_startup_failure_and_timeout(self) -> None:
        inv = fsh.ResourceInventory()
        with tempfile.TemporaryDirectory() as td:
            empty_ca_dir = Path(td) / "empty"
            empty_ca_dir.mkdir()
            with self.assertRaises(RuntimeError) as miss_ctx:
                fsh.run_browser_verification_container(
                    repo_root=REPO_ROOT,
                    run_id="b-test-1",
                    net_name="net-1",
                    browser_ip="172.30.40.21",
                    client_ca_dir=empty_ca_dir,
                    inv=inv,
                )
            self.assertIn("Missing public test CA", str(miss_ctx.exception))
            self.assertEqual(inv.images, [])

            # Private key file inside CA dir must be rejected before docker build
            bad_ca_dir = Path(td) / "bad"
            bad_ca_dir.mkdir()
            (bad_ca_dir / "ca.crt").write_text("-----BEGIN CERTIFICATE-----\n", encoding="utf-8")
            (bad_ca_dir / "ca.key").write_text("secret", encoding="utf-8")
            with self.assertRaises(RuntimeError) as key_ctx:
                fsh.run_browser_verification_container(
                    repo_root=REPO_ROOT,
                    run_id="b-test-2",
                    net_name="net-1",
                    browser_ip="172.30.40.21",
                    client_ca_dir=bad_ca_dir,
                    inv=inv,
                )
            self.assertIn("Private key material", str(key_ctx.exception))

            # Clean CA dir: build succeeds, container startup fails -> recorded in inventory & redacted
            good_ca_dir = Path(td) / "good"
            good_ca_dir.mkdir()
            (good_ca_dir / "ca.crt").write_text("-----BEGIN CERTIFICATE-----\n", encoding="utf-8")
            inv_fail = fsh.ResourceInventory()
            secret_tok = "c" * 64

            def fake_fail_run(cmd, **kwargs):
                if cmd[1] == "build":
                    return subprocess.CompletedProcess(cmd, 0, "built", "")
                return subprocess.CompletedProcess(
                    cmd,
                    1,
                    "[FAIL] browser crash",
                    f"startup failed morphix_ws={secret_tok}",
                )

            with self.assertRaises(RuntimeError) as fail_ctx:
                fsh.run_browser_verification_container(
                    repo_root=REPO_ROOT,
                    run_id="b-test-3",
                    net_name="net-1",
                    browser_ip="172.30.40.21",
                    client_ca_dir=good_ca_dir,
                    inv=inv_fail,
                    secrets_to_hide=(secret_tok,),
                    run_fn=fake_fail_run,
                )
            self.assertIn("failed (exit=1)", str(fail_ctx.exception))
            self.assertNotIn(secret_tok, str(fail_ctx.exception))
            self.assertEqual(inv_fail.images, ["morphix-fs-browser:b-test-3"])
            self.assertEqual(inv_fail.containers, ["morphix-fs-browser-b-test-3"])

            # Timeout during container run -> RuntimeError + still tracked in inventory for cleanup
            inv_to = fsh.ResourceInventory()

            def fake_timeout_run(cmd, **kwargs):
                if cmd[1] == "build":
                    return subprocess.CompletedProcess(cmd, 0, "built", "")
                raise subprocess.TimeoutExpired(cmd=cmd, timeout=45)

            with self.assertRaises(RuntimeError) as to_ctx:
                fsh.run_browser_verification_container(
                    repo_root=REPO_ROOT,
                    run_id="b-test-4",
                    net_name="net-1",
                    browser_ip="172.30.40.21",
                    client_ca_dir=good_ca_dir,
                    inv=inv_to,
                    timeout_seconds=45,
                    run_fn=fake_timeout_run,
                )
            self.assertIn("timed out after 45s", str(to_ctx.exception))
            self.assertEqual(inv_to.containers, ["morphix-fs-browser-b-test-4"])
            self.assertEqual(inv_to.images, ["morphix-fs-browser:b-test-4"])

    def test_parse_browser_summary_rejects_zero_cases_missing_tls_root_uid_and_failing_fixture(self) -> None:
        with self.assertRaises(AssertionError):
            fsh.parse_browser_verify_summary("no summary line here")

        # Silent skip (0 executed cases) MUST fail
        zero_payload = json.dumps(
            {
                "totalCases": 0,
                "passedCases": 0,
                "failedCases": 0,
                "tlsNegativePassed": True,
                "sandboxEnforced": True,
                "uid": 1001,
                "passed": True,
            }
        )
        with self.assertRaises(AssertionError) as zero_ctx:
            fsh.parse_browser_verify_summary(f"{fsh.BROWSER_JSON_PREFIX}{zero_payload}\n")
        self.assertIn("zero cases", str(zero_ctx.exception))

        # Root UID 0 MUST fail
        root_payload = json.dumps(
            {
                "totalCases": 15,
                "passedCases": 15,
                "failedCases": 0,
                "tlsNegativePassed": True,
                "sandboxEnforced": True,
                "uid": 0,
                "passed": True,
            }
        )
        with self.assertRaises(AssertionError):
            fsh.parse_browser_verify_summary(f"{fsh.BROWSER_JSON_PREFIX}{root_payload}\n")

        # Missing negative TLS pass MUST fail
        no_tls_payload = json.dumps(
            {
                "totalCases": 15,
                "passedCases": 15,
                "failedCases": 0,
                "tlsNegativePassed": False,
                "sandboxEnforced": True,
                "uid": 1001,
                "passed": True,
            }
        )
        with self.assertRaises(AssertionError):
            fsh.parse_browser_verify_summary(f"{fsh.BROWSER_JSON_PREFIX}{no_tls_payload}\n")

        # Valid summary passes parsing and deliberate failing fixture fails container check
        with tempfile.TemporaryDirectory() as td:
            good_ca_dir = Path(td)
            (good_ca_dir / "ca.crt").write_text("-----BEGIN CERTIFICATE-----\n", encoding="utf-8")
            failing_json = json.dumps(
                {
                    "totalCases": 15,
                    "passedCases": 14,
                    "failedCases": 1,
                    "tlsNegativePassed": True,
                    "sandboxEnforced": True,
                    "uid": 1001,
                    "passed": False,
                }
            )

            def fake_soft_fail(cmd, **kwargs):
                if cmd[1] == "build":
                    return subprocess.CompletedProcess(cmd, 0, "ok", "")
                # Even if runner exited 0 with passed=False, harness MUST fail!
                return subprocess.CompletedProcess(
                    cmd, 0, f"{fsh.BROWSER_JSON_PREFIX}{failing_json}\n", ""
                )

            with self.assertRaises(AssertionError):
                fsh.run_browser_verification_container(
                    repo_root=REPO_ROOT,
                    run_id="b-test-5",
                    net_name="net-1",
                    browser_ip="172.30.40.21",
                    client_ca_dir=good_ca_dir,
                    inv=fsh.ResourceInventory(),
                    run_fn=fake_soft_fail,
                )

    def test_partial_browser_failure_preserves_exit_and_runs_cleanup(self) -> None:
        # Verify cleanup_inventory still cleans browser container+image alongside stack resources
        inv = fsh.ResourceInventory(
            containers=["c-pg", "c-fe", "morphix-fs-browser-fail1"],
            images=["img-fe", "morphix-fs-browser:fail1"],
            networks=["net-fail1"],
            volumes=["vol-fail1"],
        )
        removed: set[tuple[str, str]] = set()

        def fake_cleanup_run(cmd, **kwargs):
            if len(cmd) >= 4 and cmd[2] == "inspect":
                key = (cmd[1], cmd[3])
                return subprocess.CompletedProcess(cmd, 1 if key in removed else 0, "", "")
            if cmd[1] == "rm":
                removed.add(("container", cmd[-1]))
                return subprocess.CompletedProcess(cmd, 0, "", "")
            if cmd[1] == "network" and cmd[2] == "rm":
                removed.add(("network", cmd[-1]))
                return subprocess.CompletedProcess(cmd, 0, "", "")
            if cmd[1] == "volume" and cmd[2] == "rm":
                removed.add(("volume", cmd[-1]))
                return subprocess.CompletedProcess(cmd, 0, "", "")
            if cmd[1] == "rmi":
                removed.add(("image", cmd[-1]))
                return subprocess.CompletedProcess(cmd, 0, "", "")
            return subprocess.CompletedProcess(cmd, 0, "", "")

        rc, leftovers = fsh.cleanup_inventory(inv, run_fn=fake_cleanup_run)
        self.assertEqual(rc, 0)
        self.assertEqual(leftovers, [])
        self.assertIn(("container", "morphix-fs-browser-fail1"), removed)
        self.assertIn(("image", "morphix-fs-browser:fail1"), removed)
        # Primary browser failure exit code 1 preserved even when cleanup succeeds
        self.assertEqual(fe_docker.combine_exit_codes(1, rc), 1)

    def test_parse_browser_summary_rejects_incomplete_viewports_and_accepts_complete_run(self) -> None:
        def _cases(n: int) -> list[dict[str, object]]:
            return [{"name": f"case-{i}", "passed": True} for i in range(1, n + 1)]

        # Missing mobile viewport MUST fail even if passed=True
        missing_mobile = json.dumps(
            {
                "totalCases": 8,
                "passedCases": 8,
                "failedCases": 0,
                "tlsNegativePassed": True,
                "sandboxEnforced": True,
                "uid": 1001,
                "viewports": [{"viewport": "1280x800", "cases": _cases(7)}],
                "passed": True,
            }
        )
        with self.assertRaises(AssertionError):
            fsh.parse_browser_verify_summary(f"{fsh.BROWSER_JSON_PREFIX}{missing_mobile}\n")

        # Incomplete mobile cases (6 instead of 7) MUST fail even if totalCases claimed 15
        short_mobile = json.dumps(
            {
                "totalCases": 15,
                "passedCases": 15,
                "failedCases": 0,
                "tlsNegativePassed": True,
                "sandboxEnforced": True,
                "uid": 1001,
                "viewports": [
                    {"viewport": "1280x800", "cases": _cases(7)},
                    {"viewport": "375x812", "cases": _cases(6)},
                ],
                "passed": True,
            }
        )
        with self.assertRaises(AssertionError) as short_ctx:
            fsh.parse_browser_verify_summary(f"{fsh.BROWSER_JSON_PREFIX}{short_mobile}\n")
        self.assertIn("375x812", str(short_ctx.exception))

        # Malformed JSON and disabled sandbox MUST fail
        with self.assertRaises(AssertionError):
            fsh.parse_browser_verify_summary(f"{fsh.BROWSER_JSON_PREFIX}{{bad-json\n")
        no_sandbox = json.dumps(
            {
                "totalCases": 15,
                "passedCases": 15,
                "failedCases": 0,
                "tlsNegativePassed": True,
                "sandboxEnforced": False,
                "uid": 1001,
                "viewports": [
                    {"viewport": "1280x800", "cases": _cases(7)},
                    {"viewport": "375x812", "cases": _cases(7)},
                ],
                "passed": True,
            }
        )
        with self.assertRaises(AssertionError):
            fsh.parse_browser_verify_summary(f"{fsh.BROWSER_JSON_PREFIX}{no_sandbox}\n")

        # Complete 15/15 summary (1 TLS + 7 desktop + 7 mobile) passes
        complete = json.dumps(
            {
                "totalCases": 15,
                "passedCases": 15,
                "failedCases": 0,
                "tlsNegativePassed": True,
                "sandboxEnforced": True,
                "uid": 1001,
                "viewports": [
                    {"viewport": "1280x800", "cases": _cases(7)},
                    {"viewport": "375x812", "cases": _cases(7)},
                ],
                "passed": True,
            }
        )
        parsed = fsh.parse_browser_verify_summary(f"{fsh.BROWSER_JSON_PREFIX}{complete}\n")
        self.assertEqual(parsed["passedCases"], 15)
        self.assertTrue(parsed["passed"])


if __name__ == "__main__":
    unittest.main()
