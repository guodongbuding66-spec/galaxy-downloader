"""Independent actual browser local collection rejection alert readability.
Use only the owned unknown-source case; real XTest-equivalent browser mouse
input, actual inline alert, effective computed RGBA layer composition,
WCAG normal-text contrast, actual text bounds/overflow/neighbor controls.
No real download, native engine, external media or product modification.
"""
from __future__ import annotations
import argparse,hashlib,json,os,subprocess,time,traceback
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
CASES={"nonbili-p2-unknown-job":("p2","video",None)}
RUNNABLE_CASES=tuple(CASES)
CORS={"Access-Control-Allow-Origin":"*","Access-Control-Allow-Methods":"GET,HEAD,OPTIONS","Access-Control-Allow-Headers":"*","Cache-Control":"no-store","Cross-Origin-Resource-Policy":"cross-origin"}
CI_ONLY={".github/workflows/web-evidence.yml","scripts/test-qa-evidence.py","scripts/verify-qa-evidence.py","scripts/test-web-native-collection-dispatch.py","scripts/test-web-row-download-expanded.py","scripts/test-web-row-download-identity-v2.py"}
PRODUCTS=("src/components/downloader/MultiPartList.tsx","src/components/downloader/EmbeddedVideoList.tsx","src/components/downloader/CollectionItemActions.tsx","src/components/downloader/use-temporary-download-keys.ts","src/components/downloader/VideoResultPanel.tsx","src/components/downloader/collection-download-scope.ts","src/lib/utils.ts","src/lib/config.ts","src/lib/media-download-options.ts","src/app/globals.css")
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
def payload(case):
    def raw_item(item):
        return {"duration":2,"videoAudioMode":"separate","downloadVideoUrl":f"{CDN}/{item}-video.mp4","downloadAudioUrl":f"{CDN}/{item}-audio.wav"}
    parent={"url":GENERIC,"platform":"generic","kind":"picker","noteType":"video","title":COLLECTION,**raw_item("p1"),
            "mediaActions":{"video":"merge-then-download","audio":"direct-download"},"isMultiPart":True,"currentPage":1}
    parent["pages"]=[{"page":n,"cid":f"owned-cid-{n}","part":ITEMS[i][0],**raw_item(i)} for n,i in enumerate(("p1","p2"),1)]
    parent["pages"][1]["downloadVideoUrl"]=BACKEND+"/api/download?"+urlencode({"url":GENERIC,"type":"video","quality":"best"})
    return {"success":True,"data":parent}

# WCAG relative luminance with the standard sRGB transfer function. RGBA
# layers measured from the actual alert are composited back-to-front.
def combine(top,bottom):
    a=top[3]/255;b=bottom[3]/255;out=a+b*(1-a)
    if not out:return [0,0,0,0]
    return [(top[i]*a+bottom[i]*b*(1-a))/out for i in range(3)]+[out*255]
def luminance(rgb):
    c=[v/255 for v in rgb[:3]]
    linear=[v/12.92 if v<=.04045 else ((v+.055)/1.055)**2.4 for v in c]
    return sum(v*w for v,w in zip(linear,(.2126,.7152,.0722)))
def contrast(f,b):
    x,y=sorted((luminance(f),luminance(b)));return (y+.05)/(x+.05)

def inspect_alert(row):
    # Canvas is only a CSS-color-to-sRGB measurement, not image/text edits.
    return row.evaluate("""e=>{
      const a=e.querySelector('[role="alert"]'),style=getComputedStyle(a),box=n=>{const r=n.getBoundingClientRect();return [r.x,r.y,r.width,r.height]};
      const cv=document.createElement('canvas');cv.width=cv.height=1;const ctx=cv.getContext('2d',{willReadFrequently:true});
      const rgba=value=>{ctx.clearRect(0,0,1,1);ctx.fillStyle=value;ctx.fillRect(0,0,1,1);return Array.from(ctx.getImageData(0,0,1,1).data)};
      const layers=[];for(let n=a;n;n=n.parentElement){const c=getComputedStyle(n);layers.push({tag:n.tagName,css:c.backgroundColor,rgba:rgba(c.backgroundColor),image:c.backgroundImage,opacity:c.opacity,filter:c.filter,blend:c.mixBlendMode})}
      const range=document.createRange();range.selectNodeContents(a);
      return {themeDark:document.documentElement.classList.contains('dark'),colorScheme:getComputedStyle(document.documentElement).colorScheme,
        rowHover:e.matches(':hover'),foregroundCSS:style.color,foregroundRGBA:rgba(style.color),layers,fontSize:style.fontSize,fontWeight:style.fontWeight,
        text:a.textContent,alert:box(a),row:box(e),rowScroll:[e.clientWidth,e.scrollWidth],
        alertScroll:[a.clientWidth,a.scrollWidth,a.clientHeight,a.scrollHeight],viewport:[innerWidth,innerHeight],documentWidth:[document.documentElement.clientWidth,document.documentElement.scrollWidth],
        textRects:Array.from(range.getClientRects(),r=>[r.x,r.y,r.width,r.height]),
        buttons:Array.from(e.querySelectorAll('button'),n=>({name:n.getAttribute('aria-label'),rect:box(n)}))};
    }""")
