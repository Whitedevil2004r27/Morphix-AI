"""Exercise the actual launcher in a private synthetic workspace and a fresh Edge profile."""

import json
import os
import re
import subprocess
import time
from contextlib import contextmanager
from pathlib import Path
from urllib.request import ProxyHandler, build_opener

from playwright.sync_api import expect, sync_playwright

import verify_phase27 as journey

root = journey.root
evidence = Path(os.environ["LOCALAPPDATA"]) / "MorphixAI/storage/verification/phase28"
folder = evidence / "browser"
folder.mkdir(exist_ok=True, parents=True)
journey.out = folder
journey.origin = "http://127.0.0.1:5174/"
os.environ["MORPHIX_STORAGE"] = str(evidence / "ui-data")
os.environ.pop("MORPHIX_SMOKE", None)
local = build_opener(ProxyHandler({}))


def command(name):
    return ["powershell.exe", "-NoProfile", "-File", str(root / (name + ".ps1"))]


@contextmanager
def launcher(run):
    state = evidence / "ui-data/launcher.json"
    with (folder / f"launcher-{run}.log").open("w") as log:
        process = subprocess.Popen(
            [*command("start-morphix"), "-NoBrowser"],
            cwd=root,
            stdout=log,
            stderr=log,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        try:
            deadline = time.monotonic() + 210
            while process.poll() is None and time.monotonic() < deadline:
                try:
                    if state.is_file():
                        with local.open(journey.origin, timeout=4) as response:
                            assert response.status == 200
                        with local.open(journey.api + "health", timeout=15) as response:
                            assert json.load(response)["version"] == "1.0.0"
                        break
                except OSError:
                    pass
                time.sleep(0.5)
            else:
                raise RuntimeError("Check launcher log")
            print("Healthy start", run, flush=True)
            try:
                yield
            except Exception:
                import traceback

                traceback.print_exc()
                raise
        finally:
            if process.poll() is None and state.is_file():
                subprocess.run(command("stop-morphix"), cwd=root, check=True, timeout=480)
            status = process.wait(timeout=90)
            if status:
                raise RuntimeError(f"Launcher exited {status}. Inspect launcher-{run}.log")
            assert not state.exists()
            print("Clean shutdown", run, flush=True)


def test_ui():
    with sync_playwright() as pw:
        browser = pw.chromium.launch(
            channel="msedge",
            headless=True,
            args=["--autoplay-policy=no-user-gesture-required"],
        )
        page = browser.new_page(viewport={"width": 1500, "height": 960})
        page.set_default_timeout(60000)
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)[:160]))

        def button(name):
            return page.get_by_role("button", name=name, exact=True)

        try:
            with launcher(1):
                conflict = subprocess.run(
                    command("check-system"), capture_output=True, timeout=50
                )
                assert (
                    conflict.returncode and b"Port 8000" in conflict.stdout + conflict.stderr
                )
                print("Duplicate startup refused")
                journey.journey(page)
                page.goto(journey.origin + "#settings")
                with page.expect_download() as dl:
                    button("Download diagnostics").click()
                dl.value.save_as(folder / "diagnostics.json")
                report = json.loads((folder / "diagnostics.json").read_text())
                assert report["version"] == "1.0.0" and report["activeJobs"] == 0
                assert not re.search(
                    r"(?i)motion study|workspace.key|thumbnail|embedding|[a-f0-9]{64}|[a-f0-9]{8}-[a-f0-9]{4}-",
                    json.dumps(report),
                )
                page.context.set_offline(True)
                button("Refresh diagnostics").click()
                page.get_by_text(re.compile("Backend unavailable")).wait_for()
                page.context.set_offline(False)
                button("Refresh diagnostics").click()
                page.get_by_text(re.compile("Connected · API")).wait_for()
                print("Diagnostic allowlist and offline recovery passed")
            with launcher(2):
                page.reload()
                for _ in range(3):
                    page.goto(journey.origin + "#projects")
                    expect(button("Open")).to_have_count(1, timeout=30000)
                    button("Open").click()
                    button("Open in studio").click()
                    button("Download preview").wait_for()
                    page.locator(".detected-faces button").first.wait_for()
                    page.goto(journey.origin + "#settings")
                    page.get_by_text(re.compile("Connected · API")).wait_for()
                print("SQLite project and preview restored three times after restart")
                # Discarding the confirmation must leave the recovered project intact.
                page.get_by_text("Reset this workspace", exact=True).click()
                button("Reset workspace").click()
                page.goto(journey.origin + "#projects")
                expect(button("Open")).to_have_count(1, timeout=20000)
                assert not errors, errors
                assert not list((evidence / "ui-data/temporary").iterdir())
                assert not list((evidence / "ui-data/outputs").glob("*.part.mp4"))
        except Exception:
            page.screenshot(path=folder / "failure.png")
            print(ascii(page.locator("body").inner_text()[:900]), errors)
            raise
        finally:
            browser.close()


if __name__ == "__main__":
    test_ui()
