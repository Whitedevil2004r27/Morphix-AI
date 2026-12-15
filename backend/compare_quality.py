"""Measure fixed demo regions only. Save matched contact sheets outside the checkout."""

import sys
from uuid import UUID

import av
import cv2
import numpy as np

from stress_quality import base, root


def regions():
    y, x = np.ogrid[:768, :768]
    return [
        (y > 260) & (y < 341) & (((x > 220) & (x < 350)) | ((x > 420) & (x < 560))),
        (y > 464) & (y < 550) & (x > 290) & (x < 490),
    ]


def evaluate(ids):
    if ids:
        if len(ids) != 4:
            raise ValueError(
                "Pass four verified synthetic job IDs in baseline, Fast, Balanced, High order"
            )
        jobs = ids
    else:
        jobs = [(root.parent / "phase25baseline" / "job.txt").read_text().strip()]
        jobs.extend(
            (root / "final" / p / "job.txt").read_text().strip()
            for p in ("fast", "balanced", "high")
        )
    paths = [
        base / "original.mp4",
        *(root.parents[1] / "outputs" / (str(UUID(j)) + ".mp4") for j in jobs),
    ]
    rows = []
    roi = regions()
    for path in paths:
        samples = []
        selected = []
        with av.open(str(path)) as c:
            for i, f in enumerate(c.decode(video=0)):
                lap = cv2.Laplacian(f.to_ndarray(format="gray").astype(np.float32), -1)
                samples.append([lap[m].var() for m in roi])
                if i in (24, 72, 120):
                    selected.append(f.to_ndarray(format="bgr24")[246:552, 202:578])
        assert len(samples) == 144
        print(path.name, "eyes mouth", np.mean(samples, axis=0))
        rows.append(np.hstack(selected))
    assert cv2.imwrite(str(root / "matched.png"), np.vstack(rows))
    scores = []
    masks = []
    shots = []
    for label in ("props", "before", "after"):
        with av.open(str(root / (label + ".mp4"))) as c:
            seq = []
            shot = []
            for i, f in enumerate(c.decode(video=0)):
                if i % 8 == 4 and i < 48:
                    shot.append(cv2.resize(f.to_ndarray(format="bgr24"), (240, 240)))
                if i >= 48:
                    continue
                b = f.to_ndarray(format="bgr24")
                if i < 16:
                    # Freeze the source selection before comparing decoded outputs.
                    patch = b[236:365, 212:554] if i < 8 else b[140:400, 272:362]
                    if label == "props":
                        masks.append(patch.max(axis=2) < (25 if i < 8 else 40))
                    points = patch[masks[i]]
                elif i < 24:
                    points = b[355:432, 222:255]
                elif i < 32:
                    points = b[485:550, 360:430]
                elif i < 40:
                    points = b[420:550, 259:510]
                else:
                    points = b[215:549, 405:745]
                seq.append(points.astype(np.float32))
            shots.append(np.hstack(shot))
            if label == "props":
                source = seq
            else:
                scores.append(
                    np.array([np.abs(a - b).mean() for a, b in zip(source, seq, strict=True)])
                    .reshape(6, 8)
                    .mean(axis=1)
                )
    print("MAE glasses hair fingers mic mask second", np.array(scores))
    assert cv2.imwrite(str(root / "stress.png"), np.vstack(shots))


if __name__ == "__main__":
    evaluate(sys.argv[1:])
