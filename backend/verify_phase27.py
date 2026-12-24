"""Run the production bundle in local Edge with a disposable browser profile.
Use a separate Python installation with Playwright. No intercepted responses.
"""

import os
import re
import subprocess
import time
from contextlib import contextmanager
from pathlib import Path
from urllib.request import urlopen

from playwright.sync_api import expect, sync_playwright

root = Path(__file__).resolve().parent.parent
out = Path(os.environ["LOCALAPPDATA"]) / "MorphixAI/storage/verification/phase27/browser"
out.mkdir(exist_ok=True, parents=True)
origin = "http://127.0.0.1:4173/"
api = "http://127.0.0.1:8000/api/v1/"


@contextmanager
def server(command, url, log):
    with (out / log).open("w") as stream:
        child = subprocess.Popen(
            command,
            cwd=root,
            stdout=stream,
            stderr=stream,
            creationflags=subprocess.CREATE_NO_WINDOW,
            env={**os.environ, "MORPHIX_STORAGE": str(out.parent / "ui-data")},
        )
        try:
            for _ in range(120):
                if child.poll() is not None:
                    raise RuntimeError("Check ports and " + log)
                try:
                    with urlopen(url, timeout=2) as response:
                        if response.status == 200:
                            break
                except OSError:
                    time.sleep(0.25)
            else:
                raise TimeoutError(url)
            if child.poll() is not None:
                raise RuntimeError(log)
            yield
        finally:
            if child.poll() is not None:
                print("Local server terminated", log, child.returncode)
            child.terminate()
            child.wait(timeout=15)


