"""Standard-library HTTP smoke test for the running Morphix AI control-plane container.

Exercises all required control-plane endpoints over loopback HTTP without installing
extra test dependencies inside the image and without importing application code.
Never prints workspace keys, CSRF tokens, cookies, or sensitive response bodies.
"""

from __future__ import annotations

import argparse
import http.client
import json
import sys
from urllib.parse import urlsplit

ALLOWED_ORIGIN = "https://staging.example.org"
DISALLOWED_ORIGIN = "https://evil.example.org"
DEFAULT_TIMEOUT = 5.0


def _http_request(
    base_url: str,
    method: str,
    path: str,
    *,
    headers: dict[str, str] | None = None,
    body: dict | None = None,
    timeout: float = DEFAULT_TIMEOUT,
) -> tuple[int, str]:
    parsed = urlsplit(base_url)
    if parsed.scheme != "http" or parsed.hostname not in ("127.0.0.1", "localhost"):
        raise ValueError(f"Smoke test only allows loopback HTTP base URL, got: {parsed.scheme}://{parsed.hostname}")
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
        return resp.status, raw
    finally:
        conn.close()


def _parse_json(raw: str) -> dict:
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise AssertionError("Response body is not valid JSON") from exc
    if not isinstance(data, dict):
        raise TypeError("Expected JSON object response")
    return data


