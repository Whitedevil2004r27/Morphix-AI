"""Phase 2.2 automated verification: face detection, landmarks, tracking, and portrait validation."""

from __future__ import annotations

import io
import shutil
import threading
import time
from pathlib import Path
from uuid import uuid4

import av
import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app.config import Settings
from app.engine.models import DEFAULT_MODELS_DIR, model_inventory, verify_model
from app.engine.video import iter_video_frames
from app.main import create_app

API = "/api/v1"
KEY = "c" * 64
OTHER = {"X-Workspace-Key": "d" * 64}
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
        client=("127.0.0.1", 53101),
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


def _wait_detection(client: TestClient, did: str, timeout: float = 30.0) -> dict:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        r = client.get(f"{API}/detections/{did}?include_frames=true")
        assert r.status_code == 200, r.text
        data = r.json()
        if data["state"] in ("completed", "failed", "cancelled"):
            return data
        time.sleep(0.12)
    raise TimeoutError(f"Detection job {did} did not finish within {timeout}s")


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


def test_verified_models_and_tamper_detection(tmp_path):
    inv = model_inventory(DEFAULT_MODELS_DIR)
    assert inv["yunet"]["verified"] is True
    assert inv["mediapipe_face_landmarker"]["verified"] is True

    # Tampered model file must fail SHA-256 verification
    bad_dir = tmp_path / "models"
    bad_dir.mkdir()
    shutil.copy(DEFAULT_MODELS_DIR / "manifest.json", bad_dir / "manifest.json")
    (bad_dir / "face_detection_yunet_2023mar.onnx").write_bytes(b"corrupted")
    verify_model.cache_clear()
    with pytest.raises(ValueError, match="Size mismatch|SHA-256 mismatch"):
        verify_model("yunet", bad_dir)
    verify_model.cache_clear()


def test_single_face_detection_landmarks_thumbnails_and_cleanup(client, tmp_path):
    # Consent and ownership checks
    assert (
        client.post(
            f"{API}/detections", json={"video_id": str(uuid4()), "consent": False}
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"{API}/detections", json={"video_id": str(uuid4()), "consent": True}
        ).status_code
        == 404
    )

    video = _upload(client, SAMPLE_VIDEO.read_bytes(), "video", "original.mp4")
    created = client.post(
        f"{API}/detections",
        json={"video_id": video["id"], "consent": True, "sample_fps": 6.0},
    )
    assert created.status_code == 202, created.text
    did = created.json()["id"]

    # Workspace isolation
    assert client.get(f"{API}/detections/{did}", headers=OTHER).status_code == 404
    assert client.get(f"{API}/detections/{did}/events", headers=OTHER).status_code == 404
    assert client.post(f"{API}/detections/{did}/cancel", headers=OTHER).status_code == 404

    result = _wait_detection(client, did)
    assert result["state"] == "completed", result
    assert result["progress"] == 1.0
    assert result["frames_done"] == result["frames_total"] and result["frames_done"] >= 20
    assert len(result["tracks"]) == 1

    track = result["tracks"][0]
    assert track["track_id"] == "track-1"
    assert track["confidence"] >= 0.80
    assert track["appearance_count"] >= 20
    assert len(track["segments"]) == 1
    assert track["pose"] is not None and all(
        k in track["pose"] for k in ("yaw", "pitch", "roll")
    )
    assert track["landmarks"] is not None and "face_oval" in track["landmarks"]
    assert len(result["frames"]) >= 20

    # Progress events monotonic
    ev_resp = client.get(f"{API}/detections/{did}/events?after=0")
    assert ev_resp.status_code == 200
    events = ev_resp.json()["events"]
    assert events[0]["state"] == "queued"
    assert events[-1]["state"] == "completed"
    seqs = [e["sequence"] for e in events]
    assert seqs == sorted(seqs) and len(set(seqs)) == len(seqs)

    # Dynamic thumbnail served privately with workspace auth
    thumb_url = f"{API}{track['thumbnail_url']}"
    thumb_resp = client.get(thumb_url)
    assert thumb_resp.status_code == 200
    assert thumb_resp.headers["content-type"] == "image/jpeg"
    with Image.open(io.BytesIO(thumb_resp.content)) as thumb_img:
        assert thumb_img.size == (192, 192)
    assert client.get(thumb_url, headers=OTHER).status_code == 404

    # Benchmark telemetry
    bench = result["benchmark"]
    assert bench["elapsed_ms"] > 0 and bench["fps"] > 0 and bench["peak_rss_bytes"] > 0

    # Deleting video cascades detection records and removes thumbnail directory
    assert client.delete(f"{API}/media/{video['id']}").status_code == 204
    assert client.get(f"{API}/detections/{did}").status_code == 404
    assert not (tmp_path / "outputs" / "thumbnails" / did).exists()


