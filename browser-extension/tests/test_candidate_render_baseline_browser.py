"""Passive/unwrapped initial and repeated real candidate-render baseline.

Original product scripts, real trusted refresh clicks and keyboard/mouse
candidate checks; controlled R113 background/API adapter (not installed MV3).
No prototype/DOM method wrappers, no per-row timing hooks, no product changes.
Only passive click/LongTask/rAF and one status observer; stage timestamps
are test-side adapter send/receive. First rAF is a frame opportunity, not
physical screen presentation. Diagnostics at CPU rates >1 are simulation.
"""
from __future__ import annotations
import argparse, hashlib, json, os, subprocess, sys, tempfile, time
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from urllib.parse import urlsplit

PASSIVE_JS=r"""
let passiveList=null,passiveStatus=null,passiveRun=null,passiveTasks=[];
const preservedRows={};
if(PerformanceObserver.supportedEntryTypes.includes('longtask')){
  new PerformanceObserver(list=>{
    for(const x of list.getEntries())passiveTasks.push({start:x.startTime,duration:x.duration})
  }).observe({type:'longtask',buffered:false});
}
document.addEventListener('click',event=>{
  if(passiveRun?.armed&&event.isTrusted){
    passiveRun.armed=false;passiveRun.clickAt=performance.now();
  }
},true);
fixture.passivePressure=n=>{
  const fragment=document.createDocumentFragment();
  for(let i=0;i<n;i++){
    const m=document.createElement('meta');m.setAttribute('property','og:image');
    m.content='/owned-passive-'+i+'.png';fragment.append(m);
  }
  document.head.append(fragment);
  return document.querySelectorAll('*').length;
};
fixture.bindPassiveRender=(list,status)=>{
  if(passiveList)throw Error('Probe already attached');
  passiveList=list;passiveStatus=status;
  // No wrap of replaceChildren/createElement/appendChild/renderRows/etc.
  // Only observe the live status element after actual product mutation.
  new MutationObserver(()=>{
    if(passiveRun?.clickAt!=null && passiveStatus.textContent.startsWith('已加载 ')){
      if(passiveRun.statusAt===null)passiveRun.statusAt=performance.now();
    }
  }).observe(status,{childList:true,subtree:true,characterData:true});
};
fixture.preserveTwoRowRefs=()=>{
  preservedRows.first=passiveList.firstElementChild;
  preservedRows.last=passiveList.lastElementChild;
};
fixture.twoRowRefsSame=()=>({first:preservedRows.first===passiveList.firstElementChild,last:preservedRows.last===passiveList.lastElementChild});
fixture.passiveStart=(expected)=>{
  if(!passiveList||!passiveStatus||passiveRun)throw Error('Probe not bound or already active');
  passiveTasks=[];
  passiveRun={armed:true,clickAt:null,statusAt:null,firstRowsFrameAt:null,firstRowsFrameCount:null,
    fullFrameAt:null,expected,initialRows:passiveList.childElementCount,frames:[],from:messages.length};
  const frame=()=>{
    const r=passiveRun;if(!r)return;
    const t=performance.now(),rows=passiveList.childElementCount;
    r.frames.push({at:t,rows});
    if(r.clickAt!=null){
      if(r.firstRowsFrameAt===null&&rows!==r.initialRows){
        r.firstRowsFrameAt=t;r.firstRowsFrameCount=rows;
      }
      if(r.statusAt!==null&&rows===r.expected&&r.fullFrameAt===null)r.fullFrameAt=t;
    }
    requestAnimationFrame(frame);
  };
  requestAnimationFrame(frame);
};
fixture.passiveReady=()=>passiveRun?.fullFrameAt!=null;
fixture.passiveFinish=()=>{
  const r=passiveRun;if(!r)throw Error('No passive sample');
  passiveRun=null;
  r.messages=messages.slice(r.from).filter(x=>x.type==='galaxy:rediscover-current-dom'||x.type==='galaxy:get-candidates');
  r.longtasks=passiveTasks.filter(x=>x.start>=r.clickAt-20&&x.start<=r.fullFrameAt+100);
  r.frameGaps=r.frames.slice(1).map((x,i)=>x.at-r.frames[i].at);
  r.noDownload=fixture.downloads.length===0;r.noHandoff=fixture.autoAttempts.length===0;
  return r;
};
fixture.passiveListState=()=>{
  const list=passiveList,rows=[...list.querySelectorAll('.row')];
  const root=list.getRootNode();
  return {rows:rows.length,nodes:list.querySelectorAll('*').length,
    directChecks:rows.filter(r=>!r.querySelector('input').disabled).length,
    checked:rows.flatMap((r,i)=>r.querySelector('input').checked?[i]:[]),
    scrollTop:list.scrollTop,scrollHeight:list.scrollHeight,clientHeight:list.clientHeight,
    activeFilter:root.querySelector('.tabs button.active')?.textContent,
    batch:root.querySelector('.toolbar button:nth-of-type(3)')?.textContent,
    status:passiveStatus.textContent};
};
"""
def instrument_adapter(base):
    a="messages.push(row);";b="answered=true;row.ok=value?.ok;"
    assert base.count(a)==1 and base.count(b)==1
    # Preserve actual adapter behavior; add only boundary timestamps.
    return base.replace(a,"row.sentAt=performance.now();messages.push(row);",1).replace(
        b,"answered=true;row.ok=value?.ok;row.replyAt=performance.now();row.replyCount=value?.count;",1
    )+PASSIVE_JS