def add_measurement(record):
    layers=record["layers"];opaque=next((i for i,x in enumerate(layers) if x["rgba"][3]>=255),None)
    record["opaqueLayerIndex"]=opaque
    supported=opaque is not None and all(x["opacity"]=="1" and x["filter"]=="none" and x["blend"]=="normal" for x in layers)
    supported=supported and all(x["image"]=="none" for x in layers[:opaque+1]) if opaque is not None else False
    record["supportedComposition"]=supported
    if not supported:return False
    bg=[0,0,0,0]
    for l in reversed(layers[:opaque+1]):bg=combine(l["rgba"],bg)
    fg=combine(record["foregroundRGBA"],bg)
    record.update(effectiveForeground=fg,effectiveBackground=bg,contrast=contrast(fg,bg))
    return True
def contained(r,b,slop=1.5):
    x,y,w,h=r;bx,by,bw,bh=b
    return w>0 and h>0 and x>=bx-slop and y>=by-slop and x+w<=bx+bw+slop and y+h<=by+bh+slop
def overlap(a,b):
    ax,ay,aw,ah=a;bx,by,bw,bh=b
    return max(0,min(ax+aw,bx+bw)-max(ax,bx))*max(0,min(ay+ah,by+bh)-max(ay,by))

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
    report={"scope":__doc__,"sourceBefore":before,"build":info,"buildInfoSha256":build_sha,"servedChunk":{"path":chunk_path,"sha256":chunk_sha},"viewport":[a.width,a.height],"themeRequested":a.theme,"cases":{},"checks":{},"passed":False}
    def check(case,k,v):
        key=case+"/"+k;assert key not in report["checks"];report["checks"][key]=bool(v);print("PASS" if v else "FAIL",key,flush=True);return bool(v)
    def require(case,k,v):
        if not check(case,k,v):raise AssertionError("precondition: "+case+"/"+k)
    try:
      if True:
        report["originalDarkScreenshotPixels"]={"source":"e5cd previously retained actual screenshot","foreground":[209,71,66],"background":[23,25,28],"contrast":contrast([209,71,66],[23,25,28])}
        os.environ.update({k:"http://127.0.0.1:9" for k in ("HTTP_PROXY","HTTPS_PROXY","ALL_PROXY","http_proxy","https_proxy","all_proxy")});os.environ.update(NO_PROXY="127.0.0.1,localhost",no_proxy="127.0.0.1,localhost")
        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:
            opt={"headless":True,"chromium_sandbox":True,"args":["--disable-dev-shm-usage","--disable-background-networking","--disable-component-update","--disable-domain-reliability","--no-first-run","--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE 127.0.0.1","--proxy-server=http://127.0.0.1:9","--proxy-bypass-list=<-loopback>;"+o.netloc]}
            if a.chromium:opt["executable_path"]=str(a.chromium.resolve())
            browser=pw.chromium.launch(**opt);report["browserVersion"]=browser.version
            try:
              for case in a.cases.split(","):
                expected,expected_track,expected_source=CASES[case]
                case_source=GENERIC
                scene={k:[] for k in ("continued","parser","downloadRequests","blocked","optional","cdp","screens","pageErrors","hitProbes")};report["cases"][case]=scene;phase=["setup"];downloads=[];responses=[]
                ctx=browser.new_context(viewport={"width":a.width,"height":a.height},locale="zh-CN",service_workers="block",accept_downloads=False,reduced_motion="reduce",color_scheme=a.theme);ctx.add_init_script(OBSERVE);ctx.add_init_script("localStorage.setItem('theme',"+json.dumps(a.theme)+")")
                page=ctx.new_page();page.set_default_timeout(15000)
                def route(rr):
                    q=rr.request;url=urlsplit(q.url);host=f"{url.scheme}://{url.netloc}";query=parse_qs(url.query);method=q.method;row={"origin":host,"path":url.path,"query":query,"method":method,"phase":phase[0],"resource":q.resource_type}
                    if host==origin and method in ("GET","HEAD") and (url.path=="/zh" or url.path in assets) and not url.path.startswith("/api/"):
                        scene["continued"].append(row);return rr.continue_()
                    if ((host==origin and url.path in ("/api/web-document","/api/local-parse","/api/parse")) or (host=="https://downloader-api.bhwa233.com" and url.path=="/api/parse")):
                        if method=="GET" and query.get("url")==[case_source]:
                            scene["parser"].append({**row,"fixture":True});return rr.fulfill(json=payload(case),headers=CORS)
                        if method=="OPTIONS":scene["parser"].append({**row,"fixture":False});return rr.fulfill(status=204,headers=CORS)
                    if phase[0]=="row-download" and host==BACKEND and url.path=="/api/download":
                        scene["downloadRequests"].append({**row,"forwarded":False,"status":404})
                        return rr.fulfill(status=404,headers=CORS,body=b"unexpected owned request blocked")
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
                    page.wait_for_function("(t)=>document.documentElement.classList.contains('dark')===(t==='dark') && getComputedStyle(document.documentElement).colorScheme===t",arg=a.theme,timeout=8000)
                    require(case,"actual_user_theme_applied",page.evaluate("(t)=>document.documentElement.classList.contains('dark')===(t==='dark') && getComputedStyle(document.documentElement).colorScheme===t",a.theme))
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
                    warning="无法确认此条目的下载来源，未发起下载。请重新解析原链接。"
                    row_container=button.locator("xpath=ancestor::div[.//span[@title='Owned P2 Green']][1]")
                    alert=row_container.get_by_role("alert").filter(has_text=warning)
                    alert.wait_for(state="visible",timeout=8000)
                    require(case,"exact_local_alert_visible_and_physical_hit",alert.count()==1 and alert.inner_text()==warning and hit(alert))
                    other=page.get_by_role("button",name="下载音频: "+ITEMS["p2"][0],exact=True)
                    require(case,"other_row_audio_still_real_enabled_hit",button.is_enabled() and other.count()==1 and other.is_enabled() and hit(other))
                    for state in ("hover","rest"):
                        if state=="hover":other.hover()
                        else:
                            header=page.locator("header").first.bounding_box()
                            assert header and header["height"]>4
                            page.mouse.move(header["x"]+4,header["y"]+min(10,header["height"]/2))
                        page.wait_for_timeout(250)
                        measurement=inspect_alert(row_container);scene.setdefault("measurements",{})[state]=measurement
                        require(case,state+"_actual_pointer_row_hover_state",measurement["rowHover"]==(state=="hover"))
                        check(case,state+"_theme_unchanged",measurement["themeDark"]==(a.theme=="dark") and measurement["colorScheme"]==a.theme)
                        check(case,state+"_actual_color_layers_composited",add_measurement(measurement))
                        check(case,state+"_wcag_normal_text_4_5_to_1",measurement.get("contrast",0)>=4.5)
                        viewport=[0,0,*measurement["viewport"]];alert_rect=measurement["alert"];row_rect=measurement["row"]
                        cw,sw,ch,sh=measurement["alertScroll"];rw,rsw=measurement["rowScroll"];dw,dsw=measurement["documentWidth"]
                        check(case,state+"_full_visible_alert_text_without_clipping",
                              bool(measurement["textRects"]) and contained(alert_rect,row_rect) and contained(alert_rect,viewport)
                              and all(contained(r,alert_rect) and contained(r,viewport) for r in measurement["textRects"])
                              and sw<=cw+1 and sh<=ch+1 and rsw<=rw+1 and dsw<=dw+1)
                        check(case,state+"_alert_no_overlap_with_real_row_buttons",all(overlap(alert_rect,b["rect"])<=1 for b in measurement["buttons"]))
                        shot(state+"-contrast")
                    scene["clicks"]=page.evaluate("window.__ownedRowClicks()")
                    check(case,"actual_row_button_trusted_click",any(x["kind"]=="button" and x["trusted"] and x["name"]==label for x in scene["clicks"]))
                    anchors=[x for x in scene["clicks"] if x["kind"]=="anchor"];scene["generatedAnchors"]=anchors
                    check(case,"rejection_no_anchor_or_transfer_or_file",not anchors and not scene["downloadRequests"] and not downloads)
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
    p.add_argument("--theme",required=True,choices=("light","dark"));p.add_argument("--cases",default=",".join(RUNNABLE_CASES));a=p.parse_args();cases=a.cases.split(",");assert cases==list(RUNNABLE_CASES)
    raise SystemExit(run(a))
