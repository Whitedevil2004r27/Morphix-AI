"""Phase 2.5 synthetic checks. Real inference uses only the bundled demo pair."""

from pathlib import Path

import cv2
import numpy as np
import pytest
from pydantic import ValidationError

from app.engine import device
from app.engine.blender import (
    TemporalStabilizer,
    _canonical_face_mask,
    _features,
    _guard_occlusions,
)
from app.engine.detector import MediaPipeLandmarker, YuNetDetector
from app.engine.quality import Quality, foreground, recover, validated
from app.engine.renderer import TrackTargetHint, render_video_replacement
from app.engine.swapper import GhostFaceSwapper
from app.engine.video import iter_video_frames
from app.schemas.contracts import Transform


@pytest.mark.parametrize(
    "preset,fast,gain", [("fast", True, 0), ("balanced", False, 0), ("high", False, 0.45)]
)
def test_presets(preset, fast, gain):
    s = Transform(quality_preset=preset).model_dump()
    assert Quality.from_settings(s) == Quality(fast, gain, True)
    assert Quality.from_settings(dict(s, face_restoration=False)).restoration == 0


@pytest.mark.parametrize(
    "bad",
    [
        {"quality_preset": "ultra"},
        {"restoration_strength": 1.1},
        {"restoration_strength": -0.01},
        {"face_restoration": 1},
        {"occlusion_protection": "off"},
        {"neural_restoration": True},
    ],
)
def test_invalid_settings(bad):
    with pytest.raises(ValidationError):
        Transform(**bad)


def test_validation_and_drift():
    a = np.random.default_rng(25).integers(100, 145, (256, 256, 3), np.uint8)
    support = np.ones(a.shape[:2], np.float32)
    support[:60] = 0
    b = recover(a, 1, support, support)
    assert np.array_equal(a[:60], b[:60]) and 0 < cv2.absdiff(a, b).max() <= 4
    for bad in (b.astype(float), b[1:], a + 8):
        assert validated(a, bad, lambda _: 1) is a
    for score in (lambda x: 0.7 if x is a else 0.65, lambda _: np.nan, None):
        assert validated(a, b, score) is a
    assert validated(a, b, lambda _: 0.68) is b


def test_skin_colored_fingers_static_and_entering():
    a = np.full((256, 256, 3), (119, 155, 196), np.uint8)
    b = a.copy()
    for i in range(4):
        cv2.line(b, (0, 100 + 18 * i), (139 - i * 7, 94 + 18 * i), (132, 167, 209), 16)
    mask = _canonical_face_mask()
    for prior in (a, None):
        risk = foreground(b, prior, mask)
        assert risk[98, 110] == 1 and not risk[185, 165]


@pytest.mark.parametrize("kind", ["hair", "glasses"])
def test_guard_through_eye(kind):
    a = np.full((256, 256, 3), 160, np.uint8)
    b = a.copy()
    if kind == "hair":
        cv2.line(b, (66, 30), (98, 125), (10, 12, 13), 4)
    else:
        cv2.ellipse(b, (96, 110), (36, 20), 0, 0, 360, (12, 12, 12), 3)
    risk = _guard_occlusions(b, a, np.ones((256, 256), np.float32))
    assert np.all(risk[b[:, :, 0] < 100] == 1)


def test_blink_and_articulation_sequence():
    t = TemporalStabilizer()
    mask = _canonical_face_mask()
    pts = np.array([[90, 115], [166, 115], [128, 155], [100, 190], [156, 190]], np.float32)
    target = np.full((256, 256, 3), 128, np.uint8)
    for i in range(64):
        t.smooth_keypoints("only", pts, frame_index=i, confidence=0.99, motion_consistency=0.9)
        t.foreground_mask("only", target, mask)
        blink = float(i % 8 == 4)
        jaw = float(i % 4) / 3
        groups = {}
        for name, x, y, w, h in [
            ("left_eye", 90, 115, 20, 8 * (1 - blink)),
            ("outer_lips", 128, 190, 30, 6 + 12 * jaw),
        ]:
            groups[name] = (
                np.array([[x - w, y], [x, y - h], [x + w, y], [x, y + h]]) / 256
            ).tolist()
        features, protect = _features(
            groups,
            target.shape,
            np.eye(2, 3, dtype=np.float32),
            dict(eyeBlinkRight=blink, jawOpen=jaw),
        )
        assert (protect[115, 90] > 0.5) == bool(blink)
        assert (protect[190, 128] > 0.5) == (jaw > 0.6)
        patch = target + int(jaw * 10)
        out = t.stabilize_patch("only", target, patch, features)
        assert np.array_equal(out[190, 128], patch[190, 128])
    assert len(t._states) == 1
    assert (
        sum(x.nbytes for x in vars(t._states["only"]).values() if isinstance(x, np.ndarray))
        < 1024**2
    )
    t.reset()
    assert not t._states


def test_provider_fallback(monkeypatch):
    monkeypatch.setattr(
        device,
        "probe_onnx_gpu",
        lambda _: dict(dml_runtime_verified=False, cuda_runtime_verified=False),
    )
    assert device.resolve_execution_device("dml") == ("cpu", ["CPUExecutionProvider"])