def ms(end,start):
    return round(end-start,3) if end is not None and start is not None else None

def metrics(sample):
    click=sample["clickAt"]
    recovery=[m for m in sample["messages"] if m["type"]=="galaxy:rediscover-current-dom"]
    snapshot=next((m for m in sample["messages"] if m["type"]=="galaxy:get-candidates" and recovery
                   and m["sentAt"]>=recovery[-1].get("replyAt",0)),None)
    return {"click_to_first_recovery_ms":ms(recovery[0]["sentAt"],click) if recovery else None,
       "recovery_batches":[len(m["candidates"]) for m in recovery],
       "batch_roundtrips_ms":[ms(m.get("replyAt"),m["sentAt"]) for m in recovery],
       "snapshot_roundtrip_ms":ms(snapshot.get("replyAt"),snapshot["sentAt"]) if snapshot else None,
       "snapshot_reply_to_status_observed_ms":ms(sample["statusAt"],snapshot.get("replyAt")) if snapshot else None,
       "click_to_status_observed_ms":ms(sample["statusAt"],click),
       "click_to_first_rows_frame_ms":ms(sample["firstRowsFrameAt"],click),
       "first_rows_frame_count":sample["firstRowsFrameCount"],
       "click_to_full_rows_frame_opportunity_ms":ms(sample["fullFrameAt"],click),
       "status_to_full_rows_frame_opportunity_ms":ms(sample["fullFrameAt"],sample["statusAt"]),
       "max_longtask_ms":max((x["duration"] for x in sample["longtasks"]),default=0),
       "max_frame_gap_ms":max(sample["frameGaps"],default=0)}

def perf_values(cdp):
    return {m["name"]:m["value"] for m in cdp.send("Performance.getMetrics")["metrics"]}
def perf_delta(before,after):
    ds=("TaskDuration","ScriptDuration","LayoutDuration","RecalcStyleDuration")
    cs=("LayoutCount","RecalcStyleCount","JSEventListeners","Nodes")
    return {**{k+"_ms":round((after[k]-before[k])*1000,3) for k in ds if k in before and k in after},
            **{k+"_delta":after[k]-before[k] for k in cs if k in before and k in after}}

