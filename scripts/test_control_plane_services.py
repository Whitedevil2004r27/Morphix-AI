"""Multi-instance PostgreSQL 16 (TLS verify-full) + Valkey integration checks for Morphix AI.

Exercises two live control-plane containers (Instance A and Instance B) backed by
PostgreSQL 16 (least-privilege `morphix_app` role) and password-protected Valkey:
  1. Actual application DB connection TLS (`sslmode=verify-full`) + `morphix_app` role/DDL check
  2. Existing 8-check HTTP smoke test (`smoke_control_plane_container.py`) on service-backed stack
  3. Cross-instance PostgreSQL session persistence + Instance A restart survival + DB row verification
  4. Cross-instance revocation (`DELETE` on B -> `401` on A) while a separate workspace remains active
  5. Shared Valkey sliding-window rate limit across A + B (`429` + valid `Retry-After`) & expiry recovery
  6. Valkey outage fail-closed (`503` on ordinary active session `GET /api/v1/session`) & recovery (`200`)
  7. AI disabled confirmation (`ai_available=false`, `public_release_eligible=false`, 5 routes `503`)

Standard library only. Never prints workspace keys, CSRF tokens, cookies, passwords, or DSNs.
"""

from __future__ import annotations

import argparse
import http.client
import json
import re
import subprocess
import sys
import textwrap
import time
from collections.abc import Callable
from pathlib import Path
from urllib.parse import urlsplit

SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import smoke_control_plane_container as base_smoke

ALLOWED_ORIGIN = "https://staging.example.org"
DEFAULT_TIMEOUT = 8.0
DEFAULT_RATE_LIMIT_PRINCIPAL = "203.0.113.42"  # RFC 5737 TEST-NET-3


def http_request(
    base_url: str,
    method: str,
    path: str,
    *,
    headers: dict[str, str] | None = None,
    body: dict | None = None,
    timeout: float = DEFAULT_TIMEOUT,
) -> tuple[int, dict[str, str], str]:
    parsed = urlsplit(base_url)
    if parsed.scheme != "http" or parsed.hostname not in ("127.0.0.1", "localhost"):
        raise ValueError(
            f"Integration test only allows loopback HTTP URLs, got: {parsed.scheme}://{parsed.hostname}"
        )
    port = parsed.port or 80
    conn = http.client.HTTPConnection(parsed.hostname, port, timeout=timeout)
    req_headers: dict[str, str] = {}
    if headers:
        req_headers.update(headers)
    payload: bytes | None = None
    if body is not None:
        payload = json.dumps(body).encode("utf-8")
        req_headers["Content-Type"] = "application/json"
    try:
        conn.request(method, path, body=payload, headers=req_headers)
        resp = conn.getresponse()
        raw = resp.read().decode("utf-8", errors="replace")
        resp_headers = {k.lower(): v for k, v in resp.getheaders()}
        return resp.status, resp_headers, raw
    finally:
        conn.close()


def parse_json_obj(raw: str) -> dict:
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise AssertionError("Response body is not valid JSON") from exc
    if not isinstance(data, dict):
        raise TypeError("Expected JSON object response")
    return data


def resolve_container_url(container_name: str, internal_port: int = 8000) -> str:
    out = subprocess.check_output(
        ["docker", "port", container_name, f"{internal_port}/tcp"],
        text=True,
        timeout=10,
    ).strip()
    if not out:
        raise RuntimeError(f"Could not resolve published port for {container_name}")
    first_line = out.splitlines()[0].strip()
    host_port = first_line.rsplit(":", 1)[-1]
    if not host_port.isdigit():
        raise RuntimeError(f"Invalid port binding for {container_name}: {first_line}")
    return f"http://127.0.0.1:{host_port}"


def wait_container_healthy(container_name: str, deadline_seconds: int = 90) -> None:
    end_at = time.monotonic() + deadline_seconds
    last_health = "unknown"
    while time.monotonic() < end_at:
        status = subprocess.check_output(
            ["docker", "inspect", "--format", "{{.State.Status}}", container_name],
            text=True,
            timeout=10,
        ).strip()
        if status != "running":
            raise RuntimeError(f"Container {container_name} is not running (status={status})")
        health = subprocess.check_output(
            [
                "docker",
                "inspect",
                "--format",
                "{{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}",
                container_name,
            ],
            text=True,
            timeout=10,
        ).strip()
        last_health = health
        if health == "healthy":
            return
        if health == "unhealthy":
            raise RuntimeError(f"Container {container_name} became unhealthy")
        time.sleep(2.0)
    raise RuntimeError(
        f"Container {container_name} did not become healthy within {deadline_seconds}s (last={last_health})"
    )