def test_multiface_tracking_and_occlusion_reacquisition(client):
    face_a = _load_portrait_rgb(PORTRAIT_A, 220)
    face_b = _load_portrait_rgb(PORTRAIT_B, 220)
    # Give face B a distinct tinted backdrop patch so appearance descriptors differ clearly
    frames = []
    for i in range(24):
        canvas = np.full((360, 640, 3), (18, 20, 28), dtype=np.uint8)
        # Face A moves slightly on the left across all 24 frames
        ax = 40 + (i % 6) * 4
        canvas[70:290, ax : ax + 220] = face_a
        # Face B on the right is visible frames 0..9 and 14..23, occluded on frames 10..13
        if not (10 <= i <= 13):
            bx = 370 - (i % 6) * 4
            canvas[70:290, bx : bx + 220] = face_b
        frames.append(canvas)

    video = _upload(client, _encode_rgb_frames(frames, fps=12), "video", "two_faces.mp4")
    did = client.post(
        f"{API}/detections",
        json={"video_id": video["id"], "consent": True, "sample_fps": 12.0},
    ).json()["id"]
    result = _wait_detection(client, did)
    assert result["state"] == "completed", result
    tracks = result["tracks"]
    assert len(tracks) == 2

    # Continuous track (Face A) vs occluded & reacquired track (Face B)
    counts = sorted(t["appearance_count"] for t in tracks)
    assert counts[1] >= 22  # Face A visible across nearly all frames
    assert counts[0] >= 16  # Face B reacquired across occlusion gap
    occluded_track = min(tracks, key=lambda t: t["appearance_count"])
    assert "occlusion_reacquired" in occluded_track["quality_flags"]
    assert len(occluded_track["segments"]) >= 2


def test_scene_cut_prevents_false_identity_merge(client):
    face_a = _load_portrait_rgb(PORTRAIT_A, 240)
    face_b = _load_portrait_rgb(PORTRAIT_B, 240)
    # Shift hue/tint on scene B so the scene cut and subject appearance are unmistakably distinct
    face_b_cool = face_b.copy()
    face_b_cool[:, :, 2] = np.clip(face_b_cool[:, :, 2].astype(int) + 45, 0, 255).astype(
        np.uint8
    )
    face_b_cool[:, :, 0] = np.clip(face_b_cool[:, :, 0].astype(int) - 35, 0, 255).astype(
        np.uint8
    )

    frames = []
    for i in range(16):
        if i < 8:
            canvas = np.full((360, 480, 3), (12, 10, 18), dtype=np.uint8)
            canvas[60:300, 120:360] = face_a
        else:
            canvas = np.full((360, 480, 3), (40, 195, 220), dtype=np.uint8)
            canvas[60:300, 120:360] = face_b_cool
        frames.append(canvas)

    video = _upload(client, _encode_rgb_frames(frames, fps=8), "video", "cut.mp4")
    did = client.post(
        f"{API}/detections",
        json={"video_id": video["id"], "consent": True, "sample_fps": 8.0},
    ).json()["id"]
    result = _wait_detection(client, did)
    assert result["state"] == "completed", result
    assert len(result["scene_cuts"]) >= 1
    assert len(result["tracks"]) == 2


def test_blank_video_reports_zero_tracks(client):
    frames = [np.full((240, 320, 3), (30, 30, 40), dtype=np.uint8) for _ in range(10)]
    video = _upload(client, _encode_rgb_frames(frames, fps=10), "video", "blank.mp4")
    did = client.post(
        f"{API}/detections",
        json={"video_id": video["id"], "consent": True, "sample_fps": 10.0},
    ).json()["id"]
    result = _wait_detection(client, did)
    assert result["state"] == "completed"
    assert result["tracks"] == []
    assert result["frames"] == []


