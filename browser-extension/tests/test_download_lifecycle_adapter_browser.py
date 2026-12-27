"""Real Chromium UI + extension browser API adapter; not installed MV3 or WASM encoding.

Original options form, download-center/background, post-assets parsing and
closed-shadow gallery UI. All actual saved files are self-created and served
by a single isolated loopback HTTP fixture. Fake API controls receipt/search/
journal failures and the save-confirmation interval. Engine adapter returns
only a pre-encoded, self-created silent MP4 to test post-output lifecycle.
"""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import struct
import ssl
import subprocess
import sys
import tempfile
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from urllib.parse import urlsplit
import zlib

from playwright.sync_api import sync_playwright
from test_history_browser import shadow_node, node_value, click_node
import test_product_gallery_browser as local_tls_fixture

sys.dont_write_bytecode=True
HOST="galaxy-candidate-browser-host"
FAKE_GALLERY="fixture.douyin.com"
HISTORY="galaxyDownloadCenterIds"

def png(rgb):
    def chunk(kind,data):return struct.pack(">I",len(data))+kind+data+struct.pack(">I",zlib.crc32(kind+data))
    return b"\x89PNG\r\n\x1a\n"+chunk(b"IHDR",struct.pack(">IIBBBBB",96,96,8,2,0,0,0))+chunk(b"IDAT",zlib.compress((b"\0"+bytes(rgb)*96)*96))+chunk(b"IEND",b"")

ASSETS={f"/gallery-{i:02}.png":png((i*9%255,i*17%255,i*31%255)) for i in range(1,26)}
ASSETS["/owned-direct.png"]=png((45,93,128))

