"""Test-only exact loaded 20/100/200-row selection/receipt diagnostic.

Use real keyboard actions on original closed shadow DOM in Chromium, real
background message handlers with synthetic numeric receipts; deliberately
NO real browser save, OS handoff or external network. Deterministic semantic/
identity/focus/scroll checks plus strict nominal 100ms LongTask gate. The
same renderer/list is observed before/after without altering render logic.
"""
from __future__ import annotations
import argparse,hashlib,json,os,subprocess,sys,tempfile,time
from pathlib import Path
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from threading import Thread
from urllib.parse import urlsplit

SELECTION_JS=r"""
let rootForSelection=null,activeSelection=null,longTasks=[],alternateFocus=null;
const nativeAttach=Element.prototype.attachShadow;
Element.prototype.attachShadow=function(init){
  const r=nativeAttach.call(this,init);
  if(this.id==='galaxy-candidate-browser-host')rootForSelection=r;
  return r;
};
if(PerformanceObserver.supportedEntryTypes.includes('longtask')){
  new PerformanceObserver(list=>{for(const x of list.getEntries())longTasks.push({start:x.startTime,duration:x.duration})})
    .observe({type:'longtask',buffered:false});
}
const selectList=()=>rootForSelection?.querySelector('.list');
const rows=()=>[...(selectList()?.querySelectorAll('.row')||[])];
const activeNode=()=>rootForSelection?.activeElement||null;
const note=(name)=>{
  if(!activeSelection)return null;
  const t=performance.now();activeSelection.marks.push({name,at:t});return t;
};
document.addEventListener('click',e=>{
  if(activeSelection?.armed&&e.isTrusted){activeSelection.armed=false;activeSelection.clickAt=note('trusted-click')}
},true);
fixture.selectionState=()=>{
  const list=selectList();if(!list)return null;
  const r=rows(),checked=r.flatMap((node,i)=>node.querySelector('input')?.checked?[i]:[]);
  const active=activeNode(),activeRow=r.findIndex(row=>row.contains(active));
  return {rows:r.length,checked,scrollTop:list.scrollTop,scrollHeight:list.scrollHeight,clientHeight:list.clientHeight,
    sidebarNodes:list.querySelectorAll('*').length,disabledDirect:[...list.querySelectorAll('[data-direct-control]')].filter(x=>x.disabled).length,
    batch:rootForSelection.querySelector('.toolbar button:nth-of-type(3)')?.textContent,
    batchDisabled:rootForSelection.querySelector('.toolbar button:nth-of-type(3)')?.disabled,
    status:rootForSelection.querySelector('.status')?.textContent,
    activeFilter:rootForSelection.querySelector('.tabs button.active')?.textContent,
    active:active?{tag:active.tagName,type:active.type||"",text:active.textContent||"",row:activeRow}:null};
};
// Measured-action polling avoids layout reads; geometry is sampled only
// before/after the action by selectionState().
fixture.selectionQuick=()=>{
  const list=selectList(),r=rows();
  return {checked:r.flatMap((node,i)=>node.querySelector('input')?.checked?[i]:[]),
    disabledDirect:[...list.querySelectorAll('[data-direct-control]')].filter(x=>x.disabled).length,
    status:rootForSelection.querySelector('.status')?.textContent};
};
fixture.selectionFocusMatches=selector=>!!activeNode()?.matches(selector);
fixture.rememberAlternateFocus=()=>{alternateFocus=activeNode();return !!alternateFocus};
fixture.alternateFocusPreserved=()=>!!alternateFocus&&alternateFocus===activeNode();
fixture.captureReopenedFocus=()=>{alternateFocus=activeNode();return fixture.selectionState().active};
fixture.reopenedFocusPreserved=()=>alternateFocus===activeNode();
fixture.panelOpen=()=>!!rootForSelection?.querySelector('.dialog')?.classList.contains('open');
fixture.listReplaceCount=()=>activeSelection?.replaceCalls||0;
fixture.installSelectionInstrumentation=()=>{
  const list=selectList(),summary=rootForSelection?.querySelector('.summary'),status=rootForSelection?.querySelector('.status');
  if(!list||!summary||!status)throw Error('Original candidate list/summary/status missing');
  const desc=Object.getOwnPropertyDescriptor(Node.prototype,'textContent');
  if(!desc?.get||!desc?.set)throw Error('DOM textContent descriptor missing');
  // Wrap only actual UI instance members and delegate straight to native.
  const nativeReplace=list.replaceChildren.bind(list),nativeAppend=list.appendChild.bind(list);
  list.replaceChildren=(...args)=>{if(activeSelection?.clickAt!=null){activeSelection.replaceCalls++;note('list-replace')}return nativeReplace(...args)};
  list.appendChild=node=>{const result=nativeAppend(node);if(activeSelection?.clickAt!=null&&node.classList.contains('row'))activeSelection.rowsAppended++;return result};
  for(const [element,label] of [[summary,'summary'],[status,'status']]){
    Object.defineProperty(element,'textContent',{configurable:true,get(){return desc.get.call(this)},set(value){
      desc.set.call(this,value);if(activeSelection?.clickAt!=null){
        note(label==='status'?'status-written':'summary-written');
        if(label==='summary')activeSelection.lastSummaryAt=performance.now();
      }
    }});
  }
  new MutationObserver(records=>{
    if(!activeSelection)return;
    for(const record of records){
      if(record.type!=='childList'||record.target!==list)continue;
      activeSelection.childListRecords++;
      activeSelection.added+=record.addedNodes.length;
      activeSelection.removed+=record.removedNodes.length;
    }
  }).observe(list,{childList:true,subtree:false});
  return fixture.selectionState();
};
fixture.beginSelectionProfile=(name,armed=true)=>{
  if(activeSelection)throw Error('selection profile already active');
  const r=rows();longTasks=[];
  activeSelection={name,armed,startAt:performance.now(),clickAt:null,lastSummaryAt:null,marks:[],frameTimes:[],replaceCalls:0,rowsAppended:0,
    childListRecords:0,added:0,removed:0,oldRows:r,oldChecks:r.map(x=>x.querySelector('input')),
    oldButtons:r.map(x=>x.querySelector('.actions button[data-direct-control]')),oldFocus:activeNode(),
    before:fixture.selectionState(),receiptFrom:ownedReceipts.length,messageFrom:messages.length};
  const frame=()=>{if(!activeSelection)return;activeSelection.frameTimes.push(performance.now());requestAnimationFrame(frame)};
  requestAnimationFrame(frame);
};
fixture.finishSelectionProfile=()=>{
  const a=activeSelection;if(!a)throw Error('no selection profile');
  activeSelection=null;
  const current=rows(),after=fixture.selectionState();
  const same=(old,current)=>old.length===current.length&&old.every((node,i)=>node===current[i]);
  const frameGaps=a.frameTimes.slice(1).map((x,i)=>x-a.frameTimes[i]);
  return {name:a.name,startAt:a.startAt,clickAt:a.clickAt,lastSummaryAt:a.lastSummaryAt,marks:a.marks,
    before:a.before,after,identity:{rowsSame:same(a.oldRows,current),checksSame:same(a.oldChecks,current.map(r=>r.querySelector('input'))),
      directButtonsSame:same(a.oldButtons,current.map(r=>r.querySelector('.actions button[data-direct-control]'))),
      priorFocusConnected:!!a.oldFocus?.isConnected,focusSame:a.oldFocus===activeNode()},
    replaceCalls:a.replaceCalls,rowsAppended:a.rowsAppended,childListRecords:a.childListRecords,added:a.added,removed:a.removed,
    longtasks:longTasks.filter(x=>x.start>=(a.clickAt??a.startAt)-20),frameGaps,frameTimes:a.frameTimes,
    receipts:ownedReceipts.slice(a.receiptFrom),messages:messages.slice(a.messageFrom),releaseAt:ownedReleaseAt};
};
fixture.armOwnedReceipt=(rejectSecond)=>{
  ownedAttempt=0;ownedFailAt=rejectSecond?2:0;ownedEntered=false;ownedReleaseAt=null;ownedGate=new Promise(r=>ownedRelease=r);
};
fixture.ownedReceiptEntered=()=>ownedEntered;
fixture.releaseOwnedReceipt=()=>{
  ownedReleaseAt=performance.now();
  if(activeSelection)note('controlled-receipt-release');
  const release=ownedRelease;ownedGate=null;ownedRelease=null;release();
};
fixture.profileReceiptCounts=()=>({attempts:downloads.length,accepted:ownedReceipts.filter(x=>x.accepted).length,handoffs:autoAttempts.length});
"""
def adapter(base:str)->str:
    prefix="""let ownedGate=null,ownedRelease=null,ownedEntered=false,ownedAttempt=0,ownedFailAt=0,ownedNextId=0,ownedReleaseAt=null;
const ownedReceipts=[];
"""
    a=base.index("  downloads:{async download(spec){")
    b=base.index("\n  }},\n  tabs:",a)
    # NOTE: real background download admission still invoked, but fake
    # browser API yields only a receipt. No anchor, Blob, protocol or fetch.
    replacement="""  downloads:{async download(spec){
    const u=new URL(spec.url);
    if(u.origin!==location.origin)throw Error('nonfixture download refused');
    downloads.push(u.pathname);const attempt=++ownedAttempt;
    if(attempt===1&&ownedGate){ownedEntered=true;await ownedGate;}
    if(attempt===ownedFailAt){ownedReceipts.push({path:u.pathname,accepted:false});throw Error('Owned fixture rejected second receipt');}
    const id=++ownedNextId;ownedReceipts.push({path:u.pathname,accepted:true,id});return id;"""
    result=prefix+base[:a]+replacement+base[b:]
    assert result.count("messages.push(row);")==1 and result.count("answered=true;row.ok=value?.ok;")==1
    result=result.replace("messages.push(row);","row.sentAt=performance.now();row.id=msg.id||null;row.ids=Array.isArray(msg.ids)?msg.ids.slice():[];messages.push(row);",1)
    result=result.replace("answered=true;row.ok=value?.ok;","answered=true;row.ok=value?.ok;row.replyAt=performance.now();row.result=value;",1)
    return result+SELECTION_JS

