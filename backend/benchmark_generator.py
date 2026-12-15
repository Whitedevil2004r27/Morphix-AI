"""Measure first and sustained GHOST forwards separately on synthetic inputs."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

import cv2
import numpy as np
import onnxruntime as ort
import psutil

from app.engine.detector import MediaPipeLandmarker, YuNetDetector
from app.engine.swapper import GhostFaceSwapper, keypoints_from_face


class ProfiledSwapper(GhostFaceSwapper):
    def _create_session(self, model_path, providers):
        if model_path.name != "ghost_1_256.onnx":
            return super()._create_session(model_path, providers)
        opts = ort.SessionOptions()
        opts.enable_profiling = True
        opts.profile_file_prefix = str(self.profile)
        opts.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
        opts.enable_mem_pattern = providers[0] == "CPUExecutionProvider"
        opts.intra_op_num_threads = 4
        opts.inter_op_num_threads = 1
        s = ort.InferenceSession(str(model_path), opts, providers=providers)
        s.disable_fallback()
        return s


def run(device):
    base = Path(__file__).resolve().parents[1] / "public"
    target = cv2.imread(str(base / "original.webp"))
    source = cv2.imread(str(base / "result.webp"))
    det = YuNetDetector()
    points = keypoints_from_face(det.detect(target)[0])
    proc = psutil.Process()
    with TemporaryDirectory() as folder, MediaPipeLandmarker() as lm:
        engine = ProfiledSwapper()
        engine.profile = Path(folder) / "first"
        start = perf_counter()
        info = engine.load(device)
        init = perf_counter() - start
        assert info["device"] == device, info
        ident = engine.extract_reference_identity(source, det, lm)
        crop = engine.align_target(target, points)
        start = perf_counter()
        output = engine.swap_aligned(crop, ident, identity_strength=1)
        cold = perf_counter() - start
        events = json.loads(Path(engine._generator.end_profiling()).read_text())
        kernels = [
            e
            for e in events
            if e.get("args", {}).get("provider") == info["execution_provider"]
            and "Memcpy" not in e["name"]
        ]
        assert kernels and np.abs(output.astype(float) - crop.crop_bgr).mean() > 5
        rss = proc.memory_info().rss
        times = []
        for _ in range(16):
            start = perf_counter()
            engine.swap_aligned(crop, ident, identity_strength=1)
            times.append(perf_counter() - start)
            rss = max(rss, proc.memory_info().rss)
        assert engine.active_device == device
        print(
            "RESULT",
            device,
            "nodes",
            len(kernels),
            "init_s",
            round(init, 3),
            "first_s",
            round(cold, 3),
            "mean_ms",
            round(np.mean(times) * 1000, 2),
            "p95_ms",
            round(np.percentile(times, 95) * 1000, 2),
            "fps",
            round(1 / np.mean(times), 2),
            "MiB",
            round(rss / 2**20),
            flush=True,
        )
        engine.unload()


if __name__ == "__main__":
    import sys

    run(sys.argv[1])
