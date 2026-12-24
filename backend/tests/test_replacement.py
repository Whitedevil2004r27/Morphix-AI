"""Phase 2.3 automated tests: genuine AI face replacement, blending, temporal stability, and jobs API."""

from __future__ import annotations

import io
import shutil
import time
from pathlib import Path
from unittest.mock import patch

import av
import cv2
import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app.config import Settings
from app.engine.blender import FaceBlender, TemporalStabilizer
from app.engine.detector import MediaPipeLandmarker, YuNetDetector
from app.engine.device import probe_onnx_gpu
from app.engine.models import DEFAULT_MODELS_DIR, model_inventory, verify_model
from app.engine.swapper import GhostFaceSwapper, SwapperError, keypoints_from_face
from app.main import create_app

API = "/api/v1"
KEY = "e" * 64
OTHER = {"X-Workspace-Key": "f" * 64}
PUBLIC = Path(__file__).resolve().parents[2] / "public"
SAMPLE_VIDEO = PUBLIC / "original.mp4"
PORTRAIT_A = PUBLIC / "original.webp"
PORTRAIT_B = PUBLIC / "result.webp"


@pytest.fixture
def client(tmp_path):
    cfg = Settings(
        storage=tmp_path,
        reference_limit=10 * 1024 * 1024,
        video_limit=25 * 1024 * 1024,
    )
    with TestClient(
        create_app(cfg),
        base_url="http://127.0.0.1:8000",
        client=("127.0.0.1", 53102),
        headers={"X-Workspace-Key": KEY},
    ) as c:
        yield c


def _upload(client: TestClient, data: bytes, kind: str, name: str = "media") -> dict:
    r = client.post(
        f"{API}/media?kind={kind}",
        headers={"X-Consent": "true"},
        files={"file": (name, data, "application/octet-stream")},
    )
    assert r.status_code == 201, r.text
    return r.json()


def _wait_detection(client: TestClient, did: str, timeout: float = 35.0) -> dict:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        data = client.get(f"{API}/detections/{did}?include_frames=true").json()
        if data["state"] in ("completed", "failed", "cancelled"):
            return data
        time.sleep(0.15)
    raise TimeoutError(f"Detection {did} timed out")


def _wait_job(client: TestClient, jid: str, timeout: float = 90.0) -> dict:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        r = client.get(f"{API}/jobs/{jid}")
        assert r.status_code == 200, r.text
        data = r.json()
        if data["state"] in ("completed", "failed", "cancelled"):
            return data
        time.sleep(0.2)
    raise TimeoutError(f"Generation job {jid} timed out")


def _encode_rgb_frames(frames_rgb: list[np.ndarray], fps: int = 12) -> bytes:
    h, w = frames_rgb[0].shape[:2]
    out = io.BytesIO()
    with av.open(out, "w", format="mp4") as container:
        stream = container.add_stream("mpeg4", rate=fps)
        stream.width = w
        stream.height = h
        stream.pix_fmt = "yuv420p"
        for arr in frames_rgb:
            vf = av.VideoFrame.from_ndarray(arr, format="rgb24")
            for pkt in stream.encode(vf):
                container.mux(pkt)
        for pkt in stream.encode():
            container.mux(pkt)
    return out.getvalue()


def _load_portrait_rgb(path: Path, size: int = 240) -> np.ndarray:
    with Image.open(path) as img:
        return np.array(img.convert("RGB").resize((size, size), Image.Resampling.LANCZOS))


def test_replacement_models_and_tamper_detection(tmp_path):
    inv = model_inventory(DEFAULT_MODELS_DIR)
    for key in ("ghost_1_256", "arcface_converter_ghost", "arcface_w600k_r50"):
        assert inv[key]["verified"] is True

    bad_dir = tmp_path / "models"
    bad_dir.mkdir()
    shutil.copy(DEFAULT_MODELS_DIR / "manifest.json", bad_dir / "manifest.json")
    (bad_dir / "arcface_converter_ghost.onnx").write_bytes(b"tampered")
    verify_model.cache_clear()
    with pytest.raises(ValueError, match="Size mismatch|SHA-256 mismatch"):
        verify_model("arcface_converter_ghost", bad_dir)
    verify_model.cache_clear()