def wait_http_ready(base_url: str, deadline_seconds: int = 30) -> None:
    end_at = time.monotonic() + deadline_seconds
    last_err = "no response"
    while time.monotonic() < end_at:
        try:
            status, _, _ = http_request(base_url, "GET", "/api/v1/health", timeout=3.0)
            if status == 200:
                return
            last_err = f"HTTP {status}"
        except (OSError, http.client.HTTPException) as exc:
            last_err = type(exc).__name__
        time.sleep(1.0)
    raise RuntimeError(f"Service at {base_url} not ready within {deadline_seconds}s ({last_err})")


def _summarize_probe_error(raw: str | None, *, extra_secrets: tuple[str, ...] = ()) -> str:
    """Return a concise, redacted single-line summary from probe stderr/stdout."""
    lines = [ln.strip() for ln in (raw or "").splitlines() if ln.strip()]
    summary = lines[-1] if lines else "no diagnostic output"
    summary = re.sub(r"(://[^:/@\s]+:)[^@\s]+(@)", r"\1[REDACTED]\2", summary)
    summary = re.sub(r"\b[0-9a-fA-F]{64}\b", "[REDACTED]", summary)
    for secret in extra_secrets:
        if secret:
            summary = summary.replace(secret, "[REDACTED]")
    if len(summary) > 200:
        summary = summary[:197] + "..."
    return summary


def build_pg_tls_role_probe_script() -> str:
    """Return multiline Python verifying PG verify-full TLS, morphix_app role, and SQLSTATE 42501."""
    return textwrap.dedent(
        """\
        import json
        from app.config import Settings
        from app.database import db

        cfg = Settings()
        assert "sslmode=verify-full" in (cfg.database_url or ""), "missing sslmode=verify-full"
        with db(cfg) as c:
            row = c.execute(
                "SELECT current_user AS usr, s.ssl AS ssl_on, s.version AS tls_ver "
                "FROM pg_stat_ssl s WHERE s.pid = pg_backend_pid()"
            ).fetchone()
            assert row is not None, "pg_stat_ssl returned no row"
            assert row["usr"] == "morphix_app", f"unexpected role: {row['usr']}"
            assert bool(row["ssl_on"]) is True, "TLS not active on PG connection"
            tls_ver = row["tls_ver"]

        ddl_denied = False
        try:
            with db(cfg, True) as c:
                c.execute("CREATE TABLE _morphix_priv_probe (id INT)")
                c.rollback()
                raise AssertionError("morphix_app unexpectedly permitted CREATE TABLE")
        except Exception as exc:
            if getattr(exc, "sqlstate", None) == "42501":
                ddl_denied = True
            else:
                raise

        assert ddl_denied, "morphix_app unexpectedly permitted CREATE TABLE"
        print(
            json.dumps(
                {
                    "role": "morphix_app",
                    "ssl": True,
                    "tls_version": tls_ver,
                    "ddl_denied": True,
                }
            )
        )
        """
    )


def build_pg_workspace_state_probe_script() -> str:
    """Return multiline Python querying parameterized workspace state from stdin."""
    return textwrap.dedent(
        """\
        import json
        import sys
        from app.config import Settings
        from app.database import db

        owner = sys.stdin.read().strip()
        assert owner, "missing workspace identifier on stdin"
        with db(Settings()) as c:
            row = c.execute(
                "SELECT (revoked_at IS NOT NULL) AS is_revoked FROM workspaces WHERE owner=?",
                (owner,),
            ).fetchone()
        print(
            json.dumps(
                {
                    "exists": row is not None,
                    "revoked": bool(row["is_revoked"]) if row else False,
                }
            )
        )
        """
    )


