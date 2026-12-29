"""Full-stack HTTPS integration test from real Nginx frontend to dual real control-plane replicas.

Proves the real packaged HTTPS path:
  internal strict-CA HTTPS client (UID 10001)
    -> real packaged Nginx frontend container (UID 101, unmodified deploy/nginx.conf, read-only TLS)
      -> real control-plane replicas `backend-1:8000` and `backend-2:8000` (UID 10001)
        -> PostgreSQL 16 (TLS verify-full, Schema 31, least-privilege `morphix_app`)
        -> Valkey 8 (authenticated, fail-closed shared rate limiting)

Scenarios verified strictly through `https://frontend:8443` (plus HTTP `8080` redirect):
  1. UI & API routing (HTTP->HTTPS redirect, SPA HTML/JS/CSS, deep link, `/api/v1/health`,
     missing API route returns JSON 404 rather than SPA HTML)
  2. Request boundaries (allowed origin 200, disallowed synthetic origin 403, unauth session 401)
  3. Frontend session contract (`credentials: "omit"` header auth, `X-Workspace-Key`, `X-CSRF-Token`,
     session read hides raw workspace key)
  4. Replica evidence (isolating `backend-1` and `backend-2` in turn through Nginx proves both serve
     the same session without inferring from request order)
  5. Cookie & deletion policy (Secure/HttpOnly/SameSite=strict/Path=/api/v1 cookie check, cookie-only
     mutation without CSRF -> 403, `delete_data=true` missing confirm -> 422 preserving session,
     confirmed `"DELETE"` -> 200, revoked key 401 across both replicas while second workspace stays 200)
  6. Shared limits & recovery (deterministic session budget -> 429 + valid `Retry-After` -> recovery 201;
     Valkey outage -> JSON 503 on protected read -> Valkey restore -> 200)
  7. Disabled processing (all 5 `/api/v1/` AI/media prefixes return JSON 503; health stays AI-disabled)

Standard library only (Python 3.11+). Never prints credentials, workspace keys, CSRF tokens,
cookie values, or private keys. Supports `--static-only` (Docker-free) and live container mode.
"""

from __future__ import annotations

import argparse
import base64
import contextlib
import dataclasses
import http.client
import ipaddress
import json
import os
import re
import secrets
import shutil
import ssl
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

SCRIPTS_DIR = Path(__file__).resolve().parent
REPO_ROOT = SCRIPTS_DIR.parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import run_control_plane_services_test as svc_orch
import test_control_plane_services as svc_tests
import verify_frontend_docker as fe_docker

RUN_ID_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9._-]{0,47}$")
ALLOWED_ORIGIN = "https://frontend:8443"
DISALLOWED_ORIGIN = "https://disallowed.example.invalid"
DEFAULT_HTTP_TIMEOUT = 12.0
NGINX_FAIL_TIMEOUT_WAIT = 11.0
EXPECTED_NGINX_UID = 101
EXPECTED_API_UID = 10001
DEFAULT_BROWSER_TIMEOUT = 300
BROWSER_VERIFY_DIR_REL = Path("scripts") / "browser_https_verify"
BROWSER_JSON_PREFIX = "BROWSER_VERIFY_JSON="
EXPECTED_BROWSER_VIEWPORTS: tuple[str, ...] = ("1280x800", "375x812")
EXPECTED_BROWSER_CASES_PER_VIEWPORT = 7
EXPECTED_BROWSER_TOTAL_CASES = (
    len(EXPECTED_BROWSER_VIEWPORTS) * EXPECTED_BROWSER_CASES_PER_VIEWPORT + 1
)

DISABLED_AI_ROUTES: tuple[tuple[str, str], ...] = (
    ("POST", "/api/v1/media"),
    ("POST", "/api/v1/detections"),
    ("POST", "/api/v1/jobs"),
    ("POST", "/api/v1/exports"),
    ("GET", "/api/v1/system/capabilities"),
)


@dataclasses.dataclass
class HttpResponse:
    status: int
    headers: dict[str, str]
    set_cookies: list[str]
    body: bytes


@dataclasses.dataclass
class ResourceInventory:
    """Tracks ONLY disposable resources created by this run."""

    containers: list[str] = dataclasses.field(default_factory=list)
    images: list[str] = dataclasses.field(default_factory=list)
    volumes: list[str] = dataclasses.field(default_factory=list)
    networks: list[str] = dataclasses.field(default_factory=list)
    temp_dirs: list[Path] = dataclasses.field(default_factory=list)


def validate_run_id(run_id: str) -> str:
    if not isinstance(run_id, str) or not RUN_ID_RE.fullmatch(run_id):
        raise ValueError(
            "Invalid --run-id: must be 1-48 chars starting with alphanumeric using [a-zA-Z0-9._-]"
        )
    return run_id


def validate_session_limit(limit: int) -> int:
    if not isinstance(limit, int) or isinstance(limit, bool) or limit < 2 or limit > 30:
        raise ValueError("Invalid --session-limit: must be an integer between 2 and 30")
    return limit


def validate_browser_timeout(timeout_seconds: int) -> int:
    if (
        not isinstance(timeout_seconds, int)
        or isinstance(timeout_seconds, bool)
        or timeout_seconds < 30
        or timeout_seconds > 900
    ):
        raise ValueError("Invalid --browser-timeout: must be an integer between 30 and 900 seconds")
    return timeout_seconds


def validate_browser_runner_inputs(repo_root: Path) -> dict[str, Any]:
    """Docker-free verification of the isolated headless browser runner package."""
    runner_dir = repo_root / BROWSER_VERIFY_DIR_REL
    required = (
        "Dockerfile",
        "Dockerfile.dockerignore",
        "package.json",
        "package-lock.json",
        "seccomp_profile.json",
        "studio_browser_verify.mjs",
        "studio_browser_verify.test.mjs",
    )
    missing = [name for name in required if not (runner_dir / name).is_file()]
    if missing:
        raise AssertionError(
            "Missing isolated browser verifier file(s): " + ", ".join(missing)
        )

    dockerfile_text = (runner_dir / "Dockerfile").read_text(encoding="utf-8")
    if "@sha256:" not in dockerfile_text:
        raise AssertionError("Browser runner Dockerfile must pin base image with @sha256 digest")
    if "USER pwuser" not in dockerfile_text:
        raise AssertionError("Browser runner Dockerfile must run as non-root USER pwuser")
    if "--no-sandbox" in dockerfile_text or "ignoreHTTPSErrors" in dockerfile_text:
        raise AssertionError("Browser runner Dockerfile must not disable TLS or sandboxing")

    ignore_rules = [
        ln.strip()
        for ln in (runner_dir / "Dockerfile.dockerignore").read_text(encoding="utf-8").splitlines()
        if ln.strip() and not ln.strip().startswith("#")
    ]
    if not ignore_rules or ignore_rules[0] != "*":
        raise AssertionError("Browser runner Dockerfile.dockerignore must start with '*'")

    pkg = json.loads((runner_dir / "package.json").read_text(encoding="utf-8"))
    pw_ver = pkg.get("dependencies", {}).get("playwright-core")
    if not isinstance(pw_ver, str) or not re.fullmatch(r"\d+\.\d+\.\d+", pw_ver):
        raise AssertionError(
            f"Browser runner package.json must pin exact playwright-core version, got {pw_ver!r}"
        )
    if (
        "playwright-core install --with-deps chromium" not in dockerfile_text
        and f":v{pw_ver}-" not in dockerfile_text
    ):
        raise AssertionError(
            f"Browser runner Dockerfile must install Chromium via playwright-core or match Playwright tag {pw_ver}"
        )
    if "libnss3-tools" not in dockerfile_text:
        raise AssertionError("Browser runner Dockerfile must install libnss3-tools for disposable NSS CA trust")

    lock_data = json.loads((runner_dir / "package-lock.json").read_text(encoding="utf-8"))
    lock_pw = lock_data.get("packages", {}).get("node_modules/playwright-core", {}).get("version")
    if lock_pw != pw_ver:
        raise AssertionError(
            f"Browser runner package-lock.json playwright-core version ({lock_pw!r}) != {pw_ver!r}"
        )

    seccomp = json.loads((runner_dir / "seccomp_profile.json").read_text(encoding="utf-8"))
    if "defaultAction" not in seccomp or not isinstance(seccomp.get("syscalls"), list):
        raise AssertionError("Browser runner seccomp_profile.json is malformed")

    script_text = (runner_dir / "studio_browser_verify.mjs").read_text(encoding="utf-8")
    if "ignoreHTTPSErrors: true" in script_text or "--no-sandbox" in script_text:
        raise AssertionError("Browser verifier script must never disable TLS checks or sandboxing")

    return {
        "runner_files": len(required),
        "playwright_core_version": pw_ver,
    }


