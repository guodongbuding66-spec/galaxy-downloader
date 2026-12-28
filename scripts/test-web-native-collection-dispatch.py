"""Real frozen browser UI -> local native bridge admission payload audit.
Only owned parser metadata, browser-observed UI and intercepted status/400
receipts. No real native engine, media download, external continuation,
credentials or success synthesis. This is not native desktop acceptance.
"""
from __future__ import annotations
import argparse,hashlib,io,json,os,re,subprocess,time,traceback,wave
from pathlib import Path
from urllib.parse import parse_qs,urlsplit

BILI="https://www.bilibili.com/video/BV1R143OWNED/"
GENERIC="https://r143-fixtures.example.invalid/article"
ORDINARY="https://r143-fixtures.example.invalid/ordinary"
CDN="https://r143-fixtures.example.invalid"
P1="Owned P1 Red";P2="Owned P2 Green";COLLECTION="Owned native scope"
CASES={"ordinary":(ORDINARY,"generic",False),"bili-p2":(BILI,"bili",True),"nonbili-p2":(GENERIC,"generic",True)}
BASE={"ok":True,"version":"1.7.0","bridgeProtocol":5,"queueCapacity":25,"queueLength":0,"queuedJobs":[],"ffmpegReady":True,"ytDlpReady":True,"batchDownloadReady":True,"busy":False,"state":"ready","status":"Ready","detail":"OWNED-NATIVE-READY","progress":0}
OBSERVE="""(()=>{const hits=[];Object.defineProperty(window,'__r143NativeClicks',{value:()=>hits.slice()});document.addEventListener('click',e=>{const b=e.target instanceof Element?e.target.closest('button'):null;if(b)hits.push({trusted:e.isTrusted,name:b.getAttribute('aria-label')||b.textContent.trim(),at:performance.now()})},true)})();"""
def sha(b):return hashlib.sha256(b).hexdigest()
def identity(p):return dict(zip(("commit","tree"),subprocess.check_output(["git","-C",str(p),"rev-parse","HEAD","HEAD^{tree}"],text=True).splitlines()),cleanTracked=not subprocess.check_output(["git","-C",str(p),"status","--porcelain","--untracked-files=no"]))
def metadata(case):
    source,platform,multipart=CASES[case]
    def track(i):return {"duration":3,"videoAudioMode":"separate","downloadVideoUrl":f"{CDN}/p{i}.mp4","downloadAudioUrl":f"{CDN}/p{i}.wav"}
    data={"url":source,"platform":platform,"kind":"picker" if multipart else "video","noteType":"video",
          "title":COLLECTION if multipart else "Owned ordinary result",**track(1),"mediaActions":{"video":"merge-then-download","audio":"direct-download"}}
    if multipart:data.update(isMultiPart=True,currentPage=1,pages=[{"page":i,"cid":f"owned-cid-{i}","part":title,**track(i)} for i,title in ((1,P1),(2,P2))])
    return {"success":True,"data":data}
def make_silence():
    b=io.BytesIO()
    with wave.open(b,"wb") as w:w.setnchannels(1);w.setsampwidth(2);w.setframerate(8000);w.writeframes(b"\0"*48000)
    return b.getvalue()

