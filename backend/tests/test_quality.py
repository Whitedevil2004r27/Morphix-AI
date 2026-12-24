"""Deterministic quality regression tests with synthetic geometry and no external data."""

from pathlib import Path

import cv2
import numpy as np
import pytest

from app.engine.blender import (
    FaceBlender,
    TemporalStabilizer,
    _canonical_face_mask,
    _feature_detail,
    _features,
    _guard_occlusions,
    _restore_detail,
)
from app.engine.quality import Quality
from app.engine.swapper import GHOST_256_TEMPLATE, AlignedFace, SimSwap512

EYE = np.array([[70, 104], [80, 97], [96, 97], [106, 104], [96, 111], [80, 111]], np.float32)
MOUTH = np.array([[95, 185], [128, 170], [161, 185], [128, 200]], np.float32)
AFFINE = np.eye(2, 3, dtype=np.float32)


def test_occlusion_component_boundaries():
    target = np.full((256, 256, 3), 160, np.uint8)
    generated = target.copy()
    # Same size, but only the first patch starts above row 62.
    generated[61:77, 12:16] = 0
    generated[62:78, 80:84] = 0
    generated[140:170, 120:122] = 0
    generated[140:150, 160:220] = 0
    risk = _guard_occlusions(target, generated, np.zeros((256, 256), np.float32))
    np.testing.assert_allclose(risk[[68, 155, 145], [13, 121, 190]], 1, rtol=0, atol=1e-6)
    assert risk[68, 81] == risk[200, 200] == 0


def test_native_512_detail_survives_proxy_and_inverse_warp():
    # Alternating columns have constant 2x2 means. A resized proxy would be flat.
    original = np.full((512, 512, 3), 128, np.uint8)
    native = original.copy()
    native[:, ::2] = 118
    native[:, 1::2] = 138
    aligned = SimSwap512().align_target(native, GHOST_256_TEMPLATE * 2 + 0.5)
    assert np.array_equal(aligned.native_crop, native)
    out = FaceBlender().composite(
        original,
        native,
        aligned,
        detail=0,
        lighting_correction=False,
        skin_tone_blending=0,
        exclude_boxes=((300, 185, 60, 120),),
    )
    assert np.array_equal(out[220:270, 200:270], native[220:270, 200:270])
    assert np.array_equal(out[210:260, 320:350], original[210:260, 320:350])


def test_overlap_keeps_native_pixels_motion_and_occlusion_identical():
    rng = np.random.default_rng(512)
    blender = FaceBlender()
    sync, overlap = TemporalStabilizer(), TemporalStabilizer()
    quality = Quality.from_settings({})
    kps = GHOST_256_TEMPLATE * 2 + 0.5
    points = {"left_eye": (EYE / 256).tolist()}
    for i in range(3):
        frame = rng.integers(80, 180, (512, 512, 3), dtype=np.uint8)
        if i == 1:
            frame[140:280, 135:165] = 0
        patch = cv2.GaussianBlur(frame, (7, 7), 2)
        aligned = SimSwap512().align_target(frame, kps)
        for state in (sync, overlap):
            state.smooth_keypoints(
                "face", kps, frame_index=i, confidence=0.95, motion_consistency=0.9
            )
        expressions = {"eyeBlinkRight": float(i == 1)}
        args = dict(
            track_id="face",
            frame_index=i,
            landmarks=points,
            expressions=expressions,
            exclude_boxes=((322, 180, 50, 95),),
        )
        prepared = blender.prepare_masks(
            frame,
            aligned,
            None,
            points,
            expressions,
            0.75,
            True,
            quality,
            overlap,
            "face",
            None,
        )
        expected = blender.composite(frame, patch, aligned, stabilizer=sync, **args)
        actual = blender.composite(
            frame, patch, aligned, stabilizer=overlap, prepared=prepared, **args
        )
        assert np.array_equal(actual, expected)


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


def test_generated_edges_are_bounded_and_respect_protection():
    patch = np.full((64, 64, 3), 100, np.uint8)
    patch[:, 32:] = 164
    features = np.ones((64, 64), np.float32)
    protect = np.zeros_like(features)
    protect[:16] = 1
    mask = features.copy()
    mask[-16:] = 0
    assert _feature_detail(patch, features, protect, mask, 0) is patch
    out = _feature_detail(patch, features, protect, mask, 1)
    assert np.array_equal(out[:16], patch[:16])
    assert np.array_equal(out[-16:], patch[-16:])
    assert np.array_equal(out[:, :20], patch[:, :20])
    assert out[32, 31, 0] < 100 and out[32, 32, 0] > 164
    assert cv2.absdiff(patch, out).max() <= 12


def test_deferred_warp_matches_inline_and_owns_its_frame():
    rng = np.random.default_rng(7)
    frame = rng.integers(80, 165, (256, 256, 3), dtype=np.uint8)
    face = cv2.GaussianBlur(frame, (5, 5), 1)
    aligned = AlignedFace(frame.copy(), AFFINE, AFFINE, np.zeros((5, 2)))
    blender = FaceBlender()
    expected = blender.composite(frame, face, aligned)
    owned = frame.copy()
    finish = blender.composite(owned, face, aligned, in_place=True, defer_warp=True)
    assert callable(finish) and np.array_equal(frame, owned)
    assert np.array_equal(finish(), expected)
    assert np.array_equal(owned, expected)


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