def parse_browser_verify_summary(stdout: str) -> dict[str, Any]:
    """Extract and validate structured JSON summary from studio_browser_verify.mjs output."""
    summary_line = None
    for raw in stdout.splitlines():
        if raw.startswith(BROWSER_JSON_PREFIX):
            summary_line = raw[len(BROWSER_JSON_PREFIX) :].strip()
    if not summary_line:
        raise AssertionError("Browser runner output missing structured BROWSER_VERIFY_JSON summary")
    try:
        data = json.loads(summary_line)
    except json.JSONDecodeError as exc:
        raise AssertionError("Browser runner emitted invalid BROWSER_VERIFY_JSON payload") from exc
    if not isinstance(data, dict):
        raise TypeError("Browser runner summary payload must be a JSON object")

    total = data.get("totalCases")
    passed = data.get("passedCases")
    failed = data.get("failedCases")
    if not isinstance(total, int) or total <= 0:
        raise AssertionError(
            f"Requested browser run executed zero cases (totalCases={total!r}); refusing silent skip"
        )
    if not isinstance(passed, int) or not isinstance(failed, int) or passed + failed != total:
        raise AssertionError(
            f"Inconsistent browser case counts: passed={passed!r}, failed={failed!r}, total={total!r}"
        )
    if data.get("tlsNegativePassed") is not True:
        raise AssertionError("Browser runner did not confirm negative TLS rejection without test CA")
    if data.get("sandboxEnforced") is not True:
        raise AssertionError("Browser runner did not confirm Chromium sandbox enforcement")
    if data.get("uid") == 0:
        raise AssertionError("Browser runner reported forbidden root UID 0")
    viewports = data.get("viewports")
    if viewports is not None and not isinstance(viewports, list):
        raise AssertionError("Browser runner summary 'viewports' must be a list")

    if data.get("passed") is True:
        if failed != 0 or total != EXPECTED_BROWSER_TOTAL_CASES or passed != EXPECTED_BROWSER_TOTAL_CASES:
            raise AssertionError(
                f"Browser runner claimed passed=True with incomplete totals "
                f"(passed={passed}, failed={failed}, total={total}, expected={EXPECTED_BROWSER_TOTAL_CASES})"
            )
        if not isinstance(viewports, list):
            raise AssertionError("Browser runner claimed passed=True without viewport results")
        by_vp: dict[str, dict[str, Any]] = {}
        for vp_entry in viewports:
            if not isinstance(vp_entry, dict) or not isinstance(vp_entry.get("viewport"), str):
                raise TypeError("Browser runner emitted malformed viewport entry")
            by_vp[vp_entry["viewport"]] = vp_entry
        for req_vp in EXPECTED_BROWSER_VIEWPORTS:
            if req_vp not in by_vp:
                raise AssertionError(f"Browser runner missing required viewport '{req_vp}'")
            cases = by_vp[req_vp].get("cases")
            if not isinstance(cases, list) or len(cases) != EXPECTED_BROWSER_CASES_PER_VIEWPORT:
                got_n = len(cases) if isinstance(cases, list) else repr(cases)
                raise AssertionError(
                    f"Browser runner viewport '{req_vp}' executed {got_n} cases "
                    f"(expected {EXPECTED_BROWSER_CASES_PER_VIEWPORT})"
                )
            if not all(isinstance(c, dict) and c.get("passed") is True for c in cases):
                raise AssertionError(
                    f"Browser runner viewport '{req_vp}' reported passing summary despite non-passing case"
                )
    return data


def run_browser_verification_container(
    *,
    repo_root: Path,
    run_id: str,
    net_name: str,
    browser_ip: str,
    client_ca_dir: Path,
    inv: ResourceInventory,
    timeout_seconds: int = DEFAULT_BROWSER_TIMEOUT,
    secrets_to_hide: tuple[str, ...] = (),
    run_fn: Callable[..., subprocess.CompletedProcess] = subprocess.run,
) -> dict[str, Any]:
    """Build and execute the isolated non-root Playwright HTTPS browser verifier on `net_name`."""
    ca_file = client_ca_dir / "ca.crt"
    if not ca_file.is_file():
        raise RuntimeError(f"Missing public test CA certificate for browser verification: {ca_file}")
    if any(p.suffix.lower() == ".key" for p in client_ca_dir.iterdir()):
        raise RuntimeError("Private key material detected inside browser CA mount directory")

    runner_dir = repo_root / BROWSER_VERIFY_DIR_REL
    seccomp_path = runner_dir / "seccomp_profile.json"
    if not seccomp_path.is_file():
        raise RuntimeError(f"Missing browser runner seccomp profile: {seccomp_path}")

    img_browser = f"morphix-fs-browser:{run_id}"
    c_browser = f"morphix-fs-browser-{run_id}"

    build_env = os.environ.copy()
    build_env["DOCKER_BUILDKIT"] = "1"
    inv.images.append(img_browser)
    build_timeout = 600
    try:
        build_proc = run_fn(
            [
                "docker",
                "build",
                "-f",
                str(runner_dir / "Dockerfile"),
                "-t",
                img_browser,
                str(runner_dir),
            ],
            cwd=repo_root,
            env=build_env,
            capture_output=True,
            text=True,
            timeout=build_timeout,
            check=False,
        )
    except subprocess.TimeoutExpired:
        raise RuntimeError(
            f"docker build browser verifier image timed out after {build_timeout}s"
        ) from None
    if build_proc.returncode != 0:
        detail = redact_output(build_proc.stderr or build_proc.stdout, secrets_to_hide)
        raise RuntimeError(
            f"docker build browser verifier image failed (exit={build_proc.returncode}): {detail}"
        )

    inv.containers.append(c_browser)
    cmd = [
        "docker",
        "run",
        "--name",
        c_browser,
        "--network",
        net_name,
        "--ip",
        browser_ip,
        "--shm-size=1g",
        "--read-only",
        "--tmpfs",
        "/tmp:size=512m,nosuid,nodev",
        "--security-opt",
        "no-new-privileges:true",
        "--security-opt",
        f"seccomp={seccomp_path}",
        "-v",
        f"{client_ca_dir}:/etc/morphix/test-ca:ro",
        img_browser,
        "--origin",
        ALLOWED_ORIGIN,
        "--ca-cert",
        "/etc/morphix/test-ca/ca.crt",
        "--run-id",
        run_id,
    ]
    try:
        proc = run_fn(
            cmd,
            cwd=repo_root,
            capture_output=True,
            text=True,
            timeout=timeout_seconds,
            check=False,
        )
    except subprocess.TimeoutExpired:
        raise RuntimeError(
            f"Packaged HTTPS browser verification timed out after {timeout_seconds}s"
        ) from None

    # Emit sanitized runner output lines without exposing raw secrets
    for line in (proc.stdout or "").splitlines():
        if line.startswith(BROWSER_JSON_PREFIX):
            continue
        if line.strip():
            print(redact_output(line, secrets_to_hide))

    parsed_summary: dict[str, Any] | None = None
    with contextlib.suppress(AssertionError, TypeError):
        parsed_summary = parse_browser_verify_summary(proc.stdout or "")
    if parsed_summary is not None:
        print(
            f"FULL_STACK_HTTPS_BROWSER_SUMMARY: "
            f"{parsed_summary['passedCases']}/{parsed_summary['totalCases']} browser cases passed "
            f"(playwright-core={parsed_summary.get('playwrightVersion')}, "
            f"chromium={parsed_summary.get('chromiumVersion')}, "
            f"uid={parsed_summary.get('uid')})"
        )
        for vp in parsed_summary.get("viewports", []):
            print(
                f"BROWSER_ROUTE_TABLE[{vp['viewport']}][primary]="
                f"{json.dumps(vp.get('routeTablePrimary', []))}"
            )
            print(
                f"BROWSER_ROUTE_TABLE[{vp['viewport']}][isolated]="
                f"{json.dumps(vp.get('routeTableIsolated', []))}"
            )

    if proc.returncode != 0:
        detail = redact_output(proc.stderr or proc.stdout, secrets_to_hide)
        raise RuntimeError(
            f"Packaged HTTPS browser verification failed (exit={proc.returncode}): {detail}"
        )

    summary = parsed_summary if parsed_summary is not None else parse_browser_verify_summary(proc.stdout or "")
    if not summary.get("passed"):
        raise AssertionError(
            f"Browser verifier reported failure: {summary.get('passedCases')}/{summary.get('totalCases')} passed"
        )
    return summary


def redact_output(text: str | None, extra_secrets: tuple[str, ...] = ()) -> str:
    """Redact PEM markers, DSN passwords, cookie/key/CSRF tokens, and 64-hex secrets."""
    if not text:
        return "no diagnostic output"
    cleaned: list[str] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        if "PRIVATE KEY" in line or "CERTIFICATE" in line:
            cleaned.append("[REDACTED_PEM]")
            continue
        line = re.sub(r"(://[^:/@\s]+:)[^@\s]+(@)", r"\1[REDACTED]\2", line)
        line = re.sub(r"(?i)(morphix_ws=)[^;\s,]+", r"\1[REDACTED]", line)
        line = re.sub(r"(?i)(x-workspace-key[\"':=\s]+)[^\s\"',;}]+", r"\1[REDACTED]", line)
        line = re.sub(r"(?i)(x-csrf-token[\"':=\s]+)[^\s\"',;}]+", r"\1[REDACTED]", line)
        line = re.sub(r"\b[0-9a-fA-F]{64}\b", "[REDACTED_HEX]", line)
        for sec in extra_secrets:
            if sec:
                line = line.replace(sec, "[REDACTED]")
        cleaned.append(line)
    summary = cleaned[-1] if cleaned else "no diagnostic output"
    if len(summary) > 260:
        summary = summary[:257] + "..."
    return summary


def looks_like_html(body: bytes) -> bool:
    head = body[:256].lstrip().lower()
    return head.startswith((b"<!doctype html", b"<html", b"<head"))


