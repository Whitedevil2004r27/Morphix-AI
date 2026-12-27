"""Build and verify the Morphix AI production frontend Docker image over HTTPS.

Performs:
  1. Static clean-checkout packaging & case-sensitive input validation
  2. Clean BuildKit Docker build of `deploy/Dockerfile.frontend` (local tag, no push)
  3. Built image inspection (non-root UID 101, nginx.conf digest, index.html + JS/CSS,
     and SHA-256 parity for all 6 tracked `public/` demo assets; confirms no `hero.png`)
  4. Unmodified `deploy/nginx.conf` syntax check (`nginx -t`) against disposable
     `backend-1`/`backend-2` network aliases and short-lived test-only TLS certs
     mounted read-only (`staging.key` mode `0400` owned by UID `101`)
  5. Live loopback verification with strict CA TLS validation:
     - HTTP `:8080` -> `301` HTTPS redirect
     - HTTPS `GET /` (app HTML + security headers)
     - HTTPS SPA fallback (`GET /studio`, `GET /nonexistent-spa-check`)
     - Built JS script & CSS stylesheet (MIME types + non-HTML content check)
     - Portrait `/hero.webp` (MIME type `image/webp` + SHA-256 parity, non-HTML)
     - Icon `/mark.svg` and demo video clips (`HEAD /original.mp4`, `HEAD /result.mp4`)
  6. Guaranteed scoped cleanup of only this run's containers, image, network,
     cert volume, and temporary files, preserving any original failure exit code.

Standard library only. Note: the disposable upstream stub satisfies Nginx DNS/config
requirements only and does NOT substitute for real backend integration testing.
"""

from __future__ import annotations

import argparse
import hashlib
import http.client
import os
import re
import shlex
import shutil
import ssl
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable
from html.parser import HTMLParser
from pathlib import Path

EXPECTED_PUBLIC_ASSETS: tuple[str, ...] = (
    "hero.webp",
    "original.webp",
    "result.webp",
    "mark.svg",
    "original.mp4",
    "result.mp4",
)

EXPECTED_NGINX_UID = 101
DEFAULT_HTTP_TIMEOUT = 10.0

UPSTREAM_STUB_CONF = """\
server {
    listen 8000;
    server_name _;
    location / {
        default_type application/json;
        return 200 '{"stub":true,"scope":"frontend-nginx-test-only"}';
    }
}
"""


def redact_diagnostic(text: str | None) -> str:
    """Return a concise, redacted single-line diagnostic string."""
    if not text:
        return "no diagnostic output"
    cleaned_lines: list[str] = []
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if "PRIVATE KEY" in line or "CERTIFICATE" in line:
            cleaned_lines.append("[REDACTED_PEM]")
            continue
        line = re.sub(r"(://[^:/@\s]+:)[^@\s]+(@)", r"\1[REDACTED]\2", line)
        line = re.sub(r"\b[0-9a-fA-F]{64}\b", "[REDACTED_HEX]", line)
        cleaned_lines.append(line)
    summary = cleaned_lines[-1] if cleaned_lines else "no diagnostic output"
    if len(summary) > 220:
        summary = summary[:217] + "..."
    return summary


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            chunk = fh.read(65536)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def _path_exists_exact_case(root: Path, rel_posix: str) -> bool:
    """Verify a relative POSIX path exists under `root` with exact filename case."""
    cur = root
    for part in Path(rel_posix).parts:
        if part in ("", "."):
            continue
        if not cur.is_dir():
            return False
        try:
            entries = os.listdir(cur)
        except OSError:
            return False
        if part not in entries:
            return False
        cur = cur / part
    return cur.exists()


def parse_dockerfile_copy_sources(dockerfile_text: str) -> list[str]:
    """Extract host build-context source paths from non-`--from` COPY instructions."""
    sources: list[str] = []
    logical_lines: list[str] = []
    buf = ""
    for raw in dockerfile_text.splitlines():
        stripped = raw.strip()
        if not stripped or stripped.startswith("#"):
            if buf:
                logical_lines.append(buf)
                buf = ""
            continue
        if stripped.endswith("\\"):
            buf += stripped[:-1].rstrip() + " "
        else:
            buf += stripped
            logical_lines.append(buf)
            buf = ""
    if buf:
        logical_lines.append(buf)

    for line in logical_lines:
        tokens = shlex.split(line)
        if not tokens or tokens[0].upper() != "COPY":
            continue
        args = tokens[1:]
        if any(tok.startswith("--from=") for tok in args):
            continue
        non_flags = [tok for tok in args if not tok.startswith("--")]
        if len(non_flags) < 2:
            raise ValueError(f"Malformed COPY instruction: {line}")
        for src in non_flags[:-1]:
            cleaned = src.lstrip("./") if src.startswith("./") else src
            cleaned = cleaned.rstrip("/")
            if cleaned:
                sources.append(cleaned)
    return sources