def test_swapper_cpu_gpu_identity_alignment_and_blending():
    det = YuNetDetector()
    src_bgr = cv2.imread(str(PORTRAIT_B))
    tgt_bgr = cv2.imread(str(PORTRAIT_A))
    tgt_face = det.detect(tgt_bgr)[0]
    kps5 = keypoints_from_face(tgt_face)

    swapper = GhostFaceSwapper()
    try:
        # 1. Verify CPU execution path explicitly
        info_cpu = swapper.load("cpu")
        assert info_cpu["device"] == "cpu"
        with MediaPipeLandmarker() as lm:
            with patch.object(det, "detect", wraps=det.detect) as detect:
                ident = swapper.extract_reference_identity(src_bgr, det, lm)
                detect.assert_called_once_with(src_bgr)
            assert ident.embedding.shape == (1, 512)
            assert bool(np.isfinite(ident.embedding).all())

            # Blank reference must be rejected cleanly
            blank = np.full((240, 240, 3), 40, dtype=np.uint8)
            with pytest.raises(SwapperError) as exc_info:
                swapper.extract_reference_identity(blank, det, lm)
            assert exc_info.value.code == "invalid_reference_portrait"

            # Multi-face reference requires explicit index when enforced
            comp = np.full((340, 620, 3), 20, dtype=np.uint8)
            comp[40:300, 30:290] = cv2.resize(src_bgr, (260, 260))
            comp[60:280, 350:570] = cv2.resize(tgt_bgr, (220, 220))
            with pytest.raises(SwapperError) as exc_multi:
                swapper.extract_reference_identity(
                    comp, det, lm, require_explicit_selection=True
                )
            assert exc_multi.value.code == "multiple_reference_faces"
            ident_sel = swapper.extract_reference_identity(
                comp, det, lm, face_index=1, require_explicit_selection=True
            )
            assert ident_sel.face_index == 1

        aligned = swapper.align_target(tgt_bgr, kps5)
        assert aligned is not None and aligned.crop_bgr.shape == (256, 256, 3)

        swapped_cpu = swapper.swap_aligned(aligned, ident, identity_strength=1.0)
        swapped_zero = swapper.swap_aligned(aligned, ident, identity_strength=0.0)
        assert swapped_cpu.shape == (256, 256, 3)
        # Strength 0 preserves aligned target; strength 1 genuinely alters facial identity
        assert np.array_equal(swapped_zero, aligned.crop_bgr)
        assert float(np.abs(swapped_cpu.astype(float) - aligned.crop_bgr.astype(float)).mean()) > 8.0

        # Blending modifies inner face while preserving outer border background pixels
        blender = FaceBlender()
        composited = blender.composite(tgt_bgr, swapped_cpu, aligned)
        assert composited.shape == tgt_bgr.shape
        # Top-left background corner untouched
        assert np.array_equal(composited[:80, :80], tgt_bgr[:80, :80])
        # Center facial region genuinely transformed
        h, w = tgt_bgr.shape[:2]
        center_diff = float(
            np.abs(
                composited[h // 3 : 2 * h // 3, w // 3 : 2 * w // 3].astype(float)
                - tgt_bgr[h // 3 : 2 * h // 3, w // 3 : 2 * w // 3].astype(float)
            ).mean()
        )
        assert center_diff > 6.0

        # 2. Verify GPU execution path when verified on host hardware (RTX 2050 DirectML)
        probe = probe_onnx_gpu()
        if probe["gpu_inference_verified"]:
            info_gpu = swapper.load("auto")
            assert info_gpu["device"] in ("dml", "cuda")
            swapped_gpu = swapper.swap_aligned(aligned, ident, identity_strength=1.0)
            assert swapped_gpu.shape == (256, 256, 3)
            # GPU and CPU outputs should match closely
            diff_gpu_cpu = float(
                np.abs(swapped_gpu.astype(float) - swapped_cpu.astype(float)).mean()
            )
            assert diff_gpu_cpu < 3.0
    finally:
        swapper.unload()


def test_temporal_stabilizer_smoothing_and_resets():
    stab = TemporalStabilizer(max_gap_frames=2)
    base = np.array(
        [[100, 100], [200, 100], [150, 145], [115, 190], [185, 190]], dtype=np.float32
    )
    out0 = stab.smooth_keypoints("track-1", base, frame_index=0, confidence=0.95, motion_consistency=0.9)
    assert np.allclose(out0, base)

    jittered = base + np.array([[2.0, -2.0]] * 5, dtype=np.float32)
    out1 = stab.smooth_keypoints("track-1", jittered, frame_index=1, confidence=0.95, motion_consistency=0.9)
    # Smoothed shift should be strictly smaller than raw jitter
    assert float(np.abs(out1 - base).mean()) < 1.8

    # Reset on scene cut or frame gap snaps directly to new location
    stab.reset()
    shifted = base + 40.0
    out2 = stab.smooth_keypoints("track-1", shifted, frame_index=2, confidence=0.95, motion_consistency=0.9)
    assert np.allclose(out2, shifted)


def test_end_to_end_generation_job_audio_disclosure_and_isolation(client):
    video = _upload(client, SAMPLE_VIDEO.read_bytes(), "video", "original.mp4")
    ref = _upload(client, PORTRAIT_B.read_bytes(), "reference", "result.webp")

    # Detection first
    det_id = client.post(
        f"{API}/detections",
        json={"video_id": video["id"], "consent": True, "sample_fps": 8.0},
    ).json()["id"]
    det = _wait_detection(client, det_id)
    assert det["state"] == "completed" and len(det["tracks"]) == 1
    track_id = det["tracks"][0]["track_id"]

    # Create trimmed 0.75s project (18 frames) for fast real end-to-end generation
    proj = client.post(
        f"{API}/projects",
        json={
            "name": "Phase 2.3 E2E",
            "video_id": video["id"],
            "assignments": [{"track_id": track_id, "reference_id": ref["id"]}],
            "start": 0.0,
            "end": 0.75,
            "consent": True,
        },
    ).json()

    # Consent must be true
    assert (
        client.post(
            f"{API}/jobs",
            json={"project_id": proj["id"], "detection_id": det_id, "consent": False},
        ).status_code
        == 403
    )

    created = client.post(
        f"{API}/jobs",
        json={"project_id": proj["id"], "detection_id": det_id, "consent": True},
    )
    assert created.status_code == 202, created.text
    jid = created.json()["id"]

    # Workspace isolation
    assert client.get(f"{API}/jobs/{jid}", headers=OTHER).status_code == 404
    assert client.get(f"{API}/jobs/{jid}/events", headers=OTHER).status_code == 404
    assert client.post(f"{API}/jobs/{jid}/cancel", headers=OTHER).status_code == 404
    assert client.get(f"{API}/jobs/{jid}/output", headers=OTHER).status_code == 404

    final = _wait_job(client, jid)
    assert final["state"] == "completed", final
    assert final["progress"] == 1.0
    assert final["replaced_frames"] >= 15
    assert final["audio_preserved"] is True
    assert final["output_url"] == f"/jobs/{jid}/output"

    # Ordered events
    ev = client.get(f"{API}/jobs/{jid}/events?after=0").json()["events"]
    assert ev[0]["state"] == "queued" and ev[-1]["state"] == "completed"
    assert [e["sequence"] for e in ev] == sorted(e["sequence"] for e in ev)

    # Retrieve generated MP4 and verify real playback + audio + metadata disclosure + pixel change
    out_resp = client.get(f"{API}/jobs/{jid}/output")
    assert out_resp.status_code == 200
    assert out_resp.headers["content-type"] == "video/mp4"
    mp4_bytes = out_resp.content
    assert len(mp4_bytes) > 10_000

    with av.open(io.BytesIO(mp4_bytes)) as out_c, av.open(str(SAMPLE_VIDEO)) as orig_c:
        assert len(out_c.streams.video) == 1
        assert len(out_c.streams.audio) == 1
        assert "AI-generated" in out_c.metadata.get("comment", "")
        gen_frame = next(out_c.decode(out_c.streams.video[0])).to_ndarray(format="bgr24")
        orig_frame = next(orig_c.decode(orig_c.streams.video[0])).to_ndarray(format="bgr24")
        assert gen_frame.shape == orig_frame.shape
        # Center facial region genuinely transformed
        h, w = gen_frame.shape[:2]
        face_diff = float(
            np.abs(
                gen_frame[h // 3 : 2 * h // 3, w // 3 : 2 * w // 3].astype(float)
                - orig_frame[h // 3 : 2 * h // 3, w // 3 : 2 * w // 3].astype(float)
            ).mean()
        )
        assert face_diff > 6.0


def test_selective_multiface_replacement_preserves_unselected_face(client):
    face_a = _load_portrait_rgb(PORTRAIT_A, 220)
    face_b = _load_portrait_rgb(PORTRAIT_B, 220)
    frames = []
    for _ in range(10):
        canvas = np.full((360, 640, 3), (18, 20, 28), dtype=np.uint8)
        canvas[70:290, 40:260] = face_a  # Left person (will be replaced)
        canvas[70:290, 370:590] = face_b  # Right person (MUST be preserved!)
        frames.append(canvas)

    video_bytes = _encode_rgb_frames(frames, fps=10)
    video = _upload(client, video_bytes, "video", "two.mp4")
    # Use Portrait B as reference to replace ONLY left person (Portrait A)
    ref = _upload(client, PORTRAIT_B.read_bytes(), "reference", "ref_b.webp")

    det_id = client.post(
        f"{API}/detections",
        json={"video_id": video["id"], "consent": True, "sample_fps": 10.0},
    ).json()["id"]
    det = _wait_detection(client, det_id)
    assert det["state"] == "completed" and len(det["tracks"]) == 2

    # Identify left track by bbox x-coordinate
    left_track = min(det["tracks"], key=lambda t: t["bbox"][0])
    proj = client.post(
        f"{API}/projects",
        json={
            "name": "Selective replace",
            "video_id": video["id"],
            "assignments": [{"track_id": left_track["track_id"], "reference_id": ref["id"]}],
            "consent": True,
        },
    ).json()

    jid = client.post(
        f"{API}/jobs",
        json={"project_id": proj["id"], "detection_id": det_id, "consent": True},
    ).json()["id"]
    final = _wait_job(client, jid)
    assert final["state"] == "completed", final
    assert final["replaced_frames"] >= 8

    out_bytes = client.get(f"{API}/jobs/{jid}/output").content
    with av.open(io.BytesIO(out_bytes)) as out_c, av.open(io.BytesIO(video_bytes)) as in_c:
        out_frames = [f.to_ndarray(format="rgb24") for f in out_c.decode(out_c.streams.video[0])]
        in_frames = [f.to_ndarray(format="rgb24") for f in in_c.decode(in_c.streams.video[0])]
    mid_out = out_frames[len(out_frames) // 2]
    mid_orig = in_frames[len(in_frames) // 2]

    # Left face (assigned) changed significantly; right face (unassigned) stayed preserved!
    left_diff = float(
        np.abs(
            mid_out[110:250, 80:220].astype(float) - mid_orig[110:250, 80:220].astype(float)
        ).mean()
    )
    right_diff = float(
        np.abs(
            mid_out[110:250, 410:550].astype(float) - mid_orig[110:250, 410:550].astype(float)
        ).mean()
    )
    assert left_diff > 9.0
    assert right_diff < 3.0
    assert left_diff > right_diff * 3.0


def test_no_face_frames_skipped_and_cancellation_cleans_temp(client, tmp_path):
    # Mix 6 face frames + 6 blank no-face frames (also triggers a scene cut!)
    face_a = _load_portrait_rgb(PORTRAIT_A, 220)
    frames = []
    for i in range(12):
        if i < 6:
            c = np.full((320, 320, 3), (18, 20, 28), dtype=np.uint8)
            c[50:270, 50:270] = face_a
            frames.append(c)
        else:
            frames.append(np.full((320, 320, 3), (30, 180, 200), dtype=np.uint8))

    video = _upload(client, _encode_rgb_frames(frames, fps=10), "video", "mixed.mp4")
    ref = _upload(client, PORTRAIT_B.read_bytes(), "reference", "ref.webp")
    det_id = client.post(
        f"{API}/detections",
        json={"video_id": video["id"], "consent": True, "sample_fps": 10.0},
    ).json()["id"]
    det = _wait_detection(client, det_id)
    assert len(det["tracks"]) == 1

    proj = client.post(
        f"{API}/projects",
        json={
            "name": "Mixed frames",
            "video_id": video["id"],
            "assignments": [{"track_id": det["tracks"][0]["track_id"], "reference_id": ref["id"]}],
            "consent": True,
        },
    ).json()
    jid = client.post(
        f"{API}/jobs",
        json={"project_id": proj["id"], "detection_id": det_id, "consent": True},
    ).json()["id"]
    final = _wait_job(client, jid)
    assert final["state"] == "completed", final
    assert final["replaced_frames"] >= 4
    assert final["skipped_frames"] >= 5

    # Cancellation test on full 6-second video
    full_vid = _upload(client, SAMPLE_VIDEO.read_bytes(), "video", "full.mp4")
    full_det = client.post(
        f"{API}/detections",
        json={"video_id": full_vid["id"], "consent": True, "sample_fps": 6.0},
    ).json()["id"]
    d2 = _wait_detection(client, full_det)
    p2 = client.post(
        f"{API}/projects",
        json={
            "name": "Cancel test",
            "video_id": full_vid["id"],
            "assignments": [{"track_id": d2["tracks"][0]["track_id"], "reference_id": ref["id"]}],
            "consent": True,
        },
    ).json()
    j2 = client.post(
        f"{API}/jobs",
        json={"project_id": p2["id"], "detection_id": full_det, "consent": True},
    ).json()["id"]
    c_resp = client.post(f"{API}/jobs/{j2}/cancel", json={"reason": "user_stop"})
    assert c_resp.status_code == 200
    f2 = _wait_job(client, j2)
    assert f2["state"] in ("cancelled", "completed")
    # Ensure zero leftover .part.mp4 temp files exist
    assert not list((tmp_path / "outputs").glob("*.part.mp4"))
