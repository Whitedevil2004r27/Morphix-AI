"""Reproducible Phase 2.3 GPU (DirectML) vs CPU benchmark across 480p, 720p, and 768x768 video."""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

import av
import cv2
import numpy as np
from PIL import Image

from app.engine.detector import MediaPipeLandmarker, YuNetDetector
from app.engine.device import capabilities, probe_onnx_gpu
from app.engine.renderer import TrackTargetHint, render_video_replacement
from app.engine.swapper import GhostFaceSwapper
from app.engine.tracker import FaceTracker
from app.engine.video import iter_video_frames


def _build_resized_clip(src_mp4: Path, dst_mp4: Path, width: int, height: int, max_frames: int = 48) -> None:
    with av.open(str(src_mp4)) as in_c, av.open(str(dst_mp4), "w", format="mp4") as out_c:
        in_v = in_c.streams.video[0]
        fps = in_v.average_rate or 24
        out_v = out_c.add_stream("libx264", rate=fps)
        out_v.width = width
        out_v.height = height
        out_v.pix_fmt = "yuv420p"
        out_v.options = {"crf": "18", "preset": "veryfast"}
        for idx, frame in enumerate(in_c.decode(in_v)):
            if idx >= max_frames:
                break
            bgr = frame.to_ndarray(format="bgr24")
            # Fit inside target box preserving portrait proportions on dark canvas
            scale = min(width / bgr.shape[1], height / bgr.shape[0])
            rw, rh = int(round(bgr.shape[1] * scale)), int(round(bgr.shape[0] * scale))
            resized = cv2.resize(bgr, (rw, rh), interpolation=cv2.INTER_AREA)
            canvas = np.zeros((height, width, 3), dtype=np.uint8)
            ox = (width - rw) // 2
            oy = (height - rh) // 2
            canvas[oy : oy + rh, ox : ox + rw] = resized
            vf = av.VideoFrame.from_ndarray(canvas, format="bgr24")
            for pkt in out_v.encode(vf):
                out_c.mux(pkt)
        for pkt in out_v.encode():
            out_c.mux(pkt)


def _track_clip(video_path: Path, det: YuNetDetector) -> TrackTargetHint:
    trk = FaceTracker()
    for f in iter_video_frames(video_path, sample_fps=12.0):
        trk.update(f.bgr, det.detect(f.bgr), frame_index=f.index, timestamp=f.timestamp)
    tracks = trk.finalize(sample_interval_sec=1.0 / 12.0)
    t0 = tracks[0]
    return TrackTargetHint(
        track_id=t0["track_id"],
        frames=[
            {
                "timestamp": fr.timestamp,
                "bbox": list(fr.bbox),
                "uncertain": fr.uncertain,
                "flags": fr.flags,
            }
            for fr in t0["frames"]
        ],
    )


