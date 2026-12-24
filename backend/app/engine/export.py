"""Streaming MP4 delivery from a completed, disclosed Morphix master."""

import hashlib
import shutil
import time
from fractions import Fraction
from functools import lru_cache

import av
import cv2
import numpy as np
import psutil

from .renderer import CancelledError, _draw_disclosure_badge

ENCODERS = {"Standard": (24, "veryfast"), "High": (20, "veryfast"), "Maximum": (16, "medium")}
COMMENT = "AI-generated content (Morphix AI)"


def digest(path, cancel=lambda: False):
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(1024**2):
            if cancel():
                raise CancelledError()
            h.update(chunk)
    return h.hexdigest()


@lru_cache(maxsize=64)
def _cached_digest(path, mtime_ns, size, inode):
    return digest(path)


def verified_digest(path):
    """Stat-keyed SHA-256 cache to avoid re-hashing unchanged MP4s on every Range request."""
    st = path.stat()
    return _cached_digest(path, st.st_mtime_ns, st.st_size, st.st_ino)


def dimensions(w, h, resolution):
    if resolution == "Original":
        return w, h
    short = int(resolution[:-1])
    factor = short / min(w, h)
    return tuple(max(2, 2 * round(v * factor / 2)) for v in (w, h))


def check_space(folder, required=0):
    if shutil.disk_usage(folder).free < required + 128 * 1024**2:
        raise ValueError("Insufficient storage. Free disk space and retry.")


def description(src, options):
    with av.open(str(src)) as c:
        if len(c.streams.video) != 1 or c.metadata.get("comment") != COMMENT:
            raise ValueError("Missing video or AI disclosure.")
        v = c.streams.video[0]
        if v.codec_context.name != "h264" or not v.duration or not v.frames:
            raise ValueError("A complete H.264 master is required.")
        w, h = dimensions(v.width, v.height, options["resolution"])
        if min(w, h) < 64 or max(w, h) > 2560 or w * h > 2560 * 1080:
            raise ValueError("Output exceeds verified dimensions. Choose a smaller size.")
        audio = bool(c.streams.audio and options["preserve_audio"])
        if audio and c.streams.audio[0].codec_context.name != "aac":
            raise ValueError("Expected AAC audio.")
        return dict(
            width=w,
            height=h,
            frames=v.frames,
            duration=float(v.duration * v.time_base),
            audio=audio,
            source_size=[v.width, v.height],
            passthrough=options["resolution"] == "Original"
            and options["quality"] == "High"
            and audio == bool(c.streams.audio),
        )


def badge_template(meta):
    w, h = meta["source_size"]
    canvas = np.zeros((h, w, 3), np.uint8)
    _draw_disclosure_badge(canvas)
    gray = cv2.cvtColor(canvas, cv2.COLOR_BGR2GRAY)
    scaled = cv2.resize(gray, (meta["width"], meta["height"]), interpolation=cv2.INTER_AREA)
    x, y, w, h = cv2.boundingRect(scaled)
    if w < 36 or h < 5:
        raise ValueError("Output is too small for a legible AI label.")
    return (x, y, w, h), scaled[y : y + h, x : x + w]


def check_badge(f, template):
    (x, y, w, h), badge = template
    plane = f.planes[0]
    roi = np.ndarray((f.height, plane.line_size), np.uint8, buffer=plane)[y : y + h, x : x + w]
    score = cv2.matchTemplate(roi, badge, cv2.TM_CCOEFF_NORMED)[0, 0]
    if not score >= 0.32:
        raise ValueError("Visible AI disclosure check failed.")