def validate_dockerfile_inputs(
    repo_root: Path,
    *,
    dockerfile_rel: str = "deploy/Dockerfile.frontend",
    require_git_tracked: bool = True,
) -> list[str]:
    """Verify all Dockerfile COPY sources, exact filename case, assets, and dockerignore."""
    df_path = repo_root / dockerfile_rel
    if not df_path.is_file():
        raise FileNotFoundError(f"Missing Dockerfile: {dockerfile_rel}")

    sources = parse_dockerfile_copy_sources(df_path.read_text(encoding="utf-8"))
    if not sources:
        raise ValueError(f"No host COPY sources found in {dockerfile_rel}")

    tracked: set[str] | None = None
    if require_git_tracked:
        out = subprocess.check_output(
            ["git", "-C", str(repo_root), "ls-files"],
            text=True,
            timeout=15,
        )
        tracked = {ln.strip() for ln in out.splitlines() if ln.strip()}

    missing_or_bad: list[str] = []
    for src in sources:
        if not _path_exists_exact_case(repo_root, src):
            missing_or_bad.append(f"missing_or_case_mismatch:{src}")
            continue
        if tracked is not None:
            src_path = repo_root / src
            if src_path.is_dir():
                prefix = src + "/"
                if not any(t.startswith(prefix) for t in tracked):
                    missing_or_bad.append(f"untracked_dir:{src}")
            elif src not in tracked:
                missing_or_bad.append(f"untracked_file:{src}")

    for asset in EXPECTED_PUBLIC_ASSETS:
        rel = f"public/{asset}"
        asset_path = repo_root / rel
        if not _path_exists_exact_case(repo_root, rel) or not asset_path.is_file():
            missing_or_bad.append(f"missing_public_asset:{rel}")
        elif asset_path.stat().st_size == 0:
            missing_or_bad.append(f"empty_public_asset:{rel}")
        elif tracked is not None and rel not in tracked:
            missing_or_bad.append(f"untracked_public_asset:{rel}")

    ignore_path = repo_root / f"{dockerfile_rel}.dockerignore"
    if not ignore_path.is_file():
        missing_or_bad.append(f"missing_dockerignore:{dockerfile_rel}.dockerignore")
    else:
        ignore_rules = [
            ln.strip()
            for ln in ignore_path.read_text(encoding="utf-8").splitlines()
            if ln.strip() and not ln.strip().startswith("#")
        ]
        if not ignore_rules or ignore_rules[0] != "*":
            missing_or_bad.append("dockerignore_must_start_with_allowlist_wildcard")
        allowed_negations = {r[1:].rstrip("/") for r in ignore_rules if r.startswith("!")}
        for forbidden_allow in ("hero.png", "dist", "node_modules", ".env", "backend"):
            if forbidden_allow in allowed_negations:
                missing_or_bad.append(f"dockerignore_must_not_allow:{forbidden_allow}")
        for src in sources:
            if src not in allowed_negations:
                missing_or_bad.append(f"dockerignore_missing_allow:{src}")
        for asset in EXPECTED_PUBLIC_ASSETS:
            rel = f"public/{asset}"
            if rel not in allowed_negations and "public/**" not in allowed_negations:
                missing_or_bad.append(f"dockerignore_missing_public_allow:{rel}")

    if missing_or_bad:
        raise AssertionError(
            "Frontend Docker packaging validation failed: " + ", ".join(missing_or_bad)
        )
    return sources


class _HtmlAssetParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.scripts: list[str] = []
        self.stylesheets: list[str] = []
        self.icons: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr_map = {k.lower(): (v or "") for k, v in attrs}
        if tag.lower() == "script" and attr_map.get("src"):
            self.scripts.append(attr_map["src"])
        elif tag.lower() == "link" and attr_map.get("href"):
            rels = set(attr_map.get("rel", "").lower().split())
            if "stylesheet" in rels:
                self.stylesheets.append(attr_map["href"])
            if "icon" in rels:
                self.icons.append(attr_map["href"])