def verify_pg_tls_and_role_from_app(container_a: str) -> str:
    """Execute a live application connection check inside Container A without printing credentials."""
    script = build_pg_tls_role_probe_script()
    try:
        out = subprocess.check_output(
            ["docker", "exec", container_a, "python", "-c", script],
            text=True,
            stderr=subprocess.PIPE,
            timeout=20,
        ).strip()
    except subprocess.CalledProcessError as exc:
        detail = _summarize_probe_error(exc.stderr or exc.output)
        raise RuntimeError(
            f"PostgreSQL TLS/role probe failed in {container_a} (exit={exc.returncode}): {detail}"
        ) from None
    except subprocess.TimeoutExpired:
        raise RuntimeError(f"PostgreSQL TLS/role probe timed out in {container_a}") from None
    lines = [ln for ln in out.splitlines() if ln.strip()]
    assert lines, f"PostgreSQL TLS/role probe produced empty output in {container_a}"
    info = parse_json_obj(lines[-1])
    return (
        f"role={info['role']}, ssl={info['ssl']}, "
        f"tls_version={info.get('tls_version')}, ddl_denied={info['ddl_denied']}"
    )


def query_pg_workspace_state(container_a: str, workspace_id: str) -> dict:
    """Confirm PostgreSQL workspace row state via stdin (never passes owner hash in argv or logs)."""
    script = build_pg_workspace_state_probe_script()
    try:
        out = subprocess.check_output(
            ["docker", "exec", "-i", container_a, "python", "-c", script],
            input=workspace_id,
            text=True,
            stderr=subprocess.PIPE,
            timeout=15,
        ).strip()
    except subprocess.CalledProcessError as exc:
        detail = _summarize_probe_error(
            exc.stderr or exc.output, extra_secrets=(workspace_id,)
        )
        raise RuntimeError(
            f"PostgreSQL workspace probe failed in {container_a} (exit={exc.returncode}): {detail}"
        ) from None
    except subprocess.TimeoutExpired:
        raise RuntimeError(f"PostgreSQL workspace probe timed out in {container_a}") from None
    lines = [ln for ln in out.splitlines() if ln.strip()]
    assert lines, f"PostgreSQL workspace probe produced empty output in {container_a}"
    return parse_json_obj(lines[-1])


def verify_retry_after_header(headers: dict[str, str], max_window: int = 60) -> int:
    raw = headers.get("retry-after", "").strip()
    assert raw.isdigit(), f"missing or non-integer Retry-After header: {raw!r}"
    val = int(raw)
    assert 1 <= val <= max_window, f"Retry-After out of range [1, {max_window}]: {val}"
    return val


