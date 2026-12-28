"""Actual healthy Music user journey: owned silent PCM WAV, real SQLite/HTTP and Chromium.
No fabricated MediaEvents, decoder, playback clock, ticket, persistence or API result.
Native media control pointer seek/pause/resume, actual volume/repeat/shuffle controls,
selection/queue Previous/Next, confirmed progress and natural EOF/repeat/boundary.
External requests forbidden, original fixtures and source identity preserved.
"""
from __future__ import annotations
import argparse,hashlib,importlib.util,json,os,re,shutil,struct,subprocess,sys,tempfile,threading,time,traceback
from pathlib import Path
from urllib.parse import urlsplit

TOKEN='owned-r137-music-healthy-fixture'
SUPPORT_SHA='22411261886e4ab4f724773c60b49fc1c462358da63ea0754b0fa33800fb0f31'
def sha(x):return hashlib.sha256(x).hexdigest()
def key(x):return sha(x.encode())[:16]
def load(path,scope):
    spec=importlib.util.spec_from_file_location(scope,path);m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);return m

def make_audio(base):
    # Browser-independent standard PCM: no encoder/decoder substitutions, no
    # protected music or generated tones. A/B differ in actual duration and RIFF
    # data length. A trailing valid JUNK pad preserves exact equal-sized files.
    import wave
    a,b=(base/n for n in ('owned-a.wav','owned-b.wav'));probe=shutil.which('ffprobe');assert probe
    durations=(20,14);rate=8000;info={};offsets={}
    for p,d in zip((a,b),durations):
        with wave.open(str(p),'wb') as w:
            w.setparams((1,1,rate,0,'NONE','not compressed'))
            for _ in range(d):w.writeframesraw(b'\x80'*rate)
        raw=p.read_bytes();assert raw[:4]==b'RIFF' and raw[8:12]==b'WAVE'
        off=12
        while off+8<=len(raw):
            typ,size=struct.unpack_from('<4sI',raw,off);assert size<=len(raw)-off-8
            if typ==b'data':offsets[p]=(off+8,off+8+size);break
            off+=8+size+(size%2)
        assert offsets[p][1]-offsets[p][0]==d*rate
    length=max(a.stat().st_size,b.stat().st_size)+32;assert length<3*1024*1024
    for p,d in zip((a,b),durations):
        n=length-p.stat().st_size;assert n>=8 and n%2==0
        with p.open('r+b') as f:
            f.seek(0,2);f.write(struct.pack('<4sI',b'JUNK',n-8)+b'\0'*(n-8));f.seek(4);f.write(struct.pack('<I',length-8))
        stream=json.loads(subprocess.check_output([probe,'-v','error','-show_entries','stream=codec_name,codec_type,sample_rate,channels:format=duration','-of','json',str(p)],timeout=10,text=True))
        assert len(stream['streams'])==1 and stream['streams'][0]['codec_name']=='pcm_u8' and stream['streams'][0]['codec_type']=='audio' and abs(float(stream['format']['duration'])-d)<.1,stream
        with wave.open(str(p),'rb') as w:
            assert w.getnframes()==d*rate and w.readframes(d*rate)==b'\x80'*(d*rate)
        info[p.name]={'probe':stream,'authoredSource':'PCM digital silence (all 0x80 samples; no musical content)','size':p.stat().st_size,'sha256':sha(p.read_bytes()),'dataRange':offsets[p]}
    mdat=offsets[a];a,b=a.read_bytes(),b.read_bytes();assert len(a)==len(b) and a!=b
    return a,b,info,durations,mdat

class Blocked(RuntimeError):pass

EVENTS="""(()=>{const events=[],ids=new WeakMap();let seq=0;Object.defineProperty(window,'__r136Events',{value:()=>events.slice(),writable:false,configurable:false});
for(const type of ['loadedmetadata','loadeddata','canplay','play','playing','pause','timeupdate','waiting','stalled','seeking','seeked','error','ended','emptied','abort'])document.addEventListener(type,e=>{const v=e.target;if(!(v instanceof HTMLMediaElement)||!v.matches('#musicAudio,#learningPlayerStage video,#learningPlayerStage audio'))return;if(!ids.has(v))ids.set(v,++seq);events.push({node:ids.get(v),type:e.type,trusted:e.isTrusted,time:v.currentTime,at:performance.now(),duration:Number.isFinite(v.duration)?v.duration:null,paused:v.paused,ended:v.ended,seeking:v.seeking,ready:v.readyState,error:v.error?.code||null,frames:v.getVideoPlaybackQuality?.().totalVideoFrames??null,audioDecodedBytes:v.webkitAudioDecodedByteCount??null,buffered:Array.from({length:v.buffered.length},(_,i)=>[v.buffered.start(i),v.buffered.end(i)])});},true);})();"""

