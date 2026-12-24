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
    assert len(client.get("/openapi.json").json()["paths"]) == 27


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


def test_missing_export_and_consent(client):
    mid = str(uuid4())
    for value, code in ((False, 403), (True, 404)):
        r = client.post(API + "/exports", json={"job_id": mid, "consent": value})
        assert r.status_code == code
    assert client.get(API + "/exports/" + mid).status_code == 404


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


@pytest.mark.parametrize("hours", [0, -1, 169, True, "12"])
def test_retention_bounds(client, hours):
    assert client.put(API + "/workspace", json={"hours": hours}).status_code == 422


def test_workspace_preferences_and_clock(client):
    from datetime import datetime

    url = API + "/workspace"
    assert client.get(url).json()["jobs"] == []
    assert client.put(url, json={"hours": 12}).status_code == 200
    assert client.get(url, headers=OTHER).json()["hours"] == 168
    video = uploaded(client, clip("mp4"), "video")
    assert (
        datetime.fromisoformat(video["expires_at"])
        - datetime.fromisoformat(video["created_at"])
    ).total_seconds() == pytest.approx(43200, abs=1)
    clock = API + "/media/" + video["id"] + "?clock=true"
    assert client.get(clock, headers=OTHER).status_code == 404
    assert client.get(clock).json() == pytest.approx([i / 24 for i in range(12)], abs=1e-6)
    assert client.get(url).json()["bytes"] == video["size"]
    assert client.get(url, headers=OTHER).json()["bytes"] == 0
    assert client.post(url + "/cleanup").status_code == 200
    assert client.get(clock).status_code == 200


def test_workspace_history(client):
    video = uploaded(client, SAMPLE.read_bytes(), "video")
    url = API + "/detections"
    payload = {"video_id": video["id"], "consent": False}
    assert client.post(url, json=payload).status_code == 403
    result = client.post(url, json={**payload, "consent": True}).json()
    jobs = client.get(API + "/workspace").json()["jobs"]
    assert jobs[0]["id"] == result["id"] and "owner" not in jobs[0]
    assert client.get(API + "/workspace", headers=OTHER).json()["jobs"] == []
    assert client.post(url + "/" + result["id"] + "/cancel").is_success


def test_server_snapshot_edit_and_duplicate(client):
    source = project(client)
    url = API + "/projects/" + source["id"]
    assert client.patch(url, json={"name": "Renamed"}).is_success
    p = client.get(url).json()
    assert p["name"] == "Renamed"
    copy = {
        k: p[k] for k in ("video_id", "name", "assignments", "settings", "output", "consent")
    }
    assert client.post(API + "/projects", json={**copy, "consent": False}).status_code == 403
    other = client.post(API + "/projects", json=copy).json()
    assert other["id"] != source["id"]
    assert client.delete(url).is_success
    assert (
        client.get(API + "/projects/" + other["id"]).json()["video_id"] == source["video_id"]
    )


def test_queue_and_diagnostics(client):
    from threading import Event

    cfg = client.app.state
    assert cfg.detection_runner._executor is cfg.generation_runner.executor
    caps = client.get(API + "/system/capabilities").json()
    assert caps["disk_free_bytes"] > 0 and caps["ram_bytes"] >= caps["available_ram_bytes"] > 0
    assert "CPUExecutionProvider" in caps["execution_providers"]
    assert all("path" not in model for model in caps["models"].values())
    hold = Event()
    worker = cfg.generation_runner.executor.submit(hold.wait, 20)
    try:
        video = uploaded(client, SAMPLE.read_bytes(), "video")
        for _ in range(6):
            queued = client.post(
                API + "/detections", json={"video_id": video["id"], "consent": True}
            ).json()
            assert queued["state"] == "queued"
            url = API + "/detections/" + queued["id"] + "/cancel"
            assert client.post(url, headers=OTHER).status_code == 404
            assert client.post(url).json()["state"] == "cancelled"
        jobs = client.get(API + "/workspace").json()["jobs"]
        assert len(jobs) == 6 and all(item["state"] == "cancelled" for item in jobs)
    finally:
        hold.set()
        worker.result()


