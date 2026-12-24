"""Summarize private synthetic runs without workspace keys or file names."""

import json
import os
from pathlib import Path
from statistics import mean

root = Path(os.environ["LOCALAPPDATA"]) / "MorphixAI/storage/verification/phase28"


def report(file):
    data = json.loads(file.read_text())
    job = data["benchmark"]
    samples = json.loads(
        file.with_name(file.stem.rsplit("-", 2)[0] + "-jobs.json").read_text()
    )

    def span(key):
        values = [row[key] for row in samples if row.get(key) is not None]
        return [min(values), round(mean(values), 1), max(values)] if values else None

    elapsed = samples[-1]["seconds"] - samples[0]["seconds"]
    rates = {
        k: round((samples[-1][k] - samples[0][k]) / 1048576 / elapsed, 2)
        for k in ("read", "write")
        if elapsed > 0 and samples[0][k] is not None
    }
    summary = dict(
        s=round(job["elapsed_ms"] / 1000, 2),
        fps=job["fps"],
        load=round(job["load_ms"] / 1000, 2),
        replaced=job["replaced_frames"],
        skipped=job["skipped_frames"],
        peak_mib=round(job["peak_rss_bytes"] / 1048576),
        gpu_mib=job["peak_gpu_used_mib"],
        export_s=round(data["export"]["elapsed_ms"] / 1000, 3),
        size=data["export"]["size_bytes"],
        disk_mib_s=rates,
    )
    summary["system"] = {
        k: span(k)
        for k in ("cpu", "mhz", "gpu", "clock", "temp", "vram", "rss", "avail", "free")
    }
    summary["stages_s"] = {
        k.removesuffix("_ms"): round(v / 1000, 3) for k, v in job["timing_ms"].items()
    }
    summary["windows"] = [
        [
            w["fps"],
            *[
                round(w["ms_per_frame"][k + "_ms"], 1)
                for k in ("swap", "detect", "landmarks", "encode")
            ],
        ]
        for w in job["windows"]
    ]
    return summary


if __name__ == "__main__":
    results = {
        f.stem: report(f)
        for f in sorted(root.glob("*-*-*-*.json"))
        if f.stem.endswith(("-balanced", "-high"))
    }
    (root / "profiles.json").write_text(json.dumps(results, indent=2))
    for tag, result in results.items():
        print(tag, result["s"], result["fps"], result["system"], result["windows"])
