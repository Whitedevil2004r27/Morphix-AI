"""Disposable Docker orchestrator for Morphix AI multi-instance PG 16 + Valkey integration test.

Builds the real control-plane, PostgreSQL 16, and Valkey 8 images locally, starts an isolated
per-run Docker network with ephemeral TLS certificates (`sslmode=verify-full`) and unique runtime
credentials, runs `scripts/test_control_plane_services.py`, prints redacted diagnostics on failure,
and always cleans up ONLY the resources created by this run while preserving the test exit code.
"""

from __future__ import annotations

import argparse
import os
import secrets
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parent
REPO_ROOT = SCRIPTS_DIR.parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import test_control_plane_services as svc_tests


def redact_text(text: str, secrets_to_hide: list[str]) -> str:
    redacted = text
    for secret in secrets_to_hide:
        if secret:
            redacted = redacted.replace(secret, "[REDACTED]")
    return redacted


def generate_test_tls_bundle(cert_dir: Path, *, hostname: str = "postgres") -> tuple[Path, Path, Path]:
    """Generate short-lived (1-day) test CA and server certificate matching `hostname` via openssl."""
    cert_dir.mkdir(parents=True, exist_ok=True)
    ca_key = cert_dir / "ca.key"
    ca_crt = cert_dir / "ca.crt"
    srv_key = cert_dir / "server.key"
    srv_csr = cert_dir / "server.csr"
    srv_crt = cert_dir / "server.crt"
    ext_file = cert_dir / "server.ext"

    ext_file.write_text(
        "basicConstraints=CA:FALSE\n"
        "keyUsage=digitalSignature,keyEncipherment\n"
        "extendedKeyUsage=serverAuth\n"
        f"subjectAltName=DNS:{hostname}\n",
        encoding="utf-8",
    )

    subprocess.check_call(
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
            "/CN=morphix-ci-test-ca",
            "-keyout",
            str(ca_key),
            "-out",
            str(ca_crt),
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        timeout=30,
    )
    subprocess.check_call(
        [
            "openssl",
            "req",
            "-newkey",
            "rsa:2048",
            "-nodes",
            "-subj",
            f"/CN={hostname}",
            "-keyout",
            str(srv_key),
            "-out",
            str(srv_csr),
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        timeout=30,
    )
    subprocess.check_call(
        [
            "openssl",
            "x509",
            "-req",
            "-in",
            str(srv_csr),
            "-CA",
            str(ca_crt),
            "-CAkey",
            str(ca_key),
            "-CAcreateserial",
            "-days",
            "1",
            "-extfile",
            str(ext_file),
            "-out",
            str(srv_crt),
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        timeout=30,
    )
    if os.name != "nt":
        os.chmod(cert_dir, 0o755)
        os.chmod(ca_crt, 0o644)
        os.chmod(srv_crt, 0o644)
        os.chmod(srv_key, 0o644)  # copied to /tmp/pg-certs inside PG container with chown 70:70 & chmod 600
    return ca_crt, srv_crt, srv_key


def wait_pg_ready(pg_container: str, migrator_pass: str, deadline_seconds: int = 60) -> None:
    """Wait until init scripts finish AND the real TCP+TLS PostgreSQL server accepts connections."""
    end_at = time.monotonic() + deadline_seconds
    while time.monotonic() < end_at:
        res = subprocess.run(
            [
                "docker",
                "exec",
                "-e",
                f"PGPASSWORD={migrator_pass}",
                "-e",
                "PGSSLMODE=require",
                pg_container,
                "psql",
                "-h",
                "127.0.0.1",
                "-U",
                "morphix_migrator",
                "-d",
                "morphix",
                "-tAc",
                "SELECT 1 FROM pg_roles WHERE rolname='morphix_app' AND to_regclass('public.workspaces') IS NOT NULL",
            ],
            capture_output=True,
            check=False,
            text=True,
            timeout=10,
        )
        if res.returncode == 0 and res.stdout.strip() == "1":
            return
        time.sleep(2.0)
    raise RuntimeError(f"PostgreSQL container {pg_container} not ready within {deadline_seconds}s")


def wait_valkey_ready(valkey_container: str, valkey_pass: str, deadline_seconds: int = 30) -> None:
    end_at = time.monotonic() + deadline_seconds
    while time.monotonic() < end_at:
        res = subprocess.run(
            [
                "docker",
                "exec",
                "-e",
                f"REDISCLI_AUTH={valkey_pass}",
                valkey_container,
                "valkey-cli",
                "ping",
            ],
            capture_output=True,
            check=False,
            text=True,
            timeout=10,
        )
        if res.returncode == 0 and "PONG" in res.stdout:
            return
        time.sleep(1.0)
    raise RuntimeError(f"Valkey container {valkey_container} not ready within {deadline_seconds}s")


def print_sanitized_diagnostics(containers: list[str], secrets_to_hide: list[str]) -> None:
    print("--- SANITIZED DIAGNOSTICS ---", file=sys.stderr)
    for cname in containers:
        info = subprocess.run(
            [
                "docker",
                "inspect",
                "--format",
                "Status={{.State.Status}} Health={{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}} ExitCode={{.State.ExitCode}}",
                cname,
            ],
            capture_output=True,
            check=False,
            text=True,
            timeout=10,
        )
        if info.returncode == 0:
            print(f"[{cname}] {info.stdout.strip()}", file=sys.stderr)
        logs = subprocess.run(
            ["docker", "logs", "--tail", "60", cname],
            capture_output=True,
            check=False,
            text=True,
            timeout=10,
        )
        combined = (logs.stdout or "") + (logs.stderr or "")
        if combined.strip():
            print(redact_text(combined.strip(), secrets_to_hide), file=sys.stderr)


def build_control_plane_env(
    *,
    pg_app_pass: str,
    valkey_pass: str,
    trusted_proxy_ip: str = "127.0.0.1",
    session_limit: int = 3,
    global_limit: int = 300,
) -> list[str]:
    proxies = ["127.0.0.1"] if trusted_proxy_ip == "127.0.0.1" else ["127.0.0.1", trusted_proxy_ip]
    pairs = {
        "MORPHIX_DEPLOYMENT_PROFILE": "public",
        "MORPHIX_ORIGINS": '["https://staging.example.org"]',
        "MORPHIX_ALLOWED_HOSTS": '["127.0.0.1","localhost"]',
        "MORPHIX_TRUSTED_PROXIES": "[" + ",".join(f'"{p}"' for p in proxies) + "]",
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


def run_orchestrated_test(run_id: str, *, session_limit: int = 3) -> int:
    net_name = f"morphix-svc-net-{run_id}"
    img_cp = f"morphix-cp-svc:{run_id}"
    img_pg = f"morphix-pg-svc:{run_id}"
    img_vk = f"morphix-vk-svc:{run_id}"
    c_pg = f"morphix-svc-pg-{run_id}"
    c_vk = f"morphix-svc-vk-{run_id}"
    c_a = f"morphix-svc-cp-a-{run_id}"
    c_b = f"morphix-svc-cp-b-{run_id}"
    all_containers = [c_a, c_b, c_vk, c_pg]
    all_images = [img_cp, img_pg, img_vk]

    pg_migrator_pass = secrets.token_hex(16)
    pg_app_pass = secrets.token_hex(16)
    valkey_pass = secrets.token_hex(16)
    secret_values = [pg_migrator_pass, pg_app_pass, valkey_pass]

    tmp_dir = Path(tempfile.mkdtemp(prefix=f"morphix-svc-{run_id}-"))
    cert_dir = tmp_dir / "certs"
    vk_conf = tmp_dir / "valkey.conf"
    test_rc = 1

    try:
        if os.name != "nt":
            os.chmod(tmp_dir, 0o755)
        ca_crt, _, _ = generate_test_tls_bundle(cert_dir, hostname="postgres")
        vk_conf.write_text(
            f"requirepass {valkey_pass}\nsave \"\"\nappendonly no\nmaxmemory 64mb\nmaxmemory-policy allkeys-lru\n",
            encoding="utf-8",
        )
        if os.name != "nt":
            os.chmod(vk_conf, 0o644)

        # Build the three local disposable images
        subprocess.check_call(
            ["docker", "build", "-f", "deploy/Dockerfile.control-plane", "-t", img_cp, "."],
            cwd=REPO_ROOT,
        )
        cp_img_id = subprocess.check_output(
            ["docker", "image", "inspect", "--format", "{{.Id}}", img_cp], text=True
        ).strip()
        print(f"CONTROL_PLANE_IMAGE_ID={cp_img_id}")

        subprocess.check_call(
            ["docker", "build", "-f", "deploy/Dockerfile.postgres", "-t", img_pg, "deploy"],
            cwd=REPO_ROOT,
        )
        subprocess.check_call(
            ["docker", "build", "-f", "deploy/Dockerfile.valkey", "-t", img_vk, "deploy"],
            cwd=REPO_ROOT,
        )

        # Isolated per-run network; resolve exact bridge gateway IP for narrow proxy trust
        subprocess.check_call(["docker", "network", "create", net_name], stdout=subprocess.DEVNULL)
        net_gateway = subprocess.check_output(
            ["docker", "network", "inspect", "--format", "{{(index .IPAM.Config 0).Gateway}}", net_name],
            text=True,
        ).strip()
        if not net_gateway:
            raise RuntimeError(f"Could not determine gateway IP for network {net_name}")

        # Start PostgreSQL 16 (internal only, zero host ports, TLS enabled, Schema 31 + morphix_app role)
        pg_boot = (
            "mkdir -p /tmp/pg-certs && "
            "cp /etc/postgresql/certs-src/server.crt /etc/postgresql/certs-src/server.key /tmp/pg-certs/ && "
            "chown 70:70 /tmp/pg-certs/server.key && chmod 600 /tmp/pg-certs/server.key && "
            "exec docker-entrypoint.sh postgres -c ssl=on "
            "-c ssl_cert_file=/tmp/pg-certs/server.crt "
            "-c ssl_key_file=/tmp/pg-certs/server.key"
        )
        subprocess.check_call(
            [
                "docker",
                "run",
                "-d",
                "--name",
                c_pg,
                "--network",
                net_name,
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
                f"{REPO_ROOT / 'backend' / 'app' / 'models' / 'postgres_schema.sql'}:/docker-entrypoint-initdb.d/01_schema.sql:ro",
                "-v",
                f"{REPO_ROOT / 'deploy' / 'postgres-init-roles.sh'}:/docker-entrypoint-initdb.d/02_roles.sh:ro",
                "-v",
                f"{cert_dir}:/etc/postgresql/certs-src:ro",
                "--entrypoint",
                "sh",
                img_pg,
                "-c",
                pg_boot,
            ],
            stdout=subprocess.DEVNULL,
        )
        wait_pg_ready(c_pg, pg_migrator_pass, deadline_seconds=60)
        print("[PASS] PostgreSQL 16 TLS container ready with schema and morphix_app role")

        # Start Valkey 8 (internal only, password via mounted read-only config file)
        subprocess.check_call(
            [
                "docker",
                "run",
                "-d",
                "--name",
                c_vk,
                "--network",
                net_name,
                "--network-alias",
                "valkey",
                "-v",
                f"{vk_conf}:/etc/valkey/valkey.conf:ro",
                img_vk,
                "valkey-server",
                "/etc/valkey/valkey.conf",
            ],
            stdout=subprocess.DEVNULL,
        )
        wait_valkey_ready(c_vk, valkey_pass, deadline_seconds=30)
        print("[PASS] Valkey 8 container ready with authentication")

        # Start Control-Plane Instances A and B (loopback dynamic ports, isolated disposable storage)
        env_args = build_control_plane_env(
            pg_app_pass=pg_app_pass,
            valkey_pass=valkey_pass,
            trusted_proxy_ip=net_gateway,
            session_limit=session_limit,
        )
        for cname in (c_a, c_b):
            subprocess.check_call(
                [
                    "docker",
                    "run",
                    "-d",
                    "--name",
                    cname,
                    "--network",
                    net_name,
                    "-p",
                    "127.0.0.1::8000",
                    "-v",
                    f"{ca_crt}:/etc/morphix/certs/ca.crt:ro",
                    *env_args,
                    img_cp,
                ],
                stdout=subprocess.DEVNULL,
            )

        svc_tests.wait_container_healthy(c_a, deadline_seconds=90)
        svc_tests.wait_container_healthy(c_b, deadline_seconds=90)
        url_a = svc_tests.resolve_container_url(c_a, 8000)
        url_b = svc_tests.resolve_container_url(c_b, 8000)
        print(f"[PASS] Control planes healthy: A={url_a}, B={url_b}")

        results = svc_tests.run_integration_suite(
            url_a=url_a,
            url_b=url_b,
            container_a=c_a,
            container_b=c_b,
            valkey_container=c_vk,
            session_limit=session_limit,
        )
        passed = sum(1 for _, ok, _ in results if ok)
        total = len(results)
        print(f"SERVICES_INTEGRATION_SUMMARY: {passed}/{total} checks passed")
        test_rc = 0 if passed == total else 1
        if test_rc != 0:
            print_sanitized_diagnostics(all_containers, secret_values)
    except (RuntimeError, OSError, ValueError, subprocess.SubprocessError) as exc:
        print(f"[ERROR] Orchestration failed: {redact_text(str(exc), secret_values)}", file=sys.stderr)
        print_sanitized_diagnostics(all_containers, secret_values)
        test_rc = 1
    finally:
        cleanup_rc = 0
        for cname in all_containers:
            chk = subprocess.run(
                ["docker", "container", "inspect", cname],
                check=False,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            if chk.returncode == 0:
                rm = subprocess.run(
                    ["docker", "rm", "-f", cname],
                    check=False,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                if rm.returncode != 0:
                    cleanup_rc = rm.returncode
        net_chk = subprocess.run(
            ["docker", "network", "inspect", net_name],
            check=False,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        if net_chk.returncode == 0:
            rm_net = subprocess.run(
                ["docker", "network", "rm", net_name],
                check=False,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            if rm_net.returncode != 0:
                cleanup_rc = rm_net.returncode
        for img in all_images:
            img_chk = subprocess.run(
                ["docker", "image", "inspect", img],
                check=False,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            if img_chk.returncode == 0:
                rm_img = subprocess.run(
                    ["docker", "rmi", "-f", img],
                    check=False,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                if rm_img.returncode != 0:
                    cleanup_rc = rm_img.returncode
        shutil.rmtree(tmp_dir, ignore_errors=True)
        print(f"SERVICES_CLEANUP_EXIT_CODE={cleanup_rc}")

    # Preserve original test failure even if cleanup succeeded (or report cleanup failure too).
    return test_rc if test_rc != 0 else cleanup_rc


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Orchestrate disposable PG 16 + Valkey 8 + 2x control-plane integration test"
    )
    parser.add_argument("--run-id", default=secrets.token_hex(4))
    parser.add_argument("--session-limit", type=int, default=3)
    args = parser.parse_args(argv)
    return run_orchestrated_test(args.run_id, session_limit=args.session_limit)


if __name__ == "__main__":
    raise SystemExit(main())
