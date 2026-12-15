"""Streaming bounded-memory video face replacement, compositing, disclosure, and MP4 rendering."""

from __future__ import annotations

import math
import time
from collections.abc import Callable
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path

import av
import cv2
import numpy as np
import psutil

from .blender import FaceBlender, TemporalStabilizer
from .detector import DetectedFace, MediaPipeLandmarker, YuNetDetector
from .device import nvidia_telemetry
from .quality import Quality
from .swapper import GhostFaceSwapper, ReferenceIdentity, keypoints_from_face
from .tracker import _bbox_iou, _cosine_distance, _frame_histogram
from .video import iter_video_frames, probe_video


class CancelledError(RuntimeError):
    """Raised when cooperative cancellation is requested mid-render."""


@dataclass
class TrackTargetHint:
    track_id: str
    frames: list[dict]  # sorted by timestamp: {timestamp, bbox, uncertain, flags}
    appearance: np.ndarray | None = None
    max_delta: float = 0.12


@dataclass
class RenderStats:
    frames_total: int
    frames_processed: int
    replaced_frames: int
    skipped_frames: int
    uncertain_frames: int
    scene_cuts: int
    audio_preserved: bool
    audio_note: str | None
    output_width: int
    output_height: int
    output_duration: float
    output_size_bytes: int
    device: str
    execution_provider: str
    fallback_reason: str | None
    timing_ms: dict[str, float]
    peak_rss_bytes: int
    peak_gpu_used_mib: int | None
    restoration_rejected: int = 0