ADAPTER=r"""
const listeners=[],changeListeners=new Set(),storageListeners=new Set(),storage={};
const attempts=[],accepted=[],observedMessages=[],items=new Map(),revoked=[];
let seq=0,failSearchAfterAccept=false,failSearch=false,failJournal=false,failHistoryRead=false;
const rejectPaths=new Set(),malformedAcks=new Map();let lostAckPath=null,gate=null,release=null;
const H='galaxyDownloadCenterIds',isGallery=location.pathname.startsWith('/note/');
const event={addListener(){},removeListener(){}};
const eventSet=target=>({addListener(fn){target.add(fn)},removeListener(fn){target.delete(fn)}});
const sender={get url(){return location.href},frameId:0,...(isGallery?{tab:{id:1,get url(){return location.href}}}:{})};
const originalRevoke=URL.revokeObjectURL.bind(URL);
URL.revokeObjectURL=url=>{revoked.push(url);originalRevoke(url)};
const send=msg=>new Promise((resolve,reject)=>{
  try{
    let answered=false;
    const observed=msg.type==='galaxy:download-observed'?{path:new URL(msg.candidate.url).pathname}:null;
    if(observed)observedMessages.push(observed);
    const keep=listeners[0](msg,sender,value=>{
      answered=true;
      if(observed){observed.ok=value?.ok;observed.error=value?.error||null}
      if(msg.type==='galaxy:download-observed' && value?.ok && lostAckPath===new URL(msg.candidate.url).pathname){
        lostAckPath=null;reject(Error('Owned adapter lost receipt after browser accepted'));return;
      }
      if(observed&&value?.ok&&malformedAcks.has(observed.path)){
        const kind=malformedAcks.get(observed.path);malformedAcks.delete(observed.path);
        resolve(kind==='missing'?{ok:true}:{ok:true,downloadId:kind==='negative'?-1:kind==='fractional'?1.5:'7'});return;
      }
      resolve(value);
    });
    if(!keep&&!answered)reject(Error('Owned adapter message closed without reply'));
  }catch(error){reject(error)}
});
window.chrome={
  storage:{onChanged:eventSet(storageListeners),local:{
    async get(key){if(key===H&&failHistoryRead){failHistoryRead=false;throw Error('Owned fixture history read failed after acceptance');}return {[key]:structuredClone(storage[key])}},
    async set(value){if(H in value&&failJournal){failJournal=false;failHistoryRead=true;throw Error('Owned fixture history write failed');}Object.assign(storage,value)}
  }},
  runtime:{id:'fixture-only',getURL:p=>location.origin+'/'+p,onMessage:{addListener(fn){listeners.push(fn)}},sendMessage:send},
  downloads:{onChanged:eventSet(changeListeners),
    async download(spec){
      const u=new URL(spec.url), path=u.protocol==='blob:'?'blob':u.pathname;
      if(u.protocol!=='blob:'&&u.origin!==location.origin)throw Error('Non-fixture URL refused');
      attempts.push(path);
      const hold=gate;if(hold)await hold;
      if(rejectPaths.delete(path))throw Error('Owned fixture admission rejected')
      // The adapter's gallery receipt also proves the exact synthetic
      // response bytes through real Chromium fetch. The browser's normal
      // multiple-download policy may reject some ordinary <a download>
      // gestures; never weaken it or call these receipts real MV3 saves.
      let sha=null;
      if(isGallery){
        const response=await fetch(spec.url,{credentials:'omit',cache:'no-store'});
        if(!response.ok)throw Error('Owned fixture PNG unavailable');
        sha=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',await response.arrayBuffer())),
          v=>v.toString(16).padStart(2,'0')).join('');
      }
      const id=++seq;
      accepted.push({id,path,url:spec.url,filename:spec.filename,sha});
      items.set(id,{id,filename:spec.filename,state:'in_progress',paused:false,canResume:true,totalBytes:0,bytesReceived:0});
      const a=document.createElement('a');a.href=spec.url;a.download=spec.filename;document.body.append(a);a.click();a.remove();
      if(failSearchAfterAccept){failSearchAfterAccept=false;failSearch=true}
      return id;
    },
    async search({id}){if(failSearch){failSearch=false;throw Error('Owned fixture search failed after acceptance')}return items.has(id)?[{...items.get(id)}]:[]},
    async show(){},async pause(){},async resume(){},async cancel(){}
  },
  tabs:{onRemoved:event,onUpdated:event,async get(){return {id:1,url:location.href}},async sendMessage(){return {ok:false}}},
  webRequest:{onHeadersReceived:event},
  action:{onClicked:event,async setBadgeText(){},async setBadgeBackgroundColor(){}},
};
await import('/source/background.js');
window.fixture={
  ready:false,attempts,accepted,revoked,observedMessages,
  history:()=>[...(storage[H]||[])],
  failSearchAfterDownload(){failSearchAfterAccept=true},
  failJournalAndRefresh(){failJournal=true},
  reject(path){rejectPaths.add(path)},rejectMany(paths){for(const p of paths)rejectPaths.add(p)},loseAck(path){lostAckPath=path},
  malformedAck(path,kind){malformedAcks.set(path,kind)},
  setAccessOverlay(visible){
    const overlay=document.createElement('div');overlay.id='owned-blocker';overlay.setAttribute('role','dialog');
    overlay.style.cssText='position:fixed;bottom:8px;left:8px;padding:16px;background:white;border:2px solid black;z-index:999999;border-radius:4px;'+(visible?'':'display:none;');
    overlay.textContent='Please complete the security check to continue';document.body.append(overlay);
  },
  replaceSamePage(indices){document.getElementById('owned-structured-data').textContent=JSON.stringify({aweme_id:'202600001',images:indices.map(i=>location.origin+'/gallery-'+String(i).padStart(2,'0')+'.png')})},
  removeSamePage(){document.getElementById('owned-structured-data').remove()},
  ignoreGallery(){return send({type:'galaxy:save-settings',settings:{ignoredDomains:[location.hostname]}})},
  hold(){gate=new Promise(r=>release=r)},release(){gate=null;release();release=null},
  processingGate:null,processingRelease:null,processingEntered:false,
  holdProcessing(){this.processingEntered=false;this.processingGate=new Promise(r=>this.processingRelease=r)},
  releaseProcessing(){if(this.processingRelease){const f=this.processingRelease;this.processingRelease=null;this.processingGate=null;f()}},
  finish(id){const row=items.get(id);if(row)row.state='complete';for(const fn of [...changeListeners])fn({id,state:{current:'complete'}})},
  async newGallery(){
    history.pushState({},'','/note/202600002');
    document.getElementById('owned-structured-data').textContent=JSON.stringify({aweme_id:'202600002',images:[1,2].map(i=>location.origin+'/gallery-'+String(i).padStart(2,'0')+'.png')});
    await send({type:'galaxy:page-reset',pageUrl:location.href});
    for(const fn of listeners.slice(1))fn({type:'galaxy:page-reset'});
  }
};
if(isGallery){
  await import('/source/post-assets.js');
  await import('/source/candidate-browser.js');
  await send({type:'galaxy:page-reset',pageUrl:location.href});
  for(const fn of listeners.slice(1))fn({type:'galaxy:toggle-candidate-browser'});
}else{
  await import('/source/download-center.js');
  await import('/source/media-lab.js');
  await import('/source/native-client.js');
  await import('/source/options.js');
}
fixture.ready=true;
"""
ENGINE_ADAPTER=r"""
export class FFmpeg {
  on(){}
  async load(){}
  async writeFile(name,data){this.data=data.slice()}
  async exec(){if(window.fixture.processingGate){window.fixture.processingEntered=true;await window.fixture.processingGate}return 0}
  async readFile(){return this.data.slice()}
  terminate(){window.fixture.releaseProcessing()}
}
"""