def main() -> None:
    pub = Path(__file__).resolve().parents[1] / "public"
    storage_out = Path(os.getenv("LOCALAPPDATA", str(Path.home()))) / "MorphixAI" / "storage" / "outputs"
    storage_out.mkdir(parents=True, exist_ok=True)
    verified_mp4 = storage_out / "phase23-verified-preview.mp4"

    det = YuNetDetector()
    ref_bgr = cv2.imread(str(pub / "result.webp"))
    probe = probe_onnx_gpu()
    caps = capabilities("auto")
    settings = {
        "identity_strength": 0.90,
        "skin_tone_blending": 0.65,
        "motion_consistency": 0.90,
        "edge_blending": 0.75,
        "lighting_correction": True,
        "flicker_reduction": True,
    }

    report: dict[str, object] = {
        "hardware": {
            "cpu": caps["cpu"],
            "nvidia": caps["nvidia"],
            "onnxruntime_version": caps["onnxruntime_version"],
            "gpu_probe": probe,
        },
        "runs": {},
    }

    with tempfile.TemporaryDirectory() as tmp_str:
        tmp = Path(tmp_str)
        clip_480 = tmp / "clip_480p.mp4"
        clip_720 = tmp / "clip_720p.mp4"
        _build_resized_clip(pub / "original.mp4", clip_480, 640, 480, max_frames=48)
        _build_resized_clip(pub / "original.mp4", clip_720, 1280, 720, max_frames=48)

        hint_480 = _track_clip(clip_480, det)
        hint_720 = _track_clip(clip_720, det)
        hint_orig = _track_clip(pub / "original.mp4", det)

        devices = ["dml", "cpu"] if probe["dml_runtime_verified"] else ["cpu"]
        with MediaPipeLandmarker() as lm:
            for dev in devices:
                swapper = GhostFaceSwapper()
                load_info = swapper.load(dev)
                ident = swapper.extract_reference_identity(ref_bgr, det, lm)
                dev_runs: dict[str, object] = {
                    "load_ms": load_info["load_ms"],
                    "execution_provider": load_info["execution_provider"],
                    "reference_extract_ms": ident.extract_ms,
                }

                # 480p (2s, 48 frames) on both GPU & CPU
                st_480 = render_video_replacement(
                    video_path=clip_480,
                    output_path=tmp / f"out_480_{dev}.mp4",
                    identities={hint_480.track_id: ident},
                    track_hints={hint_480.track_id: hint_480},
                    swapper=swapper,
                    detector=det,
                    landmarker=lm,
                    settings=settings,
                    preserve_audio=False,
                )
                dev_runs["480p_48f"] = {
                    "frames": st_480.frames_processed,
                    "replaced": st_480.replaced_frames,
                    "skipped": st_480.skipped_frames,
                    "fps": round(st_480.frames_processed / max(0.001, st_480.timing_ms["total_ms"] / 1000.0), 2),
                    "timing_ms": st_480.timing_ms,
                    "peak_rss_mib": round(st_480.peak_rss_bytes / 1048576.0, 1),
                    "peak_gpu_used_mib": st_480.peak_gpu_used_mib,
                    "output_size_bytes": st_480.output_size_bytes,
                }

                # 720p (2s, 48 frames) and full 6s original.mp4 (768x768, 144 frames, with AAC audio!) on GPU
                if dev == devices[0]:
                    st_720 = render_video_replacement(
                        video_path=clip_720,
                        output_path=tmp / f"out_720_{dev}.mp4",
                        identities={hint_720.track_id: ident},
                        track_hints={hint_720.track_id: hint_720},
                        swapper=swapper,
                        detector=det,
                        landmarker=lm,
                        settings=settings,
                        preserve_audio=False,
                    )
                    dev_runs["720p_48f"] = {
                        "frames": st_720.frames_processed,
                        "replaced": st_720.replaced_frames,
                        "skipped": st_720.skipped_frames,
                        "fps": round(st_720.frames_processed / max(0.001, st_720.timing_ms["total_ms"] / 1000.0), 2),
                        "timing_ms": st_720.timing_ms,
                        "peak_rss_mib": round(st_720.peak_rss_bytes / 1048576.0, 1),
                        "peak_gpu_used_mib": st_720.peak_gpu_used_mib,
                        "output_size_bytes": st_720.output_size_bytes,
                    }

                    st_full = render_video_replacement(
                        video_path=pub / "original.mp4",
                        output_path=verified_mp4,
                        identities={hint_orig.track_id: ident},
                        track_hints={hint_orig.track_id: hint_orig},
                        swapper=swapper,
                        detector=det,
                        landmarker=lm,
                        settings=settings,
                        preserve_audio=True,
                    )
                    dev_runs["original_768_144f_audio"] = {
                        "output_path": str(verified_mp4),
                        "frames": st_full.frames_processed,
                        "replaced": st_full.replaced_frames,
                        "skipped": st_full.skipped_frames,
                        "audio_preserved": st_full.audio_preserved,
                        "fps": round(st_full.frames_processed / max(0.001, st_full.timing_ms["total_ms"] / 1000.0), 2),
                        "timing_ms": st_full.timing_ms,
                        "peak_rss_mib": round(st_full.peak_rss_bytes / 1048576.0, 1),
                        "peak_gpu_used_mib": st_full.peak_gpu_used_mib,
                        "output_size_bytes": st_full.output_size_bytes,
                    }
                swapper.unload()
                report["runs"][dev] = dev_runs

    # Verify the generated full video can be opened and save a frame comparison strip
    with av.open(str(pub / "original.mp4")) as c1, av.open(str(verified_mp4)) as c2:
        orig_frames = [f.to_ndarray(format="bgr24") for f in c1.decode(c1.streams.video[0])]
        gen_frames = [f.to_ndarray(format="bgr24") for f in c2.decode(c2.streams.video[0])]
        strips = []
        for idx in (12, 60, 110):
            if idx < len(orig_frames) and idx < len(gen_frames):
                strips.append(
                    np.hstack(
                        [
                            cv2.resize(orig_frames[idx], (384, 384)),
                            cv2.resize(gen_frames[idx], (384, 384)),
                        ]
                    )
                )
        cmp_img = storage_out / "phase23-comparison-strip.jpg"
        Image.fromarray(cv2.cvtColor(np.vstack(strips), cv2.COLOR_BGR2RGB)).save(
            cmp_img, quality=92
        )
        report["comparison_strip"] = str(cmp_img)

    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
