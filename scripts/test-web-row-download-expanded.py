"""Independent expanded real browser row download scope/track regression.
Two distinct wrong audio type/source cases, independent Bili season source,
unresolved non-Bili scope, valid scoped typed and raw-proxy controls. Real
clicks/anchors/requests and self-generated silent A/V file identity. No
actual provider, backend/native engine or external continuation.
"""
from __future__ import annotations
import argparse,hashlib,json,os,re,subprocess,tempfile,time,traceback,wave
from pathlib import Path
from urllib.parse import parse_qs,urlsplit,urlencode

BILI="https://www.bilibili.com/video/BV1R143OWNED/"
GENERIC="https://r144-fixtures.example.invalid/article"
BACKEND="https://downloader-api.bhwa233.com"
CDN="https://r144-fixtures.example.invalid"
P1_SOURCE=BILI+"?p=1";P2_SOURCE=BILI+"?p=2"
S2_SOURCE="https://www.bilibili.com/video/BV1S2OWNED12/"
COLLECTION="Owned row identity"
ITEMS={"p1":("Owned P1 Red",64,48,"red"),"p2":("Owned P2 Green",96,64,"green"),"s1":("Owned Season 1 Blue",112,80,"blue"),"s2":("Owned Season 2 Yellow",128,96,"yellow")}
# Independently wrong type vs wrong source, then season, unknown scope,
# and two legitimate parser wrappers. Every case uses configured absolute
# backend URL, never the same-origin path that bypassed browser routing.
CASES={
    "p2-audio-wrong-type":("p2","audio",P2_SOURCE),
    "p2-audio-wrong-source":("p2","audio",P2_SOURCE),
    "s2-video-stale-job":("s2","video",S2_SOURCE),
    "nonbili-p2-unknown-job":("p2","video",None),
    "p2-valid-scoped-typed":("p2","video",P2_SOURCE),
    "s2-valid-raw-proxy":("s2","video",S2_SOURCE),
}
RUNNABLE_CASES=tuple(CASES)
CORS={"Access-Control-Allow-Origin":"*","Access-Control-Allow-Methods":"GET,HEAD,OPTIONS","Access-Control-Allow-Headers":"*","Cache-Control":"no-store","Cross-Origin-Resource-Policy":"cross-origin"}
CI_ONLY={".github/workflows/web-evidence.yml","scripts/test-qa-evidence.py","scripts/verify-qa-evidence.py","scripts/test-web-native-collection-dispatch.py"}
PRODUCTS=("src/components/downloader/MultiPartList.tsx","src/components/downloader/EmbeddedVideoList.tsx","src/components/downloader/CollectionItemActions.tsx","src/components/downloader/use-temporary-download-keys.ts","src/components/downloader/VideoResultPanel.tsx","src/components/downloader/collection-download-scope.ts","src/lib/utils.ts","src/lib/config.ts","src/lib/media-download-options.ts")
OBSERVE="""(()=>{const hits=[];Object.defineProperty(window,'__ownedRowClicks',{value:()=>hits.slice()});document.addEventListener('click',e=>{const target=e.target instanceof Element?e.target:null;const b=target?.closest('button');const a=target?.closest('a');if(b)hits.push({kind:'button',trusted:e.isTrusted,name:b.getAttribute('aria-label')||b.textContent.trim(),at:performance.now()});if(a){const u=new URL(a.href,location.href);const unsafeLocal=(u.origin===location.origin&&u.pathname==='/api/download')||u.protocol==='galaxy-downloader:';if(unsafeLocal)e.preventDefault();hits.push({kind:'anchor',trusted:e.isTrusted,href:a.href,download:a.getAttribute('download'),at:performance.now(),fixturePreventedUnsafeLocal:unsafeLocal})}},true)})();"""