def run_smoke_tests(base_url: str, *, timeout: float = DEFAULT_TIMEOUT) -> list[tuple[str, bool, str]]:
    results: list[tuple[str, bool, str]] = []

    def check(name: str, fn) -> None:
        try:
            detail = fn() or "ok"
            results.append((name, True, detail))
            print(f"[PASS] {name}: {detail}")
        except (AssertionError, TypeError, ValueError, OSError, http.client.HTTPException) as exc:
            msg = str(exc) if isinstance(exc, AssertionError) else f"{type(exc).__name__}: {exc}"
            results.append((name, False, msg))
            print(f"[FAIL] {name}: {msg}", file=sys.stderr)

    # Hold session credentials strictly in memory; never print or log them.
    state: dict[str, str] = {}

    def _health_ok() -> str:
        status, raw = _http_request(base_url, "GET", "/api/v1/health", timeout=timeout)
        assert status == 200, f"expected 200, got {status}"
        data = _parse_json(raw)
        expected = {
            "status": "ok",
            "mode": "control_plane",
            "database": "ok",
            "deployment_profile": "public",
            "ai_available": False,
            "public_release_eligible": False,
        }
        for key, want in expected.items():
            got = data.get(key)
            assert got == want, f"{key}: expected {want!r}, got {got!r}"
        return "HTTP 200, ai_available=false, public_release_eligible=false"

    def _health_disallowed_origin() -> str:
        status, _ = _http_request(
            base_url,
            "GET",
            "/api/v1/health",
            headers={"Origin": DISALLOWED_ORIGIN},
            timeout=timeout,
        )
        assert status == 403, f"expected 403, got {status}"
        return "HTTP 403"

    def _session_unauth() -> str:
        status, _ = _http_request(base_url, "GET", "/api/v1/session", timeout=timeout)
        assert status == 401, f"expected 401, got {status}"
        return "HTTP 401"

    def _session_create_and_read() -> str:
        status, raw = _http_request(
            base_url,
            "POST",
            "/api/v1/session",
            headers={"Origin": ALLOWED_ORIGIN},
            timeout=timeout,
        )
        assert status == 201, f"POST /session expected 201, got {status}"
        created = _parse_json(raw)
        ws_key = created.get("workspace_key")
        ws_id = created.get("workspace_id")
        csrf = created.get("csrf_token")
        assert isinstance(ws_key, str) and len(ws_key) == 64, "missing/invalid workspace_key"
        assert isinstance(ws_id, str) and len(ws_id) > 0, "missing workspace_id"
        assert isinstance(csrf, str) and len(csrf) > 0, "missing csrf_token"
        state["key"] = ws_key
        state["csrf"] = csrf
        state["id"] = ws_id

        status2, raw2 = _http_request(
            base_url,
            "GET",
            "/api/v1/session",
            headers={"X-Workspace-Key": ws_key},
            timeout=timeout,
        )
        assert status2 == 200, f"GET /session expected 200, got {status2}"
        info = _parse_json(raw2)
        assert info.get("workspace_id") == ws_id, "workspace_id mismatch"
        return "POST 201 -> GET 200 (workspace_id matched; credentials redacted)"

    def _session_delete_missing_confirm() -> str:
        assert "key" in state and "csrf" in state, "prerequisite session not created"
        status, _ = _http_request(
            base_url,
            "DELETE",
            "/api/v1/session",
            headers={
                "X-Workspace-Key": state["key"],
                "X-CSRF-Token": state["csrf"],
                "Origin": ALLOWED_ORIGIN,
            },
            body={"delete_data": True},
            timeout=timeout,
        )
        assert status == 422, f"expected 422, got {status}"
        return "HTTP 422"

    def _session_delete_confirmed_and_reuse() -> str:
        assert "key" in state and "csrf" in state, "prerequisite session not created"
        status, raw = _http_request(
            base_url,
            "DELETE",
            "/api/v1/session",
            headers={
                "X-Workspace-Key": state["key"],
                "X-CSRF-Token": state["csrf"],
                "Origin": ALLOWED_ORIGIN,
            },
            body={"delete_data": True, "confirm": "DELETE"},
            timeout=timeout,
        )
        assert status == 200, f"DELETE /session expected 200, got {status}"
        deleted = _parse_json(raw)
        assert deleted.get("revoked") is True, f"expected revoked=true, got {deleted.get('revoked')!r}"
        assert deleted.get("data_deleted") is True, (
            f"expected data_deleted=true, got {deleted.get('data_deleted')!r}"
        )

        status2, _ = _http_request(
            base_url,
            "GET",
            "/api/v1/session",
            headers={"X-Workspace-Key": state["key"]},
            timeout=timeout,
        )
        assert status2 == 401, f"reused revoked session expected 401, got {status2}"
        return "DELETE 200 (revoked=true, data_deleted=true) -> reuse 401"

    def _processing_endpoints_503() -> str:
        routes = (
            ("POST", "/api/v1/media"),
            ("POST", "/api/v1/detections"),
            ("POST", "/api/v1/jobs"),
            ("POST", "/api/v1/exports"),
            ("GET", "/api/v1/system/capabilities"),
        )
        for method, path in routes:
            status, _ = _http_request(base_url, method, path, timeout=timeout)
            assert status == 503, f"{method} {path}: expected 503, got {status}"
        return f"all {len(routes)} routes returned HTTP 503"

    def _docs_hidden_404() -> str:
        for path in ("/docs", "/openapi.json"):
            status, _ = _http_request(base_url, "GET", path, timeout=timeout)
            assert status == 404, f"GET {path}: expected 404, got {status}"
        return "/docs and /openapi.json returned HTTP 404"

    check("GET /api/v1/health", _health_ok)
    check("GET /api/v1/health (disallowed Origin)", _health_disallowed_origin)
    check("GET /api/v1/session (unauthenticated)", _session_unauth)
    check("POST/GET /api/v1/session lifecycle", _session_create_and_read)
    check("DELETE /api/v1/session (missing confirm)", _session_delete_missing_confirm)
    check("DELETE /api/v1/session (confirmed + reuse)", _session_delete_confirmed_and_reuse)
    check("Processing routes fail-closed (503)", _processing_endpoints_503)
    check("Root docs paths hidden (404)", _docs_hidden_404)

    state.clear()
    return results


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="HTTP smoke test for Morphix AI control-plane container")
    parser.add_argument("--base-url", required=True, help="Loopback HTTP base URL, e.g. http://127.0.0.1:12345")
    parser.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT, help="Per-request timeout in seconds")
    args = parser.parse_args(argv)

    results = run_smoke_tests(args.base_url.rstrip("/"), timeout=args.timeout)
    passed = sum(1 for _, ok, _ in results if ok)
    total = len(results)
    print(f"SMOKE_SUMMARY: {passed}/{total} checks passed")
    return 0 if passed == total else 1


if __name__ == "__main__":
    raise SystemExit(main())
