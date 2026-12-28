"""Actual healthy course playback: pause, confirmed short forward/backward seek,
resume, genuine EOF, completion receipt and next-item isolation. Owned silent
H.264 only; real browser native controls, server and read-only SQLite query.
No generated MediaEvent, clock mutation, mocked API or external media.
"""
from __future__ import annotations
import argparse,hashlib,importlib.util,json,os,re,sqlite3,sys,tempfile,threading,time,traceback
from pathlib import Path
from urllib.parse import urlsplit

TOKEN='owned-r136-healthy-learning'
SUPPORT_SHA='22411261886e4ab4f724773c60b49fc1c462358da63ea0754b0fa33800fb0f31'
EVENTS="""(()=>{const events=[],ids=new WeakMap();let seq=0;Object.defineProperty(window,'__r136Events',{value:()=>events.slice(),writable:false,configurable:false});
for(const type of ['loadedmetadata','loadeddata','canplay','play','playing','pause','timeupdate','waiting','stalled','seeking','seeked','error','ended','emptied','abort'])document.addEventListener(type,e=>{const v=e.target;if(!(v instanceof HTMLMediaElement)||!v.matches('#musicAudio,#learningPlayerStage video,#learningPlayerStage audio'))return;if(!ids.has(v))ids.set(v,++seq);events.push({node:ids.get(v),type:e.type,trusted:e.isTrusted,time:v.currentTime,at:performance.now(),duration:Number.isFinite(v.duration)?v.duration:null,paused:v.paused,ended:v.ended,seeking:v.seeking,ready:v.readyState,error:v.error?.code||null,frames:v.getVideoPlaybackQuality?.().totalVideoFrames??null,audioDecodedBytes:v.webkitAudioDecodedByteCount??null,buffered:Array.from({length:v.buffered.length},(_,i)=>[v.buffered.start(i),v.buffered.end(i)])});},true);})();"""

PLAYBACK=re.compile(r'^/v1/learning/playback/([A-Za-z0-9_-]{32,128})/([a-f0-9]{16,64})$')
TICKET=re.compile(r'^/v1/learning/media/([a-f0-9]{16,64})/playback-ticket$')
PROGRESS=re.compile(r'^/v1/learning/items/([a-f0-9]{32})/progress$')
def sha(x):return hashlib.sha256(x).hexdigest()
def key(x):return sha(x.encode())[:16]
def load(p,scope,expected):
    assert sha(p.read_bytes())==expected
    spec=importlib.util.spec_from_file_location(scope,p);m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);return m

def redact(x):return re.sub(r'/v1/learning/playback/[A-Za-z0-9_-]{32,128}/','/v1/learning/playback/<redacted>/',str(x)).replace(TOKEN,'<fixture-token>')
class Blocked(RuntimeError):pass

