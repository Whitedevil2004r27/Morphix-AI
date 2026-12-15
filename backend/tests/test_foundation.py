import io
import os
from pathlib import Path
from uuid import uuid4

import av
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app.config import Settings
from app.database import db
from app.main import create_app
from app.schemas.contracts import Transform
from app.services import job_service as jobs
from app.services.media_service import sweep
from app.utils.access import workspace

API = "/api/v1"
KEY = "a" * 64
OTHER = {"X-Workspace-Key": "b" * 64}
SAMPLE = Path(__file__).resolve().parents[2] / "public" / "original.mp4"


@pytest.fixture
def client(tmp_path):
    cfg = Settings(storage=tmp_path, reference_limit=4096, video_limit=2 * 1024 * 1024)
    with TestClient(
        create_app(cfg),
        base_url="http://127.0.0.1:8000",
        client=("127.0.0.1", 53100),
        headers={"X-Workspace-Key": KEY},
    ) as c:
        yield c


def picture(fmt="PNG"):
    out = io.BytesIO()
    Image.new("RGB", (32, 24), "purple").save(out, format=fmt)
    return out.getvalue()


def clip(fmt):
    out = io.BytesIO()
    with av.open(out, "w", format=fmt) as container:
        stream = container.add_stream("libvpx-vp9" if fmt == "webm" else "mpeg4", rate=24)
        stream.width = 64
        stream.height = 48
        stream.pix_fmt = "yuv420p"
        for i in range(12):
            frame = av.VideoFrame.from_image(Image.new("RGB", (64, 48), (i, 20, 50)))
            for packet in stream.encode(frame):
                container.mux(packet)
        for packet in stream.encode():
            container.mux(packet)
    return out.getvalue()


def post(c, data, kind="reference", permission="true"):
    return c.post(
        API + "/media?kind=" + kind,
        headers={"X-Consent": permission},
        files={"file": ("../../outside.exe", data, "application/octet-stream")},
    )


def uploaded(c, data, kind="reference"):
    r = post(c, data, kind)
    assert r.status_code == 201, r.text
    return r.json()


def test_startup(client):
    health = client.get(API + "/health").json()
    assert health["database"] == "ok" and health["detection_available"] is True
    assert health["replacement_available"] is True and health["ai_available"] is True
    caps = client.get(API + "/system/capabilities").json()
    assert caps["active_device"] in ("cpu", "dml", "cuda")
    assert caps["detection_available"] is True and caps["landmark_available"] is True
    assert caps["replacement_available"] is True and caps["ai_available"] is True
    assert "identity_strength" in caps["supported_transform_fields"]
    assert caps["cpu"] and caps["disk_free_bytes"] > 0
    assert client.get("/docs").status_code == 200
    assert len(client.get("/openapi.json").json()["paths"]) == 19


def test_access(client):
    assert client.get(API + "/projects", headers={"X-Workspace-Key": ""}).status_code == 401
    for bad in ({"Origin": "https://example.org"}, {"Host": "public.example"}):
        assert client.get(API + "/health", headers=bad).status_code == 403
    allowed = "http://127.0.0.1:5174"
    assert (
        client.get(API + "/health", headers={"Origin": allowed}).headers[
            "access-control-allow-origin"
        ]
        == allowed
    )


@pytest.mark.parametrize("fmt", ["JPEG", "PNG", "WEBP"])
def test_picture(client, tmp_path, fmt):
    data = picture(fmt)
    item = uploaded(client, data)
    assert (item["width"], item["height"]) == (32, 24)
    assert list((tmp_path / "references").iterdir()) == [tmp_path / "references" / item["id"]]
    assert not (tmp_path.parent / "outside.exe").exists()
    url = API + "/media/" + item["id"]
    assert client.get(url).json() == item
    assert client.get(url + "?content=true").content == data
    assert client.get(url + "?content=true", headers=OTHER).status_code == 404
    assert client.delete(url, headers=OTHER).status_code == 404
    assert client.delete(url).status_code == 204
    assert client.get(url).status_code == 404
    assert not list((tmp_path / "references").iterdir())


