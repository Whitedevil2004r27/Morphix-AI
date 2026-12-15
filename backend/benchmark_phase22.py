"""Reproducible Phase 2.2 CPU benchmark for YuNet detection, MediaPipe landmarks, and tracking."""

from __future__ import annotations

import json
import time
from pathlib import Path

import cv2
import numpy as np
import psutil
from PIL import Image

from app.engine.detector import MediaPipeLandmarker, YuNetDetector, validate_reference_portrait
from app.engine.tracker import FaceTracker
from app.engine.video import iter_video_frames


def main() -> None:
    pub = Path(__file__).resolve().parents[1] / "public"
    proc = psutil.Process()
    det = YuNetDetector()
    results: dict[str, object] = {"device": "cpu", "benchmarks": {}}

    with MediaPipeLandmarker() as lm:
        # 1. Reference portrait validation
        ref_runs = {}
        for name in ("original.webp", "result.webp"):
            with Image.open(pub / name) as im:
                bgr = cv2.cvtColor(np.array(im.convert("RGB")), cv2.COLOR_RGB2BGR)
            t0 = time.perf_counter()
            res = validate_reference_portrait(bgr, det, lm)
            dt_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            ref_runs[name] = {
                "elapsed_ms": dt_ms,
                "valid": res["valid"],
                "face_count": res["face_count"],
                "quality_score": res["quality"]["score"],
                "dense_landmark_count": res["quality"]["dense_landmark_count"],
                "pose": res["quality"]["pose"],
            }
        results["benchmarks"]["reference_validation"] = ref_runs

        # 2. Single-face video (original.mp4: 768x768, 24fps, 6s)
        video_runs = {}
        for sfps in (12.0, 24.0):
            trk = FaceTracker()
            peak = proc.memory_info().rss
            t0 = time.perf_counter()
            n = 0
            for f in iter_video_frames(pub / "original.mp4", sample_fps=sfps):
                faces = det.detect(f.bgr)
                trk.update(f.bgr, faces, frame_index=f.index, timestamp=f.timestamp)
                n += 1
                peak = max(peak, proc.memory_info().rss)
            tracks = trk.finalize(sample_interval_sec=1.0 / sfps)
            for t in tracks:
                if t["best_crop_bgr"] is not None:
                    lm.enrich_crop(t["best_crop_bgr"], t["best_crop_meta"])
            dt_ms = (time.perf_counter() - t0) * 1000.0
            video_runs[f"{int(sfps)}fps"] = {
                "frames": n,
                "elapsed_ms": round(dt_ms, 2),
                "fps": round(n / max(0.001, dt_ms / 1000.0), 2),
                "ms_per_frame": round(dt_ms / max(1, n), 2),
                "tracks": len(tracks),
                "hits": tracks[0]["appearance_count"] if tracks else 0,
                "avg_confidence": tracks[0]["confidence"] if tracks else 0.0,
                "peak_rss_mib": round(peak / 1048576.0, 1),
            }
        results["benchmarks"]["single_face_video"] = video_runs

        # 3. Synthetic 2-face + occlusion 48-frame workload (640x360)
        fa = np.array(Image.open(pub / "original.webp").convert("RGB").resize((200, 200)))
        fb = np.array(Image.open(pub / "result.webp").convert("RGB").resize((200, 200)))
        trk = FaceTracker()
        peak = proc.memory_info().rss
        t0 = time.perf_counter()
        for i in range(48):
            canvas = np.full((360, 640, 3), (18, 20, 28), dtype=np.uint8)
            ax = 40 + (i % 10) * 3
            canvas[80:280, ax : ax + 200] = fa
            if not (18 <= i <= 23):
                bx = 390 - (i % 10) * 3
                canvas[80:280, bx : bx + 200] = fb
            bgr = cv2.cvtColor(canvas, cv2.COLOR_RGB2BGR)
            faces = det.detect(bgr)
            trk.update(bgr, faces, frame_index=i, timestamp=i / 12.0)
            peak = max(peak, proc.memory_info().rss)
        tracks = trk.finalize(sample_interval_sec=1.0 / 12.0)
        dt_ms = (time.perf_counter() - t0) * 1000.0
        results["benchmarks"]["multi_face_occlusion_48f"] = {
            "frames": 48,
            "elapsed_ms": round(dt_ms, 2),
            "fps": round(48 / max(0.001, dt_ms / 1000.0), 2),
            "ms_per_frame": round(dt_ms / 48.0, 2),
            "tracks": len(tracks),
            "segments_per_track": [len(t["segments"]) for t in tracks],
            "flags_per_track": [t["quality_flags"] for t in tracks],
            "peak_rss_mib": round(peak / 1048576.0, 1),
        }

    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