def extract_built_html_assets(html_text: str) -> dict[str, list[str]]:
    """Parse built index.html and return referenced scripts, stylesheets, and icons."""
    parser = _HtmlAssetParser()
    parser.feed(html_text)
    if not parser.scripts:
        raise AssertionError("Built index.html references no JavaScript module scripts")
    if not parser.stylesheets:
        raise AssertionError("Built index.html references no CSS stylesheets")
    return {
        "scripts": parser.scripts,
        "stylesheets": parser.stylesheets,
        "icons": parser.icons,
    }


def _looks_like_html(body: bytes) -> bool:
    head = body[:256].lstrip().lower()
    return head.startswith((b"<!doctype html", b"<html", b"<head"))


def _run_cmd(
    cmd: list[str],
    *,
    timeout: int = 180,
    env: dict[str, str] | None = None,
    label: str = "command",
) -> str:
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
            env=env,
            check=True,
        )
        return proc.stdout
    except subprocess.CalledProcessError as exc:
        detail = redact_diagnostic(exc.stderr or exc.stdout)
        raise RuntimeError(f"{label} failed (exit={exc.returncode}): {detail}") from None
    except subprocess.TimeoutExpired:
        raise RuntimeError(f"{label} timed out after {timeout}s") from None


def generate_test_tls_certs(cert_dir: Path) -> tuple[Path, Path, Path]:
    """Generate a short-lived (1-day) test-only CA and leaf cert for localhost/127.0.0.1."""
    cert_dir.mkdir(parents=True, exist_ok=True)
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
        "subjectAltName=DNS:localhost,IP:127.0.0.1\n",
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
            "/CN=Morphix CI Test CA",
            "-addext",
            "basicConstraints=critical,CA:TRUE",
            "-keyout",
            str(ca_key),
            "-out",
            str(ca_crt),
        ],
        timeout=30,
        label="openssl generate test CA",
    )
    _run_cmd(
        [
            "openssl",
            "req",
            "-newkey",
            "rsa:2048",
            "-nodes",
            "-subj",
            "/CN=localhost",
            "-keyout",
            str(leaf_key),
            "-out",
            str(leaf_csr),
        ],
        timeout=30,
        label="openssl generate test leaf CSR",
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
            "-out",
            str(leaf_crt),
            "-days",
            "1",
            "-extfile",
            str(ext_cfg),
        ],
        timeout=30,
        label="openssl sign test leaf cert",
    )
    os.chmod(leaf_key, 0o600)
    os.chmod(ca_key, 0o600)
    return ca_crt, leaf_crt, leaf_key


def resolve_container_port(container_name: str, internal_port: int) -> int:
    out = _run_cmd(
        ["docker", "port", container_name, f"{internal_port}/tcp"],
        timeout=15,
        label=f"docker port {container_name}:{internal_port}",
    ).strip()
    if not out:
        raise RuntimeError(f"No published host port for {container_name}:{internal_port}")
    port_str = out.splitlines()[0].strip().rsplit(":", 1)[-1]
    if not port_str.isdigit():
        raise RuntimeError(f"Invalid port binding for {container_name}: {out.splitlines()[0]}")
    return int(port_str)


def http_fetch(
    host: str,
    port: int,
    method: str,
    path: str,
    *,
    use_https: bool,
    ssl_context: ssl.SSLContext | None = None,
    host_header: str | None = None,
    timeout: float = DEFAULT_HTTP_TIMEOUT,
) -> tuple[int, dict[str, str], bytes]:
    if host not in ("127.0.0.1", "localhost"):
        raise ValueError(f"Only loopback targets are permitted, got {host!r}")
    if use_https:
        if ssl_context is None:
            raise ValueError("Strict SSLContext with test CA is required for HTTPS checks")
        conn: http.client.HTTPConnection = http.client.HTTPSConnection(
            host, port, timeout=timeout, context=ssl_context
        )
    else:
        conn = http.client.HTTPConnection(host, port, timeout=timeout)
    headers = {"Host": host_header} if host_header else {}
    try:
        conn.request(method, path, headers=headers)
        resp = conn.getresponse()
        body = resp.read()
        resp_headers = {k.lower(): v for k, v in resp.getheaders()}
        return resp.status, resp_headers, body
    finally:
        conn.close()