def sha(b):return hashlib.sha256(b).hexdigest()
def command(*args):return subprocess.check_output(args,timeout=40,stderr=subprocess.PIPE)
def git(source,*args):return command("git","-C",str(source),*args).decode().strip()
def fingerprint(source,commit,tree,allowed_head=None):
    assert git(source,"rev-parse",commit+"^{tree}")==tree
    head=git(source,"rev-parse","HEAD");head_tree=git(source,"rev-parse","HEAD^{tree}")
    assert not git(source,"status","--porcelain","--untracked-files=no"),"tracked source dirty"
    diff=[] if head==commit else git(source,"diff","--name-only",commit,head).splitlines()
    if head!=commit:
        assert allowed_head and head==allowed_head and diff and set(diff)<=CI_ONLY,(head,allowed_head,diff)
    blobs={}
    for path in PRODUCTS:
        expected=command("git","-C",str(source),"show",commit+":"+path)
        assert (source/path).read_bytes()==expected,path
        blobs[path]={"gitBlob":git(source,"rev-parse",commit+":"+path),"sha256":sha(expected)}
    return {"artifactCommit":commit,"artifactTree":tree,"actualHead":head,"actualHeadTree":head_tree,
            "trackedClean":True,"ciOnlyHeadDelta":diff,"productBlobs":blobs}
def media_url(item,track="video"):
    return f"{CDN}/{item}-{track}."+("mp4" if track=="video" else "wav")
def media_info(path):
    data=json.loads(command("ffprobe","-v","error","-show_streams","-of","json",str(path)))
    streams=data["streams"];assert len(streams)==1
    s=streams[0];base={"sha256":sha(path.read_bytes()),"bytes":path.stat().st_size,"codec":s["codec_name"],"duration":float(s["duration"]),"track":s["codec_type"]}
    if s["codec_type"]=="video":
        rgb=command("ffmpeg","-nostdin","-v","error","-xerror","-i",str(path),"-frames:v","1","-pix_fmt","rgb24","-f","rawvideo","-")
        decoded=command("ffmpeg","-nostdin","-v","error","-xerror","-i",str(path),"-map","0:v:0","-an","-f","hash","-hash","sha256","-").decode().strip()
        base.update(width=s["width"],height=s["height"],frames=int(s["nb_frames"]),firstRGB=list(rgb[:3]),decodedHash=decoded)
    else:
        assert s["codec_type"]=="audio"
        with wave.open(str(path),"rb") as w:
            pcm=w.readframes(w.getnframes());base.update(sampleRate=w.getframerate(),frames=w.getnframes(),channels=w.getnchannels(),pcmSha256=sha(pcm),silent=not any(pcm))
    return base

def fixtures(tmp):
    files={};proof={}
    for item,rate in (("p1",8000),("p2",16000),("s2",24000)):
        title,w,h,color=ITEMS[item];f=tmp/(item+"-video.mp4")
        command("ffmpeg","-nostdin","-v","error","-f","lavfi","-i",f"color=c={color}:s={w}x{h}:r=8","-t","2","-an","-c:v","libx264","-threads","1","-pix_fmt","yuv420p","-movflags","+faststart",str(f))
        key=item+"-video";files[key]=f.read_bytes();proof[key]=media_info(f);assert proof[key]["frames"]==16 and proof[key]["duration"]==2
        f=tmp/(item+"-audio.wav")
        with wave.open(str(f),"wb") as wa:
            wa.setnchannels(1);wa.setsampwidth(2);wa.setframerate(rate);wa.writeframes(b"\0"*(rate*4))
        key=item+"-audio";files[key]=f.read_bytes();proof[key]=media_info(f);assert proof[key]["sampleRate"]==rate and proof[key]["duration"]==2 and proof[key]["silent"]
    assert len({p["sha256"] for p in proof.values()})==6
    return files,proof

def source_for(case):return GENERIC if case=="nonbili-p2-unknown-job" else BILI
def typed(url,track,quality="best",format_id=None):
    q={"url":url,"type":track,"quality":quality}
    if format_id is not None:q["formatId"]=format_id
    return BACKEND+"/api/download?"+urlencode(q)
