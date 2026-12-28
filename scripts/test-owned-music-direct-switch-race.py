"""Actual direct Music selection versus old-track progress race. Two owned
silent PCM WAVs, native Chromium control clicks, real production SQLite and
HTTP. Hold B's real ticket delivery while A performs a confirmed native seek;
then hold A's real authenticated seek handler before its original mutation,
and B's real player selection response AFTER its original DB commit. Release
A during that response window if B committed; otherwise release A first (safe
serialized candidate). No fake request/response, events, file or playback.
"""
from __future__ import annotations
import argparse, hashlib, importlib.util, json, os, re, sys, tempfile, threading, time, traceback
from pathlib import Path
from urllib.parse import urlsplit
from unittest.mock import patch

TOKEN='owned-r138-direct-switch-fixture'; SUPPORT_SHA='22411261886e4ab4f724773c60b49fc1c462358da63ea0754b0fa33800fb0f31'; WAV_SHA='bba60a8e7a742da9212ec9c2e3d95134a77b6928db46f32834da043c6bb68eed'
def sha(b):return hashlib.sha256(b).hexdigest()
def load(p,n):
    spec=importlib.util.spec_from_file_location(n,p);m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);return m
class Blocked(RuntimeError):pass
class Gate:
    def __init__(self):self.entered=threading.Event();self.release=threading.Event();self.done=threading.Event()