def run(args):
    route=args.route;source=args.source.resolve();support_path=args.audit_support.resolve();assert sha(support_path.read_bytes())==SUPPORT_SHA
    common=load(support_path,'r134_support');before=common.identity(source);assert before=={'commit':args.expect_commit,'tree':args.expect_tree,'clean':True},before
    support=common.own_support(source);sys.path[:0]=[str(source/'scripts'),str(source/'local-engine')]
    out=args.out.resolve();out.mkdir(parents=True,exist_ok=False)
    stream_re=re.compile(r'^/v1/'+route+r'/playback/([A-Za-z0-9_-]{32,128})/([a-f0-9]{16,64})$')
    ticket_re=re.compile(r'^/v1/'+route+r'/media/([a-f0-9]{16,64})/playback-ticket$')
    # Reuse only the frozen previous audit's test-side traffic/hash helpers.
    common.PLAYBACK=stream_re;common.TICKET=ticket_re;common.TOKEN=TOKEN
    def redact(x):return re.sub(r'/v1/'+route+r'/playback/[A-Za-z0-9_-]{32,128}/',f'/v1/{route}/playback/<redacted>/',str(x)).replace(TOKEN,'<fixture-token>')
    report={'scope':__doc__,'route':route,'sourceBefore':before,'auditSupportSha256':SUPPORT_SHA,'viewport':[args.width,args.height],'checks':{},'network':{k:[] for k in ('blocked','externalResponses','externalFailures','cdpExternalRequests','cdpExternalResponses','ownedResponses','allowedPosts','streamFailures')},'screenshots':[],'pageErrors':[],'cspErrors':[],'passed':False}
    net=report['network'];traffic=common.Traffic();traffic.scene=route
    def ck(n,b):assert n not in report['checks'];report['checks'][n]=bool(b);print('PASS' if b else 'FAIL',n,flush=True);return bool(b)
    def req(n,b):
        if not ck(n,b):raise Blocked(n)
    try:
      with tempfile.TemporaryDirectory(prefix='owned-r136-active-ui-') as d:
        root=Path(d);from native_test_runtime import isolated_runtime
        os.environ.update(isolated_runtime(root/'runtime'))
        for k,n in (('HOME','home'),('XDG_CONFIG_HOME','config'),('XDG_CACHE_HOME','cache'),('XDG_DATA_HOME','home-data'),('XDG_STATE_HOME','home-state'),('XDG_RUNTIME_DIR','xdg-runtime')):
            p=root/n;p.mkdir(mode=0o700);os.environ[k]=str(p)
        os.environ.update({k:'http://127.0.0.1:9' for k in ('HTTP_PROXY','HTTPS_PROXY','ALL_PROXY','http_proxy','https_proxy','all_proxy')});os.environ.update(NO_PROXY='127.0.0.1,localhost',no_proxy='127.0.0.1,localhost')
        dl,st,pr,data=(root/x for x in ('downloads','state','program','data'))
        for p in (dl,st,pr,data):p.mkdir()
        if route=='music':a,b,fixtures,durations,mdat=make_audio(root);suffix='.wav'
        else:a,b,fixtures=common.make_files(root);durations=(common.DURATION,common.DURATION);mdat=None;suffix='.mp4'
        report['fixtures']=fixtures;report['audioMdat']=None;report['audioDataRange']=mdat;report['audioPacing']={'mode':'unpaced entire fixture; smaller than 256KiB'} if route=='music' else None
        media_file=dl/('Owned primary silent fixture'+suffix);control_file=dl/('Owned queued control fixture'+suffix);media_file.write_bytes(a);control_file.write_bytes(b)
        held=root/('held-original'+suffix)
        def in_mdat(pos):return mdat is not None and mdat[0]+256*1024<=pos<mdat[1]
        class AudioWriter(common.BodyWriter):
            def __init__(self,raw,record,traffic):
                super().__init__(raw,record,traffic);r=record['headers'].get('content-range','');m=re.match(r'bytes (\d+)-',r);self.offset=int(m[1]) if m else 0
            def write(self,data):
                raw=memoryview(data);i=0
                try:
                    while i<len(raw):
                        pos=self.offset+self.sent;slow=in_mdat(pos);limit=4096 if slow else 16*1024
                        if pos<mdat[0]+256*1024:limit=min(limit,mdat[0]+256*1024-pos)
                        elif slow:limit=min(limit,mdat[1]-pos)
                        chunk=raw[i:i+limit];n=self.raw.write(chunk);n=len(chunk) if n is None else n;assert n==len(chunk)
                        i+=n;self.sent+=n;self.hash.update(chunk);self.traffic.mutate(self.record,bodyBytes=self.sent,bodySha256=self.hash.hexdigest())
                        if slow and not self.traffic.stop.is_set():self.traffic.stop.wait(n/(8*1024))
                except (OSError,ValueError) as exc:self.traffic.mutate(self.record,writeFailure=type(exc).__name__);raise
                return i
        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw,support.LocalOnly() as guard:
          from headless_api import GalaxyApiServer,GalaxyApiRequestHandler
          from headless_service import HeadlessRuntime
          from headless_media_api import HeadlessMediaApi,HeadlessMediaContext
          from headless_music_api import HeadlessMusicApi,HeadlessMusicContext
          from headless_learning_api import HeadlessLearningApi,HeadlessLearningContext
          from media_library import sync_media_library,list_media_items,resolve_media_item_path
          import headless_web_dashboard
          assert headless_web_dashboard._DASHBOARD_ROOT.resolve()==source/'local-engine/web-dashboard'
          mctx=HeadlessMediaContext(pr,st,dl);mu=HeadlessMusicContext(pr,data,st,dl);lc=HeadlessLearningContext(pr,data,st,dl)
          assert sync_media_library(mctx,[{'state':'completed','filePath':str(p),'fileName':p.name,'label':p.stem,'durationSeconds':duration} for p,duration in zip((media_file,control_file),durations)])==2
          items={x['fileName']:x['id'] for x in list_media_items(mctx)};mid,other=items[media_file.name],items[control_file.name];report['ids']={'primary':mid,'control':other}
          assert all(resolve_media_item_path(c,mid)==media_file for c in (mctx,mu,lc))
          music=HeadlessMusicApi(dl,context=mu);learning=HeadlessLearningApi(dl,context=lc);item_id=None;course_id=None
          if route=='music':
              music.sync();music.update_song_state(mid,{'lastPosition':.5});music.enqueue({'mediaIds':[mid,other],'replace':True})
              def persisted():
                  return {'player':music.player()['player'],'queue':[{'id':x['id'],'mediaId':x['track']['mediaId']} for x in music.queue()['queue']], 'primary':{k:music.song_detail(mid)['song'][k] for k in ('mediaId','lastPosition','playCount')},'control':{k:music.song_detail(other)['song'][k] for k in ('mediaId','lastPosition','playCount')}}
              posts={f'/v1/music/media/{x}/playback-ticket' for x in (mid,other)}|{f'/v1/music/songs/{x}/state' for x in (mid,other)}|{'/v1/music/player','/v1/music/player/seek','/v1/music/player/next','/v1/music/player/previous','/v1/music/queue'}
          else:
              course_id=learning.create_course({'name':'Owned real playback course'})['course']['id'];item_id=learning.add_item(course_id,{'mediaId':mid})['item']['id'];other_item=learning.add_item(course_id,{'mediaId':other})['item']['id'];learning.set_progress(item_id,{'progressSeconds':.5,'completed':False});report['ids'].update(course=course_id,item=item_id,controlItem=other_item)
              def persisted():
                  rows={r['id']:r for r in learning.course_detail(course_id)['items']};return {'primary':{k:rows[item_id][k] for k in ('id','mediaId','progressSeconds','completed')},'control':{k:rows[other_item][k] for k in ('id','mediaId','progressSeconds','completed')}}
              posts={f'/v1/learning/media/{x}/playback-ticket' for x in (mid,other)}|{f'/v1/learning/items/{x}/progress' for x in (item_id,other_item)}
          report['fixtureInitialState']=persisted()
          runtime=HeadlessRuntime(dl,max_queue_size=2);guard.phase='server';server=GalaxyApiServer(('127.0.0.1',0),runtime,TOKEN,'127.0.0.1',HeadlessMediaApi(dl,context=mctx),learning_api=learning,music_api=music)
          origin=f'http://127.0.0.1:{server.server_port}';guard.port=server.server_port;guard.phase='runtime'
          class Observed(GalaxyApiRequestHandler):
              def _stream_music_media(self,media_id,ticket,*,head_only=False):self._request_ns=time.monotonic_ns();return super()._stream_music_media(media_id,ticket,head_only=head_only)
              def _stream_learning_media(self,media_id,ticket,*,head_only=False):self._request_ns=time.monotonic_ns();return super()._stream_learning_media(media_id,ticket,head_only=head_only)
              def send_response(self,code,message=None):
                  self._record=traffic.begin(self.command,urlsplit(self.path).path,self.headers.get('Range'),code,getattr(self,'_request_ns',None));return super().send_response(code,message)
              def send_header(self,name,value):
                  r=getattr(self,'_record',None)
                  if r and name.lower() in ('content-length','content-range','content-type','cache-control','accept-ranges'):
                      with traffic.lock:r['headers'][name.lower()]=str(value)
                  return super().send_header(name,value)
              def end_headers(self):
                  super().end_headers();r=getattr(self,'_record',None)
                  if traffic.paced(r):self.wfile=(AudioWriter if route=='music' else common.BodyWriter)(self.wfile,r,traffic)
              def finish(self):
                  r=getattr(self,'_record',None)
                  if r:traffic.mutate(r,endedNs=time.monotonic_ns())
                  return super().finish()
          server.RequestHandlerClass=Observed;traffic.pace_ids={mid,other};worker=threading.Thread(target=server.serve_forever,daemon=True);worker.start()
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
                  else:net['blocked'].append({'method':q.method,'path':redact(u.path),'origin':u.netloc});rr.abort()
              context.route('**/*',route_guard);context.add_init_script(f"sessionStorage.setItem('galaxy.headless.token',{json.dumps(TOKEN)})")
              context.add_init_script("""(()=>{const owned=OWNED,helper=HELPER,original=window.fetch.bind(window),probes=[],unexpected=[];Object.defineProperty(window,'__r136Network',{value:()=>({probes:probes.slice(),unexpected:unexpected.slice()}),configurable:false,writable:false});window.fetch=function(input,init){const req=input instanceof Request?input:null;const u=new URL(req?req.url:String(input),location.href);if(u.origin===owned||u.protocol==='data:')return original(input,init);const method=String(init?.method??req?.method??'GET').toUpperCase(),h=new Headers(init?.headers??req?.headers??{});const d={origin:u.origin,path:u.pathname,query:!!u.search,hash:!!u.hash,method,headerNames:[...h.keys()],preview:h.get('x-galaxy-preview'),cache:init?.cache??req?.cache??null,frame:location.pathname};if(u.origin===helper&&u.pathname==='/health'&&!u.search&&!u.hash&&method==='GET'&&h.get('x-galaxy-preview')==='1'&&d.headerNames.length===1&&d.cache==='no-store'&&init?.body==null){probes.push({...d,stack:String(new Error().stack||'')});return Promise.reject(new TypeError('Fixture local preview helper intentionally offline'))}unexpected.push(d);return Promise.reject(new TypeError('Fixture rejected non-owned fetch'));};})();""".replace('OWNED',json.dumps(origin)).replace('HELPER',json.dumps(common.HELPER)))
              context.add_init_script(EVENTS);cdp=context.new_cdp_session(page);cdp.send('Network.enable');cdp.send('Network.setBlockedURLs',{'urls':[common.HELPER+'/*']})
              def response(r):
                  u=urlsplit(r.url);m=stream_re.fullmatch(u.path);t=ticket_re.fullmatch(u.path)
                  if external(r.url):net['externalResponses'].append({'origin':u.netloc,'status':r.status})
                  elif m or t:net['ownedResponses'].append({'kind':'stream' if m else 'ticket','key':key(m[1]) if m else None,'id':m[2] if m else t[1],'status':r.status,'range':r.request.headers.get('range'),'timeNs':time.monotonic_ns()})
              def failed(q):
                  u=urlsplit(q.url);m=stream_re.fullmatch(u.path)
                  if external(q.url):net['externalFailures'].append({'origin':u.netloc,'failure':q.failure})
                  elif m:net['streamFailures'].append({'key':key(m[1]),'range':q.headers.get('range'),'failure':q.failure})
              page.on('response',response);page.on('requestfailed',failed);page.on('pageerror',lambda e:report['pageErrors'].append(redact(e)));page.on('console',lambda m:report['cspErrors'].append(redact(m.text)) if m.type=='error' and 'Content Security Policy' in m.text else None)
              cdp.on('Network.requestWillBeSent',lambda e:net['cdpExternalRequests'].append({'path':redact(urlsplit(e['request']['url']).path),'origin':urlsplit(e['request']['url']).netloc}) if external(e['request']['url']) else None)
              cdp.on('Network.responseReceived',lambda e:net['cdpExternalResponses'].append({'origin':urlsplit(e['response']['url']).netloc,'status':e['response']['status']}) if external(e['response']['url']) else None)
              selector='#musicAudio' if route=='music' else '#learningPlayerStage video';status_id='#musicStatus' if route=='music' else '#learningPlayerStatus'
              def media():return page.locator(selector)
              def action():return page.locator(f'[data-music-play="{mid}"]' if route=='music' else '#learningPlayerAction')
              def status():loc=page.locator(status_id);return {'text':loc.inner_text(),'tone':loc.get_attribute('data-tone') or ''}
              def trace():return page.evaluate('window.__r136Events()')
              def wait(predicate,seconds=12):
                  end=time.monotonic()+seconds
                  while time.monotonic()<end:
                      if predicate():return True
                      page.wait_for_timeout(80)
                  return False
              def obs(el):
                  v=el.evaluate("""e=>({connected:e.isConnected,paused:e.paused,ended:e.ended,seeking:e.seeking,time:e.currentTime,duration:Number.isFinite(e.duration)?e.duration:null,ready:e.readyState,network:e.networkState,frames:e.getVideoPlaybackQuality?.().totalVideoFrames??null,audioDecodedBytes:e.webkitAudioDecodedByteCount??null,volume:e.volume,rate:e.playbackRate,error:e.error?.code||null,src:e.getAttribute('src'),buffered:Array.from({length:e.buffered.length},(_,i)=>[e.buffered.start(i),e.buffered.end(i)])})""");m=stream_re.fullmatch(urlsplit(v.pop('src') or '').path);v['ticketKey']=key(m[1]) if m else None;return v
              def pixel(el):return el.evaluate("""e=>{if(e.readyState<2||!e.videoWidth)return null;const c=document.createElement('canvas');c.width=e.videoWidth;c.height=e.videoHeight;const g=c.getContext('2d');g.drawImage(e,0,0);return Array.from(g.getImageData(20,20,1,1).data).slice(0,3)}""") if route=='learning' else None
              def color(el,c):
                  if route=='music':return True
                  p=pixel(el);return p is not None and (p[0]>=145 and p[2]<90 if c=='red' else p[2]>=145 and p[0]<90)
              def clock(el,v,c,delta=.35):
                  n=obs(el);return bool(n['connected'] and not n['paused'] and not n['seeking'] and n['ready']>=2 and n['time']>v['time']+delta and (route=='music' or (n['frames']>v['frames'] and color(el,c))))
              def count_tickets(id=mid):return sum(r['kind']=='ticket' and r['method']=='POST' and r['mediaId']==id for r in traffic.snapshot())
              def shot(name):p=f'{route}-{name}.png';page.screenshot(path=str(out/p),timeout=12000);report['screenshots'].append(p)
              def native_click(control,fraction=.5):
                  media().scroll_into_view_if_needed();media().hover()
                  dom=cdp.send('DOM.getDocument',{'depth':1,'pierce':True})['root']['nodeId'];nid=cdp.send('DOM.querySelector',{'nodeId':dom,'selector':selector})['nodeId'];desc=cdp.send('DOM.describeNode',{'nodeId':nid,'depth':10,'pierce':True})['node'];stack=[desc];candidate=None
                  while stack:
                      n=stack.pop();attrs=n.get('attributes',[]);at=dict(zip(attrs[::2],attrs[1::2]));stack.extend(n.get('children',[]));stack.extend(n.get('shadowRoots',[]))
                      if 'media-controls-'+control==str(at.get('pseudo','')).removeprefix('-webkit-'):candidate=n;break
                      if 'media-controls-'+control in str(at.get('pseudo','')):candidate=n;break
                  action={'control':control,'fraction':fraction};report.setdefault('nativeActions',[]).append(action)
                  if candidate:
                      try:
                          q=cdp.send('DOM.getBoxModel',{'backendNodeId':candidate['backendNodeId']})['model']['content'];w=max(q[::2])-min(q[::2]);h=max(q[1::2])-min(q[1::2]);x=min(q[::2])+w*fraction;y=(min(q[1::2])+max(q[1::2]))/2
                          action['observedUAContentBounds']={'x':min(q[::2]),'y':min(q[1::2]),'width':w,'height':h}
                          # Chromium's visible native audio scrubber has a
                          # thin (often 4px) content track, not a button-sized
                          # box. Its center is a valid hit target: the original
                          # 31-gate fault journey used this same UA width gate.
                          usable=(w>30 and h>=0) if control=='timeline' else (w>12 and h>4)
                          if usable:
                              action.update(source='actual UA shadow control geometry',x=x,y=y,bounds=[w,h]);page.mouse.click(x,y);return
                      except Exception as e:action['geometryError']=redact(e)
                  if control=='timeline':
                      raise AssertionError('No visible usable native timeline geometry; fixture cannot choose a valid seek target')
                  box=media().bounding_box();assert box and box['width']>100
                  # Play button fallback is still a real pointer action,
                  # gated by the mandatory trusted pause/play event.
                  pos={'x':18,'y':int(box['height']/2)};action.update(source='native pointer fallback',local=pos,bounds=box);media().click(position=pos)
              def event_since(index,kind,pred=lambda e:True):
                  return next((e for e in trace()[index:] if e['type']==kind and e['trusted'] and pred(e)),None)
              def same_queue(snapshot):return snapshot['queue']==report['fixtureInitialState']['queue']
              def selection(id):return media().count()==1 and media().get_attribute('data-media-id')==id
              def now():return obs(media().element_handle())
              def real_clock(v,delta=.35):
                  n=now()
                  return n['connected'] and not n['paused'] and not n['seeking'] and not n['error'] and n['ready']>=2 and n['time']>v['time']+delta and n['ticketKey']==v['ticketKey'] and n['audioDecodedBytes'] is not None and n['audioDecodedBytes']>0
              def player_ready(label,id,duration,old_key,count,index):
                  req(label+'_new_authorized_source',wait(lambda:selection(id) and (lambda v:v['ticketKey'] and v['ticketKey']!=old_key and v['ready']>=1 and v['duration'] is not None and abs(v['duration']-duration)<.1)(now()),12))
                  initial=now()
                  req(label+'_real_decoded_clock',wait(lambda:real_clock(initial),10))
                  req(label+'_trusted_metadata_and_playing',event_since(index,'loadedmetadata') is not None and event_since(index,'playing') is not None)
                  current=now();saved=persisted()
                  ck(label+'_exact_ticket_count_and_current_id',count_tickets(id)==count and saved['player']['currentMediaId']==id)
                  ck(label+'_queue_identity_preserved',same_queue(saved))
                  ck(label+'_clock_success_feedback',status()['tone']=='success')
                  report.setdefault('stages',{})[label]={'media':current,'persisted':saved,'status':status(),'events':trace()[index:]}
                  return media().element_handle(),current,saved
              def old_released(old,old_key):
                  v=obs(old);return (not v['connected'] and v['paused'] and not v['ticketKey']) or (v['connected'] and v['ticketKey']!=old_key)
              def repeat_mode(value):
                  # Standard select input, real page control (not a media event).
                  page.locator('#musicRepeat').select_option(value)
                  return wait(lambda:persisted()['player']['repeatMode']==value and page.locator('#musicRepeat').input_value()==value)
              def seek_near_end(label):
                  index=len(trace());native_click('timeline',.86)
                  req(label+'_trusted_near_end_seek',wait(lambda:event_since(index,'seeked',lambda e:e['time']>=durations[1]*.60 and e['time']<durations[1]-.25) is not None,7))
                  event=event_since(index,'seeked',lambda e:e['time']>=durations[1]*.60 and e['time']<durations[1]-.25)
                  report.setdefault('endSeeks',{})[label]=event
                  return index
              try:
                  page_response=page.goto(origin+'/dashboard/',wait_until='domcontentloaded',timeout=20000);req('unchanged_actual_csp',page_response.headers.get('content-security-policy','')==common.CSP)
                  page.wait_for_function("document.querySelector('#previewHelperState')?.dataset.state==='offline'&&document.querySelector('#metricEngine')?.textContent==='在线'",timeout=13000)
                  page.locator('[data-music-view]' if route=='music' else '[data-learning-view]').click()
                  if route=='music':req('real_two_owned_tracks',wait(lambda:page.locator('[data-music-play]').count()==2 and page.locator('[data-music-queue-play]').count()==2))
                  else:req('real_course_selected_and_resume_action',wait(lambda:page.locator(f'[data-learning-course="{course_id}"].is-selected').count()==1 and action().count()==1 and action().is_enabled()))
                  initial_index=len(trace());action().click()
                  a0,key_a,a_state=player_ready('first_A',mid,durations[0],None,1,initial_index)
                  ck('initial_primary_count_only',a_state['primary']['playCount']==1 and a_state['control']['playCount']==0)
                  ck('initial_resume_near_saved_half_second',.5<=key_a['time']<=3.5)
                  ck('native_default_audio_rate_observed',key_a['rate']==1)
                  shot('01-playing-A')
                  # Pause through native browser controls and prove the real
                  # time stabilizes and SQLite agrees with the decoded point.
                  pause_index=len(trace());native_click('play-button')
                  req('actual_native_pause',wait(lambda:now()['paused'] and event_since(pause_index,'pause') is not None,5))
                  p1=now();page.wait_for_timeout(350);p2=now()
                  ck('paused_clock_stable',p2['paused'] and abs(p2['time']-p1['time'])<.10)
                  req('decoded_pause_position_persisted',wait(lambda:abs(persisted()['primary']['lastPosition']-p2['time'])<.65,6))
                  paused_state=persisted();ck('pause_keeps_other_song_and_queue',paused_state['control']==a_state['control'] and same_queue(paused_state))
                  seek_index=len(trace());native_click('timeline',.30)
                  req('actual_native_small_seek',wait(lambda:event_since(seek_index,'seeked',lambda e:abs(e['time']-p2['time'])>1 and 2<=e['time']<=durations[0]*.65) is not None and not now()['seeking'] and now()['ready']>=2,8))
                  sought=now();report['pausedSeek']={'before':p2,'after':sought,'event':event_since(seek_index,'seeked')}
                  req('actual_small_seek_position_persisted',wait(lambda:abs(persisted()['primary']['lastPosition']-sought['time'])<.65,6))
                  ck('seek_does_not_change_track_or_ticket',selection(mid) and sought['ticketKey']==key_a['ticketKey'] and count_tickets()==1 and persisted()['control']==a_state['control'])
                  # The Chromium timeline may leave the element paused or
                  # resume naturally. Only invoke play if still paused.
                  if now()['paused']:
                      play_index=len(trace());native_click('play-button')
                      req('actual_native_resume',wait(lambda:event_since(play_index,'playing') is not None and not now()['paused'],6))
                  resume_start=now();req('actual_resumed_decoded_clock',wait(lambda:real_clock(resume_start),8))
                  # Real input controls; wait past the debounced server save.
                  vol=page.locator('#musicVolume');vol.click();vol.press('Home')
                  for _ in range(8):vol.press('ArrowRight')
                  req('actual_volume_ui_media_and_sqlite',wait(lambda:abs(float(vol.input_value())-.4)<.02 and abs(now()['volume']-.4)<.02 and abs(persisted()['player']['volume']-.4)<.02,6))
                  shot('02-seek-resume-volume')
                  a_before=now();switch_index=len(trace());page.locator(f'[data-music-queue-play="{other}"]').click()
                  b0,key_b,b_state=player_ready('queue_B',other,durations[1],a_before['ticketKey'],1,switch_index)
                  ck('A_released_after_explicit_B',old_released(a0,a_before['ticketKey']))
                  ck('A_saved_its_own_confirmed_position',abs(b_state['primary']['lastPosition']-a_before['time'])<1.5)
                  ck('B_count_does_not_touch_A_count',b_state['control']['playCount']==1 and b_state['primary']['playCount']==1)
                  ck('volume_kept_on_new_B',abs(key_b['volume']-.4)<.02)
                  b_before=now();prev_index=len(trace());page.locator('#musicPrevious').click()
                  a1,key_a2,a_state2=player_ready('previous_A',mid,durations[0],b_before['ticketKey'],2,prev_index)
                  ck('B_released_after_previous',old_released(b0,b_before['ticketKey']))
                  ck('previous_restores_A_own_saved_point',abs(key_a2['time']-b_state['primary']['lastPosition'])<1.8)
                  ck('previous_saves_B_not_A',abs(a_state2['control']['lastPosition']-b_before['time'])<1.5 and a_state2['primary']['playCount']==2 and a_state2['control']['playCount']==1)
                  a_before2=now();next_index=len(trace());page.locator('#musicNext').click()
                  b1,key_b2,b_state2=player_ready('next_B',other,durations[1],a_before2['ticketKey'],2,next_index)
                  ck('A_released_after_next',old_released(a1,a_before2['ticketKey']))
                  ck('next_restores_B_own_saved_point',abs(key_b2['time']-a_state2['control']['lastPosition'])<1.8)
                  ck('next_saves_A_not_B',abs(b_state2['primary']['lastPosition']-a_before2['time'])<1.5 and b_state2['primary']['playCount']==2 and b_state2['control']['playCount']==2)
                  ck('volume_kept_across_transport',abs(key_b2['volume']-.4)<.02)
                  # Shuffle settings are real persisted UI operations; turn
                  # it off again before deterministic repeat/boundary tests.
                  shuf=page.locator('#musicShuffle');shuf.click()
                  req('shuffle_enabled_in_ui_and_sqlite',wait(lambda:shuf.is_checked() and persisted()['player']['shuffle'] is True))
                  shuf.click();req('shuffle_disabled_in_ui_and_sqlite',wait(lambda:not shuf.is_checked() and persisted()['player']['shuffle'] is False))
                  req('repeat_one_enabled_in_ui_and_sqlite',repeat_mode('one'))
                  repeat_before=now();before_eof=persisted();eof_index=seek_near_end('repeat_one')
                  req('repeat_one_real_natural_ended',wait(lambda:event_since(eof_index,'ended',lambda e:e['ended'] and abs(e['time']-durations[1])<.15) is not None,10))
                  req('repeat_one_actual_restart_same_ticket',wait(lambda:selection(other) and now()['ticketKey']==repeat_before['ticketKey'] and now()['time']<3 and not now()['paused'] and not now()['ended'] and now()['ready']>=2,8))
                  repeated=now();req('repeat_one_actual_restarted_clock',wait(lambda:real_clock(repeated),7));repeat_state=persisted()
                  req('repeat_one_position_reset_saved',wait(lambda:persisted()['control']['lastPosition']<3,6))
                  ck('repeat_one_keeps_queue_count_tickets_and_other_track',same_queue(repeat_state) and repeat_state['primary']==before_eof['primary'] and repeat_state['control']['playCount']==before_eof['control']['playCount'] and count_tickets(mid)==2 and count_tickets(other)==2)
                  shot('03-repeat-one-restarted')
                  # Repeat off at the last queued song must naturally end and
                  # retain its own final position without a new ticket.
                  req('repeat_off_enabled_in_ui_and_sqlite',repeat_mode('off'))
                  eof_before=now();normal_index=seek_near_end('repeat_off')
                  req('repeat_off_real_natural_ended',wait(lambda:event_since(normal_index,'ended',lambda e:e['ended'] and abs(e['time']-durations[1])<.15) is not None and now()['ended'] and now()['paused'],10))
                  req('repeat_off_terminal_position_persisted',wait(lambda:abs(persisted()['control']['lastPosition']-durations[1])<.15,6))
                  req('repeat_off_queue_boundary_feedback',wait(lambda:'End of queue' in status()['text'],6))
                  terminal=persisted();ck('repeat_off_no_replacement_or_count_change',selection(other) and now()['ticketKey']==eof_before['ticketKey'] and count_tickets(mid)==2 and count_tickets(other)==2 and terminal['control']['playCount']==before_eof['control']['playCount'] and same_queue(terminal))
                  shot('04-normal-EOF')
                  req('repeat_all_enabled_in_ui_and_sqlite',repeat_mode('all'))
                  wrap_index=len(trace());page.locator('#musicNext').click()
                  a2,key_a3,a_state3=player_ready('repeat_all_wrap_A',mid,durations[0],eof_before['ticketKey'],3,wrap_index)
                  ck('wrap_releases_B_and_preserves_B_terminal_position',old_released(b1,eof_before['ticketKey']) and abs(a_state3['control']['lastPosition']-durations[1])<.15)
                  ck('final_exact_play_counts_and_ticket_counts',a_state3['primary']['playCount']==3 and a_state3['control']['playCount']==2 and count_tickets(mid)==3 and count_tickets(other)==2)
                  ck('final_volume_rate_and_queue_identity',abs(key_a3['volume']-.4)<.02 and key_a3['rate']==1 and same_queue(a_state3))
                  shot('05-repeat-all-wrap')
                  final_pause_index=len(trace());native_click('play-button')
                  req('final_real_pause',wait(lambda:now()['paused'] and event_since(final_pause_index,'pause') is not None,5))
                  final_pos=now()['time'];req('final_current_progress_saved_to_correct_song',wait(lambda:abs(persisted()['primary']['lastPosition']-final_pos)<.65 and abs(persisted()['control']['lastPosition']-durations[1])<.15,6))
                  report['finalHealthy']={'media':now(),'persisted':persisted(),'status':status()}
              except Blocked as exc:report['blockedPrecondition']=str(exc)
              except BaseException:report['exception']=redact(traceback.format_exc());ck('harness_completed_without_exception',False)
              finally:
                  try:report['finalTrace']=trace();report['finalState']=persisted();report['preNativeNetwork']=page.evaluate('window.__r136Network()')
                  except Exception as e:report['finalReadbackError']=redact(e)
                  p=report.get('preNativeNetwork',{});probes=p.get('probes',[]);ck('strict_exact_helper_attempt_pre_native_only',len(probes)==1 and probes[0]['origin']==common.HELPER and probes[0]['path']=='/health' and 'helperHealth' in probes[0]['stack'] and not p.get('unexpected'))
                  ck('no_external_browser_records_or_provider_post',not any(net[k] for k in ('blocked','externalResponses','externalFailures','cdpExternalRequests','cdpExternalResponses')));ck('no_page_or_csp_errors',not report['pageErrors'] and not report['cspErrors'])
                  traffic.stop.set();context.close();deadline=time.monotonic()+4
                  while time.monotonic()<deadline and any(r['endedNs'] is None for r in traffic.snapshot()):time.sleep(.025)
                  ck('actual_http_handlers_drained',all(r['endedNs'] is not None for r in traffic.snapshot()))
                  if held.exists():assert held.read_bytes()==a;media_file.unlink();os.replace(held,media_file)
                  ck('all_owned_files_exact_restored',media_file.read_bytes()==a and control_file.read_bytes()==b);report['server']=traffic.snapshot()
                  served=[r for r in report['server'] if r['kind']=='stream' and r['method']=='GET']
                  ck('all_healthy_streams_real_success',bool(served) and all(r['status'] in (200,206) for r in served))
                  bodies={mid:a,other:b};valid=[]
                  for r in served:
                      match=re.match(r'bytes (\d+)-',r['headers'].get('content-range',''));start=int(match[1]) if match else 0
                      size=r['bodyBytes'];valid.append(size==0 or (r['mediaId'] in bodies and r['bodySha256']==sha(bodies[r['mediaId']][start:start+size])))
                  ck('all_observed_media_bytes_match_owned_sha',bool(valid) and all(valid) and all(any(r['mediaId']==id and r['bodyBytes']>0 for r in served) for id in bodies))
            finally:browser.close()
            ck('zero_unexpected_python_io',not guard.denied);report['pythonIsolation']=guard.report();ck('no_real_download_jobs',not runtime.list_jobs())
          finally:traffic.stop.set();runtime.stop();server.shutdown();server.server_close();worker.join(timeout=4)
      report['sourceAfter']=common.identity(source);ck('exact_source_clean_unchanged',before==report['sourceAfter']);report['passed']=all(report['checks'].values()) and not report.get('blockedPrecondition') and not report.get('exception')
    except BaseException:report['exception']=redact(traceback.format_exc());raise
    finally:
        (out/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8');print(json.dumps({'passed':report['passed'],'checks':len(report['checks']),'failed':[k for k,v in report['checks'].items() if not v]},ensure_ascii=False),flush=True)
    return 0 if report['passed'] else 1

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--source',type=Path,required=True);p.add_argument('--expect-commit',required=True);p.add_argument('--expect-tree',required=True);p.add_argument('--audit-support',type=Path,required=True);p.add_argument('--out',type=Path,required=True);p.add_argument('--route',choices=('music',),required=True);p.add_argument('--chromium',type=Path);p.add_argument('--width',type=int,default=1440);p.add_argument('--height',type=int,default=900);raise SystemExit(run(p.parse_args()))