def raw_proxy(item,track):
    return BACKEND+"/api/download?"+urlencode({"url":media_url(item,track)})
def payload(case):
    def raw_item(item):return {"duration":2,"videoAudioMode":"separate","downloadVideoUrl":media_url(item,"video"),"downloadAudioUrl":media_url(item,"audio")}
    parent={"url":source_for(case),"platform":"generic" if case=="nonbili-p2-unknown-job" else "bili","kind":"picker","noteType":"video","title":COLLECTION,**raw_item("p1"),
            "mediaActions":{"video":"merge-then-download","audio":"direct-download"},"isMultiPart":True,"currentPage":1}
    parent["pages"]=[{"page":n,"cid":f"owned-cid-{n}","part":ITEMS[i][0],**raw_item(i)} for n,i in enumerate(("p1","p2"),1)]
    if case!="nonbili-p2-unknown-job":
        parent["currentItemId"]="BV1S1OWNED12"
        parent["videos"]=[{"id":f"BV1S{n}OWNED12","title":ITEMS[i][0],**raw_item(i),"mediaActions":{"video":"merge-then-download","audio":"direct-download"}} for n,i in enumerate(("s1","s2"),1)]
    p2=parent["pages"][1]
    if case=="p2-audio-wrong-type":p2["downloadAudioUrl"]=typed(P2_SOURCE,"video","720","137")
    elif case=="p2-audio-wrong-source":p2["downloadAudioUrl"]=typed(P1_SOURCE,"audio","128","140")
    elif case=="s2-video-stale-job":parent["videos"][1]["downloadVideoUrl"]=typed(P1_SOURCE,"video","720","137")
    elif case=="nonbili-p2-unknown-job":p2["downloadVideoUrl"]=typed(GENERIC,"video")
    elif case=="p2-valid-scoped-typed":p2["downloadVideoUrl"]=typed(P2_SOURCE,"video","720","137")
    elif case=="s2-valid-raw-proxy":parent["videos"][1]["downloadVideoUrl"]=raw_proxy("s2","video")
    return {"success":True,"data":parent}
