"""Real local Chinese Library UI, fixture-only production API and Chromium."""
from __future__ import annotations
import argparse,json,os,re,subprocess,sys,tempfile,threading,time,traceback
from pathlib import Path
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright
from PIL import Image
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/"scripts"),str(ROOT/"local-engine")]
from native_test_runtime import isolated_runtime

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--chromium",type=Path);p.add_argument("--out",type=Path,required=True)
    p.add_argument("--baseline",action="store_true");p.add_argument("--width",type=int,default=1440);p.add_argument("--height",type=int,default=900)
    p.add_argument("--layout-only",action="store_true");p.add_argument("--theme",choices=("light","dark"),default="light")
    a=p.parse_args();a.out.mkdir(parents=True,exist_ok=False)
    checks={}; observed={}; failures=[]; errors=[]; blocked=[]
    def check(k,v):checks[k]=bool(v);print(k,checks[k],flush=True)
    with tempfile.TemporaryDirectory(prefix="owned-library-zh-") as tmp:
        d=Path(tmp);os.environ.update(isolated_runtime(d/"runtime"))
        from headless_api import GalaxyApiServer
        from headless_media_api import HeadlessMediaApi,HeadlessMediaContext
        from headless_service import HeadlessRuntime
        from media_library import sync_media_library
        dl=d/"downloads";st=d/"state";pr=d/"program"
        for x in (dl,st,pr):x.mkdir()
        v=dl/"Available.mp4";au=dl/"Missing.m4a";im=dl/"Transcript.png";other=dl/"Page 1.txt";gone=dl/"Gone file.mp4"
        subprocess.run(["ffmpeg","-v","error","-f","lavfi","-i","testsrc2=size=160x96:rate=20","-t","3","-an","-c:v","libx264","-threads","1","-movflags","+faststart",str(v)],check=True,timeout=20)
        subprocess.run(["ffmpeg","-v","error","-f","lavfi","-i","anullsrc=r=48000:cl=mono","-t","3","-c:a","aac",str(au)],check=True,timeout=20)
        Image.new("RGB",(8,8),(12,100,190)).save(im);other.write_text("Self-created test data");gone.write_bytes(b"self created file")
        rows=[]
        for i,x in enumerate((v,au,im,other,gone)):
            rows.append({"state":"completed","filePath":str(x),"fileName":x.name,"label":x.stem,"durationSeconds":3 if x in (v,au) else 0,"sourceUrl":"https://available.example.invalid/owned-fixture","finishedAt":f"2026-12-25T12:0{9-i}:00Z"})
        for i in range(48):
            x=dl/f"Owned filler {i:02}.txt";x.write_text("fixture only");rows.append({"state":"completed","filePath":str(x),"fileName":x.name,"label":x.stem,"finishedAt":f"2026-01-01T10:{i:02}:00Z"})
        ctx=HeadlessMediaContext(pr,st,dl);assert sync_media_library(ctx,rows)==53
        gone.unlink();sync_media_library(ctx,[])
        token="owned-r107-zh-test"
        api=HeadlessMediaApi(dl,context=ctx);runtime=HeadlessRuntime(dl,max_queue_size=2)
        srv=GalaxyApiServer(("127.0.0.1",0),runtime,token,"127.0.0.1",api)
        th=threading.Thread(target=srv.serve_forever,daemon=True);th.start()
        origin=f"http://127.0.0.1:{srv.server_port}"
        try:
          with sync_playwright() as w:
            options={"headless":True,"args":["--disable-background-networking","--disable-sync","--disable-dev-shm-usage","--disable-extensions"]}
            if a.chromium:options["executable_path"]=str(a.chromium)
            browser=w.chromium.launch(**options)
            c=browser.new_context(viewport={"width":a.width,"height":a.height},color_scheme=a.theme,reduced_motion="reduce")
            def route_origin(route):
                u=urlsplit(route.request.url)
                if f"{u.scheme}://{u.netloc}"==origin:route.continue_()
                elif u.scheme=="data":route.continue_()
                else:blocked.append(u.scheme+"://"+u.netloc);route.abort()
            c.route("**/*",route_origin)
            c.add_init_script(f"sessionStorage.setItem('galaxy.headless.token',{json.dumps(token)})")
            page=c.new_page();page.on("pageerror",lambda e:errors.append(str(e)))
            def wait(fn,limit=8):
                end=time.monotonic()+limit
                while time.monotonic()<end:
                    try:
                        if fn():return True
                    except Exception:pass
                    page.wait_for_timeout(60)
                return False
            def txt(sel):return (page.locator(sel).text_content() or "").strip()
            def row(x):return page.locator("#libraryBody tr").filter(has=page.locator(".title-secondary",has_text=x.name))
            def label(x,sel):return (row(x).locator(sel).text_content() or "").strip()
            def capture(name):page.screenshot(path=str(a.out/(name+".png")))
            def rows_count(n):return page.locator("#libraryBody tr .title-primary").count()==n
            def goto_library():
                page.locator('[data-view="library"]').click()
                assert wait(lambda:rows_count(50))
            def apply():page.locator("#libraryFilterForm [type=submit]").click()
            try:
                page.goto(origin+"/dashboard/",wait_until="domcontentloaded",timeout=20000)
                if a.theme=="dark":
                    assert wait(lambda:page.evaluate("()=>!!window.GalaxySkin"))
                    page.evaluate("""()=>{const g=window.GalaxySkin,p=g.presets.find(x=>x.id!=='workbench-light'&&x.surface&&x.surface.startsWith('#'));if(p)g.apply(p)}""")
                goto_library()
                check("actual_requested_skin",page.evaluate("()=>document.documentElement.dataset.gleTone")==a.theme)
                check("html_zh_CN",page.evaluate("()=>document.documentElement.lang")=="zh-CN")
                check("real_53_items_50_first_page",txt("#libraryTotal")=="53" and rows_count(50))
                observed["page1"]={"count":txt("#libraryCount"),"page":txt("#libraryPageLabel"),
                    "types":[label(x,".media-type") for x in (v,au,im,other)],
                    "available":label(v,".availability"),"missing":label(gone,".availability"),
                    "transcript":label(v,"[data-media-transcript]")}
                check("localized_page_count",observed["page1"]["count"]=="当前页 50 项")
                check("localized_page_number",observed["page1"]["page"]=="第 1 页")
                check("all_four_types_localized",observed["page1"]["types"]==["视频","音频","图片","其他"])
                check("localized_availability",observed["page1"]["available"]=="可用" and observed["page1"]["missing"]=="缺失")
                check("localized_transcript_action",observed["page1"]["transcript"]=="查看转写")
                observed["badgeLines"]=page.locator("#libraryBody .media-type, #libraryBody .availability").evaluate_all("""nodes=>nodes.map(node=>{const r=document.createRange();r.selectNodeContents(node);return {text:node.textContent,lines:new Set(Array.from(r.getClientRects()).map(rect=>Math.round(rect.top))).size};})""")
                check("localized_badges_stay_horizontal",bool(observed["badgeLines"]) and all(b["lines"]==1 for b in observed["badgeLines"]))
                check("table_scroll_remains_inside_document",page.evaluate("()=>document.documentElement.scrollWidth<=innerWidth+1"))
                observed["libraryContrast"]=page.locator("#libraryBody .numeric,#libraryBody .media-type,#libraryBody .availability,#libraryBody [data-media-transcript]").evaluate_all("""nodes=>{
                  const canvas=document.createElement("canvas");canvas.width=canvas.height=1;const ctx=canvas.getContext("2d",{willReadFrequently:true});
                  const rgba=s=>{if(!CSS.supports("color",s))throw new Error("Unsupported computed color: "+s);ctx.clearRect(0,0,1,1);ctx.fillStyle=s;ctx.fillRect(0,0,1,1);const v=ctx.getImageData(0,0,1,1).data;return [v[0],v[1],v[2],v[3]/255]};
                  const over=(a,b)=>[0,1,2].map(i=>a[i]*a[3]+b[i]*(1-a[3])).concat(1);
                  const light=c=>c.slice(0,3).map(x=>{let y=x/255;return y<=.04045?y/12.92:((y+.055)/1.055)**2.4}).reduce((s,x,i)=>s+x*[.2126,.7152,.0722][i],0);
                  return nodes.map(n=>{let layers=[];for(let x=n;x;x=x.parentElement)layers.push(rgba(getComputedStyle(x).backgroundColor));let bg=[255,255,255,1];for(const c of layers.reverse())bg=over(c,bg);
                  let fg=over(rgba(getComputedStyle(n).color),bg),a=light(fg),b=light(bg);return {kind:n.className,text:n.textContent,fg,bg,ratio:(Math.max(a,b)+.05)/(Math.min(a,b)+.05)}});
                }""")
                check("library_text_contrast_4_5",bool(observed["libraryContrast"]) and all(x["ratio"]>=4.5 for x in observed["libraryContrast"]))
                check("real_user_titles_names_sources_unchanged",all(label(x,".title-primary")==x.stem and label(x,".title-secondary")==x.name and row(x).locator("td").nth(4).text_content().strip()=="available.example.invalid" for x in (v,au,im,other,gone)))
                check("machine_types_and_admission_unchanged",row(v).locator("[data-library-preview]").get_attribute("data-library-media-type")=="video" and row(au).locator("[data-library-preview]").get_attribute("data-library-media-type")=="audio" and row(gone).locator("[data-library-preview]").is_disabled() and row(im).locator("[data-library-preview]").count()==0 and row(other).locator("[data-library-preview]").count()==0)
                capture("01-first-page")
                row(v).locator("[data-library-preview]").click()
                m=page.locator("#libraryPreviewStage video")
                check("preview_original_english_title_preserved",wait(lambda:m.count()==1 and m.evaluate("e=>e.readyState>=1")) and txt("#libraryPreviewName")=="Available" and "已就绪" in txt("#libraryPreviewStatus"))
                check("preview_still_paused_and_3s",m.evaluate("e=>e.paused&&e.currentTime===0&&e.duration===3"))
                b=m.bounding_box();m.click(position={"x":24,"y":b["height"]-48})
                check("real_preview_native_play_after_localization",wait(lambda:m.evaluate("e=>!e.paused&&e.currentTime>.25") and txt("#libraryPreviewStatus")=="正在播放"))
                capture("02-preview-title-original")
                page.locator("#libraryPreviewClose").click()
                check("close_returns_original_row",row(v).locator("[data-library-preview]").evaluate("e=>document.activeElement===e"))
                check("document_no_horizontal_overflow",page.evaluate("()=>document.documentElement.scrollWidth<=innerWidth+1"))
                if not a.layout_only:
                    page.locator("#libraryNextButton").click()
                    assert wait(lambda:rows_count(3))
                    observed["page2"]={"count":txt("#libraryCount"),"page":txt("#libraryPageLabel")}
                    check("actual_page2_localized",observed["page2"]=={"count":"当前页 3 项","page":"第 2 页"} and page.locator("#libraryNextButton").is_disabled())
                    capture("03-second-page")
                    page.locator("#libraryPrevButton").click();assert wait(lambda:rows_count(50))
                    check("previous_page_localized",txt("#libraryPageLabel")=="第 1 页")
                    page.locator("#libraryType").select_option("video");apply();assert wait(lambda:rows_count(2))
                    check("filter_machine_value_preserved",page.locator("#libraryType").input_value()=="video" and page.locator("#libraryBody .media-type").all_text_contents()==["视频","视频"])
                    capture("04-video-filter")
                    page.locator("#librarySearch").fill("no owned result");apply()
                    assert wait(lambda:page.locator("#libraryBody .empty").count()==1 and "Loading" not in txt("#libraryBody") and "正在读取" not in txt("#libraryBody"))
                    observed["empty"]=txt("#libraryBody")
                    check("localized_empty_state",observed["empty"]=="没有匹配的媒体项目。" and txt("#libraryCount")=="当前页 0 项")
                    capture("05-empty")
                    path=re.compile(re.escape(origin)+r"/v1/media\?.+")
                    held=[]
                    def hold_response(route):held.append((route,route.fetch()))
                    page.route(path,hold_response)
                    page.locator("#libraryResetButton").click();assert wait(lambda:len(held)==1)
                    observed["loading"]=txt("#libraryBody")
                    check("actual_loading_localized",observed["loading"]=="正在读取媒体库…")
                    capture("06-loading")
                    held[0][0].fulfill(response=held[0][1]);page.unroute(path,hold_response);assert wait(lambda:rows_count(50))
                    def abort_list(route):route.abort()
                    page.route(path,abort_list);apply()
                    assert wait(lambda:page.locator("#errorNotice").is_visible() and page.locator("#libraryBody .empty").count()==1)
                    observed["load_error"]={"body":txt("#libraryBody"),"notice":txt("#errorText")}
                    check("localized_transport_failure",observed["load_error"]=={"body":"媒体库暂不可用。","notice":"读取媒体库失败，请检查本机连接后重试。"})
                    capture("07-load-error")
                    page.unroute(path,abort_list);page.locator("#retryButton").click();assert wait(lambda:rows_count(50))
                    def abort_sync(route):route.abort()
                    spath=origin+"/v1/media/sync";page.route(spath,abort_sync)
                    page.locator("#librarySyncButton").click()
                    assert wait(lambda:page.locator("#errorNotice").is_visible() and page.locator("#librarySyncButton").is_enabled())
                    observed["sync_error"]=txt("#errorText")
                    check("localized_sync_failure",observed["sync_error"]=="同步媒体库失败，请检查本机连接后重试。")
                    capture("08-sync-error");page.unroute(spath,abort_sync)
                    page.locator("#librarySyncButton").click();assert wait(lambda:rows_count(50) and not page.locator("#errorNotice").is_visible())
                    check("actual_sync_success_still_works",txt("#libraryTotal")=="53")
                    def withhold_token(route):route.continue_(headers={k:v for k,v in route.request.headers.items() if k.lower()!="authorization"})
                    page.route(path,withhold_token);apply()
                    assert wait(lambda:page.locator("#errorNotice").is_visible() and page.locator("#credentialsPanel").is_visible())
                    observed["auth_error"]={"body":txt("#libraryBody"),"notice":txt("#errorText"),"connection":txt("#connectionLabel")}
                    check("real_401_chinese_and_auth_gate_intact",observed["auth_error"]=={"body":"媒体库暂不可用。","notice":"连接认证已失效，请重新连接后重试。","connection":"需要凭证"})
                    capture("09-auth-error");page.unroute(path,withhold_token)
                check("no_external_network_connected",all(x=="http://127.0.0.1:17837" for x in blocked))
                check("no_real_jobs_or_js_exception",len(runtime.list_jobs())==0 and not errors)
            except Exception as exc:
                failures.append(repr(exc));traceback.print_exc();capture("failure")
            finally:browser.close()
        finally:srv.shutdown();srv.server_close();th.join(timeout=4);runtime.stop()
    (a.out/"report.json").write_text(json.dumps({"baseline":a.baseline,"theme":a.theme,"viewport":[a.width,a.height],"checks":checks,"observed":observed,"failures":failures,"errors":errors,"blocked":blocked},ensure_ascii=False,indent=2))
    print(sum(checks.values()),"/",len(checks),failures,errors,flush=True)
    if a.baseline:
        assert not failures and not errors and not checks.get("all_four_types_localized",True) and not checks.get("localized_availability",True)
    else:assert checks and all(checks.values()) and not failures and not errors

if __name__=="__main__":main()