@pytest.mark.parametrize("fmt", ["mp4", "webm", "mov"])
def test_video(client, fmt):
    item = uploaded(client, clip(fmt), "video")
    assert item["duration"] == pytest.approx(0.5, abs=0.01) and item["fps"] == pytest.approx(
        24
    )
    assert not item["has_audio"] and item["width"] == 64
    url = API + "/media/" + item["id"] + "?content=true"
    assert client.get(url, headers={"Range": "bytes=0-9"}).status_code == 206


def test_audio(client):
    item = uploaded(client, SAMPLE.read_bytes(), "video")
    assert item["has_audio"] and item["width"] == 768 and item["fps"] == 24


@pytest.mark.parametrize(
    "data,kind,expected",
    [
        (b"", "video", 422),
        (b"<!doctype html>", "reference", 415),
        (b"0000ftypisom", "video", 415),
        (picture(), "video", 415),
        (b"0" * 4097, "reference", 413),
        (b"1" * (2097152 + 1), "video", 413),
    ],
)
def test_rejection(client, tmp_path, data, kind, expected):
    r = post(client, data, kind)
    assert r.status_code == expected, r.text
    assert r.json()["error"]["request_id"]
    for folder in ("temporary", "references", "uploads"):
        assert not list((tmp_path / folder).iterdir())


def test_consent_ids(client):
    assert post(client, picture(), permission="false").status_code in (403, 422)
    assert client.post(API + "/media?kind=video").status_code == 403
    for id, status in (("x", 422), (str(uuid4()), 404)):
        assert client.get(API + "/media/" + id).status_code == status
        assert client.delete(API + "/media/" + id).status_code == status
    url = API + "/projects"
    assert client.post(url, json={"video_id": str(uuid4())}).status_code == 403
    assert (
        client.post(
            url, json={"video_id": uploaded(client, picture())["id"], "consent": True}
        ).status_code
        == 404
    )


def project(c):
    video = uploaded(c, clip("mp4"), "video")
    ref = uploaded(c, picture())
    r = c.post(
        API + "/projects",
        json={
            "video_id": video["id"],
            "assignments": [{"track_id": "sample-0", "reference_id": ref["id"]}],
            "consent": True,
        },
    )
    assert r.status_code == 201, r.text
    return r.json()


def test_crud(client):
    p = project(client)
    assert p["settings"] == Transform().model_dump()
    url = API + "/projects/" + p["id"]
    assert client.get(API + "/projects").json()[0]["id"] == p["id"]
    assert client.get(url).json() == p
    assert client.get(url, headers=OTHER).status_code == 404
    assert (
        client.post(
            API + "/projects", headers=OTHER, json={"consent": True, "video_id": p["video_id"]}
        ).status_code
        == 404
    )
    assert client.patch(url, json={"assignments": []}).status_code == 403
    assert client.patch(url, json={"end": 4}).status_code == 422
    r = client.patch(url, json={"name": "Test", "settings": {"identity_strength": 0.22}})
    assert r.json()["settings"]["identity_strength"] == 0.22
    assert (
        client.patch(url, json={"settings": {"motion_consistency": 0.11}}).json()["settings"][
            "identity_strength"
        ]
        == 0.22
    )
    assert client.delete(url).status_code == 204
    assert client.get(url).status_code == 404
    assert client.get(API + "/media/" + p["video_id"]).status_code == 404


@pytest.mark.parametrize(
    "fields",
    [
        {"identity_strength": 1.1},
        {"skin_tone_blending": -1},
        {"motion_consistency": "0.5"},
        {"edge_blending": True},
        {"lighting_correction": 1},
        {"unexpected": 1},
    ],
)
def test_validation(client, fields):
    assert client.post(API + "/projects", json={"settings": fields}).status_code == 422
    assert (
        client.post(
            API + "/projects", json={"output": {"ai_generated_label": False}}
        ).status_code
        == 422
    )