def test_reference_portrait_validation(client):
    # Consent check
    assert (
        client.post(
            f"{API}/detections/reference",
            json={"media_id": str(uuid4()), "consent": False},
        ).status_code
        == 403
    )

    # Valid single portrait
    ref_ok = _upload(client, PORTRAIT_A.read_bytes(), "reference", "original.webp")
    r_ok = client.post(
        f"{API}/detections/reference",
        json={"media_id": ref_ok["id"], "consent": True},
    )
    assert r_ok.status_code == 200, r_ok.text
    body = r_ok.json()
    assert body["valid"] is True
    assert body["face_count"] == 1
    assert body["quality"]["score"] >= 0.6
    assert body["quality"]["landmarks_detected"] is True
    assert body["quality"]["dense_landmark_count"] >= 468
    assert body["quality"]["pose"] is not None

    # Workspace isolation
    assert (
        client.post(
            f"{API}/detections/reference",
            headers=OTHER,
            json={"media_id": ref_ok["id"], "consent": True},
        ).status_code
        == 404
    )

    # No-face blank image -> rejected
    blank_buf = io.BytesIO()
    Image.new("RGB", (320, 320), (40, 45, 55)).save(blank_buf, format="JPEG")
    ref_none = _upload(client, blank_buf.getvalue(), "reference", "blank.jpg")
    r_none = client.post(
        f"{API}/detections/reference",
        json={"media_id": ref_none["id"], "consent": True},
    )
    assert r_none.status_code == 200
    b_none = r_none.json()
    assert b_none["valid"] is False
    assert b_none["face_count"] == 0
    assert any(i["code"] == "no_face_detected" for i in b_none["issues"])

    # A composite must require explicit face selection.
    a = _load_portrait_rgb(PORTRAIT_A, 260)
    b = _load_portrait_rgb(PORTRAIT_B, 220)
    comp = np.full((340, 620, 3), (16, 16, 22), dtype=np.uint8)
    comp[40:300, 30:290] = a
    comp[60:280, 350:570] = b
    comp_buf = io.BytesIO()
    Image.fromarray(comp).save(comp_buf, format="JPEG", quality=92)
    ref_multi = _upload(client, comp_buf.getvalue(), "reference", "two.jpg")
    r_multi = client.post(
        f"{API}/detections/reference",
        json={"media_id": ref_multi["id"], "consent": True},
    )
    assert r_multi.status_code == 200
    b_multi = r_multi.json()
    assert b_multi["valid"] is False and b_multi["primary_face"] is None
    choice = client.post(
        f"{API}/detections/reference",
        json={"media_id": ref_multi["id"], "consent": True, "face_index": 1},
    ).json()
    assert choice["valid"] and choice["primary_face"] == choice["faces"][1]
    assert client.post(
        f"{API}/detections/reference", json={"media_id": ref_multi["id"], "consent": True}
    ).json()["selection_required"]
    assert b_multi["face_count"] == 2
    assert any(i["code"] == "multiple_faces_detected" for i in b_multi["issues"])


def test_detection_cancellation_checkpoint(client):
    # Deterministic streaming cancellation check
    ev = threading.Event()
    yielded = 0
    for _frame in iter_video_frames(SAMPLE_VIDEO, sample_fps=24.0, should_cancel=ev.is_set):
        yielded += 1
        if yielded == 3:
            ev.set()
    assert yielded == 3

    # End-to-end API cancellation
    video = _upload(client, SAMPLE_VIDEO.read_bytes(), "video", "original.mp4")
    created = client.post(
        f"{API}/detections",
        json={"video_id": video["id"], "consent": True, "sample_fps": 24.0},
    ).json()
    did = created["id"]
    cancel_resp = client.post(f"{API}/detections/{did}/cancel", json={"reason": "test_cancel"})
    assert cancel_resp.status_code == 200
    final = _wait_detection(client, did)
    assert final["state"] in ("cancelled", "completed")
    if final["state"] == "cancelled":
        assert final["cancel_requested_at"] is not None
        assert final["tracks"] == []


