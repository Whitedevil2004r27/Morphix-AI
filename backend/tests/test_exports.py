"""Synthetic media only. Run actual H.264, AAC and authorized API operations."""

import time
from fractions import Fraction
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import av
import numpy as np
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.config import Settings
from app.engine.export import COMMENT, check_space, description, dimensions, encode, validate
from app.engine.renderer import CancelledError, _draw_disclosure_badge, _mux_audio_stream
from app.main import create_app
from app.schemas.contracts import ExportOutput
from app.services.media_service import sweep


def fixture(path, rate=44100, layout="mono", offset=0, length=0.3, vfr=False, badge=True):
    with av.open(str(path), "w") as c:
        c.metadata["comment"] = COMMENT
        v = c.add_stream("libx264", rate=25)
        v.width, v.height = 384, 256
        v.pix_fmt = "yuv420p"
        v.time_base = v.codec_context.time_base = Fraction(1, 1000)
        if rate:
            a = c.add_stream("aac", rate=rate)
            a.layout = layout
        for i in range(12):
            img = np.full((256, 384, 3), 85 + i, np.uint8)
            if badge:
                _draw_disclosure_badge(img)
            f = av.VideoFrame.from_ndarray(img, format="bgr24")
            f.pts = 40 * i + (15 * (i % 3) if vfr else 0)
            f.time_base = Fraction(1, 1000)
            c.mux(v.encode(f))
        c.mux(v.encode())
        if rate:
            samples = np.arange(round(length * rate))
            data = (np.sin(samples * 2 * np.pi * 400 / rate) * 0.2).astype("float32")
            f = av.AudioFrame.from_ndarray(
                np.stack([data] * (2 if layout == "stereo" else 1)),
                format="fltp",
                layout=layout,
            )
            f.sample_rate = rate
            f.time_base = Fraction(1, rate)
            f.pts = round(offset * rate)
            c.mux(a.encode(f))
            c.mux(a.encode())


@pytest.mark.parametrize(
    "resolution,quality,rate,layout,vfr,audio",
    [
        ("Original", "High", 44100, "mono", False, True),
        ("480p", "Standard", 48000, "stereo", True, True),
        ("720p", "High", 0, "mono", False, True),
        ("1080p", "Maximum", 32000, "mono", False, False),
        ("Original", "Maximum", 32000, "mono", True, True),
    ],
)
def test_stream(tmp_path, resolution, quality, rate, layout, vfr, audio):
    src = tmp_path / "in.mp4"
    fixture(src, rate, layout, vfr=vfr)
    opts = ExportOutput(
        resolution=resolution, quality=quality, preserve_audio=audio
    ).model_dump()
    meta = description(src, opts)
    stages = []
    out = tmp_path / "export.mp4"
    r = encode(src, out, opts, meta, lambda stage, n: stages.append(stage), lambda: False)
    assert r["max_pts_error"] == 0 and meta["frames"] == 12
    assert bool(r["audio_samples"]) == bool(audio and rate)
    assert stages[-1] == "validating_output"
    with av.open(str(out)) as c:
        assert (c.streams.video[0].width, c.streams.video[0].height) == dimensions(
            384, 256, resolution
        )
        assert c.metadata["comment"] == COMMENT
    if meta["passthrough"]:
        assert out.read_bytes() == src.read_bytes()


@pytest.mark.parametrize(
    "rate,layout,offset,length",
    [(32000, "mono", 0.16, 0.2), (48000, "stereo", 0.1, 0.7), (44100, "mono", 0, 0.9)],
)
def test_trim_and_offset(tmp_path, rate, layout, offset, length):
    src = tmp_path / "source.mp4"
    fixture(src, rate, layout, offset, length)
    audio = tmp_path / "trim.m4a"
    with av.open(str(src)) as a, av.open(str(audio), "w", format="mp4") as b:
        out = b.add_stream("aac", rate=rate)
        out.layout = layout
        assert _mux_audio_stream(a, b, out, rate, layout, 0.05, 0.45)[0]
    with av.open(str(audio)) as c:
        pcm = np.concatenate([x.to_ndarray()[0] for x in c.decode(audio=0)])
    active = np.where(np.abs(pcm) > 0.08)[0]
    assert abs(active[0] / rate - max(0, offset - 0.05)) < 0.003
    assert abs(active[-1] / rate - (min(0.45, offset + length) - 0.05)) < 0.003
    assert np.max(np.abs(pcm)) < 0.5


