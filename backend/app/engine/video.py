"""Streaming PyAV video decoder with bounded memory and exact timestamps."""

from __future__ import annotations

import math
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path

import av
import numpy as np


@dataclass(frozen=True)
class VideoInfo:
    width: int
    height: int
    fps: float
    duration: float
    estimated_frames: int
    has_audio: bool
    rotation: int = 0
    time_base: str = ""
    start_pts: int | None = None


@dataclass(frozen=True)
class DecodedFrame:
    index: int
    source_index: int
    timestamp: float
    bgr: np.ndarray
    pts: int | None = None
    time_base: str = ""


def probe_video(path: Path) -> VideoInfo:
    with av.open(str(path)) as container:
        if not container.streams.video:
            raise ValueError("No video stream found")
        stream = container.streams.video[0]
        duration = float(
            container.duration / av.time_base
            if container.duration
            else (stream.duration or 0) * (stream.time_base or 0)
        )
        fps = float(stream.average_rate or stream.guessed_rate or 24.0)
        if not math.isfinite(fps) or fps <= 0:
            fps = 24.0
        if not math.isfinite(duration) or duration <= 0:
            duration = 0.0
        est_frames = int(stream.frames or 0)
        if est_frames <= 0 and duration > 0:
            est_frames = max(1, int(round(duration * fps)))
        rotation = 0
        for first in healthy_frames(container, stream, None):
            rotation = int(first.rotation or stream.metadata.get("rotate", 0)) % 360
            break
        return VideoInfo(
            rotation=rotation,
            time_base=str(stream.time_base),
            start_pts=stream.start_time,
            width=int(stream.width),
            height=int(stream.height),
            fps=fps,
            duration=duration,
            estimated_frames=max(1, est_frames),
            has_audio=bool(container.streams.audio),
        )


def compute_sample_stride(source_fps: float, target_sample_fps: float | None) -> int:
    if target_sample_fps is None or target_sample_fps <= 0 or target_sample_fps >= source_fps:
        return 1
    return max(1, int(round(source_fps / target_sample_fps)))


def healthy_frames(container, stream, should_cancel, stats=None):
    for packet in container.demux(stream):
        if should_cancel and should_cancel():
            return
        try:
            for frame in packet.decode():
                if not frame.is_corrupt:
                    yield frame
                elif stats is not None:
                    stats["corrupt"] += 1
        except av.error.InvalidDataError:
            if stats is not None:
                stats["corrupt"] += 1


def iter_video_frames(
    path: Path,
    *,
    sample_fps: float | None = None,
    start: float = 0,
    end: float | None = None,
    stats: dict | None = None,
    max_frames: int | None = None,
    should_cancel: Callable[[], bool] | None = None,
) -> Iterator[DecodedFrame]:
    """Yield BGR frames one at a time without buffering the video in RAM."""
    with av.open(str(path)) as container:
        stream = container.streams.video[0]
        stream.thread_count = 2
        fps = float(stream.average_rate or stream.guessed_rate or 24.0)
        if not math.isfinite(fps) or fps <= 0:
            fps = 24.0
        convert = av.video.reformatter.VideoReformatter()
        start_offset = None
        interval = 1 / sample_fps if sample_fps else 0
        next_at = start
        sampled_index = 0
        last = -1
        for source_index, frame in enumerate(
            healthy_frames(container, stream, should_cancel, stats)
        ):
            if source_index >= 120000 or frame.width * frame.height > 33554432:
                raise ValueError("Decoded source exceeds local limits.")
            tb = frame.time_base or stream.time_base
            if start_offset is None:
                start_offset = (
                    float((stream.start_time or 0) * stream.time_base)
                    if stream.start_time is not None
                    else float((frame.pts or 0) * tb)
                )
            ts = (
                float(frame.pts * tb) - start_offset
                if frame.pts is not None
                else max(0, last + 1 / fps)
            )
            if ts < last:
                continue
            last = ts
            if end is not None and ts >= end - 1e-8:
                break
            if ts + 1e-8 < next_at:
                continue
            if interval:
                next_at = start + (math.floor((ts - start + 1e-8) / interval) + 1) * interval
            bgr = convert.reformat(frame, format="bgr24").to_ndarray()
            rotation = int(frame.rotation or stream.metadata.get("rotate", 0)) % 360
            if rotation in (90, 180, 270):
                bgr = np.ascontiguousarray(np.rot90(bgr, rotation // 90))
            yield DecodedFrame(sampled_index, source_index, ts, bgr, frame.pts, str(tb))
            sampled_index += 1
            if max_frames is not None and sampled_index >= max_frames:
                break