def run(a):
    source=a.source.resolve();dist=source/"dist/client";before=identity(source)
    assert before=={"commit":a.expect_commit,"tree":a.expect_tree,"cleanTracked":True},before
    info=json.loads((dist/"build-info.json").read_text());assert info["commit"]==before["commit"] and info["tree"]==before["tree"] and info["trackedChanges"] is False
    origin=a.origin.rstrip("/");u=urlsplit(origin);assert u.scheme=="http" and u.hostname in ("127.0.0.1","localhost") and u.port and not u.path and not u.query and not u.fragment and not u.username and not u.password
    assets={"/"+p.relative_to(dist).as_posix():p for p in dist.rglob("*") if p.is_file()}
    chunks=[(n,p) for n,p in assets.items() if n.startswith("/assets/") and n.endswith(".js") and "浏览器备用下载".encode() in p.read_bytes()]
    assert len(chunks)==1;chunk_path,chunk=chunks[0];chunk_sha=sha(chunk.read_bytes());build_sha=sha((dist/"build-info.json").read_bytes())
    product=("AdvancedDownloadOptions.tsx","LocalEngineDownloadCard.tsx","collection-download-scope.ts","VideoResultPanel.tsx","SinglePartButtons.tsx")
    out=a.out.resolve();out.mkdir(parents=True,exist_ok=False);report={"scope":__doc__,"sourceBefore":before,"build":info,"buildInfoSha256":build_sha,
        "servedChunk":{"path":chunk_path,"sha256":chunk_sha},"productBlobs":{name:sha((source/"src/components/downloader"/name).read_bytes()) for name in product},
        "checks":{},"cases":{},"viewport":[a.width,a.height],"passed":False}
    payload_cors={"Access-Control-Allow-Origin":"*","Access-Control-Allow-Methods":"GET,HEAD,OPTIONS","Access-Control-Allow-Headers":"*","Cache-Control":"no-store"}
    bridge_cors={"Access-Control-Allow-Origin":origin,"Access-Control-Allow-Methods":"GET,POST,OPTIONS","Access-Control-Allow-Headers":"content-type","Access-Control-Allow-Private-Network":"true","Cache-Control":"no-store"}
    pcm=make_silence()
    def ck(case,k,v):
        name=case+"/"+k;assert name not in report["checks"];report["checks"][name]=bool(v);print("PASS" if v else "FAIL",name,flush=True);return bool(v)
    def req(case,k,v):
        if not ck(case,k,v):raise AssertionError("precondition: "+case+"/"+k)
    os.environ.update({k:"http://127.0.0.1:9" for k in ("HTTP_PROXY","HTTPS_PROXY","ALL_PROXY","http_proxy","https_proxy","all_proxy")})
    os.environ.update(NO_PROXY="127.0.0.1,localhost",no_proxy="127.0.0.1,localhost")
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        opt={"headless":True,"chromium_sandbox":True,"args":["--disable-dev-shm-usage","--disable-background-networking","--disable-component-update","--disable-domain-reliability","--no-first-run","--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE 127.0.0.1","--proxy-server=http://127.0.0.1:9","--proxy-bypass-list=<-loopback>;"+u.netloc]}
        if a.chromium:opt["executable_path"]=str(a.chromium.resolve())
        browser=pw.chromium.launch(**opt);report["browserVersion"]=browser.version
        try:
            for case,(case_source,_platform,multipart) in CASES.items():
                scene={k:[] for k in ("continued","parser","bridgeStatus","bridgePreflight","nativePosts","optional","blocked","preview","cdp","navigation","screens","pageErrors","downloads")}
                report["cases"][case]=scene;phase=["setup"];ctx=browser.new_context(viewport={"width":a.width,"height":a.height},locale="zh-CN",service_workers="block",accept_downloads=False,reduced_motion="reduce")
                ctx.add_init_script(OBSERVE);page=ctx.new_page();page.set_default_timeout(15000);responses=[]
                def route(rr):
                    q=rr.request;url=urlsplit(q.url);host=f"{url.scheme}://{url.netloc}";method=q.method;query=parse_qs(url.query);r={"origin":host,"path":url.path,"method":method,"phase":phase[0],"resource":q.resource_type}
                    if host==origin and method in ("GET","HEAD") and (url.path=="/zh" or url.path in assets) and not url.path.startswith("/api/"):
                        scene["continued"].append(r);return rr.continue_()
                    if url.hostname in ("127.0.0.1","localhost") and url.port==17836 and url.scheme=="http" and not url.query and not url.fragment and not url.username and not url.password:
                        if url.path in ("/status","/download") and method=="OPTIONS":
                            scene["bridgePreflight"].append(r);return rr.fulfill(status=204,headers=bridge_cors)
                        if url.path=="/status" and method=="GET":
                            scene["bridgeStatus"].append(r);return rr.fulfill(json=BASE,headers=bridge_cors)
                        if url.path=="/download" and method=="POST":
                            # Actual browser-generated body, rejected before any native job.
                            try:body=q.post_data_json
                            except Exception:body=None
                            scene["nativePosts"].append({**r,"body":body,"status":400,"forwarded":False})
                            return rr.fulfill(status=400,json={"ok":False,"accepted":False,"code":"BAD_REQUEST","message":"OWNED TEST REJECTED - no engine or download"},headers=bridge_cors)
                    if ((host==origin and url.path in ("/api/web-document","/api/local-parse","/api/parse")) or (host=="https://downloader-api.bhwa233.com" and url.path=="/api/parse")):
                        if method=="GET" and query.get("url")==[case_source]:
                            scene["parser"].append({**r,"fixture":True});return rr.fulfill(json=metadata(case),headers=payload_cors)
                        if method=="OPTIONS":scene["parser"].append({**r,"fixture":False});return rr.fulfill(status=204,headers=payload_cors)
                    if q.url in (f"{CDN}/p1.wav",f"{CDN}/p2.wav") and method in ("GET","HEAD"):
                        # Tiny synthetic silent audio only if actual selection starts preview.
                        scene["preview"].append(r);return rr.fulfill(status=200,headers={**payload_cors,"Content-Type":"audio/wav","Content-Length":str(len(pcm))},body=pcm if method=="GET" else b"")
                    if url.path=="/api/play" and method in ("GET","HEAD","OPTIONS"):
                        scene["preview"].append(r);return rr.abort()
                    if host==origin and url.path=="/api/site-stats" and method=="POST" and phase[0]=="parse" and q.post_data is None and not urlduplicate(scene):
                        scene["optional"].append({**r,"bodyAbsent":True,"forwarded":False});return rr.abort()
                    if ((host==origin and url.path=="/api/site-stats" and method=="GET") or
                        (url.hostname in ("127.0.0.1","localhost") and url.port in (17836,17837) and url.path in ("/status","/health") and method=="GET")):
                        scene["optional"].append(r);return rr.abort()
                    scene["blocked"].append(r);return rr.abort()
                def urlduplicate(s):return any(x["method"]=="POST" for x in s["optional"])
                ctx.route("**/*",route)
                cdp=ctx.new_cdp_session(page);cdp.send("Network.enable");cdp.send("Page.enable")
                cdp.on("Network.requestWillBeSent",lambda e:scene["cdp"].append({"url":e["request"]["url"],"method":e["request"]["method"]}))
                cdp.on("Page.frameRequestedNavigation",lambda e:scene["navigation"].append({"url":e.get("url"),"reason":e.get("reason")}))
                page.on("pageerror",lambda e:scene["pageErrors"].append(str(e)))
                page.on("download",lambda d:scene["downloads"].append(d.suggested_filename))
                def response(r):
                    if r.url==origin+chunk_path:responses.append(r)
                page.on("response",response)
                def shot(label):
                    p=out/f"{case}-{label}.png";page.screenshot(path=str(p),timeout=12000);scene["screens"].append(p.name)
                def hit(loc):
                    # Collection rows use CSS content-visibility:auto. A
                    # first scroll can materialize the row only on a later
                    # rendering frame; the immediate first rect/hit may
                    # therefore be stale. Keep the original physical center
                    # hit gate, require two stable real samples, and preserve
                    # every actual geometry observation (no forced click).
                    loc.scroll_into_view_if_needed()
                    samples=[];entry={"samples":samples}
                    scene.setdefault("hitProbes",[]).append(entry)
                    deadline=time.monotonic()+4
                    stable=0;prior=None
                    while time.monotonic()<deadline:
                        sample=loc.evaluate("""e=>{const r=e.getBoundingClientRect();const x=r.x+r.width/2,y=r.y+r.height/2;const h=document.elementFromPoint(x,y);const ok=r.width>0&&r.height>0&&x>=0&&x<innerWidth&&y>=0&&y<innerHeight&&!!h&&(h===e||e.contains(h));return {ok,rect:[r.x,r.y,r.width,r.height],center:[x,y],viewport:[innerWidth,innerHeight],target:e.getAttribute('aria-label')||e.textContent.trim(),hit:h?{tag:h.tagName,aria:h.getAttribute('aria-label'),text:(h.textContent||'').trim().slice(0,60)}:null}}""")
                        samples.append(sample)
                        if sample["ok"] and prior is not None and all(abs(x-y)<1 for x,y in zip(sample["rect"],prior)):
                            stable+=1
                        else:stable=1 if sample["ok"] else 0
                        prior=sample["rect"] if sample["ok"] else None
                        if stable>=2:
                            entry["stableCenterHit"]=True
                            return True
                        # Re-check scroll only after initial render, since a
                        # materialized intrinsic row can move its target.
                        if len(samples) in (3,10):loc.scroll_into_view_if_needed()
                        page.wait_for_timeout(70)
                    entry["stableCenterHit"]=False
                    return False
                def enabled_visible(loc):
                    return [i for i in range(loc.count()) if loc.nth(i).is_visible() and loc.nth(i).is_enabled()]
                try:
                    build=ctx.request.get(origin+"/build-info.json",max_redirects=0,timeout=10000)
                    req(case,"exact_served_build",build.status==200 and build.json()==info and sha(build.body())==build_sha)
                    page.goto(origin+"/zh",wait_until="domcontentloaded",timeout=40000);phase[0]="parse"
                    inp=page.locator("#url");inp.fill(case_source);page.locator("form").filter(has=inp).locator("button[type=submit]").click()
                    backup=page.get_by_role("button",name="浏览器备用下载",exact=True);backup.wait_for(state="visible",timeout=35000)
                    req(case,"real_parser_fixture_and_browser_control",backup.count()==1 and backup.is_enabled() and len([x for x in scene["parser"] if x.get("fixture")])==1)
                    title=page.locator("[data-result-title]");phase[0]="selection"
                    if multipart:
                        select=page.get_by_role("button",name="播放音频: "+P2,exact=True);req(case,"real_P2_control_visible_enabled",select.count()==1 and select.is_enabled() and hit(select))
                        row=page.locator('[aria-current="true"]').filter(has=select);req(case,"not_initially_P2",row.count()==0)
                        select.click();row.wait_for(state="visible",timeout=8000)
                        req(case,"actual_P2_selected_and_trusted_click",row.count()==1 and P2 in row.inner_text() and any(x["trusted"] and x["name"]=="播放音频: "+P2 for x in page.evaluate("window.__r143NativeClicks()")))
                    expected_title=COLLECTION+" · "+P2 if multipart else "Owned ordinary result"
                    page.wait_for_function('(s)=>document.querySelector("[data-result-title]")?.textContent===s',arg=expected_title,timeout=8000)
                    req(case,"actual_result_title_exact",title.inner_text()==expected_title)
                    req(case,"real_scope_bundle_bytes",any(r.status==200 and sha(r.body())==chunk_sha for r in responses))
                    req(case,"selected_browser_backup_physically_available",backup.is_enabled() and hit(backup));shot("selected-browser-control")
                    heading=page.locator("[data-local-engine-heading]");launch=page.get_by_role("button",name=re.compile("^(下载最终成品|加入下载队列)$"))
                    modes=page.get_by_role("button",name=re.compile("^(当前一项|整个合集|选择部分)$"))
                    phase[0]="native"
                    if case=="nonbili-p2":
                        # If a buggy native card still exists, require the
                        # connected fixture and actually test its live action.
                        # A hidden/inapplicable card need not poll status, but
                        # an eligible old card may still be loading. Wait past
                        # the real polling interval before judging its state.
                        page.wait_for_timeout(2800)
                        available=enabled_visible(launch);modeidx=enabled_visible(modes)
                        if available:
                            page.locator("[data-local-engine-connection]").filter(has_text="已连接").wait_for(state="visible",timeout=16000)
                        scene["actualNativeControls"]={"headingCount":heading.count(),"launch":launch.count(),"enabledVisibleLaunch":available,"enabledVisibleModes":modeidx}
                        ck(case,"actual_selected_nonbili_has_no_dispatch_or_parent_collection_control",not available and not modeidx)
                        if available:
                            item=launch.nth(available[0]);req(case,"unexpected_native_launch_hit_test",hit(item));shot("wrong-native-control");item.click()
                            page.wait_for_timeout(1600)
                        else:page.wait_for_timeout(800)
                        ck(case,"selected_nonbili_no_native_post",not scene["nativePosts"])
                        shot("unavailable-native")
                    else:
                        page.locator("[data-local-engine-connection]").filter(has_text="已连接").wait_for(state="visible",timeout=18000)
                        req(case,"real_widget_connected_to_owned_status_fixture",heading.count()==1 and heading.is_visible() and len(scene["bridgeStatus"])>=1)
                        req(case,"actual_native_launch_physically_available",launch.count()==1 and launch.is_enabled() and hit(launch))
                        if multipart:
                            single=page.get_by_role("button",name="当前一项",exact=True)
                            ck(case,"actual_default_current_item_mode",single.count()==1 and single.get_attribute("aria-pressed")=="true" and modes.count()==3)
                        else:ck(case,"ordinary_has_no_collection_controls",modes.count()==0)
                        shot("native-before");launch.click()
                        deadline=time.monotonic()+5
                        while not scene["nativePosts"] and time.monotonic()<deadline:page.wait_for_timeout(100)
                        posts=scene["nativePosts"];req(case,"exactly_one_actual_native_POST_rejected",len(posts)==1 and posts[0]["status"]==400 and posts[0]["forwarded"] is False and isinstance(posts[0]["body"],dict))
                        body=posts[0]["body"];scene["actualPost"]=body
                        ck(case,"actual_native_source_is_selected",body.get("sourceUrl")== (BILI+"?p=2" if multipart else ORDINARY))
                        ck(case,"actual_native_title_and_scope_exact",body.get("displayTitle")==(P2 if multipart else "Owned ordinary result") and body.get("collectionMode")==("selected" if multipart else "single") and (body.get("selectedItems")==[2] if multipart else body.get("selectedItems") in (None,[])) and body.get("playlist") is False)
                        ck(case,"real_native_click_trusted",any(x["trusted"] and x["name"]=="下载最终成品" for x in page.evaluate("window.__r143NativeClicks()")))
                        card=heading.locator("xpath=ancestor::section[1]")
                        alert=card.locator('[role="alert"][data-status-tone="error"]');alert.wait_for(state="visible",timeout=8000)
                        ck(case,"fixture_rejection_visible_not_fake_success",alert.count()==1 and alert.is_visible() and
                           "OWNED TEST REJECTED" in alert.inner_text() and "任务已发送到" not in card.inner_text())
                        page.wait_for_timeout(300);shot("native-rejected")
                except BaseException as exc:
                    scene["exception"]=repr(exc);scene["traceback"]=traceback.format_exc();print(scene["traceback"],flush=True)
                    try:shot("exception")
                    except Exception:pass
                finally:
                    try:scene["clicks"]=page.evaluate("window.__r143NativeClicks()")
                    except Exception as exc:scene["clickReadError"]=repr(exc)
                    ck(case,"no_actual_external_navigation_or_native_deeplink",not any(str(x.get("url","")).startswith("galaxy-downloader:") for x in scene["navigation"]+scene["cdp"]))
                    ck(case,"only_actual_continuations_frozen_owned_assets",all(x["origin"]==origin and (x["path"]=="/zh" or x["path"] in assets) and x["method"] in ("GET","HEAD") for x in scene["continued"]))
                    ck(case,"no_nonfixture_mutating_attempt",not any(x["method"] not in ("GET","HEAD","OPTIONS") for x in scene["blocked"]))
                    ck(case,"no_download_events_or_page_errors",not scene["downloads"] and not scene["pageErrors"])
                    ctx.close()
        finally:browser.close()
    report["sourceAfter"]=identity(source);ck("scope","source_build_unchanged",report["sourceAfter"]==before and sha(chunk.read_bytes())==chunk_sha and sha((dist/"build-info.json").read_bytes())==build_sha)
    report["passed"]=all(report["checks"].values()) and len(report["cases"])==3 and not any("exception" in x for x in report["cases"].values())
    (out/"report.json").write_text(json.dumps(report,ensure_ascii=False,indent=2));print(f'{sum(report["checks"].values())}/{len(report["checks"])}',flush=True)
    return 0 if report["passed"] else 1
if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--source",required=True,type=Path);p.add_argument("--origin",required=True)
    p.add_argument("--expect-commit",required=True);p.add_argument("--expect-tree",required=True);p.add_argument("--out",required=True,type=Path)
    p.add_argument("--chromium",type=Path);p.add_argument("--width",type=int,default=1440);p.add_argument("--height",type=int,default=900)
    raise SystemExit(run(p.parse_args()))
