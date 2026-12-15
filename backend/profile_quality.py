"""Reproduce a 24-frame DirectML benchmark against the synthetic demo."""

import cProfile
import json
import pstats
import tempfile
from pathlib import Path

import cv2

from app.engine.detector import MediaPipeLandmarker, YuNetDetector
from app.engine.renderer import TrackTargetHint, render_video_replacement
from app.engine.swapper import GhostFaceSwapper
from app.engine.video import iter_video_frames


def run():
    base = Path(__file__).resolve().parents[1] / "public"
    src = base / "original.mp4"
    det = YuNetDetector()
    hints = [
        dict(timestamp=f.timestamp, bbox=det.detect(f.bgr)[0].bbox)
        for f in iter_video_frames(src, sample_fps=12, end=1)
    ]
    swap = GhostFaceSwapper()
    print(swap.load("auto"))
    with tempfile.TemporaryDirectory() as folder, MediaPipeLandmarker(num_faces=4) as mesh:
        ident = swap.extract_reference_identity(
            cv2.imread(str(base / "result.webp")), det, mesh
        )
        with cProfile.Profile() as prof:
            stats = render_video_replacement(
                video_path=src,
                output_path=Path(folder) / "clip.mp4",
                identities={"t": ident},
                track_hints={"t": TrackTargetHint("t", hints)},
                swapper=swap,
                detector=det,
                landmarker=mesh,
                settings={},
                end_sec=1,
            )
        print(stats.execution_provider, stats.replaced_frames, json.dumps(stats.timing_ms))
        pstats.Stats(prof).strip_dirs().sort_stats("cumtime").print_stats(
            "composite|_canonical_face_mask|_match_color|nvidia_telemetry|_mux_audio|_match_detections|warpAffine"
        )
    swap.unload()


if __name__ == "__main__":
    run()
