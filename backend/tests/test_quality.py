"""Deterministic quality regression tests with synthetic geometry and no external data."""

from pathlib import Path

import cv2
import numpy as np
import pytest

from app.engine.blender import (
    FaceBlender,
    TemporalStabilizer,
    _canonical_face_mask,
    _features,
    _guard_occlusions,
    _restore_detail,
)
from app.engine.swapper import AlignedFace

EYE = np.array([[70, 104], [80, 97], [96, 97], [106, 104], [96, 111], [80, 111]], np.float32)
MOUTH = np.array([[95, 185], [128, 170], [161, 185], [128, 200]], np.float32)
AFFINE = np.eye(2, 3, dtype=np.float32)


def test_adaptive_feather_and_outside():
    mask = _canonical_face_mask(edge_blending=1.0)
    hard = _canonical_face_mask(edge_blending=0)
    assert np.isfinite(mask).all() and mask.max() == 1 and mask.min() == 0
    assert not mask[:10].any()
    assert np.count_nonzero((mask > 0) & (mask < 1)) > np.count_nonzero(
        (hard > 0) & (hard < 1)
    )


@pytest.mark.parametrize("kind", ["hair", "glasses", "obstruction"])
def test_high_contrast_occlusion(kind):
    ref = np.full((256, 256, 3), 145, np.uint8)
    tgt = ref.copy()
    if kind == "hair":
        cv2.line(tgt, (70, 55), (135, 150), (12, 12, 12), 2)
    elif kind == "glasses":
        cv2.ellipse(tgt, (98, 110), (32, 22), 0, 0, 360, (0, 0, 0), 4)
    else:
        cv2.rectangle(tgt, (70, 115), (160, 154), (15, 25, 55), -1)
    risk = _guard_occlusions(tgt, ref, np.zeros(tgt.shape[:2], np.float32))
    assert risk[tgt[:, :, 0] != 145].min() > 0.95
    assert not risk[230:].any()


def test_detail_and_protected_second_face():
    rng = np.random.default_rng(24)
    src = rng.integers(111, 125, (256, 256, 3), dtype=np.uint8)
    face = np.full_like(src, 153)
    assert np.array_equal(_restore_detail(src, face, 0), face)
    enhanced = _restore_detail(src, face, 1)
    assert enhanced.std() > 0 and cv2.absdiff(enhanced, face).max() <= 11
    crop = AlignedFace(src, AFFINE, AFFINE, np.zeros((5, 2)))
    out = FaceBlender().composite(src, face, crop, exclude_boxes=((155, 70, 64, 140),))
    assert np.array_equal(out[70:210, 155:219], src[70:210, 155:219])
    assert np.array_equal(out[:25], src[:25])
    assert not np.array_equal(out[100:144, 100:144], src[100:144, 100:144])


def test_eye_closure_and_speech_protection():
    src = np.full((256, 256, 3), 130, np.uint8)
    face = np.full_like(src, 178)
    aligned = AlignedFace(src, AFFINE, AFFINE, np.zeros((5, 2)))
    for activity in (0, 0.5, 1, 0.5, 0):
        eye = EYE.copy()
        eye[:, 1] = 104 + (eye[:, 1] - 104) * (1 - activity)
        mouth = MOUTH.copy()
        mouth[:, 1] = 185 + (mouth[:, 1] - 185) * (0.45 + activity)
        lm = {"left_eye": (eye / 256).tolist(), "outer_lips": (mouth / 256).tolist()}
        exp = {"eyeBlinkRight": activity, "jawOpen": activity}
        _, protect = _features(lm, src.shape, AFFINE, exp)

        def blend(amount, lm=lm, exp=exp):
            return FaceBlender().composite(
                src,
                face,
                aligned,
                expression_preservation=amount,
                landmarks=lm,
                expressions=exp,
                lighting_correction=False,
                skin_tone_blending=0,
            )

        guarded = blend(1)
        full = blend(0)
        for y, x in [(104, 88), (185, 128)]:
            assert guarded[y, x, 0] < full[y, x, 0]
            if activity == 1:
                assert protect[y, x] > 0.65


def test_fast_motion_reset_and_flicker():
    s = TemporalStabilizer()
    pts = np.array([[60, 90], [150, 90], [106, 120], [85, 170], [125, 170]], np.float32)
    a = np.full((256, 256, 3), 120, np.uint8)
    target = a.copy()
    features = np.zeros((256, 256), np.float32)

    def step(idx, delta, val):
        s.smooth_keypoints(
            "a", pts + delta, frame_index=idx, confidence=0.96, motion_consistency=1.0
        )
        return s.stabilize_patch("a", target, a + val, features)

    step(0, 0, 0)
    assert 120 < step(1, 0, 9).mean() < 129
    assert step(2, 48, 9).mean() == 129
    s.reset()
    assert step(3, 48, 0).mean() == 120
    assert step(10, 48, 9).mean() == 129


def test_real_rotated_and_partially_occluded_inference():
    from app.engine.detector import MediaPipeLandmarker, YuNetDetector
    from app.engine.swapper import GhostFaceSwapper, keypoints_from_face

    public = Path(__file__).resolve().parents[2] / "public"
    src = cv2.resize(cv2.imread(str(public / "original.webp")), (512, 512))
    det = YuNetDetector()
    swap = GhostFaceSwapper()
    try:
        swap.load("auto")
        with MediaPipeLandmarker() as mesh:
            ident = swap.extract_reference_identity(
                cv2.imread(str(public / "result.webp")), det, mesh
            )
            for roll, shift, obstruct in [
                (0, 0, False),
                (19, 54, False),
                (-16, -54, False),
                (0, 0, True),
            ]:
                m = cv2.getRotationMatrix2D((256, 256), roll, 1.0)
                m[0, 2] += shift
                frame = cv2.warpAffine(src, m, (512, 512))
                if obstruct:
                    cv2.rectangle(frame, (145, 216), (206, 256), (10, 10, 10), -1)
                face = det.detect(frame)[0]
                lm, _, _ = mesh.enrich_face(frame, face)
                aligned = swap.align_target(frame, keypoints_from_face(face))
                patch = swap.swap_aligned(aligned, ident)
                out = FaceBlender().composite(
                    frame,
                    patch,
                    aligned,
                    landmarks=lm,
                    expressions=mesh.expressions,
                    oval_points_full=np.array(lm["face_oval"])[:, :2] * 512,
                )
                assert cv2.absdiff(out, frame).max() > 12
                assert np.array_equal(out[:30], frame[:30])
                if obstruct:
                    assert cv2.absdiff(out, frame)[220:250, 151:200].mean() < 5
    finally:
        swap.unload()
