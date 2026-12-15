"""Evaluate only the bundled synthetic demo paired with its authorized local job."""

import hashlib
import json
import sys
from pathlib import Path
from uuid import UUID

import av
import cv2
import numpy as np

from app.config import Settings
from app.database import db
from app.engine.detector import YuNetDetector
from app.engine.swapper import (
    ARCFACE_112_V2,
    GhostFaceSwapper,
    align_face_to_template,
    keypoints_from_face,
)
from app.services.media_service import path_for


def pcm(path):
    with av.open(str(path)) as c:
        s = c.streams.audio[0]
        return s.rate, np.concatenate([f.to_ndarray()[0] for f in c.decode(s)])


def verify(job):
    cfg = Settings()
    base = Path(__file__).resolve().parents[1] / "public"
    source = base / "original.mp4"
    ref = base / "result.webp"
    with db(cfg) as c:
        row = c.execute(
            "SELECT * FROM generation_jobs WHERE id=? AND state='completed'", (job,)
        ).fetchone()
        assert row is not None
        assigned = json.loads(row["assignments_json"])
        assert len(assigned) == 1
        for path, key, kind in [
            (source, row["video_id"], "video"),
            (ref, assigned[0]["reference_id"], "reference"),
        ]:
            with path.open("rb") as a, path_for(cfg, key, kind).open("rb") as b:
                assert (
                    hashlib.file_digest(a, "sha256").digest()
                    == hashlib.file_digest(b, "sha256").digest()
                )
        print("JOB", row["benchmark"], flush=True)
    output = cfg.storage / "outputs" / (job + ".mp4")
    folder = cfg.storage / "verification" / job
    folder.mkdir(exist_ok=True, parents=True)
    rate, a = pcm(source)
    rate2, b = pcm(output)
    assert rate == rate2
    n = min(len(a), len(b))
    print(
        "Audio",
        rate,
        len(a),
        len(b),
        "correlation",
        round(float(np.corrcoef(a[:n], b[:n])[0, 1]), 5),
    )
    engine = GhostFaceSwapper()
    engine.load("cpu")
    det = YuNetDetector()

    def feature(image):
        points = keypoints_from_face(det.detect(image)[0])
        crop = align_face_to_template(image, points, ARCFACE_112_V2, 112)[0]
        data = ((crop[:, :, ::-1].astype(np.float32) - 127.5) / 127.5).transpose(2, 0, 1)[None]
        v = engine._arcface.run(["output"], {"input": data})[0].ravel()
        return v / np.linalg.norm(v)

    reference = feature(cv2.imread(str(ref)))
    with av.open(str(source)) as c1, av.open(str(output)) as c2:
        assert "AI-generated" in c2.metadata["comment"]
        count = 0
        maxdelta = 0
        scores = []
        for idx, (x, y) in enumerate(zip(c1.decode(video=0), c2.decode(video=0), strict=True)):
            count += 1
            maxdelta = max(maxdelta, abs(x.time - y.time))
            if idx in (0, 24, 48):
                src = x.to_ndarray(format="bgr24")
                dst = y.to_ndarray(format="bgr24")
                scores.append(
                    (float(reference @ feature(src)), float(reference @ feature(dst)))
                )
                if idx == 24:
                    for label, img in [("original", src), ("generated", dst)]:
                        assert cv2.imwrite(str(folder / (label + ".jpg")), img)
        print(
            "frames",
            count,
            "max PTS error",
            maxdelta,
            "mean cosine to synthetic reference",
            np.mean(scores, axis=0),
            "evidence",
            folder,
        )
        assert np.mean(scores, axis=0)[1] > np.mean(scores, axis=0)[0]
    engine.unload()


if __name__ == "__main__":
    verify(str(UUID(sys.argv[1])))