def test_retention(client, tmp_path):
    cfg = client.app.state.cfg
    p = project(client)
    with db(cfg, True) as c:
        c.execute("UPDATE media SET expires_at='2001'")
    orphan = tmp_path / "temporary" / str(uuid4())
    orphan.touch()
    os.utime(orphan, (0, 0))
    sweep(cfg)
    assert not orphan.exists()
    result = client.get(API + "/projects/" + p["id"]).json()
    assert not result["video_id"] and not result["consent"] and not result["assignments"]


def test_jobs(client):
    cfg = client.app.state.cfg
    p = project(client)
    jid = jobs.enqueue(cfg, p["id"])
    with pytest.raises(ValueError):
        jobs.advance(cfg, jid, "processing")
    jobs.advance(cfg, jid, "validating")
    jobs.advance(cfg, jid, "detecting", 1, 12)
    assert jobs.request_cancel(cfg, workspace(KEY), jid)
    with pytest.raises(ValueError):
        jobs.advance(cfg, jid, "tracking")
    jobs.advance(cfg, jid, "cancelled")
    with db(cfg) as c:
        assert (
            c.execute("SELECT count(*) FROM job_events WHERE job_id=?", (jid,)).fetchone()[0]
            == 4
        )


def test_unavailable(client):
    mid = str(uuid4())
    for value, code in ((False, 403), (True, 501)):
        r = client.post(API + "/exports", json={"job_id": mid, "consent": value})
        assert r.status_code == code
    assert client.get(API + "/exports/" + mid).status_code == 501


def test_shared_copy(client):
    p = project(client)
    body = {k: p[k] for k in ("video_id", "assignments", "consent")}
    r = client.post(API + "/projects", json=body)
    assert r.status_code == 201
    assert client.delete(API + "/projects/" + p["id"]).status_code == 204
    assert client.get(API + "/media/" + p["video_id"]).status_code == 200
    assert client.delete(API + "/media/" + p["video_id"]).status_code == 204
    restored = client.get(API + "/projects/" + r.json()["id"]).json()
    assert not restored["video_id"] and not restored["assignments"] and not restored["consent"]


def test_disclosure(client):
    assert (
        client.post(
            API + "/projects", json={"output": {"ai_generated_label": False}}
        ).status_code
        == 422
    )
    assert client.post(API + "/projects", json={"consent": "true"}).status_code == 422


def test_chunked_limit(client):
    def chunks():
        yield b'--abc\r\nContent-Disposition: form-data; name="file"; filename="a.png"\r\n\r\n'
        yield b"x" * 3000
        yield b"y" * 3000
        yield b"\r\n--abc--\r\n"

    r = client.post(
        API + "/media?kind=reference",
        headers={"Content-Type": "multipart/form-data; boundary=abc", "X-Consent": "true"},
        content=chunks(),
    )
    assert r.status_code == 413


def test_remote_peer(tmp_path):
    with TestClient(
        create_app(Settings(storage=tmp_path)),
        base_url="http://127.0.0.1:8000",
        client=("192.0.2.1", 55555),
    ) as remote:
        assert remote.get(API + "/health").status_code == 403


def test_full_job_lifecycle(client):
    cfg = client.app.state.cfg
    jid = jobs.enqueue(cfg, project(client)["id"])
    for stage in ["validating", "detecting", "tracking", "processing", "rendering"]:
        jobs.advance(cfg, jid, stage, 0, 5)
    with pytest.raises(ValueError):
        jobs.advance(cfg, jid, "completed", 5, 5)
    jobs.advance(cfg, jid, "rendering", 5, 5)
    jobs.advance(cfg, jid, "completed", 5, 5)
    assert not jobs.request_cancel(cfg, workspace(KEY), jid)
    with pytest.raises(ValueError):
        jobs.advance(cfg, jid, "failed", error="late")


def test_explicit_defaults(client):
    result = client.post(API + "/projects", json={}).json()
    assert result["settings"] == {
        "identity_strength": 0.85,
        "expression_preservation": 0.95,
        "skin_tone_blending": 0.70,
        "facial_detail_enhancement": 0.55,
        "motion_consistency": 0.90,
        "edge_blending": 0.75,
        "lighting_correction": True,
        "face_restoration": True,
        "flicker_reduction": True,
    }
    assert result["output"]["ai_generated_label"] is True