def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--source",type=Path,default=Path(__file__).resolve().parents[2])
    ap.add_argument("--expect-commit",required=True);ap.add_argument("--expect-tree",required=True)
    ap.add_argument("--chromium",type=Path,required=True);ap.add_argument("--out",type=Path,required=True)
    ap.add_argument("--case",action="append",choices=("direct-search","direct-journal-refresh","media-search","media-save-cancel","media-processing-cancel","gallery","gallery-all-failed","gallery-replaced","gallery-disappeared","gallery-spa-change","gallery-ignored","gallery-overlay-before","gallery-overlay-mid","gallery-overlay-hidden","gallery-malformed-ack"))
    args=ap.parse_args();source=args.source.resolve();ext=source/"browser-extension";out=args.out.resolve()
    out.mkdir(parents=True,exist_ok=False)
    def fingerprint():
        c,t=subprocess.check_output(["git","-C",str(source),"rev-parse","HEAD","HEAD^{tree}"],text=True).splitlines()
        files=["download-center.js","candidate-browser.js","background.js","post-assets.js"]
        return {"commit":c,"tree":t,"blobs":{f:hashlib.sha256((ext/f).read_bytes()).hexdigest() for f in files},
                "clean":not subprocess.check_output(["git","-C",str(source),"diff","HEAD","--",*[f"browser-extension/{x}" for x in files]])}
    before=fingerprint();assert (before["commit"],before["tree"],before["clean"])==(args.expect_commit,args.expect_tree,True)
    report={"source_before":before,"scope":"actual browser UI/files + explicit API/engine adapters; NOT installed MV3/WASM encoding",
            "checks":{},"metrics":{},"errors":[],"external_blocked":[],"request_paths":[]}
    def check(name,condition):
        report["checks"][name]=bool(condition);print(("PASS" if condition else "FAIL"),name,flush=True);return bool(condition)
    with tempfile.TemporaryDirectory(prefix="galaxy-owned-extension-adapter-",dir="/tmp") as tmp:
        base=Path(tmp)
        for k,v in (("HOME","home"),("TMPDIR","tmp"),("XDG_CONFIG_HOME","cfg"),("XDG_CACHE_HOME","cache"),("XDG_DATA_HOME","data"),("XDG_STATE_HOME","state"),("XDG_RUNTIME_DIR","run")):
            p=base/v;p.mkdir(mode=0o700);os.environ[k]=str(p)
        mp4=base/"owned-silent.mp4"
        subprocess.run(["ffmpeg","-nostdin","-v","error","-f","lavfi","-i","testsrc2=size=96x64:rate=10","-t","1","-an","-c:v","libx264","-threads","1","-movflags","+faststart",str(mp4)],check=True)
        movie=mp4.read_bytes();report["fixture_mp4"]={"bytes":len(movie),"sha256":hashlib.sha256(movie).hexdigest(),"self_generated_no_audio":True}
        options=(ext/"options.html").read_text(encoding="utf-8")
        for script in ("download-center.js","media-lab.js","native-client.js","options.js"):
            options=options.replace(f'<script type="module" src="{script}"></script>',"",1)
        options=options.replace("</body>",'<script type="module" src="/qa/adapter.js"></script></body>',1)
        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                path=urlsplit(self.path).path
                host=self.headers.get("Host","")
                report["request_paths"].append({"host":host.split(":")[0],"path":path})
                if path=="/options.html": data,mime=options.encode(),"text/html"
                elif path.startswith("/note/"):
                    page_id=path.split("/")[-1];origin=("https://" if isinstance(self.connection,ssl.SSLSocket) else "http://")+host
                    payload={"aweme_id":page_id,"images":[origin+f"/gallery-{i:02}.png" for i in range(1,26)],"desc":"Owned synthetic gallery only"}
                    data=("<!doctype html><meta charset=utf-8><h1>Owned structured gallery</h1><script id='owned-structured-data' type='application/json'>"+
                        json.dumps(payload)+"</script><script type='module' src='/qa/adapter.js'></script>").encode()
                    mime="text/html"
                elif path in ASSETS:data,mime=ASSETS[path],"image/png"
                elif path=="/qa/adapter.js":data,mime=ADAPTER.encode(),"application/javascript"
                elif path=="/vendor/ffmpeg/index.js":data,mime=ENGINE_ADAPTER.encode(),"application/javascript"
                elif path=="/vendor/core/ffmpeg-core.js":data,mime=b"/* fixture detection only, not WASM */","application/javascript"
                elif path=="/options.css":data,mime=(ext/"options.css").read_bytes(),"text/css"
                elif path.startswith("/source/") and Path(path).name in {"background.js","candidate-browser.js","post-assets.js","media-core.js","settings-core.js","handoff-policy.js","download-center.js","download-center-core.js","stream-core.js","media-lab.js","media-lab-core.js","native-client.js","options.js"}:
                    data,mime=(ext/Path(path).name).read_bytes(),"application/javascript"
                else:self.send_error(404);return
                self.send_response(200);self.send_header("Content-Type",mime);self.send_header("Content-Length",str(len(data)));self.send_header("Cache-Control","no-store");self.end_headers();self.wfile.write(data)
            def log_message(self,*_):pass
        # Existing isolated product-fixture CA helper. The synthetic
        # allowlisted gallery needs a secure context for crypto.randomUUID;
        # trust a temporary CA only in its private Chromium NSS home.
        local_tls_fixture.PAGE_HOST=FAKE_GALLERY
        local_tls_fixture.IMAGE_HOST=FAKE_GALLERY
        ca,leaf,key=local_tls_fixture.certificates(base)
        browser_env=local_tls_fixture.browser_home(base,ca)
        with ThreadingHTTPServer(("127.0.0.1",0),Handler) as server, ThreadingHTTPServer(("127.0.0.1",0),Handler) as secure_server, sync_playwright() as pw:
            tls=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            tls.load_cert_chain(str(leaf),str(key))
            secure_server.socket=tls.wrap_socket(secure_server.socket,server_side=True)
            Thread(target=server.serve_forever,daemon=True).start()
            Thread(target=secure_server.serve_forever,daemon=True).start()
            ip=f"http://127.0.0.1:{server.server_port}";gallery=f"https://{FAKE_GALLERY}:{secure_server.server_port}"
            browser=pw.chromium.launch(executable_path=str(args.chromium.resolve()),headless=True,chromium_sandbox=True,env=browser_env,
                args=["--disable-background-networking","--disable-sync","--no-first-run","--disable-component-update","--no-proxy-server",
                      f"--host-resolver-rules=MAP {FAKE_GALLERY} 127.0.0.1, MAP * ~NOTFOUND, EXCLUDE 127.0.0.1, EXCLUDE localhost"])
            try:
                for case in args.case or ("direct-search","direct-journal-refresh","media-search","media-save-cancel","media-processing-cancel","gallery","gallery-all-failed","gallery-replaced","gallery-disappeared","gallery-spa-change","gallery-ignored","gallery-overlay-before","gallery-overlay-mid","gallery-overlay-hidden","gallery-malformed-ack"):
                    ctx=browser.new_context(accept_downloads=True,viewport={"width":1280,"height":900},service_workers="block")
                    def route_owned(route):
                        u=urlsplit(route.request.url)
                        if u.scheme in ("blob","data") or (f"{u.scheme}://{u.netloc}" in (ip,gallery)):route.continue_()
                        else:report["external_blocked"].append(f"{u.scheme}://{u.netloc}");route.abort()
                    ctx.route("**/*",route_owned)
                    page=ctx.new_page();page.set_default_timeout(4000);saved=[];page_errors=[]
                    page.on("download",lambda d:saved.append(d));page.on("pageerror",lambda e:page_errors.append(str(e)[:300]))
                    def wait(pred,sec=8):
                        stop=time.monotonic()+sec
                        while time.monotonic()<stop:
                            if pred():return True
                            page.wait_for_timeout(45)
                        return False
                    def shot(name):page.screenshot(path=str(out/(case+"-"+name+".png")),timeout=5000)
                    def fixture():
                        return page.evaluate("()=>({attempts:[...fixture.attempts],accepted:fixture.accepted.map(x=>({id:x.id,path:x.path,sha:x.sha})),history:fixture.history(),revoked:fixture.revoked.length,observedMessages:fixture.observedMessages})")
                    def verify_download_bytes(expected_count):
                        assert wait(lambda:len(saved)>=expected_count,12),f"actual browser saves missing: {len(saved)}/{expected_count}"
                        actual=[]
                        for d in saved:
                            path=Path(d.path());actual.append(hashlib.sha256(path.read_bytes()).hexdigest())
                        expected=[hashlib.sha256(movie if x["path"]=="blob" else ASSETS[x["path"]]).hexdigest() for x in fixture()["accepted"]]
                        return len(actual)==expected_count and sorted(actual)==sorted(expected),actual
                    try:
                        if case.startswith("gallery"):
                            page.goto(gallery+"/note/202600001",wait_until="domcontentloaded")
                            assert wait(lambda:page.evaluate("()=>!!window.fixture?.ready"))
                            check(case+"_secure_owned_fixture_context",page.evaluate("()=>isSecureContext&&typeof crypto.randomUUID==='function'"))
                            actual=page.evaluate("()=>GalaxyPostAssets.fromPage(document,location.href)?.images.length")
                            check(case+"_real_structured_parser_has_25_images",actual==25)
                            cdp=ctx.new_cdp_session(page);cdp.send("DOM.enable")
                            def node(sel):return shadow_node(cdp,HOST,sel)
                            def value(sel,expr):return node_value(cdp,node(sel),"function(){return "+expr+"}")
                            def click():click_node(page,cdp,node(".toolbar button:last-child"))
                            def status():return value(".status","this.textContent")
                            def settled():return not value(".toolbar button:last-child","this.disabled")
                            def paths(indices):return [f"/gallery-{i:02}.png" for i in indices]
                            assert wait(lambda:bool(node(".toolbar button:last-child")) and settled())
                            started=time.monotonic()
                            if case=="gallery":
                                page.evaluate("()=>{fixture.reject('/gallery-03.png');fixture.loseAck('/gallery-04.png')}")
                                click();assert wait(lambda:len(fixture()["attempts"])>=20 and settled())
                                first=fixture();first_status=status();shot("first")
                                check("gallery_first_batch_20_attempts_19_actual_acceptances",len(first["attempts"])==20 and len(first["accepted"])==19)
                                check("gallery_discloses_unknown_receipt_and_remaining_without_claiming_complete",
                                      "回执未确认 1" in first_status and "仍待提交 6" in first_status and "提交失败 1" in first_status)
                                click();assert wait(settled)
                                second=fixture();second_status=status();shot("retry")
                                expected=paths([21,22,23,24,25,3])
                                check("gallery_repeat_only_unattempted_then_definite_failure_no_unknown",second["attempts"][20:]==expected)
                                check("gallery_all_25_distinct_accepted_once",len(second["accepted"])==25 and len({x["path"] for x in second["accepted"]})==25)
                                click();assert wait(settled)
                                third=fixture();third_status=status();shot("all-done")
                                check("gallery_completed_and_unknown_are_not_blindly_resubmitted",third["attempts"]==second["attempts"])
                                check("gallery_no_pending_but_unknown_explicitly_requires_browser_check",
                                      "回执未确认" in third_status and "不重复提交" in third_status and "24" in third_status)
                                page.evaluate("()=>fixture.newGallery()")
                                assert wait(settled)
                                before_new=len(fixture()["attempts"]);click();assert wait(settled)
                                final=fixture();shot("new-page")
                                check("gallery_new_exact_page_can_select_same_urls_explicitly",final["attempts"][before_new:]==paths([1,2]))
                                report["metrics"][case]={"first":first,"second":second,"third":third,"final":final,"statuses":[first_status,second_status,third_status,status()]}
                            elif case=="gallery-all-failed":
                                page.evaluate("paths=>fixture.rejectMany(paths)",paths(range(1,21)))
                                click();assert wait(lambda:len(fixture()["attempts"])>=20 and settled())
                                first=fixture();shot("all-first-20-rejected")
                                check("gallery_all_first_20_rejected_no_browser_accepts",first["attempts"]==paths(range(1,21)) and not first["accepted"])
                                click();assert wait(settled)
                                second=fixture();shot("unattempted-prioritized")
                                check("gallery_all_failed_does_not_starve_next_five",second["attempts"][20:]==paths([21,22,23,24,25,*range(1,16)]))
                                click();assert wait(settled)
                                final=fixture();shot("all-accepted")
                                check("gallery_all_failed_retries_eventually_exact_25_unique",final["attempts"][40:]==paths(range(16,21)) and len(final["accepted"])==25 and len({x["path"] for x in final["accepted"]})==25)
                                report["metrics"][case]={"first":first,"second":second,"final":final,"status":status()}
                            elif case in ("gallery-replaced","gallery-disappeared","gallery-spa-change"):
                                page.evaluate("()=>fixture.hold()");click()
                                assert wait(lambda:len(fixture()["attempts"])==1)
                                if case=="gallery-replaced":page.evaluate("()=>fixture.replaceSamePage([24,25])")
                                elif case=="gallery-disappeared":page.evaluate("()=>fixture.removeSamePage()")
                                else:page.evaluate("()=>fixture.newGallery()")
                                page.evaluate("()=>fixture.release()")
                                assert wait(settled)
                                first=fixture();first_status=status();shot("stopped")
                                check(case+"_old_remaining_sources_not_submitted",first["attempts"]==paths([1]) and len(first["accepted"])==1 and "停止提交" in first_status)
                                click();assert wait(settled)
                                final=fixture();shot("explicit-new-choice")
                                expected=[] if case=="gallery-disappeared" else paths([24,25] if case=="gallery-replaced" else [1,2])
                                check(case+"_next_click_uses_only_actual_current_gallery",final["attempts"][1:]==expected)
                                report["metrics"][case]={"first":first,"final":final,"statuses":[first_status,status()]}
                            elif case in ("gallery-overlay-before","gallery-overlay-mid","gallery-overlay-hidden"):
                                mid=case=="gallery-overlay-mid";hidden=case=="gallery-overlay-hidden"
                                if mid:
                                    page.evaluate("()=>fixture.hold()");click()
                                    assert wait(lambda:len(fixture()["attempts"])==1)
                                page.evaluate("visible=>fixture.setAccessOverlay(visible)",not hidden)
                                check(case+"_fixture_overlay_visibility_and_existing_hydration",
                                      page.evaluate("()=>({visible:!!document.getElementById('owned-blocker').getClientRects().length,images:GalaxyPostAssets.fromPage(document,location.href)?.images.length})")=={"visible":not hidden,"images":25})
                                if mid:page.evaluate("()=>fixture.release()")
                                else:click()
                                assert wait(settled)
                                first=fixture();first_status=status();shot("first")
                                expected=paths(range(1,21)) if hidden else paths([1]) if mid else []
                                check(case+"_only_allowed_admissions_and_messages",first["attempts"]==expected and len(first["accepted"])==len(expected) and len(first["observedMessages"])==len(expected))
                                if hidden:check(case+"_hidden_overlay_does_not_block_current_gallery","已提交 20" in first_status)
                                else:
                                    check(case+"_explicit_unavailable_or_stopped",("停止提交" if mid else "本次未提交新图片") in first_status)
                                    click();assert wait(settled)
                                    check(case+"_explicit_retry_while_blocked_zero_extra_messages",fixture()["observedMessages"]==first["observedMessages"] and "本次未提交新图片" in status())
                                final=fixture();shot("final")
                                report["metrics"][case]={"first":first,"final":final,"statuses":[first_status,status()]}
                            elif case=="gallery-malformed-ack":
                                page.evaluate("()=>{fixture.replaceSamePage([1,2,3,4,5]);fixture.malformedAck('/gallery-01.png','missing');fixture.malformedAck('/gallery-02.png','negative');fixture.malformedAck('/gallery-03.png','fractional');fixture.malformedAck('/gallery-04.png','string')}")
                                click();assert wait(settled)
                                first=fixture();first_status=status();shot("first")
                                check(case+"_five_real_adapter_acceptances",first["attempts"]==paths(range(1,6)) and len(first["accepted"])==5)
                                check(case+"_only_valid_integer_receipt_counted_confirmed","已提交 1" in first_status and "回执未确认 4" in first_status)
                                click();assert wait(settled)
                                final=fixture();shot("retry")
                                check(case+"_no_duplicate_submission_and_unknown_reported",final["observedMessages"]==first["observedMessages"] and "另有 4 项回执未确认" in status() and "不重复提交" in status())
                                report["metrics"][case]={"first":first,"final":final,"statuses":[first_status,status()]}
                            else:
                                # Real background's existing ignored-domain
                                # settings gate, not a mocked policy outcome.
                                assert page.evaluate("()=>fixture.ignoreGallery()")["ok"]
                                click();assert wait(settled)
                                final=fixture();shot("policy-denial")
                                check("gallery_ignored_policy_stops_after_first_explicit_refusal",len(final["observedMessages"])==1 and not final["attempts"] and not final["accepted"]
                                      and "停止提交" in status() and "提交失败 1" in status() and "未提交 24" in status())
                                report["metrics"][case]={"final":final,"status":status()}
                            check(case+"_every_adapter_accepted_response_has_exact_real_browser_fetched_png",
                                  all(x["sha"]==hashlib.sha256(ASSETS[x["path"]]).hexdigest() for x in final["accepted"]))
                            # Chromium's ordinary web-page multi-file policy is
                            # deliberately NOT relaxed; actual saves may be a
                            # subset. This is different from installed MV3.
                            if final["accepted"]:
                                assert wait(lambda:len(saved)>0,5),"no actual gallery save"
                            page.wait_for_timeout(500)
                            actual_hashes=[hashlib.sha256(Path(d.path()).read_bytes()).hexdigest() for d in saved]
                            expected_hashes=[x["sha"] for x in final["accepted"]]
                            check(case+"_actual_browser_saved_subset_exact_png_bytes",
                                  bool(actual_hashes)==bool(final["accepted"]) and not (Counter(actual_hashes)-Counter(expected_hashes)))
                            report["metrics"][case].update(actual_browser_saved_count=len(actual_hashes),
                                actual_saved_sha256=actual_hashes,adapter_accepted_count=len(final["accepted"]),elapsed_fixture_seconds=round(time.monotonic()-started,3))
                        else:
                            page.goto(ip+"/options.html",wait_until="domcontentloaded")
                            assert wait(lambda:page.evaluate("()=>!!window.fixture?.ready"))
                            assert wait(lambda:"设置已加载" in page.locator("#status").inner_text())
                            assert wait(lambda:"暂无下载任务" in page.locator("#download-list").inner_text())
                            if case.startswith("direct"):
                                if case=="direct-search":page.evaluate("()=>fixture.failSearchAfterDownload()")
                                else:page.evaluate("()=>fixture.failJournalAndRefresh()")
                                page.locator("#direct-url").fill(ip+"/owned-direct.png")
                                page.locator("#direct-form button[type=submit]").click()
                                assert wait(lambda:len(fixture()["accepted"])==1 and page.locator("#direct-form button[type=submit]").is_enabled())
                                status=page.locator("#download-status").inner_text()
                                shot("accepted")
                                check(case+"_exactly_one_browser_acceptance",len(fixture()["accepted"])==1)
                                check(case+"_acceptance_status_not_replaced_with_generic_error",("已提交" in status or "已开始下载" in status) and "fixture" not in status)
                                good,hashes=verify_download_bytes(1);check(case+"_actual_saved_png_bytes",good)
                                report["metrics"][case]={"status":status,"receipt":fixture(),"saved_sha256":hashes}
                            else:
                                assert wait(lambda:page.locator("#media-run").is_enabled())
                                page.locator("#media-file").set_input_files(str(mp4))
                                page.locator("#media-format").select_option("mp4")
                                if case=="media-search":page.evaluate("()=>fixture.failSearchAfterDownload()")
                                elif case=="media-save-cancel":page.evaluate("()=>fixture.hold()")
                                elif case=="media-processing-cancel":page.evaluate("()=>fixture.holdProcessing()")
                                page.locator("#media-run").click()
                                if case=="media-processing-cancel":
                                    assert wait(lambda:page.evaluate("()=>fixture.processingEntered"))
                                    check("media_processing_cancel_still_available",page.locator("#media-cancel").is_enabled())
                                    page.locator("#media-cancel").click()
                                    assert wait(lambda:page.locator("#media-run").is_enabled())
                                    check("media_real_processing_cancel_no_browser_submission",not fixture()["attempts"] and
                                          "任务已取消" in page.locator("#media-status").inner_text())
                                    shot("processing-cancelled")
                                    page.locator("#media-run").click()
                                assert wait(lambda:len(fixture()["attempts"])==1)
                                if case=="media-save-cancel":
                                    cancel=page.locator("#media-cancel")
                                    can_cancel=cancel.is_enabled()
                                    awaiting=page.locator("#media-status").inner_text()
                                    shot("save-pending")
                                    check("media_handoff_processing_cancel_disabled_and_explained",not can_cancel and "浏览器" in awaiting)
                                    if can_cancel:
                                        # Old genuine user click; do not force a disabled button.
                                        cancel.click();shot("old-cancel-click")
                                    page.evaluate("()=>fixture.release()")
                                assert wait(lambda:len(fixture()["accepted"])==1 and page.locator("#media-run").is_enabled())
                                status=page.locator("#media-status").inner_text()
                                accepted=fixture();shot("accepted")
                                check(case+"_accepted_status_truthful",("已提交保存任务" in status) and "fixture" not in status)
                                check(case+"_accepted_id_remembered",accepted["history"]==[1])
                                check(case+"_blob_not_revoked_before_terminal_receipt",accepted["revoked"]==0)
                                good,hashes=verify_download_bytes(1);check(case+"_actual_saved_silent_fixture_bytes",good)
                                page.evaluate("()=>fixture.finish(1)")
                                assert wait(lambda:fixture()["revoked"]>=1)
                                check(case+"_blob_released_at_terminal_event_only_once",fixture()["revoked"]==1)
                                report["metrics"][case]={"status":status,"receipt_before_terminal":accepted,"receipt_after_terminal":fixture(),"saved_sha256":hashes}
                        check(case+"_no_page_exception",not page_errors)
                    except Exception as exc:
                        report["errors"].append({"case":case,"error":str(exc)[:650],"page_errors":page_errors})
                        try:shot("exception")
                        except Exception:pass
                    finally:ctx.close()
            finally:browser.close();server.shutdown();secure_server.shutdown()
    report["source_after"]=fingerprint()
    check("source_unchanged",report["source_after"]==report["source_before"])
    check("no_external_network_requests",all(x["host"] in ("127.0.0.1",FAKE_GALLERY) for x in report["request_paths"]))
    (out/"report.json").write_text(json.dumps(report,ensure_ascii=False,indent=2))
    print(json.dumps({"checks":len(report["checks"]),"passed":sum(report["checks"].values()),"errors":report["errors"]},ensure_ascii=False),flush=True)
    return 0 if all(report["checks"].values()) and not report["errors"] else 1

if __name__=="__main__":raise SystemExit(main())