def parse_json_response(
    resp: HttpResponse,
    *,
    expected_status: int | tuple[int, ...],
    context: str,
) -> dict[str, Any]:
    allowed = (expected_status,) if isinstance(expected_status, int) else expected_status
    ct = resp.headers.get("content-type", "").lower()
    if looks_like_html(resp.body):
        raise AssertionError(
            f"{context}: received HTML fallback/error page instead of API JSON "
            f"(status={resp.status}, content-type={ct!r})"
        )
    if resp.status not in allowed:
        raise AssertionError(
            f"{context}: expected HTTP {allowed}, got {resp.status} (content-type={ct!r})"
        )
    if "application/json" not in ct:
        raise AssertionError(
            f"{context}: expected application/json Content-Type, got {ct!r}"
        )
    try:
        data = json.loads(resp.body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise AssertionError(f"{context}: response body is not valid JSON") from exc
    if not isinstance(data, dict):
        raise TypeError(f"{context}: expected JSON object payload")
    return data


def assert_secure_session_cookie(set_cookies: list[str], *, cookie_name: str = "morphix_ws") -> str:
    """Validate Set-Cookie attributes and return the raw cookie value (never log it)."""
    matched = [c for c in set_cookies if c.lstrip().startswith(f"{cookie_name}=")]
    if not matched:
        raise AssertionError(f"Missing Set-Cookie header for {cookie_name}")
    raw_header = matched[-1]
    parts = [p.strip() for p in raw_header.split(";") if p.strip()]
    first = parts[0]
    _, _, val = first.partition("=")
    if not re.fullmatch(r"[a-f0-9]{64}", val):
        raise AssertionError(f"Set-Cookie {cookie_name} value is not a 64-hex session key")

    attrs_lower = {p.lower() for p in parts[1:]}
    attr_kv: dict[str, str] = {}
    for p in parts[1:]:
        if "=" in p:
            k, _, v = p.partition("=")
            attr_kv[k.strip().lower()] = v.strip().lower()

    if "httponly" not in attrs_lower:
        raise AssertionError("Session cookie missing HttpOnly attribute")
    if "secure" not in attrs_lower:
        raise AssertionError("Session cookie missing Secure attribute")
    if attr_kv.get("samesite") != "strict":
        raise AssertionError(
            f"Session cookie expected SameSite=strict, got {attr_kv.get('samesite')!r}"
        )
    if attr_kv.get("path") != "/api/v1":
        raise AssertionError(f"Session cookie expected Path=/api/v1, got {attr_kv.get('path')!r}")
    return val


def validate_static_stack(repo_root: Path, *, include_browser: bool = False) -> dict[str, Any]:
    """Docker-free verification of all tracked files required for the full-stack HTTPS test."""
    fe_sources = fe_docker.validate_dockerfile_inputs(repo_root, require_git_tracked=True)
    cp_df = repo_root / "deploy" / "Dockerfile.control-plane"
    if not cp_df.is_file():
        raise AssertionError("Missing deploy/Dockerfile.control-plane")
    cp_sources = fe_docker.parse_dockerfile_copy_sources(cp_df.read_text(encoding="utf-8"))
    if not cp_sources:
        raise AssertionError("No host COPY sources found in deploy/Dockerfile.control-plane")
    for src in cp_sources:
        if not fe_docker._path_exists_exact_case(repo_root, src):
            raise AssertionError(f"Missing control-plane COPY input: {src}")
    cp_ignore = repo_root / "deploy" / "Dockerfile.control-plane.dockerignore"
    if not cp_ignore.is_file():
        raise AssertionError("Missing deploy/Dockerfile.control-plane.dockerignore")
    cp_rules = [
        ln.strip()
        for ln in cp_ignore.read_text(encoding="utf-8").splitlines()
        if ln.strip() and not ln.strip().startswith("#")
    ]
    if not cp_rules or cp_rules[0] != "*":
        raise AssertionError("deploy/Dockerfile.control-plane.dockerignore must start with '*'")
    required_files = (
        "deploy/Dockerfile.frontend",
        "deploy/Dockerfile.frontend.dockerignore",
        "deploy/Dockerfile.control-plane",
        "deploy/Dockerfile.control-plane.dockerignore",
        "deploy/Dockerfile.postgres",
        "deploy/Dockerfile.valkey",
        "deploy/nginx.conf",
        "deploy/postgres-init-roles.sh",
        "backend/requirements-control-plane.txt",
        "backend/app/control_plane.py",
        "backend/app/models/postgres_schema.sql",
        "src/api/client.js",
    )
    missing = [rel for rel in required_files if not (repo_root / rel).is_file()]
    if missing:
        raise AssertionError("Missing required full-stack files: " + ", ".join(missing))

    nginx_text = (repo_root / "deploy" / "nginx.conf").read_text(encoding="utf-8")
    for required_token in (
        "server backend-1:8000",
        "server backend-2:8000",
        "return 301 https://$host:8443$request_uri;",
        "listen 8443 ssl;",
        "ssl_certificate     /etc/nginx/certs/staging.crt;",
        "ssl_certificate_key /etc/nginx/certs/staging.key;",
        "location /api/v1/",
        "proxy_pass http://morphix_api/api/v1/;",
        "proxy_set_header Host $http_host;",
        "proxy_set_header X-Forwarded-For $remote_addr;",
        "try_files $uri $uri/ /index.html;",
    ):
        if required_token not in nginx_text:
            raise AssertionError(f"deploy/nginx.conf missing expected directive: {required_token}")

    result: dict[str, Any] = {
        "frontend_copy_inputs": len(fe_sources),
        "control_plane_copy_inputs": len(cp_sources),
        "required_files": len(required_files),
    }
    if include_browser:
        result["browser_runner"] = validate_browser_runner_inputs(repo_root)
    return result


def _check_required_tools() -> None:
    missing = [tool for tool in ("docker", "openssl") if shutil.which(tool) is None]
    if missing:
        raise RuntimeError(
            f"Live full-stack HTTPS test requires missing system tool(s): {', '.join(missing)}"
        )
    chk = subprocess.run(
        ["docker", "info"],
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )
    if chk.returncode != 0:
        raise RuntimeError(
            f"Docker daemon is not reachable (exit={chk.returncode}): {redact_output(chk.stderr)}"
        )


def _run_cmd(
    cmd: list[str],
    *,
    timeout: int = 180,
    cwd: Path | None = None,
    env: dict[str, str] | None = None,
    label: str = "command",
    secrets_to_hide: tuple[str, ...] = (),
) -> str:
    try:
        proc = subprocess.run(
            cmd,
            cwd=cwd,
            env=env,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=True,
        )
        return proc.stdout
    except subprocess.CalledProcessError as exc:
        detail = redact_output(exc.stderr or exc.stdout, secrets_to_hide)
        raise RuntimeError(f"{label} failed (exit={exc.returncode}): {detail}") from None
    except subprocess.TimeoutExpired:
        raise RuntimeError(f"{label} timed out after {timeout}s") from None


def choose_unused_subnet(used_cidrs: set[str] | None = None) -> tuple[str, str]:
    """Pick an unused /24 subnet in 172.30.X.0/24 and return (cidr, prefix_3_octets)."""
    existing: set[str] = set(used_cidrs or ())
    if used_cidrs is None:
        out = _run_cmd(
            ["docker", "network", "ls", "-q"],
            timeout=15,
            label="list docker networks",
        )
        net_ids = [ln.strip() for ln in out.splitlines() if ln.strip()]
        if net_ids:
            insp = _run_cmd(
                [
                    "docker",
                    "network",
                    "inspect",
                    "--format",
                    "{{range .IPAM.Config}}{{.Subnet}} {{end}}",
                    *net_ids,
                ],
                timeout=20,
                label="inspect existing docker subnets",
            )
            for tok in insp.split():
                existing.add(tok.strip())

    used_nets = []
    for raw in existing:
        try:
            used_nets.append(ipaddress.ip_network(raw, strict=False))
        except ValueError:
            continue

    for octet in range(40, 240):
        cand = ipaddress.ip_network(f"172.30.{octet}.0/24")
        if not any(cand.overlaps(u) for u in used_nets):
            return str(cand), f"172.30.{octet}"
    raise RuntimeError("No free /24 subnet available in 172.30.40.0/24 - 172.30.239.0/24")


def generate_frontend_tls_bundle(cert_dir: Path, *, hostname: str = "frontend") -> tuple[Path, Path, Path]:
    """Generate short-lived (1-day) test CA and leaf cert with SAN matching `hostname`."""
    cert_dir.mkdir(parents=True, exist_ok=True)
    if os.name != "nt":
        os.chmod(cert_dir, 0o700)

    ca_key = cert_dir / "ca.key"
    ca_crt = cert_dir / "ca.crt"
    leaf_key = cert_dir / "staging.key"
    leaf_csr = cert_dir / "staging.csr"
    leaf_crt = cert_dir / "staging.crt"
    ext_cfg = cert_dir / "leaf.ext"

    ext_cfg.write_text(
        "basicConstraints=CA:FALSE\n"
        "keyUsage=digitalSignature,keyEncipherment\n"
        "extendedKeyUsage=serverAuth\n"
        f"subjectAltName=DNS:{hostname},DNS:localhost,IP:127.0.0.1\n",
        encoding="utf-8",
    )

    _run_cmd(
        [
            "openssl",
            "req",
            "-x509",
            "-newkey",
            "rsa:2048",
            "-nodes",
            "-days",
            "1",
            "-subj",
            "/CN=Morphix Full-Stack CI Test CA",
            "-addext",
            "basicConstraints=critical,CA:TRUE",
            "-keyout",
            str(ca_key),
            "-out",
            str(ca_crt),
        ],
        timeout=30,
        label="openssl generate frontend test CA",
    )
    _run_cmd(
        [
            "openssl",
            "req",
            "-newkey",
            "rsa:2048",
            "-nodes",
            "-subj",
            f"/CN={hostname}",
            "-keyout",
            str(leaf_key),
            "-out",
            str(leaf_csr),
        ],
        timeout=30,
        label="openssl generate frontend leaf CSR",
    )
    _run_cmd(
        [
            "openssl",
            "x509",
            "-req",
            "-in",
            str(leaf_csr),
            "-CA",
            str(ca_crt),
            "-CAkey",
            str(ca_key),
            "-CAcreateserial",
            "-days",
            "1",
            "-extfile",
            str(ext_cfg),
            "-out",
            str(leaf_crt),
        ],
        timeout=30,
        label="openssl sign frontend leaf cert",
    )
    if os.name != "nt":
        os.chmod(leaf_key, 0o600)
        os.chmod(ca_key, 0o600)
        os.chmod(ca_crt, 0o644)
    return ca_crt, leaf_crt, leaf_key


def build_full_stack_api_env(
    *,
    pg_app_pass: str,
    valkey_pass: str,
    nginx_ip: str,
    origin: str = ALLOWED_ORIGIN,
    allowed_hosts: tuple[str, ...] = ("127.0.0.1", "localhost", "frontend"),
    session_limit: int = 4,
    global_limit: int = 300,
) -> list[str]:
    pairs = {
        "MORPHIX_DEPLOYMENT_PROFILE": "public",
        "MORPHIX_ORIGINS": json.dumps([origin]),
        "MORPHIX_ALLOWED_HOSTS": json.dumps(list(allowed_hosts)),
        "MORPHIX_TRUSTED_PROXIES": json.dumps([nginx_ip]),
        "MORPHIX_STRICT_SESSIONS": "true",
        "MORPHIX_SESSION_COOKIE_ENABLED": "true",
        "MORPHIX_SESSION_COOKIE_SECURE": "true",
        "MORPHIX_SESSION_COOKIE_SAMESITE": "strict",
        "MORPHIX_PUBLIC_AI_ENABLED": "false",
        "MORPHIX_WORKER_MODE": "external",
        "MORPHIX_DATABASE_URL": (
            f"postgresql://morphix_app:{pg_app_pass}@postgres:5432/morphix"
            "?sslmode=verify-full&sslrootcert=/etc/morphix/certs/ca.crt"
        ),
        "MORPHIX_RATE_LIMIT_ENABLED": "true",
        "MORPHIX_RATE_LIMIT_BACKEND": "redis",
        "MORPHIX_REDIS_URL": f"redis://:{valkey_pass}@valkey:6379/0",
        "MORPHIX_RATE_LIMIT_FAIL_CLOSED": "true",
        "MORPHIX_RATE_LIMIT_REQUESTS_PER_MIN": str(global_limit),
        "MORPHIX_RATE_LIMIT_SESSIONS_PER_MIN": str(session_limit),
    }
    args: list[str] = []
    for k, v in pairs.items():
        args.extend(["-e", f"{k}={v}"])
    return args


def perform_direct_request(
    *,
    host: str,
    port: int,
    method: str,
    path: str,
    use_https: bool = True,
    ca_file: str | None = None,
    headers: dict[str, str] | None = None,
    body_bytes: bytes | None = None,
    timeout: float = DEFAULT_HTTP_TIMEOUT,
) -> HttpResponse:
    """Execute one bounded HTTP or strict-CA HTTPS request (never follows redirects)."""
    if use_https:
        if not ca_file:
            raise ValueError("Strict CA file is required for HTTPS requests")
        ctx = ssl.create_default_context(cafile=ca_file)
        ctx.check_hostname = True
        ctx.verify_mode = ssl.CERT_REQUIRED
        conn: http.client.HTTPConnection = http.client.HTTPSConnection(
            host, port, timeout=timeout, context=ctx
        )
    else:
        conn = http.client.HTTPConnection(host, port, timeout=timeout)

    req_headers = dict(headers or {})
    try:
        conn.request(method, path, body=body_bytes, headers=req_headers)
        resp = conn.getresponse()
        raw_body = resp.read()
        raw_hdrs = resp.getheaders()
        hdr_map: dict[str, str] = {}
        set_cookies: list[str] = []
        for k, v in raw_hdrs:
            kl = k.lower()
            if kl == "set-cookie":
                set_cookies.append(v)
            hdr_map[kl] = v
        return HttpResponse(
            status=resp.status,
            headers=hdr_map,
            set_cookies=set_cookies,
            body=raw_body,
        )
    finally:
        conn.close()


def _internal_fetch_stdin() -> int:
    """Entrypoint run inside the internal client container; reads JSON request from stdin."""
    spec = json.loads(sys.stdin.read())
    body_b64 = spec.get("body_b64")
    body_bytes = base64.b64decode(body_b64) if body_b64 is not None else None
    resp = perform_direct_request(
        host=spec["host"],
        port=int(spec["port"]),
        method=spec["method"],
        path=spec["path"],
        use_https=bool(spec.get("use_https", True)),
        ca_file=spec.get("ca_file"),
        headers=spec.get("headers") or {},
        body_bytes=body_bytes,
        timeout=float(spec.get("timeout", DEFAULT_HTTP_TIMEOUT)),
    )
    out = {
        "status": resp.status,
        "headers": resp.headers,
        "set_cookies": resp.set_cookies,
        "body_b64": base64.b64encode(resp.body).decode("ascii"),
    }
    sys.stdout.write(json.dumps(out))
    return 0


def make_container_requester(
    client_container: str,
    *,
    ca_file_in_container: str = "/etc/morphix/test-ca/ca.crt",
    secrets_to_hide_fn: Callable[[], tuple[str, ...]] = lambda: (),
) -> Callable[..., HttpResponse]:
    """Return a requester that executes strict-CA HTTPS calls from inside `client_container`."""

    def _request(
        method: str,
        path: str,
        *,
        headers: dict[str, str] | None = None,
        json_body: dict[str, Any] | None = None,
        use_https: bool = True,
        port: int | None = None,
        host: str = "frontend",
        timeout: float = DEFAULT_HTTP_TIMEOUT,
    ) -> HttpResponse:
        req_headers = dict(headers or {})
        body_bytes: bytes | None = None
        if json_body is not None:
            body_bytes = json.dumps(json_body).encode("utf-8")
            req_headers.setdefault("Content-Type", "application/json")
        target_port = port if port is not None else (8443 if use_https else 8080)
        payload = json.dumps(
            {
                "host": host,
                "port": target_port,
                "method": method,
                "path": path,
                "use_https": use_https,
                "ca_file": ca_file_in_container if use_https else None,
                "headers": req_headers,
                "body_b64": (
                    base64.b64encode(body_bytes).decode("ascii")
                    if body_bytes is not None
                    else None
                ),
                "timeout": timeout,
            }
        )
        try:
            proc = subprocess.run(
                [
                    "docker",
                    "exec",
                    "-i",
                    client_container,
                    "python",
                    "-B",
                    "/opt/verify/verify_full_stack_https.py",
                    "--internal-fetch",
                ],
                input=payload,
                capture_output=True,
                text=True,
                timeout=max(20, int(timeout) + 10),
                check=True,
            )
        except subprocess.CalledProcessError as exc:
            detail = redact_output(exc.stderr or exc.stdout, secrets_to_hide_fn())
            raise RuntimeError(
                f"Internal client request {method} {path} failed (exit={exc.returncode}): {detail}"
            ) from None
        except subprocess.TimeoutExpired:
            raise RuntimeError(f"Internal client request {method} {path} timed out") from None

        raw = json.loads(proc.stdout)
        return HttpResponse(
            status=int(raw["status"]),
            headers=dict(raw["headers"]),
            set_cookies=list(raw.get("set_cookies", [])),
            body=base64.b64decode(raw["body_b64"]),
        )

    return _request


def safe_read_retry(
    fn: Callable[[], HttpResponse],
    *,
    retry_statuses: tuple[int, ...] = (502, 503, 504),
    deadline_seconds: float = 20.0,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> HttpResponse:
    """Retry a safe idempotent GET only on transient gateway/failover errors."""
    end_at = time.monotonic() + deadline_seconds
    last_resp: HttpResponse | None = None
    last_err: Exception | None = None
    while time.monotonic() < end_at:
        try:
            resp = fn()
            last_resp = resp
            if resp.status not in retry_statuses:
                return resp
        except (OSError, RuntimeError, http.client.HTTPException) as exc:
            last_err = exc
        sleep_fn(0.5)
    if last_resp is not None:
        return last_resp
    raise RuntimeError(f"Safe read did not recover within {deadline_seconds}s: {last_err}")


def run_full_stack_scenarios(
    *,
    request_fn: Callable[..., HttpResponse],
    expected_index_html: bytes,
    built_assets: dict[str, list[str]],
    stop_replica_fn: Callable[[str], None],
    start_replica_fn: Callable[[str], None],
    stop_valkey_fn: Callable[[], None],
    start_valkey_fn: Callable[[], None],
    session_limit: int = 4,
    fail_timeout_wait: float = NGINX_FAIL_TIMEOUT_WAIT,
    rate_limit_window: float = 60.0,
    rate_limit_margin: float = 2.0,
    clock_fn: Callable[[], float] = time.monotonic,
    sleep_fn: Callable[[float], None] = time.sleep,
    secret_sink: list[str] | None = None,
) -> list[tuple[str, bool, str]]:
    """Run all 7 required full-stack HTTPS scenarios exclusively through Nginx."""
    results: list[tuple[str, bool, str]] = []
    ws1: dict[str, str] = {}
    ws2: dict[str, str] = {}
    ws1_cookies: list[str] = []
    sessions_created = 0
    last_prior_session_ts: float | None = None
    cleanup_sessions: list[dict[str, str]] = []

    def _remember_secret(val: str) -> None:
        if secret_sink is not None and val:
            secret_sink.append(val)

    def _issue_session(*, record_prior_ts: bool = True) -> tuple[dict[str, str], list[str]]:
        nonlocal sessions_created, last_prior_session_ts
        resp = request_fn("POST", "/api/v1/session", headers={"Origin": ALLOWED_ORIGIN})
        data = parse_json_response(resp, expected_status=201, context="POST /api/v1/session")
        ws_key = data.get("workspace_key")
        ws_id = data.get("workspace_id")
        csrf = data.get("csrf_token")
        if not (isinstance(ws_key, str) and re.fullmatch(r"[a-f0-9]{64}", ws_key)):
            raise AssertionError("POST /api/v1/session returned invalid workspace_key")
        if not (isinstance(ws_id, str) and len(ws_id) > 0):
            raise AssertionError("POST /api/v1/session returned invalid workspace_id")
        if not (isinstance(csrf, str) and len(csrf) > 0):
            raise AssertionError("POST /api/v1/session returned invalid csrf_token")
        _remember_secret(ws_key)
        _remember_secret(csrf)
        sessions_created += 1
        if record_prior_ts:
            last_prior_session_ts = clock_fn()
        return {"key": ws_key, "id": ws_id, "csrf": csrf}, resp.set_cookies

    def _run_scenario(name: str, fn: Callable[[], str]) -> bool:
        try:
            detail = fn()
            results.append((name, True, detail))
            print(f"[PASS] {name}: {detail}")
            return True
        except Exception as exc:  # noqa: BLE001
            hide = tuple(secret_sink or ())
            msg = redact_output(str(exc), hide)
            results.append((name, False, msg))
            print(f"[FAIL] {name}: {msg}", file=sys.stderr)
            return False

    # Scenario 1: UI and API routing
    def scenario_ui_and_api_routing() -> str:
        # HTTP 8080 -> 301 https://frontend:8443/
        r_http = request_fn("GET", "/", use_https=False, port=8080, headers={"Host": "frontend"})
        loc = r_http.headers.get("location", "")
        if r_http.status != 301 or not loc.startswith(f"{ALLOWED_ORIGIN}/"):
            raise AssertionError(f"Expected HTTP 301 -> {ALLOWED_ORIGIN}/, got {r_http.status} {loc!r}")

        # HTTPS root SPA
        r_root = request_fn("GET", "/")
        if r_root.status != 200 or "text/html" not in r_root.headers.get("content-type", "").lower():
            raise AssertionError(f"HTTPS GET / failed: status={r_root.status}")
        if r_root.body != expected_index_html or b"Morphix AI" not in r_root.body:
            raise AssertionError("HTTPS GET / body did not match built index.html")

        # Linked JS & CSS assets (non-HTML)
        js_path = built_assets["scripts"][0]
        r_js = request_fn("GET", js_path)
        ct_js = r_js.headers.get("content-type", "").lower()
        if r_js.status != 200 or "javascript" not in ct_js or not r_js.body or looks_like_html(r_js.body):
            raise AssertionError(f"Built JS {js_path} failed: status={r_js.status}, ct={ct_js!r}")

        css_path = built_assets["stylesheets"][0]
        r_css = request_fn("GET", css_path)
        ct_css = r_css.headers.get("content-type", "").lower()
        if r_css.status != 200 or "text/css" not in ct_css or not r_css.body or looks_like_html(r_css.body):
            raise AssertionError(f"Built CSS {css_path} failed: status={r_css.status}, ct={ct_css!r}")

        # Client-side deep link -> SPA HTML
        r_deep = request_fn("GET", "/studio/workspace-preview")
        if (
            r_deep.status != 200
            or "text/html" not in r_deep.headers.get("content-type", "").lower()
            or r_deep.body != expected_index_html
        ):
            raise AssertionError(f"Deep link /studio/workspace-preview failed: status={r_deep.status}")

        # Real control-plane /api/v1/health via Nginx
        r_health = request_fn("GET", "/api/v1/health")
        health = parse_json_response(r_health, expected_status=200, context="GET /api/v1/health")
        if health.get("mode") != "control_plane":
            raise AssertionError(f"Expected mode=control_plane, got {health.get('mode')!r}")
        if health.get("database") != "ok":
            raise AssertionError(f"Expected database=ok, got {health.get('database')!r}")
        if health.get("ai_available") is not False:
            raise AssertionError(f"Expected ai_available=false, got {health.get('ai_available')!r}")
        if health.get("public_release_eligible") is not False:
            raise AssertionError(
                f"Expected public_release_eligible=false, got {health.get('public_release_eligible')!r}"
            )

        # Missing API route must NEVER return SPA HTML
        r_miss = request_fn("GET", "/api/v1/nonexistent-endpoint")
        miss = parse_json_response(
            r_miss, expected_status=404, context="GET /api/v1/nonexistent-endpoint"
        )
        if miss.get("error", {}).get("code") != "not_found":
            raise AssertionError(f"Missing API route unexpected error code: {miss.get('error')!r}")

        return (
            f"HTTP 301->{ALLOWED_ORIGIN}/; SPA+JS+CSS+deep-link 200; "
            "/api/v1/health 200 JSON (control_plane, db=ok, ai=false); missing /api/v1/* -> 404 JSON"
        )

    # Scenario 2: Request boundaries
    def scenario_request_boundaries() -> str:
        r_ok = request_fn("GET", "/api/v1/health", headers={"Origin": ALLOWED_ORIGIN})
        parse_json_response(r_ok, expected_status=200, context="allowed Origin health")

        r_bad = request_fn("GET", "/api/v1/health", headers={"Origin": DISALLOWED_ORIGIN})
        bad_body = parse_json_response(r_bad, expected_status=403, context="disallowed Origin")
        if bad_body.get("error", {}).get("code") != "forbidden":
            raise AssertionError(f"Expected error.code=forbidden, got {bad_body.get('error')!r}")

        r_unauth = request_fn("GET", "/api/v1/session")
        unauth_body = parse_json_response(
            r_unauth, expected_status=401, context="unauthenticated GET /api/v1/session"
        )
        if unauth_body.get("error", {}).get("code") != "workspace_required":
            raise AssertionError(
                f"Expected error.code=workspace_required, got {unauth_body.get('error')!r}"
            )
        return "allowed Origin=200, disallowed Origin=403 JSON, unauth /api/v1/session=401 JSON"

    # Scenario 3: Frontend session contract
    def scenario_frontend_session_contract() -> str:
        sess, cookies = _issue_session()
        ws1.update(sess)
        ws1_cookies.extend(cookies)

        # Mirror src/api/client.js `credentials: "omit"` (header-only X-Workspace-Key, no Cookie)
        r_read = request_fn("GET", "/api/v1/session", headers={"X-Workspace-Key": ws1["key"]})
        meta = parse_json_response(r_read, expected_status=200, context="GET /api/v1/session (ws1)")
        if meta.get("workspace_id") != ws1["id"]:
            raise AssertionError("GET /api/v1/session workspace_id mismatch")
        if ws1["key"].encode("utf-8") in r_read.body:
            raise AssertionError("GET /api/v1/session unexpectedly exposed raw workspace_key")
        return "POST 201 -> header-only GET 200 (workspace_id matched; raw key omitted; CSRF issued)"

    # Scenario 4: Replica evidence (isolate each replica in turn through Nginx)
    def scenario_replica_evidence() -> str:
        if not ws1.get("key"):
            raise AssertionError("Prerequisite ws1 missing")
        verified_replicas: set[str] = set()

        # Isolate backend-2 by stopping backend-1
        stop_replica_fn("backend-1")
        try:
            r_b2 = safe_read_retry(
                lambda: request_fn("GET", "/api/v1/session", headers={"X-Workspace-Key": ws1["key"]}),
                sleep_fn=sleep_fn,
            )
            data_b2 = parse_json_response(
                r_b2, expected_status=200, context="GET /api/v1/session via Nginx (only backend-2 up)"
            )
            if data_b2.get("workspace_id") != ws1["id"]:
                raise AssertionError("workspace_id mismatch when served by backend-2")
            verified_replicas.add("backend-2")
        finally:
            start_replica_fn("backend-1")

        # Wait past Nginx passive fail_timeout so backend-1 is eligible again
        sleep_fn(fail_timeout_wait)

        # Isolate backend-1 by stopping backend-2
        stop_replica_fn("backend-2")
        try:
            r_b1 = safe_read_retry(
                lambda: request_fn("GET", "/api/v1/session", headers={"X-Workspace-Key": ws1["key"]}),
                sleep_fn=sleep_fn,
            )
            data_b1 = parse_json_response(
                r_b1, expected_status=200, context="GET /api/v1/session via Nginx (only backend-1 up)"
            )
            if data_b1.get("workspace_id") != ws1["id"]:
                raise AssertionError("workspace_id mismatch when served by backend-1")
            verified_replicas.add("backend-1")
        finally:
            start_replica_fn("backend-2")

        sleep_fn(fail_timeout_wait)
        if verified_replicas != {"backend-1", "backend-2"}:
            raise AssertionError(f"Incomplete replica evidence: {sorted(verified_replicas)}")
        return "same session verified 200 via Nginx with backend-2 isolated and with backend-1 isolated"

    # Scenario 5: Cookie and deletion policy
    def scenario_cookie_and_deletion_policy() -> str:
        if not ws1.get("key"):
            raise AssertionError("Prerequisite ws1 missing")

        # 5a. Validate secure Set-Cookie attributes from ws1 issuance
        cookie_val = assert_secure_session_cookie(ws1_cookies, cookie_name="morphix_ws")
        if cookie_val != ws1["key"]:
            raise AssertionError("Set-Cookie morphix_ws value did not match issued workspace_key")

        # 5b. Cookie-only mutation without CSRF must return 403
        r_no_csrf = request_fn(
            "DELETE",
            "/api/v1/session",
            headers={"Origin": ALLOWED_ORIGIN, "Cookie": f"morphix_ws={cookie_val}"},
            json_body={"delete_data": False},
        )
        parse_json_response(
            r_no_csrf, expected_status=403, context="cookie-only DELETE without CSRF"
        )

        # 5c. Create second isolated workspace ws2
        sess2, _ = _issue_session()
        ws2.update(sess2)
        cleanup_sessions.append(ws2)

        # 5d. Deletion with delete_data=true and missing confirm -> 422, session stays usable
        r_422 = request_fn(
            "DELETE",
            "/api/v1/session",
            headers={
                "Origin": ALLOWED_ORIGIN,
                "X-Workspace-Key": ws1["key"],
                "X-CSRF-Token": ws1["csrf"],
            },
            json_body={"delete_data": True},
        )
        parse_json_response(
            r_422, expected_status=422, context="DELETE delete_data=true missing confirm"
        )
        r_still_ok = request_fn("GET", "/api/v1/session", headers={"X-Workspace-Key": ws1["key"]})
        parse_json_response(
            r_still_ok, expected_status=200, context="ws1 still active after 422 DELETE"
        )

        # 5e. Confirmed deletion with "DELETE" -> 200 JSON
        r_del = request_fn(
            "DELETE",
            "/api/v1/session",
            headers={
                "Origin": ALLOWED_ORIGIN,
                "X-Workspace-Key": ws1["key"],
                "X-CSRF-Token": ws1["csrf"],
            },
            json_body={"delete_data": True, "confirm": "DELETE"},
        )
        del_body = parse_json_response(
            r_del, expected_status=200, context="confirmed DELETE /api/v1/session"
        )
        if del_body.get("revoked") is not True or del_body.get("data_deleted") is not True:
            raise AssertionError(f"Confirmed DELETE flags mismatch: {del_body!r}")

        # 5f. Verify revoked ws1 -> 401 and isolated ws2 -> 200 across BOTH replicas through Nginx
        for stopped, active in (("backend-1", "backend-2"), ("backend-2", "backend-1")):
            stop_replica_fn(stopped)
            try:
                r_rev = safe_read_retry(
                    lambda: request_fn(
                        "GET", "/api/v1/session", headers={"X-Workspace-Key": ws1["key"]}
                    ),
                    sleep_fn=sleep_fn,
                )
                parse_json_response(
                    r_rev,
                    expected_status=401,
                    context=f"revoked ws1 on {active} via Nginx",
                )
                r_ws2 = safe_read_retry(
                    lambda: request_fn(
                        "GET", "/api/v1/session", headers={"X-Workspace-Key": ws2["key"]}
                    ),
                    sleep_fn=sleep_fn,
                )
                ws2_meta = parse_json_response(
                    r_ws2,
                    expected_status=200,
                    context=f"isolated ws2 on {active} via Nginx",
                )
                if ws2_meta.get("workspace_id") != ws2["id"]:
                    raise AssertionError(f"ws2 workspace_id mismatch on {active}")
            finally:
                start_replica_fn(stopped)
            sleep_fn(fail_timeout_wait)

        return (
            "Secure/HttpOnly/SameSite=strict/Path=/api/v1 verified; cookie-only DELETE=403; "
            "missing confirm=422 (kept active); confirm DELETE=200 -> 401 on both replicas; ws2=200 on both"
        )

    # Scenario 6: Shared limits and recovery (Valkey)
    def scenario_shared_limits_and_recovery() -> str:
        if not ws2.get("key"):
            raise AssertionError("Prerequisite active ws2 missing")

        # Isolate burst measurement from earlier session creations by waiting for them to age out
        # of the 60-second sliding window (with a small margin) using a monotonic deadline.
        aged_wait = 0.0
        if last_prior_session_ts is not None:
            age_out_deadline = last_prior_session_ts + rate_limit_window + rate_limit_margin
            remaining = age_out_deadline - clock_fn()
            if remaining > 0:
                aged_wait = remaining
                sleep_fn(remaining)

        # Create exact `session_limit` sessions in a tight burst; all must succeed (201).
        for idx in range(1, session_limit + 1):
            sess, _ = _issue_session(record_prior_ts=False)
            cleanup_sessions.append(sess)
            if idx == session_limit:
                break

        # The (session_limit + 1)-th request must be rate-limited (429 JSON + valid Retry-After).
        r_429 = request_fn("POST", "/api/v1/session", headers={"Origin": ALLOWED_ORIGIN})
        rl_body = parse_json_response(
            r_429,
            expected_status=429,
            context=f"POST /api/v1/session #{session_limit + 1} (rate-limited)",
        )
        if rl_body.get("error", {}).get("code") != "rate_limited":
            raise AssertionError(f"Expected error.code=rate_limited, got {rl_body.get('error')!r}")
        retry_after = svc_tests.verify_retry_after_header(r_429.headers, max_window=60)

        wait_secs = min(retry_after + 1, 65)
        sleep_fn(wait_secs)
        recovered_sess, _ = _issue_session(record_prior_ts=False)
        cleanup_sessions.append(recovered_sess)

        # Valkey outage -> JSON 503 on protected read; restore -> 200 JSON
        stop_valkey_fn()
        try:
            r_out = request_fn("GET", "/api/v1/session", headers={"X-Workspace-Key": ws2["key"]})
            out_body = parse_json_response(
                r_out, expected_status=503, context="Valkey outage GET /api/v1/session"
            )
            if out_body.get("error", {}).get("code") != "service_unavailable":
                raise AssertionError(
                    f"Valkey outage expected service_unavailable, got {out_body.get('error')!r}"
                )
        finally:
            start_valkey_fn()

        r_rec = safe_read_retry(
            lambda: request_fn("GET", "/api/v1/session", headers={"X-Workspace-Key": ws2["key"]}),
            retry_statuses=(502, 503, 504),
            deadline_seconds=30.0,
            sleep_fn=sleep_fn,
        )
        rec_body = parse_json_response(
            r_rec, expected_status=200, context="Valkey recovery GET /api/v1/session"
        )
        if rec_body.get("workspace_id") != ws2["id"]:
            raise AssertionError("ws2 workspace_id mismatch after Valkey recovery")

        return (
            f"aged_out({aged_wait:.1f}s)->burst({session_limit}x201)->"
            f"#{session_limit + 1}=429 (Retry-After={retry_after}s)->"
            f"recovered 201 after {wait_secs}s; Valkey stop->503 JSON->restore->200 JSON"
        )

    # Scenario 7: Disabled processing
    def scenario_disabled_processing() -> str:
        for method, path in DISABLED_AI_ROUTES:
            r = request_fn(method, path, headers={"Origin": ALLOWED_ORIGIN})
            body = parse_json_response(r, expected_status=503, context=f"disabled {method} {path}")
            if body.get("error", {}).get("code") != "service_unavailable":
                raise AssertionError(
                    f"Disabled route {method} {path} unexpected error code: {body.get('error')!r}"
                )

        r_h = request_fn("GET", "/api/v1/health")
        h = parse_json_response(r_h, expected_status=200, context="post-check GET /api/v1/health")
        if h.get("ai_available") is not False or h.get("public_release_eligible") is not False:
            raise AssertionError(f"Health unexpectedly reported AI enabled: {h!r}")
        return "all 5 /api/v1/ AI/media prefixes returned 503 JSON; health ai_available=false"

    try:
        _run_scenario("1. UI and API routing", scenario_ui_and_api_routing)
        _run_scenario("2. Request boundaries", scenario_request_boundaries)
        _run_scenario("3. Frontend session contract", scenario_frontend_session_contract)
        _run_scenario("4. Replica evidence (backend-1 & backend-2 via Nginx)", scenario_replica_evidence)
        _run_scenario("5. Cookie and deletion policy", scenario_cookie_and_deletion_policy)
        _run_scenario("6. Shared limits and Valkey fail-closed recovery", scenario_shared_limits_and_recovery)
        _run_scenario("7. Disabled AI/media processing", scenario_disabled_processing)
    finally:
        for sess in cleanup_sessions:
            with contextlib.suppress(OSError, RuntimeError, http.client.HTTPException):
                request_fn(
                    "DELETE",
                    "/api/v1/session",
                    headers={
                        "Origin": ALLOWED_ORIGIN,
                        "X-Workspace-Key": sess["key"],
                        "X-CSRF-Token": sess["csrf"],
                    },
                    json_body={"delete_data": False},
                    timeout=5.0,
                )
        cleanup_sessions.clear()
        ws1.clear()
        ws2.clear()

    return results


def cleanup_inventory(
    inv: ResourceInventory,
    *,
    run_fn: Callable[..., subprocess.CompletedProcess] = subprocess.run,
) -> tuple[int, list[str]]:
    """Remove ONLY resources recorded in `inv` and verify zero run-owned leftovers."""
    rc = 0
    leftovers: list[str] = []

    def _remove_docker_items(kind: str, names: list[str], rm_cmd: Callable[[str], list[str]]) -> None:
        nonlocal rc
        for name in reversed(names):
            try:
                insp = run_fn(
                    ["docker", kind, "inspect", name],
                    capture_output=True,
                    text=True,
                    timeout=15,
                    check=False,
                )
                if insp.returncode == 0:
                    rm = run_fn(
                        rm_cmd(name),
                        capture_output=True,
                        text=True,
                        timeout=30,
                        check=False,
                    )
                    if rm.returncode != 0:
                        rc = rc or rm.returncode
                    verify = run_fn(
                        ["docker", kind, "inspect", name],
                        capture_output=True,
                        text=True,
                        timeout=15,
                        check=False,
                    )
                    if verify.returncode == 0:
                        leftovers.append(f"{kind}:{name}")
                        rc = rc or 1
            except (OSError, subprocess.SubprocessError):
                leftovers.append(f"{kind}:{name}")
                rc = rc or 1

    _remove_docker_items("container", inv.containers, lambda n: ["docker", "rm", "-f", n])
    _remove_docker_items("network", inv.networks, lambda n: ["docker", "network", "rm", n])
    _remove_docker_items("volume", inv.volumes, lambda n: ["docker", "volume", "rm", "-f", n])
    _remove_docker_items("image", inv.images, lambda n: ["docker", "rmi", "-f", n])

    for td in reversed(inv.temp_dirs):
        try:
            if td.exists():
                shutil.rmtree(td)
            if td.exists():
                leftovers.append(f"dir:{td}")
                rc = rc or 1
        except OSError:
            leftovers.append(f"dir:{td}")
            rc = rc or 1

    return rc, leftovers


def run_live_full_stack(
    repo_root: Path,
    run_id: str,
    *,
    session_limit: int = 4,
    run_browser: bool = False,
    browser_timeout: int = DEFAULT_BROWSER_TIMEOUT,
) -> int:
    """Orchestrate the full-stack HTTPS container suite and clean up all run-owned resources."""
    validate_run_id(run_id)
    validate_session_limit(session_limit)
    if run_browser:
        validate_browser_timeout(browser_timeout)
    _check_required_tools()

    inv = ResourceInventory()
    net_name = f"morphix-fs-net-{run_id}"
    cert_vol = f"morphix-fs-fe-certs-{run_id}"
    img_fe = f"morphix-fs-frontend:{run_id}"
    img_cp = f"morphix-fs-cp:{run_id}"
    img_pg = f"morphix-fs-pg:{run_id}"
    img_vk = f"morphix-fs-vk:{run_id}"

    c_pg = f"morphix-fs-pg-{run_id}"
    c_vk = f"morphix-fs-vk-{run_id}"
    c_b1 = f"morphix-fs-b1-{run_id}"
    c_b2 = f"morphix-fs-b2-{run_id}"
    c_fe = f"morphix-fs-fe-{run_id}"
    c_cli = f"morphix-fs-client-{run_id}"

    pg_migrator_pass = secrets.token_hex(16)
    pg_app_pass = secrets.token_hex(16)
    valkey_pass = secrets.token_hex(16)
    secret_list: list[str] = [pg_migrator_pass, pg_app_pass, valkey_pass]

    primary_rc = 1
    try:
        # 1. Static validation first
        static_info = validate_static_stack(repo_root, include_browser=run_browser)
        print(
            f"[PASS] Static clean-checkout validation: "
            f"fe_inputs={static_info['frontend_copy_inputs']}, "
            f"cp_inputs={static_info['control_plane_copy_inputs']}"
            + (
                f", browser_runner_files={static_info['browser_runner']['runner_files']}"
                f" (playwright-core@{static_info['browser_runner']['playwright_core_version']})"
                if run_browser
                else ""
            )
        )

        # 2. Temporary workspace for ephemeral certs and valkey config
        tmp_dir = Path(tempfile.mkdtemp(prefix=f"morphix-fs-{run_id}-"))
        inv.temp_dirs.append(tmp_dir)
        if os.name != "nt":
            os.chmod(tmp_dir, 0o755)
        pg_cert_dir = tmp_dir / "pg-certs"
        fe_cert_dir = tmp_dir / "fe-certs"
        vk_conf = tmp_dir / "valkey.conf"

        pg_ca_crt, _, _ = svc_orch.generate_test_tls_bundle(pg_cert_dir, hostname="postgres")
        fe_ca_crt, fe_leaf_crt, fe_leaf_key = generate_frontend_tls_bundle(
            fe_cert_dir, hostname="frontend"
        )
        vk_conf.write_text(
            f"requirepass {valkey_pass}\nsave \"\"\nappendonly no\n"
            "maxmemory 64mb\nmaxmemory-policy allkeys-lru\n",
            encoding="utf-8",
        )
        if os.name != "nt":
            os.chmod(vk_conf, 0o644)

        # 3. Build real images from tracked Dockerfiles (BuildKit honors *.dockerignore)
        build_env = os.environ.copy()
        build_env["DOCKER_BUILDKIT"] = "1"

        inv.images.append(img_fe)
        _run_cmd(
            [
                "docker",
                "build",
                "-f",
                "deploy/Dockerfile.frontend",
                "--build-arg",
                "VITE_API_BASE_URL=/api/v1",
                "-t",
                img_fe,
                ".",
            ],
            cwd=repo_root,
            env=build_env,
            timeout=300,
            label="docker build deploy/Dockerfile.frontend",
        )
        index_bytes, built_assets = fe_docker.inspect_built_image(img_fe, repo_root)

        inv.images.append(img_cp)
        _run_cmd(
            ["docker", "build", "-f", "deploy/Dockerfile.control-plane", "-t", img_cp, "."],
            cwd=repo_root,
            env=build_env,
            timeout=300,
            label="docker build deploy/Dockerfile.control-plane",
        )
        cp_uid_out = _run_cmd(
            ["docker", "run", "--rm", "--entrypoint", "/bin/sh", img_cp, "-c", "id -u"],
            timeout=30,
            label="inspect control-plane UID",
        ).strip()
        if cp_uid_out != str(EXPECTED_API_UID):
            raise AssertionError(
                f"Expected control-plane UID {EXPECTED_API_UID}, got {cp_uid_out!r}"
            )
        print(f"[PASS] Control-plane image built & verified: uid={cp_uid_out}")

        inv.images.append(img_pg)
        _run_cmd(
            ["docker", "build", "-f", "deploy/Dockerfile.postgres", "-t", img_pg, "deploy"],
            cwd=repo_root,
            env=build_env,
            timeout=180,
            label="docker build deploy/Dockerfile.postgres",
        )
        inv.images.append(img_vk)
        _run_cmd(
            ["docker", "build", "-f", "deploy/Dockerfile.valkey", "-t", img_vk, "deploy"],
            cwd=repo_root,
            env=build_env,
            timeout=180,
            label="docker build deploy/Dockerfile.valkey",
        )

        # 4. Stage frontend TLS key with UID 101 mode 0400 into read-only volume, unlink host keys
        inv.volumes.append(cert_vol)
        _run_cmd(["docker", "volume", "create", cert_vol], timeout=20, label="create cert volume")
        _run_cmd(
            [
                "docker",
                "run",
                "--rm",
                "--user",
                "0",
                "--entrypoint",
                "/bin/sh",
                "-v",
                f"{fe_cert_dir}:/src:ro",
                "-v",
                f"{cert_vol}:/certs:rw",
                img_fe,
                "-c",
                (
                    "set -e; "
                    "cp /src/staging.crt /certs/staging.crt; "
                    "cp /src/staging.key /certs/staging.key; "
                    f"chown {EXPECTED_NGINX_UID}:{EXPECTED_NGINX_UID} /certs/staging.crt /certs/staging.key; "
                    "chmod 0444 /certs/staging.crt; "
                    "chmod 0400 /certs/staging.key"
                ),
            ],
            timeout=30,
            label="stage frontend TLS cert volume for UID 101",
        )
        for p in (fe_leaf_key, fe_cert_dir / "ca.key", fe_leaf_crt):
            if p.exists():
                p.unlink()

        # Copy public test CA alone into a dedicated 0755 directory (never holds any private key)
        # so UID 10001 inside the internal test client can always traverse and read ca.crt.
        client_ca_dir = tmp_dir / "client-ca"
        client_ca_dir.mkdir(parents=True, exist_ok=True)
        client_ca_crt = client_ca_dir / "ca.crt"
        shutil.copy2(fe_ca_crt, client_ca_crt)
        if os.name != "nt":
            os.chmod(client_ca_dir, 0o755)
            os.chmod(client_ca_crt, 0o644)

        # 5. Create isolated private Docker network with fixed proxy & replica IPs
        cidr, prefix = choose_unused_subnet()
        ip_fe = f"{prefix}.10"
        ip_b1 = f"{prefix}.11"
        ip_b2 = f"{prefix}.12"
        ip_pg = f"{prefix}.13"
        ip_vk = f"{prefix}.14"
        ip_cli = f"{prefix}.20"

        inv.networks.append(net_name)
        _run_cmd(
            ["docker", "network", "create", "--subnet", cidr, net_name],
            timeout=20,
            label="create isolated Docker network",
        )
        print(f"[PASS] Isolated network created: {net_name} ({cidr}, proxy={ip_fe})")

        # 6. Start PostgreSQL 16 (TLS verify-full) and Valkey 8 (auth)
        pg_boot = (
            "mkdir -p /tmp/pg-certs && "
            "cp /etc/postgresql/certs-src/server.crt /etc/postgresql/certs-src/server.key /tmp/pg-certs/ && "
            "chown 70:70 /tmp/pg-certs/server.key && chmod 600 /tmp/pg-certs/server.key && "
            "exec docker-entrypoint.sh postgres -c ssl=on "
            "-c ssl_cert_file=/tmp/pg-certs/server.crt "
            "-c ssl_key_file=/tmp/pg-certs/server.key"
        )
        inv.containers.append(c_pg)
        _run_cmd(
            [
                "docker",
                "run",
                "-d",
                "--name",
                c_pg,
                "--network",
                net_name,
                "--ip",
                ip_pg,
                "--network-alias",
                "postgres",
                "-e",
                "POSTGRES_DB=morphix",
                "-e",
                "POSTGRES_USER=morphix_migrator",
                "-e",
                f"POSTGRES_PASSWORD={pg_migrator_pass}",
                "-e",
                f"MORPHIX_PG_APP_PASSWORD={pg_app_pass}",
                "-v",
                f"{repo_root / 'backend' / 'app' / 'models' / 'postgres_schema.sql'}:/docker-entrypoint-initdb.d/01_schema.sql:ro",
                "-v",
                f"{repo_root / 'deploy' / 'postgres-init-roles.sh'}:/docker-entrypoint-initdb.d/02_roles.sh:ro",
                "-v",
                f"{pg_cert_dir}:/etc/postgresql/certs-src:ro",
                "--entrypoint",
                "sh",
                img_pg,
                "-c",
                pg_boot,
            ],
            timeout=30,
            label="start PostgreSQL 16 TLS container",
            secrets_to_hide=tuple(secret_list),
        )
        svc_orch.wait_pg_ready(c_pg, pg_migrator_pass, deadline_seconds=60)
        print("[PASS] PostgreSQL 16 TLS ready (Schema 31 + morphix_app role)")

        inv.containers.append(c_vk)
        _run_cmd(
            [
                "docker",
                "run",
                "-d",
                "--name",
                c_vk,
                "--network",
                net_name,
                "--ip",
                ip_vk,
                "--network-alias",
                "valkey",
                "-v",
                f"{vk_conf}:/etc/valkey/valkey.conf:ro",
                img_vk,
                "valkey-server",
                "/etc/valkey/valkey.conf",
            ],
            timeout=30,
            label="start Valkey 8 container",
            secrets_to_hide=tuple(secret_list),
        )
        svc_orch.wait_valkey_ready(c_vk, valkey_pass, deadline_seconds=30)
        print("[PASS] Valkey 8 ready with authentication")

        # 7. Start real control-plane replicas backend-1 & backend-2 (trusting ONLY ip_fe)
        env_args = build_full_stack_api_env(
            pg_app_pass=pg_app_pass,
            valkey_pass=valkey_pass,
            nginx_ip=ip_fe,
            origin=ALLOWED_ORIGIN,
            session_limit=session_limit,
        )
        replica_map = {"backend-1": c_b1, "backend-2": c_b2}
        for alias, cname, ip_addr in (("backend-1", c_b1, ip_b1), ("backend-2", c_b2, ip_b2)):
            inv.containers.append(cname)
            _run_cmd(
                [
                    "docker",
                    "run",
                    "-d",
                    "--name",
                    cname,
                    "--network",
                    net_name,
                    "--ip",
                    ip_addr,
                    "--network-alias",
                    alias,
                    "-v",
                    f"{pg_ca_crt}:/etc/morphix/certs/ca.crt:ro",
                    *env_args,
                    img_cp,
                ],
                timeout=30,
                label=f"start {alias}",
                secrets_to_hide=tuple(secret_list),
            )
        svc_tests.wait_container_healthy(c_b1, deadline_seconds=90)
        svc_tests.wait_container_healthy(c_b2, deadline_seconds=90)
        tls_a = svc_tests.verify_pg_tls_and_role_from_app(c_b1)
        tls_b = svc_tests.verify_pg_tls_and_role_from_app(c_b2)
        print(f"[PASS] Both API replicas healthy & PG TLS verified: backend-1({tls_a}); backend-2({tls_b})")

        # 8. Validate unmodified deploy/nginx.conf via `nginx -t` and start frontend Nginx
        _run_cmd(
            [
                "docker",
                "run",
                "--rm",
                "--network",
                net_name,
                "--read-only",
                "--tmpfs",
                "/tmp:size=16m,noexec,nosuid",
                "--tmpfs",
                "/var/cache/nginx:size=16m,noexec,nosuid",
                "--tmpfs",
                "/var/run:size=8m,noexec,nosuid",
                "--cap-drop",
                "ALL",
                "--security-opt",
                "no-new-privileges:true",
                "-v",
                f"{cert_vol}:/etc/nginx/certs:ro",
                img_fe,
                "nginx",
                "-t",
            ],
            timeout=30,
            label="nginx -t unmodified config validation",
        )
        inv.containers.append(c_fe)
        _run_cmd(
            [
                "docker",
                "run",
                "-d",
                "--name",
                c_fe,
                "--network",
                net_name,
                "--ip",
                ip_fe,
                "--network-alias",
                "frontend",
                "--read-only",
                "--tmpfs",
                "/tmp:size=32m,noexec,nosuid",
                "--tmpfs",
                "/var/cache/nginx:size=32m,noexec,nosuid",
                "--tmpfs",
                "/var/run:size=8m,noexec,nosuid",
                "--cap-drop",
                "ALL",
                "--security-opt",
                "no-new-privileges:true",
                "-v",
                f"{cert_vol}:/etc/nginx/certs:ro",
                img_fe,
            ],
            timeout=30,
            label="start frontend Nginx proxy",
        )
        print(f"[PASS] Unmodified Nginx frontend started at {ALLOWED_ORIGIN} (ip={ip_fe})")

        # 9. Start internal strict-CA HTTPS client container (UID 10001, ONLY fe_ca.crt mounted)
        inv.containers.append(c_cli)
        _run_cmd(
            [
                "docker",
                "run",
                "-d",
                "--name",
                c_cli,
                "--network",
                net_name,
                "--ip",
                ip_cli,
                "--read-only",
                "--tmpfs",
                "/tmp:size=16m,noexec,nosuid",
                "--cap-drop",
                "ALL",
                "--security-opt",
                "no-new-privileges:true",
                "-v",
                f"{client_ca_dir}:/etc/morphix/test-ca:ro",
                "-v",
                f"{repo_root / 'scripts'}:/opt/verify:ro",
                "--entrypoint",
                "sh",
                img_cp,
                "-c",
                "exec sleep 900",
            ],
            timeout=30,
            label="start internal HTTPS test client container",
        )
        # Confirm UID 10001 reads public CA & scripts mount cleanly with zero private keys present
        _run_cmd(
            [
                "docker",
                "exec",
                c_cli,
                "sh",
                "-c",
                (
                    f'test "$(id -u)" = "{EXPECTED_API_UID}" && '
                    "test -r /etc/morphix/test-ca/ca.crt && "
                    "test -r /opt/verify/verify_full_stack_https.py && "
                    '! find /etc/morphix/test-ca -name "*.key" | grep -q .'
                ),
            ],
            timeout=15,
            label="verify client UID 10001 mounts and zero private keys",
        )

        requester = make_container_requester(
            c_cli, secrets_to_hide_fn=lambda: tuple(secret_list)
        )

        # Wait until https://frontend:8443/api/v1/health responds 200 through Nginx
        r_ready = safe_read_retry(
            lambda: requester("GET", "/api/v1/health"),
            retry_statuses=(502, 503, 504),
            deadline_seconds=30.0,
        )
        parse_json_response(r_ready, expected_status=200, context="initial proxy health readiness")

        def stop_replica(alias: str) -> None:
            _run_cmd(["docker", "stop", replica_map[alias]], timeout=30, label=f"stop {alias}")

        def start_replica(alias: str) -> None:
            cname = replica_map[alias]
            _run_cmd(["docker", "start", cname], timeout=30, label=f"start {alias}")
            svc_tests.wait_container_healthy(cname, deadline_seconds=90)

        def stop_valkey() -> None:
            _run_cmd(["docker", "stop", c_vk], timeout=20, label="stop valkey")

        def start_valkey() -> None:
            _run_cmd(["docker", "start", c_vk], timeout=20, label="start valkey")
            svc_orch.wait_valkey_ready(c_vk, valkey_pass, deadline_seconds=30)

        scenario_results = run_full_stack_scenarios(
            request_fn=requester,
            expected_index_html=index_bytes,
            built_assets=built_assets,
            stop_replica_fn=stop_replica,
            start_replica_fn=start_replica,
            stop_valkey_fn=stop_valkey,
            start_valkey_fn=start_valkey,
            session_limit=session_limit,
            secret_sink=secret_list,
        )
        passed = sum(1 for _, ok, _ in scenario_results if ok)
        total = len(scenario_results)
        print(f"FULL_STACK_HTTPS_SUMMARY: {passed}/{total} scenarios passed")
        protocol_ok = passed == total

        if run_browser:
            if not protocol_ok:
                print(
                    "[FAIL] Skipping requested browser suite because protocol scenarios failed",
                    file=sys.stderr,
                )
                primary_rc = 1
            else:
                # Confirm both API replicas, Valkey, and HTTPS health are ready before browser run
                svc_tests.wait_container_healthy(c_b1, deadline_seconds=90)
                svc_tests.wait_container_healthy(c_b2, deadline_seconds=90)
                svc_orch.wait_valkey_ready(c_vk, valkey_pass, deadline_seconds=30)
                r_pre_browser = safe_read_retry(
                    lambda: requester("GET", "/api/v1/health"),
                    retry_statuses=(502, 503, 504),
                    deadline_seconds=30.0,
                )
                pre_h = parse_json_response(
                    r_pre_browser,
                    expected_status=200,
                    context="pre-browser GET /api/v1/health readiness",
                )
                if pre_h.get("mode") != "control_plane" or pre_h.get("database") != "ok":
                    raise AssertionError(
                        f"Pre-browser health check failed contract: {pre_h!r}"
                    )

                browser_summary = run_browser_verification_container(
                    repo_root=repo_root,
                    run_id=run_id,
                    net_name=net_name,
                    browser_ip=f"{prefix}.21",
                    client_ca_dir=client_ca_dir,
                    inv=inv,
                    timeout_seconds=browser_timeout,
                    secrets_to_hide=tuple(secret_list),
                )
                primary_rc = 0 if browser_summary.get("passed") else 1
        else:
            primary_rc = 0 if protocol_ok else 1

        if primary_rc != 0:
            svc_orch.print_sanitized_diagnostics([c_fe, c_b1, c_b2, c_vk, c_pg], secret_list)
    except KeyboardInterrupt:
        print("[ABORT] Interrupted by signal; cleaning up disposable resources", file=sys.stderr)
        primary_rc = 130
    except Exception as exc:  # noqa: BLE001
        print(
            f"[ERROR] Full-stack HTTPS verification failed: {redact_output(str(exc), tuple(secret_list))}",
            file=sys.stderr,
        )
        if inv.containers:
            svc_orch.print_sanitized_diagnostics(inv.containers, secret_list)
        primary_rc = 1
    finally:
        cleanup_rc, leftovers = cleanup_inventory(inv)
        if leftovers:
            print(f"[FAIL] Cleanup leftovers detected: {', '.join(leftovers)}", file=sys.stderr)
        print(f"FULL_STACK_HTTPS_CLEANUP_EXIT_CODE={cleanup_rc}")

    return fe_docker.combine_exit_codes(primary_rc, cleanup_rc)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Full-stack HTTPS integration test: Nginx frontend -> 2x control plane -> PG 16 + Valkey 8"
    )
    parser.add_argument(
        "--repo-root",
        default=str(REPO_ROOT),
        help="Repository root directory",
    )
    parser.add_argument(
        "--run-id",
        default=f"local-{secrets.token_hex(4)}",
        help="Unique run identifier for disposable containers, images, network, and volumes",
    )
    parser.add_argument(
        "--session-limit",
        type=int,
        default=4,
        help="Shared Valkey session creation rate limit per minute (2-30)",
    )
    parser.add_argument(
        "--browser",
        action="store_true",
        help="Opt-in: after the 7 direct protocol scenarios pass, run the isolated headless browser suite over HTTPS",
    )
    parser.add_argument(
        "--browser-timeout",
        type=int,
        default=DEFAULT_BROWSER_TIMEOUT,
        help="Maximum runtime in seconds for the isolated browser suite (30-900, default 300)",
    )
    parser.add_argument(
        "--static-only",
        action="store_true",
        help="Validate tracked full-stack Dockerfiles, ignore files, and nginx.conf without Docker",
    )
    parser.add_argument(
        "--internal-fetch",
        action="store_true",
        help=argparse.SUPPRESS,
    )
    args = parser.parse_args(argv)

    if args.internal_fetch:
        return _internal_fetch_stdin()

    try:
        validate_run_id(args.run_id)
        validate_session_limit(args.session_limit)
        if args.browser:
            validate_browser_timeout(args.browser_timeout)
        repo_root = Path(args.repo_root).resolve()
        if not repo_root.is_dir():
            raise ValueError(f"--repo-root is not a directory: {repo_root}")
    except ValueError as exc:
        print(f"[FAIL] {exc}", file=sys.stderr)
        return 2

    if args.static_only:
        try:
            info = validate_static_stack(repo_root, include_browser=args.browser)
            extra = ""
            if args.browser:
                br = info["browser_runner"]
                extra = (
                    f", browser_runner_files={br['runner_files']}, "
                    f"playwright_core={br['playwright_core_version']}"
                )
            print(
                f"[PASS] Full-stack static validation OK: "
                f"fe_inputs={info['frontend_copy_inputs']}, "
                f"cp_inputs={info['control_plane_copy_inputs']}, "
                f"required_files={info['required_files']}{extra}"
            )
            return 0
        except Exception as exc:  # noqa: BLE001
            print(f"[FAIL] Static validation failed: {redact_output(str(exc))}", file=sys.stderr)
            return 1

    try:
        return run_live_full_stack(
            repo_root,
            args.run_id,
            session_limit=args.session_limit,
            run_browser=args.browser,
            browser_timeout=args.browser_timeout,
        )
    except RuntimeError as exc:
        print(f"[FAIL] {redact_output(str(exc))}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
