"""Actual Chromium explicit inventory recovery performance under owned DOM pressure.

Reuses R113's real original scripts and controlled background turnover adapter.
Timing measures capture-phase trusted click to first actual rediscovery message;
does NOT time the previous ordinary mutation scan or installed MV3 suspension.
All URLs are owned loopback/synthetic and no external media is fetched.
"""
from __future__ import annotations
import argparse,hashlib,json,os,subprocess,tempfile,time
from pathlib import Path
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from threading import Thread
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright
from test_history_browser import shadow_node,node_value,click_node
from test_candidate_recovery_adapter_browser import PAGE,JS,ASSETS,FILES,HOST
from test_download_lifecycle_adapter_browser import png
ASSETS={**ASSETS,"/owned-with,comma.png":png((32,90,122))}

INSTRUMENT=JS.replace("messages.push(row);","row.at=performance.now();messages.push(row);")+r"""
let longTasks=[],clickAt=0,armed=false,rafTimes=[],measuring=false;
if(PerformanceObserver.supportedEntryTypes.includes('longtask')){
  new PerformanceObserver(list=>{for(const t of list.getEntries())longTasks.push({start:t.startTime,duration:t.duration})}).observe({type:'longtask',buffered:false});
}
document.addEventListener('click',e=>{if(armed&&e.isTrusted){clickAt=performance.now();armed=false}},true);
fixture.pressure=(mode,size)=>{
  if(mode==='duplicates'){
    const f=document.createDocumentFragment();
    for(let i=0;i<size;i++){const n=document.createElement('meta');n.setAttribute('property','og:image');n.content=i%2?'/owned-dom.png':'data:invalid';f.append(n)}
    document.head.append(f);
  }else if(mode==='srcset'){
    const picture=document.createElement('picture'),source=document.createElement('source');
    source.setAttribute('srcset','data:x 1x,'.repeat(size));picture.append(source);document.body.append(picture);
  }else if(mode==='short-srcset'||mode==='tokens'){
    const picture=document.createElement('picture'),source=document.createElement('source');
    source.setAttribute('srcset',mode==='short-srcset'?'/owned-dom.png 1x, /owned-extra-a.png 2x, /owned-extra-b.png 3x':'data:x 1x,'.repeat(size)+'/owned-after-token-budget.png 2x');
    picture.append(source);document.body.append(picture);
  }else if(mode==='comma-srcset'){
    const picture=document.createElement('picture'),source=document.createElement('source');
    source.setAttribute('srcset','data:image/png;base64,AAAA 1x, /owned-with,comma.png 2x, /owned-extra-z.png 3x');
    picture.append(source);document.body.append(picture);
  }else if(mode==='json-budget'){
    fixture.addJsonBudget();
  }else if(mode==='valid'){
    const f=document.createDocumentFragment();
    for(let i=0;i<size;i++){const n=document.createElement('meta');n.setAttribute('property','og:image');n.content='/owned-pressure-'+i+'.png';f.append(n)}
    document.head.append(f);
  }
  return {mode,size,domNodes:document.querySelectorAll('*').length,
    srcsetChars:document.querySelector('picture source[srcset]')?.getAttribute('srcset')?.length||0};
};
fixture.beginTiming=()=>{
  longTasks=[];rafTimes=[];clickAt=0;armed=true;measuring=true;
  const frame=t=>{if(!measuring)return;rafTimes.push(t);requestAnimationFrame(frame)};requestAnimationFrame(frame);
  return messages.length;
};
fixture.endTiming=from=>{
  measuring=false;const after=messages.slice(from);
  const relevant=after.filter(x=>x.type==='galaxy:rediscover-current-dom');
  const frameGaps=rafTimes.slice(1).map((t,i)=>t-rafTimes[i]);
  return {clickAt,firstRecoveryMs:relevant.length?relevant[0].at-clickAt:null,
    recoveryBatches:relevant.map(x=>x.candidates.length),recoveredPaths:relevant.flatMap(x=>x.candidates),
    recoveryMessages:relevant.length,longtasks:longTasks.filter(x=>x.start>=clickAt-20),
    maxFrameGapMs:frameGaps.length?Math.max(...frameGaps):0,
    frameCount:rafTimes.length,downloads:fixture.downloads.slice(),handoffs:fixture.autoAttempts.slice()};
};
"""
CASES={"valid-205":("valid",205),"duplicates-10k":("duplicates",10000),"duplicates-80k":("duplicates",80000),"srcset-6m":("srcset",600000),"valid-srcset":("short-srcset",3),"srcset-tokens":("tokens",2500),"srcset-comma":("comma-srcset",3),"json-budget-notice":("json-budget",35)}
def main():
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('--source',type=Path,required=True)
    ap.add_argument('--expect-commit',required=True);ap.add_argument('--expect-tree',required=True);ap.add_argument('--chromium',type=Path,required=True);ap.add_argument('--out',type=Path,required=True)
    ap.add_argument('--case',action='append',choices=CASES);ap.add_argument('--timing-budget-ms',type=int,default=100);a=ap.parse_args();assert a.timing_budget_ms>0;ext=a.source.resolve()/'browser-extension';out=a.out.resolve();out.mkdir(parents=True,exist_ok=False)
    def fingerprint():
        c,t=subprocess.check_output(['git','-C',str(a.source),'rev-parse','HEAD','HEAD^{tree}'],text=True).splitlines()
        return {"commit":c,"tree":t,"clean":not subprocess.check_output(['git','-C',str(a.source),'diff','HEAD','--',*[f'browser-extension/{f}' for f in FILES]]),"sha256":{f:hashlib.sha256((ext/f).read_bytes()).hexdigest() for f in FILES}}
    before=fingerprint();assert(before['commit'],before['tree'],before['clean'])==(a.expect_commit,a.expect_tree,True)
    report={'source_before':before,'scope':'actual Chromium explicit recovery click + controlled background module adapter; not MV3/device guarantee','timing_budget_ms':a.timing_budget_ms,'metrics':{},'checks':{},'errors':[],'external_blocked':[],'requests':[]}
    def check(k,ok):report['checks'][k]=bool(ok);print('PASS' if ok else 'FAIL',k,flush=True)
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            path=urlsplit(self.path).path;report['requests'].append(path)
            if path=='/':data,mime=PAGE.encode(),'text/html'
            elif path=='/adapter.js':data,mime=INSTRUMENT.encode(),'application/javascript'
            elif path in ASSETS:data,mime=ASSETS[path],'image/png'
            elif path.startswith('/source/') and Path(path).name in FILES:data,mime=(ext/Path(path).name).read_bytes(),'application/javascript'
            else:self.send_error(404);return
            self.send_response(200);self.send_header('Content-Type',mime);self.send_header('Content-Length',str(len(data)));self.send_header('Cache-Control','no-store');self.end_headers();self.wfile.write(data)
        def log_message(self,*_):pass
    with tempfile.TemporaryDirectory(prefix='galaxy-budget-owned-',dir='/tmp') as tmp,ThreadingHTTPServer(('127.0.0.1',0),Handler) as server,sync_playwright() as pw:
        base=Path(tmp)
        for k,v in (('HOME','home'),('TMPDIR','tmp'),('XDG_CONFIG_HOME','cfg'),('XDG_CACHE_HOME','cache'),('XDG_DATA_HOME','data'),('XDG_STATE_HOME','state'),('XDG_RUNTIME_DIR','run')):
            p=base/v;p.mkdir(mode=0o700);os.environ[k]=str(p)
        Thread(target=server.serve_forever,daemon=True).start();origin=f'http://127.0.0.1:{server.server_port}'
        browser=pw.chromium.launch(executable_path=str(a.chromium.resolve()),headless=True,chromium_sandbox=True,
            args=['--disable-background-networking','--disable-sync','--no-first-run','--disable-component-update','--no-proxy-server','--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1, EXCLUDE localhost'])
        try:
            for case in a.case or CASES:
                ctx=browser.new_context(viewport={'width':1280,'height':900},service_workers='block')
                def route(r):
                    u=urlsplit(r.request.url)
                    if f'{u.scheme}://{u.netloc}'==origin:r.continue_()
                    else:report['external_blocked'].append(f'{u.scheme}://{u.netloc}');r.abort()
                ctx.route('**/*',route);page=ctx.new_page();page.set_default_timeout(12000);errors=[]
                page.on('pageerror',lambda e:errors.append(str(e)))
                def wait(fn,sec=10):
                    stop=time.monotonic()+sec
                    while time.monotonic()<stop:
                        if fn():return True
                        page.wait_for_timeout(30)
                    return False
                def shot(name):page.screenshot(path=str(out/f'{case}-{name}.png'),timeout=12000)
                try:
                    page.goto(origin,wait_until='load');assert wait(lambda:page.evaluate('()=>!!window.fixture?.ready'))
                    assert wait(lambda:page.evaluate('()=>fixture.snapshot().then(s=>s.count===3)'))
                    page.evaluate('()=>fixture.open()');cdp=ctx.new_cdp_session(page);cdp.send('DOM.enable')
                    def node(sel):return shadow_node(cdp,HOST,sel)
                    def value(sel,expr):return node_value(cdp,node(sel),"function(){return "+expr+"}")
                    assert wait(lambda:node('.status') and '已加载' in value('.status','this.textContent'))
                    # Cache only the actual control/status CDP nodes before the
                    # massive DOM fixture. Repeated DOM.getDocument(depth=-1)
                    # would itself be a separate automation pressure artifact.
                    # DOM.getDocument resets this CDP session's node ids, so
                    # resolve both retained controls from the same root.
                    root=cdp.send("DOM.getDocument",{"depth":-1,"pierce":True})["root"]
                    host_id=cdp.send("DOM.querySelector",{"nodeId":root["nodeId"],"selector":"#"+HOST})["nodeId"]
                    shadow_id=cdp.send("DOM.describeNode",{"nodeId":host_id,"depth":1,"pierce":True})["node"]["shadowRoots"][0]["nodeId"]
                    refresh=cdp.send("DOM.querySelector",{"nodeId":shadow_id,"selector":".toolbar button:nth-of-type(2)"})["nodeId"]
                    status_node=cdp.send("DOM.querySelector",{"nodeId":shadow_id,"selector":".status"})["nodeId"]
                    def current_status():return node_value(cdp,status_node,"function(){return this.textContent}")
                    mode,size=CASES[case];pressure=page.evaluate('([mode,size])=>fixture.pressure(mode,size)',[mode,size])
                    # Only test explicit recovery after the ordinary mutation scan
                    # has completed; initial collection is deliberately unchanged.
                    page.wait_for_timeout(1200)
                    page.evaluate('()=>fixture.restart({autoHandoff:true})');assert page.evaluate('()=>fixture.snapshot().then(s=>s.count===0)')
                    shot('before')
                    from_idx=page.evaluate('()=>fixture.beginTiming()');page.wait_for_timeout(100)
                    requests_before=len(report['requests'])
                    click_node(page,cdp,refresh)
                    assert wait(lambda:'正在读取' not in current_status())
                    page.wait_for_timeout(200)
                    timing=page.evaluate('idx=>fixture.endTiming(idx)',from_idx)
                    snap=page.evaluate('()=>fixture.snapshot()');status=current_status()
                    shot('after')
                    check(case+'_trusted_click_to_first_recovery_within_budget',timing['firstRecoveryMs'] is not None and 0<=timing['firstRecoveryMs']<=a.timing_budget_ms)
                    check(case+'_no_recovery_main_thread_long_task_over_budget',all(x['duration']<=a.timing_budget_ms for x in timing['longtasks']))
                    check(case+'_bounded_batches_and_inventory',max(timing['recoveryBatches'],default=0)<=120 and sum(timing['recoveryBatches'])<=200 and snap['count']<=200)
                    if mode=='valid':check(case+'_normal_200_candidates_remain',snap['count']==200 and timing['recoveryBatches']==[120,80] and '200候选上限' in status and '资源上限' not in status)
                    known={"/owned-dom.png","/owned-json.png","/owned-no-network.m3u8"}
                    if mode=='short-srcset':
                        check(case+'_normal_srcset_existing_semantics',snap['count']==5 and set(timing['recoveredPaths'])==known|{"/owned-extra-a.png","/owned-extra-b.png"} and '资源上限' not in status)
                    if mode=='comma-srcset':
                        check(case+'_data_and_internal_comma_not_split_into_fake_urls',snap['count']==5 and set(timing['recoveredPaths'])==known|{"/owned-with,comma.png","/owned-extra-z.png"} and '资源上限' not in status)
                    if mode=='json-budget':
                        check(case+'_bounded_json_scan_is_explicitly_partial',snap['count']==31 and '资源上限' in status and '/owned-oversize.png' not in timing['recoveredPaths'])
                    if mode in ('duplicates','srcset','tokens'):
                        check(case+'_clear_partial_scan_notice_and_no_invented_url',snap['count']==3 and set(timing['recoveredPaths'])==known and '资源上限' in status)
                    check(case+'_no_unsolicited_action_or_new_media_request',not timing['downloads'] and not timing['handoffs'] and not any(x.endswith(('.png','.m3u8')) for x in report['requests'][requests_before:]))
                    check(case+'_no_page_error',not errors)
                    report['metrics'][case]={**pressure,**timing,'count':snap['count'],'status':status}
                    print(case,json.dumps(report['metrics'][case],ensure_ascii=False),flush=True)
                except Exception as exc:
                    report['errors'].append({'case':case,'error':str(exc),'page_errors':errors});shot('error')
                finally:ctx.close()
        finally:browser.close();server.shutdown()
    report['source_after']=fingerprint();check('source_unchanged',report['source_after']==before);check('no_external_network',not report['external_blocked'])
    (out/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2))
    print(json.dumps({'checks':len(report['checks']),'passed':sum(report['checks'].values()),'errors':report['errors']},ensure_ascii=False))
    raise SystemExit(0 if all(report['checks'].values()) and not report['errors'] else 1)
if __name__=='__main__':main()
