"""Run local detection through the API on 2s moving synthetic clips."""

import tempfile
import time
from pathlib import Path

import av
import cv2
import numpy as np
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app


def clip(path, w, h):
    portrait = cv2.imread(
        str(Path(__file__).resolve().parents[1] / "public" / "original.webp")
    )
    size = int(portrait.shape[1] * h / portrait.shape[0])
    img = cv2.resize(portrait, (size, h))
    with av.open(str(path), "w") as container:
        s = container.add_stream("mpeg4", rate=12)
        s.width, s.height, s.pix_fmt = w, h, "yuv420p"
        for i in range(24):
            frame = np.zeros((h, w, 3), dtype=np.uint8)
            x = (w - size) // 2 + i - 12
            frame[:, x : x + size] = img
            container.mux(s.encode(av.VideoFrame.from_ndarray(frame, format="bgr24")))
        container.mux(s.encode())


def benchmark():
    with (
        tempfile.TemporaryDirectory() as tmp,
        TestClient(
            create_app(Settings(storage=Path(tmp) / "data")),
            base_url="http://127.0.0.1:8000",
            client=("127.0.0.1", 53101),
            headers={"X-Workspace-Key": "a" * 64},
        ) as c,
    ):
        for w, h, device in [
            (854, 480, "cpu"),
            (1280, 720, "cpu"),
            (1920, 1080, "cpu"),
            (1280, 720, "auto"),
        ]:
            path = Path(tmp) / "test.mp4"
            clip(path, w, h)
            with path.open("rb") as f:
                r = c.post(
                    "/api/v1/media?kind=video",
                    headers={"X-Consent": "true"},
                    files={"file": ("test.mp4", f, "video/mp4")},
                )
            r.raise_for_status()
            start = time.monotonic()
            job = c.post(
                "/api/v1/detections",
                json={
                    "consent": True,
                    "video_id": r.json()["id"],
                    "device": device,
                    "sample_fps": 12,
                },
            )
            job.raise_for_status()
            while time.monotonic() - start < 120:
                time.sleep(0.08)
                d = c.get(
                    "/api/v1/detections/" + job.json()["id"] + "?include_frames=false"
                ).json()
                if d["state"] in ("completed", "failed", "cancelled"):
                    print(
                        "BENCH",
                        h,
                        device,
                        round(time.monotonic() - start, 2),
                        d["state"],
                        len(d.get("tracks", [])),
                        d.get("benchmark"),
                        flush=True,
                    )
                    assert d["state"] == "completed" and d["tracks"]
                    break
            else:
                raise TimeoutError


if __name__ == "__main__":
    benchmark()
