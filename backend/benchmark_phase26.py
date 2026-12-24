"""Run against a local API with ONLY the bundled synthetic pair. Results stay in private storage."""

import json
import secrets
import subprocess
import time
from pathlib import Path

import httpx

from app.config import Settings

base = Path(__file__).resolve().parents[1]


def run(*, full_rate=False):
    folder = Settings().storage / "verification" / ("phase27" if full_rate else "phase26")
    folder.mkdir(parents=True, exist_ok=True)
    with httpx.Client(
        base_url="http://127.0.0.1:8000/api/v1/",
        trust_env=False,
        timeout=120,
        headers={"X-Workspace-Key": secrets.token_hex(32)},
    ) as client:

        def post(url, **data):
            r = client.post(url, json=dict(consent=True, **data))
            if r.is_error:
                raise RuntimeError(r.text)
            return r.json()

        def wait(url):
            deadline = time.monotonic() + 900
            while time.monotonic() < deadline:
                r = client.get(url)
                r.raise_for_status()
                job = r.json()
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
        cases = (
            [(6, 480), (15, 480), (30, 480), (60, 480), (6, 720)]
            if full_rate
            else [(d, 384) for d in (6, 30, 60)]
        )
        for seconds, edge in cases:
            if full_rate:
                import shutil

                import psutil

                assert (
                    psutil.virtual_memory().available > 1500 * 1024**2
                    and shutil.disk_usage(folder).free > 2 * 1024**3
                )
            tag = f"{edge}-" if full_rate else ""
            src = base / "public/original.mp4"
            if full_rate or seconds > 6:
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
                        f"fps={24 if full_rate else 4},scale={edge}:{edge}",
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
            did = post(
                "detections", video_id=mid, sample_fps=12 if full_rate or seconds == 6 else 4
            )["id"]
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
            if full_rate and seconds == 15:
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
                ["balanced", "fast", "high", "high", "fast", "balanced"]
                if seconds == 6 and edge != 720
                else ["balanced"]
            ):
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
                res = (
                    ("Original", "480p", "720p", "1080p", "Original", "480p")[i]
                    if seconds == 6 and edge != 720
                    else "480p"
                )
                if full_rate:
                    res = "Original"
                opts = dict(
                    resolution=res,
                    quality=("High", "Standard", "High", "Maximum", "High", "Standard")[i],
                )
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

    run(full_rate="--full-rate" in sys.argv)
