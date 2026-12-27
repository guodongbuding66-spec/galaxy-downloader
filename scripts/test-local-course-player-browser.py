#!/usr/bin/env python3
"""Real Galaxy course-player HTML on ordinary file:// Chromium.
No server, external URL, user media, source edits, or relaxed browser security.
Only lavfi-generated silent media under a disposable /tmp directory.
"""
import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urlsplit

sys.dont_write_bytecode = True
PARSER = argparse.ArgumentParser(description=__doc__)
PARSER.add_argument("--source", type=Path, required=True)
PARSER.add_argument("--deps-source", type=Path, help="Read-only full checkout for unchanged blobs in a sparse candidate; optional")
PARSER.add_argument("--expect-commit", required=True)
PARSER.add_argument("--expect-tree", required=True)
PARSER.add_argument("--chromium", type=Path, required=True)
PARSER.add_argument("--out", type=Path, required=True)
PARSER.add_argument("--width", type=int, default=800)
PARSER.add_argument("--height", type=int, default=600)
ARGS = PARSER.parse_args()
SOURCE = ARGS.source.resolve()
DEPS = ARGS.deps_source.resolve() if ARGS.deps_source else SOURCE
OUT = ARGS.out.resolve()
OUT.mkdir(parents=True, exist_ok=False)
PRODUCTS = ("local-engine/course_workspace.py", "local-engine/media_library.py",
            "local-engine/runtime_storage.py", "local-engine/desktop_course_resume.py",
            "local-engine/desktop_learning_navigation.py")
REPORT = {"scope": "Unmodified course HTML in real browser; NOT Tk-native playback or OS default-browser handoff",
          "checks": {}, "findings": {}, "metrics": {}, "fixtures": {},
          "network": [], "page_errors": [], "csp_console_errors": [], "environment_blockers": [], "errors": []}

def source_fingerprint():
    lines = subprocess.check_output(["git", "-C", str(SOURCE), "rev-parse", "HEAD", "HEAD^{tree}"], text=True).splitlines()
    checked = {}
    for name in PRODUCTS:
        actual = SOURCE / name
        if not actual.is_file():
            actual = DEPS / name
        blob = subprocess.check_output(["git", "-C", str(SOURCE), "rev-parse", "HEAD:" + name], text=True).strip()
        actual_blob = subprocess.check_output(["git", "-C", str(SOURCE), "hash-object", str(actual)], text=True).strip()
        if actual_blob != blob:
            raise RuntimeError("effective source differs from candidate blob: "+name)
        checked[name] = hashlib.sha256(actual.read_bytes()).hexdigest()
    return {"commit": lines[0], "tree": lines[1], "files": checked,
            "product_diff": subprocess.check_output(["git", "-C", str(SOURCE), "diff", "HEAD", "--", *PRODUCTS], text=True) == ""}