def test_render_error_redaction():
    from app.engine.swapper import SwapperError
    from app.services.job_service import render_error

    for exc in [
        SwapperError("model_verification_failed", "private/secret"),
        ValueError("private/secret"),
        FileNotFoundError("private/secret"),
        MemoryError("private/secret"),
        OSError(28, "private/secret"),
    ]:
        assert "secret" not in render_error(exc)


@pytest.mark.parametrize(
    "origin",
    [
        "http://localhost:99999",
        "https://@localhost",
        "http://localhost:0",
        "https://localhost/path",
        "http://example.org",
    ],
)
def test_invalid_local_origin(tmp_path, origin):
    with pytest.raises(ValueError):
        Settings(storage=tmp_path, origins=[origin])


def test_local_docs_and_origin(client):
    assert "https://" not in client.get("/docs").text
    assert client.get(API + "/health").json()["version"] == "1.0.0"
    for host in ["bad@localhost", "localhost:8000/path", "localhost.localdomain"]:
        assert client.get(API + "/health", headers={"Host": host}).status_code == 403
    r = client.options(
        API + "/projects",
        headers={"Origin": "https://other.example", "Access-Control-Request-Method": "POST"},
    )
    assert r.status_code == 403 and "access-control-allow-origin" not in r.headers


@pytest.mark.parametrize("body", [b" " * 65537, iter([b"x" * 40000, b"x" * 40000])])
def test_limit_json(client, body):
    assert (
        client.post(
            API + "/projects", content=body, headers={"Content-Type": "application/json"}
        ).status_code
        == 413
    )


@pytest.mark.parametrize(
    "name",
    ["../x.png", "C:\\private\\portrait.exe", "x.jpg:stream", "..\\x.mp4", "x.webp.exe"],
)
def test_discard_untrusted_names(client, tmp_path, name):
    def send(data):
        return client.post(
            API + "/media?kind=reference",
            headers={"X-Consent": "true"},
            files={"file": (name, data, "image/png")},
        )

    assert send(b"not an image").status_code == 415
    r = send(picture())
    assert r.status_code == 415 and name not in r.text
    r = post(client, picture())
    assert r.status_code == 201 and "outside.exe" not in r.text
    assert [p.name for p in (tmp_path / "references").iterdir()] == [r.json()["id"]]
    assert not list((tmp_path / "temporary").iterdir())


def test_scoped_reset(client, tmp_path):
    p = project(client)
    other = client.post(API + "/projects", headers=OTHER, json={"name": "preserve"}).json()

    def reset(value):
        return client.request("DELETE", API + "/workspace", json={"confirm": value})

    assert reset("bad").status_code == 422
    assert client.get(API + "/projects/" + p["id"]).is_success
    assert reset("RESET").is_success
    assert client.get(API + "/projects/" + p["id"]).status_code == 404
    assert client.get(API + "/projects/" + other["id"], headers=OTHER).is_success
    assert client.get(API + "/workspace").json()["bytes"] == 0
    assert not list((tmp_path / "uploads").iterdir())