def validate(src, path, meta, cancel=lambda: False):
    """Decode all output frames and compare timing to the master, without frame lists."""
    if not path.is_file() or path.stat().st_size <= 0:
        raise ValueError("Missing export.")
    template = badge_template(meta)
    with av.open(str(src)) as original, av.open(str(path)) as c:
        if (
            "mp4" not in c.format.name
            or c.metadata.get("comment") != COMMENT
            or len(c.streams.video) != 1
            or len(c.streams.audio) != int(meta["audio"])
        ):
            raise ValueError("Invalid MP4 streams or AI disclosure.")
        v = c.streams.video[0]
        v.thread_count = 2
        if v.codec_context.name != "h264" or (v.width, v.height) != (
            meta["width"],
            meta["height"],
        ):
            raise ValueError("Video configuration mismatch.")
        if not v.duration or abs(float(v.duration * v.time_base) - meta["duration"]) > 0.002:
            raise ValueError("Video duration changed.")
        previous = -float("inf")
        count = 0
        error = 0.0
        original.streams.video[0].thread_count = 2
        for ref, f in zip(original.decode(video=0), c.decode(video=0), strict=True):
            if cancel():
                raise CancelledError()
            if (
                ref.is_corrupt
                or f.is_corrupt
                or f.pts is None
                or f.time <= previous
                or f.rotation
            ):
                raise ValueError("Invalid frame, orientation or timestamp.")
            error = max(error, abs(ref.time - f.time))
            previous = f.time
            count += 1
            check_badge(f, template)
        if count != meta["frames"] or not count or error > 1 / 90000:
            raise ValueError("Frame count or timestamps changed.")
    audio_samples = 0
    if meta["audio"]:
        with av.open(str(src)) as a, av.open(str(path)) as b:
            ai, ao = a.streams.audio[0], b.streams.audio[0]
            if (
                ao.codec_context.name != "aac"
                or ai.rate != ao.rate
                or ai.layout.name != ao.layout.name
            ):
                raise ValueError("Audio configuration mismatch.")
            # AAC packet copy must preserve timestamps and compressed payload.
            for p, q in zip(a.demux(ai), b.demux(ao), strict=True):
                if cancel():
                    raise CancelledError()
                if (
                    p.pts != q.pts
                    or p.time_base != q.time_base
                    or bytes(p) != bytes(q)
                    or q.is_corrupt
                ):
                    raise ValueError("Audio packet mismatch.")
                for frame in q.decode():
                    if frame.is_corrupt:
                        raise ValueError("Corrupt audio.")
                    audio_samples += frame.samples
            if not audio_samples:
                raise ValueError("Missing audio samples.")
    return dict(
        max_pts_error=error,
        audio_samples=audio_samples,
        size_bytes=path.stat().st_size,
        sha256=digest(path, cancel),
    )


def encode(src, tmp, options, meta, emit, cancel):
    """Copy matching masters or encode H.264 while remuxing AAC with original PTS."""
    started = time.perf_counter()
    proc = psutil.Process()
    peak = proc.memory_info().rss
    count = 0
    check_space(tmp.parent, src.stat().st_size)
    emit("initializing", 0)
    if meta["passthrough"]:
        emit("copying", 0)
        with src.open("rb") as source, tmp.open("xb") as target:
            while chunk := source.read(1024**2):
                if cancel():
                    raise CancelledError()
                target.write(chunk)
        count = meta["frames"]
    else:
        crf, preset = ENCODERS[options["quality"]]
        with (
            av.open(str(src)) as a,
            av.open(str(tmp), "w", format="mp4", options={"movflags": "+faststart"}) as b,
        ):
            b.metadata["comment"] = COMMENT
            vin = a.streams.video[0]
            vin.thread_count = 2
            v = b.add_stream("libx264", rate=vin.average_rate or Fraction(24))
            v.width, v.height = meta["width"], meta["height"]
            v.pix_fmt = "yuv420p"
            v.codec_context.thread_count = 4
            v.time_base = v.codec_context.time_base = vin.time_base
            v.options = {"crf": str(crf), "preset": preset}
            audio = b.add_stream_from_template(a.streams.audio[0]) if meta["audio"] else None
            emit("decoding", 0)
            first_audio = True
            for pkt in a.demux():
                if cancel():
                    raise CancelledError()
                if pkt.is_corrupt:
                    raise ValueError("Damaged master packet.")
                if pkt.stream.type == "audio" and audio is not None and pkt.dts is not None:
                    if first_audio:
                        emit("audio_processing", count)
                        first_audio = False
                    pkt.stream = audio
                    b.mux(pkt)
                elif pkt.stream.type == "video":
                    for f in pkt.decode():
                        if f.is_corrupt or f.pts is None:
                            raise ValueError("Damaged master frame.")
                        if count % 60 == 0:
                            check_space(tmp.parent)
                            peak = max(peak, proc.memory_info().rss)
                        frame = f.reformat(
                            width=v.width,
                            height=v.height,
                            format="yuv420p",
                            interpolation="LANCZOS",
                        )
                        frame.pts = f.pts
                        frame.time_base = f.time_base
                        frame.pict_type = 0
                        b.mux(v.encode(frame))
                        count += 1
                        if count == 1 or count % 12 == 0:
                            emit("encoding", count)
            # libx264 otherwise derives the tail duration from the average rate.
            # The MP4 muxer uses the last packet duration even with reordered B frames.
            tail = v.encode()
            if count and tail:
                last_duration = (vin.start_time or 0) + vin.duration - f.pts
                if last_duration > 0:
                    tail[-1].duration = last_duration
            b.mux(tail)
            emit("finalizing", count)
    if cancel():
        raise CancelledError()
    if count != meta["frames"]:
        raise ValueError("Incomplete video.")
    encoded = time.perf_counter()
    emit("validating_output", count)
    result = validate(src, tmp, meta, cancel)
    return {
        **result,
        "peak_rss_bytes": max(peak, proc.memory_info().rss),
        "encode_s": encoded - started,
        "validate_s": time.perf_counter() - encoded,
    }
