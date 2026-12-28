"""Real Chromium hot-refresh paint reuse and changed-inventory boundaries.

Actual content/background/list UI, controlled extension API module adapter.
Only loopback self-owned fixtures. Controlled response projections explicitly
exercise same-id fields/order/empty/malformed/error, not access or download
authorization. Real mutation upgrades, worker turnover, filter/message
lifecycle and trusted keyboard/mouse separately. No actual save or handoff.
"""
from __future__ import annotations
import argparse,hashlib,json,os,subprocess,tempfile,time
from pathlib import Path
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from threading import Thread
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright
from test_candidate_recovery_adapter_browser import PAGE,JS,ASSETS as OWNED_ASSETS,FILES,HOST
from test_history_browser import shadow_node,node_value,click_node

ASSETS={**OWNED_ASSETS,"/owned-upgrade.png":OWNED_ASSETS["/owned-dom.png"]}
EXTRA=r"""
let observedRoot=null,paintObserver=null,observedPaint=null,heldFocus=null;
const realAttach=Element.prototype.attachShadow;
Element.prototype.attachShadow=function(options){
  const root=realAttach.call(this,options);if(this.id==='galaxy-candidate-browser-host')observedRoot=root;return root;
};
const list=()=>observedRoot?.querySelector('.list');
const tabs=()=>observedRoot?.querySelector('.tabs');
const rows=()=>[...(list()?.querySelectorAll('.row')||[])];
const controls=()=>rows().map(r=>[r.querySelector('input'),r.querySelector('.actions button[data-direct-control]'),r.querySelector('.actions button.primary')]);
fixture.hotView=()=>{
  if(!list())return null;
  const r=rows();
  return {open:observedRoot.querySelector('.dialog').classList.contains('open'),rows:r.length,
    labels:r.map(x=>x.querySelector('.label')?.textContent),
    checked:r.flatMap((x,i)=>x.querySelector('input')?.checked?[i]:[]),
    disabledDirect:[...list().querySelectorAll('[data-direct-control]')].filter(x=>x.disabled).length,directControls:list().querySelectorAll('[data-direct-control]').length,
    tabs:[...tabs().children].map(x=>x.textContent),activeFilter:tabs().querySelector('.active')?.textContent,
    scrollTop:list().scrollTop,scrollHeight:list().scrollHeight,clientHeight:list().clientHeight,
    active:observedRoot.activeElement?{text:observedRoot.activeElement.textContent,tag:observedRoot.activeElement.tagName}:null,
    status:observedRoot.querySelector('.status').textContent,batch:observedRoot.querySelector('.toolbar button:nth-of-type(3)').textContent};
};
fixture.recordMountedView=()=>{
  if(paintObserver)paintObserver.disconnect();
  const currentRows=rows(),currentControls=controls();
  observedPaint={rows:currentRows,controls:currentControls,tabs:[...tabs().children],
     allChildren:[...list().children],focus:observedRoot.activeElement,view:fixture.hotView(),changes:{list:0,tabs:0,added:0,removed:0},from:messages.length};
  paintObserver=new MutationObserver(records=>{
    for(const x of records){if(x.target===list())observedPaint.changes.list++;else if(x.target===tabs())observedPaint.changes.tabs++;
      observedPaint.changes.added+=x.addedNodes.length;observedPaint.changes.removed+=x.removedNodes.length}
  });
  paintObserver.observe(list(),{childList:true});paintObserver.observe(tabs(),{childList:true});
};
fixture.observedListChanges=()=>observedPaint?.changes.list||0;
fixture.compareMountedView=()=>{
  paintObserver.disconnect();paintObserver=null;
  const before=observedPaint,after=fixture.hotView();
  const same=(a,b)=>a.length===b.length&&a.every((v,i)=>v===b[i]);
  const afterControls=controls();
  return {before:before.view,after,changes:before.changes,
    sameRows:same(before.rows,rows()),samePlaceholderAndRows:same(before.allChildren,[...list().children]),
    sameControls:same(before.controls.flat(),afterControls.flat()),
    sameTabs:same(before.tabs,[...tabs().children]),
    sameFocus:before.focus===observedRoot.activeElement,priorFocusConnected:!!before.focus?.isConnected,
    messages:messages.slice(before.from),receipts:ownedReceipts.slice()};
};
fixture.hotPressure=n=>{
  const f=document.createDocumentFragment();
  for(let i=0;i<n;i++){const x=document.createElement('meta');x.setAttribute('property','og:image');x.content='/owned-hot-'+i+'.png';f.append(x)}
  document.head.append(f);
};
fixture.addResourceLimit=()=>{
  const picture=document.createElement('picture'),src=document.createElement('source');
  src.srcset='data:x 1x,'.repeat(7000);picture.id='owned-hot-budget';picture.append(src);document.body.append(picture);
};
fixture.removeResourceLimit=()=>document.getElementById('owned-hot-budget')?.remove();
fixture.addUpgradeMeta=()=>{
  const meta=document.createElement('meta');meta.setAttribute('property','og:image');meta.content='/owned-upgrade.png';document.head.append(meta);
};
fixture.upgradeActualDom=()=>{
  const image=document.createElement('img');image.src='/owned-upgrade.png';image.alt='Owned actual upgraded source';image.width=96;image.height=96;
  document.body.append(image);
};
fixture.projectNext=mode=>nextProjection=mode;
fixture.projectionRecords=()=>usedProjections.slice();
fixture.holdReceipt=()=>{receiptGate=new Promise(r=>releaseReceipt=r);receiptEntered=false};
fixture.releaseReceipt=()=>{const r=releaseReceipt;receiptGate=null;releaseReceipt=null;r()};
fixture.receiptEntered=()=>receiptEntered;
fixture.holdRecoveryReply=()=>{recoveryReplyGate=new Promise(r=>releaseRecoveryReply=r);recoveryReplyEntered=false};
fixture.releaseRecoveryReply=()=>{const r=releaseRecoveryReply;recoveryReplyGate=null;releaseRecoveryReply=null;r()};
fixture.recoveryReplyEntered=()=>recoveryReplyEntered;
fixture.pageResetMessage=()=>{for(const fn of contentListeners)fn({type:'galaxy:page-reset'})};
fixture.browserPageReset=async()=>{await dispatch({type:'galaxy:page-reset',pageUrl:location.href});fixture.pageResetMessage()};
fixture.rememberActualFocus=()=>{heldFocus=observedRoot.activeElement;return !!heldFocus};
fixture.actualFocusStillHeld=()=>heldFocus===observedRoot.activeElement;
fixture.focusMatches=selector=>!!observedRoot.activeElement?.matches(selector);
"""
PROJECTION=r"""
if(msg.type==='galaxy:get-candidates'&&nextProjection){
  const mode=nextProjection;nextProjection=null;value=structuredClone(value);
  if(mode==='order'){
    const first=value.candidates.shift();value.candidates.push(first);
  }else if(mode==='metadata'){
    value.candidates[0]={...value.candidates[0],label:'Owned public metadata projection',source:'meta-media',width:120,height:100,qualityLabel:'120×100',rankScore:37};
  }else if(mode==='flags'){
    const i=value.candidates.findIndex(c=>c.directDownload);
    value.candidates[i]={...value.candidates[i],directDownload:false,galaxyHandoff:true};
  }else if(mode==='empty'){
    value={ok:true,count:0,candidates:[]};
  }else if(mode==='error'){
    value={ok:false,error:'Owned fixture controlled snapshot error'};
  }else if(mode==='bad-count'){
    value.count=value.candidates.length+1;
  }else if(mode==='duplicate-id'){
    value.candidates[1]={...value.candidates[1],id:value.candidates[0].id};
  }
  usedProjections.push({mode,value:structuredClone(value)});
}
"""
def adapter(base):
    a=base.index("  downloads:{async download(spec){")
    b=base.index("\n  }},\n  tabs:",a)
    fake="""  downloads:{async download(spec){
    const u=new URL(spec.url);if(u.origin!==location.origin)throw Error('nonfixture action refused');
    downloads.push(u.pathname);receiptEntered=true;if(receiptGate)await receiptGate;
    const id=++receiptSeq;ownedReceipts.push({path:u.pathname,id});return id;"""
    base=base[:a]+fake+base[b:]
    assert base.count("answered=true;row.ok=value?.ok;")==1
    base=base.replace("      resolve(value)});","      if(msg.type==='galaxy:rediscover-current-dom'&&recoveryReplyGate){recoveryReplyEntered=true;recoveryReplyGate.then(()=>resolve(value));return}\n      resolve(value)});",1)
    return """let nextProjection=null,usedProjections=[],receiptGate=null,releaseReceipt=null,receiptEntered=false,receiptSeq=0,ownedReceipts=[],recoveryReplyGate=null,releaseRecoveryReply=null,recoveryReplyEntered=false;
"""+base.replace(
        "answered=true;row.ok=value?.ok;","answered=true;"+PROJECTION+"row.ok=value?.ok;",1)+EXTRA
