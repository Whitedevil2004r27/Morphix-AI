"""Unit and negative tests for scripts/verify_frontend_docker.py (stdlib unittest).

Validates static Dockerfile packaging rules, case-sensitive input detection,
dockerignore allowlist invariants, HTML asset extraction, MIME/non-HTML guards
against SPA fallback masking missing assets, and cleanup exit-code preservation.
Does NOT substitute for live Linux Docker build and HTTPS verification.
"""

from __future__ import annotations

import hashlib
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parent
REPO_ROOT = SCRIPTS_DIR.parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import verify_frontend_docker as vfd


def _make_disposable_fixture(tmp_dir: Path) -> Path:
    """Create a minimal disposable frontend repo layout for positive/negative testing."""
    root = tmp_dir / "repo"
    (root / "public").mkdir(parents=True)
    (root / "src").mkdir(parents=True)
    (root / "deploy").mkdir(parents=True)

    for fname in (
        "package.json",
        "package-lock.json",
        "index.html",
        "vite.config.js",
        "main.jsx",
        "Home.jsx",
        "Studio.jsx",
        "Player.jsx",
        "Face.jsx",
        "scene.js",
        "style.css",
        "editor.css",
    ):
        (root / fname).write_text("// stub\n", encoding="utf-8")
    (root / "src" / "app.js").write_text("export const ok = true;\n", encoding="utf-8")
    (root / "deploy" / "nginx.conf").write_text("server {}\n", encoding="utf-8")
    for asset in vfd.EXPECTED_PUBLIC_ASSETS:
        (root / "public" / asset).write_bytes(b"synthetic-" + asset.encode("ascii"))

    shutil.copy2(REPO_ROOT / "deploy" / "Dockerfile.frontend", root / "deploy" / "Dockerfile.frontend")
    shutil.copy2(
        REPO_ROOT / "deploy" / "Dockerfile.frontend.dockerignore",
        root / "deploy" / "Dockerfile.frontend.dockerignore",
    )
    return root


