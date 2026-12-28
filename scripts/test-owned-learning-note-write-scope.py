"""Actual cross-course note save/delete identity audit. Two owned local
courses, real SQLite notes and exact numeric resume positions. Select B by
ordinary user click, deliver its genuine detail response, and hold only its
real authenticated resume response. While B is visibly selected and titled,
inspect and use the actual note form/actions if still accessible. Repeat in
an independent course-switch episode for delete, then verify healthy B save.
No fake API payload, forced click, state injection, or external request.
"""
from __future__ import annotations
import argparse, hashlib, importlib.util, json, os, re, sqlite3, sys, tempfile, threading, time, traceback
from pathlib import Path
from urllib.parse import urlsplit

TOKEN='owned-r142-note-write-fixture'
SUPPORT_SHA='22411261886e4ab4f724773c60b49fc1c462358da63ea0754b0fa33800fb0f31'
A_COURSE='Owned QA Course A';B_COURSE='Owned QA Course B'
A_SEED='Owned A original note Ω';B_SEED='Owned B original note 字幕'
PENDING='Owned B draft while B resume delayed Ω';HEALTHY='Owned B healthy after response 真实'
A_TIME=6.5;B_TIME=13.25
class Blocked(RuntimeError):pass

def sha(b):return hashlib.sha256(b).hexdigest()
def load(p,n):
    spec=importlib.util.spec_from_file_location(n,p);m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);return m