def run(a):
    source=a.source.resolve();dist=source/"dist/client"
    before=fingerprint(source,a.expect_commit,a.expect_tree,a.allow_ci_only_head)
    info=json.loads((dist/"build-info.json").read_text())
    assert info["commit"]==a.expect_commit and info["tree"]==a.expect_tree and info["trackedChanges"] is False,info
    origin=a.origin.rstrip("/");o=urlsplit(origin);assert o.scheme=="http" and o.hostname in ("localhost","127.0.0.1") and o.port and not o.path and not o.query and not o.fragment and not o.username and not o.password
    assets={"/"+p.relative_to(dist).as_posix():p for p in dist.rglob("*") if p.is_file()}
    chosen=[(name,p) for name,p in assets.items() if name.startswith("/assets/") and name.endswith(".js") and "浏览器备用下载".encode() in p.read_bytes()]
    assert len(chosen)==1;chunk_path,chunk=chosen[0];chunk_sha=sha(chunk.read_bytes());build_sha=sha((dist/"build-info.json").read_bytes())
    out=a.out.resolve();out.mkdir(parents=True,exist_ok=False)
    report={"scope":__doc__,"sourceBefore":before,"build":info,"buildInfoSha256":build_sha,"servedChunk":{"path":chunk_path,"sha256":chunk_sha},"viewport":[a.width,a.height],"cases":{},"checks":{},"passed":False}
    def check(case,k,v):
        key=case+"/"+k;assert key not in report["checks"];report["checks"][key]=bool(v);print("PASS" if v else "FAIL",key,flush=True);return bool(v)
    def require(case,k,v):
        if not check(case,k,v):raise AssertionError("precondition: "+case+"/"+k)
    try:
      with tempfile.TemporaryDirectory(prefix="owned-r144-row-") as tmp:
        files,proof=fixtures(Path(tmp));report["ownedFixture"]=proof
        os.environ.update({k:"http://127.0.0.1:9" for k in ("HTTP_PROXY","HTTPS_PROXY","ALL_PROXY","http_proxy","https_proxy","all_proxy")});os.environ.update(NO_PROXY="127.0.0.1,localhost",no_proxy="127.0.0.1,localhost")
        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:
            opt={"headless":True,"chromium_sandbox":True,"args":["--disable-dev-shm-usage","--disable-background-networking","--disable-component-update","--disable-domain-reliability","--no-first-run","--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE 127.0.0.1","--proxy-server=http://127.0.0.1:9","--proxy-bypass-list=<-loopback>;"+o.netloc]}
            if a.chromium:opt["executable_path"]=str(a.chromium.resolve())
            browser=pw.chromium.launch(**opt);report["browserVersion"]=browser.version
            try:
              for case in a.cases.split(","):
                expected,expected_track,expected_source=CASES[case]
                case_source=source_for(case)
                scene={k:[] for k in ("continued","parser","downloadRequests","blocked","optional","cdp","screens","pageErrors","hitProbes")};report["cases"][case]=scene;phase=["setup"];downloads=[];responses=[]
                ctx=browser.new_context(viewport={"width":a.width,"height":a.height},locale="zh-CN",service_workers="block",accept_downloads=True,reduced_motion="reduce");ctx.add_init_script(OBSERVE)
                page=ctx.new_page();page.set_default_timeout(15000)
                def route(rr):
                    q=rr.request;url=urlsplit(q.url);host=f"{url.scheme}://{url.netloc}";query=parse_qs(url.query);method=q.method;row={"origin":host,"path":url.path,"query":query,"method":method,"phase":phase[0],"resource":q.resource_type}
                    if host==origin and method in ("GET","HEAD") and (url.path=="/zh" or url.path in assets) and not url.path.startswith("/api/"):
                        scene["continued"].append(row);return rr.continue_()
                    if ((host==origin and url.path in ("/api/web-document","/api/local-parse","/api/parse")) or (host=="https://downloader-api.bhwa233.com" and url.path=="/api/parse")):
                        if method=="GET" and query.get("url")==[case_source]:
                            scene["parser"].append({**row,"fixture":True});return rr.fulfill(json=payload(case),headers=CORS)
                        if method=="OPTIONS":scene["parser"].append({**row,"fixture":False});return rr.fulfill(status=204,headers=CORS)
                    if phase[0]=="row-download":
                        target_key=None;kind=None
                        if host==BACKEND and url.path=="/api/download":
                            if method=="OPTIONS":return rr.fulfill(status=204,headers=CORS)
                            if query.get("type") in (["video"],["audio"]) and len(query.get("url",[]))==1 and set(query)<= {"type","url","quality","formatId"}:
                                item={P1_SOURCE:"p1",P2_SOURCE:"p2",S2_SOURCE:"s2"}.get(query["url"][0])
                                target_key=item+"-"+query["type"][0] if item else None;kind="typed-resolver"
                            elif set(query)=={"url"} and len(query["url"])==1:
                                target_key=next((i for i in files if query["url"][0]==media_url(*i.rsplit("-",1))),None);kind="raw-proxy"
                            else:kind="unexpected-wrapper"
                        elif q.url in [media_url(*i.rsplit("-",1)) for i in files]:
                            target_key=next(i for i in files if q.url==media_url(*i.rsplit("-",1)));kind="direct-owned"
                        if kind is not None and method in ("GET","HEAD"):
                            # Each actual requested source/track maps to distinct
                            # owned bytes, including wrong P1 and wrong video.
                            row.update(kind=kind,fixtureKey=target_key,forwarded=False,status=200 if target_key else 404)
                            if not target_key:
                                scene["downloadRequests"].append(row);return rr.fulfill(status=404,headers=CORS,body=b"owned unknown source")
                            body=files[target_key];row.update(bytes=len(body) if method=="GET" else 0,sha256=sha(body) if method=="GET" else None);scene["downloadRequests"].append(row)
                            is_audio=target_key.endswith("-audio")
                            return rr.fulfill(status=200,headers={**CORS,"Content-Type":"audio/wav" if is_audio else "video/mp4","Content-Disposition":f'attachment; filename="owned-{target_key}.{"wav" if is_audio else "mp4"}"',"Content-Length":str(len(body))},body=body if method=="GET" else b"")
                    if host==origin and url.path=="/api/site-stats" and method=="POST" and phase[0]=="parse" and q.post_data is None and not any(x["method"]=="POST" for x in scene["optional"]):
                        scene["optional"].append({**row,"bodyAbsent":True,"forwarded":False});return rr.abort()
                    if (host==origin and url.path=="/api/site-stats" and method=="GET") or (url.hostname in ("127.0.0.1","localhost") and url.port in (17836,17837) and url.path in ("/status","/health") and method=="GET"):
                        scene["optional"].append(row);return rr.abort()
                    scene["blocked"].append(row);return rr.abort()
                ctx.route("**/*",route)
                cdp=ctx.new_cdp_session(page);cdp.send("Network.enable");cdp.on("Network.requestWillBeSent",lambda e:scene["cdp"].append({"url":e["request"]["url"],"method":e["request"]["method"]}))
                page.on("pageerror",lambda e:scene["pageErrors"].append(str(e)));page.on("download",lambda d:downloads.append(d))
                page.on("response",lambda r:responses.append(r) if r.url==origin+chunk_path else None)
                def shot(label):
                    f=f"{case}-{label}.png";page.screenshot(path=str(out/f),timeout=12000);scene["screens"].append(f)
                def hit(loc):
                    loc.scroll_into_view_if_needed();samples=[];entry={"samples":samples};scene["hitProbes"].append(entry)
                    deadline=time.monotonic()+4;stable=0;prior=None
                    while time.monotonic()<deadline:
                        s=loc.evaluate("""e=>{const r=e.getBoundingClientRect();const x=r.x+r.width/2,y=r.y+r.height/2;const h=document.elementFromPoint(x,y);return {ok:r.width>0&&r.height>0&&x>=0&&x<innerWidth&&y>=0&&y<innerHeight&&!!h&&(h===e||e.contains(h)),rect:[r.x,r.y,r.width,r.height],target:e.getAttribute('aria-label')||e.textContent.trim(),hit:h?{tag:h.tagName,text:(h.textContent||'').trim().slice(0,60)}:null}}""")
                        samples.append(s);stable=stable+1 if s["ok"] and prior and all(abs(x-y)<1 for x,y in zip(s["rect"],prior)) else (1 if s["ok"] else 0);prior=s["rect"] if s["ok"] else None
                        if stable>=2:entry["stable"]=True;return True
                        if len(samples) in (3,10):loc.scroll_into_view_if_needed()
                        page.wait_for_timeout(70)
                    entry["stable"]=False;return False
                try:
                    r=ctx.request.get(origin+"/build-info.json",max_redirects=0,timeout=10000)
                    require(case,"exact_served_build",r.status==200 and r.json()==info and sha(r.body())==build_sha)
                    page.goto(origin+"/zh",wait_until="domcontentloaded",timeout=40000);phase[0]="parse"
                    inp=page.locator("#url");inp.fill(case_source);page.locator("form").filter(has=inp).locator("button[type=submit]").click()
                    backup=page.get_by_role("button",name="浏览器备用下载",exact=True);backup.wait_for(state="visible",timeout=35000)
                    require(case,"owned_parser_fixture_and_actual_card",backup.count()==1 and backup.is_enabled() and len([x for x in scene["parser"] if x.get("fixture")])==1)
                    phase[0]="selection"
                    if expected=="s2":
                        tab=page.get_by_role("button",name="共 2 个视频",exact=True);require(case,"real_season_tab_physically_reachable",tab.count()==1 and tab.is_enabled() and hit(tab));tab.click()
                        require(case,"actual_season_tab_selected",tab.get_attribute("aria-pressed")=="true")
                    elif case!="nonbili-p2-unknown-job":
                        tab=page.get_by_role("button",name="共 2 个分P",exact=True);require(case,"actual_multipart_tab_selected",tab.count()==1 and tab.get_attribute("aria-pressed")=="true")
                    else:
                        require(case,"actual_generic_pages_without_season",page.get_by_text("共 2 个分P",exact=True).count()==1 and page.get_by_role("button",name="共 2 个视频",exact=True).count()==0)
                    title=ITEMS[expected][0];label=("下载音频: " if expected_track=="audio" else "下载视频: ")+title;button=page.get_by_role("button",name=label,exact=True)
                    require(case,"actual_target_row_download_physically_reachable",button.count()==1 and button.is_enabled() and hit(button))
                    selected=page.locator('[aria-current="true"]');target_selected=selected.filter(has=button)
                    require(case,"target_is_different_from_current_preview",target_selected.count()==0 and selected.count()==1 and ITEMS["s1" if expected=="s2" else "p1"][0] in selected.inner_text())
                    require(case,"actual_download_bundle_loaded_exact_bytes",any(r.status==200 and sha(r.body())==chunk_sha for r in responses))
                    shot("before");phase[0]="row-download";button.click()
                    unknown=expected_source is None
                    if unknown:
                        # Wait through the same real action lifecycle. A
                        # failure notice must be visible and source-specific.
                        exact_warning="无法确认此条目的下载来源，未发起下载。请重新解析原链接。"
                        # Match a role=alert in this actual clicked row, not a
                        # global toast, generic parse banner or another row.
                        row_container=button.locator("xpath=ancestor::div[.//span[@title='Owned P2 Green']][1]")
                        feedback=row_container.get_by_role("alert").filter(has_text=exact_warning)
                        try:feedback.first.wait_for(state="visible",timeout=4500)
                        except Exception:pass
                        scene["visibleFeedback"]=[feedback.nth(i).inner_text() for i in range(feedback.count()) if feedback.nth(i).is_visible()]
                        check(case,"unknown_source_has_explicit_visible_refusal",feedback.count()==1 and scene["visibleFeedback"]==[exact_warning] and hit(feedback))
                        other=page.get_by_role("button",name="下载音频: "+ITEMS["p2"][0],exact=True)
                        check(case,"unknown_row_refusal_retains_real_legal_audio_action",button.is_enabled() and other.count()==1 and other.is_enabled() and hit(other))

                    else:
                        until=time.monotonic()+8
                        while not downloads and time.monotonic()<until:page.wait_for_timeout(100)
                    page.wait_for_timeout(250);scene["clicks"]=page.evaluate("window.__ownedRowClicks()")
                    check(case,"actual_row_button_trusted_click",any(x["kind"]=="button" and x["trusted"] and x["name"]==label for x in scene["clicks"]))
                    anchors=[x for x in scene["clicks"] if x["kind"]=="anchor"];scene["generatedAnchors"]=anchors
                    requests=[x for x in scene["downloadRequests"] if x["method"]=="GET"];scene["actualDownloadGETs"]=requests
                    expected_key=expected+"-"+expected_track
                    if unknown:
                        check(case,"unknown_source_creates_no_download_anchor",not anchors)
                        check(case,"unknown_source_creates_no_resolver_transfer",not requests and not scene["downloadRequests"])
                        check(case,"unknown_source_creates_no_browser_file",not downloads)
                    else:
                        check(case,"real_generated_download_anchor",len(anchors)==1 and anchors[0]["download"] is not None and not anchors[0]["fixturePreventedUnsafeLocal"])
                        check(case,"only_exact_target_track_request_no_other_item",len(requests)==1 and requests[0]["fixtureKey"]==expected_key and requests[0]["forwarded"] is False)
                        if case=="p2-valid-scoped-typed":wanted={"url":[P2_SOURCE],"type":["video"],"quality":["720"],"formatId":["137"]}
                        elif case=="s2-valid-raw-proxy":wanted={"url":[media_url("s2","video")]}
                        else:wanted={"url":[expected_source],"type":[expected_track],"quality":["best"]}
                        check(case,"exact_scoped_typed_or_raw_contract",len(requests)==1 and requests[0]["query"]==wanted)
                        check(case,"actual_one_browser_file",len(downloads)==1)
                        if len(downloads)==1:
                            file=out/f"{case}-actual.bin";downloads[0].save_as(str(file));actual=media_info(file);scene["actualFile"]=actual;scene["actualFilename"]=downloads[0].suggested_filename
                            scene["matching"]=[i for i,p in proof.items() if p==actual]
                        check(case,"actual_download_bytes_decoded_track_and_item",scene.get("matching")==[expected_key])
                    check(case,"row_click_does_not_switch_preview_selection",selected.count()==1 and ITEMS["s1" if expected=="s2" else "p1"][0] in selected.inner_text())
                    shot("after")
                except BaseException as exc:
                    scene["exception"]=repr(exc);scene["traceback"]=traceback.format_exc();print(scene["traceback"],flush=True)
                    try:shot("exception")
                    except Exception:pass
                finally:
                    check(case,"only_owned_app_assets_actual_network_continuations",all(x["origin"]==origin and (x["path"]=="/zh" or x["path"] in assets) and x["method"] in ("GET","HEAD") for x in scene["continued"]))
                    check(case,"no_nonfixture_mutating_native_or_external_dispatch",not any(x["method"] not in ("GET","HEAD","OPTIONS") for x in scene["blocked"]) and not any(x["url"].startswith("galaxy-downloader:") for x in scene["cdp"]) and not any(x.get("fixturePreventedUnsafeLocal") for x in scene.get("generatedAnchors",[])))
                    check(case,"no_page_errors",not scene["pageErrors"]);ctx.close()
            finally:browser.close()
      report["sourceAfter"]=fingerprint(source,a.expect_commit,a.expect_tree,a.allow_ci_only_head)
      check("scope","unchanged_artifact_source_and_bundle",report["sourceAfter"]==before and sha(chunk.read_bytes())==chunk_sha and sha((dist/"build-info.json").read_bytes())==build_sha)
      report["passed"]=len(report["cases"])==len(a.cases.split(",")) and all(report["checks"].values()) and not any(x.get("exception") for x in report["cases"].values())
    except BaseException:report["exception"]=traceback.format_exc();raise
    finally:
      (out/"report.json").write_text(json.dumps(report,ensure_ascii=False,indent=2))
      print(json.dumps({"passed":report["passed"],"checks":len(report["checks"]),"green":sum(report["checks"].values()),"matching":{k:v.get("matching") for k,v in report["cases"].items()}},ensure_ascii=False),flush=True)
    return 0 if report["passed"] else 1

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--source",type=Path,required=True);p.add_argument("--expect-commit",required=True);p.add_argument("--expect-tree",required=True)
    p.add_argument("--allow-ci-only-head",help="Exact different clean checkout HEAD, allowed only for the enumerated additive evidence/CI files.")
    p.add_argument("--origin",required=True);p.add_argument("--out",type=Path,required=True);p.add_argument("--chromium",type=Path);p.add_argument("--width",type=int,default=1440);p.add_argument("--height",type=int,default=900)
    p.add_argument("--cases",default=",".join(RUNNABLE_CASES));a=p.parse_args();cases=a.cases.split(",");assert len(cases)==len(set(cases)) and set(cases)<=set(RUNNABLE_CASES)
    raise SystemExit(run(a))
