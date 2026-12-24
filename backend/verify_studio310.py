"""Offline Edge regression. Intercept ALL network traffic in a disposable context."""

import argparse
import mimetypes
import subprocess
import tempfile
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright

parser = argparse.ArgumentParser()
parser.add_argument("build", type=Path)
parser.add_argument("evidence", type=Path)
parser.add_argument("--baseline", action="store_true")
args = parser.parse_args()
root = args.build.resolve()
out = args.evidence.resolve()
out.mkdir(parents=True, exist_ok=True)
origin = "http://127.0.0.1:4173"
api = "http://127.0.0.1:8000/api/v1"
errors = []
fixtures = tempfile.TemporaryDirectory(prefix="studio-fixtures-")
tmp = Path(fixtures.name)
if not args.baseline:
    ffmpeg = subprocess.check_output(
        ["node", "-p", "require('@ffmpeg-installer/ffmpeg').path"], text=True
    ).strip()
    for file, source, filter_ in [
        ("portrait", "original", "scale=270:480"),
        ("landscape", "original", "scale=480:270"),
        ("trim", "result", "scale=512:512"),
    ]:
        subprocess.run(
            [
                ffmpeg,
                "-v",
                "error",
                "-ss",
                "1",
                "-i",
                str(root / (source + ".mp4")),
                "-t",
                "4",
                "-vf",
                filter_,
                "-threads",
                "2",
                "-c:v",
                "libx264",
                "-pix_fmt",
                "yuv420p",
                str(tmp / (file + ".mp4")),
            ],
            check=True,
        )
output = (root / "result.mp4" if args.baseline else tmp / "trim.mp4").read_bytes()

state = dict(
    job="running",
    posts=0,
    access=204,
    withdrawn=False,
    cancel=0,
    history=[],
    offline=False,
    missing=False,
    expected=[],
    errors=0,
)
track = dict(
    track_id="face-1",
    label="Person 1",
    confidence=0.99,
    total_duration=6,
    uncertainty_score=0.02,
)


def route(r):
    req = r.request
    url = urlsplit(req.url)
    path = url.path
    if req.url.startswith(origin + "/"):
        file = (root / (path[1:] or "index.html")).resolve()
        assert root in file.parents
        if not file.is_file():
            errors.append(path)
            return r.abort()
        content = file.read_bytes()
        mime = {
            ".js": "text/javascript",
            ".mp4": "video/mp4",
            ".webp": "image/webp",
            ".woff2": "font/woff2",
        }.get(file.suffix) or mimetypes.guess_type(path)[0]
        return deliver(r, content, mime, {})
    if not req.url.startswith(api + "/"):
        errors.append("non-local request")
        return r.abort()
    key = path.removeprefix("/api/v1/")
    hdr = {
        "Access-Control-Allow-Origin": origin,
        "Access-Control-Allow-Headers": "*",
        "Access-Control-Allow-Methods": "GET,POST,DELETE,PATCH,OPTIONS",
    }

    def send(data, status=200):
        return r.fulfill(status=status, json=data, headers=hdr)

    if req.method == "OPTIONS":
        return send({})
    if key == "system/capabilities":
        return send(
            dict(
                active_execution_provider="DmlExecutionProvider",
                replacement_available=True,
                detection_available=True,
            )
        )
    if key == "system/estimate":
        return send(
            dict(
                device="dml",
                estimated_detection_seconds=3,
                estimated_generation_seconds=12,
                estimated_export_seconds=2,
                estimated_total_seconds=17,
                total_frames=144,
                estimated_fps=12,
            )
        )
    if key == "health":
        return send(dict(status="ok"))
    if key == "media":
        return send(dict(id="src" if "video" in url.query else "ref", fps=24))
    if key == "media/src" and "clock" in url.query:
        return send([x / 24 for x in range(144)])
    if key.endswith("/thumbnail"):
        return deliver(r, (root / "original.webp").read_bytes(), "image/webp", hdr)
    if key == "detections/reference":
        return send(dict(valid=True, face_index=0, issues=[]))
    if key in ["detections", "detections/det"]:
        return send(dict(id="det", state="completed", tracks=[track], frames=[]))
    if key == "media/src":
        return deliver(r, (root / "original.mp4").read_bytes(), "video/mp4", hdr)
    if key == "media/ref":
        return deliver(r, (root / "result.webp").read_bytes(), "image/webp", hdr)
    if key == "projects":
        if not args.baseline:
            body = req.post_data_json
            assert (
                body["start"] == 1
                and body["end"] == 5
                and body["consent"]
                and body["assignments"][0]["track_id"] == "face-1"
            )
        return send(dict(id="pr"))
    if key == "projects/pr":
        assert req.method == "PATCH" and req.post_data_json == {"consent": False}
        state["withdrawn"] = True
        return send(dict(consent=False))
    if key == "workspace":
        return send(
            dict(
                jobs=[
                    dict(
                        id="gen",
                        project_id="pr",
                        kind="jobs",
                        state=state["job"],
                        created_at="2026-01-01",
                        elapsed_ms=0,
                    )
                ],
                bytes=0,
                storage_quota_bytes=10000,
            )
        )
    if key == "jobs/gen/cancel":
        state["cancel"] += 1
        return send(dict(cancel_requested=True))
    if key == "jobs/gen/output":
        if "access_only" in url.query:
            if state["access"] != 204:
                state["expected"].append(str(state["access"]))
                return send({}, state["access"])
            return r.fulfill(status=204, headers=hdr)
        return deliver(r, output, "video/mp4", hdr)
    if key == "exports" and req.method == "GET":
        return send(dict(items=state["history"]))
    if key == "exports":
        body = req.post_data_json
        assert (
            body["consent"]
            and body["output"]["ai_generated_label"]
            and body["job_id"] == "gen"
        )
        item = dict(
            id="out",
            job_id="gen",
            name="Synthetic.mp4",
            state="running",
            frames=96,
            frames_done=0,
            progress=0,
            size_bytes=len(output),
            created_at="2026-01-01",
            duration=4,
            width=512,
            height=512,
            output=body["output"],
            elapsed_ms=3000,
            preset="balanced",
            replaced_frames=96,
            skipped_frames=0,
        )
        state["history"] = [item]
        return send(item)
    if key == "exports/out/cancel":
        state["history"][0]["state"] = "cancelled"
        return send({})
    if key == "exports/out/download":
        return deliver(r, output, "video/mp4", hdr)
    if key == "exports/out" and req.method == "DELETE":
        state["history"] = []
        return r.fulfill(status=204, headers=hdr)
    if key in ["jobs", "jobs/gen"]:
        if key == "jobs":
            state["posts"] += 1
        if state["offline"]:
            state["expected"].append("503")
            return send({}, 503)
        job = dict(
            id="gen",
            state=state["job"],
            project_id="pr",
            frames_total=144,
            frames_done=36,
            progress=0.25,
            fps=12,
            eta_seconds=9,
            stage_message="Rendering frames",
            execution_provider="DmlExecutionProvider",
        )
        if state["job"] == "completed":
            job.update(
                output_url="/jobs/gen/output", replaced_frames=144, frames_done=144, progress=1
            )
        if state["missing"]:
            job = dict(id="gen", state="queued", project_id="pr")
        return send(job)
    errors.append(key)
    return send({})


