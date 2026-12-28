"""Actual Music/Learning version-failure UI, independent of server contracts.
Owned silent PCM WAV or silent H264 only. The original AAC test remains unchanged; WAV uses a fixed fast startup prefix, then a bounded paced body. Real browser controls, SQLite and production
HTTP; bounded socket pacing makes a genuinely uncached seek possible. No decoder,
MediaEvent, API response, ticket or storage substitution. 409 and trusted media
error are mandatory preconditions: otherwise evidence is not an accepted UI pass.
"""
from __future__ import annotations
import argparse,hashlib,importlib.util,json,os,re,shutil,struct,subprocess,sys,tempfile,threading,time,traceback
from pathlib import Path
from urllib.parse import urlsplit

TOKEN='owned-r136-ui-version-fixture'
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
    durations=(240,300);rate=8000;info={};offsets={}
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
        report['fixtures']=fixtures;report['audioMdat']=None;report['audioDataRange']=mdat;report['audioPacing']={'initialUnpacedDataBytes':256*1024,'afterPrefixBytesPerSecond':8*1024} if route=='music' else None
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
          server.RequestHandlerClass=Observed;traffic.pace_ids={mid};worker=threading.Thread(target=server.serve_forever,daemon=True);worker.start()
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
                  v=el.evaluate("""e=>({connected:e.isConnected,paused:e.paused,ended:e.ended,seeking:e.seeking,time:e.currentTime,duration:Number.isFinite(e.duration)?e.duration:null,ready:e.readyState,network:e.networkState,frames:e.getVideoPlaybackQuality?.().totalVideoFrames??null,audioDecodedBytes:e.webkitAudioDecodedByteCount??null,error:e.error?.code||null,src:e.getAttribute('src'),buffered:Array.from({length:e.buffered.length},(_,i)=>[e.buffered.start(i),e.buffered.end(i)])})""");m=stream_re.fullmatch(urlsplit(v.pop('src') or '').path);v['ticketKey']=key(m[1]) if m else None;return v
              def pixel(el):return el.evaluate("""e=>{if(e.readyState<2||!e.videoWidth)return null;const c=document.createElement('canvas');c.width=e.videoWidth;c.height=e.videoHeight;const g=c.getContext('2d');g.drawImage(e,0,0);return Array.from(g.getImageData(20,20,1,1).data).slice(0,3)}""") if route=='learning' else None
              def color(el,c):
                  if route=='music':return True
                  p=pixel(el);return p is not None and (p[0]>=145 and p[2]<90 if c=='red' else p[2]>=145 and p[0]<90)
              def clock(el,v,c,delta=.35):
                  n=obs(el);return bool(n['connected'] and not n['paused'] and not n['seeking'] and n['ready']>=2 and n['time']>v['time']+delta and (route=='music' or (n['frames']>v['frames'] and color(el,c))))
              def count_tickets():return sum(r['kind']=='ticket' and r['method']=='POST' and r['mediaId']==mid for r in traffic.snapshot())
              def shot(name):p=f'{route}-{name}.png';page.screenshot(path=str(out/p),timeout=12000);report['screenshots'].append(p)
              def seek_native():
                  # Read UA-shadow timeline geometry through CDP, then actual pointer.
                  # No setCurrentTime, synthetic event or media method injected.
                  media().scroll_into_view_if_needed();media().hover();dom=cdp.send('DOM.getDocument',{'depth':1,'pierce':True})['root']['nodeId'];nid=cdp.send('DOM.querySelector',{'nodeId':dom,'selector':selector})['nodeId'];desc=cdp.send('DOM.describeNode',{'nodeId':nid,'depth':10,'pierce':True})['node'];stack=[desc];candidate=None
                  while stack:
                      n=stack.pop();attrs=n.get('attributes',[]);at=dict(zip(attrs[::2],attrs[1::2]));stack.extend(n.get('children',[]));stack.extend(n.get('shadowRoots',[]))
                      if 'media-controls-timeline' in str(at.get('pseudo','')):candidate=n;break
                  if candidate:
                      try:
                          q=cdp.send('DOM.getBoxModel',{'backendNodeId':candidate['backendNodeId']})['model']['content'];x=min(q[::2])+(max(q[::2])-min(q[::2]))*.68;y=(min(q[1::2])+max(q[1::2]))/2
                          if max(q[::2])-min(q[::2])>30:
                              report['seekAction']={'source':'actual UA timeline geometry','x':x,'y':y};page.mouse.click(x,y);return
                      except Exception as e:report['timelineGeometryError']=redact(e)
                  box=media().bounding_box();assert box and box['width']>100
                  # Real Chromium control geometry fallback, proven by trusted seek gate.
                  pos={'x':int(box['width']*(.5 if route=='music' else .74)),'y':int(box['height']/2 if route=='music' else box['height']-22)};report['seekAction']={'source':'actual native control pointer fallback','local':pos,'bounds':box};media().click(position=pos)
              try:
                  page_response=page.goto(origin+'/dashboard/',wait_until='domcontentloaded',timeout=20000);req('unchanged_actual_csp',page_response.headers.get('content-security-policy','')==common.CSP)
                  page.wait_for_function("document.querySelector('#previewHelperState')?.dataset.state==='offline'&&document.querySelector('#metricEngine')?.textContent==='在线'",timeout=13000)
                  page.locator('[data-music-view]' if route=='music' else '[data-learning-view]').click()
                  if route=='music':req('real_two_owned_tracks',wait(lambda:page.locator('[data-music-play]').count()==2 and page.locator('[data-music-queue-play]').count()==2))
                  else:req('real_course_selected_and_resume_action',wait(lambda:page.locator(f'[data-learning-course="{course_id}"].is-selected').count()==1 and action().count()==1 and action().is_enabled()))
                  action().click();req('actual_initial_metadata',wait(lambda:media().count()==1 and media().evaluate('e=>e.readyState>=1'),25));old_media=media().element_handle();initial=obs(old_media);report['initial']=initial
                  req('actual_old_version_and_one_ticket',initial['duration'] and abs(initial['duration']-durations[0])<.2 and initial['ticketKey'] and count_tickets()==1)
                  req('actual_initial_clock_and_decoder',wait(lambda:clock(old_media,initial,'red'),25));old=obs(old_media);old_key=old['ticketKey'];report['initialPlaying']={'media':old,'status':status(),'pixel':pixel(old_media),'events':trace(),'persisted':persisted()};shot('playing-A')
                  target=durations[0]*.68;req('real_later_target_uncached',not any(lo-.2<=target<=hi+.2 for lo,hi in old['buffered']));event_index=len(trace());mutated=time.monotonic_ns();os.replace(media_file,held);media_file.write_bytes(b);assert held.read_bytes()==a and media_file.read_bytes()==b;report['mutation']={'timeNs':mutated,'oldSha256':sha(a),'newSha256':sha(b),'newInode':media_file.stat().st_ino};traffic.pace_ids=set();seek_native()
                  req('actual_user_seek_uncached',wait(lambda:any(e['trusted'] and e['type']=='seeking' and e['time']>durations[0]*.25 and e['time']<durations[0]-.5 and not any(lo-.1<=e['time']<=hi+.1 for lo,hi in e['buffered']) for e in trace()[event_index:]),7))
                  def rejected():return [r for r in traffic.snapshot() if r['kind']=='stream' and r['ticketKey']==old_key and r['requestNs'] and r['requestNs']>=mutated and r['range'] and r['status']==409]
                  req('actual_old_ticket_range_409_after_replace',wait(lambda:bool(rejected()),20));report['oldRejections']=rejected()
                  ck('no_successful_old_ticket_range_after_replace',not any(r['kind']=='stream' and r['ticketKey']==old_key and r['requestNs'] and r['requestNs']>=mutated and r['status'] in (200,206) for r in traffic.snapshot()))
                  req('real_trusted_error_after_old_clock',wait(lambda:any(e['trusted'] and e['type']=='error' for e in trace()[event_index:]),18))
                  # Observe subsequent async callbacks and unauthorized new ticket, not a fake event.
                  page.wait_for_timeout(800)
                  if count_tickets()>1:wait(lambda:media().count()==1 and (lambda v:v['ticketKey'] and v['ticketKey']!=old_key and v['ready']>=1)(obs(media().element_handle())),6)
                  after=obs(old_media);current=obs(media().element_handle()) if media().count()==1 else None;state=persisted();report['afterFault']={'oldMedia':after,'currentMedia':current,'status':status(),'ticketCount':count_tickets(),'events':trace()[event_index:],'persisted':state};shot('after-real-fault-before-user-retry')
                  ck('stable_actual_error_feedback',status()['tone']=='error')
                  ck('old_source_released_and_stopped',after['paused'] and not after['ticketKey'] and (route=='music' or not after['connected']))
                  ck('no_automatic_ticket_issuance',count_tickets()==1)
                  ck('no_new_version_mounted_without_user',not current or not current['ticketKey'] or current['ticketKey']==old_key)
                  prev=report['initialPlaying']['persisted'];progress='lastPosition' if route=='music' else 'progressSeconds';ck('no_invalid_seek_persisted',state['primary'][progress]<=max(prev['primary'][progress],old['time'])+3)
                  ck('control_progress_identity_unchanged',state['control']==prev['control'])
                  if route=='music':ck('playlist_current_queue_and_count_unchanged',state['player']['currentMediaId']==mid and state['queue']==prev['queue'] and state['primary']['playCount']==prev['primary']['playCount'])
                  else:ck('course_not_marked_completed_after_fault',not state['primary']['completed'])
                  req('real_explicit_retry_action_reachable',action().is_visible() and action().is_enabled());explicit_ns=time.monotonic_ns();count_before=count_tickets();report['explicitRetryNs']=explicit_ns;action().click()
                  ck('one_and_only_one_fresh_ticket_from_explicit_action',wait(lambda:count_tickets()==count_before+1,10) and count_before==1)
                  req('new_ticket_metadata_after_explicit_action',wait(lambda:media().count()==1 and (lambda v:v['ticketKey'] and v['ticketKey']!=old_key and v['ready']>=1 and abs(v['duration']-durations[1])<.2)(obs(media().element_handle())),20));fresh=media().element_handle();fresh_initial=obs(fresh);report['retryMetadata']={'media':fresh_initial,'status':status(),'pixel':pixel(fresh)};shot('explicit-retry-metadata-B')
                  req('fresh_B_real_clock_and_decoder',wait(lambda:clock(fresh,fresh_initial,'blue'),20));report['freshPlaying']={'media':obs(fresh),'status':status(),'pixel':pixel(fresh),'persisted':persisted()};shot('explicit-user-B-clock')
                  ck('new_clock_success_feedback',status()['tone']=='success')
                  ck('fresh_request_real_server_success',any(r['kind']=='stream' and r['ticketKey']==report['freshPlaying']['media']['ticketKey'] and r['requestNs'] and r['requestNs']>=explicit_ns and r['status'] in (200,206) for r in traffic.snapshot()))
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
            finally:browser.close()
            ck('zero_unexpected_python_io',not guard.denied);report['pythonIsolation']=guard.report();ck('no_real_download_jobs',not runtime.list_jobs())
          finally:traffic.stop.set();runtime.stop();server.shutdown();server.server_close();worker.join(timeout=4)
      report['sourceAfter']=common.identity(source);ck('exact_source_clean_unchanged',before==report['sourceAfter']);report['passed']=all(report['checks'].values()) and not report.get('blockedPrecondition') and not report.get('exception')
    except BaseException:report['exception']=redact(traceback.format_exc());raise
    finally:
        (out/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8');print(json.dumps({'passed':report['passed'],'checks':len(report['checks']),'failed':[k for k,v in report['checks'].items() if not v]},ensure_ascii=False),flush=True)
    return 0 if report['passed'] else 1

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--source',type=Path,required=True);p.add_argument('--expect-commit',required=True);p.add_argument('--expect-tree',required=True);p.add_argument('--audit-support',type=Path,required=True);p.add_argument('--out',type=Path,required=True);p.add_argument('--route',choices=('music','learning'),required=True);p.add_argument('--chromium',type=Path);p.add_argument('--width',type=int,default=1440);p.add_argument('--height',type=int,default=900);raise SystemExit(run(p.parse_args()))
