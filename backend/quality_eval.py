"""Paired metrics on the fixed 768px synthetic demo, never arbitrary uploaded clips."""

import sys
from pathlib import Path
from uuid import UUID

import av
import cv2
import numpy as np

from app.config import Settings
from verify_render import verify


def metrics(job):
    verify(job)
    base = Path(__file__).resolve().parents[1] / "public"
    cfg = Settings()
    folder = cfg.storage / "verification" / job
    source = base / "original.mp4"
    output = cfg.storage / "outputs" / (job + ".mp4")
    y, x = np.ogrid[:768, :768]
    radius = ((x - 393) / 199) ** 2 + ((y - 357) / 260) ** 2
    core = radius < 0.55
    rim = (radius > 0.74) & (radius < 1.12)
    skin = (y > 330) & (y < 395) & (((x > 255) & (x < 325)) | ((x > 480) & (x < 545)))
    bg = (radius > 1.65) & (y < 695)
    prev = None
    values = []
    with av.open(str(source)) as a, av.open(str(output)) as b:
        for i, (src, dst) in enumerate(zip(a.decode(video=0), b.decode(video=0), strict=True)):
            assert abs(src.time - dst.time) < 0.0001
            s = src.to_ndarray(format="gray").astype(np.float32)
            d = dst.to_ndarray(format="gray").astype(np.float32)
            diff = d - s
            grad = cv2.magnitude(cv2.Sobel(diff, -1, 1, 0), cv2.Sobel(diff, -1, 0, 1)) / 8
            if prev is not None:
                values.append(
                    [
                        cv2.Laplacian(d, -1)[core].var(),
                        cv2.Laplacian(d, -1)[skin].var(),
                        np.abs(diff - prev)[core].mean(),
                        grad[rim].mean(),
                        np.abs(diff)[bg].mean(),
                        np.abs(diff)[skin].mean(),
                    ]
                )
            prev = diff
            if i in (24, 72, 120):
                assert cv2.imwrite(
                    str(folder / f"frame-{i}.png"), dst.to_ndarray(format="bgr24")
                )
    print(
        "METRICS coreLap cheekLap residualDelta rimGrad backgroundMAE cheekMAE",
        np.mean(values, axis=0),
    )


if __name__ == "__main__":
    metrics(str(UUID(sys.argv[1])))
