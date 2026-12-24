"""Local controlled fault injection, separate from physical provider benchmarks."""

from types import SimpleNamespace

import numpy as np
import pytest

from app.engine import swapper
from app.services.job_service import render_error


@pytest.mark.parametrize("provider", ["cpu", "dml"])
def test_release_partial_sessions(monkeypatch, provider):
    engine = swapper.GhostFaceSwapper()
    monkeypatch.setattr(
        swapper,
        "resolve_execution_device",
        lambda *_: (
            provider,
            ["CPUExecutionProvider"]
            if provider == "cpu"
            else ["DmlExecutionProvider", "CPUExecutionProvider"],
        ),
    )
    calls = []

    def create(path, providers):
        calls.append(providers[0])
        if len(calls) % 2 == 0:
            raise MemoryError("private file")
        return object()

    monkeypatch.setattr(engine, "_create_session", create)
    with pytest.raises(swapper.SwapperError) as error:
        engine.load(provider)
    assert engine._arcface is engine._converter is engine._generator is None
    assert "private" not in render_error(error.value)
    assert len(calls) == (2 if provider == "cpu" else 4)


def test_gpu_retry_preserves_frame(monkeypatch):
    engine = swapper.GhostFaceSwapper()
    engine.active_device = "dml"

    def failed(*_):
        raise RuntimeError("private GPU error")

    engine._arcface = engine._converter = object()
    engine._generator = SimpleNamespace(run=failed)

    def cpu(provider):
        assert provider == "cpu"
        engine.unload()
        engine.active_device = "cpu"
        engine._generator = SimpleNamespace(
            run=lambda _outputs, feeds: [feeds["target"].copy()]
        )

    monkeypatch.setattr(engine, "load", cpu)
    frame = np.full((256, 256, 3), 255, np.uint8)
    result = engine.swap_aligned(
        SimpleNamespace(crop_bgr=frame), SimpleNamespace(embedding=None)
    )
    assert np.array_equal(frame, result) and engine._input is None
    assert "private" not in engine.fallback_reason


@pytest.mark.parametrize(
    "error,word",
    [
        (MemoryError("secret"), "memory"),
        (OSError(28, "secret"), "storage"),
        (FileNotFoundError("secret"), "missing"),
    ],
)
def test_recovery_guidance(error, word):
    assert word in render_error(error) and "secret" not in render_error(error)


def test_cached_integrity_rechecks_changed_model(tmp_path):
    import hashlib
    import json
    import os

    from app.engine.models import verify_model

    path = tmp_path / "tiny.bin"
    path.write_bytes(b"ok")
    entry = dict(
        name="fixture",
        role="test",
        filename=path.name,
        version="1",
        license="test",
        source_url="local",
        size_bytes=2,
        sha256=hashlib.sha256(b"ok").hexdigest(),
    )
    (tmp_path / "manifest.json").write_text(json.dumps({"models": {"tiny": entry}}))
    assert verify_model("tiny", tmp_path).size_bytes == 2
    path.write_bytes(b"no")
    os.utime(path, (1, 1))
    with pytest.raises(ValueError, match="SHA-256 mismatch"):
        verify_model("tiny", tmp_path)


def test_sqlite_transient_sidecars(tmp_path):
    from concurrent.futures import ThreadPoolExecutor

    from app.config import Settings
    from app.database import db, initialize

    cfg = Settings(storage=tmp_path)
    initialize(cfg)

    def query(i):
        with db(cfg, i % 4 == 0) as connection:
            if i % 4 == 0:
                connection.execute(
                    "INSERT OR REPLACE INTO workspace_retention VALUES(?,1)", (str(i),)
                )
            assert connection.execute("PRAGMA foreign_keys").fetchone()[0] == 1

    with ThreadPoolExecutor(max_workers=4) as executor:
        list(executor.map(query, range(240)))
    with db(cfg) as connection:
        assert (
            connection.execute("SELECT COUNT(*) FROM workspace_retention").fetchone()[0] == 60
        )
        assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"


def test_unsafe_sidecar(tmp_path):
    from app.config import Settings
    from app.database import db, initialize

    cfg = Settings(storage=tmp_path)
    initialize(cfg)
    (cfg.storage / "metadata.sqlite3-wal").mkdir()
    with pytest.raises(ValueError, match="Unsafe metadata"):
        with db(cfg):
            pass