class TestFrontendDockerVerification(unittest.TestCase):
    def test_repo_dockerfile_and_dockerignore_pass_static_validation(self) -> None:
        sources = vfd.validate_dockerfile_inputs(REPO_ROOT, require_git_tracked=True)
        self.assertIn("package.json", sources)
        self.assertIn("package-lock.json", sources)
        self.assertIn("Face.jsx", sources)
        self.assertIn("public", sources)
        self.assertIn("src", sources)
        self.assertIn("deploy/nginx.conf", sources)
        self.assertNotIn("hero.png", sources)

    def test_negative_missing_required_copy_input_fails(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = _make_disposable_fixture(Path(td))
            # Positive baseline first
            vfd.validate_dockerfile_inputs(root, require_git_tracked=False)

            # Reintroduce stale hero.png (absent on disk) into Dockerfile COPY list
            df = root / "deploy" / "Dockerfile.frontend"
            df.write_text(
                df.read_text(encoding="utf-8").replace("editor.css ./", "editor.css hero.png ./"),
                encoding="utf-8",
            )
            with self.assertRaises(AssertionError) as ctx:
                vfd.validate_dockerfile_inputs(root, require_git_tracked=False)
            self.assertIn("missing_or_case_mismatch:hero.png", str(ctx.exception))

    def test_negative_missing_public_asset_fails(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = _make_disposable_fixture(Path(td))
            (root / "public" / "hero.webp").unlink()
            with self.assertRaises(AssertionError) as ctx:
                vfd.validate_dockerfile_inputs(root, require_git_tracked=False)
            self.assertIn("missing_public_asset:public/hero.webp", str(ctx.exception))

    def test_negative_linux_case_mismatch_fails_even_on_windows(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = _make_disposable_fixture(Path(td))
            df = root / "deploy" / "Dockerfile.frontend"
            df.write_text(
                df.read_text(encoding="utf-8").replace("Face.jsx", "face.jsx"),
                encoding="utf-8",
            )
            with self.assertRaises(AssertionError) as ctx:
                vfd.validate_dockerfile_inputs(root, require_git_tracked=False)
            self.assertIn("missing_or_case_mismatch:face.jsx", str(ctx.exception))

    def test_negative_dockerignore_allowing_dist_or_hero_png_fails(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = _make_disposable_fixture(Path(td))
            ign = root / "deploy" / "Dockerfile.frontend.dockerignore"
            ign.write_text(ign.read_text(encoding="utf-8") + "\n!dist/\n!hero.png\n", encoding="utf-8")
            with self.assertRaises(AssertionError) as ctx:
                vfd.validate_dockerfile_inputs(root, require_git_tracked=False)
            self.assertIn("dockerignore_must_not_allow:dist", str(ctx.exception))
            self.assertIn("dockerignore_must_not_allow:hero.png", str(ctx.exception))

    def test_extract_built_html_assets(self) -> None:
        html = (
            '<!doctype html><html><head>'
            '<title>Morphix AI</title>'
            '<link rel="icon" href="/mark.svg" />'
            '<script type="module" crossorigin src="/assets/index-Abc123.js"></script>'
            '<link rel="stylesheet" crossorigin href="/assets/index-Def456.css">'
            '</head><body><div id="root"></div></body></html>'
        )
        assets = vfd.extract_built_html_assets(html)
        self.assertEqual(assets["scripts"], ["/assets/index-Abc123.js"])
        self.assertEqual(assets["stylesheets"], ["/assets/index-Def456.css"])
        self.assertEqual(assets["icons"], ["/mark.svg"])

        with self.assertRaises(AssertionError):
            vfd.extract_built_html_assets("<!doctype html><html><body>no assets</body></html>")

    def test_verify_live_endpoints_passes_valid_responses_and_rejects_html_fallback_for_assets(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = _make_disposable_fixture(Path(td))
            index_html = (
                b'<!doctype html><html><head><title>Morphix AI</title>'
                b'<script type="module" src="/assets/index-123.js"></script>'
                b'<link rel="stylesheet" href="/assets/index-456.css"></head></html>'
            )
            built_assets = vfd.extract_built_html_assets(index_html.decode("utf-8"))
            sec_hdrs = {
                "strict-transport-security": "max-age=63072000; includeSubDomains",
                "x-content-type-options": "nosniff",
                "x-frame-options": "DENY",
            }

            def make_fetcher(corrupt_hero_to_html: bool = False):
                def _fetch(host, port, method, path, *, use_https, ssl_context=None, host_header=None):
                    if not use_https:
                        return 301, {"location": "https://localhost:8443/"}, b""
                    if path in ("/", "/studio", "/nonexistent-spa-check"):
                        return 200, {**sec_hdrs, "content-type": "text/html; charset=utf-8"}, index_html
                    if path == "/assets/index-123.js":
                        return 200, {**sec_hdrs, "content-type": "application/javascript"}, b"console.log(1);"
                    if path == "/assets/index-456.css":
                        return 200, {**sec_hdrs, "content-type": "text/css"}, b"body{margin:0}"
                    if path == "/hero.webp":
                        if corrupt_hero_to_html:
                            return 200, {**sec_hdrs, "content-type": "text/html"}, index_html
                        return 200, {**sec_hdrs, "content-type": "image/webp"}, (root / "public" / "hero.webp").read_bytes()
                    if path == "/mark.svg":
                        return 200, {**sec_hdrs, "content-type": "image/svg+xml"}, (root / "public" / "mark.svg").read_bytes()
                    if path in ("/original.mp4", "/result.mp4") and method == "HEAD":
                        sz = (root / "public" / path.lstrip("/")).stat().st_size
                        return 200, {**sec_hdrs, "content-type": "video/mp4", "content-length": str(sz)}, b""
                    return 404, {}, b"not found"

                return _fetch

            ok = vfd.verify_live_endpoints(
                http_port=8080,
                https_port=8443,
                ca_crt=None,
                expected_index_html=index_html,
                built_assets=built_assets,
                repo_root=root,
                fetch_fn=make_fetcher(corrupt_hero_to_html=False),
            )
            self.assertEqual(len(ok), 7)

            # SPA HTML fallback served for /hero.webp MUST fail!
            with self.assertRaises(AssertionError):
                vfd.verify_live_endpoints(
                    http_port=8080,
                    https_port=8443,
                    ca_crt=None,
                    expected_index_html=index_html,
                    built_assets=built_assets,
                    repo_root=root,
                    fetch_fn=make_fetcher(corrupt_hero_to_html=True),
                )

    def test_combine_exit_codes_preserves_original_failure_and_redacts_secrets(self) -> None:
        self.assertEqual(vfd.combine_exit_codes(1, 0), 1)
        self.assertEqual(vfd.combine_exit_codes(2, 1), 2)
        self.assertEqual(vfd.combine_exit_codes(0, 1), 1)
        self.assertEqual(vfd.combine_exit_codes(0, 0), 0)

        secret_hex = hashlib.sha256(b"secret").hexdigest()
        redacted = vfd.redact_diagnostic(
            f"-----BEGIN PRIVATE KEY-----\nerr postgresql://u:pw@h/db {secret_hex}"
        )
        self.assertNotIn("pw", redacted)
        self.assertNotIn(secret_hex, redacted)


if __name__ == "__main__":
    unittest.main()