def verify_live_endpoints(
    *,
    http_port: int,
    https_port: int,
    ca_crt: Path | None,
    expected_index_html: bytes,
    built_assets: dict[str, list[str]],
    repo_root: Path,
    fetch_fn: Callable[..., tuple[int, dict[str, str], bytes]] = http_fetch,
) -> list[tuple[str, str]]:
    """Run strict TLS-verified HTTP redirect, HTTPS app, SPA, and asset checks."""
    ssl_ctx: ssl.SSLContext | None = None
    if ca_crt is not None:
        ssl_ctx = ssl.create_default_context(cafile=str(ca_crt))
        ssl_ctx.check_hostname = True
        ssl_ctx.verify_mode = ssl.CERT_REQUIRED

    results: list[tuple[str, str]] = []

    # 1. HTTP -> HTTPS redirect
    st_http, hdrs_http, _ = fetch_fn(
        "127.0.0.1",
        http_port,
        "GET",
        "/",
        use_https=False,
        host_header="localhost",
    )
    loc = hdrs_http.get("location", "")
    assert st_http in (301, 308), f"Expected HTTP 301/308 redirect, got {st_http}"
    assert loc.startswith("https://localhost:8443/"), (
        f"Unexpected HTTP redirect Location header: {loc!r}"
    )
    results.append(("HTTP->HTTPS redirect", f"HTTP {st_http} -> {loc}"))

    # 2. HTTPS root application HTML + security headers
    st_root, hdrs_root, body_root = fetch_fn(
        "localhost", https_port, "GET", "/", use_https=True, ssl_context=ssl_ctx
    )
    assert st_root == 200, f"HTTPS GET / expected 200, got {st_root}"
    assert "text/html" in hdrs_root.get("content-type", "").lower(), (
        f"Unexpected Content-Type for /: {hdrs_root.get('content-type')!r}"
    )
    assert body_root == expected_index_html, "HTTPS GET / body differs from packaged index.html"
    assert b"Morphix AI" in body_root, "HTTPS GET / missing Morphix AI title marker"
    assert "max-age=" in hdrs_root.get("strict-transport-security", "").lower(), (
        "Missing Strict-Transport-Security header"
    )
    assert hdrs_root.get("x-content-type-options", "").lower() == "nosniff", (
        "Missing X-Content-Type-Options: nosniff"
    )
    assert hdrs_root.get("x-frame-options", "").upper() == "DENY", (
        "Missing X-Frame-Options: DENY"
    )
    results.append(("HTTPS root HTML & headers", f"HTTP 200, {len(body_root)}B, HSTS/nosniff/DENY"))

    # 3. HTTPS SPA fallback
    for spa_route in ("/studio", "/nonexistent-spa-check"):
        st_spa, hdrs_spa, body_spa = fetch_fn(
            "localhost", https_port, "GET", spa_route, use_https=True, ssl_context=ssl_ctx
        )
        assert st_spa == 200, f"HTTPS GET {spa_route} expected 200, got {st_spa}"
        assert "text/html" in hdrs_spa.get("content-type", "").lower(), (
            f"SPA fallback {spa_route} returned non-HTML: {hdrs_spa.get('content-type')!r}"
        )
        assert body_spa == expected_index_html, (
            f"SPA fallback {spa_route} body did not match index.html"
        )
    results.append(("HTTPS SPA fallback", "/studio & /nonexistent-spa-check -> 200 index.html"))

    # 4. Built JS script (must not be HTML fallback)
    js_path = built_assets["scripts"][0]
    st_js, hdrs_js, body_js = fetch_fn(
        "localhost", https_port, "GET", js_path, use_https=True, ssl_context=ssl_ctx
    )
    ct_js = hdrs_js.get("content-type", "").lower()
    assert st_js == 200, f"HTTPS GET {js_path} expected 200, got {st_js}"
    assert "javascript" in ct_js, f"Built script {js_path} bad Content-Type: {ct_js!r}"
    assert len(body_js) > 0 and not _looks_like_html(body_js), (
        f"Built script {js_path} returned empty or HTML fallback payload"
    )
    results.append(("HTTPS built JS", f"{js_path} -> 200 ({ct_js}, {len(body_js)}B)"))

    # 5. Built CSS stylesheet (must not be HTML fallback)
    css_path = built_assets["stylesheets"][0]
    st_css, hdrs_css, body_css = fetch_fn(
        "localhost", https_port, "GET", css_path, use_https=True, ssl_context=ssl_ctx
    )
    ct_css = hdrs_css.get("content-type", "").lower()
    assert st_css == 200, f"HTTPS GET {css_path} expected 200, got {st_css}"
    assert "text/css" in ct_css, f"Built stylesheet {css_path} bad Content-Type: {ct_css!r}"
    assert len(body_css) > 0 and not _looks_like_html(body_css), (
        f"Built stylesheet {css_path} returned empty or HTML fallback payload"
    )
    results.append(("HTTPS built CSS", f"{css_path} -> 200 ({ct_css}, {len(body_css)}B)"))

    # 6. Portrait asset /hero.webp (MIME + exact SHA-256 parity; rejects HTML fallback)
    expected_hero = (repo_root / "public" / "hero.webp").read_bytes()
    st_hero, hdrs_hero, body_hero = fetch_fn(
        "localhost", https_port, "GET", "/hero.webp", use_https=True, ssl_context=ssl_ctx
    )
    ct_hero = hdrs_hero.get("content-type", "").lower()
    assert st_hero == 200, f"HTTPS GET /hero.webp expected 200, got {st_hero}"
    assert "image/webp" in ct_hero, f"/hero.webp bad Content-Type: {ct_hero!r}"
    assert not _looks_like_html(body_hero), "/hero.webp returned HTML fallback instead of WebP"
    assert sha256_bytes(body_hero) == sha256_bytes(expected_hero), (
        "/hero.webp bytes do not match tracked public/hero.webp"
    )
    results.append(("HTTPS portrait /hero.webp", f"200 ({ct_hero}, {len(body_hero)}B, SHA-256 matched)"))

    # 7. Icon & demo media spot checks
    expected_mark = (repo_root / "public" / "mark.svg").read_bytes()
    st_mark, hdrs_mark, body_mark = fetch_fn(
        "localhost", https_port, "GET", "/mark.svg", use_https=True, ssl_context=ssl_ctx
    )
    ct_mark = hdrs_mark.get("content-type", "").lower()
    assert st_mark == 200 and "image/svg+xml" in ct_mark, (
        f"/mark.svg expected 200 image/svg+xml, got {st_mark} {ct_mark!r}"
    )
    assert body_mark == expected_mark, "/mark.svg bytes differ from tracked public/mark.svg"

    for clip in ("original.mp4", "result.mp4"):
        expected_size = (repo_root / "public" / clip).stat().st_size
        st_mp4, hdrs_mp4, _ = fetch_fn(
            "localhost", https_port, "HEAD", f"/{clip}", use_https=True, ssl_context=ssl_ctx
        )
        ct_mp4 = hdrs_mp4.get("content-type", "").lower()
        cl_mp4 = hdrs_mp4.get("content-length", "")
        assert st_mp4 == 200 and "video/mp4" in ct_mp4, (
            f"/{clip} expected 200 video/mp4, got {st_mp4} {ct_mp4!r}"
        )
        assert cl_mp4 == str(expected_size), (
            f"/{clip} Content-Length {cl_mp4!r} != tracked {expected_size}"
        )
    results.append(("HTTPS icon & demo clips", "/mark.svg + /original.mp4 + /result.mp4 verified"))
    return results