def test_real_high_quality_audio_pts_and_guard(tmp_path):
    public = Path(__file__).resolve().parents[2] / "public"
    src = public / "original.mp4"
    det = YuNetDetector()
    swap = GhostFaceSwapper()
    frames = list(iter_video_frames(src, end=0.25))
    rows = [dict(timestamp=f.timestamp, bbox=det.detect(f.bgr)[0].bbox) for f in frames]
    out = tmp_path / "high.mp4"
    try:
        loaded = swap.load("auto")
        with MediaPipeLandmarker() as mesh:
            ident = swap.extract_reference_identity(
                cv2.imread(str(public / "result.webp")), det, mesh
            )
            stats = render_video_replacement(
                video_path=src,
                output_path=out,
                identities={"t": ident},
                track_hints={"t": TrackTargetHint("t", rows)},
                swapper=swap,
                detector=det,
                landmarker=mesh,
                settings={"quality_preset": "high"},
                end_sec=0.25,
            )
        assert stats.device == loaded["device"]
        assert stats.replaced_frames == len(frames) and stats.audio_preserved
        assert stats.restoration_rejected == 0 and stats.timing_ms["restoration_ms"] > 0
        assert [f.timestamp for f in iter_video_frames(out)] == pytest.approx(
            [f.timestamp for f in frames], abs=0.001
        )
    finally:
        swap.unload()


def test_preset_workspace_and_consent(tmp_path):
    from uuid import uuid4

    from fastapi.testclient import TestClient

    from app.config import Settings
    from app.main import create_app

    primary = {"X-Workspace-Key": "c" * 64}
    other = {"X-Workspace-Key": "d" * 64}
    api = "/api/v1"
    with TestClient(
        create_app(Settings(storage=tmp_path)),
        base_url="http://127.0.0.1:8000",
        client=("127.0.0.1", 53109),
        headers=primary,
    ) as client:
        settings = {
            "quality_preset": "high",
            "restoration_strength": 0.28,
            "occlusion_protection": "standard",
        }
        p = client.post(api + "/projects", json={"settings": settings}).json()
        assert all(p["settings"][k] == v for k, v in settings.items())
        assert client.get(api + "/projects/" + p["id"], headers=other).status_code == 404
        r = client.post(
            api + "/jobs",
            json={"project_id": str(uuid4()), "consent": False, "settings": settings},
        )
        assert r.status_code == 403


def test_pose_gates_cuts_and_cancellation(tmp_path, monkeypatch):
    from app.engine import renderer
    from app.engine.renderer import CancelledError
    from app.engine.swapper import AlignedFace

    public = Path(__file__).resolve().parents[2] / "public"
    src = public / "original.mp4"
    det = YuNetDetector()
    frames = list(iter_video_frames(src, end=0.25))
    rows = [dict(timestamp=f.timestamp, bbox=det.detect(f.bgr)[0].bbox) for f in frames]
    angles = iter([(0, 0), (34, 0), (65, 0), (0, 48), (0, -48), (0, 0)])

    # Inject measured-pose values to test rejection independently of the mesh estimator.
    class Mesh:
        expressions = {}

        def enrich_face(self, frame, face):
            yaw, pitch = next(angles)
            face.pose = dict(yaw=yaw, pitch=pitch)
            pts = cv2.ellipse2Poly((390, 370), (190, 240), 0, 0, 360, 15)
            return {"face_oval": (pts / 768).tolist()}, face.pose, 478

    swap = GhostFaceSwapper()

    def fake_swap(aligned, ref, identity_strength):
        assert isinstance(aligned, AlignedFace)
        return cv2.add(aligned.crop_bgr, (10, 5, 5, 0))

    monkeypatch.setattr(swap, "swap_aligned", fake_swap)
    histograms = iter([np.float32([1, 0])] * 3 + [np.float32([0, 1])] * 3)
    monkeypatch.setattr(renderer, "_frame_histogram", lambda _: next(histograms))
    args = dict(
        video_path=src,
        output_path=tmp_path / "pose.mp4",
        identities={"t": object()},
        track_hints={"t": TrackTargetHint("t", rows)},
        swapper=swap,
        detector=det,
        landmarker=Mesh(),
        settings={"quality_preset": "fast"},
        end_sec=0.25,
    )
    stats = render_video_replacement(**args)
    assert (stats.scene_cuts, stats.replaced_frames, stats.skipped_frames) == (1, 3, 3)
    args["output_path"] = tmp_path / "cancel.mp4"
    with pytest.raises(CancelledError):
        render_video_replacement(**args, should_cancel=lambda: True)
    assert not args["output_path"].exists() and not list(tmp_path.glob("*.part.mp4"))


@pytest.mark.parametrize("kind", ["strand", "rims"])
def test_crossing_with_zero_model_disagreement(kind):
    from app.engine.quality import crossing_objects

    gray = np.full((256, 256), 145, np.uint8)
    cv2.ellipse(gray, (95, 115), (14, 6), 0, 0, 360, 10, -1)
    assert not crossing_objects(gray).any()
    if kind == "strand":
        cv2.line(gray, (80, 36), (109, 151), 15, 4)
    else:
        for x in (95, 161):
            cv2.ellipse(gray, (x, 115), (33, 18), 0, 0, 360, 14, 4)
    assert crossing_objects(gray)[115, 100 if kind == "strand" else 128] == 1