def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--source",type=Path,required=True);ap.add_argument("--expect-commit",required=True);ap.add_argument("--expect-tree",required=True)
    ap.add_argument("--chromium",type=Path,required=True);ap.add_argument("--out",type=Path,required=True)
    ap.add_argument("--rounds",type=int,default=2);ap.add_argument("--rows",type=int,choices=(20,100,200),action="append")
    ap.add_argument("--cpu-rate",type=float,action="append",default=None,help="Additional separately labeled simulated CPU throttling samples, 200 rows only.")
    ap.add_argument("--simulated-only",action="store_true",help="Run separate simulation after an existing nominal acceptance run, not a nominal substitute.")
    ap.add_argument("--simulated-rounds",type=int,default=3)
    ap.add_argument("--viewport-width",type=int,default=1280);ap.add_argument("--viewport-height",type=int,default=900)
    ap.add_argument("--diagnostic-metrics",action="store_true",help="Also capture CDP cumulative Performance metrics; default nominal baseline omits this.")
    ap.add_argument("--require-hot-reuse",action="store_true",help="Candidate-only deterministic hot paint identity; original baseline records diagnostic identity without requiring it.")
    a=ap.parse_args();assert 1<=a.rounds<=6 and 320<=a.viewport_width and 480<=a.viewport_height
    assert all(1<r<=8 for r in(a.cpu_rate or [])) and 1<=a.simulated_rounds<=6
    assert not a.simulated_only or a.cpu_rate
    source=a.source.resolve();ext=source/"browser-extension";out=a.out.resolve();out.mkdir(parents=True,exist_ok=False)
    sys.path.insert(0,str(ext/"tests"))
    from playwright.sync_api import sync_playwright
    from test_candidate_recovery_adapter_browser import PAGE,JS,ASSETS,FILES,HOST
    from test_history_browser import shadow_node,node_value,click_node
    adapter=instrument_adapter(JS)
    def fingerprint():
        c,t=subprocess.check_output(["git","-C",str(source),"rev-parse","HEAD","HEAD^{tree}"],text=True).splitlines()
        return {"commit":c,"tree":t,"clean":not subprocess.check_output(["git","-C",str(source),"diff","HEAD","--",*[f"browser-extension/{x}" for x in FILES]]),
                "sha256":{f:hashlib.sha256((ext/f).read_bytes()).hexdigest() for f in FILES}}
    before=fingerprint();assert(before["commit"],before["tree"],before["clean"])==(a.expect_commit,a.expect_tree,True)
    report={"source_before":before,"scope":"actual Chromium UI, passive observation only, controlled local extension API module adapter; NOT installed MV3, physical device or actual display present-time",
            "viewport":{"width":a.viewport_width,"height":a.viewport_height},"strict_nominal_gate_ms":100,"diagnostic_metrics":a.diagnostic_metrics,"simulated_only":a.simulated_only,
            "checks":{},"samples":{},"errors":[],"external_blocked":[],"requests":[]}
    def check(k,passed):report["checks"][k]=bool(passed);print("PASS" if passed else "FAIL",k,flush=True)
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            path=urlsplit(self.path).path;report["requests"].append(path)
            if path=="/":data,mime=PAGE.encode(),"text/html"
            elif path=="/adapter.js":data,mime=adapter.encode(),"application/javascript"
            elif path in ASSETS:data,mime=ASSETS[path],"image/png"
            elif path.startswith("/source/") and Path(path).name in FILES:data,mime=(ext/Path(path).name).read_bytes(),"application/javascript"
            else:self.send_error(404);return
            self.send_response(200);self.send_header("Content-Type",mime);self.send_header("Content-Length",str(len(data)));self.send_header("Cache-Control","no-store");self.end_headers();self.wfile.write(data)
        def log_message(self,*_):pass
    with tempfile.TemporaryDirectory(prefix="galaxy-passive-render-owned-",dir="/tmp") as tmp,ThreadingHTTPServer(("127.0.0.1",0),Handler) as server,sync_playwright() as pw:
        base=Path(tmp)
        for k,v in (("HOME","home"),("TMPDIR","tmp"),("XDG_CONFIG_HOME","cfg"),("XDG_CACHE_HOME","cache"),("XDG_DATA_HOME","data"),("XDG_STATE_HOME","state"),("XDG_RUNTIME_DIR","run")):
            p=base/v;p.mkdir(mode=0o700);os.environ[k]=str(p)
        Thread(target=server.serve_forever,daemon=True).start();origin=f"http://127.0.0.1:{server.server_port}"
        browser=pw.chromium.launch(executable_path=str(a.chromium.resolve()),headless=True,chromium_sandbox=True,
            args=["--disable-background-networking","--disable-sync","--no-first-run","--disable-component-update","--no-proxy-server","--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1, EXCLUDE localhost"])
        try:
            plan=[] if a.simulated_only else [(n,f"rows-{n}-round-{i+1}",1) for n in (a.rows or (20,100,200)) for i in range(a.rounds)]
            plan += [(200,f"rows-200-simulated-{r:g}x-round-{i+1}",r) for r in(a.cpu_rate or []) for i in range(a.simulated_rounds)]
            for rows,name,rate in plan:
                context=browser.new_context(viewport={"width":a.viewport_width,"height":a.viewport_height},device_scale_factor=1,service_workers="block")
                def route(r):
                    u=urlsplit(r.request.url)
                    if f"{u.scheme}://{u.netloc}"==origin:r.continue_()
                    else:report["external_blocked"].append(f"{u.scheme}://{u.netloc}");r.abort()
                context.route("**/*",route);page=context.new_page();page.set_default_timeout(12000);errors=[];actual_downloads=[]
                page.on("pageerror",lambda e:errors.append(str(e)));page.on("download",lambda d:actual_downloads.append(d.url))
                def wait(fn,sec=10):
                    end=time.monotonic()+sec
                    while time.monotonic()<end:
                        if fn():return True
                        page.wait_for_timeout(30)
                    return False
                def shot(label):page.screenshot(path=str(out/f"{name}-{label}.png"))
                def snap():return page.evaluate("()=>fixture.snapshot()")
                def state():return page.evaluate("()=>fixture.passiveListState()")
                def node(sel):return shadow_node(cdp,HOST,sel)
                def click(sel):click_node(page,cdp,node(sel))
                def measure(label):
                    # Resolve real refresh control before timing; product
                    # DOM/database functions are never wrapped.
                    refresh=node(".toolbar button:nth-of-type(2)")
                    base_perf=perf_values(cdp) if a.diagnostic_metrics else None
                    page.evaluate("n=>fixture.passiveStart(n)",rows);page.wait_for_timeout(80)
                    requests_before=len(report["requests"])
                    click_node(page,cdp,refresh)
                    assert wait(lambda:page.evaluate("()=>fixture.passiveReady()")),"no complete live row/status/frame opportunity"
                    page.wait_for_timeout(150)
                    raw=page.evaluate("()=>fixture.passiveFinish()")
                    after_perf=perf_values(cdp) if a.diagnostic_metrics else None
                    timing=metrics(raw);inv=snap();dom=state()
                    check(name+"_"+label+"_rows_and_direct_controls",inv["count"]==rows and dom["rows"]==rows and dom["directChecks"]==rows-1)
                    expected_batches=[rows] if rows<=120 else [120,rows-120]
                    check(name+"_"+label+"_exact_recovery_batches",timing["recovery_batches"]==expected_batches)
                    media=raw["messages"]
                    paths={p for m in media if m["type"]=="galaxy:rediscover-current-dom" for p in m["candidates"]}
                    expected_paths={"/owned-dom.png","/owned-no-network.m3u8"}
                    if rows==200:expected_paths|={f"/owned-passive-{i}.png" for i in range(198)}
                    else:expected_paths|={"/owned-json.png",*{f"/owned-passive-{i}.png" for i in range(rows-3)}}
                    check(name+"_"+label+"_exact_sources",paths==expected_paths)
                    check(name+"_"+label+"_no_media_transfer_or_handoff",raw["noDownload"] and raw["noHandoff"] and not actual_downloads
                          and not any(x.endswith((".png",".m3u8")) for x in report["requests"][requests_before:]))
                    strict=timing["click_to_first_recovery_ms"] is not None and 0<=timing["click_to_first_recovery_ms"]<=100 and timing["max_longtask_ms"]<=100
                    if rate==1:check(name+"_"+label+"_strict_existing_100ms_gate",strict)
                    entry={"sample":label,"cpu_rate":rate,"simulated":rate!=1,"strict100_observed":strict,
                           "full_frame_opportunity_under100":timing["click_to_full_rows_frame_opportunity_ms"]<=100,
                           "timings":timing,"raw":raw,"dom":dom,"snapshot":inv}
                    if a.diagnostic_metrics:entry["cdp_diagnostic"]=perf_delta(base_perf,after_perf)
                    report["samples"][name+"_"+label]=entry
                    print(name,label,json.dumps({"timings":timing,"dom_nodes":dom["nodes"],"strict100":strict},ensure_ascii=False),flush=True)
                    shot(label)
                    return entry
                try:
                    page.goto(origin,wait_until="load");assert wait(lambda:page.evaluate("()=>!!window.fixture?.ready"))
                    assert wait(lambda:snap()["count"]==3)
                    old=snap();page.evaluate("()=>fixture.open()")
                    cdp=context.new_cdp_session(page);cdp.send("DOM.enable")
                    if a.diagnostic_metrics:cdp.send("Performance.enable")
                    assert wait(lambda:node(".status") and "已加载" in node_value(cdp,node(".status"),"function(){return this.textContent}"))
                    # Bind the passive observer to two actual closed-shadow
                    # objects from ONE CDP DOM snapshot. No attachShadow or
                    # element method patch, no forced product focus.
                    root=cdp.send("DOM.getDocument",{"depth":-1,"pierce":True})["root"]
                    host=cdp.send("DOM.querySelector",{"nodeId":root["nodeId"],"selector":"#"+HOST})["nodeId"]
                    shadow=cdp.send("DOM.describeNode",{"nodeId":host,"depth":1,"pierce":True})["node"]["shadowRoots"][0]["nodeId"]
                    list_id=cdp.send("DOM.querySelector",{"nodeId":shadow,"selector":".list"})["nodeId"]
                    status_id=cdp.send("DOM.querySelector",{"nodeId":shadow,"selector":".status"})["nodeId"]
                    list_obj=cdp.send("DOM.resolveNode",{"nodeId":list_id})["object"]["objectId"]
                    status_obj=cdp.send("DOM.resolveNode",{"nodeId":status_id})["object"]["objectId"]
                    bound=cdp.send("Runtime.callFunctionOn",{"objectId":list_obj,"functionDeclaration":"function(status){fixture.bindPassiveRender(this,status);return true}","arguments":[{"objectId":status_obj}],"returnByValue":True})
                    assert bound["result"].get("value") is True
                    cdp.send("Runtime.releaseObject",{"objectId":list_obj});cdp.send("Runtime.releaseObject",{"objectId":status_obj})
                    assert state()["rows"]==3
                    page.evaluate("n=>fixture.passivePressure(n)",205 if rows==200 else rows-3)
                    page.wait_for_timeout(600)
                    page.evaluate("()=>fixture.restart({autoHandoff:true})");assert snap()["count"]==0
                    cdp.send("Emulation.setCPUThrottlingRate",{"rate":rate})
                    shot("cold-before")
                    cold=measure("cold")
                    ids=[x["id"] for x in cold["snapshot"]["candidates"]]
                    check(name+"_cold_worker_new_ids",not set(ids)&{x["id"] for x in old["candidates"]})
                    # Full candidate list must actually be usable, not only
                    # its numeric status. All-select semantics and bottom row
                    # hit/keyboard checks are OUTSIDE timed cold/hot windows.
                    click(".toolbar button:first-of-type")
                    assert wait(lambda:len(state()["checked"])==rows-1)
                    check(name+"_select_all_capped_batch_label",state()["batch"]==f"批量下载 {min(rows-1,20)}")
                    click(".toolbar button:first-of-type")
                    assert wait(lambda:not state()["checked"])
                    list_node=node(".list")
                    center=node_value(cdp,list_node,"function(){const r=this.getBoundingClientRect();return [r.x+r.width/2,r.y+r.height/2]}")
                    page.mouse.move(*center)
                    for _ in range(4):
                        st=state()
                        if st["scrollTop"]+st["clientHeight"]>=st["scrollHeight"]-3:break
                        page.mouse.wheel(0,40000);page.wait_for_timeout(60)
                    st=state();check(name+"_last_candidate_reachable_by_real_wheel",st["scrollTop"]+st["clientHeight"]>=st["scrollHeight"]-3)
                    last=node(".row:last-child input")
                    last_hit=node_value(cdp,last,"""function(){const r=this.getBoundingClientRect(),x=r.x+r.width/2,y=r.y+r.height/2;
                        return {x,y,hit:this.getRootNode().elementFromPoint(x,y)===this,disabled:this.disabled}}""")
                    check(name+"_last_direct_candidate_real_hit",last_hit["hit"] and not last_hit["disabled"])
                    page.mouse.click(last_hit["x"],last_hit["y"]);assert wait(lambda:state()["checked"]==[rows-1])
                    page.keyboard.press("Space");assert wait(lambda:not state()["checked"])
                    page.keyboard.press("Space");assert wait(lambda:state()["checked"]==[rows-1])
                    check(name+"_last_candidate_keyboard_toggle_actual_focus",node_value(cdp,node(".row:last-child input"),"function(){return this.getRootNode().activeElement===this&&this.checked}"))
                    hot_before=state()
                    page.evaluate("()=>fixture.preserveTwoRowRefs()") # two nodes only; diagnostic, not full subtree retention
                    hot=measure("hot")
                    check(name+"_hot_same_current_ids",ids==[x["id"] for x in hot["snapshot"]["candidates"]])
                    check(name+"_hot_selected_last_id_preserved",hot["dom"]["checked"]==[rows-1])
                    hot["pre_hot_scrollTop"]=hot_before["scrollTop"];hot["post_hot_scrollTop"]=hot["dom"]["scrollTop"]
                    hot["hot_scroll_same"]=abs(hot_before["scrollTop"]-hot["dom"]["scrollTop"])<=1
                    hot["hot_two_row_identity_diagnostic"]=page.evaluate("()=>fixture.twoRowRefsSame()")
                    if a.require_hot_reuse:
                        check(name+"_hot_actual_first_last_node_identity",all(hot["hot_two_row_identity_diagnostic"].values()))
                        check(name+"_hot_actual_scroll_position_unchanged",hot["hot_scroll_same"])
                    # R116 selection-only identity invariants remain separate;
                    # explicit refresh historically reconstructed list, so
                    # hot row identity is diagnosis rather than baseline red.
                    check(name+"_hot_selected_last_remains_reachable",hot["dom"]["scrollTop"]+hot["dom"]["clientHeight"]>=hot["dom"]["scrollHeight"]-3)
                    check(name+"_no_page_error",not errors)
                    cdp.send("Emulation.setCPUThrottlingRate",{"rate":1})
                    shot("hot-verified")
                except Exception as exc:
                    report["errors"].append({"sample":name,"error":str(exc),"page_errors":errors});shot("error");print("ERROR",name,exc,flush=True)
                finally:context.close()
        finally:browser.close();server.shutdown()
    report["source_after"]=fingerprint();check("source_unchanged",report["source_after"]==before);check("no_external_network",not report["external_blocked"])
    (out/"report.json").write_text(json.dumps(report,ensure_ascii=False,indent=2))
    print(json.dumps({"checks":len(report["checks"]),"passed":sum(report["checks"].values()),"errors":report["errors"]},ensure_ascii=False))
    raise SystemExit(0 if all(report["checks"].values()) and not report["errors"] else 1)
if __name__=="__main__":main()