def html_for(n):
    meta="".join(f'<meta property="og:image" content="/owned-select-{i:03}.png">' for i in range(n-1))
    return ('<!doctype html><html lang="zh-CN"><head><meta charset=utf-8><title>Owned candidate selection</title>'+meta+
            '<style>body{font:18px system-ui;margin:40px;background:#e2e8f0;color:#172033}</style></head><body><h1>Owned synthetic candidate rows</h1><img src="/owned-dom.png" width="96" height="96" alt="Owned row"><script type=module src="/adapter.js"></script></body></html>').encode()
def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--source",type=Path,required=True);ap.add_argument("--expect-commit",required=True);ap.add_argument("--expect-tree",required=True)
    ap.add_argument("--chromium",type=Path,required=True);ap.add_argument("--out",type=Path,required=True)
    ap.add_argument("--rows",type=int,action="append",choices=(20,100,200));ap.add_argument("--cpu-rate",type=float,action="append",default=None)
    ap.add_argument("--strict-identity",action="store_true",help="Enforce identity/no structural mutation and focus gates as product candidate; baseline diagnostic records truth separately.")
    ap.add_argument("--timing-diagnostic-only",action="store_true",help="Record timing observed but do not adjudicate timing during deliberately concurrent structural qualification.")
    ap.add_argument("--timing-budget-ms",type=int,default=100)
    a=ap.parse_args();assert a.timing_budget_ms>0;assert all(1<r<=8 for r in(a.cpu_rate or []))
    source=a.source.resolve();ext=source/"browser-extension";out=a.out.resolve();out.mkdir(parents=True,exist_ok=False)
    sys.path.insert(0,str(ext/"tests"))
    from playwright.sync_api import sync_playwright
    from test_candidate_recovery_adapter_browser import JS,ASSETS,FILES,HOST
    from test_history_browser import shadow_node,node_value,click_node
    fixture_js=adapter(JS)
    def fingerprint():
        c,t=subprocess.check_output(["git","-C",str(source),"rev-parse","HEAD","HEAD^{tree}"],text=True).splitlines()
        return {"commit":c,"tree":t,"clean":not subprocess.check_output(["git","-C",str(source),"diff","HEAD","--",*[f"browser-extension/{f}" for f in FILES]]),"sha256":{f:hashlib.sha256((ext/f).read_bytes()).hexdigest() for f in FILES}}
    before=fingerprint();assert(before["commit"],before["tree"],before["clean"])==(a.expect_commit,a.expect_tree,True)
    report={"source_before":before,"scope":"real Chromium selection UI, actual kernel/browser keyboard events, controlled numeric download receipts without file save; not installed MV3/device guarantee",
            "checks":{},"samples":{},"errors":[],"external_blocked":[],"requests":[],"strict_identity":a.strict_identity,"timing_diagnostic_only":a.timing_diagnostic_only,"timing_budget_ms":a.timing_budget_ms}
    def check(name,passed):report["checks"][name]=bool(passed);print("PASS" if passed else "FAIL",name,flush=True)
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            path=urlsplit(self.path).path;report["requests"].append(path)
            if path.startswith("/rows/") and path.rsplit("/",1)[1] in ("20","100","200"):data,mime=html_for(int(path.rsplit("/",1)[1])),"text/html"
            elif path=="/adapter.js":data,mime=fixture_js.encode(),"application/javascript"
            elif path in ASSETS:data,mime=ASSETS[path],"image/png"
            elif path.startswith("/source/") and Path(path).name in FILES:data,mime=(ext/Path(path).name).read_bytes(),"application/javascript"
            else:self.send_error(404);return
            self.send_response(200);self.send_header("Content-Type",mime);self.send_header("Content-Length",str(len(data)));self.send_header("Cache-Control","no-store");self.end_headers();self.wfile.write(data)
        def log_message(self,*_):pass
    with tempfile.TemporaryDirectory(prefix="galaxy-selection-profile-owned-",dir="/tmp") as tmp,ThreadingHTTPServer(("127.0.0.1",0),Handler) as server,sync_playwright() as pw:
        base=Path(tmp)
        for k,v in (("HOME","home"),("TMPDIR","tmp"),("XDG_CONFIG_HOME","cfg"),("XDG_CACHE_HOME","cache"),("XDG_DATA_HOME","data"),("XDG_STATE_HOME","state"),("XDG_RUNTIME_DIR","run")):
            p=base/v;p.mkdir(mode=0o700);os.environ[k]=str(p)
        Thread(target=server.serve_forever,daemon=True).start();origin=f"http://127.0.0.1:{server.server_port}"
        browser=pw.chromium.launch(executable_path=str(a.chromium.resolve()),headless=True,chromium_sandbox=True,
            args=["--disable-background-networking","--disable-sync","--no-first-run","--disable-component-update","--no-proxy-server","--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1, EXCLUDE localhost"])
        try:
            plan=[(n,1) for n in (a.rows or (20,100,200))]
            plan += [(200,r) for r in(a.cpu_rate or [])]
            for n,rate in plan:
                case=f"rows-{n}"+(f"-simulated-{rate:g}x" if rate!=1 else "")
                ctx=browser.new_context(viewport={"width":1280,"height":900},device_scale_factor=1,service_workers="block",accept_downloads=False)
                def route(r):
                    u=urlsplit(r.request.url)
                    if f"{u.scheme}://{u.netloc}"==origin:r.continue_()
                    else:report["external_blocked"].append(f"{u.scheme}://{u.netloc}");r.abort()
                ctx.route("**/*",route);page=ctx.new_page();page.set_default_timeout(12000);errors=[];actual_downloads=[]
                page.on("pageerror",lambda err:errors.append(str(err)));page.on("download",lambda d:actual_downloads.append(d.url))
                def wait(fn,sec=8):
                    stop=time.monotonic()+sec
                    while time.monotonic()<stop:
                        if fn():return True
                        page.wait_for_timeout(30)
                    return False
                def state():return page.evaluate("()=>fixture.selectionState()")
                def quick():return page.evaluate("()=>fixture.selectionQuick()")
                def shot(name):page.screenshot(path=str(out/f"{case}-{name}.png"))
                def focus(selector,reverse=False,limit=45):
                    # Real Tab/Shift+Tab, not focus() or synthetic events.
                    for _ in range(limit):
                        if page.evaluate("s=>fixture.selectionFocusMatches(s)",selector):return True
                        page.keyboard.press("Shift+Tab" if reverse else "Tab")
                    return False
                def start(name,armed=True):
                    page.evaluate("([name,armed])=>fixture.beginSelectionProfile(name,armed)",[name,armed])
                def finish(name,ids,expected,receipt=False,strict_focus=True,strict_scroll=True):
                    page.wait_for_timeout(120)
                    p=page.evaluate("()=>fixture.finishSelectionProfile()")
                    selected={ids[i] for i in p["after"]["checked"]}
                    semantic=selected==expected and p["after"]["rows"]==n
                    no_structure=(p["identity"]["rowsSame"] and p["identity"]["checksSame"] and p["identity"]["directButtonsSame"] and
                                  p["replaceCalls"]==0 and p["childListRecords"]==0)
                    focus_same=p["identity"]["focusSame"]
                    scroll_same=abs(p["after"]["scrollTop"]-p["before"]["scrollTop"])<=1
                    max_long=max((x["duration"] for x in p["longtasks"]),default=0)
                    key=case+"_"+name
                    check(key+"_selection_ids_semantic",semantic)
                    if rate==1 and not a.timing_diagnostic_only:check(key+"_strict_longtask_budget",max_long<=a.timing_budget_ms)
                    if a.strict_identity:
                        check(key+"_no_structural_rebuild",no_structure)
                        if strict_scroll:check(key+"_scroll_preserved",scroll_same)
                        if strict_focus:check(key+"_focus_preserved",focus_same)
                    first_summary=next((x["at"] for x in p["marks"] if x["name"]=="summary-written"),None)
                    receipt_reply=next((x.get("replyAt") for x in reversed(p["messages"]) if x["type"] in ("galaxy:download-candidate","galaxy:download-candidates")),None)
                    final_frame=next((t for t in p["frameTimes"] if p["lastSummaryAt"] is not None and t>=p["lastSummaryAt"]),None)
                    # The raw frame gaps are observed independently; stage
                    # durations below use direct performance.now timestamps.
                    def delta(end,start):return round(end-start,3) if end is not None and start is not None else None
                    p["derived"]={"no_structural_rebuild":no_structure,"focus_same":focus_same,"scroll_same":scroll_same,"selected_ids":sorted(selected),
                                  "max_longtask_ms":max_long,"strict100_observed":max_long<=100,"within_timing_budget":max_long<=a.timing_budget_ms,"simulated":rate!=1,
                                  "click_to_first_summary_ms":delta(first_summary,p["clickAt"]),
                                  "controlled_release_to_reply_ms":delta(receipt_reply,p["releaseAt"]) if receipt else None,
                                  "reply_to_last_summary_ms":delta(p["lastSummaryAt"],receipt_reply) if receipt else None,
                                  "last_summary_to_frame_opportunity_ms":delta(final_frame,p["lastSummaryAt"])}
                    report["samples"][key]=p
                    print(key,json.dumps(p["derived"],ensure_ascii=False),flush=True)
                    shot(name)
                    return p
                try:
                    page.goto(origin+f"/rows/{n}",wait_until="load");assert wait(lambda:page.evaluate("()=>!!window.fixture?.ready"))
                    page.evaluate("()=>fixture.open()");assert wait(lambda:state() and state()["rows"]==n)
                    page.evaluate("()=>fixture.installSelectionInstrumentation()")
                    snap=page.evaluate("()=>fixture.snapshot()");ids=[x["id"] for x in snap["candidates"]];assert len(ids)==n and all(x["directDownload"] for x in snap["candidates"])
                    idset=set(ids)
                    requests_before_actions=len(report["requests"])
                    cdp=ctx.new_cdp_session(page);cdp.send("DOM.enable");cdp.send("Emulation.setCPUThrottlingRate",{"rate":rate})
                    # Real mouse wheel to set an actual list viewport position.
                    list_node=shadow_node(cdp,HOST,".list")
                    center=node_value(cdp,list_node,"function(){const r=this.getBoundingClientRect();return [r.x+r.width/2,r.y+r.height/2]}")
                    page.mouse.move(*center);page.mouse.wheel(0,330);page.wait_for_timeout(120)
                    check(case+"_real_scroll_precondition",state()["scrollHeight"]<=state()["clientHeight"] or state()["scrollTop"]>0)
                    # Baseline no-operation control.
                    start("idle",False);page.wait_for_timeout(250);finish("idle",ids,set(),strict_focus=True)
                    select=".toolbar button:first-of-type";batch=".toolbar button:nth-of-type(3)"
                    check(case+"_real_tab_focus_select",focus(select))
                    start("select-all");page.keyboard.press("Space");assert wait(lambda:len(quick()["checked"])==n)
                    finish("select-all",ids,idset)
                    assert focus(select)
                    start("cancel-all");page.keyboard.press("Space");assert wait(lambda:not quick()["checked"])
                    finish("cancel-all",ids,set())
                    checkbox=".row:first-child .select input"
                    check(case+"_real_tab_to_first_checkbox",focus(checkbox))
                    start("single-check");page.keyboard.press("Space");assert wait(lambda:len(quick()["checked"])==1)
                    checked_id=ids[quick()["checked"][0]]
                    finish("single-check",ids,{checked_id})
                    direct=".row:first-child .actions button[data-direct-control]"
                    assert focus(direct)
                    page.evaluate("()=>fixture.armOwnedReceipt(false)")
                    start("single-accepted");page.keyboard.press("Space")
                    assert wait(lambda:page.evaluate("()=>fixture.ownedReceiptEntered()"))
                    check(case+"_single_pending_direct_controls_disabled",quick()["disabledDirect"]==2*n)
                    page.evaluate("()=>fixture.releaseOwnedReceipt()")
                    assert wait(lambda:not quick()["disabledDirect"] and not quick()["checked"] and "已创建" in quick()["status"])
                    single=finish("single-accepted",ids,set(),receipt=True)
                    check(case+"_one_controlled_single_receipt",len(single["receipts"])==1 and single["receipts"][0]["accepted"])
                    # If focus left the row when controls were disabled, find
                    # toolbar again with real Tab (no script focus).
                    active=state()["active"]
                    assert focus(select,reverse=bool(active and active["row"]>=0),limit=35) or focus(select,reverse=True,limit=n*3+35)
                    start("hot-select-all");page.keyboard.press("Space");assert wait(lambda:len(quick()["checked"])==n)
                    finish("hot-select-all",ids,idset)
                    assert focus(batch)
                    page.evaluate("()=>fixture.armOwnedReceipt(true)")
                    start("batch-partial");page.keyboard.press("Enter")
                    assert wait(lambda:page.evaluate("()=>fixture.ownedReceiptEntered()"))
                    check(case+"_batch_pending_direct_controls_disabled",quick()["disabledDirect"]==2*n)
                    page.evaluate("()=>fixture.releaseOwnedReceipt()")
                    assert wait(lambda:not quick()["disabledDirect"] and len(quick()["checked"])==n-19 and "已启动 19" in quick()["status"])
                    # Read actual controlled receipt result to derive the
                    # exact logical failed ID, not a guessed row position.
                    result=page.evaluate("()=>fixture.messages.filter(x=>x.type==='galaxy:download-candidates').at(-1)?.result")
                    assert result and len(result["startedIds"])==19 and len(result["failedIds"])==1
                    expected=idset-set(result["startedIds"])
                    partial=finish("batch-partial",ids,expected,receipt=True)
                    check(case+"_batch_cap_20_failed_id_remains_selected",len(partial["receipts"])==20 and len([x for x in partial["receipts"] if x["accepted"]])==19 and result["failedIds"][0] in partial["derived"]["selected_ids"])
                    if n==200 and rate==1:
                        # Deliberately take another actionable focus while a
                        # synthetic receipt is held. Do not restore old focus.
                        assert ids[-1] in expected
                        last=shadow_node(cdp,HOST,".row:last-child .actions button[data-direct-control]")
                        page.evaluate("()=>fixture.armOwnedReceipt(false)");start("user-moved-focus")
                        click_node(page,cdp,last)
                        assert wait(lambda:page.evaluate("()=>fixture.ownedReceiptEntered()"))
                        for _ in range(25):
                            page.keyboard.press("Tab")
                            if page.evaluate("()=>fixture.rememberAlternateFocus()"):break
                        else:raise AssertionError("actual alternate keyboard focus not reached")
                        page.evaluate("()=>fixture.releaseOwnedReceipt()")
                        expected=expected-{ids[-1]}
                        assert wait(lambda:not quick()["disabledDirect"] and len(quick()["checked"])==len(expected))
                        moved=finish("user-moved-focus",ids,expected,receipt=True,strict_focus=False,strict_scroll=False)
                        check(case+"_receipt_does_not_steal_alternate_focus",page.evaluate("()=>fixture.alternateFocusPreserved()"))
                        # An actual filter change while another receipt is
                        # pending must rebuild the inventory once, not revive
                        # stale mounted rows when the receipt comes back.
                        assert ids[-2] in expected
                        second_last=shadow_node(cdp,HOST,".row:nth-last-child(2) .actions button[data-direct-control]")
                        page.evaluate("()=>fixture.armOwnedReceipt(false)");start("filter-during-receipt")
                        click_node(page,cdp,second_last)
                        assert wait(lambda:page.evaluate("()=>fixture.ownedReceiptEntered()"))
                        click_node(page,cdp,shadow_node(cdp,HOST,".tabs button:nth-child(2)"))
                        assert wait(lambda:state()["rows"]==0 and "视频" in state()["activeFilter"])
                        page.evaluate("()=>fixture.releaseOwnedReceipt()")
                        expected=expected-{ids[-2]}
                        assert wait(lambda:"已创建" in quick()["status"]);page.wait_for_timeout(120)
                        filtered=page.evaluate("()=>fixture.finishSelectionProfile()")
                        report["samples"][case+"_filter-during-receipt"]=filtered;shot("filter-during-receipt")
                        check(case+"_actual_filter_rebuild_once_no_old_rows_after_receipt",filtered["replaceCalls"]==1 and filtered["after"]["rows"]==0 and "视频" in filtered["after"]["activeFilter"])
                        if not a.timing_diagnostic_only:check(case+"_filter_receipt_longtask_budget",max((x["duration"] for x in filtered["longtasks"]),default=0)<=a.timing_budget_ms)
                        click_node(page,cdp,shadow_node(cdp,HOST,".tabs button:first-child"))
                        assert wait(lambda:state()["rows"]==n)
                        check(case+"_filter_return_syncs_new_mounted_map_exact_ids",{ids[i] for i in state()["checked"]}==expected)
                        shot("filter-return")
                        # The extension toolbar message can hide/reopen the
                        # existing panel without a trusted page input event.
                        # This is the actual message listener, not a claim of
                        # installed MV3/browser-toolbar click.
                        assert focus(batch) or focus(batch,reverse=True,limit=n*3+35), "real batch keyboard focus after returning filter missing"
                        page.evaluate("()=>fixture.armOwnedReceipt(false)");start("toolbar-message-reopen")
                        page.keyboard.press("Enter")
                        assert wait(lambda:page.evaluate("()=>fixture.ownedReceiptEntered()")), "held batch receipt not entered"
                        page.evaluate("()=>fixture.open()")
                        assert wait(lambda:not page.evaluate("()=>fixture.panelOpen()")), "toolbar message did not close panel"
                        page.evaluate("()=>fixture.open()")
                        assert wait(lambda:page.evaluate("()=>fixture.panelOpen()&&fixture.listReplaceCount()===1")), "toolbar message did not reopen and render current list"
                        before_reopened_focus=page.evaluate("()=>fixture.captureReopenedFocus()")
                        shot("toolbar-message-reopened-pending")
                        page.evaluate("()=>fixture.releaseOwnedReceipt()")
                        assert wait(lambda:not quick()["disabledDirect"] and len(quick()["checked"])==len(expected)-20 and "已启动 20" in quick()["status"]), "reopened panel receipt not settled"
                        result=page.evaluate("()=>fixture.messages.filter(x=>x.type==='galaxy:download-candidates').at(-1)?.result")
                        assert result and len(result["startedIds"])==20 and not result["failedIds"]
                        expected=expected-set(result["startedIds"])
                        page.wait_for_timeout(120)
                        reopened=page.evaluate("()=>fixture.finishSelectionProfile()")
                        reopened["before_reopened_focus"]=before_reopened_focus
                        reopened["reopened_focus_preserved"]=page.evaluate("()=>fixture.reopenedFocusPreserved()")
                        report["samples"][case+"_toolbar-message-reopen"]=reopened;shot("toolbar-message-reopen-receipt")
                        check(case+"_toolbar_message_reopen_one_intentional_render_and_exact_results",reopened["replaceCalls"]==1 and {ids[i] for i in reopened["after"]["checked"]}==expected)
                        check(case+"_old_submission_does_not_restore_focus_after_toolbar_message_reopen",reopened["reopened_focus_preserved"])
                    check(case+"_no_actual_browser_download_or_protocol",not actual_downloads and page.evaluate("()=>fixture.profileReceiptCounts().handoffs===0")
                          and not any(path.endswith((".png",".m3u8")) for path in report["requests"][requests_before_actions:]))
                    check(case+"_no_page_error",not errors)
                    cdp.send("Emulation.setCPUThrottlingRate",{"rate":1})
                except Exception as e:
                    report["errors"].append({"case":case,"error":str(e),"page_errors":errors});shot("error");print("ERROR",case,e,flush=True)
                finally:ctx.close()
        finally:browser.close();server.shutdown()
    report["source_after"]=fingerprint();check("source_unchanged",report["source_after"]==before);check("no_external_network",not report["external_blocked"])
    (out/"report.json").write_text(json.dumps(report,ensure_ascii=False,indent=2))
    print(json.dumps({"checks":len(report["checks"]),"passed":sum(report["checks"].values()),"errors":report["errors"]},ensure_ascii=False))
    raise SystemExit(0 if all(report["checks"].values()) and not report["errors"] else 1)
if __name__=="__main__":main()