def run(args):
    source=args.source.resolve();sup=source/'scripts/test-local-headless-active-playback-failure.py';assert sha(sup.read_bytes())==SUPPORT_SHA;common=load(sup,'owned_r134_support');before=common.identity(source);assert before=={'commit':args.expect_commit,'tree':args.expect_tree,'clean':True}
    common.TOKEN=TOKEN;common.PLAYBACK=re.compile(r'^/v1/learning/playback/([A-Za-z0-9_-]{32,128})/([a-f0-9]{32})$');common.TICKET=re.compile(r'^/v1/learning/media/([a-f0-9]{32})/playback-ticket$')
    def redact(v):return re.sub(r'/v1/learning/playback/[A-Za-z0-9_-]{32,128}/','/v1/learning/playback/<redacted>/',str(v)).replace(TOKEN,'<fixture-token>')
    sys.path[:0]=[str(source/'scripts'),str(source/'local-engine')];support=common.own_support(source);out=args.out.resolve();out.mkdir(parents=True,exist_ok=False)
    net={k:[] for k in ('blocked','externalResponses','externalFailures','cdpExternalRequests','cdpExternalResponses','ownedResponses','allowedPosts')};report={'scope':__doc__,'sourceBefore':before,'viewport':[args.width,args.height],'checks':{},'network':net,'screenshots':[],'pageErrors':[],'cspErrors':[],'passed':False};timeline=[];lock=threading.Lock();errors=[];holds=[];active=[None]
    def mark(event,**extra):
        with lock:timeline.append({'event':event,'timeNs':time.monotonic_ns(),'thread':threading.get_ident(),**extra})
    def ck(n,b):assert n not in report['checks'],n;report['checks'][n]=bool(b);print('PASS' if b else 'FAIL',n,flush=True);return bool(b)
    def req(n,b):
        if not ck(n,b):raise Blocked(n)
    try:
      with tempfile.TemporaryDirectory(prefix='owned-r142-note-write-') as d:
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
          learning=HeadlessLearningApi(dl,context=lc)
          course_a=learning.create_course({'name':A_COURSE})['course']['id'];course_b=learning.create_course({'name':B_COURSE})['course']['id']
          one=learning.add_item(course_a,{'mediaId':mid})['item']['id'];two=learning.add_item(course_b,{'mediaId':bid})['item']['id']
          learning.set_progress(one,{'progressSeconds':A_TIME,'completed':False});learning.set_progress(two,{'progressSeconds':B_TIME,'completed':False})
          note_a=learning.create_note(one,{'timestampSeconds':2.5,'body':A_SEED})['note'];note_b=learning.create_note(two,{'timestampSeconds':4.25,'body':B_SEED})['note']
          report['ids']={'A':course_a,'B':course_b,'AItem':one,'BItem':two,'AMedia':mid,'BMedia':bid,'ANote':note_a['id'],'BNote':note_b['id']}
          db=course_database_path(lc).resolve();assert db.is_relative_to(root)
          def persisted():
              with sqlite3.connect(db.as_uri()+'?mode=ro',uri=True,timeout=5) as c:
                  c.row_factory=sqlite3.Row;rows=[dict(x) for x in c.execute('SELECT id,course_item_id,timestamp_seconds,body FROM course_notes WHERE course_item_id IN (?,?) ORDER BY id',(one,two))]
                  items=[dict(x) for x in c.execute('SELECT id,course_id,media_id,progress_seconds,completed FROM course_items WHERE id IN (?,?) ORDER BY id',(one,two))]
                  assert {x['id']:(x['course_id'],x['media_id']) for x in items}=={one:(course_a,mid),two:(course_b,bid)}
                  return {'A':[r for r in rows if r['course_item_id']==one],'B':[r for r in rows if r['course_item_id']==two],'items':items}
          def contains(record,item,body):return next((x for x in record[item] if x['body']==body),None)
          def exact_seed(record,item,note):return any(r['id']==note['id'] and r['timestamp_seconds']==note['timestampSeconds'] and r['body']==note['body'] for r in record[item])
          report['initialDB']=persisted();assert exact_seed(report['initialDB'],'A',note_a) and exact_seed(report['initialDB'],'B',note_b)
          assert len(report['initialDB']['A'])==len(report['initialDB']['B'])==1
          posts={f'/v1/learning/items/{x}/notes' for x in (one,two)}|{f'/v1/learning/notes/{x}/delete' for x in (note_a['id'],note_b['id'])}
          resume_path=f'/v1/learning/courses/{course_b}/resume'
          class Observed(GalaxyApiRequestHandler):
              def send_response(self,code,message=None):
                  # Production handler computed the actual response and its
                  # authorization. Delay delivery only, for every B resume
                  # response belonging to this one normal course switch.
                  hold=active[0]
                  if self.command=='GET' and urlsplit(self.path).path==resume_path and code==200 and hold and not hold['release'].is_set():
                      with lock:hold['entered']+=1
                      mark('real_B_resume_response_held',episode=hold['name'],path=resume_path,status=code);hold['gate'].set()
                      if not hold['release'].wait(30):errors.append('resume response gate timed out');raise TimeoutError('owned gate timeout')
                      mark('real_B_resume_response_released',episode=hold['name']);
                      with lock:hold['departed']+=1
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
              def loc(sel):return page.locator(sel)
              def row(body):return loc('#learningNotesList .learning-note-row').filter(has_text=body)
              def note_status():return {'text':loc('#learningNotesStatus').inner_text(),'tone':loc('#learningNotesStatus').get_attribute('data-tone') or ''}
              def sample():
                  return page.evaluate("""()=>{const get=s=>document.querySelector(s),vis=n=>!!n&&!!(n.offsetWidth||n.offsetHeight||n.getClientRects().length);const b=get('#learningNoteSave'),t=get('#learningNoteBody'),st=get('#learningNotesStatus');return {selected:get('[data-learning-course].is-selected')?.dataset.learningCourse||null,title:get('#learningDetailTitle')?.innerText||'',status:st?.innerText||'',tone:st?.dataset.tone||'',count:get('#learningNotesCount')?.innerText||'',save:{visible:vis(b),disabled:b?.disabled??null},textarea:{visible:vis(t),disabled:t?.disabled??null,value:t?.value??null},rows:[...document.querySelectorAll('#learningNotesList .learning-note-row')].map(r=>({body:r.querySelector('.learning-note-body')?.innerText,owner:r.querySelector('[data-learning-note-seek]')?.dataset.learningNoteItemId||null,deleteId:r.querySelector('[data-learning-note-delete]')?.dataset.learningNoteDelete||null,visible:vis(r),deleteDisabled:r.querySelector('[data-learning-note-delete]')?.disabled??null}))}}""")
              def shot(n):
                  loc('#learningNotesPanel').scroll_into_view_if_needed();p=out/(n+'.png');page.screenshot(path=str(p),timeout=12000);report['screenshots'].append(p.name)
              def select_ready(course,item,body):
                  loc(f'[data-learning-course="{course}"]').click()
                  return wait(lambda:loc(f'[data-learning-course="{course}"].is-selected').count()==1 and loc('#learningDetailTitle').inner_text()==(A_COURSE if course==course_a else B_COURSE) and row(body).count()==1 and row(body).locator('[data-learning-note-seek]').get_attribute('data-learning-note-item-id')==item and note_status()['text']=='时间点笔记已更新。' and loc('#learningNoteSave').is_enabled(),12)
              def arm(name):
                  hold={'name':name,'gate':threading.Event(),'release':threading.Event(),'entered':0,'departed':0};holds.append(hold);active[0]=hold;mark('controller_armed',episode=name);return hold
              def begin_B(hold):
                  loc(f'[data-learning-course="{course_b}"]').click()
                  return wait(lambda:hold['gate'].is_set() and loc(f'[data-learning-course="{course_b}"].is-selected').count()==1 and loc('#learningDetailTitle').inner_text()==B_COURSE and any(q['path']==f'/v1/learning/courses/{course_b}' and q['status']==200 for q in net['ownedResponses']),12) and not hold['release'].is_set()
              def finish_B(hold):
                  mark('controller_release',episode=hold['name']);hold['release'].set();active[0]=None
                  return wait(lambda:hold['departed']==hold['entered'] and row(B_SEED).count()==1 and row(B_SEED).locator('[data-learning-note-seek]').get_attribute('data-learning-note-item-id')==two and note_status()['text']=='时间点笔记已更新。' and loc('#learningNoteSave').is_enabled(),12)
              try:
                  r=page.goto(origin+'/dashboard/',wait_until='domcontentloaded',timeout=20000);req('unchanged_actual_csp',r.headers.get('content-security-policy','')==common.CSP)
                  page.wait_for_function("document.querySelector('#previewHelperState')?.dataset.state==='offline'&&document.querySelector('#metricEngine')?.textContent==='在线'",timeout=13000)
                  loc('[data-learning-view]').click();req('actual_both_course_rows',wait(lambda:loc(f'[data-learning-course="{course_a}"]').count()==1 and loc(f'[data-learning-course="{course_b}"]').count()==1));req('actual_A_notes_ready_before_save_episode',select_ready(course_a,one,A_SEED));shot('01-A-notes-ready')
                  hold=arm('save');req('actual_B_title_and_selection_with_real_resume_held_save',begin_B(hold));report['saveBefore']={'dom':sample(),'DB':persisted()};shot('02-B-selected-resume-held-save')
                  pidx=len(net['allowedPosts']);save_attempt=False;form=loc('#learningNoteBody');save=loc('#learningNoteSave')
                  if form.is_visible() and form.is_enabled() and form.is_editable() and save.is_visible() and save.is_enabled():
                      form.fill(PENDING)
                      if save.is_visible() and save.is_enabled():
                          save.click();save_attempt=True;mark('actual_save_clicked',episode='save')
                  if save_attempt:
                      wait(lambda:contains(persisted(),'A',PENDING) is not None or contains(persisted(),'B',PENDING) is not None or note_status()['tone']=='error',5)
                      # Observe genuine response/settlement, without releasing B.
                      wait(lambda:note_status()['tone']=='error' or any(q['method']=='POST' and q['status']==201 and q['path'] in posts for q in net['ownedResponses']),5)
                  report['saveAfter']={'attempted':save_attempt,'dom':sample(),'DB':persisted(),'posts':net['allowedPosts'][pidx:]};shot('03-save-action-result-B-still-pending')
                  wrong_save=contains(report['saveAfter']['DB'],'A',PENDING);right_save=contains(report['saveAfter']['DB'],'B',PENDING)
                  ck('pending_B_save_never_writes_A_DB_or_A_route',wrong_save is None and not any(q['path']==f'/v1/learning/items/{one}/notes' for q in report['saveAfter']['posts']))
                  ck('pending_save_safely_disabled_or_truthfully_refused_or_correct_B',not save_attempt or (wrong_save is None and (report['saveAfter']['dom']['tone']=='error' or (right_save is not None and right_save['timestamp_seconds']==B_TIME))))
                  req('actual_B_resume_released_and_B_notes_ready_after_save_episode',finish_B(hold));shot('04-B-notes-ready-after-save-episode')
                  req('actual_A_notes_ready_before_independent_delete_episode',select_ready(course_a,one,A_SEED));hold=arm('delete');req('actual_B_title_and_selection_with_real_resume_held_delete',begin_B(hold));report['deleteBefore']={'dom':sample(),'DB':persisted()};shot('05-B-selected-resume-held-delete')
                  pidx=len(net['allowedPosts']);delete_attempt=False;delete=row(A_SEED).locator('[data-learning-note-delete]')
                  req('stale_A_delete_button_absent_or_exact_owned_identity',delete.count()==0 or (delete.count()==1 and delete.get_attribute('data-learning-note-delete')==note_a['id']))
                  if delete.count()==1 and delete.is_visible() and delete.is_enabled():
                      delete.click();delete_attempt=True;mark('actual_delete_clicked',episode='delete')
                      wait(lambda:not exact_seed(persisted(),'A',note_a) or note_status()['tone']=='error',5)
                      wait(lambda:note_status()['tone']=='error' or any(q['method']=='POST' and q['status']==200 and q['path']==f'/v1/learning/notes/{note_a["id"]}/delete' for q in net['ownedResponses']),5)
                  report['deleteAfter']={'attempted':delete_attempt,'dom':sample(),'DB':persisted(),'posts':net['allowedPosts'][pidx:]};shot('06-delete-action-result-B-still-pending')
                  ck('pending_B_page_never_deletes_A_note_or_dispatches_A_delete',exact_seed(report['deleteAfter']['DB'],'A',note_a) and not any(q['path']==f'/v1/learning/notes/{note_a["id"]}/delete' for q in report['deleteAfter']['posts']))
                  ck('pending_stale_delete_unavailable_or_truthfully_refused',not delete_attempt or (report['deleteAfter']['dom']['tone']=='error' and exact_seed(report['deleteAfter']['DB'],'A',note_a)))
                  req('actual_B_resume_released_and_B_notes_ready_after_delete_episode',finish_B(hold));shot('07-B-notes-ready-after-delete-episode')
                  pidx=len(net['allowedPosts']);loc('#learningNoteBody').fill(HEALTHY);loc('#learningNoteSave').click();req('actual_healthy_B_note_saved',wait(lambda:row(HEALTHY).count()==1 and contains(persisted(),'B',HEALTHY) is not None,12));report['healthy']={'dom':sample(),'DB':persisted(),'posts':net['allowedPosts'][pidx:]};shot('08-healthy-B-save')
                  healthy=contains(report['healthy']['DB'],'B',HEALTHY);ck('healthy_B_save_exact_13_25_and_B_only_POST',healthy['timestamp_seconds']==B_TIME and healthy['course_item_id']==two and not contains(report['healthy']['DB'],'A',HEALTHY) and [q['path'] for q in report['healthy']['posts']]==[f'/v1/learning/items/{two}/notes'] and json.loads(report['healthy']['posts'][0]['body'])=={'timestampSeconds':B_TIME,'body':HEALTHY})
                  ck('B_seed_note_original_identity_text_and_time_preserved',exact_seed(report['healthy']['DB'],'B',note_b));ck('A_note_collection_original_unchanged',report['healthy']['DB']['A']==report['initialDB']['A']);ck('both_course_progress_unchanged_no_playback',report['healthy']['DB']['items']==report['initialDB']['items'])
              except Blocked as e:report['blockedPrecondition']=str(e)
              except BaseException:report['browserException']=redact(traceback.format_exc());ck('harness_no_exception',False)
              finally:
                  for hold in holds:hold['release'].set()
                  active[0]=None;report['timeline']=timeline;report['holds']=[{'name':h['name'],'entered':h['entered'],'departed':h['departed']} for h in holds]
                  try:report['preNativeNetwork']=page.evaluate('window.__r140Network()');report['finalDB']=persisted()
                  except Exception as e:report['finalReadbackError']=redact(e)
                  o=report.get('preNativeNetwork',{});probes=o.get('probes',[]);ck('strict_exact_helper_attempt_pre_native_only',len(probes)==1 and probes[0]['origin']==common.HELPER and probes[0]['path']=='/health' and 'helperHealth' in probes[0]['stack'] and not o.get('unexpected'));ck('no_external_browser_records_or_provider_post',not any(net[x] for x in ('blocked','externalResponses','externalFailures','cdpExternalRequests','cdpExternalResponses')));ck('no_page_or_csp_errors',not report['pageErrors'] and not report['cspErrors']);ck('no_fixture_gate_timeout',not errors);context.close()
            finally:browser.close()
            ck('owned_sources_exact_unchanged',ap.read_bytes()==a and bp.read_bytes()==b);ck('zero_unexpected_python_io',not guard.denied);report['pythonIsolation']=guard.report();ck('no_download_jobs',not runtime.list_jobs())
          finally:
              for hold in holds:hold['release'].set()
              runtime.stop();server.shutdown();server.server_close();worker.join(timeout=4)
      report['sourceAfter']=common.identity(source);ck('exact_source_clean_unchanged',report['sourceAfter']==before);report['passed']=all(report['checks'].values()) and not report.get('blockedPrecondition') and not report.get('browserException')
    except BaseException:report['exception']=redact(traceback.format_exc());raise
    finally:(out/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8');print(json.dumps({'passed':report['passed'],'checks':len(report['checks']),'failed':[k for k,v in report['checks'].items() if not v]}))
    return 0 if report['passed'] else 1
if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--source',type=Path,required=True);p.add_argument('--expect-commit',required=True);p.add_argument('--expect-tree',required=True);p.add_argument('--out',type=Path,required=True);p.add_argument('--chromium',type=Path);p.add_argument('--width',type=int,default=1440);p.add_argument('--height',type=int,default=900);raise SystemExit(run(p.parse_args()))