CASES=("same-hot","limit-flags","actual-metadata","projected-fields-order","empty-error-invalid","filter-worker-reopen","pending-lock","crossed-submission","no-discovery")

def main():
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument("--source",type=Path,required=True);ap.add_argument("--expect-commit",required=True);ap.add_argument("--expect-tree",required=True)
    ap.add_argument("--chromium",type=Path,required=True);ap.add_argument("--out",type=Path,required=True);ap.add_argument("--case",action="append",choices=CASES);a=ap.parse_args()
    source=a.source.resolve();ext=source/"browser-extension";out=a.out.resolve();out.mkdir(parents=True,exist_ok=False)
    def fingerprint():
        c,t=subprocess.check_output(["git","-C",str(source),"rev-parse","HEAD","HEAD^{tree}"],text=True).splitlines()
        return {"commit":c,"tree":t,"clean":not subprocess.check_output(["git","-C",str(source),"diff","HEAD","--",*[f"browser-extension/{x}" for x in FILES]]),"sha256":{f:hashlib.sha256((ext/f).read_bytes()).hexdigest() for f in FILES}}
    before=fingerprint();assert(before["commit"],before["tree"],before["clean"])==(a.expect_commit,a.expect_tree,True)
    fixture_js=adapter(JS);report={"source_before":before,"scope":"actual Chromium DOM/keyboard/mouse and controlled extension API module adapter, not installed MV3; projected public snapshots labeled","checks":{},"metrics":{},"errors":[],"external_blocked":[],"requests":[]}
    def check(name,passed):report["checks"][name]=bool(passed);print("PASS" if passed else "FAIL",name,flush=True)
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            path=urlsplit(self.path).path;report["requests"].append(path)
            if path=="/":data,mime=PAGE.encode(),"text/html"
            elif path=="/adapter.js":data,mime=fixture_js.encode(),"application/javascript"
            elif path in ASSETS:data,mime=ASSETS[path],"image/png"
            elif path.startswith("/source/") and Path(path).name in FILES:data,mime=(ext/Path(path).name).read_bytes(),"application/javascript"
            else:self.send_error(404);return
            self.send_response(200);self.send_header("Content-Type",mime);self.send_header("Content-Length",str(len(data)));self.send_header("Cache-Control","no-store");self.end_headers();self.wfile.write(data)
        def log_message(self,*_):pass
    with tempfile.TemporaryDirectory(prefix="galaxy-hot-stamp-owned-",dir="/tmp") as tmp,ThreadingHTTPServer(("127.0.0.1",0),Handler) as server,sync_playwright() as pw:
        base=Path(tmp)
        for k,v in (("HOME","home"),("TMPDIR","tmp"),("XDG_CONFIG_HOME","cfg"),("XDG_CACHE_HOME","cache"),("XDG_DATA_HOME","data"),("XDG_STATE_HOME","state"),("XDG_RUNTIME_DIR","run")):
            p=base/v;p.mkdir(mode=0o700);os.environ[k]=str(p)
        Thread(target=server.serve_forever,daemon=True).start();origin=f"http://127.0.0.1:{server.server_port}"
        browser=pw.chromium.launch(executable_path=str(a.chromium.resolve()),headless=True,chromium_sandbox=True,
          args=["--disable-background-networking","--disable-sync","--no-first-run","--disable-component-update","--no-proxy-server","--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1, EXCLUDE localhost"])
        try:
            for case in a.case or CASES:
                ctx=browser.new_context(viewport={"width":1280,"height":900},device_scale_factor=1,service_workers="block",accept_downloads=False)
                def route(r):
                    u=urlsplit(r.request.url)
                    if f"{u.scheme}://{u.netloc}"==origin:r.continue_()
                    else:report["external_blocked"].append(f"{u.scheme}://{u.netloc}");r.abort()
                ctx.route("**/*",route);page=ctx.new_page();page.set_default_timeout(10000);errors=[];actual_downloads=[]
                page.on("pageerror",lambda e:errors.append(str(e)));page.on("download",lambda d:actual_downloads.append(d.url))
                def wait(fn,sec=8):
                    stop=time.monotonic()+sec
                    while time.monotonic()<stop:
                        if fn():return True
                        page.wait_for_timeout(30)
                    return False
                def view():return page.evaluate("()=>fixture.hotView()")
                def snap():return page.evaluate("()=>fixture.snapshot()")
                def record():page.evaluate("()=>fixture.recordMountedView()")
                def result(name):
                    page.wait_for_timeout(100);v=page.evaluate("()=>fixture.compareMountedView()");report["metrics"][case+"_"+name]=v;shot(name);return v
                def shot(name):page.screenshot(path=str(out/f"{case}-{name}.png"))
                def node(sel):return shadow_node(cdp,HOST,sel)
                def click(sel):click_node(page,cdp,node(sel))
                def refresh():
                    click(".toolbar button:nth-of-type(2)")
                    assert wait(lambda:view() and "正在读取" not in view()["status"])
                def unchanged(v):
                    return v["sameRows"] and v["samePlaceholderAndRows"] and v["sameControls"] and v["sameTabs"] and v["changes"]["list"]==0 and v["changes"]["tabs"]==0
                def rebuilt(v):return not v["samePlaceholderAndRows"] and v["changes"]["list"]>0 and not v["sameTabs"]
                def actual_scan(v):return any(x["type"]=="galaxy:rediscover-current-dom" for x in v["messages"])
                def focus(selector):
                    for _ in range(45):
                        if page.evaluate("s=>fixture.focusMatches(s)",selector):return True
                        page.keyboard.press("Tab")
                    return False
                try:
                    page.goto(origin,wait_until="load");assert wait(lambda:page.evaluate("()=>!!window.fixture?.ready"))
                    assert wait(lambda:snap()["count"]==3)
                    if case in ("same-hot","limit-flags"):page.evaluate("()=>fixture.hotPressure(205)")
                    elif case=="actual-metadata":page.evaluate("()=>fixture.addUpgradeMeta()")
                    page.wait_for_timeout(300);page.evaluate("()=>fixture.open()")
                    expected=200 if case in ("same-hot","limit-flags") else 4 if case=="actual-metadata" else 3
                    assert wait(lambda:view() and view()["rows"]==expected and "已加载" in view()["status"])
                    cdp=ctx.new_cdp_session(page);cdp.send("DOM.enable")
                    before_ids=[x["id"] for x in snap()["candidates"]]
                    if case=="same-hot":
                        # Real scroll and click last available image checkbox.
                        l=node(".list");center=node_value(cdp,l,"function(){const r=this.getBoundingClientRect();return [r.x+r.width/2,r.y+r.height/2]}")
                        page.mouse.move(*center);page.mouse.wheel(0,50000);page.wait_for_timeout(100)
                        click(".row:last-child input");assert wait(lambda:view()["checked"]==[199])
                        record()
                        # Keep user keyboard focus on a real row while the
                        # live inventory scan is delayed; it may not be stolen.
                        page.evaluate("()=>fixture.holdTab()");click(".toolbar button:nth-of-type(2)")
                        assert wait(lambda:"正在读取" in view()["status"])
                        assert focus(".row:first-child input"),"trusted Tab to row during held recovery failed"
                        assert page.evaluate("()=>fixture.rememberActualFocus()")
                        page.evaluate("()=>fixture.releaseTab()");assert wait(lambda:"已加载" in view()["status"])
                        v=result("same");check(case+"_all_rows_tabs_controls_reused",unchanged(v) and actual_scan(v))
                        check(case+"_same_ids_selection_and_latest_user_focus",before_ids==[x["id"] for x in snap()["candidates"]] and v["after"]["checked"]==[199] and page.evaluate("()=>fixture.actualFocusStillHeld()"))
                    elif case=="limit-flags":
                        page.evaluate("()=>fixture.addResourceLimit()");page.wait_for_timeout(300);record();refresh()
                        v=result("budget-warning");check(case+"_same_inventory_updated_resource_warning",unchanged(v) and actual_scan(v) and "资源上限" in v["after"]["status"])
                        page.evaluate("()=>fixture.removeResourceLimit()");page.wait_for_timeout(300);record();refresh()
                        v=result("budget-cleared");check(case+"_same_inventory_clears_resource_warning",unchanged(v) and "资源上限" not in v["after"]["status"] and "200候选上限" in v["after"]["status"])
                    elif case=="actual-metadata":
                        old=snap();target=next(x for x in old["candidates"] if x["label"]=="og:image")
                        page.evaluate("()=>fixture.upgradeActualDom()")
                        assert wait(lambda:any(x["label"]=="Owned actual upgraded source" for x in snap()["candidates"]))
                        upgraded=next(x for x in snap()["candidates"] if x["label"]=="Owned actual upgraded source")
                        assert upgraded["id"]==target["id"],"fixture did not preserve actual existing candidate ID"
                        record();refresh();v=result("real-metadata");check(case+"_same_id_real_metadata_update_rebuilds",rebuilt(v) and "Owned actual upgraded source" in v["after"]["labels"] and actual_scan(v))
                    elif case=="projected-fields-order":
                        for mode in ("metadata","order","flags"):
                            record();page.evaluate("m=>fixture.projectNext(m)",mode);refresh();v=result(mode)
                            proj=page.evaluate("()=>fixture.projectionRecords().at(-1)")
                            expected_labels=[x["label"] for x in proj["value"]["candidates"]]
                            check(case+"_"+mode+"_distinct_public_snapshot_rebuilds",proj["mode"]==mode and rebuilt(v) and v["after"]["labels"]==expected_labels)
                            if mode=="flags":check(case+"_changed_direct_flag_updates_actual_controls",v["after"]["directControls"]==2 and not any(x.get("type")=="galaxy:download-candidate" for x in v["messages"]))
                            record();refresh();v=result(mode+"-original")
                            check(case+"_"+mode+"_restored_original_snapshot_rebuilds",rebuilt(v) and v["after"]["labels"]==[x["label"] for x in snap()["candidates"]])
                    elif case=="empty-error-invalid":
                        for mode in ("empty","empty","error","bad-count","bad-count","duplicate-id","duplicate-id"):
                            count=len(page.evaluate("()=>fixture.projectionRecords()"))
                            if mode=="duplicate-id" and count==5:
                                # Return to valid inventory first, because the
                                # real adapter projects the complete real data.
                                record();refresh();result("valid-before-duplicates")
                            record();page.evaluate("m=>fixture.projectNext(m)",mode);refresh();v=result(f"{count}-{mode}")
                            if mode=="empty" and count==1:
                                check(case+"_same_successful_empty_preserves_real_placeholder",unchanged(v) and v["after"]["rows"]==0)
                            else:
                                check(case+f"_{count}_{mode}_forced_real_paint",rebuilt(v))
                            if mode=="error":check(case+"_error_status_and_empty_list",v["after"]["rows"]==0 and "error" in v["after"]["status"])
                        record();refresh();v=result("valid-restored")
                        check(case+"_valid_restore_after_invalid_rebuilds",rebuilt(v) and v["after"]["rows"]==3)
                    elif case=="filter-worker-reopen":
                        record();click(".tabs button:nth-child(5)");v=result("filter-stream")
                        check(case+"_actual_filter_change_renders_stream",rebuilt(v) and v["after"]["rows"]==1 and "流媒体" in v["after"]["activeFilter"])
                        record();refresh();v=result("same-filter");check(case+"_same_filter_reuses_current_rows",unchanged(v))
                        record();click(".tabs button:first-child");v=result("filter-all");check(case+"_actual_filter_return_renders_all",rebuilt(v) and v["after"]["rows"]==3)
                        record();page.evaluate("()=>fixture.open()");assert wait(lambda:not view()["open"])
                        page.evaluate("()=>fixture.open()");assert wait(lambda:view()["open"] and "已加载" in view()["status"])
                        v=result("close-reopen");check(case+"_close_reopen_forces_paint_even_same_ids",rebuilt(v) and before_ids==[x["id"] for x in snap()["candidates"]])
                        record();page.evaluate("()=>fixture.restart({})");assert snap()["count"]==0;refresh();v=result("worker")
                        check(case+"_worker_new_ids_force_render",rebuilt(v) and not set(before_ids)&{x["id"] for x in snap()["candidates"]})
                        record();page.evaluate("()=>fixture.open()");assert wait(lambda:not view()["open"])
                        page.evaluate("()=>fixture.browserPageReset()")
                        page.evaluate("()=>fixture.projectNext('empty')")
                        # Reopen calls explicit recovery; the controlled empty
                        # projection tests the real closed reset/old DOM guard.
                        page.evaluate("()=>fixture.open()");assert wait(lambda:view()["open"] and "已加载 0" in view()["status"])
                        v=result("closed-reset-empty");check(case+"_closed_reset_empty_never_reuses_stale_rows",rebuilt(v) and v["after"]["rows"]==0)
                    elif case=="pending-lock":
                        click(".row:first-child input");assert view()["checked"]==[0]
                        page.evaluate("()=>fixture.holdReceipt()");click(".row:first-child .actions button[data-direct-control]")
                        assert wait(lambda:page.evaluate("()=>fixture.receiptEntered()"))
                        record();refresh();assert wait(lambda:page.evaluate("()=>fixture.observedListChanges()>0"));v=result("during-submission")
                        check(case+"_during_submission_old_full_paint_and_lock_retained",rebuilt(v) and v["after"]["disabledDirect"]==4)
                        page.evaluate("()=>fixture.releaseReceipt()");assert wait(lambda:"已创建" in view()["status"] and view()["disabledDirect"]==0)
                        check(case+"_single_numeric_receipt_and_selected_id_removed",not view()["checked"] and len(page.evaluate("()=>fixture.downloads"))==1)
                        record();refresh();v=result("after-submit");check(case+"_post_receipt_unchanged_snapshot_can_reuse",unchanged(v))
                    elif case=="no-discovery":
                        # The existing legacy/fallback request is not a live
                        # source rediscovery. Same public data must still
                        # use the original paint path, never the new shortcut.
                        page.evaluate("()=>{delete globalThis.GalaxyCandidateDiscovery}")
                        record();refresh();v=result("fallback")
                        check(case+"_same_fallback_snapshot_forces_original_render",rebuilt(v) and not actual_scan(v) and before_ids==[x["id"] for x in snap()["candidates"]])
                    elif case=="crossed-submission":
                        record();page.evaluate("()=>fixture.holdRecoveryReply()");click(".toolbar button:nth-of-type(2)")
                        assert wait(lambda:page.evaluate("()=>fixture.recoveryReplyEntered()"))
                        # A submission starts AND finishes while the original
                        # refresh is held. Neither new submitting bool alone
                        # nor duringSubmission-at-start detects it.
                        click(".row:first-child input");click(".row:first-child .actions button[data-direct-control]")
                        assert wait(lambda:"已创建" in view()["status"] and not view()["disabledDirect"])
                        latest_receipt_status=view()["status"]
                        page.evaluate("()=>fixture.releaseRecoveryReply()");assert wait(lambda:page.evaluate("()=>fixture.observedListChanges()>0"))
                        v=result("crossed");check(case+"_submission_generation_forces_real_paint",rebuilt(v) and actual_scan(v) and not v["after"]["checked"] and len(v["receipts"])==1)
                        check(case+"_older_refresh_does_not_overwrite_latest_receipt",v["after"]["status"]==latest_receipt_status)
                        record();refresh();v=result("stable");check(case+"_next_stable_refresh_reuses",unchanged(v))
                    check(case+"_no_actual_download_or_handoff",not actual_downloads and not page.evaluate("()=>fixture.autoAttempts.length"))
                    check(case+"_no_page_error",not errors)
                except Exception as e:
                    report["errors"].append({"case":case,"error":str(e),"page_errors":errors});shot("error");print("ERROR",case,e,flush=True)
                finally:ctx.close()
        finally:browser.close();server.shutdown()
    report["source_after"]=fingerprint();check("source_unchanged",report["source_after"]==before);check("no_external_network",not report["external_blocked"])
    (out/"report.json").write_text(json.dumps(report,ensure_ascii=False,indent=2))
    print(json.dumps({"checks":len(report["checks"]),"passed":sum(report["checks"].values()),"errors":report["errors"]},ensure_ascii=False))
    raise SystemExit(0 if all(report["checks"].values()) and not report["errors"] else 1)
if __name__=="__main__":main()