def deliver(r, content, mime, headers):
    headers["Accept-Ranges"] = "bytes"
    status = 200
    if "range" in r.request.headers:
        start, end = r.request.headers["range"][6:].split("-")
        a, b = int(start), min(len(content) - 1, int(end or len(content) - 1))
        headers["Content-Range"] = f"bytes {a}-{b}/{len(content)}"
        content = content[a : b + 1]
        status = 206
    r.fulfill(status=status, headers=headers, body=content, content_type=mime)


def journey(page):
    page.set_default_timeout(4500)
    page.on("dialog", lambda d: d.accept())
    page.on("pageerror", lambda e: errors.append(str(e)[:110]))

    def console(m):
        if m.type not in ("error", "warning"):
            return
        if state["expected"] and state["expected"][0] in m.text:
            state["expected"].pop(0)
            return
        errors.append(m.type + " " + m.text[:65])

    page.on("console", console)
    page.on(
        "requestfailed",
        lambda r: errors.append(r.failure) if r.failure != "net::ERR_ABORTED" else None,
    )

    def btn(name):
        return page.get_by_role("button", name=name, exact=True)

    loc = page.locator

    def capture(stage):
        sizes = (
            [(360, 800), (1440, 900)]
            if args.baseline
            else [(360, 800), (390, 844), (768, 1024), (844, 390), (1440, 900)]
        )
        for w, h in sizes:
            page.set_viewport_size(dict(width=w, height=h))
            page.evaluate("window.scrollTo(0,0)")
            page.wait_for_timeout(260)
            overflow = page.evaluate("document.documentElement.scrollWidth-innerWidth")
            if overflow > 0:
                errors.append(f"{stage}-{w} overflow {overflow}")
            page.screenshot(
                path=out / f"{stage}-{w}.png", full_page=True, animations="disabled"
            )
        print(stage, errors, flush=True)

    page.goto(origin + "/#studio")
    loc(".device-pill").wait_for()
    capture("empty")
    seek = page.get_by_label("Seek timeline")

    def set_time(target, value):
        target.evaluate(
            """(el,num)=>{Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value').set.call(el,num);el.dispatchEvent(new Event('input',{bubbles:true}))}""",
            value,
        )

    def saved():
        expect(loc(".bar small")).to_have_text("Saved locally")

    if not args.baseline:
        picker = loc(".media input").first
        picker.set_input_files(dict(name="bad.txt", mimeType="text/plain", buffer=b"invalid"))
        loc(".media [role=alert]").wait_for()
        for shape in ["landscape", "portrait"]:
            picker.set_input_files(
                dict(
                    name="long-" * 32 + ".mp4",
                    mimeType="video/mp4",
                    buffer=(tmp / (shape + ".mp4")).read_bytes(),
                )
            )
            loc(".screen video").first.wait_for()
            page.wait_for_function("document.querySelector('.screen video').readyState>=2")
            assert loc(".screen video").evaluate(
                "(v)=>getComputedStyle(v).objectFit==='contain'"
            )
            page.set_viewport_size(dict(width=360, height=800))
            assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
            page.screenshot(path=out / (shape + ".png"), full_page=True)
            if shape == "portrait":
                set_time(page.get_by_label("Trim start"), 1)
                saved()
                page.reload()
                page.get_by_text("Edits restored.", exact=False).wait_for()
                picker.set_input_files(tmp / "portrait.mp4")
                expect(page.get_by_label("Trim start")).to_have_value("1")
            loc(".media .remove").first.click()
        page.set_viewport_size(dict(width=1440, height=900))
    btn("Try synthetic sample").click()
    assert not loc(".consent input").first.is_checked()
    loc(".consent input").first.check()
    btn("Analyze video").click()
    face = loc(".detected-faces button").first
    expect(face).to_have_attribute("aria-pressed", "false")
    face.click()
    expect(btn("Generate Video")).to_be_enabled()
    if not args.baseline:
        expect(btn("Slider")).to_be_disabled()
        a = page.get_by_label("Trim start")
        b = page.get_by_label("Trim end")
        a.press("End")
        assert float(a.input_value()) < 6
        btn("Reset").click()
        b.press("Home")
        assert float(b.input_value()) > 0
        btn("Reset").click()
        a.press("PageUp")
        b.press("PageDown")
        expect(a).to_have_value("1")
        expect(b).to_have_value("5")
        btn("Undo").click()
        expect(b).to_have_value("6")
        btn("Redo").click()
        expect(b).to_have_value("5")
        set_time(seek, 2)
        btn("Next frame").click()
        assert abs(float(seek.input_value()) - 2 - 1 / 24) < 0.005
        btn("Playback options").click()
        page.keyboard.press("Escape")
        expect(btn("Playback options")).to_be_focused()
        btn("Settings").click()
        loc(".fine-tune summary").click()
        btn("Media").click()
        assert abs(float(seek.input_value()) - 2 - 1 / 24) < 0.005
        saved()
    capture("editing")
    btn("Generate Video").evaluate("(b)=>{b.click();b.click()}")
    expect(btn("Cancel generation").last).to_be_visible()
    capture("processing")
    if not args.baseline:
        expect(loc("#readiness")).to_contain_text("Waiting", timeout=8000)
        saved()
        page.reload()
        btn("Cancel generation").wait_for()
        assert not loc(".consent input").first.is_checked()
        expect(page.get_by_label("Trim start")).to_have_value("1")
        state["missing"] = True
        expect(loc(".job-info")).to_contain_text("Waiting for frame data")
        state["missing"] = False
        state["offline"] = True
        btn("Reconnect generation").wait_for()
        state["offline"] = False
        btn("Reconnect generation").click()
        expect(btn("Cancel generation")).to_be_enabled()
        assert state["posts"] == 1
        btn("Cancel generation").click()
        expect(loc("#readiness")).to_contain_text("Cancellation requested")
        state["job"] = "cancelled"
        expect(loc("#readiness")).to_contain_text("Generation cancelled")
        assert state["cancel"] == 1
        loc(".consent input").first.check()
        state["job"] = "failed"
        btn("Generate Video").click()
        btn("Retry generation").wait_for()
        state["job"] = "running"
        btn("Retry generation").click()
        btn("Cancel generation").wait_for()
        set_time(seek, 2.5)
    state["job"] = "completed"
    btn("Download preview").wait_for()
    loc(".generated-pane video").first.wait_for()
    capture("completed")
    if args.baseline:
        assert state["posts"] == 1
        return
    assert state["posts"] == 3

    def sync(limit):
        delta, audible = page.evaluate(
            """()=>{const [a,b]=document.querySelectorAll('.screen video');return [Math.abs(a.currentTime-1-b.currentTime),+(!a.muted)+ +(!b.muted)]}"""
        )
        assert audible == 1 and delta < limit, (delta, audible)
        return delta

    assert abs(float(seek.input_value()) - 2.5) < 0.005
    sync(0.005)
    page.get_by_label("Preview divider").press("ArrowRight")
    expect(page.get_by_label("Preview divider")).to_have_value("51")
    divider = page.get_by_label("Preview divider").bounding_box()
    x = divider["x"]
    y = divider["y"] + 20
    page.mouse.move(x + divider["width"] * 0.51, y)
    page.mouse.down()
    page.mouse.move(x + divider["width"] * 0.74, y, steps=6)
    page.mouse.up()
    assert float(page.get_by_label("Preview divider").input_value()) > 70
    for mode in ["Side by side", "Generated", "Original", "Slider"]:
        btn(mode).click()
        page.wait_for_timeout(120)
        if mode != "Original":
            sync(0.005)
            expect(loc(".disclosed")).to_be_visible()
        assert abs(float(seek.input_value()) - 2.5) < 0.005
    btn("Play").click()
    page.wait_for_timeout(180)
    btn("Toggle A/B").press("Enter")
    btn("Toggle A/B").press("Enter")
    page.wait_for_timeout(250)
    expect(btn("Pause")).to_be_visible()
    deltas = [sync(0.085) for _ in range(6) if page.wait_for_timeout(50) is None]
    btn("Pause").click()
    page.wait_for_timeout(120)
    print("max playing drift", max(deltas), "paused", sync(0.005), flush=True)
    btn("Processing").click()
    loc(".process article").wait_for()
    page.keyboard.press("Escape")
    expect(btn("Processing")).to_be_focused()
    page.emulate_media(reduced_motion="reduce")
    assert page.evaluate(
        "document.querySelector('.editor').getAnimations({subtree:true}).length===0"
    )
    page.set_viewport_size(dict(width=720, height=450))
    assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
    page.screenshot(path=out / "zoom-equivalent.png", full_page=True)
    page.set_viewport_size(dict(width=1440, height=900))
    with page.expect_download():
        btn("Download preview").click()
    loc(".bar a").click()
    loc(".delivery .consent input").check()
    btn("Export MP4").click()
    btn("Cancel export").click()
    btn("Retry export").click()
    btn("Cancel export").wait_for()
    state["history"][0]["state"] = "completed"
    btn("Preview export").click()
    loc(".export-entry video").wait_for()
    with page.expect_download():
        btn("Download MP4").click()
    btn("Delete output").click()
    expect(loc(".export-entry")).to_have_count(0)
    page.get_by_text("Back to studio", exact=True).click()
    btn("Download preview").wait_for()
    saved()
    page.reload()
    btn("Download preview").wait_for()
    assert not loc(".consent input").first.is_checked()
    btn("Withdraw snapshot permission").click()
    expect(btn("Download preview")).to_have_count(0)
    expect(loc(".generated-pane")).to_have_count(0)
    assert state["withdrawn"]
    for code in [403, 404, 410]:
        loc(".consent input").first.check()
        btn("Generate Video").click()
        btn("Download preview").wait_for()
        state["access"] = code
        page.evaluate("window.dispatchEvent(new Event('focus'))")
        expect(btn("Download preview")).to_have_count(0, timeout=7000)
        expect(loc(".generated-pane")).to_have_count(0)
        state["access"] = 204
    saved()
    assert page.evaluate(
        """async()=>{const db=await new Promise(res=>{const req=indexedDB.open("morphix-studio");req.onsuccess=()=>res(req.result)});const rows=await new Promise(res=>{const req=db.transaction("drafts").objectStore("drafts").getAll();req.onsuccess=()=>res(req.result)});db.close();function clean(x){return !(x instanceof Blob)&&!(typeof x==="string"&&/^(blob:|data:)/.test(x))&&(!x||typeof x!=="object"||Object.entries(x).every(([k,v])=>!/(token|embedding|csrf)/i.test(k)&&clean(v)))}return rows.some(x=>x.id)&&rows.every(clean)}"""
    )
    second = page.context.new_page()
    second.goto(origin + "/")
    second.evaluate("localStorage.removeItem('morphix.workspace.v1')")
    btn("Try synthetic sample").wait_for()
    expect(loc(".screen video")).to_have_count(0)
    second.close()
    print("PASS recovery, permissions, deletion, workspace isolation", flush=True)
    assert not errors and not state["expected"], (errors, state["expected"])


with sync_playwright() as pw:
    browser = pw.chromium.launch(
        channel="msedge", headless=True, args=["--disable-background-networking"]
    )
    ctx = browser.new_context(service_workers="block")
    ctx.route("**/*", route)
    page = ctx.new_page()
    try:
        journey(page)
    except Exception:
        print(errors, flush=True)
        print(page.locator("body").inner_text()[-1300:].encode("ascii", "replace"), flush=True)
        raise
    finally:
        browser.close()
        fixtures.cleanup()