def journey(page, *, repeat_generation=False):
    def button(name):
        return page.get_by_role("button", name=name, exact=True)

    def check():
        return page.get_by_role("checkbox", name=re.compile("I have permission"))

    def shot(name):
        page.screenshot(path=out / (name + ".png"), full_page=True, animations="disabled")

    def go(route):
        page.goto(origin + "#" + route)

    def wait_until(predicate, arg=None, timeout=60000):
        # Poll a read-only observation via the browser protocol. The production
        # CSP blocks Playwright's in-page eval loop on deferred predicates.
        deadline = time.monotonic() + timeout / 1000
        while time.monotonic() < deadline:
            if page.evaluate(predicate, arg):
                return
            page.wait_for_timeout(100)
        raise TimeoutError(predicate)

    def seek(t):
        page.get_by_label("Seek timeline").evaluate(
            """(el,t)=>{
        Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value').set.call(el,t);
        el.dispatchEvent(new Event('input',{bubbles:true}))}""",
            str(t),
        )
        wait_until(
            "t=>Math.abs(document.querySelector('.footage video').currentTime-t)<0.002", arg=t
        )

    page.goto(origin)
    page.locator(".hero").wait_for()
    go("projects")
    button("New project").click()
    page.get_by_label("Project name").fill("Motion study")
    page.locator(".device-pill").wait_for(timeout=45000)
    picker = page.locator("input[type=file]").first
    picker.set_input_files(
        {"name": "broken.mp4", "mimeType": "video/mp4", "buffer": b"not a movie"}
    )
    page.locator(".media [role=alert]").wait_for()
    picker.set_input_files(root / "public/original.mp4")
    # Wait for the file to finish decoding before checking the draft save state.
    # Otherwise the previous name-only save can satisfy the wait.
    page.locator(".media .remove").first.wait_for()
    page.get_by_text("Saved locally", exact=True).wait_for()
    page.locator(".media .remove").first.click()
    expect(button("Analyze video")).to_have_count(0)
    # Drop the bundled synthetic video through the actual drop zone.
    data = page.evaluate_handle("""async () => {
        const response = await fetch('/original.mp4');
        const transfer = new DataTransfer();
        transfer.items.add(new File([await response.blob()], 'original.mp4',{type:'video/mp4'}));
        return transfer;
    }""")
    page.locator(".media .drop").first.dispatch_event("drop", {"dataTransfer": data})
    data.dispose()
    expect(button("Analyze video")).to_be_disabled()
    check().check()
    button("Analyze video").click()
    page.get_by_text("Analyzing…", exact=True).wait_for()
    page.locator(".detected-faces button").first.wait_for(timeout=120000)
    assert not page.locator(".detected-faces [aria-pressed=true]").count()
    page.locator(".detected-faces button").first.click()
    page.locator("input[type=file]").last.set_input_files(root / "public/result.webp")
    button("Confirm permission to validate").wait_for()
    expect(check()).not_to_be_checked()
    check().check()
    button("Validate reference portrait").click()
    page.get_by_text(re.compile("Valid portrait")).wait_for(timeout=90000)
    page.locator(".inspector-tabs").get_by_text("Settings", exact=True).click()
    page.get_by_label("Quality preset").select_option("fast")
    page.get_by_label("Quality preset").select_option("balanced")
    if os.environ.get("MORPHIX_VERIFY_SIMSWAP") == "1":
        page.get_by_label("Face model", exact=True).select_option("simswap_unofficial_512")
        expect(page.get_by_label("Face model", exact=True)).to_have_value(
            "simswap_unofficial_512"
        )
    page.locator(".inspector-tabs").get_by_text("Media", exact=True).click()
    button("Next frame").click()
    wait_until("document.querySelector('.footage video').currentTime>0")
    seek(1.25)
    page.locator(".trim button").first.click()
    expect(page.locator(".trim button").first).to_contain_text("01.25")
    button("Undo").click()
    expect(page.locator(".trim button").first).to_contain_text("00.00")
    button("Redo").click()
    button("Reset").click()
    button("Increase timeline zoom").click()
    button("Reduce timeline zoom").click()
    print("created, analyzed, selected, validated, stepped, trimmed and reset")
    shot("assignment")
    if os.environ.get("MORPHIX_SMOKE"):
        return
    page.once("dialog", lambda d: d.dismiss())
    button("Generate Video").click()
    expect(button("Generate Video")).to_be_enabled()
    with page.expect_response(lambda r: r.url == api + "jobs" and r.status == 202):
        page.once("dialog", lambda d: d.accept())
        button("Generate Video").click()
    wait_until("document.querySelector('.job-info progress')?.value>0.08", timeout=180000)
    button("Processing").click()
    page.locator(".process article").first.wait_for()
    shot("processing")
    button("Close").click()
    page.reload()
    button("Download preview").wait_for(timeout=360000)
    expect(check()).not_to_be_checked()
    print("real job resumed on refresh")
    if repeat_generation:
        # Synthetic benchmark only. Force fresh jobs with identical final settings.
        for run in (1, 2):
            with page.expect_download() as previous:
                button("Download preview").click()
            previous.value.save_as(out / f"run-{run}.mp4")
            page.locator(".inspector-tabs").get_by_text("Settings", exact=True).click()
            page.get_by_label("Quality preset").select_option("fast")
            expect(button("Download preview")).to_have_count(0)
            page.get_by_label("Quality preset").select_option("balanced")
            expect(page.get_by_label("Face model", exact=True)).to_have_value(
                "simswap_unofficial_512"
            )
            page.locator(".inspector-tabs").get_by_text("Media", exact=True).click()
            check().check()
            with page.expect_response(lambda r: r.url == api + "jobs" and r.status == 202):
                page.once("dialog", lambda d: d.accept())
                button("Generate Video").click()
            button("Download preview").wait_for(timeout=360000)
            print("warm generation complete", run, flush=True)
    with page.expect_download() as preview:
        button("Download preview").click()
    preview.value.save_as(out / "master.mp4")
    button("Slider").click()
    seek(2)
    page.get_by_label("Preview divider").press("ArrowRight")
    wait_until("document.querySelector('.generated-pane video')?.readyState>=2")
    page.locator("aside").first.evaluate("a=>a.scrollTop=a.scrollHeight")
    shot("split")
    button("Side by side").click()
    button("Playback options").click()
    page.get_by_label("Playback speed").select_option("0.5")
    button("Done").click()
    button("Play").click()
    wait_until("document.querySelector('.footage video').currentTime>2.5")
    drift = page.evaluate("""()=>{const [a,b]=document.querySelectorAll('.footage video');
        if(!b.muted || a.muted || b.paused)throw Error('playback');
        return Math.abs(a.currentTime-b.currentTime)}""")
    assert drift < 0.085, drift
    button("Pause").click()
    shot("studio")
    button("Toggle A/B").click()
    expect(button("Original")).to_have_attribute("aria-pressed", "true")
    button("Toggle A/B").click()
    expect(button("Generated")).to_have_attribute("aria-pressed", "true")
    wait_until("""()=>{let [a,b]=document.querySelectorAll('.footage video');
    return b?.readyState>=2 && Math.abs(a.currentTime-b.currentTime)<.005 && !a.muted && b.muted}""")
    print("comparison modes, playing drift seconds", drift)
    for w, h in [(1280, 720), (820, 980), (390, 844)]:
        page.set_viewport_size({"width": w, "height": h})
        assert page.evaluate("document.documentElement.scrollWidth<=innerWidth"), w
        shot("studio-" + str(w))
    page.set_viewport_size({"width": 1500, "height": 960})
    page.locator(".bar a").click()
    export = button("Export MP4")
    expect(export).to_be_disabled()
    page.get_by_role("combobox", name="Resolution", exact=True).select_option("1080p")
    page.get_by_label("Compression quality").select_option("Maximum")
    page.get_by_label("Download filename prefix").fill("Study")
    check().check()
    export.click()
    button("Cancel export").click()
    button("Retry export").click()
    button("Cancel export").wait_for()
    page.reload()
    button("Download MP4").wait_for(timeout=180000)
    expect(page.get_by_label("Download filename prefix")).to_have_value("Study")
    button("Preview export").click()
    video = page.get_by_label("Export preview")
    video.evaluate("v=>v.play()")
    wait_until("document.querySelector('article video')?.currentTime>.25")
    assert video.evaluate("v=>v.videoWidth===1080 && Math.abs(v.duration-6)<.05")
    video.evaluate("v=>v.pause()")
    shot("export")
    with page.expect_download() as download:
        button("Download MP4").click()
    assert download.value.suggested_filename.startswith("Study-")
    download.value.save_as(out / "export.mp4")
    page.on("dialog", lambda d: d.accept())
    button("Delete output").first.click()
    expect(button("Download MP4")).to_have_count(0, timeout=10000)
    page.reload()
    button("Retry export").wait_for()
    assert not button("Download MP4").count()
    print("export consent, cancel, retry, refresh, preview, download and deletion passed")
    if repeat_generation:
        # Each repeat creates a new server project, unlike the one-project QA flow.
        return
    go("studio")
    button("Download preview").wait_for()
    expect(page.get_by_label("Project name")).to_have_value("Motion study")
    page.locator(".inspector-tabs").get_by_text("Settings", exact=True).click()
    page.get_by_label("Quality preset").select_option("high")
    expect(button("Download preview")).to_have_count(0)
    page.get_by_text("Saved locally", exact=True).wait_for()
    go("projects")
    button("Duplicate draft").click()
    expect(page.locator(".cards article")).to_have_count(2)
    page.locator(".cards article").filter(has_text="Motion study copy").get_by_title(
        "Delete"
    ).click()
    button("Delete project").click()
    expect(page.locator(".cards article")).to_have_count(1)
    button("Duplicate").click()
    page.locator("dialog input[type=checkbox]").check()
    button("Create copy").click()
    expect(button("Open")).to_have_count(2)
    button("Rename").first.click()
    page.get_by_label("Project title").fill("Shared study")
    button("Save name").click()
    page.get_by_text("Shared study", exact=False).first.wait_for()
    button("Delete").first.click()
    button("Delete server copy").click()
    expect(button("Open")).to_have_count(1)
    button("Open").click()
    button("Open in studio").click()
    page.locator(".detected-faces button").first.wait_for()
    button("Download preview").wait_for()
    expect(check()).not_to_be_checked()
    go("settings")
    page.get_by_text(re.compile("Connected · API")).wait_for()
    shot("settings")
    go("studio")
    button("Download preview").wait_for()
    page.locator(".media .remove").last.click()
    expect(button("Download preview")).to_have_count(0)
    expect(button("Generate Video")).to_have_count(0)
    expect(button("Review permission")).to_be_visible()
    print("corrupt input recovery, removal, drop upload and assignment invalidation passed")
    print(
        "stale invalidation, shared draft and SQLite copies, rename, delete, restore, diagnostics passed"
    )