def test_project_accepts_real_track_ids(client):
    video = _upload(client, SAMPLE_VIDEO.read_bytes(), "video", "original.mp4")
    ref = _upload(client, PORTRAIT_B.read_bytes(), "reference", "result.webp")
    bad = {
        "video_id": video["id"],
        "assignments": [{"track_id": "track-1", "reference_id": ref["id"]}],
        "consent": True,
    }
    assert client.post(API + "/projects", json=bad).status_code == 422
    started = client.post(
        API + "/detections",
        json={
            "video_id": video["id"],
            "consent": True,
            "start": 1.0,
            "end": 2.0,
            "sample_fps": 5,
        },
    ).json()
    result = _wait_detection(client, started["id"])
    assert result["state"] == "completed" and result["frames_done"] == 5
    assert all(1 <= f["timestamp"] < 2 and f["pts"] is not None for f in result["frames"])
    path = f"{API}/detections/{started['id']}"
    assert client.get(path + "/faces", headers=OTHER).status_code == 404
    assert client.get(path + "/faces").json()["faces"][0]["first_seen"] == 1
    events = client.get(path + "/events").json()["events"]
    assert {"decoding", "analyzing"} <= {ev["state"] for ev in events}
    assert events[-1]["source_time"] >= 1.7
    proj = client.post(
        f"{API}/projects",
        json={
            "name": "Tracked project",
            "video_id": video["id"],
            "assignments": [{"track_id": "track-1", "reference_id": ref["id"]}],
            "consent": True,
        },
    )
    assert proj.status_code == 201, proj.text
    assert proj.json()["assignments"][0]["track_id"] == "track-1"


def test_ambiguous_assignment():
    from app.engine.tracker import _solve_assignment

    pairs = _solve_assignment(np.full((2, 2), 0.15), 0.5)
    assert len(pairs) == 2 and all(p[3] for p in pairs)


@pytest.mark.parametrize("device", ["cpu", "auto", "cuda"])
def test_real_provider_and_memory(device):
    import cv2
    import psutil

    from app.engine.detector import YuNetDetector
    from app.engine.device import available_onnx_providers

    detector = YuNetDetector(device=device)
    frame = cv2.imread(str(PORTRAIT_A))
    assert detector.detect(frame)
    if device == "cpu" or (
        device == "cuda" and "CUDAExecutionProvider" not in available_onnx_providers()
    ):
        assert detector.provider == "OpenCV CPU"
    elif detector.provider == "OpenCV CPU":
        assert detector.fallback
    else:
        assert detector.provider in available_onnx_providers()
    proc = psutil.Process()
    before = proc.memory_info().rss
    for _ in range(10):
        assert detector.detect(frame)
    assert proc.memory_info().rss - before < 96 * 1024**2


def test_rotation_and_irregular_time_sampling(tmp_path):
    path = tmp_path / "rotated.mp4"
    with av.open(str(path), "w") as c:
        s = c.add_stream("mpeg4", rate=10)
        s.width, s.height, s.pix_fmt = 160, 96, "yuv420p"
        s.set_display_rotation(90)
        for pts in [0, 1, 4, 6, 9]:
            f = av.VideoFrame.from_ndarray(np.zeros((96, 160, 3), np.uint8), format="rgb24")
            f.pts = pts
            c.mux(s.encode(f))
        c.mux(s.encode())
    frames = list(iter_video_frames(path, start=0.2, end=0.9, sample_fps=5))
    assert [f.timestamp for f in frames] == pytest.approx([0.4, 0.6])
    assert all(f.bgr.shape[:2] == (160, 96) and f.pts is not None for f in frames)


def test_reopen_workspace_keeps_detection(tmp_path):
    cfg = Settings(storage=tmp_path)

    def open_client():
        return TestClient(
            create_app(cfg),
            base_url="http://127.0.0.1:8000",
            client=("127.0.0.1", 53101),
            headers={"X-Workspace-Key": KEY},
        )

    with open_client() as client:
        video = _upload(client, SAMPLE_VIDEO.read_bytes(), "video")
        did = client.post(
            API + "/detections", json={"video_id": video["id"], "consent": True, "end": 1}
        ).json()["id"]
        track = _wait_detection(client, did)["tracks"][0]["track_id"]
    with open_client() as client:
        url = API + "/detections/" + did + "/faces"
        assert client.get(url).json()["faces"][0]["track_id"] == track
        assert client.get(url, headers=OTHER).status_code == 404