@pytest.mark.parametrize(
    "bad",
    [
        {"format": "MOV"},
        {"resolution": "4K"},
        {"frame_rate": "60 fps"},
        {"aspect_ratio": "1:1"},
        {"ai_generated_label": False},
        {"codec": "hevc"},
        {"quality": "low"},
        {"preserve_audio": "yes"},
    ],
)
def test_unsupported(bad):
    with pytest.raises(ValidationError):
        ExportOutput(**bad)


def test_disk_and_damage(tmp_path, monkeypatch):
    src = tmp_path / "src.mp4"
    fixture(src, badge=False)
    opts = ExportOutput().model_dump()
    m = description(src, opts)
    with pytest.raises(ValueError, match="disclosure"):
        validate(src, src, m)
    monkeypatch.setattr(
        "app.engine.export.shutil.disk_usage", lambda _: SimpleNamespace(free=10)
    )
    with pytest.raises(ValueError, match="storage"):
        check_space(tmp_path)
    src.write_bytes(b"broken")
    with pytest.raises(av.FFmpegError):
        description(src, opts)


def test_cancel_checkpoint(tmp_path):
    src = tmp_path / "in.mp4"
    fixture(src)
    opts = ExportOutput(quality="Standard").model_dump()
    with pytest.raises(CancelledError):
        encode(
            src,
            tmp_path / "temp.mp4",
            opts,
            description(src, opts),
            lambda *_: None,
            lambda: True,
        )


