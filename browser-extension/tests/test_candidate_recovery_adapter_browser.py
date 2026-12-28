"""Real Chromium content/UI with controlled fresh background module instances.

No installed MV3 or actual service worker suspension claimed. The same content
script closures and actual DOM stay alive across isolated background imports.
Only self-generated loopback fixtures; no external requests or protocol launches.
"""
from __future__ import annotations
import argparse, hashlib, json, os, subprocess, tempfile, time
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright
from test_history_browser import shadow_node, node_value, click_node
from test_download_lifecycle_adapter_browser import png

ASSETS={"/owned-dom.png":png((19,89,158)),"/owned-json.png":png((178,60,11)),
        "/owned-network.png":png((95,112,30)),"/owned-small.png":png((1,2,3))}
FILES=("background.js","content.js","dynamic-scan.js","candidate-browser.js","post-assets.js","media-core.js","settings-core.js","handoff-policy.js")
HOST="galaxy-candidate-browser-host"; CHIP="galaxy-media-capture-host"
PAGE="""<!doctype html><html lang="zh-CN"><head><meta charset=utf-8><title>Owned static fixture</title>
<script type="application/ld+json">{"@type":"ImageObject","contentUrl":"/owned-json.png","name":"Owned JSON shape"}</script>
<meta property="og:video" content="/owned-no-network.m3u8"></head>
<body><h1>Owned static fixture</h1><img src="/owned-dom.png" alt="Owned DOM shape" width="96" height="96">
<script type="module" src="/adapter.js"></script></body></html>"""
JS=r"""
let background=null,networkObserver=null,workerSerial=0,tabGate=null,tabRelease=null,storage={},loseRecoveryReply=false;
const contentListeners=[],messages=[],downloads=[],autoAttempts=[],badge=[];
const SETTINGS='galaxyMediaCaptureSettings';const HISTORY='galaxyDownloadCenterIds';
const event={addListener(){},removeListener(){}};
let installingWorker=false;
const dispatch=(msg,sender={frameId:0,url:location.href,tab:{id:1,url:location.href}})=>new Promise((resolve,reject)=>{
  const row={type:msg.type,worker:workerSerial,page:msg.pageUrl||null,
    candidates:(msg.candidates||[]).map(c=>new URL(c.url,location.href).pathname)};
  messages.push(row);
  try{
    let answered=false;
    const keep=background(msg,sender,value=>{answered=true;row.ok=value?.ok;
      if(msg.type==='galaxy:rediscover-current-dom'&&loseRecoveryReply){loseRecoveryReply=false;reject(Error('Owned fixture lost inventory reply'));return}
      resolve(value)});
    if(!answered&&!keep)reject(Error('Fixture response missing'));
  }catch(error){reject(error)}
});
window.chrome={
  storage:{onChanged:event,local:{async get(k){return {[k]:structuredClone(storage[k])}},async set(v){Object.assign(storage,v)}}},
  runtime:{getURL:p=>location.origin+'/'+p,onMessage:{addListener(fn){if(installingWorker)background=fn;else contentListeners.push(fn)}},sendMessage:m=>dispatch(m)},
  downloads:{async download(spec){
    if(new URL(spec.url).origin!==location.origin)throw Error('nonfixture rejected');
    downloads.push(new URL(spec.url).pathname);const a=document.createElement('a');a.href=spec.url;a.download=spec.filename;document.body.append(a);a.click();a.remove();return downloads.length;
  }},
  tabs:{onRemoved:event,async get(){if(tabGate)await tabGate;return {id:1,url:location.href}},
    async sendMessage(id,msg){if(msg.type==='galaxy:auto-handoff'){autoAttempts.push(msg.id);return {ok:true}}
      for(const fn of contentListeners)fn(msg);return {ok:true}}},
  webRequest:{onHeadersReceived:{addListener(fn){networkObserver=fn}}},
  action:{onClicked:event,async setBadgeBackgroundColor(){},async setBadgeText(value){badge.push(value.text)}}
};
async function worker(){
  installingWorker=true;await import('/source/background.js?instance='+(++workerSerial));installingWorker=false;
  await dispatch({type:'galaxy:get-settings'});
}
await worker();
for(const file of ['content.js','dynamic-scan.js','post-assets.js','candidate-browser.js'])await import('/source/'+file);
const dom=document.querySelector('img');
window.fixture={
  dom,ready:true,messages,downloads,autoAttempts,badge,
  snapshot:()=>dispatch({type:'galaxy:get-candidates'}),
  async restart(settings={}){
    // Replace only worker listener/module, keep page identity/content closures.
    storage[SETTINGS]=settings;await worker();
  },
  open(){for(const fn of contentListeners)fn({type:'galaxy:toggle-candidate-browser'})},
  sameDom(){return dom===document.querySelector('img')&&dom.isConnected},
  async oldId(id){return dispatch({type:'galaxy:download-candidate',id})},
  async staleHandoff(id){return dispatch({type:'galaxy:get-handoff-source',id})},
  async network(){networkObserver({tabId:1,url:location.origin+'/owned-network.png',responseHeaders:[{name:'Content-Type',value:'image/png'}]})},
  overlay(visible){const n=document.createElement('div');n.id='owned-blocker';n.setAttribute('role','dialog');n.style.cssText='position:fixed;bottom:4px;left:4px;background:white;padding:12px;'+(visible?'':'display:none');n.textContent='Please complete the security check to continue';document.body.append(n)},
  holdTab(){tabGate=new Promise(r=>tabRelease=r)},releaseTab(){tabGate=null;tabRelease();tabRelease=null},
  workerSerial:()=>workerSerial,
  clearCurrent(){document.querySelector('img')?.remove();document.querySelector('script[type="application/ld+json"]')?.remove();document.querySelector('meta[property="og:video"]')?.remove()},
  move(){history.pushState({},'','/new-page');this.clearCurrent()},
  returnNewA(){history.pushState({},'','/');const n=document.createElement('meta');n.setAttribute('property','og:image');n.content='/owned-new-a.png';document.head.append(n)},
  addCap(){for(let i=0;i<205;i++){const n=document.createElement('meta');n.setAttribute('property','og:image');n.content='/owned-cap-'+i+'.png';document.head.append(n)}},
  addJsonBudget(){const n=document.createElement('script');n.type='application/ld+json';n.textContent=JSON.stringify({'@type':'ImageObject',contentUrl:'/owned-oversize.png',name:'x'.repeat(2500000)});document.head.append(n);
    for(let i=0;i<35;i++){const n=document.createElement('script');n.type='application/ld+json';n.textContent=JSON.stringify({'@type':'ImageObject',contentUrl:'/owned-json-budget-'+i+'.png',name:'budget '+i});document.head.append(n)}},
  loseRecovery(){loseRecoveryReply=true},
  async invalidRecovery(mode){
    const page=location.href,raw={url:location.origin+'/owned-json.png',source:'meta-media',pageUrl:page,mediaKind:'image'};
    const sender={frameId:0,url:page,tab:{id:1,url:page}};
    if(mode==='frame')sender.frameId=2;
    if(mode==='sender')sender.url=page+'/wrong';
    if(mode==='tab')sender.tab.url=page+'/wrong';
    if(mode==='raw')raw.pageUrl=page+'/wrong';
    if(mode==='source')raw.source='performance';
    return dispatch({type:'galaxy:rediscover-current-dom',pageUrl:page,candidates:[raw]},sender);
  }
};
"""
CASES=("refresh","open-chip","partial-network","active-refresh","visible-overlay","hidden-overlay","ignored","navigation","invalid-recovery","cap","json-budget","network-only","empty-ignored","lost-reply","chip-reopen","aba-navigation","blocked-mid")
def main():
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('--source',type=Path,required=True);ap.add_argument('--expect-commit',required=True);ap.add_argument('--expect-tree',required=True)
    ap.add_argument('--chromium',type=Path,required=True);ap.add_argument('--out',type=Path,required=True);ap.add_argument('--case',action='append',choices=CASES)
    a=ap.parse_args();ext=a.source.resolve()/'browser-extension';out=a.out.resolve();out.mkdir(parents=True,exist_ok=False)
    def fingerprint():
        c,t=subprocess.check_output(['git','-C',str(a.source),'rev-parse','HEAD','HEAD^{tree}'],text=True).splitlines()
        return {"commit":c,"tree":t,"clean":not subprocess.check_output(['git','-C',str(a.source),'diff','HEAD','--',*[f'browser-extension/{f}' for f in FILES]]),"sha256":{f:hashlib.sha256((ext/f).read_bytes()).hexdigest() for f in FILES}}
    before=fingerprint();assert (before['commit'],before['tree'],before['clean'])==(a.expect_commit,a.expect_tree,True)
    report={"source_before":before,"scope":"real Chromium UI + explicit replacement background module adapter; not actual installed MV3 worker","checks":{},"metrics":{},"requests":[],"external_blocked":[],"errors":[]}
    def check(name,passed):
        report['checks'][name]=bool(passed);print('PASS' if passed else 'FAIL',name,flush=True)
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            path=urlsplit(self.path).path;report['requests'].append(path)
            if path in ('/','/new-page'):data,mime=PAGE.encode(),'text/html'
            elif path=='/adapter.js':data,mime=JS.encode(),'application/javascript'
            elif path in ASSETS:data,mime=ASSETS[path],'image/png'
            elif path.startswith('/source/') and Path(path).name in FILES:data,mime=(ext/Path(path).name).read_bytes(),'application/javascript'
            else:self.send_error(404);return
            self.send_response(200);self.send_header('Content-Type',mime);self.send_header('Content-Length',str(len(data)));self.send_header('Cache-Control','no-store');self.end_headers();self.wfile.write(data)
        def log_message(self,*args):pass
    with tempfile.TemporaryDirectory(prefix='galaxy-owned-recovery-',dir='/tmp') as tmp,ThreadingHTTPServer(('127.0.0.1',0),Handler) as server,sync_playwright() as pw:
        base=Path(tmp)
        for k,v in (('HOME','home'),('TMPDIR','tmp'),('XDG_CONFIG_HOME','cfg'),('XDG_CACHE_HOME','cache'),('XDG_DATA_HOME','data'),('XDG_STATE_HOME','state'),('XDG_RUNTIME_DIR','run')):
            p=base/v;p.mkdir(mode=0o700);os.environ[k]=str(p)
        Thread(target=server.serve_forever,daemon=True).start();origin=f'http://127.0.0.1:{server.server_port}'
        browser=pw.chromium.launch(executable_path=str(a.chromium.resolve()),headless=True,chromium_sandbox=True,
           args=['--disable-background-networking','--disable-sync','--no-first-run','--disable-component-update','--no-proxy-server','--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1, EXCLUDE localhost'])
        try:
            for case in a.case or CASES:
                ctx=browser.new_context(accept_downloads=True,viewport={'width':1280,'height':900},service_workers='block')
                def route(r):
                    u=urlsplit(r.request.url)
                    if f'{u.scheme}://{u.netloc}'==origin:r.continue_()
                    else:report['external_blocked'].append(f'{u.scheme}://{u.netloc}');r.abort()
                ctx.route('**/*',route);page=ctx.new_page();page.set_default_timeout(3500);errs=[];saved=[]
                page.on('pageerror',lambda e:errs.append(str(e)));page.on('download',lambda d:saved.append(d))
                def wait(fn,sec=5):
                    deadline=time.monotonic()+sec
                    while time.monotonic()<deadline:
                        if fn():return True
                        page.wait_for_timeout(30)
                    return False
                def shot(name):page.screenshot(path=str(out/f'{case}-{name}.png'))
                def snapshot():return page.evaluate('()=>fixture.snapshot()')
                def ids(s):return {x['label']:x['id'] for x in s['candidates']}
                def messages():return page.evaluate('()=>fixture.messages.slice()')
                def state():return page.evaluate('()=>({downloads:fixture.downloads.slice(),autoAttempts:fixture.autoAttempts.slice(),worker:fixture.workerSerial(),sameDom:fixture.sameDom()})')
                def node(selector,host=HOST):return shadow_node(cdp,host,selector)
                def click(selector,host=HOST):click_node(page,cdp,node(selector,host))
                def value(selector,expr,host=HOST):return node_value(cdp,node(selector,host),"function(){return "+expr+"}")
                def ready():return node('.status') and '已加载' in value('.status','this.textContent')
                try:
                    page.goto(origin,wait_until='load');assert wait(lambda:page.evaluate('()=>!!window.fixture?.ready'))
                    assert wait(lambda:snapshot()['count']==3),snapshot()
                    initial=snapshot();old=ids(initial);assert set(old)=={'Owned DOM shape','Owned JSON shape','og:video'},old
                    cdp=ctx.new_cdp_session(page);cdp.send('DOM.enable')
                    if case not in ('open-chip','chip-reopen'):
                        page.evaluate('()=>fixture.open()');assert wait(ready)
                        click('.toolbar button:first-of-type') # all current direct rows
                        assert value('.toolbar button:nth-of-type(3)','this.textContent')=='批量下载 2'
                    shot('before')
                    check(case+'_initial_three_live_candidates',initial['count']==3)
                    if case in ('cap','json-budget'):
                        page.evaluate('()=>fixture.addCap()' if case=='cap' else '()=>fixture.addJsonBudget()')
                        page.wait_for_timeout(450)
                    if case!='active-refresh':
                        page.evaluate('settings=>fixture.restart(settings)',{'ignoredDomains':['127.0.0.1']} if case in ('ignored','empty-ignored') else {'autoHandoff':True})
                        check(case+'_same_document_new_empty_background',snapshot()['count']==0 and state()['sameDom'] and state()['worker']==2)
                        # Stale IDs must be rejected without any download even before rediscovery.
                        stale=page.evaluate('id=>fixture.oldId(id)',old['Owned DOM shape'])
                        stale_stream=page.evaluate('id=>fixture.staleHandoff(id)',old['og:video'])
                        check(case+'_old_ids_rejected_no_external_action',not stale['ok'] and not stale_stream['ok'] and not state()['downloads'])
                    if case=='refresh':
                        # The old rendered control is physically clicked before recovery.
                        click('.row .actions button[data-direct-control]');assert wait(lambda:'失效' in value('.status','this.textContent'))
                        check(case+'_actual_stale_button_rejected',not state()['downloads'])
                        shot('stale-button')
                    if case in ('network-only','empty-ignored'):
                        page.evaluate('()=>fixture.clearCurrent()');page.wait_for_timeout(220)
                    if case in ('active-refresh','partial-network','network-only'):
                        page.evaluate('()=>fixture.network()');assert wait(lambda:snapshot()['count']==(4 if case=='active-refresh' else 1))
                    live_before=snapshot()
                    if case in ('visible-overlay','hidden-overlay'):
                        page.evaluate('visible=>fixture.overlay(visible)',case=='visible-overlay');page.wait_for_timeout(250)
                    before_refresh=messages();requests_before=len(report['requests'])
                    if case=='open-chip':
                        click('.g-chip',CHIP);assert wait(lambda:node('.g-status',CHIP))
                    elif case=='chip-reopen':
                        page.evaluate('()=>fixture.holdTab()');click('.g-chip',CHIP)
                        assert wait(lambda:any(x['type']=='galaxy:rediscover-current-dom' for x in messages()[len(before_refresh):]))
                        click('.g-chip',CHIP);click('.g-chip',CHIP)
                        page.evaluate('()=>fixture.releaseTab()')
                        assert wait(lambda:node('.g-status',CHIP))
                    elif case=='lost-reply':
                        page.evaluate('()=>fixture.loseRecovery()');click('.toolbar button:nth-of-type(2)')
                        assert wait(lambda:'lost inventory reply' in value('.status','this.textContent'))
                        lost_state=snapshot();shot('lost-reply')
                        click('.toolbar button:nth-of-type(2)')
                    elif case=='blocked-mid':
                        page.evaluate('()=>fixture.holdTab()');click('.toolbar button:nth-of-type(2)')
                        assert wait(lambda:any(x['type']=='galaxy:rediscover-current-dom' for x in messages()[len(before_refresh):]))
                        page.evaluate('()=>fixture.overlay(true)');page.evaluate('()=>fixture.releaseTab()')
                        assert wait(lambda:'访问状态' in value('.status','this.textContent'))
                        blocked_calls=[x for x in messages()[len(before_refresh):] if x['type']=='galaxy:rediscover-current-dom'];shot('mid-blocked')
                        click('.toolbar button:nth-of-type(2)')
                    elif case=='aba-navigation':
                        page.evaluate('()=>fixture.holdTab()');click('.toolbar button:nth-of-type(2)')
                        assert wait(lambda:any(x['type']=='galaxy:rediscover-current-dom' for x in messages()[len(before_refresh):]))
                        page.evaluate('()=>fixture.move()')
                        assert wait(lambda:any(x['type']=='galaxy:page-reset' and x['page'].endswith('/new-page') for x in messages()[len(before_refresh):]),3),'real first reset missing'
                        page.evaluate('()=>fixture.returnNewA()')
                        assert wait(lambda:any(x['type']=='galaxy:page-reset' and x['page']==origin+'/' for x in messages()[len(before_refresh):]),3),'real second reset missing'
                        assert wait(lambda:snapshot()['count']==1),'new A current inventory missing'
                        new_a=snapshot();page.evaluate('()=>fixture.releaseTab()')
                        assert wait(lambda:'切换' in value('.status','this.textContent')),'old A result not reported as changed'
                    elif case=='navigation':
                        page.evaluate('()=>fixture.holdTab()');click('.toolbar button:nth-of-type(2)')
                        # Initial RED completes immediately (no live check); final enters guarded recovery.
                        wait(lambda:any(x['type']=='galaxy:rediscover-current-dom' for x in messages()[len(before_refresh):]),1)
                        page.evaluate('()=>fixture.move()');page.evaluate('()=>fixture.releaseTab()')
                        page.wait_for_timeout(300)
                    elif case=='invalid-recovery':
                        for mode in ('frame','sender','tab','raw','source'):
                            result=page.evaluate('mode=>fixture.invalidRecovery(mode)',mode)
                            check(case+'_'+mode+'_rejected',not result.get('ok'))
                    else:click('.toolbar button:nth-of-type(2)')
                    if case not in ('navigation','aba-navigation','invalid-recovery'):
                        # Wait for a new visible final result; the old implementation
                        # can complete instantly with the wrong zero inventory.
                        if case in ('open-chip','chip-reopen'):assert wait(lambda:node('.g-status',CHIP))
                        else:assert wait(lambda:'正在读取' not in value('.status','this.textContent'))
                    page.wait_for_timeout(180)
                    final=snapshot();now=ids(final);st=state();added=messages()[len(before_refresh):];recovery_paths=report['requests'][requests_before:]
                    if case in ('refresh','open-chip','partial-network','active-refresh','hidden-overlay','chip-reopen','lost-reply'):
                        expected=3+(case in ('partial-network','active-refresh'))
                        check(case+'_current_dom_and_structured_sources_recovered',final['count']==expected and set(old)<=set(now))
                        if case=='active-refresh':
                            check(case+'_active_ids_and_selection_retained',all(now.get(k)==v for k,v in old.items()) and value('.toolbar button:nth-of-type(3)','this.textContent')=='批量下载 2')
                        else:
                            check(case+'_fresh_ids_no_old_selection',all(now.get(k) and now[k]!=v for k,v in old.items()) and (case in ('open-chip','chip-reopen') or value('.toolbar button:nth-of-type(3)','this.disabled')))
                        if case in ('active-refresh','partial-network'):
                            check(case+'_existing_network_id_retained',now.get('Network media')==ids(live_before).get('Network media'))
                        if case=='chip-reopen':
                            check(case+'_one_ui_list_and_status_one_recovery',value('.g-panel','this.querySelectorAll(".g-list").length===1&&this.querySelectorAll(".g-status").length===1',CHIP) and len([x for x in added if x['type']=='galaxy:rediscover-current-dom'])==1)
                        if case=='lost-reply':
                            check(case+'_lost_reply_retry_retains_already_discovered_ids',ids(lost_state)==now and len([x for x in added if x['type']=='galaxy:rediscover-current-dom'])==2)
                        if case=='refresh' and final['count']==3:
                            page.evaluate('()=>fixture.network()');assert wait(lambda:snapshot()['count']==4)
                            check(case+'_later_normal_observation_does_not_replay_recovered_stream',not state()['autoAttempts'])
                            # Preserve the actual recovered inventory evidence from before this later observation.
                            # Real current UI click on one image and exact bytes.
                            click('.row:has(.label) .actions button[data-direct-control]')
                            assert wait(lambda:len(saved)==1)
                            got=hashlib.sha256(Path(saved[0].path()).read_bytes()).hexdigest()
                            check(case+'_new_selection_real_exact_single_png',len(state()['downloads'])==1 and got==hashlib.sha256(ASSETS[state()['downloads'][0]]).hexdigest())
                        elif case=='refresh':
                            check(case+'_later_normal_observation_does_not_replay_recovered_stream',False)
                            check(case+'_new_selection_real_exact_single_png',False)
                    elif case in ('visible-overlay','ignored','empty-ignored','invalid-recovery'):
                        check(case+'_no_candidate_recovered',final['count']==0)
                        if case=='visible-overlay':check(case+'_blocked_explicit_status','访问' in value('.status','this.textContent') or '确认' in value('.status','this.textContent'))
                        if case in ('ignored','empty-ignored'):check(case+'_ignored_explicit_status','排除' in value('.status','this.textContent'))
                        if case=='empty-ignored':check(case+'_empty_recovery_still_runs_saved_policy',len([x for x in added if x['type']=='galaxy:rediscover-current-dom' and x['candidates']==[] and x.get('ok') is False])==1)
                    elif case=='navigation':
                        check(case+'_stale_snapshot_never_published',not final['count'] and not any(x.get('ok') for x in added if x['type']=='galaxy:rediscover-current-dom'))
                    elif case=='aba-navigation':
                        check(case+'_two_actual_page_resets_preserved_new_A_inventory',final['count']==1 and ids(new_a)==now and not set(old)&set(now)
                              and not any(x.get('ok') for x in added if x['type']=='galaxy:rediscover-current-dom')
                              and page.evaluate('()=>fixture.badge.at(-1)')=='1')
                    elif case=='network-only':
                        check(case+'_empty_recovery_preserves_current_network_id',final['count']==1 and ids(live_before)==now
                              and len([x for x in added if x['type']=='galaxy:rediscover-current-dom' and x['candidates']==[] and x.get('ok')])==1)
                    elif case=='cap':
                        batches=[x['candidates'] for x in added if x['type']=='galaxy:rediscover-current-dom']
                        check(case+'_200_cap_and_120_batch_limit',final['count']==200 and [len(x) for x in batches]==[120,80] and len(set(sum(batches,[])))==200)
                    elif case=='json-budget':
                        sent=sum([x['candidates'] for x in added if x['type']=='galaxy:rediscover-current-dom'],[])
                        check(case+'_bounded_30_scripts_skip_oversized',final['count']==31 and len(sent)==31 and '/owned-oversize.png' not in sent and '/owned-json-budget-27.png' in sent and '/owned-json-budget-28.png' not in sent)
                    elif case=='blocked-mid':
                        check(case+'_visible_blocker_closes_inventory_and_does_not_recover_again',len(blocked_calls)==1 and len([x for x in added if x['type']=='galaxy:rediscover-current-dom'])==1
                              and value('.list','this.querySelectorAll(".row").length===0') and '访问状态' in value('.status','this.textContent'))
                    check(case+'_no_auto_handoff_or_unsolicited_download',not st['autoAttempts'] and not st['downloads'])
                    check(case+'_no_media_fetch_during_recovery',not any(path.endswith(('.png','.m3u8')) for path in recovery_paths))
                    shot('after')
                    report['metrics'][case]={'initial':initial,'before_refresh':live_before,'final':final,'messages':added,'state':st,
                        'status':value('.g-status','this.textContent',CHIP) if case in ('open-chip','chip-reopen') else value('.status','this.textContent'),
                        'saved_sha256':[hashlib.sha256(Path(x.path()).read_bytes()).hexdigest() for x in saved],'saved_paths':state()['downloads']}
                    check(case+'_no_page_error',not errs)
                except Exception as e:
                    report['errors'].append({'case':case,'error':str(e),'page_errors':errs});shot('error');print('ERROR',case,e,flush=True)
                finally:ctx.close()
        finally:browser.close();server.shutdown()
    report['source_after']=fingerprint();check('source_unchanged',report['source_after']==before);check('no_external_network',not report['external_blocked'])
    (out/'report.json').write_text(json.dumps(report,indent=2,ensure_ascii=False))
    print(json.dumps({'checks':len(report['checks']),'passed':sum(report['checks'].values()),'errors':report['errors']},ensure_ascii=False))
    raise SystemExit(0 if all(report['checks'].values()) and not report['errors'] else 1)
if __name__=='__main__':main()