def inspect_built_image(image_tag: str, repo_root: Path) -> tuple[bytes, dict[str, list[str]]]:
    """Inspect packaged files, non-root UID, nginx.conf, HTML assets, and public SHA-256 parity."""
    # Check UID & absence of hero.png
    uid_out = _run_cmd(
        ["docker", "run", "--rm", "--entrypoint", "/bin/sh", image_tag, "-c", "id -u"],
        timeout=30,
        label="inspect image UID",
    ).strip()
    assert uid_out.isdigit(), f"Unexpected UID output: {uid_out!r}"
    uid = int(uid_out)
    assert uid == EXPECTED_NGINX_UID and uid != 0, (
        f"Expected non-root Nginx UID {EXPECTED_NGINX_UID}, got {uid}"
    )

    # Check packaged nginx.conf SHA-256 matches tracked deploy/nginx.conf
    nginx_sha_out = _run_cmd(
        [
            "docker",
            "run",
            "--rm",
            "--entrypoint",
            "/bin/sh",
            image_tag,
            "-c",
            "sha256sum /etc/nginx/conf.d/default.conf",
        ],
        timeout=30,
        label="inspect packaged nginx.conf",
    ).strip()
    packaged_nginx_sha = nginx_sha_out.split()[0]
    expected_nginx_sha = sha256_file(repo_root / "deploy" / "nginx.conf")
    assert packaged_nginx_sha == expected_nginx_sha, (
        "Packaged /etc/nginx/conf.d/default.conf does not match tracked deploy/nginx.conf"
    )

    # Read packaged index.html
    index_bytes = subprocess.run(
        [
            "docker",
            "run",
            "--rm",
            "--entrypoint",
            "/bin/sh",
            image_tag,
            "-c",
            "cat /usr/share/nginx/html/index.html",
        ],
        capture_output=True,
        timeout=30,
        check=True,
    ).stdout
    assert len(index_bytes) > 0, "Packaged /usr/share/nginx/html/index.html is empty"
    built_assets = extract_built_html_assets(index_bytes.decode("utf-8"))

    # Verify all referenced JS/CSS assets exist and are non-empty, hero.png is absent,
    # and all 6 tracked public assets match tracked SHA-256 digests.
    check_paths = list(built_assets["scripts"]) + list(built_assets["stylesheets"])
    sh_parts = ["set -e", "test ! -e /usr/share/nginx/html/hero.png"]
    for ref in check_paths:
        norm = ref.lstrip("/")
        if ".." in Path(norm).parts:
            raise AssertionError(f"Unsafe asset path in index.html: {ref!r}")
        sh_parts.append(f"test -s /usr/share/nginx/html/{shlex.quote(norm)}")
    for asset in EXPECTED_PUBLIC_ASSETS:
        sh_parts.append(f"test -s /usr/share/nginx/html/{shlex.quote(asset)}")
        sh_parts.append(f"sha256sum /usr/share/nginx/html/{shlex.quote(asset)}")

    sha_out = _run_cmd(
        [
            "docker",
            "run",
            "--rm",
            "--entrypoint",
            "/bin/sh",
            image_tag,
            "-c",
            "; ".join(sh_parts),
        ],
        timeout=30,
        label="inspect packaged HTML assets and public digests",
    )
    packaged_hashes: dict[str, str] = {}
    for line in sha_out.splitlines():
        parts = line.strip().split()
        if len(parts) >= 2:
            digest, path_str = parts[0], parts[-1]
            packaged_hashes[Path(path_str).name] = digest

    for asset in EXPECTED_PUBLIC_ASSETS:
        expected_sha = sha256_file(repo_root / "public" / asset)
        actual_sha = packaged_hashes.get(asset)
        assert actual_sha == expected_sha, (
            f"Packaged /usr/share/nginx/html/{asset} digest mismatch"
        )

    print(
        f"[PASS] Image inspection: uid={uid}, nginx.conf matched, "
        f"{len(built_assets['scripts'])} JS + {len(built_assets['stylesheets'])} CSS verified, "
        f"all {len(EXPECTED_PUBLIC_ASSETS)} tracked public/ assets SHA-256 matched, hero.png absent"
    )
    return index_bytes, built_assets


