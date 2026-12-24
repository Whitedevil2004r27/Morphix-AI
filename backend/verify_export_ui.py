"""Optional Edge end-to-end check. Run with a local Playwright installation."""

import os
import re
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

out = (
    Path(os.environ["LOCALAPPDATA"])
    / "MorphixAI"
    / "storage"
    / "verification"
    / "phase26"
    / "browser"
)
out.mkdir(exist_ok=True, parents=True)
with sync_playwright() as pw:
    browser = pw.chromium.launch(
        channel="msedge", headless=True, args=["--autoplay-policy=no-user-gesture-required"]
    )
    page = browser.new_page(viewport={"width": 1500, "height": 960})
    page.set_default_timeout(60000)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)[:120]))
    page.goto("http://127.0.0.1:4173/#studio")

    def button(name):
        return page.get_by_role("button", name=name, exact=True)

    page.get_by_text(re.compile("GHOST 1.0 .*256 px")).wait_for()
    button("Try synthetic sample").click()
    page.get_by_label("Project name").fill("Synthetic export check")
    page.get_by_role("checkbox", name=re.compile("I have permission")).check()
    button("Analyze video").click()
    page.locator(".detected-faces button").first.click()
    page.get_by_text(re.compile("Valid portrait")).wait_for(timeout=180000)
    button("Generate Video").click()
    button("Download preview").wait_for(timeout=360000)
    print("generated")
    page.get_by_role("link", name="Export", exact=True).first.click()
    export = button("Export MP4")
    expect(export).to_be_disabled()
    page.get_by_role("combobox", name="Resolution").select_option("1080p")
    page.get_by_role("combobox", name="Compression quality").select_option("Maximum")
    check = page.get_by_role("checkbox", name=re.compile("I have permission"))
    check.check()
    print(page.locator("main").inner_text()[:550])
    expect(export).to_be_enabled()
    export.click()
    button("Cancel export").click()
    button("Retry export").wait_for()
    print("cancelled")
    button("Retry export").click()
    button("Cancel export").wait_for()
    page.reload()
    button("Download MP4").wait_for(timeout=120000)
    print("retry recovered")
    button("Preview export").click()
    video = page.get_by_label("Export preview")
    video.scroll_into_view_if_needed()
    video.evaluate("v=>v.play()")
    page.wait_for_function("document.querySelector('article video')?.currentTime>.25")
    assert video.evaluate("v=>v.videoWidth===1080 && Math.abs(v.duration-6)<.05")
    page.screenshot(path=out / "desktop.png", full_page=True)
    with page.expect_download() as download:
        button("Download MP4").click()
    download.value.save_as(out / "export.mp4")
    print("played and downloaded", (out / "export.mp4").stat().st_size)
    page.set_viewport_size({"width": 390, "height": 844})
    page.screenshot(path=out / "mobile.png", full_page=True)
    assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
    page.on("dialog", lambda d: d.accept())
    button("Delete output").first.click()
    expect(button("Download MP4")).to_have_count(0, timeout=10000)
    page.reload()
    button("Retry export").wait_for()
    assert not button("Download MP4").count()
    print("delete persisted", errors)
    assert not errors
    browser.close()