def run(args):
    source=args.source.resolve();common=load(source/'scripts/test-local-headless-active-playback-failure.py','r134_support',SUPPORT_SHA)
    before=common.identity(source);assert before=={'commit':args.expect_commit,'tree':args.expect_tree,'clean':True}
    support=common.own_support(source);sys.path[:0]=[str(source/'scripts'),str(source/'local-engine')];out=args.out.resolve();out.mkdir(parents=True,exist_ok=False)
    report={'scope':__doc__,'sourceBefore':before,'viewport':[args.width,args.height],'checks':{},'screenshots':[],'network':{k:[] for k in ('blocked','allowedPosts','ownedResponses','externalResponses','externalFailures','cdpExternalRequests','cdpExternalResponses','streamFailures')},'pageErrors':[],'cspErrors':[],'scenes':{},'passed':False};net=report['network']
    def ck(n,v):assert n not in report['checks'],n;report['checks'][n]=bool(v);print('PASS' if v else 'FAIL',n,flush=True);return bool(v)
    def req(n,v):
        if not ck(n,v):raise Blocked(n)
    try:
      with tempfile.TemporaryDirectory(prefix='owned-r136-healthy-learning-') as d:
        root=Path(d);from native_test_runtime import isolated_runtime
        os.environ.update(isolated_runtime(root/'runtime'))
        for k,n in (('HOME','home'),('XDG_CONFIG_HOME','config'),('XDG_CACHE_HOME','cache'),('XDG_DATA_HOME','home-data'),('XDG_STATE_HOME','home-state'),('XDG_RUNTIME_DIR','xdg-runtime')):
            p=root/n;p.mkdir(mode=0o700);os.environ[k]=str(p)
        os.environ.update({k:'http://127.0.0.1:9' for k in ('HTTP_PROXY','HTTPS_PROXY','ALL_PROXY','http_proxy','https_proxy','all_proxy')});os.environ.update(NO_PROXY='127.0.0.1,localhost',no_proxy='127.0.0.1,localhost')
        dl,st,pr,data=(root/x for x in ('downloads','state','program','data'))
        for p in (dl,st,pr,data):p.mkdir()
        a,b,fixtures=common.make_files(root);report['fixtures']=fixtures
        first=dl/'Owned red first lesson.mp4';second=dl/'Owned blue second lesson.mp4';first.write_bytes(a);second.write_bytes(b)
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
          assert sync_media_library(mctx,[{'state':'completed','filePath':str(p),'fileName':p.name,'label':p.stem,'durationSeconds':common.DURATION} for p in (first,second)])==2
          ids={x['fileName']:x['id'] for x in list_media_items(mctx)};mid,other=ids[first.name],ids[second.name]
          learning=HeadlessLearningApi(dl,context=lc);course=learning.create_course({'name':'Owned healthy two lesson course'})['course']['id'];one=learning.add_item(course,{'mediaId':mid})['item']['id'];two=learning.add_item(course,{'mediaId':other})['item']['id'];learning.set_progress(one,{'progressSeconds':.5,'completed':False})
          db=course_database_path(lc).resolve();assert db.is_relative_to(root)
          report['ids']={'course':course,'firstItem':one,'secondItem':two,'firstMedia':mid,'secondMedia':other}
          def persisted():
              # Read own SQLite directly in mode=ro, not cached UI or a mock.
              with sqlite3.connect(db.as_uri()+'?mode=ro',uri=True,timeout=5) as c:
                  c.row_factory=sqlite3.Row;rows=[dict(r) for r in c.execute('SELECT id, media_id, position, progress_seconds, completed FROM course_items WHERE course_id=? ORDER BY position',(course,))]
              assert len(rows)==2 and [r['id'] for r in rows]==[one,two] and [r['media_id'] for r in rows]==[mid,other]
              return {'first':rows[0],'second':rows[1]}
          initial=persisted();report['initialDB']=initial;assert initial['first']['progress_seconds']==.5 and initial['second']['progress_seconds']==0 and not initial['first']['completed'] and not initial['second']['completed']
          allowed_posts={f'/v1/learning/media/{i}/playback-ticket' for i in (mid,other)}|{f'/v1/learning/items/{i}/progress' for i in (one,two)}
          runtime=HeadlessRuntime(dl,max_queue_size=2);guard.phase='server';server=GalaxyApiServer(('127.0.0.1',0),runtime,TOKEN,'127.0.0.1',HeadlessMediaApi(dl,context=mctx),learning_api=learning);guard.port=server.server_port;guard.phase='runtime';origin=f'http://127.0.0.1:{server.server_port}'
          # Record actual successful/failed requests from the production handler.
          server_trace=[];lock=threading.Lock()
          class Observed(GalaxyApiRequestHandler):
            def send_response(self,code,message=None):
              u=urlsplit(self.path);m=PLAYBACK.fullmatch(u.path);t=TICKET.fullmatch(u.path);p=PROGRESS.fullmatch(u.path)
              if m or t or p:
                with lock:server_trace.append({'kind':'stream' if m else 'ticket' if t else 'progress','id':m[2] if m else t[1] if t else p[1],'key':key(m[1]) if m else None,'method':self.command,'range':self.headers.get('Range'),'status':code,'timeNs':time.monotonic_ns()})
              return super().send_response(code,message)
          server.RequestHandlerClass=Observed;worker=threading.Thread(target=server.serve_forever,daemon=True);worker.start()
          launch={'headless':True,'chromium_sandbox':True,'args':['--disable-background-networking','--disable-sync','--disable-component-update','--disable-domain-reliability','--no-first-run','--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE 127.0.0.1','--proxy-server=http://127.0.0.1:9','--proxy-bypass-list=<-loopback>;'+urlsplit(origin).netloc]}
          if args.chromium:launch['executable_path']=str(args.chromium.resolve())
          try:
            browser=pw.chromium.launch(**launch)
            try:
              context=browser.new_context(viewport={'width':args.width,'height':args.height},device_scale_factor=1,color_scheme='light',reduced_motion='reduce',service_workers='block');page=context.new_page();page.set_default_timeout(9000)
              def external(url):u=urlsplit(url);return u.scheme!='data' and f'{u.scheme}://{u.netloc}'!=origin
              def guard_route(rr):
                q=rr.request;u=urlsplit(q.url)
                if not external(q.url) and (q.method in ('GET','HEAD') or q.method=='POST' and u.path in allowed_posts):
                    if q.method=='POST':net['allowedPosts'].append({'path':u.path,'body':json.loads(q.post_data or '{}'),'timeNs':time.monotonic_ns()})
                    rr.continue_()
                else:net['blocked'].append({'method':q.method,'origin':u.netloc,'path':redact(u.path)});rr.abort()
              context.route('**/*',guard_route);context.add_init_script(f"sessionStorage.setItem('galaxy.headless.token',{json.dumps(TOKEN)})")
              context.add_init_script("""(()=>{const owned=OWNED,helper=HELPER,original=window.fetch.bind(window),probes=[],unexpected=[],ownedProgress=[];Object.defineProperty(window,'__r136HealthyNetwork',{value:()=>({probes:probes.slice(),unexpected:unexpected.slice(),ownedProgress:ownedProgress.slice()}),configurable:false,writable:false});window.fetch=function(input,init){const req=input instanceof Request?input:null;const u=new URL(req?req.url:String(input),location.href);if(u.origin===owned||u.protocol==='data:'){if(u.origin===owned&&u.pathname.startsWith('/v1/learning/items/')&&u.pathname.endsWith('/progress')&&String(init?.method||req?.method||'GET').toUpperCase()==='POST'){try{const body=JSON.parse(init?.body||'{}');ownedProgress.push({path:u.pathname,at:performance.now(),progressSeconds:body.progressSeconds,completed:body.completed})}catch{unexpected.push('invalid owned progress body')}}return original(input,init)}const method=String(init?.method??req?.method??'GET').toUpperCase(),h=new Headers(init?.headers??req?.headers??{});const d={origin:u.origin,path:u.pathname,query:!!u.search,hash:!!u.hash,method,headerNames:[...h.keys()],preview:h.get('x-galaxy-preview'),cache:init?.cache??req?.cache??null,frame:location.pathname};if(u.origin===helper&&u.pathname==='/health'&&!u.search&&!u.hash&&method==='GET'&&h.get('x-galaxy-preview')==='1'&&d.headerNames.length===1&&d.cache==='no-store'&&init?.body==null){probes.push({...d,stack:String(new Error().stack||'')});return Promise.reject(new TypeError('Fixture local preview helper intentionally offline'))}unexpected.push(d);return Promise.reject(new TypeError('Fixture rejected non-owned fetch'));};})();""".replace('OWNED',json.dumps(origin)).replace('HELPER',json.dumps(common.HELPER)))
              context.add_init_script(EVENTS);cdp=context.new_cdp_session(page);cdp.send('Network.enable');cdp.send('Network.setBlockedURLs',{'urls':[common.HELPER+'/*']})
              def response(r):
                u=urlsplit(r.url);m=PLAYBACK.fullmatch(u.path);t=TICKET.fullmatch(u.path);p=PROGRESS.fullmatch(u.path)
                if external(r.url):net['externalResponses'].append({'origin':u.netloc,'status':r.status})
                elif m or t or p:net['ownedResponses'].append({'kind':'stream' if m else 'ticket' if t else 'progress','id':m[2] if m else t[1] if t else p[1],'key':key(m[1]) if m else None,'status':r.status,'range':r.request.headers.get('range'),'timeNs':time.monotonic_ns()})
              def failed(q):
                u=urlsplit(q.url);m=PLAYBACK.fullmatch(u.path)
                if external(q.url):net['externalFailures'].append({'origin':u.netloc,'failure':q.failure})
                elif m:net['streamFailures'].append({'key':key(m[1]),'range':q.headers.get('range'),'failure':q.failure})
              page.on('response',response);page.on('requestfailed',failed);page.on('pageerror',lambda e:report['pageErrors'].append(redact(e)));page.on('console',lambda m:report['cspErrors'].append(redact(m.text)) if m.type=='error' and 'Content Security Policy' in m.text else None)
              cdp.on('Network.requestWillBeSent',lambda e:net['cdpExternalRequests'].append({'path':redact(urlsplit(e['request']['url']).path),'origin':urlsplit(e['request']['url']).netloc}) if external(e['request']['url']) else None)
              cdp.on('Network.responseReceived',lambda e:net['cdpExternalResponses'].append({'origin':urlsplit(e['response']['url']).netloc,'status':e['response']['status']}) if external(e['response']['url']) else None)
              def media():return page.locator('#learningPlayerStage video')
              def action():return page.locator('#learningPlayerAction')
              def status():loc=page.locator('#learningPlayerStatus');return {'text':loc.inner_text(),'tone':loc.get_attribute('data-tone') or ''}
              def trace():return page.evaluate('window.__r136Events()')
              def wait(p,seconds=12):
                till=time.monotonic()+seconds
                while time.monotonic()<till:
                    if p():return True
                    page.wait_for_timeout(80)
                return False
              def obs(el):
                o=el.evaluate("""e=>({connected:e.isConnected,paused:e.paused,ended:e.ended,seeking:e.seeking,time:e.currentTime,duration:Number.isFinite(e.duration)?e.duration:null,ready:e.readyState,error:e.error?.code||null,frames:e.getVideoPlaybackQuality().totalVideoFrames,src:e.getAttribute('src'),buffered:Array.from({length:e.buffered.length},(_,i)=>[e.buffered.start(i),e.buffered.end(i)])})""");m=PLAYBACK.fullmatch(urlsplit(o.pop('src') or '').path);o['ticketKey']=key(m[1]) if m else None;o['mediaId']=m[2] if m else None;return o
              def pixel(el):return el.evaluate("""e=>{if(e.readyState<2||!e.videoWidth)return null;const c=document.createElement('canvas');c.width=e.videoWidth;c.height=e.videoHeight;const g=c.getContext('2d');g.drawImage(e,0,0);return Array.from(g.getImageData(20,20,1,1).data).slice(0,3)}""")
              def clock(el,b,c):
                x=obs(el);p=pixel(el);color=p and (p[0]>=145 and p[2]<90 if c=='red' else p[2]>=145 and p[0]<90);return x['connected'] and not x['paused'] and not x['seeking'] and x['ready']>=2 and x['time']>b['time']+.35 and x['frames']>b['frames'] and color
              def report_scene(name,el=None,**more):
                report['scenes'][name]={'media':obs(el) if el else None,'status':status(),'db':persisted(),'events':trace(),**more};p=f'{name}.png';page.screenshot(path=str(out/p),timeout=12000);report['screenshots'].append(p)
              def native(kind,fraction=None):
                # Read Chromium's actual UA-shadow geometry, then pointer click.
                # No direct media methods/DOM seek assignment.
                media().scroll_into_view_if_needed();media().hover();node=cdp.send('DOM.getDocument',{'depth':1,'pierce':True})['root']['nodeId'];nid=cdp.send('DOM.querySelector',{'nodeId':node,'selector':'#learningPlayerStage video'})['nodeId'];desc=cdp.send('DOM.describeNode',{'nodeId':nid,'depth':10,'pierce':True})['node'];stack=[desc];target='-webkit-media-controls-'+('play-button' if kind=='play' else 'timeline');found=None
                while stack:
                  n=stack.pop();attrs=n.get('attributes',[]);at=dict(zip(attrs[::2],attrs[1::2]));stack.extend(n.get('children',[]));stack.extend(n.get('shadowRoots',[]))
                  if at.get('pseudo')==target:found=n;break
                if found:
                  try:
                    q=cdp.send('DOM.getBoxModel',{'backendNodeId':found['backendNodeId']})['model']['content'];xmin,xmax=min(q[::2]),max(q[::2]);ymin,ymax=min(q[1::2]),max(q[1::2]);x=xmin+(xmax-xmin)*(fraction if kind=='seek' else .5);y=(ymin+ymax)/2
                    if xmax>xmin and ymax>ymin:
                      page.mouse.click(x,y);return {'control':'actual UA '+target,'x':x,'y':y,'fraction':fraction}
                  except Exception as e:report.setdefault('nativeGeometryDiagnostics',[]).append(redact(e))
                box=media().bounding_box();assert box and box['width']>100
                pos={'x':24,'y':int(box['height']-48)} if kind=='play' else {'x':int(box['width']*fraction),'y':int(box['height']-22)};media().click(position=pos);return {'control':'actual native fallback','local':pos,'bounds':box,'fraction':fraction}
              def matching_progress(item,seconds,completed,start=0):
                return [p for p in net['allowedPosts'] if p['timeNs']>=start and p['path']==f'/v1/learning/items/{item}/progress' and p['body'].get('completed') is completed and abs(round(float(p['body'].get('progressSeconds',-1)),3)-seconds)<=.002]
              def db_confirm(which,item,seconds,completed,start):
                x=persisted()[which];return x['completed']==int(completed) and abs(x['progress_seconds']-round(seconds,3))<=.035 and bool(matching_progress(item,x['progress_seconds'],completed,start))
              def pause(el,which,item,label):
                at=time.monotonic_ns();index=len(trace());hit=native('play');req(label+'_actual_trusted_pause',wait(lambda:obs(el)['paused'] and not obs(el)['ended'] and any(e['trusted'] and e['type']=='pause' for e in trace()[index:]),7));v=obs(el);req(label+'_actual_exact_progress_sqlite_and_POST',wait(lambda:db_confirm(which,item,v['time'],False,at),8));report_scene(label,el,pointer=hit,pauseTime=v['time']);return v
              def paused_seek(el,which,item,label,delta):
                start=obs(el);assert start['paused'];at=time.monotonic_ns();index=len(trace());requested=start['time']+delta;hit=native('seek',requested/start['duration']);req(label+'_actual_trusted_seeked_and_decodable',wait(lambda:(lambda v:v['paused'] and not v['seeking'] and v['ready']>=2 and not v['error'] and any(e['trusted'] and e['type']=='seeked' and abs(e['time']-v['time'])<.15 for e in trace()[index:]))(obs(el)),10));v=obs(el);actual_delta=v['time']-start['time'];req(label+'_actual_sub10_second_intent',abs(v['time']-requested)<1.25 and abs(actual_delta)>1 and abs(actual_delta)<10 and actual_delta*delta>0);ck(label+'_sqlite_equals_actual_seek_even_below_throttle',wait(lambda:db_confirm(which,item,v['time'],False,at),6));report_scene(label,el,pointer=hit,actualDelta=actual_delta,requestedSeconds=requested,seekedEvents=trace()[index:]);return v
              def ticket_posts(i):return [p for p in net['allowedPosts'] if p['path']==f'/v1/learning/media/{i}/playback-ticket']
              try:
                response0=page.goto(origin+'/dashboard/',wait_until='domcontentloaded',timeout=20000);req('unchanged_actual_CSP',response0.headers.get('content-security-policy','')==common.CSP);page.wait_for_function("document.querySelector('#previewHelperState')?.dataset.state==='offline'&&document.querySelector('#metricEngine')?.textContent==='在线'",timeout=13000)
                page.locator('[data-learning-view]').click();req('actual_course_and_resume_button',wait(lambda:page.locator(f'[data-learning-course="{course}"].is-selected').count()==1 and action().count()==1 and action().is_enabled() and 'Owned red first lesson' in status()['text']))
                action().click();req('real_first_metadata',wait(lambda:media().count()==1 and media().evaluate('e=>e.readyState>=1'),18));red=media().element_handle();meta=obs(red);req('real_first_ticket_and_duration',meta['mediaId']==mid and abs(meta['duration']-common.DURATION)<.1 and len(ticket_posts(mid))==1 and not ticket_posts(other));req('actual_restored_clock_and_red_frames',wait(lambda:clock(red,meta,'red'),18));req('actual_resume_at_seeded_position',obs(red)['time']>=.5 and obs(red)['time']<4 and any(e['type']=='seeked' and e['trusted'] and abs(e['time']-.5)<.2 for e in trace()));report_scene('first-playing-red',red,paintPixel=pixel(red))
                paused=pause(red,'first',one,'first-paused');req('first_position_not_completed_second_unchanged',persisted()['second']==initial['second'] and not persisted()['first']['completed'])
                forward=paused_seek(red,'first',one,'paused-short-forward',4.5)
                backward=paused_seek(red,'first',one,'paused-short-backward',-2.5)
                ck('healthy_seek_keeps_same_first_ticket_and_second_untouched',obs(red)['mediaId']==mid and obs(red)['ticketKey']==meta['ticketKey'] and len(ticket_posts(mid))==1 and not ticket_posts(other) and persisted()['second']==initial['second'] and not persisted()['first']['completed'])
                resume_hit=native('play');req('actual_resume_after_paused_seek_clock_advances',wait(lambda:clock(red,backward,'red') and status()['tone']=='success',12));report_scene('first-resumed-red',red,pointer=resume_hit,paintPixel=pixel(red))
                # Pointer seeks to near (not exactly at) the end; the native
                # clock must subsequently produce a real trusted ended event.
                eof_start=len(trace());eof_ns=time.monotonic_ns();eof_hit=native('seek',(common.DURATION-2.0)/common.DURATION);req('real_near_end_seek_not_synthetic_completion',wait(lambda:any(e['type']=='seeked' and e['trusted'] and not e['ended'] and common.DURATION-3.7<e['time']<common.DURATION-.2 for e in trace()[eof_start:]),8));report_scene('first-near-end',red,pointer=eof_hit)
                req('real_trusted_ended_at_full_duration',wait(lambda:any(e['type']=='ended' and e['trusted'] and e['ended'] and not e['error'] and abs(e['time']-common.DURATION)<.15 for e in trace()[eof_start:]),12));ended=[e for e in trace()[eof_start:] if e['type']=='ended' and e['trusted']][-1]
                req('completion_sqlite_matches_actual_ended_and_exact_item',wait(lambda:db_confirm('first',one,ended['time'],True,eof_ns),8));first_done=persisted()['first'];completed_fetch=[f for f in page.evaluate('window.__r136HealthyNetwork().ownedProgress') if f['path']==f'/v1/learning/items/{one}/progress' and f['completed'] is True];report['completionFetch']=completed_fetch;ck('one_completed_POST_only_after_actual_ended',len(completed_fetch)==1 and completed_fetch[0]['at']>=ended['at'] and len([p for p in net['allowedPosts'] if p['path']==f'/v1/learning/items/{one}/progress' and p['body'].get('completed') is True])==1);req('completed_first_released_next_visible_no_auto_ticket',wait(lambda:media().count()==0 and action().is_enabled() and 'Owned blue second lesson' in status()['text'],10));ck('no_second_progress_or_ticket_until_explicit_start',persisted()['second']==initial['second'] and not ticket_posts(other) and not [p for p in net['allowedPosts'] if p['path']==f'/v1/learning/items/{two}/progress']);ck('old_ended_element_released_no_src',not obs(red)['connected'] and not obs(red)['ticketKey']);report_scene('first-completed-next-ready',red,endedEvent=ended)
                action().click();req('actual_explicit_second_new_ticket_metadata',wait(lambda:media().count()==1 and media().evaluate('e=>e.readyState>=1'),18));blue=media().element_handle();blue_meta=obs(blue);req('second_correct_identity_and_one_new_ticket',blue_meta['mediaId']==other and blue_meta['ticketKey']!=meta['ticketKey'] and len(ticket_posts(mid))==1 and len(ticket_posts(other))==1);req('actual_second_blue_frames_and_clock',wait(lambda:clock(blue,blue_meta,'blue'),12));report_scene('second-playing-blue',blue,paintPixel=pixel(blue))
                pause(blue,'second',two,'second-paused');ck('second_pause_updates_only_second_identity',persisted()['first']==first_done and persisted()['second']['progress_seconds']>0 and not persisted()['second']['completed']);ck('no_unexpected_media_error',not [e for e in trace() if e['type']=='error' and e['trusted']]);report['finalBeforeClose']=persisted()
              except Blocked as e:report['blockedPrecondition']=str(e)
              except BaseException:report['exception']=redact(traceback.format_exc());ck('harness_completed_without_exception',False)
              finally:
                try:report['finalTrace']=trace();report['finalDB']=persisted();report['preNativeNetwork']=page.evaluate('window.__r136HealthyNetwork()')
                except Exception as e:report['finalReadbackError']=redact(e)
                probes=report.get('preNativeNetwork',{}).get('probes',[]);ck('exact_helper_attempt_pre_native_only',len(probes)==1 and probes[0]['origin']==common.HELPER and probes[0]['path']=='/health' and 'helperHealth' in probes[0]['stack'] and not report.get('preNativeNetwork',{}).get('unexpected'));ck('zero_non_owned_browser_records_no_provider_posts',not any(net[x] for x in ('blocked','externalResponses','externalFailures','cdpExternalRequests','cdpExternalResponses')));ck('no_page_or_CSP_errors',not report['pageErrors'] and not report['cspErrors']);ck('actual_progress_POSTs_successful_on_server',all(r['status']==200 for r in server_trace if r['kind']=='progress'));context.close();report['server']=list(server_trace)
            finally:browser.close()
            ck('no_unexpected_Python_IO',not guard.denied);report['pythonIsolation']=guard.report();ck('owned_fixture_bytes_unchanged',first.read_bytes()==a and second.read_bytes()==b);ck('no_real_download_jobs',not runtime.list_jobs())
          finally:runtime.stop();server.shutdown();server.server_close();worker.join(timeout=4)
      report['sourceAfter']=common.identity(source);ck('exact_source_unchanged',before==report['sourceAfter']);report['passed']=all(report['checks'].values()) and not report.get('blockedPrecondition') and not report.get('exception')
    except BaseException:report['exception']=redact(traceback.format_exc());raise
    finally:
      (out/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8');print(json.dumps({'passed':report['passed'],'checks':len(report['checks']),'failed':[k for k,v in report['checks'].items() if not v]},ensure_ascii=False),flush=True)
    return 0 if report['passed'] else 1

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--source',type=Path,required=True);p.add_argument('--expect-commit',required=True);p.add_argument('--expect-tree',required=True);p.add_argument('--out',type=Path,required=True);p.add_argument('--chromium',type=Path);p.add_argument('--width',type=int,default=1440);p.add_argument('--height',type=int,default=900);raise SystemExit(run(p.parse_args()))
