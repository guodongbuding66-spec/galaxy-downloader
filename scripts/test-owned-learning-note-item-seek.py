"""Actual wrong-lesson note seek audit. One course, two owned silent H.264
lessons and a real SQLite note belonging ONLY to lesson B. Let actual A
playback naturally end; hold A's genuine completed-progress HTTP response
AFTER the original commit, then use the ordinary same-course UI refresh.
Only proceed if B's real note is visible while old A remains mounted. Click
that note, inspect actual trusted media events, clocks, durable SQLite and
progress requests. No synthetic event, injected state, fake response, or
artificially forced mismatched UI. External requests remain prohibited.
"""
from __future__ import annotations
import argparse, hashlib, importlib.util, json, os, re, sqlite3, sys, tempfile, threading, time, traceback
from pathlib import Path
from urllib.parse import urlsplit

TOKEN='owned-r140-note-item-fixture'
SUPPORT_SHA='22411261886e4ab4f724773c60b49fc1c462358da63ea0754b0fa33800fb0f31'
NOTE_BODY='Owned B-only note: keep original text 字幕'
NOTE_TIME=4.25
class Blocked(RuntimeError):pass

def sha(b):return hashlib.sha256(b).hexdigest()
def load(p,n):
    spec=importlib.util.spec_from_file_location(n,p);m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);return m

