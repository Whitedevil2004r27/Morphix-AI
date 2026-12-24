"""Run against a local API with ONLY the bundled synthetic pair. Results stay in private storage."""

import json
import logging
import os
import secrets
import shutil
import subprocess
import time
from pathlib import Path

import psutil
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import app

base = Path(__file__).resolve().parents[1]
folder = Path(os.environ["LOCALAPPDATA"]) / "MorphixAI/storage/verification/phase28"
if Settings().storage != folder / "bench":
    raise RuntimeError("Use the dedicated phase28/bench storage directory.")


def sample():
    vm = psutil.virtual_memory()
    disk = psutil.disk_io_counters()
    freq = psutil.cpu_freq()
    row = dict(
        epoch=time.time(),
        cpu=psutil.cpu_percent(),
        mhz=freq.current if freq else None,
        avail=vm.available // 1048576,
        rss=psutil.Process().memory_info().rss // 1048576,
        free=shutil.disk_usage(folder).free // 1048576,
        read=disk.read_bytes if disk else None,
        write=disk.write_bytes if disk else None,
    )
    try:
        fields = (
            subprocess.check_output(
                [
                    "nvidia-smi",
                    "--query-gpu=temperature.gpu,clocks.gr,utilization.gpu,memory.used",
                    "--format=csv,noheader,nounits",
                ],
                timeout=3,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
            .decode()
            .splitlines()[0]
        )
        row.update(
            zip(("temp", "clock", "gpu", "vram"), map(int, fields.split(",")), strict=True)
        )
    except (OSError, ValueError, subprocess.SubprocessError, IndexError):
        pass
    return row


def run(repeat=False):
    logging.getLogger("morphix").setLevel(logging.WARNING)
    print(
        subprocess.check_output(["powercfg", "/getactivescheme"])
        .decode(errors="replace")
        .strip()
    )
    with TestClient(
        app,
        base_url="http://127.0.0.1",
        client=("127.0.0.1", 51002),
        headers={"X-Workspace-Key": secrets.token_hex(32)},
    ) as client:
        client.base_url = "http://127.0.0.1/api/v1/"

        def post(url, **data):
            r = client.post(url, json=dict(consent=True, **data))
            if r.is_error:
                raise RuntimeError(r.text)
            return r.json()

        def wait(url):
            checkpoint = 0
            samples = []
            began = time.monotonic()
            deadline = time.monotonic() + 900
            while time.monotonic() < deadline:
                r = client.get(url)
                r.raise_for_status()
                job = r.json()
                if time.monotonic() >= checkpoint:
                    row = sample()
                    row.update(
                        seconds=round(time.monotonic() - began, 2),
                        frames=job.get("frames_done"),
                        state=job["state"],
                    )
                    samples.append(row)
                    (folder / f"{tag}{seconds}-{url.split('/')[0]}.json").write_text(
                        json.dumps(samples)
                    )
                    checkpoint = time.monotonic() + 3
                    if (
                        row["avail"] < 650
                        or row["free"] < 2048
                        or row.get("temp", 0) > 86
                        or row.get("vram", 0) > 3920
                    ):
                        client.post(url.split("?")[0] + "/cancel", json={})
                        raise RuntimeError("Resource guard", row)
                if job["state"] == "completed":
                    return job
                if job["state"] in ("failed", "cancelled"):
                    raise RuntimeError(job.get("error") or job.get("error_message"))
                time.sleep(0.35)
            raise TimeoutError(url)

        def upload(path, kind):
            with path.open("rb") as f:
                r = client.post(
                    "media?kind=" + kind,
                    files={"file": (path.name, f)},
                    headers={"X-Consent": "true"},
                )
                r.raise_for_status()
                return r.json()["id"]

        ref = upload(base / "public/result.webp", "reference")
        cases = [(6, 480), (30, 480), (60, 480), (15, 720), (30, 720), (60, 720)]
        for seconds, edge in [(6, 480)] if repeat else cases:
            if not repeat and (folder / f"{edge}-{seconds}-0-balanced.json").exists():
                continue
            for _ in range(60):
                row = sample()
                if row["avail"] >= 1500 and row["free"] >= 2048:
                    break
                print("Waiting for headroom", row)
                time.sleep(5)
            else:
                raise RuntimeError("Insufficient headroom")
            tag = f"{edge}-" if not repeat else "repeat-"
            src = base / "public/original.mp4"
            fixture = folder / f"synthetic-{tag}{seconds}.mp4"
            subprocess.run(
                [
                    str(base / "node_modules/@ffmpeg-installer/win32-x64/ffmpeg.exe"),
                    "-loglevel",
                    "error",
                    "-y",
                    "-stream_loop",
                    "-1",
                    "-i",
                    str(src),
                    "-vf",
                    f"fps=24,scale={edge}:{edge}",
                    "-t",
                    str(seconds),
                    "-c:v",
                    "libx264",
                    "-pix_fmt",
                    "yuv420p",
                    "-c:a",
                    "aac",
                    "-ar",
                    "48000",
                    "-ac",
                    "2",
                    str(fixture),
                ],
                check=True,
            )
            src = fixture
            mid = upload(src, "video")
            did = post("detections", video_id=mid, sample_fps=12)["id"]
            det = wait("detections/" + did + "?include_frames=true")
            print("detected", seconds, len(det["tracks"]), flush=True)
            pid = post(
                "projects",
                name=f"Synthetic export QA {seconds}s",
                video_id=mid,
                assignments=[
                    dict(
                        track_id=det["tracks"][0]["track_id"],
                        detection_id=did,
                        reference_id=ref,
                        face_index=0,
                    )
                ],
            )["id"]
            if seconds == 15:
                test = post("jobs", project_id=pid, detection_id=did)["id"]
                while True:
                    status = client.get("jobs/" + test).json()
                    if status["state"] in ("completed", "failed", "cancelled"):
                        raise RuntimeError(status["state"])
                    if status["frames_done"] > 0:
                        break
                    time.sleep(0.2)
                start = time.monotonic()
                client.post("jobs/" + test + "/cancel", json={}).raise_for_status()
                while client.get("jobs/" + test).json()["state"] != "cancelled":
                    assert time.monotonic() - start < 20
                    time.sleep(0.05)
                print("cancel seconds", time.monotonic() - start, flush=True)
            for i, preset in enumerate(
                ["balanced", "balanced", "high", "balanced"] if repeat else ["balanced"]
            ):
                if repeat:
                    tag = f"repeat-{i}-"
                jid = post(
                    "jobs",
                    project_id=pid,
                    detection_id=did,
                    settings={"quality_preset": preset},
                )["id"]
                job = wait("jobs/" + jid)
                print(
                    "generation",
                    seconds,
                    preset,
                    jid,
                    job["fps"],
                    job["replaced_frames"],
                    flush=True,
                )
                res = "Original"
                opts = dict(resolution=res, quality="Standard" if seconds == 6 else "High")
                eid = post("exports", job_id=jid, output=opts)["id"]
                result = wait("exports/" + eid)
                assert post("exports", job_id=jid, output=opts)["id"] == eid
                assert (
                    client.get(
                        "exports/" + eid + "/download", headers={"Range": "bytes=0-31"}
                    ).status_code
                    == 206
                )
                print("export", res, eid, result["frames"], result["elapsed_ms"], flush=True)
                (folder / f"{tag}{seconds}-{i}-{preset}.json").write_text(
                    json.dumps(
                        dict(job=jid, benchmark=job["benchmark"], export=result), indent=2
                    )
                )


if __name__ == "__main__":
    import sys

    run("--repeat" in sys.argv)
