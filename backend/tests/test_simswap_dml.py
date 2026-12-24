import hashlib
from types import SimpleNamespace

import numpy as np
import pytest

from app.engine import simswap_dml
from app.engine.swapper import GHOST_256_TEMPLATE, SimSwap512
from app.services.job_service import GenerationRunner


def test_split_alignment_preserves_proxy_and_native_sampling():
    swap = SimSwap512()
    frame = np.random.default_rng(2050).integers(256, size=(640, 640, 3), dtype=np.uint8)
    kps = GHOST_256_TEMPLATE * 1.7 + 80.25
    proxy = swap.align_proxy(frame, kps)
    before = proxy.affine_matrix.copy()
    split = swap.with_native_crop(frame, proxy)
    assert proxy.native_crop is None
    np.testing.assert_array_equal(before, proxy.affine_matrix)
    np.testing.assert_array_equal(split.native_crop, swap.align_target(frame, kps).native_crop)


def test_shared_landmarker_drops_expression_state_even_on_failure():
    runner = GenerationRunner()
    mesh = SimpleNamespace(expressions={"jawOpen": 0.3})
    runner.shared_mesh = lambda: mesh
    try:
        with pytest.raises(RuntimeError, match="cancelled"):
            with runner._generation_mesh(SimSwap512.generator_key) as borrowed:
                assert borrowed is mesh and borrowed.expressions == {}
                borrowed.expressions["eyeBlinkLeft"] = 1
                raise RuntimeError("cancelled")
        assert mesh.expressions == {}
    finally:
        runner.shutdown()


def test_dml_cache_requires_both_digests_and_supports_opt_out(tmp_path, monkeypatch):
    monkeypatch.delenv("MORPHIX_SIMSWAP_FP32", raising=False)
    data = b"verified test graph"
    path = tmp_path / simswap_dml.CACHE_NAME
    source = simswap_dml.SOURCE_SHA256
    monkeypatch.setattr(simswap_dml, "CACHE_SIZE", len(data))
    monkeypatch.setattr(simswap_dml, "CACHE_SHA256", hashlib.sha256(data).hexdigest())
    assert simswap_dml.verified_cache(tmp_path, source) is None
    path.write_bytes(data)
    assert simswap_dml.verified_cache(tmp_path, source) == path
    assert simswap_dml.verified_cache(tmp_path, "another revision") is None
    path.write_bytes(data[::-1])
    assert simswap_dml.verified_cache(tmp_path, source) is None
    path.write_bytes(data)
    monkeypatch.setenv("MORPHIX_SIMSWAP_FP32", "1")
    assert simswap_dml.verified_cache(tmp_path, source) is None


def test_unsupported_dml_cache_retries_original_on_gpu(tmp_path, monkeypatch):
    engine = SimSwap512(tmp_path)
    spec = SimpleNamespace(path=tmp_path / "original", sha256=simswap_dml.SOURCE_SHA256)
    cache = tmp_path / simswap_dml.CACHE_NAME
    monkeypatch.setattr("app.engine.swapper.verified_cache", lambda *args: cache)
    calls = []

    def create(path, providers):
        assert providers == ["DmlExecutionProvider"]
        calls.append(path)
        if path == cache:
            raise RuntimeError("unsupported adapter")
        return "original"

    monkeypatch.setattr(engine, "_create_session", create)
    assert engine._load_dml_generator(spec, ["DmlExecutionProvider"]) == ("original", False)
    assert calls == [cache, spec.path]