def run(args):
    source=args.source.resolve();sup=source/'scripts/test-local-headless-active-playback-failure.py';assert sha(sup.read_bytes())==SUPPORT_SHA;common=load(sup,'owned_r134_support');before=common.identity(source);assert before=={'commit':args.expect_commit,'tree':args.expect_tree,'clean':True}
    common.TOKEN=TOKEN;common.PLAYBACK=re.compile(r'^/v1/learning/playback/([A-Za-z0-9_-]{32,128})/([a-f0-9]{32})$');common.TICKET=re.compile(r'^/v1/learning/media/([a-f0-9]{32})/playback-ticket$')
    def redact(v):return re.sub(r'/v1/learning/playback/[A-Za-z0-9_-]{32,128}/','/v1/learning/playback/<redacted>/',str(v)).replace(TOKEN,'<fixture-token>')
    sys.path[:0]=[str(source/'scripts'),str(source/'local-engine')];support=common.own_support(source);out=args.out.resolve();out.mkdir(parents=True,exist_ok=False)
    net={k:[] for k in ('blocked','externalResponses','externalFailures','cdpExternalRequests','cdpExternalResponses','ownedResponses','allowedPosts')};report={'scope':__doc__,'sourceBefore':before,'viewport':[args.width,args.height],'checks':{},'network':net,'screenshots':[],'pageErrors':[],'cspErrors':[],'passed':False};gate=threading.Event();release=threading.Event();finished=threading.Event();timeline=[];lock=threading.Lock();errors=[]
    def mark(event,**extra):
        with lock:timeline.append({'event':event,'timeNs':time.monotonic_ns(),'thread':threading.get_ident(),**extra})
    def ck(n,b):assert n not in report['checks'],n;report['checks'][n]=bool(b);print('PASS' if b else 'FAIL',n,flush=True);return bool(b)
    def req(n,b):
        if not ck(n,b):raise Blocked(n)
    try:
      with tempfile.TemporaryDirectory(prefix='owned-r140-note-item-') as d:
        root=Path(d);from native_test_runtime import isolated_runtime
        os.environ.update(isolated_runtime(root/'runtime'))
        for k,n in (('HOME','home'),('XDG_CONFIG_HOME','config'),('XDG_CACHE_HOME','cache'),('XDG_DATA_HOME','home-data'),('XDG_STATE_HOME','home-state'),('XDG_RUNTIME_DIR','xdg-runtime')):
            p=root/n;p.mkdir(mode=0o700);os.environ[k]=str(p)
        os.environ.update({k:'http://127.0.0.1:9' for k in ('HTTP_PROXY','HTTPS_PROXY','ALL_PROXY','http_proxy','https_proxy','all_proxy')});os.environ.update(NO_PROXY='127.0.0.1,localhost',no_proxy='127.0.0.1,localhost')
        dl,st,pr,data=(root/x for x in ('downloads','state','program','data'))
        for p in (dl,st,pr,data):p.mkdir()
        a,b,files=common.make_files(root);report['fixtures']=files;ap=dl/'Owned red lesson A.mp4';bp=dl/'Owned blue lesson B.mp4';ap.write_bytes(a);bp.write_bytes(b)
        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw,support.LocalOnly() as guard:
          from headless_api import GalaxyApiServer,GalaxyApiRequestHandler
          from headless_service import HeadlessRuntime
          from headless_media_api import HeadlessMediaApi,HeadlessMediaContext
          from headless_learning_api import HeadlessLearningApi,HeadlessLearningContext
          from media_library import sync_media_library,list_media_items
          from course_workspace import course_database_path
          import headless_web_dashboard
          assert headless_web_dashboard._DASHBOARD_ROOT.resolve()==source/'local-engine/web-dashboard'
          mctx=HeadlessMediaContext(pr,st,dl);lc=HeadlessLearningContext(pr,data,st,dl)
          assert sync_media_library(mctx,[{'state':'completed','filePath':str(p),'fileName':p.name,'label':p.stem,'durationSeconds':common.DURATION} for p in (ap,bp)])==2
          items={x['fileName']:x['id'] for x in list_media_items(mctx)};mid,bid=items[ap.name],items[bp.name]
          learning=HeadlessLearningApi(dl,context=lc);course=learning.create_course({'name':'Owned note identity course'})['course']['id'];one=learning.add_item(course,{'mediaId':mid})['item']['id'];two=learning.add_item(course,{'mediaId':bid})['item']['id'];learning.set_progress(one,{'progressSeconds':21.5,'completed':False});note=learning.create_note(two,{'timestampSeconds':NOTE_TIME,'body':NOTE_BODY})['note'];report['ids']={'course':course,'AItem':one,'BItem':two,'AMedia':mid,'BMedia':bid,'BNote':note['id']};report['seededBNote']=note
          db=course_database_path(lc).resolve();assert db.is_relative_to(root)
          def persisted():
              with sqlite3.connect(db.as_uri()+'?mode=ro',uri=True,timeout=5) as c:
                  c.row_factory=sqlite3.Row;rows=[dict(x) for x in c.execute('SELECT id, media_id, position, progress_seconds, completed FROM course_items WHERE course_id=? ORDER BY position',(course,))]
              assert [x['id'] for x in rows]==[one,two] and [x['media_id'] for x in rows]==[mid,bid];return {'A':rows[0],'B':rows[1]}
          report['initialDB']=persisted();assert report['initialDB']['A']['progress_seconds']==21.5 and report['initialDB']['B']['progress_seconds']==0 and not learning.notes(one)['notes'] and learning.notes(two)['notes'][0]['id']==note['id']
          posts={f'/v1/learning/media/{x}/playback-ticket' for x in (mid,bid)}|{f'/v1/learning/items/{x}/progress' for x in (one,two)}
          class Observed(GalaxyApiRequestHandler):
              def send_response(self,code,message=None):
                  # Real production _json occurs only after set_progress has
                  # committed. Hold only the first actual A completed receipt.
                  if self.command=='POST' and urlsplit(self.path).path==f'/v1/learning/items/{one}/progress' and code==200 and not gate.is_set() and persisted()['A']['completed']==1:
                      report['dbACompletedBeforeResponse']=persisted();mark('real_A_completion_committed_before_delivery',db=report['dbACompletedBeforeResponse']);gate.set()
                      if not release.wait(30):errors.append('completion response gate timed out');raise TimeoutError('owned gate timeout')
                      mark('real_A_completion_response_released');finished.set()
                  return super().send_response(code,message)
          runtime=HeadlessRuntime(dl,max_queue_size=2);guard.phase='server';server=GalaxyApiServer(('127.0.0.1',0),runtime,TOKEN,'127.0.0.1',HeadlessMediaApi(dl,context=mctx),learning_api=learning)
          origin=f'http://127.0.0.1:{server.server_port}';guard.port=server.server_port;guard.phase='runtime';server.RequestHandlerClass=Observed;worker=threading.Thread(target=server.serve_forever,daemon=True);worker.start()
          launch={'headless':True,'chromium_sandbox':True,'args':['--disable-background-networking','--disable-sync','--disable-component-update','--disable-domain-reliability','--no-first-run','--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE 127.0.0.1','--proxy-server=http://127.0.0.1:9','--proxy-bypass-list=<-loopback>;'+urlsplit(origin).netloc]}
          if args.chromium:launch['executable_path']=str(args.chromium.resolve())
          try:
            browser=pw.chromium.launch(**launch)
            try:
              context=browser.new_context(viewport={'width':args.width,'height':args.height},device_scale_factor=1,color_scheme='light',reduced_motion='reduce',service_workers='block');page=context.new_page();page.set_default_timeout(9000)
              def external(url):u=urlsplit(url);return u.scheme!='data' and f'{u.scheme}://{u.netloc}'!=origin
              def route_guard(rr):
                  q=rr.request;u=urlsplit(q.url)
                  if not external(q.url) and (q.method in ('GET','HEAD') or q.method=='POST' and u.path in posts):
                      if q.method=='POST':net['allowedPosts'].append({'path':u.path,'body':q.post_data,'timeNs':time.monotonic_ns()})
                      rr.continue_()
                  else:net['blocked'].append({'method':q.method,'path':common.public_path(q.url),'origin':u.netloc});rr.abort()
              context.route('**/*',route_guard);context.add_init_script(f"sessionStorage.setItem('galaxy.headless.token',{json.dumps(TOKEN)})")
              context.add_init_script("""(()=>{const owned=OWNED,helper=HELPER,original=window.fetch.bind(window),probes=[],unexpected=[];Object.defineProperty(window,'__r140Network',{value:()=>({probes:probes.slice(),unexpected:unexpected.slice()}),configurable:false,writable:false});window.fetch=function(input,init){const req=input instanceof Request?input:null;let u;try{u=new URL(req?req.url:String(input),location.href)}catch{unexpected.push('invalid URL');return Promise.reject(new TypeError('Fixture rejected URL'))}if(u.origin===owned||u.protocol==='data:')return original(input,init);const method=String(init?.method??req?.method??'GET').toUpperCase(),h=new Headers(init?.headers??req?.headers??{});const d={origin:u.origin,path:u.pathname,query:!!u.search,hash:!!u.hash,method,headerNames:[...h.keys()],preview:h.get('x-galaxy-preview'),cache:init?.cache??req?.cache??null,frame:location.pathname};if(u.origin===helper&&u.pathname==='/health'&&!u.search&&!u.hash&&method==='GET'&&h.get('x-galaxy-preview')==='1'&&d.headerNames.length===1&&d.cache==='no-store'&&init?.body==null){probes.push({...d,stack:String(new Error().stack||'')});return Promise.reject(new TypeError('Fixture local preview helper intentionally offline'))}unexpected.push(d);return Promise.reject(new TypeError('Fixture rejected non-owned fetch'));};})();""".replace('OWNED',json.dumps(origin)).replace('HELPER',json.dumps(common.HELPER)))
              context.add_init_script("""(()=>{const events=[];const ids=new WeakMap();let n=0;Object.defineProperty(window,'__r140Events',{value:()=>events.slice()});for(const t of ['loadedmetadata','loadeddata','playing','timeupdate','seeking','seeked','pause','ended','error','emptied'])document.addEventListener(t,e=>{const m=e.target;if(!(m instanceof HTMLMediaElement)||!m.classList.contains('learning-player-media'))return;if(!ids.has(m))ids.set(m,++n);events.push({node:ids.get(m),itemId:m.dataset.learningItemId||null,type:e.type,trusted:e.isTrusted,time:m.currentTime,at:performance.now(),ready:m.readyState,seeking:m.seeking,ended:m.ended,paused:m.paused,error:m.error?.code||null,frames:m.getVideoPlaybackQuality?.().totalVideoFrames??null});},true);})();""")
              cdp=context.new_cdp_session(page);cdp.send('Network.enable');cdp.send('Network.setBlockedURLs',{'urls':[common.HELPER+'/*']})
              def response(r):
                  u=urlsplit(r.url);m=common.PLAYBACK.fullmatch(u.path);t=common.TICKET.fullmatch(u.path)
                  if external(r.url):net['externalResponses'].append({'origin':u.netloc,'status':r.status})
                  elif u.path.startswith('/v1/learning/'):net['ownedResponses'].append({'path':common.public_path(r.url),'method':r.request.method,'status':r.status,'timeNs':time.monotonic_ns()})
              page.on('response',response);page.on('requestfailed',lambda q:net['externalFailures'].append({'origin':urlsplit(q.url).netloc,'failure':q.failure}) if external(q.url) else None);page.on('pageerror',lambda e:report['pageErrors'].append(redact(e)));page.on('console',lambda m:report['cspErrors'].append(redact(m.text)) if m.type=='error' and 'Content Security Policy' in m.text else None)
              cdp.on('Network.requestWillBeSent',lambda e:net['cdpExternalRequests'].append({'path':common.public_path(e['request']['url']),'origin':urlsplit(e['request']['url']).netloc}) if external(e['request']['url']) else None);cdp.on('Network.responseReceived',lambda e:net['cdpExternalResponses'].append({'origin':urlsplit(e['response']['url']).netloc,'status':e['response']['status']}) if external(e['response']['url']) else None)
              def wait(pred,seconds=8):
                  end=time.monotonic()+seconds
                  while time.monotonic()<end:
                      if pred():return True
                      page.wait_for_timeout(50)
                  return False
              def media():return page.locator('#learningPlayerStage video')
              def obs(el):return el.evaluate("""e=>({connected:e.isConnected,id:e.dataset.learningItemId||null,paused:e.paused,ended:e.ended,seeking:e.seeking,time:e.currentTime,duration:Number.isFinite(e.duration)?e.duration:null,ready:e.readyState,error:e.error?.code||null,frames:e.getVideoPlaybackQuality().totalVideoFrames,src:!!e.getAttribute('src')})""")
              def events():return page.evaluate('window.__r140Events()')
              def note_row():return page.locator('#learningNotesList .learning-note-row').filter(has_text=NOTE_BODY)
              def note_status():return {'text':page.locator('#learningNotesStatus').inner_text(),'tone':page.locator('#learningNotesStatus').get_attribute('data-tone') or ''}
              def shot(n):p=out/(n+'.png');page.screenshot(path=str(p),timeout=12000);report['screenshots'].append(p.name)
              try:
                  r=page.goto(origin+'/dashboard/',wait_until='domcontentloaded',timeout=20000);req('unchanged_actual_csp',r.headers.get('content-security-policy','')==common.CSP)
                  page.wait_for_function("document.querySelector('#previewHelperState')?.dataset.state==='offline'&&document.querySelector('#metricEngine')?.textContent==='在线'",timeout=13000)
                  page.locator('[data-learning-view]').click();req('actual_course_and_start_action',wait(lambda:page.locator(f'[data-learning-course="{course}"].is-selected').count()==1 and page.locator('#learningPlayerAction').is_enabled()));req('B_only_note_not_present_while_A_resume',note_row().count()==0)
                  page.locator('#learningPlayerAction').click();req('actual_A_real_decoded_clock',wait(lambda:media().count()==1 and (lambda v:v['id']==one and v['ready']>=2 and not v['paused'] and not v['seeking'] and 21.6<v['time']<23.99 and v['frames']>0)(obs(media().element_handle())),12));old=media().element_handle();report['APlaying']=obs(old);shot('01-actual-A-playing')
                  req('real_A_natural_end_and_committed_completion_held',wait(lambda:gate.is_set() and any(e['itemId']==one and e['type']=='ended' and e['trusted'] and e['ended'] for e in events()),8) and persisted()['A']['completed']==1 and not release.is_set());report['oldAtCommittedEnd']=obs(old)
                  # Only an actual normal same-course selection can request
                  # the next resume in this state. Do not mutate DOM/state.
                  page.locator(f'[data-learning-course="{course}"]').click();req('actual_B_note_rendered_by_normal_same_course_refresh',wait(lambda:note_row().count()==1 and any(q['path']==f'/v1/learning/items/{two}/notes' and q['status']==200 for q in net['ownedResponses']),10))
                  report['precondition']={'old':obs(old),'note':note_row().locator('.learning-note-body').inner_text(),'noteTime':note_row().locator('[data-learning-note-seek]').get_attribute('data-learning-note-seek'),'DB':persisted(),'status':note_status()};shot('02-B-note-visible-A-end-receipt-held')
                  req('actual_mismatch_accessible_before_note_click',not release.is_set() and report['precondition']['old']['connected'] and report['precondition']['old']['id']==one and report['precondition']['old']['ended'] and report['precondition']['note']==NOTE_BODY and float(report['precondition']['noteTime'])==NOTE_TIME and learning.notes(two)['notes'][0]['id']==note['id'] and not learning.notes(one)['notes'])
                  event_index=len(events());mark('actual_B_note_clicked');note_row().locator('[data-learning-note-seek]').click()
                  # An intentional safe guard must not touch A. A correct
                  # implementation may instead mount and seek the exact B.
                  wait(lambda:any(e['trusted'] and e['type']=='seeked' for e in events()[event_index:]) or note_status()['tone']=='error',4);page.wait_for_timeout(150)
                  clicked_events=events()[event_index:];after=obs(old);report['afterNoteClick']={'old':after,'current':obs(media().element_handle()) if media().count()==1 else None,'events':clicked_events,'status':note_status(),'DB':persisted()};shot('03-after-real-B-note-click')
                  wrong=[e for e in clicked_events if e['itemId']==one and e['trusted'] and e['type'] in ('seeking','seeked') and abs(e['time']-NOTE_TIME)<.3];report['wrongASeekEvents']=wrong
                  ck('B_note_never_retargets_old_A_media',not wrong and (not after['connected'] or abs(after['time']-common.DURATION)<.3))
                  safe_b=(report['afterNoteClick']['current'] is not None and report['afterNoteClick']['current']['id']==two and any(e['itemId']==two and e['trusted'] and e['type']=='seeked' and abs(e['time']-NOTE_TIME)<.3 for e in clicked_events))
                  ck('note_seek_has_truthful_refusal_or_actual_B_seek',not wrong and (note_status()['tone']=='error' or safe_b))
                  mark('controller_release_completion_response');release.set();req('actual_held_A_completion_response_settled',wait(lambda:finished.is_set() and any(q['path']==f'/v1/learning/items/{one}/progress' and q['method']=='POST' and q['status']==200 and q['timeNs']>=next(x['timeNs'] for x in timeline if x['event']=='controller_release_completion_response') for q in net['ownedResponses']),8));page.wait_for_timeout(700)
                  report['afterReleaseDB']=persisted();report['allProgressPostsAfterClick']=[p for p in net['allowedPosts'] if p['timeNs']>=next(x['timeNs'] for x in timeline if x['event']=='actual_B_note_clicked') and p['path'].endswith('/progress')];shot('04-completion-settled')
                  ck('old_completed_A_not_reopened_or_rewritten_by_B_note',report['afterReleaseDB']['A']['completed']==1 and abs(report['afterReleaseDB']['A']['progress_seconds']-common.DURATION)<.3 and not any(p['path']==f'/v1/learning/items/{one}/progress' and json.loads(p['body']).get('completed') is False and abs(float(json.loads(p['body'])['progressSeconds'])-NOTE_TIME)<.3 for p in report['allProgressPostsAfterClick']))
                  ck('B_note_identity_and_body_remain_exact',learning.notes(two)['notes'][0]['id']==note['id'] and learning.notes(two)['notes'][0]['body']==NOTE_BODY and learning.notes(two)['notes'][0]['timestampSeconds']==NOTE_TIME and not learning.notes(one)['notes'])
              except Blocked as e:report['blockedPrecondition']=str(e)
              except BaseException:report['browserException']=redact(traceback.format_exc());ck('harness_no_exception',False)
              finally:
                  release.set();report['timeline']=timeline
                  try:report['finalEvents']=events();report['preNativeNetwork']=page.evaluate('window.__r140Network()');report['finalDB']=persisted()
                  except Exception as e:report['finalReadbackError']=redact(e)
                  o=report.get('preNativeNetwork',{});probes=o.get('probes',[]);ck('strict_exact_helper_attempt_pre_native_only',len(probes)==1 and probes[0]['origin']==common.HELPER and probes[0]['path']=='/health' and 'helperHealth' in probes[0]['stack'] and not o.get('unexpected'));ck('no_external_browser_records_or_provider_post',not any(net[x] for x in ('blocked','externalResponses','externalFailures','cdpExternalRequests','cdpExternalResponses')));ck('no_page_or_csp_errors',not report['pageErrors'] and not report['cspErrors']);ck('no_fixture_gate_timeout',not errors);context.close()
            finally:browser.close()
            ck('owned_sources_exact_unchanged',ap.read_bytes()==a and bp.read_bytes()==b);ck('zero_unexpected_python_io',not guard.denied);report['pythonIsolation']=guard.report();ck('no_download_jobs',not runtime.list_jobs())
          finally:release.set();runtime.stop();server.shutdown();server.server_close();worker.join(timeout=4)
      report['sourceAfter']=common.identity(source);ck('exact_source_clean_unchanged',report['sourceAfter']==before);report['passed']=all(report['checks'].values()) and not report.get('blockedPrecondition') and not report.get('browserException')
    except BaseException:report['exception']=redact(traceback.format_exc());raise
    finally:(out/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8');print(json.dumps({'passed':report['passed'],'checks':len(report['checks']),'failed':[k for k,v in report['checks'].items() if not v]}))
    return 0 if report['passed'] else 1
if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--source',type=Path,required=True);p.add_argument('--expect-commit',required=True);p.add_argument('--expect-tree',required=True);p.add_argument('--out',type=Path,required=True);p.add_argument('--chromium',type=Path);p.add_argument('--width',type=int,default=1440);p.add_argument('--height',type=int,default=900);raise SystemExit(run(p.parse_args()))