def run_integration_suite(
    *,
    url_a: str,
    url_b: str,
    container_a: str,
    container_b: str,
    valkey_container: str,
    session_limit: int = 3,
    rate_limit_principal: str = DEFAULT_RATE_LIMIT_PRINCIPAL,
    timeout: float = DEFAULT_TIMEOUT,
    restart_a_fn: Callable[[], str] | None = None,
    stop_valkey_fn: Callable[[], None] | None = None,
    start_valkey_fn: Callable[[], None] | None = None,
    verify_pg_tls_fn: Callable[[str], str] | None = None,
    query_pg_ws_fn: Callable[[str], dict] | None = None,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> list[tuple[str, bool, str]]:
    results: list[tuple[str, bool, str]] = []
    current_url_a = url_a.rstrip("/")
    current_url_b = url_b.rstrip("/")

    # Hold session credentials strictly in memory; never print or log them.
    sessions_to_cleanup: list[dict[str, str]] = []
    ws1: dict[str, str] = {}
    ws2: dict[str, str] = {}

    def default_restart_a() -> str:
        subprocess.check_call(["docker", "restart", container_a], stdout=subprocess.DEVNULL, timeout=30)
        new_url = resolve_container_url(container_a, 8000)
        wait_container_healthy(container_a, deadline_seconds=90)
        wait_http_ready(new_url, deadline_seconds=20)
        return new_url

    def default_stop_valkey() -> None:
        subprocess.check_call(["docker", "stop", valkey_container], stdout=subprocess.DEVNULL, timeout=20)

    def default_start_valkey() -> None:
        subprocess.check_call(["docker", "start", valkey_container], stdout=subprocess.DEVNULL, timeout=20)

    do_restart_a = restart_a_fn or default_restart_a
    do_stop_valkey = stop_valkey_fn or default_stop_valkey
    do_start_valkey = start_valkey_fn or default_start_valkey
    do_verify_pg_tls = verify_pg_tls_fn or verify_pg_tls_and_role_from_app
    do_query_pg_ws = query_pg_ws_fn or (lambda ws_id: query_pg_workspace_state(container_a, ws_id))

    def run_check(name: str, fn: Callable[[], str]) -> bool:
        try:
            detail = fn()
            results.append((name, True, detail))
            print(f"[PASS] {name}: {detail}")
            return True
        except (AssertionError, TypeError, ValueError, RuntimeError, OSError, http.client.HTTPException, subprocess.SubprocessError) as exc:
            msg = str(exc) if isinstance(exc, AssertionError) else f"{type(exc).__name__}: {exc}"
            results.append((name, False, msg))
            print(f"[FAIL] {name}: {msg}", file=sys.stderr)
            return False

    def _create_session(base: str, extra_headers: dict[str, str] | None = None) -> dict[str, str]:
        hdrs = {"Origin": ALLOWED_ORIGIN}
        if extra_headers:
            hdrs.update(extra_headers)
        status, _, raw = http_request(base, "POST", "/api/v1/session", headers=hdrs, timeout=timeout)
        assert status == 201, f"POST /api/v1/session expected 201, got {status}"
        data = parse_json_obj(raw)
        ws_key = data.get("workspace_key")
        ws_id = data.get("workspace_id")
        csrf = data.get("csrf_token")
        assert isinstance(ws_key, str) and len(ws_key) == 64, "invalid workspace_key"
        assert isinstance(ws_id, str) and len(ws_id) > 0, "invalid workspace_id"
        assert isinstance(csrf, str) and len(csrf) > 0, "invalid csrf_token"
        return {"key": ws_key, "id": ws_id, "csrf": csrf}

    # 1. PostgreSQL TLS + least-privilege runtime role check on BOTH instances
    def check_pg_tls_role() -> str:
        info_a = do_verify_pg_tls(container_a)
        info_b = do_verify_pg_tls(container_b)
        return f"A({info_a}); B({info_b})"

    # 2. Existing 8-check smoke test against service-backed setup
    def check_existing_smoke() -> str:
        smoke_results = base_smoke.run_smoke_tests(current_url_a, timeout=timeout)
        failed = [n for n, ok, _ in smoke_results if not ok]
        assert not failed, f"base smoke checks failed on Instance A: {failed}"
        return f"{len(smoke_results)}/{len(smoke_results)} existing HTTP smoke checks passed on Instance A"

    # 3. Cross-instance PostgreSQL session persistence + restart survival
    def check_pg_persistence() -> str:
        nonlocal current_url_a
        created = _create_session(current_url_a, {"X-Forwarded-For": "203.0.113.11"})
        ws1.update(created)

        # Read through Instance B
        st_b, _, raw_b = http_request(
            current_url_b, "GET", "/api/v1/session", headers={"X-Workspace-Key": ws1["key"]}, timeout=timeout
        )
        assert st_b == 200, f"GET /api/v1/session on B expected 200, got {st_b}"
        assert parse_json_obj(raw_b).get("workspace_id") == ws1["id"], "workspace_id mismatch on B"

        # Confirm PostgreSQL row exists and is active (without logging owner hash)
        pg_row = do_query_pg_ws(ws1["id"])
        assert pg_row.get("exists") is True and pg_row.get("revoked") is False, (
            f"unexpected PG workspace row before restart: {pg_row}"
        )

        # Restart Instance A and verify session still resolves through A
        current_url_a = do_restart_a()
        st_a2, _, raw_a2 = http_request(
            current_url_a, "GET", "/api/v1/session", headers={"X-Workspace-Key": ws1["key"]}, timeout=timeout
        )
        assert st_a2 == 200, f"GET /api/v1/session on restarted A expected 200, got {st_a2}"
        assert parse_json_obj(raw_a2).get("workspace_id") == ws1["id"], "workspace_id mismatch after restart"
        return "created on A -> read on B -> PG row confirmed -> survived A restart"

    # 4. Cross-instance revocation & separate workspace isolation
    def check_cross_instance_revocation() -> str:
        assert ws1.get("key"), "prerequisite ws1 missing"
        ws2.update(_create_session(current_url_a, {"X-Forwarded-For": "203.0.113.12"}))
        sessions_to_cleanup.append(ws2)

        # Confirmed deletion through B
        st_del, _, raw_del = http_request(
            current_url_b,
            "DELETE",
            "/api/v1/session",
            headers={
                "X-Workspace-Key": ws1["key"],
                "X-CSRF-Token": ws1["csrf"],
                "Origin": ALLOWED_ORIGIN,
            },
            body={"delete_data": True, "confirm": "DELETE"},
            timeout=timeout,
        )
        assert st_del == 200, f"DELETE /api/v1/session on B expected 200, got {st_del}"
        body = parse_json_obj(raw_del)
        assert body.get("revoked") is True and body.get("data_deleted") is True, "deletion flags mismatch"

        # Reusing ws1 on A must return 401
        st_reuse, _, _ = http_request(
            current_url_a, "GET", "/api/v1/session", headers={"X-Workspace-Key": ws1["key"]}, timeout=timeout
        )
        assert st_reuse == 401, f"revoked key on A expected 401, got {st_reuse}"

        # PG row must reflect revoked state
        pg_row = do_query_pg_ws(ws1["id"])
        assert pg_row.get("exists") is True and pg_row.get("revoked") is True, (
            f"PG workspace row not marked revoked: {pg_row}"
        )

        # Separate synthetic workspace ws2 must remain active on A and B
        for label, url in (("A", current_url_a), ("B", current_url_b)):
            st_ws2, _, raw_ws2 = http_request(
                url, "GET", "/api/v1/session", headers={"X-Workspace-Key": ws2["key"]}, timeout=timeout
            )
            assert st_ws2 == 200, f"separate workspace on {label} expected 200, got {st_ws2}"
            assert parse_json_obj(raw_ws2).get("workspace_id") == ws2["id"], f"ws2 mismatch on {label}"
        return "deleted on B -> 401 on A -> PG revoked=true -> separate workspace unaffected on A & B"

    # 5. Shared Redis (Valkey) sliding-window rate limit across A and B + expiry recovery
    def check_shared_redis_limit() -> str:
        assert session_limit >= 2, "session_limit must be >= 2"
        half_a = (session_limit + 1) // 2
        half_b = session_limit - half_a
        assert half_a < session_limit and half_b < session_limit, "split must keep each instance below limit"

        principal_hdr = {"Origin": ALLOWED_ORIGIN, "X-Forwarded-For": rate_limit_principal}
        for _ in range(half_a):
            sessions_to_cleanup.append(_create_session(current_url_a, {"X-Forwarded-For": rate_limit_principal}))
        for _ in range(half_b):
            sessions_to_cleanup.append(_create_session(current_url_b, {"X-Forwarded-For": rate_limit_principal}))

        # Combined traffic hits limit -> next call on A must return 429 with valid Retry-After
        st_429_a, hdrs_a, _ = http_request(
            current_url_a, "POST", "/api/v1/session", headers=principal_hdr, timeout=timeout
        )
        assert st_429_a == 429, f"expected 429 on A after combined {session_limit} calls, got {st_429_a}"
        retry_a = verify_retry_after_header(hdrs_a, max_window=60)

        # Confirm B also enforces the shared limit immediately
        st_429_b, hdrs_b, _ = http_request(
            current_url_b, "POST", "/api/v1/session", headers=principal_hdr, timeout=timeout
        )
        assert st_429_b == 429, f"expected 429 on B under shared limit, got {st_429_b}"
        verify_retry_after_header(hdrs_b, max_window=60)

        # Wait for sliding-window expiry and confirm recovery
        wait_secs = min(retry_a + 1, 65)
        sleep_fn(wait_secs)
        recovered = _create_session(current_url_b, {"X-Forwarded-For": rate_limit_principal})
        sessions_to_cleanup.append(recovered)
        return (
            f"A({half_a})+B({half_b})={session_limit} -> A=429 (Retry-After={retry_a}s), "
            f"B=429 -> recovered 201 after {wait_secs}s"
        )

    # 6. Redis outage fail-closed (503 on ordinary active session request) and recovery
    def check_redis_outage_and_recovery() -> str:
        assert ws2.get("key"), "prerequisite active ws2 missing"
        # Baseline: ordinary session GET succeeds before outage
        st_pre, _, _ = http_request(
            current_url_a, "GET", "/api/v1/session", headers={"X-Workspace-Key": ws2["key"]}, timeout=timeout
        )
        assert st_pre == 200, f"baseline GET /api/v1/session expected 200, got {st_pre}"

        do_stop_valkey()
        try:
            for label, url in (("A", current_url_a), ("B", current_url_b)):
                st_out, _, _ = http_request(
                    url, "GET", "/api/v1/session", headers={"X-Workspace-Key": ws2["key"]}, timeout=timeout
                )
                assert st_out == 503, (
                    f"expected fail-closed 503 during Valkey outage on {label}, got {st_out}"
                )
        finally:
            do_start_valkey()

        # Wait for both instances to recover to 200 within a bounded deadline
        deadline = time.monotonic() + 30.0
        recovered_a = False
        recovered_b = False
        while time.monotonic() < deadline and not (recovered_a and recovered_b):
            if not recovered_a:
                st_a, _, _ = http_request(
                    current_url_a, "GET", "/api/v1/session", headers={"X-Workspace-Key": ws2["key"]}, timeout=timeout
                )
                recovered_a = st_a == 200
            if not recovered_b:
                st_b, _, _ = http_request(
                    current_url_b, "GET", "/api/v1/session", headers={"X-Workspace-Key": ws2["key"]}, timeout=timeout
                )
                recovered_b = st_b == 200
            if not (recovered_a and recovered_b):
                sleep_fn(1.0)
        assert recovered_a and recovered_b, (
            f"failed to recover after Valkey restart (A={recovered_a}, B={recovered_b})"
        )
        return "Valkey stopped -> A & B returned 503 on GET /api/v1/session -> Valkey restored -> both recovered 200"

    # 7. AI stays disabled with healthy dependencies
    def check_ai_disabled() -> str:
        routes = (
            ("POST", "/api/v1/media"),
            ("POST", "/api/v1/detections"),
            ("POST", "/api/v1/jobs"),
            ("POST", "/api/v1/exports"),
            ("GET", "/api/v1/system/capabilities"),
        )
        for label, url in (("A", current_url_a), ("B", current_url_b)):
            st_h, _, raw_h = http_request(url, "GET", "/api/v1/health", timeout=timeout)
            assert st_h == 200, f"health on {label} expected 200, got {st_h}"
            h = parse_json_obj(raw_h)
            assert h.get("ai_available") is False, f"{label}: ai_available must be false"
            assert h.get("public_release_eligible") is False, (
                f"{label}: public_release_eligible must be false"
            )
            for method, path in routes:
                st_r, _, _ = http_request(url, method, path, timeout=timeout)
                assert st_r == 503, f"{label} {method} {path}: expected 503, got {st_r}"
        return "health ai_available=false, public_release_eligible=false & all 5 processing routes 503 on A & B"

    try:
        run_check("PostgreSQL TLS (verify-full) & runtime role (morphix_app)", check_pg_tls_role)
        run_check("Existing 8-check smoke test (service-backed)", check_existing_smoke)
        run_check("PostgreSQL cross-instance persistence & restart", check_pg_persistence)
        run_check("Cross-instance revocation & workspace isolation", check_cross_instance_revocation)
        run_check("Shared Valkey rate limit (429 + Retry-After + recovery)", check_shared_redis_limit)
        run_check("Valkey outage fail-closed (503) & recovery", check_redis_outage_and_recovery)
        run_check("AI remains disabled with healthy dependencies", check_ai_disabled)
    finally:
        # Best-effort revoke of synthetic test sessions; never print keys.
        for sess in sessions_to_cleanup:
            try:
                http_request(
                    current_url_b,
                    "DELETE",
                    "/api/v1/session",
                    headers={
                        "X-Workspace-Key": sess["key"],
                        "X-CSRF-Token": sess["csrf"],
                        "Origin": ALLOWED_ORIGIN,
                    },
                    body={"delete_data": False},
                    timeout=3.0,
                )
            except (OSError, http.client.HTTPException):
                pass
        sessions_to_cleanup.clear()
        ws1.clear()
        ws2.clear()

    return results


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Multi-instance PostgreSQL + Valkey integration test for Morphix AI control plane"
    )
    parser.add_argument("--url-a", required=True)
    parser.add_argument("--url-b", required=True)
    parser.add_argument("--container-a", required=True)
    parser.add_argument("--container-b", required=True)
    parser.add_argument("--valkey-container", required=True)
    parser.add_argument("--session-limit", type=int, default=3)
    parser.add_argument("--rate-limit-principal", default=DEFAULT_RATE_LIMIT_PRINCIPAL)
    parser.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT)
    args = parser.parse_args(argv)

    results = run_integration_suite(
        url_a=args.url_a,
        url_b=args.url_b,
        container_a=args.container_a,
        container_b=args.container_b,
        valkey_container=args.valkey_container,
        session_limit=args.session_limit,
        rate_limit_principal=args.rate_limit_principal,
        timeout=args.timeout,
    )
    passed = sum(1 for _, ok, _ in results if ok)
    total = len(results)
    print(f"SERVICES_INTEGRATION_SUMMARY: {passed}/{total} checks passed")
    return 0 if passed == total else 1


if __name__ == "__main__":
    raise SystemExit(main())
