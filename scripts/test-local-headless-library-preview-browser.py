"""Real, isolated local Dashboard media preview. No downloads or outside media.

Requires locally available Playwright Chromium+ffmpeg. CSP and production API
authorization/range handlers are unchanged. Only original silent fixtures.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import traceback
from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/"scripts"),str(ROOT/"local-engine")]
from native_test_runtime import isolated_runtime

TOKEN="owned-r107-local-fixture"

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out",type=Path,required=True)
    p.add_argument("--chromium",type=Path)
    p.add_argument("--width",type=int,default=1440)
    p.add_argument("--height",type=int,default=900)
    p.add_argument("--theme",choices=("light","dark"),default="light")
    p.add_argument("--layout-only",action="store_true")
    p.add_argument("--timeouts",action="store_true",help="Also verify actual 15s ticket and 20s metadata deadline (layout-only profile)")
    p.add_argument("--failure-focus",action="store_true",help="Real corrupt response while native media / external control has focus (layout-only profile)")
    a=p.parse_args()
    a.out.mkdir(parents=True,exist_ok=False)
    checks={}; metrics={}; errors=[]; network=[]; external=[]; harness=[]
    def check(name,value):
        checks[name]=bool(value);print(name,checks[name],flush=True)
        if not value:raise AssertionError(name)
    def gen(*args):
        subprocess.run([shutil.which("ffmpeg") or "ffmpeg","-v","error",*args],check=True,timeout=30)
    # An initialized private runtime and a private HOME should be supplied by
    # the caller; existing server classes are used unchanged.
    with tempfile.TemporaryDirectory(prefix="galaxy-owned-library-preview-") as tmp:
        base=Path(tmp);os.environ.update(isolated_runtime(base/"runtime"))
        from headless_api import GalaxyApiServer
        from headless_media_api import HeadlessMediaApi,HeadlessMediaContext
        from headless_transcript_api import HeadlessTranscriptApi,HeadlessTranscriptContext
        from headless_service import HeadlessRuntime
        from media_library import sync_media_library,list_media_items
        from ai_workspace import transcript_path
        dl=base/"downloads";st=base/"state";pr=base/"program";data=base/"data"
        for x in (dl,st,pr,data):x.mkdir()
        video=dl/"A Owned silent geometry.mp4"; trans=dl/"B Owned transcript fixture.mp4"
        audio=dl/"C Owned silence.m4a"; broken=dl/"D Unreadable fixture.mp4"; missing=dl/"E Missing fixture.mp4"; vanished=dl/"F Vanished after indexing.mp4"
        gen("-f","lavfi","-i","testsrc2=size=240x144:rate=20","-t","6","-an","-c:v","libx264","-threads","1","-movflags","+faststart",str(video))
        gen("-f","lavfi","-i","testsrc2=size=160x96:rate=15","-t","6","-an","-c:v","libx264","-threads","1","-movflags","+faststart",str(trans))
        gen("-f","lavfi","-i","anullsrc=r=48000:cl=mono","-t","6","-c:a","aac","-movflags","+faststart",str(audio))
        broken.write_bytes(b"owned test fixture deliberately not decodable")
        missing.write_bytes(b"owned file removed after index")
        shutil.copyfile(video,vanished)
        ctx=HeadlessMediaContext(pr,st,dl)
        fixtures=(video,trans,audio,broken,missing,vanished)
        sync_media_library(ctx,[{"state":"completed","filePath":str(x),"fileName":x.name,"label":x.stem,"durationSeconds":6} for x in fixtures])
        items={r["fileName"]:r["id"] for r in list_media_items(ctx)}
        assert len(items)==6
        metrics["fixtures"]={x.name:{"bytes":x.stat().st_size,"sha256":hashlib.sha256(x.read_bytes()).hexdigest()} for x in fixtures}
        missing.unlink()
        sync_media_library(ctx,[]) # existing availability refresh, no tasks
        tctx=HeadlessTranscriptContext(pr,data,st,dl)
        transcript_path(tctx,items[trans.name]).write_text("1\n00:00:01,000 --> 00:00:04,000\nOwned first caption\n\n2\n00:00:04,000 --> 00:00:06,000\nOwned second caption\n",encoding="utf-8")
        media_api=HeadlessMediaApi(dl,context=ctx); transcript_api=HeadlessTranscriptApi(dl,context=tctx)
        transcript_api.index(items[trans.name])
        runtime=HeadlessRuntime(dl,max_queue_size=2)
        server=GalaxyApiServer(("127.0.0.1",0),runtime,TOKEN,"127.0.0.1",media_api,transcript_api)
        worker=threading.Thread(target=server.serve_forever,daemon=True);worker.start()
        origin=f"http://127.0.0.1:{server.server_port}"
        try:
          with sync_playwright() as pw:
            options={"headless":True,"args":["--disable-background-networking","--disable-sync","--disable-dev-shm-usage","--disable-extensions","--no-first-run"]}
            if a.chromium:options["executable_path"]=str(a.chromium)
            browser=pw.chromium.launch(**options)
            context=browser.new_context(viewport={"width":a.width,"height":a.height},color_scheme=a.theme,reduced_motion="reduce")
            def route_only_origin(route):
                u=urlsplit(route.request.url)
                if u.scheme=="http" and f"{u.scheme}://{u.netloc}"==origin:route.continue_()
                elif u.scheme=="data":route.continue_()
                else:
                    external.append(u.scheme+"://"+u.netloc)
                    route.abort()
            context.route("**/*",route_only_origin)
            context.add_init_script(f"""(() => {{
              if (!sessionStorage.getItem('galaxy.headless.token') && sessionStorage.getItem('galaxy.headless.pending-token')===null)
                sessionStorage.setItem('galaxy.headless.token',{json.dumps(TOKEN)});
            }})()""")
            page=context.new_page()
            page.on("pageerror",lambda e:errors.append(str(e)))
            def response(r):
                path=urlsplit(r.url).path
                if path.endswith("/playback-ticket"):
                    network.append({"kind":"ticket","mediaId":path.split("/")[-2],"status":r.status})
                elif path.startswith("/v1/media/playback/"):
                    network.append({"kind":"stream","mediaId":path.split("/")[-1],"status":r.status,
                                    "range":r.request.headers.get("range"),"contentRange":r.headers.get("content-range"),
                                    "contentLength":r.headers.get("content-length")})
            page.on("response",response)
            def wait(pred,seconds=10):
                stop=time.monotonic()+seconds
                while time.monotonic()<stop:
                    if pred():return True
                    page.wait_for_timeout(70)
                return False
            def shot(name):page.screenshot(path=str(a.out/(name+".png")))
            def row(x):return page.locator("#libraryBody tr").filter(has_text=x.stem)
            def preview(x):return row(x).locator("[data-library-preview]")
            def status():return page.locator("#libraryPreviewStatus").text_content() or ""
            def player(kind="video"):return page.locator("#libraryPreviewStage "+kind)
            def observe(m):
                return m.evaluate("""e=>({paused:e.paused,ended:e.ended,t:e.currentTime,duration:e.duration,
                    ready:e.readyState,frames:e.getVideoPlaybackQuality?.().totalVideoFrames??null,
                    width:e.videoWidth??null,height:e.videoHeight??null,controls:e.controls,seeking:e.seeking,
                    src:!!e.getAttribute('src'),volume:e.volume,muted:e.muted})""")
            def ready(kind="video"):
                m=player(kind)
                return m.count()==1 and m.evaluate("e=>e.readyState>=1")
            def open_item(x,kind="video"):
                preview(x).click()
                check("ready_"+x.name,wait(lambda:ready(kind)))
                return player(kind)
            def native_toggle(m,kind="video"):
                box=m.bounding_box()
                # Chromium's genuine media controls: left transport button
                # (controls bar above video timeline; audio centered).
                y=box["height"]-48 if kind=="video" else box["height"]/2
                m.click(position={"x":24,"y":y})
            def tickets_for(x):
                return sum(r["kind"]=="ticket" and r["mediaId"]==items[x.name] for r in network)
            try:
                page.goto(origin+"/dashboard/",wait_until="domcontentloaded",timeout=20000)
                # Use the existing skin API only for test setup; no runtime
                # CSS overrides are used, and each browser context is isolated.
                if a.theme=="dark":
                    wait(lambda:page.evaluate("()=>!!window.GalaxySkin"))
                    page.evaluate("""()=>{const g=window.GalaxySkin, p=g.presets.find(x=>x.id!=='workbench-light'&&x.surface&&x.surface.startsWith('#'));if(p)g.apply(p)}""")
                page.locator('[data-view="library"]').click()
                check("actual_six_indexed_rows",wait(lambda:page.locator("#libraryBody tr").count()==6 and preview(video).count()==1))
                check("known_missing_cannot_preview",preview(missing).is_disabled())
                check("existing_transcript_action_preserved",row(trans).locator("[data-media-transcript]").count()==1)
                check("real_fonts_and_label",preview(video).inner_text().strip()=="预览" and row(video).inner_text().find(video.stem)>=0)
                shot("01-library")
                check("preview_entry_visible_44px",preview(video).bounding_box()["height"]>=44)
                m=open_item(video)
                v0=observe(m)
                page.wait_for_timeout(250)
                v1=observe(m)
                check("metadata_not_autoplay",v0["paused"] and v1["paused"] and v1["t"]==0 and abs(v1["duration"]-6)<.05 and "已就绪" in status())
                check("real_native_controls_and_video_dimensions",v1["controls"] and [v1["width"],v1["height"]]==[240,144])
                check("actual_focus_open",page.evaluate("()=>document.activeElement.id")=="libraryPreviewTitle")
                check("panel_no_horizontal_page_overflow",page.evaluate("()=>document.documentElement.scrollWidth<=innerWidth+1"))
                if not a.layout_only:
                    m.evaluate("e=>{window.__r107HeldMedia=e}")
                    initial_tickets=tickets_for(video)
                    preview(video).click()
                    check("duplicate_same_item_preserves_session",m.evaluate("e=>e===window.__r107HeldMedia") and tickets_for(video)==initial_tickets and observe(m)["paused"])
                if a.layout_only:
                    br=m.bounding_box()
                    check("whole_player_in_actual_view_after_open",br["y"]>=0 and br["y"]+br["height"]<=a.height+1)
                shot("02-video-ready")
                if a.layout_only:
                    check("close_clickable_mobile",page.locator("#libraryPreviewClose").bounding_box()["height"]>=44)
                    native_toggle(m)
                    check("narrow_real_native_play",wait(lambda:observe(m)["t"]>.35 and not observe(m)["paused"] and status()=="正在播放"))
                    shot("03-narrow-playing")
                    native_toggle(m)
                    check("narrow_real_native_pause",wait(lambda:observe(m)["paused"] and status()=="已暂停"))
                    page.locator("#libraryPreviewClose").click()
                    check("close_mobile_return_focus",not page.locator("#libraryPreview").is_visible() and preview(video).evaluate("e=>document.activeElement===e"))
                    if a.failure_focus:
                        # Delay actual admitted corrupt bytes at the browser
                        # boundary. Use the real Tab cycle before releasing
                        # the real HTTP response; never fake MediaError.
                        stream_pattern=f"{origin}/v1/media/playback/**"
                        held=[]
                        def hold_corrupt(route):
                            result=route.fetch()
                            held.append((route,result))
                        for origin_owns_focus in (True,False):
                            held.clear()
                            page.route(stream_pattern,hold_corrupt)
                            preview(broken).click()
                            check("real_corrupt_range_held_"+str(origin_owns_focus),wait(lambda:len(held)>=1 and player().count()==1) and held[0][1].status==206)
                            if origin_owns_focus:
                                visited=[]
                                for _ in range(12):
                                    current=page.evaluate("()=>({tag:document.activeElement?.tagName,id:document.activeElement?.id})")
                                    visited.append(current)
                                    if player().evaluate("e=>document.activeElement===e"):break
                                    page.keyboard.press("Tab")
                                metrics["failure_focus_tab"]=visited
                                check("real_tab_focus_on_native_media",player().evaluate("e=>document.activeElement===e"))
                            else:
                                page.locator("#librarySearch").click()
                                check("actual_external_search_focus",page.evaluate("()=>document.activeElement.id")== "librarySearch")
                            shot("failure-focus-before-"+str(origin_owns_focus))
                            for route,result in held:
                                route.fulfill(response=result)
                            page.unroute(stream_pattern,hold_corrupt)
                            check("actual_decoder_failure_"+str(origin_owns_focus),wait(lambda:page.locator("#libraryPreviewRetry").is_visible() and "无法播放" in status()) and player().count()==0)
                            received=page.evaluate("()=>({tag:document.activeElement?.tagName,id:document.activeElement?.id})")
                            metrics["failure_focus_after_"+str(origin_owns_focus)]=received
                            shot("failure-focus-after-"+str(origin_owns_focus))
                            check("decoder_failure_focus_"+str(origin_owns_focus),received["id"]==("libraryPreviewRetry" if origin_owns_focus else "librarySearch"))
                            page.locator("#libraryPreviewClose").click()
                    if a.timeouts:
                        tpath=f"{origin}/v1/media/{items[video.name]}/playback-ticket"
                        held=[]
                        def hold_real(route):
                            response=route.fetch()
                            held.append((route,response))
                        page.route(tpath,hold_real)
                        start=time.monotonic()
                        preview(video).click()
                        check("timeout_real_ticket_held",wait(lambda:len(held)==1) and held[0][1].status==200)
                        check("actual_ticket_timeout_no_player",wait(lambda:"准备预览超时" in status(),17) and player().count()==0)
                        metrics["realTicketTimeoutSeconds"]=time.monotonic()-start
                        check("ticket_deadline_neither_instant_nor_unbounded",14.5<=metrics["realTicketTimeoutSeconds"]<=17.5)
                        try:held[0][0].fulfill(response=held[0][1])
                        except Exception:pass
                        page.wait_for_timeout(250)
                        check("timed_out_ticket_cannot_mount",player().count()==0)
                        page.unroute(tpath,hold_real);shot("04-ticket-timeout")
                        page.locator("#libraryPreviewRetry").click()
                        check("manual_retry_after_ticket_timeout",wait(lambda:ready()) and observe(player())["paused"])
                        page.locator("#libraryPreviewClose").click()
                        held.clear()
                        stream_pattern=f"{origin}/v1/media/playback/**"
                        page.route(stream_pattern,hold_real)
                        start=time.monotonic()
                        preview(video).click()
                        check("metadata_real_range_held",wait(lambda:len(held)>=1) and held[0][1].status==206)
                        for _ in range(12):
                            if player().evaluate("e=>document.activeElement===e"):break
                            page.keyboard.press("Tab")
                        check("metadata_pending_native_focus",player().evaluate("e=>document.activeElement===e"))
                        check("actual_metadata_timeout_releases_player",wait(lambda:"读取媒体信息超时" in status(),22) and player().count()==0)
                        check("metadata_timeout_focuses_retry",page.evaluate("()=>document.activeElement.id")=="libraryPreviewRetry")
                        metrics["realMetadataTimeoutSeconds"]=time.monotonic()-start
                        check("metadata_deadline_neither_instant_nor_unbounded",19.5<=metrics["realMetadataTimeoutSeconds"]<=23)
                        for route,response in held:
                            try:route.fulfill(response=response)
                            except Exception:pass
                        page.wait_for_timeout(250)
                        check("timed_out_metadata_cannot_mount",player().count()==0)
                        page.unroute(stream_pattern,hold_real);shot("05-metadata-timeout")
                        page.locator("#libraryPreviewRetry").click()
                        check("manual_retry_after_metadata_timeout",wait(lambda:ready()) and observe(player())["paused"])
                        page.keyboard.press("Escape")
                        check("actual_escape_close_returns_row",not page.locator("#libraryPreview").is_visible() and preview(video).evaluate("e=>document.activeElement===e"))
                else:
                    native_toggle(m)
                    check("actual_native_play_clock",wait(lambda:observe(m)["t"]>.5 and not observe(m)["paused"]))
                    v2=observe(m)
                    check("decoded_actual_frames_and_status",v2["frames"]>v1["frames"] and wait(lambda:status()=="正在播放"))
                    shot("03-video-playing")
                    native_toggle(m)
                    check("actual_native_pause",wait(lambda:observe(m)["paused"] and status()=="已暂停"))
                    p0=observe(m);page.wait_for_timeout(350);p1=observe(m)
                    check("paused_clock_stays_put",abs(p0["t"]-p1["t"])<.03)
                    shot("04-video-paused")
                    b=m.bounding_box()
                    m.click(position={"x":int(b["width"]*.55),"y":b["height"]-22})
                    check("actual_native_seek_while_paused",wait(lambda:observe(m)["t"]>2.6 and observe(m)["paused"] and not observe(m)["seeking"] and status()=="已暂停"))
                    seek=observe(m)
                    page.wait_for_timeout(250)
                    check("seek_does_not_autoplay",observe(m)["paused"] and abs(observe(m)["t"]-seek["t"])<.03)
                    shot("05-video-seek")
                    metrics["fullscreenSupported"]=page.evaluate("()=>document.fullscreenEnabled")
                    if metrics["fullscreenSupported"]:
                        full=m.bounding_box()
                        m.click(position={"x":full["width"]-72,"y":full["height"]-48})
                        check("native_fullscreen_if_supported",wait(lambda:page.evaluate("()=>document.fullscreenElement===document.querySelector('#libraryPreviewStage video')"),3))
                        shot("05a-fullscreen")
                        page.keyboard.press("Escape")
                        # A headless page-level Escape may not reach browser
                        # chrome. The app must not close its preview either
                        # way; if still fullscreen, use the actual exit icon.
                        check("fullscreen_escape_does_not_close_preview",m.count()==1 and observe(m)["paused"])
                        if page.evaluate("()=>!!document.fullscreenElement"):
                            full=m.bounding_box()
                            m.click(position={"x":full["width"]-72,"y":full["height"]-48})
                        check("native_fullscreen_exit_does_not_close_preview",wait(lambda:page.evaluate("()=>!document.fullscreenElement"),3) and m.count()==1 and observe(m)["paused"])
                        shot("05b-fullscreen-exit")
                    native_toggle(m)
                    check("actual_eof",wait(lambda:observe(m)["ended"] and status()=="播放完毕",8))
                    eof=observe(m)
                    check("eof_exact_duration",abs(eof["t"]-eof["duration"])<.05)
                    metrics["video"]={"ready":v1,"playing":v2,"pause":p1,"seek":seek,"eof":eof}
                    shot("06-video-eof")
                    # Keep the mounted identity while the list is refreshed.
                    m.evaluate("e=>{window.__r107HeldMedia=e}")
                    page.locator("#refreshButton").click()
                    check("refresh_keeps_player_identity",wait(lambda:preview(video).count()==1) and m.evaluate("e=>e===window.__r107HeldMedia"))
                    page.locator("#librarySearch").fill("nothing-matches-this-owned-list")
                    page.locator("#libraryFilterForm [type=submit]").click()
                    check("filter_row_redraw_keeps_preview",wait(lambda:preview(video).count()==0) and m.evaluate("e=>e===window.__r107HeldMedia"))
                    page.locator("#libraryPreviewClose").click()
                    check("close_releases_bytes_and_fallback_focus",wait(lambda:page.evaluate("()=>!window.__r107HeldMedia.isConnected&&window.__r107HeldMedia.paused&&!window.__r107HeldMedia.hasAttribute('src')")) and page.evaluate("()=>document.activeElement.id")== "librarySearch")
                    page.locator("#libraryResetButton").click()
                    check("filter_reset_rows",wait(lambda:preview(video).count()==1))
                    # Audio contains pure silence only, not protected audio.
                    am=open_item(audio,"audio");av=observe(am)
                    check("actual_audio_metadata_default_paused",av["duration"]>5.9 and av["paused"] and av["controls"])
                    native_toggle(am,"audio")
                    check("actual_audio_clock_advance",wait(lambda:observe(am)["t"]>.35 and not observe(am)["paused"] and status()=="正在播放"))
                    shot("07-audio-playing")
                    ab=am.bounding_box()
                    am.click(position={"x":ab["width"]-58,"y":ab["height"]/2})
                    check("actual_audio_mute_toggle",wait(lambda:observe(am)["muted"]))
                    am.click(position={"x":ab["width"]-58,"y":ab["height"]/2})
                    check("actual_audio_unmute_toggle",wait(lambda:not observe(am)["muted"]))
                    native_toggle(am,"audio")
                    check("actual_audio_pause",wait(lambda:observe(am)["paused"] and status()=="已暂停"))
                    page.locator("#libraryPreviewClose").click()
                    check("audio_close_returns_real_row",preview(audio).evaluate("e=>document.activeElement===e"))
                    # A file can disappear after a list was rendered. Existing
                    # admission guards must reject it even if its row was fresh.
                    vanished.unlink()
                    preview(vanished).click()
                    check("actual_file_vanished_after_index",wait(lambda:page.locator("#libraryPreviewRetry").is_visible() and "无法准备" in status()) and player().count()==0)
                    check("vanished_real_server_rejection",any(r["kind"]=="ticket" and r["mediaId"]==items[vanished.name] and r["status"]>=400 for r in network))
                    page.locator("#libraryPreviewClose").click()
                    # Actual corrupt bytes, admitted ticket but real decoder error.
                    counts=tickets_for(broken)
                    preview(broken).click()
                    check("corrupt_stream_real_error",wait(lambda:page.locator("#libraryPreviewRetry").is_visible() and "无法播放" in status()))
                    check("corrupt_has_no_playable_element",player().count()==0 and tickets_for(broken)==counts+1)
                    shot("08-corrupt-error")
                    page.wait_for_timeout(300)
                    check("no_automatic_retry",tickets_for(broken)==counts+1)
                    page.locator("#libraryPreviewRetry").click()
                    check("explicit_retry_only_once",wait(lambda:page.locator("#libraryPreviewRetry").is_visible()) and tickets_for(broken)==counts+2)
                    page.locator("#libraryPreviewClose").click()
                    # Withhold the fixture's request credential, never add or
                    # forge one. The unmodified real server must reject it.
                    tpath=f"{origin}/v1/media/{items[video.name]}/playback-ticket"
                    def no_auth(route):
                        route.continue_(headers={k:v for k,v in route.request.headers.items() if k.lower()!="authorization"})
                    page.route(tpath,no_auth)
                    preview(video).click()
                    check("real_401_actionable_no_media",wait(lambda:"认证已失效" in status()) and player().count()==0)
                    check("real_401_server_rejection",any(r["kind"]=="ticket" and r["mediaId"]==items[video.name] and r["status"]==401 for r in network))
                    shot("09-auth-rejection")
                    page.unroute(tpath,no_auth);page.locator("#libraryPreviewClose").click()
                    # Delay the real A ticket response at the browser boundary;
                    # original server auth is preserved. B must win even if
                    # A's real response arrives late, or has been aborted.
                    held=[]
                    def hold(route):
                        result=route.fetch()
                        held.append((route,result))
                    page.route(tpath,hold)
                    preview(video).click()
                    check("race_a_real_response_held",wait(lambda:len(held)==1) and held[0][1].status==200)
                    preview(trans).click()
                    check("race_b_real_media_mounted",wait(lambda:ready() and trans.stem==page.locator("#libraryPreviewName").text_content()))
                    try:held[0][0].fulfill(response=held[0][1])
                    except Exception:pass
                    page.wait_for_timeout(300)
                    check("obsolete_a_never_replaces_b",player().count()==1 and trans.stem==page.locator("#libraryPreviewName").text_content() and observe(player())["paused"])
                    page.unroute(tpath,hold);shot("10-race-latest")
                    # Actual close/ordinary navigation must release the session.
                    player().evaluate("e=>{window.__r107HeldMedia=e}")
                    page.locator('[data-ops-view="ai"]').click()
                    check("ops_navigation_releases_preview",wait(lambda:player().count()==0 and page.evaluate("()=>!window.__r107HeldMedia.isConnected&&window.__r107HeldMedia.paused")))
                    page.locator('[data-view="library"]').click()
                    check("return_library_no_hidden_preview",wait(lambda:preview(video).count()==1) and not page.locator("#libraryPreview").is_visible())
                    # Pending close invalidates a held response.
                    held.clear();page.route(tpath,hold);preview(video).click()
                    check("pending_close_real_ticket_held",wait(lambda:len(held)==1) and held[0][1].status==200)
                    page.locator("#libraryPreviewClose").click()
                    try:held[0][0].fulfill(response=held[0][1])
                    except Exception:pass
                    page.wait_for_timeout(300)
                    check("closed_pending_cannot_mount",not page.locator("#libraryPreview").is_visible() and player().count()==0)
                    page.unroute(tpath,hold)
                    held.clear();page.route(tpath,hold);preview(video).click()
                    check("pending_navigation_real_ticket_held",wait(lambda:len(held)==1) and held[0][1].status==200)
                    page.locator('[data-view="downloads"]').click()
                    try:held[0][0].fulfill(response=held[0][1])
                    except Exception:pass
                    page.wait_for_timeout(300)
                    check("view_hidden_pending_cannot_mount",not page.locator("#libraryPreview").is_visible() and player().count()==0)
                    page.unroute(tpath,hold)
                    page.locator('[data-view="library"]').click()
                    check("return_after_pending_navigation",wait(lambda:preview(video).count()==1))
                    # Timestamp autoplay and segment highlight remain real.
                    row(trans).locator("[data-media-transcript]").click()
                    seek_button=page.locator('#transcriptResults [data-transcript-seek]').first
                    check("existing_transcript_timestamp_loaded",wait(lambda:seek_button.count()==1))
                    seek_button.click()
                    tm=page.locator("#transcriptPlayerStage video")
                    check("existing_transcript_real_autoplay_seek",wait(lambda:tm.count()==1 and tm.evaluate("e=>!e.paused&&e.currentTime>1.05")))
                    check("existing_transcript_real_segment_highlight",wait(lambda:page.locator("#transcriptResults .segment.is-active").count()==1))
                    shot("11-existing-transcript-playing")
                    # Entering existing Library preview stops the old actual
                    # transcript player; generic playback never starts itself.
                    tm.evaluate("e=>{window.__r107OldTranscript=e}")
                    page.locator('[data-view="library"]').click()
                    check("library_rows_after_transcript",wait(lambda:preview(video).count()==1))
                    m=open_item(video)
                    check("one_session_no_hidden_transcript",tm.count()==0 and page.evaluate("()=>window.__r107OldTranscript.paused&&!window.__r107OldTranscript.isConnected") and observe(m)["paused"])
                    # Real credential UI change/reload: existing gate closes.
                    page.locator("#credentialsButton").click()
                    page.locator("#tokenInput").fill("owned-fixture-invalid-credential")
                    page.locator('#credentialsForm button[type="submit"]').click()
                    check("credential_context_reload_clears_preview",wait(lambda:page.locator("#libraryPreview").count()==1 and not page.locator("#libraryPreview").is_visible() and player().count()==0 and page.evaluate("()=>sessionStorage.getItem('galaxy.headless.pending-token')===null&&sessionStorage.getItem('galaxy.headless.token')==='owned-fixture-invalid-credential'")))
                    shot("12-credential-change")
                check("real_http_ranges_seen",any(r["kind"]=="stream" and r["mediaId"]==items[video.name] and r["status"]==206 and r["range"] for r in network))
                # Existing workbench connection-status polling may attempt
                # its normal separate loopback bridge at 17837. It is
                # explicitly blocked by the origin-only test route; no
                # external origin or alternate media source is permitted.
                check("only_existing_loopback_probe_blocked",all(x=="http://127.0.0.1:17837" for x in external))
                check("no_javascript_exception",not errors)
                check("no_real_download_jobs",len(runtime.list_jobs())==0 if hasattr(runtime,"list_jobs") else len(runtime.jobs)==0)
                metrics["theme"]=page.evaluate("()=>document.documentElement.dataset.gleTone")
            except BaseException as exc:
                harness.append(repr(exc));traceback.print_exc()
                try:shot("failure")
                except Exception:pass
            finally:
                browser.close()
        finally:
            server.shutdown();server.server_close();worker.join(timeout=4);runtime.stop()
    (a.out/"report.json").write_text(json.dumps({"viewport":[a.width,a.height],"theme":a.theme,"checks":checks,"metrics":metrics,"network":network,"externalBlocked":external,"pageErrors":errors,"failure":harness},ensure_ascii=False,indent=2),encoding="utf-8")
    print(sum(checks.values()),"/",len(checks),harness,errors,flush=True)
    assert checks and all(checks.values()) and not harness and not errors

if __name__=="__main__":main()
