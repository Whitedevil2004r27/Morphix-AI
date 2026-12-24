"""Foreground Windows supervisor. No daemon, downloads or process termination."""

import argparse
import http.client
import json
import os
import shutil
import socket
import subprocess
import sys
import threading
import time
import webbrowser
from pathlib import Path
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
HOST = "127.0.0.1"
HOME = "http://127.0.0.1:5174/"


def preflight(cfg):
    import psutil

    from app.engine.device import cpu_name
    from app.engine.models import model_inventory

    if sys.version_info[:2] != (3, 11):
        raise RuntimeError("Use backend Python 3.11. See backend/README.md.")
    for port in (8000, 5174):
        with socket.socket() as s:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            try:
                s.bind((HOST, port))
            except OSError:
                raise RuntimeError(
                    f"Port {port} busy or unavailable. No processes stopped."
                ) from None
    if HOME.rstrip("/") not in cfg.origins:
        raise RuntimeError("Include the local Studio origin in MORPHIX_ORIGINS.")
    storage = cfg.storage
    storage.mkdir(parents=True, exist_ok=True, mode=0o700)
    free = shutil.disk_usage(storage).free
    print(
        cpu_name(),
        sys.version.split()[0],
        "RAM MiB total / available",
        psutil.virtual_memory().total // 1048576,
        psutil.virtual_memory().available // 1048576,
        "disk MiB free",
        free // 1048576,
        flush=True,
    )
    if free < 2 * 1024**3:
        raise RuntimeError("Free at least 2 GiB on the storage volume.")
    for name, cmd in (
        ("Python", [sys.executable, "-m", "pip", "check"]),
        ("Node", ["npm.cmd", "ls", "--offline", "--depth=0"]),
    ):
        if subprocess.run(cmd, cwd=ROOT, stdout=subprocess.DEVNULL, timeout=90).returncode:
            raise RuntimeError(f"{name} dependency check failed. See backend/README.md.")
    from importlib.metadata import version

    from packaging.requirements import Requirement

    for line in (
        (ROOT / "backend/requirements.txt").read_text(encoding="utf-8-sig").splitlines()
    ):
        if not line.strip() or line.startswith("#"):
            continue
        dependency = Requirement(line)
        if version(dependency.name) not in dependency.specifier:
            raise RuntimeError(
                f"Check installed version of {dependency.name} against backend/requirements.txt."
            )
    models = model_inventory()
    required = {
        "yunet",
        "mediapipe_face_landmarker",
        "ghost_1_256",
        "arcface_w600k_r50",
        "arcface_converter_ghost",
    }
    if not all(models.get(k, {}).get("verified") for k in required):
        raise RuntimeError(
            "Missing or damaged model. Check MODEL_LICENSES.md and local manifest."
        )
    print("Dependencies and all five model checksums verified. Ports available.", flush=True)


def ready(port, path, server, thread):
    deadline = time.monotonic() + 90
    while time.monotonic() < deadline and thread.is_alive():
        if server.started:
            conn = http.client.HTTPConnection(HOST, port, timeout=10)
            try:
                conn.request("GET", path)
                response = conn.getresponse()
                data = response.read()
                if response.status == 200 and (
                    port != 8000 or json.loads(data)["status"] == "ok"
                ):
                    return
            except OSError:
                pass
            finally:
                conn.close()
        time.sleep(0.25)
    raise RuntimeError(f"Local service {port} did not become healthy.")