def test_private_lifecycle(tmp_path, monkeypatch):
    cfg = Settings(storage=tmp_path)
    base = "/api/v1"
    prefix = base + "/exports"
    other = {"X-Workspace-Key": "b" * 64}
    public = Path(__file__).resolve().parents[2] / "public"

    def client():
        return TestClient(
            create_app(cfg),
            base_url="http://127.0.0.1:8000",
            client=("127.0.0.1", 53111),
            headers={"X-Workspace-Key": "a" * 64},
        )

    def wait(url):
        deadline = time.monotonic() + 120
        while time.monotonic() < deadline:
            item = c.get(url).json()
            if item["state"] in ("completed", "failed", "cancelled"):
                return item
            time.sleep(0.08)
        raise TimeoutError(url)

    with client() as c:

        def media(name, kind):
            return c.post(
                base + "/media?kind=" + kind,
                headers={"X-Consent": "true"},
                files={"file": (name, (public / name).read_bytes())},
            ).json()["id"]

        video = media("original.mp4", "video")
        ref = media("result.webp", "reference")
        det = c.post(
            base + "/detections", json=dict(video_id=video, consent=True, sample_fps=6)
        ).json()["id"]
        track = wait(base + "/detections/" + det + "?include_frames=true")["tracks"][0][
            "track_id"
        ]
        pid = c.post(
            base + "/projects",
            json=dict(
                video_id=video,
                assignments=[
                    dict(track_id=track, detection_id=det, reference_id=ref, face_index=0)
                ],
                consent=True,
                end=0.5,
            ),
        ).json()["id"]
        jid = c.post(base + "/jobs", json=dict(project_id=pid, consent=True)).json()["id"]
        assert wait(base + "/jobs/" + jid)["state"] == "completed"
        project_url = base + "/projects/" + pid
        preview = base + "/jobs/" + jid + "/output"
        access = preview + "?access_only=true"
        assert c.get(access).status_code == 204
        assert c.get(access, headers=other).status_code == 404
        body = dict(job_id=jid, consent=True)
        assert c.get(project_url).json()["master_id"] == jid
        assert c.patch(project_url, json={"output": {"quality": "Standard"}}).is_success
        assert c.get(project_url).json()["master_id"] == jid
        assert c.patch(project_url, json={"settings": {"identity_strength": 0.7}}).is_success
        assert "master_id" not in c.get(project_url).json()
        assert c.get(preview).status_code == 409
        assert c.get(access).status_code == 409
        assert c.post(prefix, json=body).status_code == 409
        assert c.patch(project_url, json={"settings": {"identity_strength": 0.85}}).is_success
        assert c.get(preview).is_success
        assert c.get(preview, headers=other).status_code == 404
        assert c.post(prefix, json={**body, "consent": False}).status_code == 403
        assert c.post(prefix, json=body, headers=other).status_code == 404
        assert c.post(prefix, json={**body, "output": {"format": "WebM"}}).status_code == 422
        assert c.get(prefix + "/" + str(uuid4())).status_code == 404

        def submit():
            response = c.post(prefix, json=body)
            assert response.status_code == 202, response.text
            return response.json()["id"]

        with monkeypatch.context() as patch:
            patch.setattr(c.app.state.generation_runner, "enqueue_export", lambda *_: None)
            cancelled = submit()
            assert c.post(prefix + "/" + cancelled + "/cancel").json()["state"] == "cancelled"
            interrupted = submit()
            part = tmp_path / "outputs" / (interrupted + ".part.mp4")
            part.write_bytes(b"incomplete")
    with client() as c:
        assert (
            c.get(prefix + "/" + interrupted).json()["state"] == "failed" and not part.exists()
        )
        assert c.get(prefix, headers=other).json()["items"] == []
        with monkeypatch.context() as patch:

            def fail(src, tmp, *args):
                tmp.write_bytes(b"truncated")
                raise OSError("encoder")

            patch.setattr("app.services.export_service.encode", fail)
            failed = submit()
            assert wait(prefix + "/" + failed)["state"] == "failed"
            assert not list((tmp_path / "outputs").glob("*.part.mp4"))
        eid = submit()
        url = prefix + "/" + eid
        assert wait(url)["state"] == "completed"
        assert submit() == eid
        assert "owner" not in c.get(url).json()
        assert c.get(url + "/download", headers={"Range": "bytes=0-15"}).status_code == 206
        for route in ("", "/events", "/download"):
            assert c.get(url + route, headers=other).status_code == 404
        assert c.post(url + "/cancel", headers=other).status_code == 404
        assert c.delete(url, headers=other).status_code == 404
        assert c.get(url + "/events").json()["events"][-1]["state"] == "completed"
        path = tmp_path / "outputs" / (eid + ".mp4")
        sweep(cfg)
        assert path.is_file()
        data = path.read_bytes()
        path.write_bytes(data[:-1] + bytes([data[-1] ^ 1]))
        assert c.get(url + "/download").status_code == 410
        assert c.get(url).json()["state"] == "corrupt"
        assert c.delete(url).status_code == 204 and not path.exists()
        master = tmp_path / "outputs" / (jid + ".mp4")
        original = master.read_bytes()
        master.write_bytes(original[:-1] + bytes([original[-1] ^ 1]))
        assert c.get(preview).status_code == 410
        master.write_bytes(original)
        new = submit()
        assert wait(prefix + "/" + new)["state"] == "completed"
        withdrawal = {"consent": False}
        assert c.patch(project_url, json=withdrawal, headers=other).status_code == 404
        assert c.get(access).status_code == 204
        assert c.patch(project_url, json=withdrawal).json()["consent"] is False
        assert "master_id" not in c.get(project_url).json()
        assert c.get(preview).status_code == 403
        assert c.get(access).status_code == 403
        history = c.get(prefix).json()["items"]
        assert next(i for i in history if i["id"] == new)["state"] == "unavailable"
        assert c.get(prefix + "/" + new + "/download").status_code == 403
        assert c.post(prefix, json=body).status_code == 403
