"""Measure aligned synthetic audio in bounded one-second windows after benchmark_phase26."""

import json

import av
import numpy as np

from app.config import Settings

folder = Settings().storage / "verification" / "phase26"


def sample(path, t):
    with av.open(str(path)) as c:
        stream = c.streams.audio[0]
        rate = stream.rate
        window = np.zeros(rate, dtype=np.float32)
        for frame in c.decode(stream):
            pos = round(frame.pts * frame.time_base * rate) - t * rate
            if pos >= rate:
                break
            start = max(0, -pos)
            end = min(frame.samples, rate - pos)
            if end > start:
                window[pos + start : pos + end] = frame.to_ndarray()[0, start:end]
        return window, rate


def compare(source, out, t):
    a, r = sample(source, t)
    b, s = sample(out, t)
    assert r == s
    n = 2 ** (2 * r - 1).bit_length()
    corr = np.fft.irfft(np.fft.rfft(b, n) * np.fft.rfft(a, n).conj(), n)
    k = r // 50
    lag = int(np.argmax(np.r_[corr[-k:], corr[: k + 1]])) - k
    return f"{np.corrcoef(a, b)[0, 1]:.5f} / {lag}"


if __name__ == "__main__":
    from pathlib import Path

    lines = [
        "# Private synthetic export evidence",
        "",
        "Audio columns show aligned Pearson correlation and lag in samples (first channel, 20 ms search).",
        "",
        "| Run | Download | First second | Last second |",
        "|---|---|---|---|",
    ]
    for p in sorted(folder.glob("*-*-*.json")):
        result = json.loads(p.read_text())
        e = result["export"]
        d = int(e["duration"])
        source = Path("../public/original.mp4") if d == 6 else folder / f"synthetic-{d}.mp4"
        relative = "../../outputs/" + e["id"] + ".mp4"
        out = folder / relative
        assert out.stat().st_size == e["size_bytes"]
        lines.append(
            f"| [{p.stem}]({p.name}) | [{e['width']} px]({relative}) | {compare(source, out, 0)} | {compare(source, out, d - 1)} |"
        )
    lines.extend(
        [
            "",
            "Managed outputs expire under normal retention. Manually delete verification copies separately.",
            "",
            "[Edge desktop](browser/desktop.png) · [Mobile](browser/mobile.png) · [Edge download](browser/export.mp4)",
        ]
    )
    (folder / "INDEX.md").write_text(chr(10).join(lines), encoding="utf-8")
    print(chr(10).join(lines))