if __name__ == "__main__":
    with (
        server(
            [
                "node",
                "node_modules/vite/bin/vite.js",
                "preview",
                "--host",
                "127.0.0.1",
                "--port",
                "4173",
                "--strictPort",
            ],
            origin,
            "vite.log",
        ),
        server(
            [
                str(root / "backend/.venv/Scripts/python.exe"),
                "-m",
                "uvicorn",
                "app.main:app",
                "--app-dir",
                "backend",
                "--host",
                "127.0.0.1",
                "--port",
                "8000",
                "--no-proxy-headers",
                "--no-access-log",
            ],
            api + "health",
            "api.log",
        ),
        sync_playwright() as pw,
    ):
        browser = pw.chromium.launch(
            channel="msedge",
            headless=True,
            args=["--autoplay-policy=no-user-gesture-required"],
        )
        page = browser.new_page(viewport={"width": 1500, "height": 960})
        page.set_default_timeout(30000)
        page.on(
            "requestfailed",
            lambda r: (
                print("Request failed", r.method, r.failure) if r.url.startswith(api) else None
            ),
        )
        page.on(
            "console",
            lambda msg: (
                print("Browser", ascii(msg.text[:160])) if msg.type == "error" else None
            ),
        )
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)[:120]))
        try:
            journey(page)
            assert not errors, errors
        except Exception:
            page.screenshot(path=out / "failure.png", full_page=True)
            print(ascii(page.locator("body").inner_text()[:1600]), errors)
            raise
        finally:
            browser.close()