def _draw_disclosure_badge(frame_bgr: np.ndarray) -> None:
    """Burn a clear, non-intrusive AI-generated content disclosure watermark into the corner."""
    h, w = frame_bgr.shape[:2]
    label = "AI-Generated Preview | Morphix AI"
    font = cv2.FONT_HERSHEY_SIMPLEX
    scale = max(0.38, min(0.65, w / 1400.0))
    thickness = 1 if scale < 0.55 else 2
    (tw, th), baseline = cv2.getTextSize(label, font, scale, thickness)
    pad_x = max(8, int(round(10 * scale / 0.45)))
    pad_y = max(5, int(round(6 * scale / 0.45)))
    margin = max(10, int(round(min(w, h) * 0.02)))
    x2 = w - margin
    y2 = h - margin
    x1 = max(0, x2 - tw - pad_x * 2)
    y1 = max(0, y2 - th - baseline - pad_y * 2)
    if x2 <= x1 or y2 <= y1:
        return
    roi = frame_bgr[y1:y2, x1:x2]
    overlay = np.full_like(roi, (14, 12, 22))
    cv2.addWeighted(overlay, 0.68, roi, 0.32, 0.0, roi)
    cv2.rectangle(frame_bgr, (x1, y1), (x2, y2), (210, 170, 255), 1, cv2.LINE_AA)
    cv2.putText(
        frame_bgr,
        label,
        (x1 + pad_x, y2 - pad_y - baseline // 2),
        font,
        scale,
        (242, 240, 252),
        thickness,
        cv2.LINE_AA,
    )


def _nearest_track_hint(
    frames: list[dict], timestamp: float, max_delta: float = 0.45
) -> dict | None:
    if not frames:
        return None
    lo, hi = 0, len(frames) - 1
    while lo < hi:
        mid = (lo + hi) >> 1
        if frames[mid]["timestamp"] < timestamp:
            lo = mid + 1
        else:
            hi = mid
    best = frames[lo]
    if lo > 0:
        prev = frames[lo - 1]
        if abs(prev["timestamp"] - timestamp) < abs(best["timestamp"] - timestamp):
            best = prev
    if abs(best["timestamp"] - timestamp) <= max_delta:
        return best
    return None


def _match_detections_to_targets(
    detections: list[DetectedFace],
    targets: dict[str, TrackTargetHint],
    timestamp: float,
    img_w: int,
    img_h: int,
    last_track_boxes: dict[str, tuple[float, float, float, float]],
    last_track_apps: dict[str, np.ndarray],
) -> tuple[list[tuple[str, DetectedFace, bool]], int]:
    """Match live frame detections ONLY to explicitly assigned track IDs.

    Returns ([(track_id, face, is_uncertain)], uncertain_skipped_count).
    Never maps an unassigned person onto an assigned track.
    """
    diag = max(1.0, math.hypot(img_w, img_h))
    matched: list[tuple[str, DetectedFace, bool]] = []
    used_det_indices: set[int] = set()
    uncertain_count = 0

    for tid, hint in targets.items():
        ref_frame = _nearest_track_hint(hint.frames, timestamp, hint.max_delta)
        if ref_frame is None:
            continue
        if ref_frame.get("uncertain"):
            # Conservative policy: skip frames explicitly flagged uncertain in tracking
            uncertain_count += 1
            continue
        ref_bbox = tuple(float(v) for v in ref_frame["bbox"])
        prev_bbox = last_track_boxes.get(tid, ref_bbox)
        prev_app = last_track_apps.get(tid)

        best_di = -1
        best_score = 1e9
        second_score = 1e9
        for di, det in enumerate(detections):
            if di in used_det_indices:
                continue
            iou_ref = _bbox_iou(ref_bbox, det.bbox)
            iou_prev = _bbox_iou(prev_bbox, det.bbox)
            iou = max(iou_ref, iou_prev)
            rcx = ref_bbox[0] + ref_bbox[2] * 0.5
            rcy = ref_bbox[1] + ref_bbox[3] * 0.5
            dcx = det.bbox[0] + det.bbox[2] * 0.5
            dcy = det.bbox[1] + det.bbox[3] * 0.5
            rel_dist = math.hypot(dcx - rcx, dcy - rcy) / max(
                28.0, math.hypot(ref_bbox[2], ref_bbox[3])
            )
            norm_dist = math.hypot(dcx - rcx, dcy - rcy) / diag
            if iou_ref < 0.30 or rel_dist > 0.38:
                continue
            app_dist = (
                _cosine_distance(prev_app, det.appearance) if prev_app is not None else 0.2
            )
            score = (
                0.50 * (1.0 - iou)
                + 0.30 * min(1.0, rel_dist)
                + 0.15 * app_dist
                + 0.05 * norm_dist
            )
            if score < best_score:
                second_score = best_score
                best_score = score
                best_di = di
            elif score < second_score:
                second_score = score

        if best_di >= 0 and best_score <= 0.58:
            # Ambiguous overlap guard between two closely competing faces
            if second_score - best_score < 0.07 and len(detections) > 1:
                uncertain_count += 1
                continue
            det = detections[best_di]
            if (
                (
                    prev_app is not None
                    and det.appearance is not None
                    and _cosine_distance(prev_app, det.appearance) > 0.42
                )
                or det.confidence < 0.70
                or any(
                    j != best_di and _bbox_iou(det.bbox, other.bbox) > 0.12
                    for j, other in enumerate(detections)
                )
            ):
                uncertain_count += 1
                continue
            used_det_indices.add(best_di)
            last_track_boxes[tid] = det.bbox
            if det.appearance is not None:
                if tid not in last_track_apps:
                    last_track_apps[tid] = det.appearance.copy()
                else:
                    blended = 0.80 * last_track_apps[tid] + 0.20 * det.appearance
                    n = float(np.linalg.norm(blended))
                    last_track_apps[tid] = blended / n if n > 1e-6 else blended
            matched.append((tid, det, False))

    return matched, uncertain_count


def _mux_audio_stream(
    in_container: av.container.InputContainer,
    out_container: av.container.OutputContainer,
    out_audio: av.audio.stream.AudioStream,
    sample_rate: int,
    layout: str,
    start_sec: float,
    end_sec: float | None,
    should_cancel=None,
) -> tuple[bool, str | None]:
    """Decode and re-encode original audio stream trimmed to [start_sec, end_sec] as AAC."""
    if not in_container.streams.audio:
        return False, "Source video has no audio stream."
    in_audio = in_container.streams.audio[0]
    try:
        resampler = av.AudioResampler(format="fltp", layout=layout, rate=sample_rate)
        video = in_container.streams.video[0]
        origin = float((video.start_time or 0) * video.time_base)
        written_samples = 0
        last_end = 0
        start = round((origin + start_sec) * sample_rate)
        stop = round((origin + end_sec) * sample_rate) if end_sec is not None else None

        def write(frame):
            nonlocal last_end, written_samples
            pos = (
                round(frame.pts * frame.time_base * sample_rate)
                if frame.pts is not None
                else last_end
            )
            last_end = pos + frame.samples
            left = max(start, pos)
            right = min(stop, last_end) if stop is not None else last_end
            if right <= left:
                return
            samples = frame.to_ndarray()[:, left - pos : right - pos].copy(order="C")
            clipped = av.AudioFrame.from_ndarray(samples, format="fltp", layout=layout)
            clipped.sample_rate = sample_rate
            clipped.time_base = Fraction(1, sample_rate)
            clipped.pts = left - start
            written_samples += clipped.samples
            out_container.mux(out_audio.encode(clipped))

        for aframe in in_container.decode(in_audio):
            if should_cancel and should_cancel():
                raise CancelledError("Cancelled during audio encoding")
            for frame in resampler.resample(aframe):
                write(frame)
            if stop is not None and last_end >= stop:
                break
        for frame in resampler.resample(None):
            write(frame)
        for pkt in out_audio.encode():
            out_container.mux(pkt)
        return (
            written_samples > 0,
            None if written_samples > 0 else "No audio samples inside trim range.",
        )
    except CancelledError:
        raise
    except Exception as exc:
        return False, f"Audio preservation failed ({type(exc).__name__}): {str(exc)[:120]}"


def render_video_replacement(
    *,
    video_path: Path,
    output_path: Path,
    identities: dict[str, ReferenceIdentity],
    track_hints: dict[str, TrackTargetHint],
    swapper: GhostFaceSwapper,
    detector: YuNetDetector,
    landmarker: MediaPipeLandmarker | None,
    settings: dict,
    start_sec: float = 0.0,
    end_sec: float | None = None,
    preserve_audio: bool = True,
    should_cancel: Callable[[], bool] | None = None,
    on_progress: Callable[[str, int, int, str], None] | None = None,
) -> RenderStats:
    """Stream-decode original video, replace only assigned face tracks, and encode valid MP4."""
    info = probe_video(video_path)
    trim_start = max(0.0, float(start_sec or 0.0))
    trim_end = min(info.duration, float(end_sec)) if end_sec is not None else info.duration
    if trim_end <= trim_start:
        raise ValueError("Empty trim interval")

    est_duration = max(0.1, trim_end - trim_start)
    est_frames = max(1, int(round(est_duration * info.fps)))
    out_w = info.width - (info.width % 2)
    out_h = info.height - (info.height % 2)
    if info.rotation in (90, 270):
        out_w, out_h = out_h, out_w
    if out_w < 16 or out_h < 16:
        raise ValueError("Video dimensions are too small for H.264 encoding.")

    identity_strength = float(settings.get("identity_strength", 0.85))
    skin_tone_blending = float(settings.get("skin_tone_blending", 0.70))
    motion_consistency = float(settings.get("motion_consistency", 0.90))
    edge_blending = float(settings.get("edge_blending", 0.75))
    lighting_correction = bool(settings.get("lighting_correction", True))
    flicker_reduction = bool(settings.get("flicker_reduction", True))

    if identity_strength <= 0:
        raise ValueError("Increase identity strength above zero before generation.")
    quality = Quality.from_settings(settings)
    counters = {"restoration_rejected": 0}
    blender = FaceBlender()
    stabilizer = TemporalStabilizer(max_gap_frames=2)
    proc = psutil.Process()
    peak_rss = proc.memory_info().rss
    peak_gpu_mib: int | None = None

    timings = {
        "decode_ms": 0.0,
        "track_ms": 0.0,
        "mask_ms": 0.0,
        "landmarks_ms": 0.0,
        "temporal_ms": 0.0,
        "restoration_ms": 0.0,
        "occlusion_ms": 0.0,
        "audio_ms": 0.0,
        "telemetry_ms": 0.0,
        "detect_ms": 0.0,
        "align_ms": 0.0,
        "swap_ms": 0.0,
        "blend_ms": 0.0,
        "encode_ms": 0.0,
    }

    frames_processed = 0
    replaced_frames = 0
    skipped_frames = 0
    uncertain_frames = 0
    scene_cuts = 0
    prev_hist = prev_small = None
    last_track_boxes: dict[str, tuple[float, float, float, float]] = {}
    last_track_apps: dict[str, np.ndarray] = {}
    audio_preserved = False
    audio_note: str | None = None

    tmp_output = output_path.with_suffix(".part.mp4")
    tmp_output.unlink(missing_ok=True)
    t_total_start = time.perf_counter()

    try:
        with (
            av.open(str(video_path)) as in_c,
            av.open(
                str(tmp_output),
                mode="w",
                format="mp4",
                options={"movflags": "+faststart"},
            ) as out_c,
        ):
            out_c.metadata["comment"] = "AI-generated content (Morphix AI)"
            in_vid = in_c.streams.video[0]
            in_vid.thread_count = 2
            fps_frac = Fraction(info.fps).limit_denominator(1001)
            codec_name = "libx264" if "libx264" in av.codecs_available else "mpeg4"
            out_vid = out_c.add_stream(codec_name, rate=fps_frac)
            out_vid.width = out_w
            out_vid.height = out_h
            out_vid.pix_fmt = "yuv420p"
            if codec_name == "libx264":
                out_vid.options = {"crf": "20", "preset": "veryfast"}

            # Register audio stream BEFORE first mux call so MP4 header includes audio track
            has_source_audio = bool(in_c.streams.audio)
            out_audio = None
            audio_rate = 44100
            audio_layout = "stereo"
            if not preserve_audio:
                audio_note = "Audio disabled by export configuration."
            elif not has_source_audio:
                audio_note = "Source video contains no audio stream."
            else:
                try:
                    in_a = in_c.streams.audio[0]
                    audio_rate = int(in_a.rate or 44100)
                    audio_layout = in_a.layout.name if in_a.layout else "stereo"
                    out_audio = out_c.add_stream("aac", rate=audio_rate)
                    out_audio.layout = audio_layout
                    out_audio.bit_rate = 128000
                except Exception as exc:
                    out_audio = None
                    audio_note = f"Audio encoder unavailable ({type(exc).__name__})."

            out_vid.time_base = Fraction(1, 90000)
            out_vid.codec_context.time_base = out_vid.time_base
            last_pts = -1

            if on_progress:
                on_progress("decoding", 0, est_frames, "Decoding video stream")

            last_telemetry = -math.inf
            t_dec0 = time.perf_counter()
            for decoded in iter_video_frames(
                video_path, start=trim_start, end=trim_end, should_cancel=should_cancel
            ):
                timings["decode_ms"] += (time.perf_counter() - t_dec0) * 1000.0
                ts = decoded.timestamp
                bgr = decoded.bgr
                if bgr.shape[1] != out_w or bgr.shape[0] != out_h:
                    bgr = bgr[:out_h, :out_w]

                # Scene-cut check resets temporal smoothing cleanly
                t_track = time.perf_counter()
                hist = _frame_histogram(bgr)
                small = cv2.resize(bgr, (32, 24), interpolation=cv2.INTER_AREA)
                if prev_hist is not None and (
                    0.5 * float(np.abs(hist - prev_hist).sum()) >= 0.55
                    or np.mean(cv2.absdiff(small, prev_small)) > 44
                ):
                    scene_cuts += 1
                    stabilizer.reset()
                    last_track_boxes.clear()
                    last_track_apps.clear()
                prev_hist, prev_small = hist, small

                # 1. Detect faces in current frame
                t0 = time.perf_counter()
                timings["track_ms"] += (t0 - t_track) * 1000
                detections = detector.detect(bgr)
                timings["detect_ms"] += (time.perf_counter() - t0) * 1000.0

                t_track = time.perf_counter()
                matched, unc_delta = _match_detections_to_targets(
                    detections,
                    track_hints,
                    ts,
                    out_w,
                    out_h,
                    last_track_boxes,
                    last_track_apps,
                )
                uncertain_frames += int(unc_delta > 0)
                if unc_delta:
                    stabilizer.reset()
                    last_track_apps.clear()
                    last_track_boxes.clear()
                active = {m[0] for m in matched}
                for tid in track_hints.keys() - active:
                    stabilizer.reset(tid)
                    last_track_apps.pop(tid, None)
                    last_track_boxes.pop(tid, None)
                timings["track_ms"] += (time.perf_counter() - t_track) * 1000

                frame_replaced = False
                working = bgr
                for tid, face, _unc in matched:
                    identity = identities.get(tid)
                    if identity is None:
                        continue
                    t_a0 = time.perf_counter()
                    raw_kps = keypoints_from_face(face)
                    t_smooth = time.perf_counter()
                    smooth_kps = stabilizer.smooth_keypoints(
                        tid,
                        raw_kps,
                        frame_index=frames_processed,
                        confidence=face.confidence,
                        motion_consistency=motion_consistency,
                    )
                    t_align = time.perf_counter()
                    timings["temporal_ms"] += (t_align - t_smooth) * 1000
                    aligned = swapper.align_target(bgr, smooth_kps)
                    timings["align_ms"] += (
                        time.perf_counter() - t_align + t_smooth - t_a0
                    ) * 1000
                    t_mesh = time.perf_counter()
                    oval_pts = grouped = None
                    if aligned is not None and landmarker is not None:
                        grouped, _, _ = landmarker.enrich_face(bgr, face)
                        if (
                            grouped
                            and "face_oval" in grouped
                            and len(grouped["face_oval"]) >= 12
                        ):
                            oval_pts = np.array(
                                [
                                    [pt[0] * out_w, pt[1] * out_h]
                                    for pt in grouped["face_oval"]
                                ],
                                dtype=np.float32,
                            )
                    timings["landmarks_ms"] += (time.perf_counter() - t_mesh) * 1000.0

                    if aligned is None or (
                        landmarker is not None
                        and (
                            oval_pts is None
                            or (
                                face.pose
                                and (
                                    abs(face.pose["yaw"]) > 60
                                    or abs(face.pose.get("pitch", 0)) > 45
                                )
                            )
                        )
                    ):
                        stabilizer.reset(tid)
                        if not unc_delta:
                            uncertain_frames += 1
                            unc_delta = 1
                        continue

                    t_s0 = time.perf_counter()
                    swapped_256 = swapper.swap_aligned(
                        aligned, identity, identity_strength=identity_strength
                    )
                    timings["swap_ms"] += (time.perf_counter() - t_s0) * 1000.0

                    nested = ("mask_ms", "occlusion_ms", "restoration_ms", "temporal_ms")
                    mask_before = sum(timings[k] for k in nested)
                    t_b0 = time.perf_counter()
                    previous = working
                    working = blender.composite(
                        working,
                        swapped_256,
                        aligned,
                        edge_blending=edge_blending,
                        skin_tone_blending=skin_tone_blending,
                        lighting_correction=lighting_correction,
                        flicker_reduction=flicker_reduction,
                        oval_points_full=oval_pts,
                        exclude_boxes=tuple(f.bbox for f in detections if f is not face),
                        landmarks=grouped,
                        expressions=landmarker.expressions if landmarker else {},
                        expression_preservation=float(
                            settings.get("expression_preservation", 0.95)
                        ),
                        detail=float(settings.get("facial_detail_enhancement", 0.55)),
                        timings=timings,
                        quality=quality,
                        counters=counters,
                        score=lambda crop, ref=identity: swapper.reference_similarity(
                            crop, ref
                        ),
                        stabilizer=stabilizer,
                        track_id=tid,
                        frame_index=frames_processed,
                    )
                    timings["blend_ms"] += (time.perf_counter() - t_b0) * 1000.0 - (
                        sum(timings[k] for k in nested) - mask_before
                    )
                    if working is previous:
                        stabilizer.reset(tid)
                        if not unc_delta:
                            uncertain_frames += 1
                            unc_delta = 1
                        continue
                    frame_replaced = True

                if frame_replaced:
                    replaced_frames += 1
                else:
                    skipped_frames += 1

                # Visible mandatory AI-generated content disclosure
                if working is bgr:
                    working = bgr.copy()
                _draw_disclosure_badge(working)

                # Encode frame with exact VFR-safe monotonic timestamp
                t_e0 = time.perf_counter()
                out_vf = av.VideoFrame.from_ndarray(working, format="bgr24")
                rel_ts = max(0.0, ts - trim_start)
                pts = int(round(rel_ts * 90000.0))
                if pts <= last_pts:
                    pts = last_pts + max(1, int(round(90000.0 / max(1.0, info.fps))))
                last_pts = pts
                out_vf.pts = pts
                out_vf.time_base = out_vid.time_base
                for pkt in out_vid.encode(out_vf):
                    out_c.mux(pkt)
                timings["encode_ms"] += (time.perf_counter() - t_e0) * 1000.0

                frames_processed += 1
                rss = proc.memory_info().rss
                if rss > peak_rss:
                    peak_rss = rss
                if frames_processed % 120 == 0:
                    import shutil

                    if shutil.disk_usage(output_path.parent).free < 128 * 1024**2:
                        raise ValueError("Insufficient free space to finish generation.")
                if (
                    swapper.active_device != "cpu"
                    and time.perf_counter() - last_telemetry >= 10
                ):
                    last_telemetry = time.perf_counter()
                    g_info = nvidia_telemetry()
                    timings["telemetry_ms"] += (time.perf_counter() - last_telemetry) * 1000
                    if g_info:
                        used_mib = g_info[0].get("used_mib")
                        if used_mib is not None and (
                            peak_gpu_mib is None or used_mib > peak_gpu_mib
                        ):
                            peak_gpu_mib = used_mib

                if on_progress and (frames_processed == 1 or frames_processed % 4 == 0):
                    stage = "replacing_faces" if frame_replaced else "blending"
                    on_progress(
                        stage,
                        frames_processed,
                        max(est_frames, frames_processed),
                        f"Processed {frames_processed} of ~{max(est_frames, frames_processed)} frames - {skipped_frames} skipped",
                    )
                t_dec0 = time.perf_counter()

            if should_cancel and should_cancel():
                raise CancelledError("Cancelled during video processing")
            # Flush video encoder
            if on_progress:
                on_progress(
                    "rendering",
                    frames_processed,
                    max(1, frames_processed),
                    "Finalizing video and preserving audio",
                )
            t_flush = time.perf_counter()
            for pkt in out_vid.encode():
                out_c.mux(pkt)
            timings["encode_ms"] += (time.perf_counter() - t_flush) * 1000

            # Preserve original audio stream cleanly in a fresh input handle so seek starts at 0
            if out_audio is not None:
                t_audio = time.perf_counter()
                with av.open(str(video_path)) as audio_in:
                    audio_preserved, audio_note = _mux_audio_stream(
                        audio_in,
                        out_c,
                        out_audio,
                        audio_rate,
                        audio_layout,
                        trim_start,
                        trim_end,
                        should_cancel,
                    )
                timings["audio_ms"] += (time.perf_counter() - t_audio) * 1000

        if should_cancel and should_cancel():
            raise CancelledError("Cancelled before finalizing output")

        if not replaced_frames:
            raise ValueError(
                "No confident matching face in the selected trim. Review the track and trim."
            )
        if preserve_audio and has_source_audio and not audio_preserved:
            raise ValueError(audio_note or "Audio preservation failed.")
        # Validate rendered output before promoting it
        if on_progress:
            on_progress(
                "validating_output",
                frames_processed,
                max(1, frames_processed),
                "Validating generated MP4 playback",
            )
        out_info = probe_video(tmp_output)
        with av.open(str(tmp_output)) as check_c:
            check_frame = next(check_c.decode(check_c.streams.video[0]), None)
            if check_frame is None:
                raise RuntimeError("Generated video has no decodable frames")
            has_out_audio = bool(check_c.streams.audio)
            if preserve_audio and has_source_audio and not has_out_audio:
                raise ValueError("Encoded audio is missing")
        if audio_preserved:
            with av.open(str(tmp_output)) as check_audio:
                if next(check_audio.decode(audio=0), None) is None:
                    raise ValueError("Encoded audio cannot be decoded")
        if should_cancel and should_cancel():
            raise CancelledError("Cancelled during validation")

        tmp_output.replace(output_path)
        size_bytes = output_path.stat().st_size
        timings["total_ms"] = round((time.perf_counter() - t_total_start) * 1000.0, 2)
        for k in list(timings):
            timings[k] = round(timings[k], 2)

        return RenderStats(
            frames_total=max(1, frames_processed),
            frames_processed=frames_processed,
            replaced_frames=replaced_frames,
            skipped_frames=skipped_frames,
            uncertain_frames=uncertain_frames,
            scene_cuts=scene_cuts,
            audio_preserved=audio_preserved,
            audio_note=audio_note,
            output_width=out_info.width,
            output_height=out_info.height,
            output_duration=round(out_info.duration, 4),
            output_size_bytes=size_bytes,
            device=swapper.active_device,
            execution_provider=swapper.active_provider,
            fallback_reason=swapper.fallback_reason,
            timing_ms=timings,
            peak_rss_bytes=peak_rss,
            peak_gpu_used_mib=peak_gpu_mib,
            **counters,
        )
    except BaseException:
        tmp_output.unlink(missing_ok=True)
        raise