def write_report():
    (OUT / "report.json").write_text(json.dumps(REPORT, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")

def check(name, value):
    REPORT["checks"][name] = bool(value)
    print(f"{'PASS' if value else 'FAIL'} {name}", flush=True)
    return bool(value)

def fixture_info(path):
    return {"filename": path.name, "bytes": path.stat().st_size,
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            "streams": json.loads(subprocess.check_output(
                ["ffprobe", "-v", "error", "-show_entries", "stream=codec_name,codec_type,width,height,sample_rate,channels,duration:format=duration",
                 "-of", "json", str(path)], text=True))}

def gen(*argv):
    subprocess.run(["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-threads", "1", *argv],
                   check=True, timeout=25)

class PageAudit(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.media = []
        self.external_resource_attrs = []
        self.csp = []
    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag in {"video", "audio"}:
            self.media.append({"tag": tag, "src": attrs.get("src"), "controls": "controls" in attrs,
                               "autoplay": "autoplay" in attrs})
        if tag == "meta" and (attrs.get("http-equiv") or "").lower() == "content-security-policy":
            self.csp.append(attrs.get("content", ""))
        for a in ("src", "href", "action"):
            u = attrs.get(a)
            if u and urlsplit(u).scheme in ("http", "https", "ws", "wss", "ftp"):
                self.external_resource_attrs.append((tag, a, urlsplit(u).scheme))

def snap(m):
    return m.evaluate("""e => ({
        paused:e.paused, ended:e.ended, t:e.currentTime,
        duration:Number.isFinite(e.duration)?e.duration:null,
        ready:e.readyState, seeking:e.seeking, error:e.error?.code||0,
        width:e.videoWidth??null, height:e.videoHeight??null,
        frames:e.getVideoPlaybackQuality?.().totalVideoFrames??null,
        controls:e.controls, muted:e.muted, volume:e.volume,
        seekable:e.seekable.length
    })""")

def wait(page, fn, timeout=6):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if fn():
            return True
        page.wait_for_timeout(65)
    return False

def native_point(m, x, y):
    """Click genuine Chromium media chrome (never call play/pause/currentTime from tests)."""
    m.scroll_into_view_if_needed(timeout=2500)
    b = m.bounding_box()
    if b is None or b["width"] <= 70 or b["height"] <= 30:
        raise RuntimeError("native media controls are not visible")
    # A pointer move exposes the UI; physical click uses the live media rect.
    m.hover(position={"x": b["width"] / 2, "y": b["height"] / 2})
    m.page.wait_for_timeout(100)
    b = m.bounding_box()
    pos = {"x": x(b), "y": y(b)}
    if not (0 <= pos["x"] < b["width"] and 0 <= pos["y"] < b["height"]):
        raise RuntimeError("native control target is outside visible media")
    m.click(position=pos, timeout=2500)
    return {"bounds": b, "relative_click": pos}

def toggle(m, video):
    return native_point(m, lambda b: 24, lambda b: b["height"] - 48 if video else b["height"] / 2)

def seek(m, video):
    return native_point(m, lambda b: b["width"] * .55,
                        lambda b: b["height"] - 22 if video else b["height"] / 2)

def screenshot(page, name):
    page.screenshot(path=str(OUT / (name + ".png")), timeout=5500)

fp = source_fingerprint()
REPORT["source_before"] = fp
if fp["commit"] != ARGS.expect_commit or fp["tree"] != ARGS.expect_tree or not fp["product_diff"]:
    REPORT["environment_blockers"].append("Source fingerprint is not the requested immutable baseline")
    write_report()
    raise SystemExit(2)
if not all(shutil.which(x) for x in ("ffmpeg", "ffprobe")) or not ARGS.chromium.is_file():
    REPORT["environment_blockers"].append("Existing trusted FFmpeg/ffprobe/Chromium unavailable; no install/fallback")
    write_report()
    raise SystemExit(2)

with tempfile.TemporaryDirectory(prefix="galaxy-course-player-owned-", dir="/tmp") as name:
    base = Path(name)
    private = {k: base / v for k, v in {
        "HOME":"home","TMPDIR":"tmp","XDG_CONFIG_HOME":"config","XDG_CACHE_HOME":"cache",
        "XDG_DATA_HOME":"xdgdata","XDG_STATE_HOME":"xdgstate","XDG_RUNTIME_DIR":"xdgrun"
    }.items()}
    for k, d in private.items():
        d.mkdir(mode=0o700)
        os.environ[k] = str(d)
    os.environ["PYTHONDONTWRITEBYTECODE"] = "1"
    def safe_text(value):
        return str(value).replace(str(base), "<owned-fixture>").replace(base.as_uri(), "file://<owned-fixture>")[:500]
    program, state, data, downloads = (base / x for x in ("program", "state", "data", "downloads"))
    for d in (program, state, data, downloads):
        d.mkdir(mode=0o700)
    class Engine:
        app_dir = staticmethod(lambda: program)
        state_dir = staticmethod(lambda: state)
        data_dir = staticmethod(lambda: data)
        default_download_dir = staticmethod(lambda: downloads)

    try:
        # No external input: silent picture-only clip, zero-amplitude PCM.
        video = downloads / "Owned & 中文 ' silent.mp4"
        audio = downloads / "Owned absolute silence.wav"
        corrupt = downloads / "Owned undecodable.mp4"
        vanished = downloads / "Owned disappearing.mp4"
        unsupported = downloads / "Owned non-media.txt"
        gen("-f","lavfi","-i","testsrc2=size=160x96:rate=20","-t","6","-an","-c:v","libx264",
            "-threads","1","-pix_fmt","yuv420p","-movflags","+faststart",str(video))
        gen("-f","lavfi","-i","anullsrc=r=16000:cl=mono","-t","6","-c:a","pcm_s16le",str(audio))
        corrupt.write_bytes(b"owned synthetic invalid MP4: no real media")
        shutil.copyfile(video, vanished)
        unsupported.write_bytes(b"owned synthetic plain text (not audio or video)")
        REPORT["fixtures"] = {"video": fixture_info(video), "audio": fixture_info(audio),
                              "corrupt_bytes": corrupt.stat().st_size, "unsupported_bytes": unsupported.stat().st_size}
        check("fixture_mp4_is_silent_and_dimensions_exact", len(REPORT["fixtures"]["video"]["streams"]["streams"]) == 1
              and REPORT["fixtures"]["video"]["streams"]["streams"][0]["codec_type"] == "video"
              and REPORT["fixtures"]["video"]["streams"]["streams"][0]["width"] == 160
              and REPORT["fixtures"]["video"]["streams"]["streams"][0]["height"] == 96)
        check("fixture_wav_is_zero_pcm", subprocess.run(
            ["ffmpeg","-nostdin","-hide_banner","-loglevel","error","-i",str(audio),"-f","s16le","-"],
            check=True, stdout=subprocess.PIPE, timeout=10).stdout == bytes(6 * 16000 * 2))
        sys.path.insert(0, str(DEPS / "local-engine"))
        sys.path.insert(0, str(SOURCE / "local-engine"))
        from media_library import sync_media_library, list_media_items, resolve_media_item_path
        from course_workspace import create_local_player, CourseWorkspaceError
        import course_workspace
        check("candidate_course_module_exact_import", Path(course_workspace.__file__).resolve() == (SOURCE/"local-engine/course_workspace.py").resolve())
        fixtures = [video, audio, corrupt, vanished, unsupported]
        # Real index accepts local committed history receipts only; no network
        # or mocks, no source URLs, no real history.
        check("real_library_indexes_owned_fixture_receipts", sync_media_library(Engine, [
            {"state":"completed","fileName":p.name,"filePath":str(p),"label":p.stem,"durationSeconds":6}
            for p in fixtures]) == len(fixtures))
        ids = {x["fileName"]: x["id"] for x in list_media_items(Engine)}
        check("all_selected_media_ids_resolve_actual_files", all(resolve_media_item_path(Engine, ids[p.name]) == p.resolve() for p in fixtures))
        playable = [video,audio,corrupt,vanished]
        players = {p: create_local_player(Engine, ids[p.name], start_seconds=0) for p in playable}
        unsupported_page = data/"learning"/"players"/(ids[unsupported.name]+".html")
        try:
            create_local_player(Engine, ids[unsupported.name], start_seconds=0)
        except CourseWorkspaceError as exc:
            check("indexed_non_media_rejected_before_player_document", "音频或视频" in str(exc) and not unsupported_page.exists())
        else:
            check("indexed_non_media_rejected_before_player_document", False)
        audits = {}
        for p, path in players.items():
            doc = path.read_text(encoding="utf-8")
            h = PageAudit()
            h.feed(doc)
            audits[p.name] = {"player_path_in_owned_data": path.is_relative_to(data),
                              "player_bytes": path.stat().st_size, "file_uri_is_absolute": bool(h.media and h.media[0]["src"] == p.resolve().as_uri()),
                              "tag": h.media[0]["tag"] if h.media else None,
                              "controls": bool(h.media and h.media[0]["controls"]),
                              "autoplay": bool(h.media and h.media[0]["autoplay"]),
                              "csp_declared": bool(h.csp), "external_resource_attrs": h.external_resource_attrs}
        REPORT["findings"]["existing_generated_html"] = audits
        check("generated_player_references_only_owned_media", all(x["player_path_in_owned_data"] and x["file_uri_is_absolute"] and not x["external_resource_attrs"] for x in audits.values()))
        check("actual_a_v_tags_and_no_autoplay", audits[video.name]["tag"] == "video" and
              audits[audio.name]["tag"] == "audio" and all(audits[p.name]["controls"] and not audits[p.name]["autoplay"] for p in (video,audio)))
        check("all_generated_pages_have_local_only_hashed_CSP", all(x["csp_declared"] for x in audits.values()))
        for fixture, path in players.items():
            parsed = PageAudit()
            parsed.feed(path.read_text(encoding="utf-8"))
            csp = parsed.csp[0]
            check("CSP_file_only_"+fixture.name, "media-src file:" in csp and "connect-src 'none'" in csp and
                  "default-src 'none'" in csp and "script-src 'sha256-" in csp and "style-src 'sha256-" in csp
                  and "unsafe-inline" not in csp and "http:" not in csp and "https:" not in csp)
        # Player generation checks membership and actual existence. The
        # already-generated page for vanished file is intentionally kept.
        vanished.unlink()
        for label, media_id in (("missing", ids[vanished.name]), ("unknown", "0"*32), ("invalid", "not-a-valid-id")):
            try:
                create_local_player(Engine, media_id)
            except CourseWorkspaceError:
                check("create_rejects_" + label + "_media", True)
            else:
                check("create_rejects_" + label + "_media", False)

        # Same function uses local HTML directly and does not start a service.
        # Strict ordinary sandbox: no ignore-default-args or file-access hacks.
        # Browser background services disabled and DNS requests denied; context
        # offline and request policy independently blocks all non-owned URLs.
        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:
            try:
                browser = pw.chromium.launch(executable_path=str(ARGS.chromium.resolve()), headless=True,
                    chromium_sandbox=True,
                    args=["--disable-background-networking","--disable-sync","--no-first-run",
                          "--disable-component-update","--disable-domain-reliability",
                          "--host-resolver-rules=MAP * ~NOTFOUND"])
            except Exception as exc:
                REPORT["environment_blockers"].append("Sandboxed browser launch failed; no security-flag fallback: " + safe_text(exc))
                browser = None
            if browser is not None:
                ctx = browser.new_context(viewport={"width":ARGS.width,"height":ARGS.height},
                                          offline=True, service_workers="block", accept_downloads=False,
                                          locale="en-US")
                def owned(url):
                    u = urlsplit(url)
                    if u.scheme != "file" or u.netloc or u.query or u.fragment:
                        return False
                    try:
                        return Path(unquote(u.path)).resolve().is_relative_to(base)
                    except (OSError, ValueError):
                        return False
                def observe_request(req):
                    u = urlsplit(req.url)
                    REPORT["network"].append({"scheme": u.scheme, "owned": owned(req.url),
                                              "file": Path(unquote(u.path)).name if owned(req.url) else ""})
                def route_request(route):
                    if owned(route.request.url):
                        route.continue_()
                    else:
                        REPORT["findings"].setdefault("blocked_nonowned_request_schemes", []).append(urlsplit(route.request.url).scheme)
                        route.abort()
                ctx.route("**/*", route_request)
                page = ctx.new_page()
                page.set_default_timeout(4000)
                page.on("request", observe_request)
                page.on("pageerror", lambda err: REPORT["page_errors"].append(safe_text(err)))
                page.on("console", lambda msg: REPORT["csp_console_errors"].append(safe_text(msg.text))
                        if msg.type == "error" and "content security policy" in msg.text.lower() else None)
                def player_state(name):
                    return page.locator("#status").get_attribute("data-state") == name
                REPORT["metrics"]["browser"] = {"version": browser.version, "viewport": [ARGS.width,ARGS.height],
                    "chromium_sandbox": True, "offline": True, "custom_relaxed_security_flags": False}
                try:
                    for f, tag in ((video,"video"), (audio,"audio")):
                        name = tag
                        try:
                            page.goto(players[f].as_uri(), wait_until="load", timeout=6000)
                            m = page.locator("main #m")
                            check(name+"_actual_generated_document", m.count() == 1 and m.evaluate("e=>e.localName")==tag and
                                  page.locator("main h2").text_content() == f.name)
                            ready = wait(page, lambda: snap(m)["ready"] >= 1 and snap(m)["duration"] is not None and player_state("ready"), 6)
                            check(name+"_real_accessible_ready_status", page.locator("#status").get_attribute("role") == "status" and
                                  page.locator("#status").get_attribute("aria-live") == "polite" and player_state("ready") and
                                  "点击播放器" in page.locator("#status").text_content() and not page.locator("#retry").is_visible())
                            check(name+"_no_horizontal_overflow", page.evaluate("document.documentElement.scrollWidth<=innerWidth+1"))
                            check(name+"_actual_metadata", ready and abs(snap(m)["duration"]-6) < .06)
                            if not ready:
                                REPORT["metrics"][name] = {"not_ready": snap(m)}
                                screenshot(page,name+"-not-ready")
                                continue
                            before = snap(m)
                            page.wait_for_timeout(260)
                            initial = snap(m)
                            check(name+"_paused_no_autoplay", initial["paused"] and abs(initial["t"]-before["t"]) < .04 and abs(initial["t"])<.06)
                            if tag == "video":
                                check("video_actual_dimensions", [initial["width"],initial["height"]] == [160,96])
                            screenshot(page, name+"-ready")
                            # Observe real live-region writes without changing
                            # playback or product DOM. Stable "playing" must
                            # not repeatedly announce on each media timeupdate.
                            page.evaluate("""()=>{const status=document.getElementById('status');
                                window.__courseStatusWrites=[];
                                new MutationObserver(records=>{for(const record of records)window.__courseStatusWrites.push(status.textContent);})
                                  .observe(status,{childList:true});}""")
                            play_click = toggle(m, tag == "video")
                            advancing = wait(page, lambda: not snap(m)["paused"] and snap(m)["t"] > 1.45 and
                                (tag=="audio" or snap(m)["frames"] > initial["frames"]) and player_state("playing"), 5)
                            playing = snap(m)
                            writes = page.evaluate("()=>window.__courseStatusWrites.slice()")
                            check(name+"_native_play_real_clock", advancing)
                            check(name+"_one_stable_live_status_write", advancing and writes.count("正在播放")==1)
                            REPORT["metrics"][name+"_live_status_writes"] = writes
                            if tag=="video":
                                check("video_decoded_new_frames", playing["frames"] > initial["frames"])
                            screenshot(page, name+"-playing")
                            if not advancing:
                                REPORT["metrics"][name]={"initial":initial,"playing":playing,"play_click":play_click}
                                continue
                            pause_click = toggle(m, tag=="video")
                            paused = wait(page,lambda:snap(m)["paused"] and player_state("paused"),3)
                            stop0=snap(m)
                            page.wait_for_timeout(350)
                            stop1=snap(m)
                            check(name+"_native_pause_stable_clock", paused and abs(stop1["t"]-stop0["t"])<.04)
                            screenshot(page, name+"-paused")
                            seek_click = seek(m,tag=="video")
                            seek_ok = wait(page,lambda:snap(m)["paused"] and not snap(m)["seeking"] and snap(m)["t"]>2.4 and snap(m)["t"]<4.6,3)
                            after_seek=snap(m)
                            page.wait_for_timeout(200)
                            check(name+"_native_seek_stays_paused",seek_ok and abs(snap(m)["t"]-after_seek["t"])<.04 and snap(m)["paused"])
                            screenshot(page,name+"-seek")
                            full={}
                            if tag=="video":
                                full["supported"]=page.evaluate("()=>document.fullscreenEnabled")
                                if full["supported"]:
                                    native_point(m,lambda b:b["width"]-72,lambda b:b["height"]-48)
                                    full["entered"]=wait(page,lambda:page.evaluate("()=>document.fullscreenElement===document.getElementById('m')"),3)
                                    check("video_actual_native_fullscreen",full["entered"])
                                    if full["entered"]:
                                        screenshot(page,"video-fullscreen")
                                        page.keyboard.press("Escape")
                                        full["escape_exited"]=wait(page,lambda:page.evaluate("()=>!document.fullscreenElement"),1)
                                        if not full["escape_exited"]:
                                            # Headless Escape may not reach browser chrome;
                                            # use actual Chromium fullscreen-exit control.
                                            native_point(m,lambda b:b["width"]-72,lambda b:b["height"]-48)
                                        full["exited"]=wait(page,lambda:page.evaluate("()=>!document.fullscreenElement"),3)
                                        check("video_native_fullscreen_exit_preserves_pause",full["exited"] and snap(m)["paused"])
                                else:
                                    REPORT["findings"]["fullscreen_not_supported"] = True
                            else:
                                native_point(m,lambda b:b["width"]-58,lambda b:b["height"]/2)
                                check("audio_native_mute",wait(page,lambda:snap(m)["muted"],3))
                                native_point(m,lambda b:b["width"]-58,lambda b:b["height"]/2)
                                check("audio_native_unmute",wait(page,lambda:not snap(m)["muted"],3))
                            toggle(m,tag=="video")
                            eof=wait(page,lambda:snap(m)["ended"] and player_state("ended"),8)
                            ending=snap(m)
                            check(name+"_native_resume_reaches_EOF",eof and ending["paused"] and abs(ending["t"]-ending["duration"])<.06)
                            if tag=="video":
                                check("video_resume_decodes_more_frames",ending["frames"] > after_seek["frames"])
                            screenshot(page,name+"-eof")
                            REPORT["metrics"][name]={"initial":initial,"playing":playing,"paused":stop1,"seek":after_seek,"eof":ending,
                                "play_click":play_click,"pause_click":pause_click,"seek_click":seek_click,"fullscreen":full}
                        except Exception as exc:
                            REPORT["errors"].append(name+": "+safe_text(exc))
                            try: screenshot(page,name+"-exception")
                            except Exception: pass
                    # Actual local corruption and file disappearance after
                    # index/generation: browser must observe the real error,
                    # show recovery and retry the same file without autoplay.
                    for label, f in (("corrupt", corrupt),("vanished-after-page-generation",vanished)):
                        try:
                            page.goto(players[f].as_uri(),wait_until="load",timeout=6000)
                            m=page.locator("#m")
                            error=wait(page,lambda:bool(snap(m)["error"]) and player_state("error"),6)
                            failed=snap(m)
                            check(label+"_actual_decode_or_missing_error_not_playing",error and failed["paused"] and not failed["ended"] and failed["t"]==0)
                            retry=page.get_by_role("button",name="重新加载",exact=True)
                            check(label+"_actual_accessible_error_and_retry", error and retry.is_visible() and retry.is_enabled() and
                                  not m.is_visible() and page.get_by_role("status").is_visible() and "无法播放本地媒体" in page.get_by_role("status").text_content() and
                                  "浏览器不支持" in page.get_by_role("status").text_content() and
                                  "确认文件可用后重试" in page.get_by_role("status").text_content())
                            screenshot(page,label+"-actual-error")
                            # Restore only our synthetic fixture path. The
                            # product reload is triggered by real UI action.
                            shutil.copyfile(video,f)
                            if label=="corrupt":
                                with page.expect_navigation(wait_until="load",timeout=6000):
                                    retry.click()
                            else:
                                trace=[]
                                reached=False
                                for _ in range(18):
                                    trace.append(page.evaluate("document.activeElement?.id||document.activeElement?.tagName"))
                                    if page.evaluate("document.activeElement===document.getElementById('retry')"):
                                        reached=True
                                        break
                                    page.keyboard.press("Tab")
                                check("real_keyboard_reaches_retry",reached)
                                REPORT["metrics"]["retry_keyboard_trace"]=trace
                                if not reached:
                                    continue
                                screenshot(page,label+"-retry-focused")
                                with page.expect_navigation(wait_until="load",timeout=6000):
                                    page.keyboard.press("Enter")
                            resumed=wait(page,lambda:snap(m)["ready"]>=1 and snap(m)["duration"]==6 and player_state("ready"),6)
                            ready_now=snap(m)
                            check(label+"_retry_real_metadata_same_page_paused",resumed and page.url==players[f].as_uri() and
                                  ready_now["paused"] and ready_now["error"]==0 and ready_now["t"]==0 and m.is_visible() and not retry.is_visible())
                            screenshot(page,label+"-retry-ready")
                            toggle(m,True)
                            actual=wait(page,lambda:not snap(m)["paused"] and snap(m)["t"]>.35 and snap(m)["frames"]>ready_now["frames"] and player_state("playing"),5)
                            after=snap(m)
                            check(label+"_retry_actual_user_play_and_frames",actual)
                            REPORT["metrics"][label]={"failure":failed,"retry_metadata":ready_now,"retry_playing":after}
                            screenshot(page,label+"-retry-playing")
                        except Exception as exc:
                            REPORT["errors"].append(label+": "+safe_text(exc))
                    # The actual non-media item had no player file; no
                    # browser source is ever mounted for it.
                    check("non_media_still_has_no_generated_player",not unsupported_page.exists())
                    # Same ID on repeat produces the deterministic same path and
                    # overwrites prior start position; report persistent artifact.
                    again=create_local_player(Engine,ids[video.name],start_seconds=2.25)
                    REPORT["findings"]["reopen_same_path_overwrites_start"] = (again==players[video] and "currentTime=2.250" in again.read_text(encoding="utf-8"))
                    page.goto(again.as_uri(),wait_until="load",timeout=6000)
                    m=page.locator("#m")
                    check("course_resume_real_saved_timestamp_paused",wait(page,lambda:snap(m)["ready"]>=1 and snap(m)["paused"] and not snap(m)["seeking"] and abs(snap(m)["t"]-2.25)<.08 and player_state("ready"),6))
                    screenshot(page,"course-resume-at-2-25")
                except Exception as exc:
                    REPORT["errors"].append("browser test: "+safe_text(exc))
                finally:
                    ctx.close()
                    browser.close()
                    player_root=data/"learning"/"players"
                    REPORT["findings"]["player_documents_after_browser_close"] = len(list(player_root.glob("*.html")))
                    retained_local_uris = 0
                    for p in playable:
                        if players[p].is_file():
                            parsed = PageAudit()
                            parsed.feed(players[p].read_text(encoding="utf-8"))
                            retained_local_uris += int(bool(parsed.media and parsed.media[0]["src"] == p.resolve().as_uri()))
                    REPORT["findings"]["absolute_file_uris_remain_after_close"] = retained_local_uris
                    REPORT["findings"]["temporary_fixture_cleanup_by_harness_not_product"] = True
                    check("observed_browser_requests_only_owned_file_urls",bool(REPORT["network"]) and all(x["owned"] for x in REPORT["network"]) and not REPORT["findings"].get("blocked_nonowned_request_schemes"))
                    check("no_uncaught_page_script_errors",not REPORT["page_errors"])
                    check("no_hash_CSP_resource_violations",not REPORT["csp_console_errors"])
    except Exception as exc:
        REPORT["errors"].append("fixture/setup: "+safe_text(exc))

REPORT["source_after"] = source_fingerprint()
check("source_unchanged", REPORT["source_after"]==REPORT["source_before"])
write_report()
print(json.dumps({"checks_total":len(REPORT["checks"]),"checks_passed":sum(REPORT["checks"].values()),
    "errors":REPORT["errors"],"environment_blockers":REPORT["environment_blockers"]},ensure_ascii=False,indent=2),flush=True)
raise SystemExit(2 if REPORT["environment_blockers"] else 0 if all(REPORT["checks"].values()) and not REPORT["errors"] else 1)
