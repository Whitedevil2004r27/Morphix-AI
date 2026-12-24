"""Validate only locally created synthetic benchmark outputs and Edge downloads."""

import json
import os
import sqlite3
from pathlib import Path

import av

from app.engine.export import description, digest, validate
from verify_phase26_audio import compare

root = Path(os.environ["LOCALAPPDATA"]) / "MorphixAI/storage/verification/phase27"


def check(source, master, export, duration, resolution):
    meta = description(
        master, dict(resolution=resolution, quality="High", preserve_audio=True)
    )
    assert meta["audio"] and meta["frames"] == 24 * duration
    result = validate(master, export, meta)
    with av.open(str(source)) as a, av.open(str(master)) as b:
        error = max(
            abs(x.time - y.time)
            for x, y in zip(a.decode(video=0), b.decode(video=0), strict=True)
        )
    assert error <= 1 / 90000
    return dict(
        source_error=error,
        export_error=result["max_pts_error"],
        audio=[compare(source, export, t) for t in (0, duration // 2, duration - 1)],
        bytes=result["size_bytes"],
        frames=meta["frames"],
    )


def benchmarks(folder):
    storage = root / folder
    reports = root if folder == "bench" else storage / "verification/phase27"
    results = {}
    for path in sorted(reports.glob("[0-9]*-*-*-*.json")):
        raw = json.loads(path.read_text())
        job = raw["benchmark"]
        export = raw["export"]
        edge, duration, *_ = path.stem.split("-")
        source = reports / f"synthetic-{edge}-{duration}.mp4"
        master = storage / "outputs" / (raw["job"] + ".mp4")
        video = storage / "outputs" / (export["id"] + ".mp4")
        assert digest(master) == job["sha256"]
        result = check(source, master, video, int(duration), "Original")
        assert result["bytes"] == export["size_bytes"]
        with sqlite3.connect(
            (storage / "metadata.sqlite3").as_uri() + "?mode=ro", uri=True
        ) as c:
            det = c.execute(
                "SELECT d.benchmark FROM detection_jobs d JOIN generation_jobs g ON g.detection_id=d.id WHERE g.id=?",
                (raw["job"],),
            ).fetchone()
            result["analysis_s"] = round(json.loads(det[0])["elapsed_ms"] / 1000, 3)
        print(path.stem, job["fps"], result, flush=True)
        results[path.stem] = result
    assert len(results) == (6 if folder == "bench" else 2 if folder == "baseline" else 10)
    (root / (folder + "-validation.json")).write_text(json.dumps(results, indent=2))


if __name__ == "__main__":
    import sys

    if "--phase28" in sys.argv:
        root = root.with_name("phase28")
    for name in sys.argv[1:]:
        if name in ("baseline", "rerun", "bench"):
            benchmarks(name)
        elif name == "browser":
            folder = root / "browser"
            result = check(
                Path(__file__).resolve().parents[1] / "public/original.mp4",
                folder / "master.mp4",
                folder / "export.mp4",
                6,
                "1080p",
            )
            (folder / "validation.json").write_text(json.dumps(result, indent=2))
            print(result)
