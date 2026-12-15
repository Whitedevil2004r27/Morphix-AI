"""Synthetic regression tests for render boundaries and target selection."""

from pathlib import Path

import av
import cv2
import pytest

from app.engine.detector import MediaPipeLandmarker, YuNetDetector
from app.engine.renderer import (
    TrackTargetHint,
    _match_detections_to_targets,
    render_video_replacement,
)
from app.engine.swapper import GhostFaceSwapper
from app.engine.video import iter_video_frames

public = Path(__file__).resolve().parents[2] / "public"


def test_reject_overlap_stale_and_uncertain():
    from dataclasses import replace

    face = YuNetDetector().detect(cv2.imread(str(public / "original.webp")))[0]
    row = {"bbox": face.bbox, "timestamp": 0, "uncertain": False}
    targets = {"only": TrackTargetHint("only", [row], max_delta=0.05)}

    def match(dets, ts=0):
        return _match_detections_to_targets(dets, targets, ts, 1000, 1000, {}, {})[0]

    assert match([face])
    assert not match([face], 0.08)
    x, y, w, h = face.bbox
    assert not match([face, replace(face, bbox=(x + w * 0.55, y, w, h))])
    row["uncertain"] = True
    assert not match([face])


def test_cpu_trim_audio_and_no_false_success(tmp_path):
    src = public / "original.mp4"
    out = tmp_path / "result.mp4"
    det = YuNetDetector()
    engine = GhostFaceSwapper()
    start, end = 0.5, 1.0
    frames = list(iter_video_frames(src, start=start, end=end))
    rows = [
        dict(timestamp=f.timestamp, bbox=det.detect(f.bgr)[0].bbox, uncertain=False)
        for f in frames
    ]
    engine.load("cpu")
    try:
        with MediaPipeLandmarker() as mesh:
            ident = engine.extract_reference_identity(
                cv2.imread(str(public / "result.webp")), det, mesh
            )
            args = dict(
                video_path=src,
                output_path=out,
                identities={"t": ident},
                track_hints={"t": TrackTargetHint("t", rows)},
                swapper=engine,
                detector=det,
                landmarker=mesh,
                settings={},
                start_sec=start,
                end_sec=end,
            )
            stats = render_video_replacement(**args)
            assert stats.replaced_frames and stats.audio_preserved and stats.device == "cpu"
            decoded = list(iter_video_frames(out))
            assert [f.timestamp for f in decoded] == pytest.approx(
                [f.timestamp - start for f in frames], abs=0.001
            )
            with av.open(str(out)) as c:
                audio = c.streams.audio[0]
                assert abs(float(audio.duration * audio.time_base) - (end - start)) < 0.025
                assert sum(f.samples for f in c.decode(audio)) >= audio.rate * 0.49
            for row in rows:
                row["uncertain"] = True
            args["output_path"] = tmp_path / "blocked.mp4"
            with pytest.raises(ValueError, match="No confident"):
                render_video_replacement(**args)
            assert not args["output_path"].exists() and not list(tmp_path.glob("*.part.mp4"))
    finally:
        engine.unload()