def cleanup_resources(
    *,
    containers: list[str],
    image_tag: str | None,
    network_name: str | None,
    cert_volume: str | None,
    temp_dirs: list[Path],
    run_fn: Callable[..., subprocess.CompletedProcess] = subprocess.run,
) -> int:
    """Clean up ONLY this run's containers, image, network, cert volume, and temp dirs."""
    rc = 0
    for name in containers:
        try:
            insp = run_fn(
                ["docker", "container", "inspect", name],
                capture_output=True,
                text=True,
                timeout=15,
            )
            if insp.returncode == 0:
                rm = run_fn(
                    ["docker", "rm", "-f", name],
                    capture_output=True,
                    text=True,
                    timeout=20,
                )
                if rm.returncode != 0:
                    rc = rm.returncode
        except (OSError, subprocess.SubprocessError):
            rc = rc or 1

    if image_tag:
        try:
            insp = run_fn(
                ["docker", "image", "inspect", image_tag],
                capture_output=True,
                text=True,
                timeout=15,
            )
            if insp.returncode == 0:
                rm = run_fn(
                    ["docker", "rmi", "-f", image_tag],
                    capture_output=True,
                    text=True,
                    timeout=30,
                )
                if rm.returncode != 0:
                    rc = rm.returncode
        except (OSError, subprocess.SubprocessError):
            rc = rc or 1

    if network_name:
        try:
            insp = run_fn(
                ["docker", "network", "inspect", network_name],
                capture_output=True,
                text=True,
                timeout=15,
            )
            if insp.returncode == 0:
                rm = run_fn(
                    ["docker", "network", "rm", network_name],
                    capture_output=True,
                    text=True,
                    timeout=20,
                )
                if rm.returncode != 0:
                    rc = rm.returncode
        except (OSError, subprocess.SubprocessError):
            rc = rc or 1

    if cert_volume:
        try:
            insp = run_fn(
                ["docker", "volume", "inspect", cert_volume],
                capture_output=True,
                text=True,
                timeout=15,
            )
            if insp.returncode == 0:
                rm = run_fn(
                    ["docker", "volume", "rm", "-f", cert_volume],
                    capture_output=True,
                    text=True,
                    timeout=20,
                )
                if rm.returncode != 0:
                    rc = rm.returncode
        except (OSError, subprocess.SubprocessError):
            rc = rc or 1

    for td in temp_dirs:
        try:
            if td.exists():
                shutil.rmtree(td)
        except OSError:
            rc = rc or 1

    return rc