def serve(cfg, state, no_browser):
    import uvicorn
    from starlette.applications import Starlette
    from starlette.responses import Response
    from starlette.staticfiles import StaticFiles

    from app.api.workspace import active_jobs
    from app.database import db
    from app.main import create_app

    if subprocess.run(
        ["npm.cmd", "run", "build", "--offline"], cwd=ROOT, timeout=180
    ).returncode:
        raise RuntimeError("Frontend build failed. Check installed dependencies.")
    api = create_app(cfg)
    ui = Starlette()
    ui.mount("/", StaticFiles(directory=ROOT / "dist", html=True))

    from starlette.middleware.base import BaseHTTPMiddleware

    async def local(request, call_next):
        if (
            request.headers.getlist("host") != ["127.0.0.1:5174"]
            or request.client.host != HOST
        ):
            return Response(status_code=403)
        response = await call_next(request)
        response.headers.update(
            {
                "X-Frame-Options": "DENY",
                "Cache-Control": "no-store",
                "Referrer-Policy": "no-referrer",
                "X-Content-Type-Options": "nosniff",
                "Content-Security-Policy": "default-src 'self'; connect-src 'self' http://127.0.0.1:8000; style-src 'self' 'unsafe-inline'; img-src 'self' blob: data:; media-src 'self' blob:; object-src 'none'; frame-ancestors 'none'; base-uri 'none'",
            }
        )
        return response

    ui.add_middleware(BaseHTTPMiddleware, dispatch=local)
    services = []
    token = uuid4().hex
    stop = state.with_name(token + ".stop")
    try:
        for app, port, path in ((api, 8000, "/api/v1/health"), (ui, 5174, "/")):
            server = uvicorn.Server(
                uvicorn.Config(
                    app,
                    host=HOST,
                    port=port,
                    proxy_headers=False,
                    access_log=False,
                    limit_concurrency=48,
                    log_level="warning",
                )
            )
            thread = threading.Thread(target=server.run)
            services.append((server, thread))
            thread.start()
            ready(port, path, server, thread)
        import psutil

        tmp = state.with_name(token + ".tmp")
        with tmp.open("x") as f:
            json.dump(
                dict(instance=token, pid=os.getpid(), started=psutil.Process().create_time()),
                f,
            )
        tmp.replace(state)
        print(
            "Morphix AI ready",
            HOME,
            "Keep this window open. Ctrl+C or stop-morphix.ps1 to drain.",
            flush=True,
        )
        if not no_browser:
            webbrowser.open(HOME)
        while not stop.exists() and all(t.is_alive() for _, t in services):
            time.sleep(0.3)
    except KeyboardInterrupt:
        pass
    finally:
        api.state.draining = True
        # Only signal servers created in this invocation. Let requests finish before
        # lifespan teardown shuts down the single worker.
        for server, thread in reversed(services):
            if server.config.port == 8000 and server.started and thread.is_alive():
                print("Waiting for active jobs to finish...", flush=True)
                while thread.is_alive():
                    with db(cfg) as c:
                        if not active_jobs(c) and not server.server_state.tasks:
                            break
                    time.sleep(0.4)
            server.should_exit = True
            thread.join()
        if state.exists() and json.loads(state.read_text())["instance"] == token:
            state.unlink()
        stop.unlink(missing_ok=True)


def stop_owned(state):
    from uuid import UUID

    import psutil

    if not state.is_file() or state.is_symlink():
        print("No running launcher found.")
        return
    info = json.loads(state.read_text())
    try:
        process = psutil.Process(info["pid"])
        if (
            process.create_time() != info["started"]
            or str(Path(__file__).resolve()) not in process.cmdline()
        ):
            raise RuntimeError("Launcher identity changed. No stop requested.")
    except psutil.NoSuchProcess:
        print("Launcher is no longer running.")
        return
    token = UUID(info["instance"]).hex
    signal = state.with_name(token + ".stop")
    if not signal.exists():
        signal.touch(exist_ok=False)
    print("Shutdown requested. Allow active processing to finish.", flush=True)
    process.wait()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["start", "stop", "check"])
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()
    from app.config import EDITION, VERSION, Settings

    cfg = Settings()
    state = cfg.storage / "launcher.json"
    if args.action == "stop":
        stop_owned(state)
        return
    print("Morphix AI", VERSION, EDITION, flush=True)
    preflight(cfg)
    if args.action == "start":
        serve(cfg, state, args.no_browser)


if __name__ == "__main__":
    try:
        main()
    except RuntimeError as e:
        sys.exit(str(e))
    except Exception as e:
        sys.exit(
            f"Launcher failed ({type(e).__name__}). Check Python, npm, configuration and storage. See backend/README.md."
        )
