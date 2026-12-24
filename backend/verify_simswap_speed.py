"""Opt-in Edge speed comparison in fresh synthetic Phase 2.8 storage."""

import hashlib
import json
import os
import sqlite3
from contextlib import closing

from verify_phase28 import evidence, journey, launcher, sync_playwright


def report():
    path = evidence / "ui-data" / "metadata.sqlite3"
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        jobs = db.execute(
            "SELECT settings_json,benchmark FROM generation_jobs WHERE state='completed' ORDER BY rowid"
        ).fetchall()
    assert len(jobs) == 3
    results = []
    for (settings, raw), name in zip(
        jobs, ("run-1.mp4", "run-2.mp4", "master.mp4"), strict=True
    ):
        assert json.loads(settings) == json.loads(jobs[0][0])
        bm = json.loads(raw)
        assert bm["model"] == "simswap_unofficial_512"
        assert bm["replaced_frames"] == 144 and bm["skipped_frames"] == 0
        with (evidence / "browser" / name).open("rb") as video:
            assert hashlib.file_digest(video, "sha256").hexdigest() == bm["sha256"]
        fields = (
            "generator_precision",
            "device",
            "load_ms",
            "elapsed_ms",
            "fps",
            "skipped_frames",
        )
        row = {key: bm[key] for key in fields}
        print(name, row)
        results.append(row)
    (evidence / "browser" / "speed.json").write_text(json.dumps(results, indent=2))


def main():
    if (evidence / "ui-data").exists():
        raise RuntimeError("Use a fresh isolated LOCALAPPDATA for this benchmark.")
    os.environ["MORPHIX_VERIFY_SIMSWAP"] = "1"
    with sync_playwright() as pw, launcher("speed"):
        browser = pw.chromium.launch(
            channel="msedge",
            headless=True,
            args=["--autoplay-policy=no-user-gesture-required"],
        )
        try:
            page = browser.new_page(viewport={"width": 1500, "height": 960})
            journey.journey(page, repeat_generation=True)
        finally:
            browser.close()
    report()


if __name__ == "__main__":
    main()
