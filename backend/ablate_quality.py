"""Ablate one setting at a time on all three predefined synthetic identity frames."""

from collections import defaultdict

import cv2
import numpy as np

from app.engine.blender import FaceBlender
from app.engine.quality import Quality
from app.engine.swapper import keypoints_from_face
from stress_quality import (
    GhostFaceSwapper,
    MediaPipeLandmarker,
    YuNetDetector,
    base,
    iter_video_frames,
)


def run():
    scores = defaultdict(list)
    engine = GhostFaceSwapper()
    det = YuNetDetector()
    try:
        engine.load("cpu")
        with MediaPipeLandmarker() as mesh:
            ref = engine.extract_reference_identity(
                cv2.imread(str(base / "result.webp")), det, mesh
            )
            for frame in iter_video_frames(base / "original.mp4", end=2.1):
                if frame.index not in (0, 24, 48):
                    continue
                original = frame.bgr
                face = det.detect(original)[0]
                lm, _, _ = mesh.enrich_face(original, face)
                aligned = engine.align_target(original, keypoints_from_face(face))
                patch = engine.swap_aligned(aligned, ref)
                for name, settings in {
                    "balanced": {},
                    "no_texture": {"detail": 0},
                    "no_expression": {"expression_preservation": 0},
                    "no_light": {"lighting_correction": False},
                    "no_color": {"skin_tone_blending": 0},
                    "restoration": {
                        "quality": Quality.from_settings({"quality_preset": "high"})
                    },
                }.items():
                    out = FaceBlender().composite(
                        original,
                        patch,
                        aligned,
                        landmarks=lm,
                        expressions=mesh.expressions,
                        oval_points_full=np.array(lm["face_oval"]) * 768,
                        score=lambda a, r=ref: engine.reference_similarity(a, r),
                        **settings,
                    )
                    redetected = det.detect(out)[0]
                    crop = engine.align_target(out, keypoints_from_face(redetected))
                    scores[name].append(engine.reference_similarity(crop.crop_bgr, ref))
        for k, v in scores.items():
            assert len(v) == 3
            print(k, np.round(v, 5), round(float(np.mean(v)), 5))
    finally:
        engine.unload()


if __name__ == "__main__":
    run()