def test_revoke_then_reassign(client, tmp_path):
    from fastapi import HTTPException

    from app.database import now, uid
    from app.services.project_service import require_grant

    cfg = client.app.state.cfg
    p = project(client)
    url = API + "/projects/" + p["id"]
    jid = uid()
    with db(cfg, True) as c:
        c.execute(
            """INSERT INTO generation_jobs(id,owner,project_id,video_id,detection_id,state,assignments_json,settings_json,created_at,updated_at)
        VALUES(?,?,?,?,?,'queued','[]','{}',?,?)""",
            (jid, workspace(KEY), p["id"], p["video_id"], uid(), now(), now()),
        )
        c.execute(
            "INSERT INTO generation_grants SELECT ?,id,? FROM consent_records WHERE project_id=?",
            (jid, now(), p["id"]),
        )
        require_grant(c, workspace(KEY), jid)
    assert (
        client.request("DELETE", API + "/workspace", json={"confirm": "RESET"}).status_code
        == 409
    )
    assert client.post(API + "/jobs/" + jid + "/cancel", headers=OTHER).status_code == 404
    assert (
        client.post(
            API + "/jobs", headers=OTHER, json=dict(project_id=p["id"], consent=True)
        ).status_code
        == 404
    )
    assert client.patch(url, json=dict(assignments=[], consent=True)).is_success
    assert client.patch(url, json=dict(assignments=p["assignments"], consent=True)).is_success
    with db(cfg) as c, pytest.raises(HTTPException):
        require_grant(c, workspace(KEY), jid)
    partial = tmp_path / "outputs" / (jid + ".part.mp4")
    partial.write_bytes(b"incomplete")
    client.app.state.generation_runner.recover(cfg)
    assert client.get(API + "/jobs/" + jid).json()["state"] == "failed"
    assert not partial.exists()
    assert client.delete(API + "/media/" + p["video_id"]).is_success
    assert client.get(API + "/jobs/" + jid).status_code == 404


def test_backup_recovery(client, tmp_path):
    from app.database import initialize
    from metadata_backup import recover, snapshot

    cfg = client.app.state.cfg
    p = project(client)
    token = snapshot(cfg)
    restored = recover(cfg, token)
    assert restored != tmp_path
    with db(Settings(storage=restored)) as c:
        from app.database import CURRENT_SCHEMA_VERSION

        assert c.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert c.execute("PRAGMA user_version").fetchone()[0] == CURRENT_SCHEMA_VERSION
        assert not c.execute("PRAGMA foreign_key_check").fetchall()
        assert c.execute("SELECT id FROM projects").fetchone()[0] == p["id"]
    with pytest.raises(ValueError):
        recover(cfg, "../other")
    with db(cfg, True) as c:
        c.execute("PRAGMA user_version=100")
    with pytest.raises(ValueError):
        initialize(cfg)
    assert client.get(API + "/projects/" + p["id"]).is_success


def test_draining(client):
    client.app.state.draining = True
    assert client.post(API + "/projects", json={}).status_code == 503
    assert client.get(API + "/workspace").is_success


def test_safe_system_summary(client):
    for url in ("/health", "/system/capabilities"):
        report = client.get(API + url).text
        for private in (
            KEY,
            "assignments_json",
            "landmarks_json",
            "embedding",
            workspace(KEY),
            str(client.app.state.cfg.storage),
        ):
            assert private not in report


def test_stale_output_cleanup(client, tmp_path):
    orphan = tmp_path / "outputs" / (str(uuid4()) + ".part.mp4")
    unknown = tmp_path / "outputs" / "unmanaged.mp4"
    for path in (orphan, unknown):
        path.write_bytes(b"incomplete")
    sweep(client.app.state.cfg)
    assert not orphan.exists() and unknown.exists()


def test_extension_and_validation_privacy(client):
    r = client.post(
        API + "/media?kind=reference",
        headers={"X-Consent": "true"},
        files={"file": ("face.jpg", picture(), "image/jpeg")},
    )
    assert r.status_code == 415
    r = client.post(API + "/projects", json={"private-field": "secret"})
    assert r.status_code == 422 and "private-field" not in r.text and "secret" not in r.text


def test_concurrent_snapshots(client):
    from concurrent.futures import ThreadPoolExecutor

    def create(i):
        result = client.post(API + "/projects", json={"name": f"local {i}"})
        assert result.status_code == 201
        return result.json()["id"]

    with ThreadPoolExecutor(max_workers=4) as pool:
        ids = set(pool.map(create, range(8)))
    assert len(ids) == 8 and ids == {r["id"] for r in client.get(API + "/projects").json()}
    assert not client.get(API + "/projects", headers=OTHER).json()
