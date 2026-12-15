"""Local synthetic prop and motion stress test. No arbitrary uploads or saved embeddings."""

import sys
from pathlib import Path

import cv2
import numpy as np

from app.config import Settings
from app.engine.detector import MediaPipeLandmarker, YuNetDetector
from app.engine.renderer import TrackTargetHint, render_video_replacement
from app.engine.swapper import GhostFaceSwapper
from app.engine.video import iter_video_frames

base = Path(__file__).resolve().parents[1] / "public"
root = Settings().storage / "verification" / "phase25"


def fixture(src):
    writer = cv2.VideoWriter(str(src), cv2.VideoWriter_fourcc(*"mp4v"), 12, (768, 768))
    assert writer.isOpened()
    for i, f in enumerate(iter_video_frames(base / "original.mp4", sample_fps=12)):
        a = f.bgr.copy()
        n = i % 8
        if i < 8:
            for x in [295, 485]:
                cv2.ellipse(a, (x, 300), (89, 55), 0, 0, 360, (12, 12, 12), 9)
            cv2.line(a, (380, 300), (401, 300), (10, 10, 10), 9)
        elif i < 16:
            cv2.line(a, (280, 65), (330 + 4 * n, 405), (12, 16, 21), 15)
        elif i < 24:
            for k in range(4):
                cv2.line(
                    a,
                    (100, 360 + 42 * k),
                    (270 + 20 * n - 14 * k, 310 + 42 * k),
                    (122, 159, 201),
                    42,
                )
        elif i < 32:
            cv2.circle(a, (395, 520), 80, (35, 33, 30), -1)
            cv2.rectangle(a, (368, 580), (422, 766), (20, 20, 20), -1)
        elif i < 40:
            cv2.rectangle(a, (195, 383), (580, 595), (215, 183, 90), -1)
        elif i < 48:
            a = np.hstack(
                [cv2.resize(b, (384, 384)) for b in [a, cv2.imread(str(base / "result.webp"))]]
            )
            a = cv2.copyMakeBorder(a, 192, 192, 0, 0, cv2.BORDER_CONSTANT)
        elif i < 56:
            a = cv2.warpAffine(a, cv2.getRotationMatrix2D((384, 384), 5 * n, 1), (768, 768))
            if n > 4:
                a = cv2.blur(a, (27, 1))
        elif i < 64:
            a = cv2.warpAffine(
                a, np.float32([[1, 0, 175 * min(n, 8 - n)], [0, 1, 0]]), (768, 768)
            )
        else:
            a = cv2.warpAffine(a, np.float32([[1, 0, 0], [0, 1, (n - 4) * 40]]), (768, 768))
        cv2.putText(a, "Synthetic test", (12, 35), 0, 1, (255, 255, 255), 2)
        writer.write(a)
    writer.release()


def run(label):
    if label not in ("before", "after"):
        raise ValueError("Expected before or after")
    root.mkdir(parents=True, exist_ok=True)
    src = root / "props.mp4"
    if not src.exists():
        fixture(src)
    det = YuNetDetector()
    hints = []
    for f in iter_video_frames(src):
        faces = det.detect(f.bgr)
        if 40 <= f.index < 48:
            faces = [d for d in faces if d.bbox[0] < 350]
        hints.append(
            dict(
                timestamp=f.timestamp,
                bbox=faces[0].bbox if faces else [0] * 4,
                uncertain=not faces,
            )
        )
    swap = GhostFaceSwapper()
    print(swap.load("auto"))
    with MediaPipeLandmarker(num_faces=4) as mesh:
        ident = swap.extract_reference_identity(
            cv2.imread(str(base / "result.webp")), det, mesh
        )
        stats = render_video_replacement(
            video_path=src,
            output_path=root / (label + ".mp4"),
            identities={"t": ident},
            track_hints={"t": TrackTargetHint("t", hints)},
            swapper=swap,
            detector=det,
            landmarker=mesh,
            settings={},
        )
        print(stats)


if __name__ == "__main__":
    run(sys.argv[1])