def combine_exit_codes(primary_rc: int, cleanup_rc: int) -> int:
    """Preserve the original failure exit code if cleanup also fails."""
    if primary_rc != 0:
        return primary_rc
    return cleanup_rc


def run_verification(repo_root: Path, run_id: str) -> int:
    safe_id = re.sub(r"[^a-zA-Z0-9_.-]", "-", run_id)
    image_tag = f"morphix-frontend-verify:{safe_id}"
    network_name = f"morphix-fe-net-{safe_id}"
    cert_volume = f"morphix-fe-certs-{safe_id}"
    upstream_container = f"morphix-fe-upstream-{safe_id}"
    app_container = f"morphix-fe-app-{safe_id}"

    created_containers: list[str] = []
    temp_dirs: list[Path] = []
    primary_rc = 0

    try:
        # 1. Static clean-checkout packaging validation
        sources = validate_dockerfile_inputs(repo_root, require_git_tracked=True)
        print(f"[PASS] Static clean-checkout validation: {len(sources)} COPY inputs verified")

        # 2. Clean BuildKit Docker build (local tag only, no push)
        build_env = os.environ.copy()
        build_env["DOCKER_BUILDKIT"] = "1"
        _run_cmd(
            [
                "docker",
                "build",
                "-f",
                "deploy/Dockerfile.frontend",
                "-t",
                image_tag,
                str(repo_root),
            ],
            timeout=300,
            env=build_env,
            label="docker build deploy/Dockerfile.frontend",
        )
        print(f"[PASS] Docker image built cleanly (local tag only): {image_tag}")

        # 3. Inspect built image contents and non-root UID
        index_bytes, built_assets = inspect_built_image(image_tag, repo_root)

        # 4. Generate short-lived test-only TLS certs and stage into read-only UID 101 volume
        cert_dir = Path(tempfile.mkdtemp(prefix=f"morphix-fe-certs-{safe_id}-"))
        temp_dirs.append(cert_dir)
        stub_dir = Path(tempfile.mkdtemp(prefix=f"morphix-fe-stub-{safe_id}-"))
        temp_dirs.append(stub_dir)
        os.chmod(stub_dir, 0o755)
        stub_conf = stub_dir / "upstream.conf"
        stub_conf.write_text(UPSTREAM_STUB_CONF, encoding="utf-8")
        os.chmod(stub_conf, 0o644)

        ca_crt, leaf_crt, leaf_key = generate_test_tls_certs(cert_dir)
        _run_cmd(["docker", "volume", "create", cert_volume], timeout=20, label="create cert volume")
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
                f"{cert_dir}:/src:ro",
                "-v",
                f"{cert_volume}:/certs:rw",
                image_tag,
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
            label="stage test TLS key for UID 101",
        )
        # Remove private keys from host temp dir immediately; keep only ca.crt for strict TLS verify.
        for secret_file in (leaf_key, cert_dir / "ca.key", leaf_crt):
            if secret_file.exists():
                secret_file.unlink()

        # 5. Disposable Docker bridge network + local upstream DNS/TCP aliases (backend-1, backend-2)
        _run_cmd(["docker", "network", "create", network_name], timeout=20, label="create bridge network")
        created_containers.append(upstream_container)
        _run_cmd(
            [
                "docker",
                "run",
                "-d",
                "--name",
                upstream_container,
                "--network",
                network_name,
                "--network-alias",
                "backend-1",
                "--network-alias",
                "backend-2",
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
                f"{stub_conf}:/etc/nginx/conf.d/default.conf:ro",
                image_tag,
            ],
            timeout=30,
            label="start disposable upstream alias stub",
        )

        # 6. Validate unmodified deploy/nginx.conf with `nginx -t`
        _run_cmd(
            [
                "docker",
                "run",
                "--rm",
                "--network",
                network_name,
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
                f"{cert_volume}:/etc/nginx/certs:ro",
                image_tag,
                "nginx",
                "-t",
            ],
            timeout=30,
            label="nginx -t unmodified config validation",
        )
        print("[PASS] Unmodified deploy/nginx.conf passed `nginx -t` with read-only UID 101 cert volume")

        # 7. Start hardened frontend container on dynamic loopback ports and verify over strict HTTPS
        created_containers.append(app_container)
        _run_cmd(
            [
                "docker",
                "run",
                "-d",
                "--name",
                app_container,
                "--network",
                network_name,
                "-p",
                "127.0.0.1::8080",
                "-p",
                "127.0.0.1::8443",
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
                f"{cert_volume}:/etc/nginx/certs:ro",
                image_tag,
            ],
            timeout=30,
            label="start frontend container",
        )

        http_port = resolve_container_port(app_container, 8080)
        https_port = resolve_container_port(app_container, 8443)

        # Wait for HTTPS listener readiness (bounded 30s)
        ssl_ctx = ssl.create_default_context(cafile=str(ca_crt))
        ssl_ctx.check_hostname = True
        ssl_ctx.verify_mode = ssl.CERT_REQUIRED
        deadline = time.monotonic() + 30.0
        ready = False
        while time.monotonic() < deadline:
            try:
                st, _, _ = http_fetch(
                    "localhost", https_port, "GET", "/", use_https=True, ssl_context=ssl_ctx, timeout=3.0
                )
                if st == 200:
                    ready = True
                    break
            except (OSError, http.client.HTTPException, ssl.SSLError):
                time.sleep(0.5)
        if not ready:
            raise RuntimeError(
                f"Frontend HTTPS listener on localhost:{https_port} did not become ready within 30s"
            )

        endpoint_results = verify_live_endpoints(
            http_port=http_port,
            https_port=https_port,
            ca_crt=ca_crt,
            expected_index_html=index_bytes,
            built_assets=built_assets,
            repo_root=repo_root,
        )
        for name, detail in endpoint_results:
            print(f"[PASS] {name}: {detail}")
        print(
            f"FRONTEND_DOCKER_SUMMARY: {len(endpoint_results)}/{len(endpoint_results)} "
            "live HTTP/HTTPS checks passed (note: upstream stub tests Nginx config only, not real backend)"
        )
    except Exception as exc:  # noqa: BLE001
        primary_rc = 1
        print(f"[FAIL] Frontend Docker verification failed: {redact_diagnostic(str(exc))}", file=sys.stderr)
        if app_container in created_containers:
            try:
                logs = subprocess.run(
                    ["docker", "logs", "--tail", "40", app_container],
                    capture_output=True,
                    text=True,
                    timeout=10,
                    check=False,
                )
                tail = redact_diagnostic(logs.stderr or logs.stdout)
                print(f"[DIAG] Frontend container log tail: {tail}", file=sys.stderr)
            except (OSError, subprocess.SubprocessError):
                pass
    finally:
        cleanup_rc = cleanup_resources(
            containers=created_containers,
            image_tag=image_tag,
            network_name=network_name,
            cert_volume=cert_volume,
            temp_dirs=temp_dirs,
        )
        print(f"FRONTEND_DOCKER_CLEANUP_EXIT_CODE={cleanup_rc}")

    return combine_exit_codes(primary_rc, cleanup_rc)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Build and verify Morphix AI frontend Docker image over HTTPS"
    )
    parser.add_argument(
        "--repo-root",
        default=str(Path(__file__).resolve().parents[1]),
        help="Repository root used as Docker build context",
    )
    parser.add_argument(
        "--run-id",
        default=f"local-{os.getpid()}",
        help="Unique run identifier for disposable tags, containers, network, and volume",
    )
    parser.add_argument(
        "--static-only",
        action="store_true",
        help="Run only static clean-checkout Dockerfile and dockerignore validation (no Docker)",
    )
    args = parser.parse_args(argv)
    repo_root = Path(args.repo_root).resolve()

    if args.static_only:
        try:
            sources = validate_dockerfile_inputs(repo_root, require_git_tracked=True)
            print(f"[PASS] Static validation only: {len(sources)} COPY inputs verified")
            return 0
        except Exception as exc:  # noqa: BLE001
            print(f"[FAIL] Static validation failed: {redact_diagnostic(str(exc))}", file=sys.stderr)
            return 1

    return run_verification(repo_root, args.run_id)


if __name__ == "__main__":
    raise SystemExit(main())