def run(args):
    source=args.source.resolve();sup=source/'scripts/test-local-headless-active-playback-failure.py';wav=source/'scripts/test-owned-music-active-fault-wav.py';assert sha(sup.read_bytes())==SUPPORT_SHA and sha(wav.read_bytes())==WAV_SHA
    common=load(sup,'r134_owned');fixture=load(wav,'r138_wav');healthy_path=(args.healthy_support or source/'scripts/test-owned-music-healthy-transport-track.py').resolve();assert sha(healthy_path.read_bytes())=='09c70f80b3d8e6996df545da08f3e4a040a9885b9a3c6eb2889a1a4e349ea610';healthy=load(healthy_path,'r138_healthy_wav');before=common.identity(source);assert before=={'commit':args.expect_commit,'tree':args.expect_tree,'clean':True}
    common.TOKEN=TOKEN;common.PLAYBACK=re.compile(r'^/v1/music/playback/([A-Za-z0-9_-]{32,128})/([a-f0-9]{16,64})$');common.TICKET=re.compile(r'^/v1/music/media/([a-f0-9]{16,64})/playback-ticket$')
    sys.path[:0]=[str(source/'scripts'),str(source/'local-engine')];support=common.own_support(source);out=args.out.resolve();out.mkdir(parents=True,exist_ok=False)
    net={k:[] for k in ('blocked','externalResponses','externalFailures','cdpExternalRequests','cdpExternalResponses','ownedResponses','allowedPosts','streamFailures')};timeline=[];lock=threading.Lock();ticket=Gate();old_seek=Gate();selection=Gate();armed=threading.Event();errors=[];report={'scope':__doc__,'sourceBefore':before,'viewport':[args.width,args.height],'checks':{},'network':net,'timeline':timeline,'screenshots':[],'pageErrors':[],'cspErrors':[],'passed':False}
    def mark(event,**extra):
        with lock:timeline.append({'event':event,'timeNs':time.monotonic_ns(),'thread':threading.get_ident(),**extra})
    def ck(n,b):assert n not in report['checks'],n;report['checks'][n]=bool(b);print('PASS' if b else 'FAIL',n,flush=True);return bool(b)
    def req(n,b):
        if not ck(n,b):raise Blocked(n)
    def hold(g,event,**extra):
        mark(event,**extra);g.entered.set()
        if not g.release.wait(35):errors.append(event+' timeout');raise TimeoutError(event)
        mark(event+'-released')
    try:
      with tempfile.TemporaryDirectory(prefix='owned-r138-direct-switch-') as d:
        root=Path(d);from native_test_runtime import isolated_runtime
        os.environ.update(isolated_runtime(root/'runtime'))
        for k,n in (('HOME','home'),('XDG_CONFIG_HOME','config'),('XDG_CACHE_HOME','cache'),('XDG_DATA_HOME','home-data'),('XDG_STATE_HOME','home-state'),('XDG_RUNTIME_DIR','xdg-runtime')):
            p=root/n;p.mkdir(mode=0o700);os.environ[k]=str(p)
        os.environ.update({k:'http://127.0.0.1:9' for k in ('HTTP_PROXY','HTTPS_PROXY','ALL_PROXY','http_proxy','https_proxy','all_proxy')});os.environ.update(NO_PROXY='127.0.0.1,localhost',no_proxy='127.0.0.1,localhost')
        dl,st,pr,data=(root/x for x in ('downloads','state','program','data'))
        for p in (dl,st,pr,data):p.mkdir()
        a,b,files,durations,_=healthy.make_audio(root);report['fixtures']=files;assert durations==(20,14);report['fixtureDurationSource']='exact frozen healthy transport silent PCM 20s/14s';ap=dl/'Owned track A.wav';bp=dl/'Owned control B.wav';ap.write_bytes(a);bp.write_bytes(b)
        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw,support.LocalOnly() as guard:
          from headless_api import GalaxyApiServer,GalaxyApiRequestHandler
          from headless_service import HeadlessRuntime
          from headless_media_api import HeadlessMediaApi,HeadlessMediaContext
          from headless_music_api import HeadlessMusicApi,HeadlessMusicContext
          from media_library import sync_media_library,list_media_items,resolve_media_item_path
          import headless_music_player_http as player_http
          import headless_web_dashboard
          assert headless_web_dashboard._DASHBOARD_ROOT.resolve()==source/'local-engine/web-dashboard'
          mctx=HeadlessMediaContext(pr,st,dl);mu=HeadlessMusicContext(pr,data,st,dl)
          assert sync_media_library(mctx,[{'state':'completed','filePath':str(p),'fileName':p.name,'label':p.stem,'durationSeconds':duration} for p,duration in zip((ap,bp),durations)])==2
          items={x['fileName']:x['id'] for x in list_media_items(mctx)};mid,bid=items[ap.name],items[bp.name];report['ids']={'A':mid,'B':bid}
          assert resolve_media_item_path(mu,mid)==ap and resolve_media_item_path(mu,bid)==bp
          music=HeadlessMusicApi(dl,context=mu);music.sync();music.update_song_state(mid,{'lastPosition':.5});music.update_song_state(bid,{'lastPosition':.25});music.enqueue({'mediaIds':[mid,bid],'replace':True})
          def persisted():return {'player':music.player()['player'],'A':{k:music.song_detail(mid)['song'][k] for k in ('mediaId','lastPosition','playCount')},'B':{k:music.song_detail(bid)['song'][k] for k in ('mediaId','lastPosition','playCount')},'queue':[x['track']['mediaId'] for x in music.queue()['queue']]}
          report['initialDB']=persisted();assert report['initialDB']['B']['lastPosition']==.25
          posts={f'/v1/music/media/{x}/playback-ticket' for x in (mid,bid)}|{f'/v1/music/songs/{x}/state' for x in (mid,bid)}|{'/v1/music/player','/v1/music/player/seek','/v1/music/queue'}
          original_seek=player_http.seek
          def observed_seek(api,position,*args,**kwargs):
              # The real handler already performed authorization and JSON
              # parsing; never replace its operation or its returned result.
              try:v=float(position)
              except (ValueError,TypeError):v=-1
              if armed.is_set() and ticket.entered.is_set() and not old_seek.entered.is_set() and 4<v<13 and persisted()['player']['currentMediaId']==mid:
                  report['heldASeekPosition']=v;hold(old_seek,'real_A_seek_before_mutation',position=v,db=persisted());report['dbImmediatelyBeforeASeek']=persisted()
                  try:return original_seek(api,position,*args,**kwargs)
                  finally:report['dbImmediatelyAfterASeek']=persisted();mark('real_A_seek_handler_completed',position=v,db=report['dbImmediatelyAfterASeek']);old_seek.done.set()
              return original_seek(api,position,*args,**kwargs)
          class Observed(GalaxyApiRequestHandler):
              def send_response(self,code,message=None):
                  p=urlsplit(self.path).path
                  if self.command=='POST' and code==200 and armed.is_set():
                      if p==f'/v1/music/media/{bid}/playback-ticket' and not ticket.entered.is_set():
                          hold(ticket,'real_B_ticket_ready_before_delivery',db=persisted());ticket.done.set()
                      elif p=='/v1/music/player' and not selection.entered.is_set() and persisted()['player']['currentMediaId']==bid:
                          report['dbBSelectionCommitted']=persisted();hold(selection,'real_B_selection_committed_before_delivery',db=report['dbBSelectionCommitted']);selection.done.set()
                  return super().send_response(code,message)
          runtime=HeadlessRuntime(dl,max_queue_size=2);guard.phase='server';server=GalaxyApiServer(('127.0.0.1',0),runtime,TOKEN,'127.0.0.1',HeadlessMediaApi(dl,context=mctx),music_api=music)
          origin=f'http://127.0.0.1:{server.server_port}';guard.port=server.server_port;guard.phase='runtime';server.RequestHandlerClass=Observed
          worker=threading.Thread(target=server.serve_forever,daemon=True);worker.start()
          launch={'headless':True,'chromium_sandbox':True,'args':['--disable-background-networking','--disable-sync','--disable-component-update','--disable-domain-reliability','--no-first-run','--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE 127.0.0.1','--proxy-server=http://127.0.0.1:9','--proxy-bypass-list=<-loopback>;'+urlsplit(origin).netloc]}
          if args.chromium:launch['executable_path']=str(args.chromium.resolve())
          try:
           with patch.object(player_http,'seek',new=observed_seek):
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
              # Exact proven offline helper interception: no helper request
              # enters the browser network stack; normal owned API unchanged.
              context.add_init_script("""(()=>{const owned=OWNED,helper=HELPER,original=window.fetch.bind(window),probes=[],unexpected=[];Object.defineProperty(window,'__r136Network',{value:()=>({probes:probes.slice(),unexpected:unexpected.slice()}),configurable:false,writable:false});window.fetch=function(input,init){const req=input instanceof Request?input:null;let u;try{u=new URL(req?req.url:String(input),location.href)}catch{unexpected.push('invalid URL');return Promise.reject(new TypeError('Fixture rejected URL'))}if(u.origin===owned||u.protocol==='data:')return original(input,init);const method=String(init?.method??req?.method??'GET').toUpperCase(),h=new Headers(init?.headers??req?.headers??{});const d={origin:u.origin,path:u.pathname,query:!!u.search,hash:!!u.hash,method,headerNames:[...h.keys()],preview:h.get('x-galaxy-preview'),cache:init?.cache??req?.cache??null,frame:location.pathname};if(u.origin===helper&&u.pathname==='/health'&&!u.search&&!u.hash&&method==='GET'&&h.get('x-galaxy-preview')==='1'&&d.headerNames.length===1&&d.cache==='no-store'&&init?.body==null){probes.push({...d,stack:String(new Error().stack||'')});return Promise.reject(new TypeError('Fixture local preview helper intentionally offline'))}unexpected.push(d);return Promise.reject(new TypeError('Fixture rejected non-owned fetch'));};})();""".replace('OWNED',json.dumps(origin)).replace('HELPER',json.dumps(common.HELPER)))
              context.add_init_script(fixture.EVENTS);cdp=context.new_cdp_session(page);cdp.send('Network.enable');cdp.send('Network.setBlockedURLs',{'urls':[common.HELPER+'/*']})
              def response(r):
                  u=urlsplit(r.url);m=common.PLAYBACK.fullmatch(u.path);t=common.TICKET.fullmatch(u.path)
                  if external(r.url):net['externalResponses'].append({'origin':u.netloc,'status':r.status})
                  elif m or t or r.request.method=='POST':net['ownedResponses'].append({'kind':'stream' if m else 'ticket' if t else 'post','path':common.public_path(r.url),'method':r.request.method,'id':m[2] if m else t[1] if t else None,'status':r.status,'timeNs':time.monotonic_ns()})
              def failed(q):
                  if external(q.url):net['externalFailures'].append({'origin':urlsplit(q.url).netloc,'failure':q.failure})
                  elif common.PLAYBACK.fullmatch(urlsplit(q.url).path):net['streamFailures'].append({'path':common.public_path(q.url),'failure':q.failure})
              page.on('response',response);page.on('requestfailed',failed);page.on('pageerror',lambda e:report['pageErrors'].append(common.redact(e)));page.on('console',lambda m:report['cspErrors'].append(common.redact(m.text)) if m.type=='error' and 'Content Security Policy' in m.text else None)
              cdp.on('Network.requestWillBeSent',lambda e:net['cdpExternalRequests'].append({'path':common.public_path(e['request']['url']),'origin':urlsplit(e['request']['url']).netloc}) if external(e['request']['url']) else None);cdp.on('Network.responseReceived',lambda e:net['cdpExternalResponses'].append({'origin':urlsplit(e['response']['url']).netloc,'status':e['response']['status']}) if external(e['response']['url']) else None)
              def wait(pred,seconds=9):
                  deadline=time.monotonic()+seconds
                  while time.monotonic()<deadline:
                      if pred():return True
                      page.wait_for_timeout(50)
                  return False
              def obs():return page.locator('#musicAudio').evaluate("""e=>({id:e.dataset.mediaId,time:e.currentTime,duration:Number.isFinite(e.duration)?e.duration:null,ready:e.readyState,paused:e.paused,seeking:e.seeking,error:e.error?.code||null,decoded:e.webkitAudioDecodedByteCount??null,buffered:Array.from({length:e.buffered.length},(_,i)=>[e.buffered.start(i),e.buffered.end(i)])})""")
              def events():return page.evaluate('window.__r136Events()')
              def song(id):return page.locator(f'[data-music-play="{id}"]')
              def shot(n):p=out/(n+'.png');page.screenshot(path=str(p),timeout=12000);report['screenshots'].append(p.name)
              def native_seek(fraction=.42):
                  audio=page.locator('#musicAudio');audio.scroll_into_view_if_needed();audio.hover()
                  dom=cdp.send('DOM.getDocument',{'depth':1,'pierce':True})['root']['nodeId'];nid=cdp.send('DOM.querySelector',{'nodeId':dom,'selector':'#musicAudio'})['nodeId'];desc=cdp.send('DOM.describeNode',{'nodeId':nid,'depth':10,'pierce':True})['node'];stack=[desc];candidate=None
                  while stack:
                      n=stack.pop();attrs=n.get('attributes',[]);at=dict(zip(attrs[::2],attrs[1::2]));stack.extend(n.get('children',[]));stack.extend(n.get('shadowRoots',[]))
                      if 'media-controls-timeline' in str(at.get('pseudo','')):candidate=n;break
                  action={'fraction':fraction};report['seekAction']=action
                  if candidate:
                      try:
                          q=cdp.send('DOM.getBoxModel',{'backendNodeId':candidate['backendNodeId']})['model']['content'];w=max(q[::2])-min(q[::2]);h=max(q[1::2])-min(q[1::2]);x=min(q[::2])+w*fraction;y=(min(q[1::2])+max(q[1::2]))/2
                          action['observedUAContentBounds']={'x':min(q[::2]),'y':min(q[1::2]),'width':w,'height':h}
                          # The genuine UA timeline content track is thin (4px
                          # or less); only its actual measured center is used.
                          if w>30 and h>=0:action.update(source='actual UA shadow control geometry',x=x,y=y,bounds=[w,h]);page.mouse.click(x,y);return
                      except Exception as e:action['geometryError']=common.redact(e)
                  raise Blocked('no_visible_usable_native_timeline_geometry')
              try:
                  r=page.goto(origin+'/dashboard/',wait_until='domcontentloaded',timeout=20000);req('unchanged_actual_csp',r.headers.get('content-security-policy','')==common.CSP)
                  page.wait_for_function("document.querySelector('#previewHelperState')?.dataset.state==='offline'&&document.querySelector('#metricEngine')?.textContent==='在线'",timeout=13000)
                  page.locator('[data-music-view]').click();req('real_two_owned_tracks',wait(lambda:song(mid).count()==1 and song(bid).count()==1));song(mid).click()
                  req('A_actual_decoded_playback',wait(lambda:(lambda v:v['id']==mid and v['ready']>=2 and not v['paused'] and not v['seeking'] and .75<v['time']<5 and v['decoded']>0)(obs()),14));report['APlaying']={'media':obs(),'DB':persisted()};shot('01-real-A-playing')
                  armed.set();song(bid).click();req('real_B_ticket_held_while_A_still_selected',wait(ticket.entered.is_set,10) and persisted()['player']['currentMediaId']==mid and obs()['id']==mid)
                  before_events=len(events());native_seek();req('real_A_native_seek_confirmed_buffered',wait(lambda:any(e['type']=='seeked' and e['trusted'] and not e['seeking'] and e['ready']>=2 and 4<e['time']<13 and any(a-.05<=e['time']<=b+.05 for a,b in e['buffered']) for e in events()[before_events:]),7));report['realASeekEvents']=events()[before_events:];req('real_A_seek_authenticated_handler_held',wait(old_seek.entered.is_set,8));shot('02-A-valid-seek-B-ticket-pending')
                  mark('controller_release_B_ticket');ticket.release.set();req('B_ticket_actual_response_delivered',wait(lambda:ticket.done.is_set() and any(v['kind']=='ticket' and v['id']==bid and v['status']==200 for v in net['ownedResponses']),7))
                  # In a correct serialized implementation B may be unable to
                  # commit until the old seek settles. Do not deadlock such a
                  # candidate. Both orders still require the same DB safety.
                  b_first=wait(selection.entered.is_set,3);report['ordering']='B-committed-while-A-seek-held' if b_first else 'A-seek-released-before-B-commit'
                  if b_first:
                      req('real_B_selection_DB_changed_and_response_not_delivered',persisted()['player']['currentMediaId']==bid and not selection.release.is_set() and not any(v['path']=='/v1/music/player' and v['method']=='POST' and v['timeNs']>=next(x['timeNs'] for x in timeline if x['event']=='real_B_selection_committed_before_delivery') for v in net['ownedResponses']))
                  else:req('real_uncommitted_B_selection_waiting_for_A',persisted()['player']['currentMediaId']==mid)
                  mark('controller_release_A_seek');old_seek.release.set();req('real_A_seek_mutation_settled',wait(old_seek.done.is_set,8));report['dbAfterHeldASeek']=persisted()
                  if not b_first:req('real_B_selection_commits_after_old_seek_settles',wait(selection.entered.is_set,10))
                  report['dbBWhileResponseHeld']=persisted();shot('03-B-response-held-after-A-seek')
                  k_safe=abs(report['dbBWhileResponseHeld']['B']['lastPosition']-.25)<.02 and abs(report['dbImmediatelyAfterASeek']['B']['lastPosition']-.25)<.02
                  ck('old_A_seek_never_persists_to_B',k_safe)
                  ck('owned_valid_A_seek_persists_only_to_A',abs(report['dbImmediatelyAfterASeek']['A']['lastPosition']-report['heldASeekPosition'])<.1 and k_safe)
                  mark('controller_release_B_selection');selection.release.set();req('normal_B_actual_decoded_playback',wait(lambda:(lambda v:v['id']==bid and v['ready']>=2 and not v['paused'] and not v['seeking'] and v['decoded']>0)(obs()),14));report['BPlaying']={'media':obs(),'DB':persisted()};shot('04-real-B-playing')
                  ck('B_restarts_from_its_own_saved_position',.1<=report['BPlaying']['media']['time']<2.5)
                  ck('queue_exact_identity_preserved',persisted()['queue']==[mid,bid])
              except Blocked as e:report['blockedPrecondition']=str(e)
              except BaseException:report['browserException']=common.redact(traceback.format_exc());ck('harness_no_exception',False)
              finally:
                  for g in (ticket,old_seek,selection):g.release.set()
                  try:report['finalEvents']=events();report['preNativeNetwork']=page.evaluate('window.__r136Network()');report['finalDB']=persisted()
                  except Exception as e:report['finalReadbackError']=common.redact(e)
                  o=report.get('preNativeNetwork',{});probes=o.get('probes',[]);ck('strict_exact_helper_attempt_pre_native_only',len(probes)==1 and probes[0]['origin']==common.HELPER and probes[0]['path']=='/health' and 'helperHealth' in probes[0]['stack'] and not o.get('unexpected'))
                  ck('no_external_browser_records_or_provider_post',not any(net[x] for x in ('blocked','externalResponses','externalFailures','cdpExternalRequests','cdpExternalResponses')));ck('no_page_or_csp_errors',not report['pageErrors'] and not report['cspErrors']);ck('no_gate_timeout',not errors);context.close()
            finally:browser.close()
            ck('owned_sources_exact_unchanged',ap.read_bytes()==a and bp.read_bytes()==b);ck('zero_unexpected_python_io',not guard.denied);report['pythonIsolation']=guard.report();ck('no_download_jobs',not runtime.list_jobs())
          finally:
            for g in (ticket,old_seek,selection):g.release.set()
            runtime.stop();server.shutdown();server.server_close();worker.join(timeout=4)
      report['sourceAfter']=common.identity(source);ck('exact_source_clean_unchanged',report['sourceAfter']==before);report['passed']=all(report['checks'].values()) and not report.get('blockedPrecondition') and not report.get('browserException')
    except BaseException:report['exception']=common.redact(traceback.format_exc());raise
    finally:(out/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8');print(json.dumps({'passed':report['passed'],'checks':len(report['checks']),'failed':[k for k,v in report['checks'].items() if not v]}))
    return 0 if report['passed'] else 1
if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--source',type=Path,required=True);p.add_argument('--expect-commit',required=True);p.add_argument('--expect-tree',required=True);p.add_argument('--out',type=Path,required=True);p.add_argument('--chromium',type=Path);p.add_argument('--healthy-support',type=Path,help='Explicit exact frozen healthy fixture path for independent local candidates; defaults to tracked script');p.add_argument('--width',type=int,default=1440);p.add_argument('--height',type=int,default=900);raise SystemExit(run(p.parse_args()))
