"""R134 actual active Library/Transcript playback fault acceptance.

Only owned synthetic silent H.264 videos, genuine indexed SQLite/ticket/HTTP
and Chromium media controls. The server observation wrapper records actual
headers/bytes and paces successful media writes; it never replaces the media
bytes, HTTP response, decoder or MediaEvents. Each fault occurs AFTER real
clock advancement and decoded red frames. A later native seek must actually
request the old ticket and receive real 409; cached-only is INCONCLUSIVE/RED,
not a product pass. Optional in-place truncate checks actual short transfer
first, without intentionally aborting the client. No external media/network.
"""
from __future__ import annotations
import argparse, hashlib, importlib.util, json, os, re, shutil, struct, subprocess, sys, tempfile, threading, time, traceback
from pathlib import Path
from urllib.parse import urlsplit

DURATION=24
HELPER='http://127.0.0.1:17837'
TOKEN='owned-r134-active-playback-fixture'
CSP=("default-src 'self'; script-src 'self'; style-src 'self'; connect-src 'self' http://127.0.0.1:17837; "
     "img-src 'self' data: https:; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'")
PLAYBACK=re.compile(r'^/v1/media/playback/([A-Za-z0-9_-]{32,128})/([a-f0-9]{16,64})$')
TICKET=re.compile(r'^/v1/media/([a-f0-9]{16,64})/playback-ticket$')

def sha(data):return hashlib.sha256(data).hexdigest()
def key(token):return sha(token.encode())[:16]
def public_path(value):
    p=urlsplit(value).path;m=PLAYBACK.fullmatch(p)
    return f'/v1/media/playback/<{key(m[1])}>/{m[2]}' if m else p

def redact(text):
    return re.sub(r'/v1/media/playback/[A-Za-z0-9_-]{32,128}/','/v1/media/playback/<redacted>/',str(text)).replace(TOKEN,'<fixture-token>')
def identity(source):
    def git(*args):return subprocess.check_output(['git','-C',str(source),*args],text=True).strip()
    return {'commit':git('rev-parse','HEAD'),'tree':git('rev-parse','HEAD^{tree}'),'clean':not bool(git('status','--porcelain'))}
def own_support(source):
    p=source/'scripts/test-local-media-playback-read-identity.py';spec=importlib.util.spec_from_file_location('r133_owned_support',p)
    m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);return m

def make_files(base):
    ff=shutil.which('ffmpeg');probe=shutil.which('ffprobe');assert ff and probe,'existing ffmpeg/ffprobe required'
    a=base/'owned-red-stream.mp4';b=base/'owned-blue-stream.mp4'
    for p,c in ((a,'red'),(b,'blue')):
        subprocess.run([ff,'-nostdin','-v','error','-f','lavfi','-i',f'testsrc2=size=320x180:rate=12:duration={DURATION}',
                        '-vf',f'noise=alls=12:allf=t+u,drawbox=x=8:y=8:w=48:h=48:color={c}:t=fill','-an','-c:v','libx264','-preset','ultrafast','-threads','1',
                        '-b:v','640k','-minrate','640k','-maxrate','640k','-bufsize','1280k','-x264-params','nal-hrd=vbr:force-cfr=1',
                        '-g','12','-keyint_min','12','-sc_threshold','0','-pix_fmt','yuv420p','-movflags','+faststart','-y',str(p)],check=True,timeout=35)
    length=max(a.stat().st_size,b.stat().st_size)+32;assert 1024*1024<length<3*1024*1024,length
    evidence={}
    for p in (a,b):
        need=length-p.stat().st_size;assert need>=8
        with p.open('ab') as f:f.write(struct.pack('>I4s',need,b'free')+b'\0'*(need-8))
        actual=json.loads(subprocess.check_output([probe,'-v','error','-show_entries','stream=codec_type,codec_name,width,height:format=duration','-of','json',str(p)],text=True,timeout=10))
        assert len(actual['streams'])==1 and actual['streams'][0].get('codec_type')=='video' and actual['streams'][0].get('codec_name')=='h264'
        assert abs(float(actual['format']['duration'])-DURATION)<.1
        evidence[p.name]={'size':p.stat().st_size,'sha256':sha(p.read_bytes()),'probe':actual}
    original,substitute=a.read_bytes(),b.read_bytes();assert len(original)==len(substitute)==length and sha(original)!=sha(substitute)
    return original,substitute,evidence

class Traffic:
    """Actual production handler response observation and bounded socket pacing.

    No production file reader, decoder, ticket or status function replacement.
    Pacing a successful body makes a later user seek exceed buffered time.
    A stopped browser socket can still itself abort; recorded separately.
    """
    def __init__(self):self.lock=threading.RLock();self.records=[];self.scene='boot';self.pace_ids=set();self.stop=threading.Event()
    def begin(self,method,pathname,range_header,status,request_ns=None):
        play=PLAYBACK.fullmatch(pathname);ticket=TICKET.fullmatch(pathname)
        if not(play or ticket):return None
        r={'scene':self.scene,'kind':'stream' if play else 'ticket','method':method,'mediaId':play[2] if play else ticket[1],
           'ticketKey':key(play[1]) if play else None,'range':range_header,'status':status,'requestNs':request_ns,'startedNs':time.monotonic_ns(),'headers':{},'bodyBytes':0,'bodySha256':None,'writeFailure':None,'endedNs':None}
        with self.lock:self.records.append(r)
        return r
    def mutate(self,r,**v):
        with self.lock:r.update(v)
    def snapshot(self,n=None):
        with self.lock:return json.loads(json.dumps(self.records if n is None else [r for r in self.records if r['scene']==n]))
    def paced(self,r):return r and r['mediaId'] in self.pace_ids and r['kind']=='stream' and r['method']=='GET' and r['status'] in (200,206)

class BodyWriter:
    def __init__(self,raw,record,traffic):self.raw,self.record,self.traffic=raw,record,traffic;self.hash=hashlib.sha256();self.sent=0
    def __getattr__(self,name):return getattr(self.raw,name)
    def write(self,data):
        raw=memoryview(data);written=0
        try:
            for start in range(0,len(raw),16*1024):
                chunk=raw[start:start+16*1024];n=self.raw.write(chunk)
                if n is None:n=len(chunk)
                assert n==len(chunk),'short socket write';written+=n;self.sent+=n;self.hash.update(chunk)
                self.traffic.mutate(self.record,bodyBytes=self.sent,bodySha256=self.hash.hexdigest())
                # Only timing is controlled; no byte filtering or fake failure.
                if not self.traffic.stop.is_set():self.traffic.stop.wait(n/(112*1024))
        except (OSError,ValueError) as exc:
            self.traffic.mutate(self.record,writeFailure=type(exc).__name__);raise
        return written

def monitored_handler(production,traffic):
    class Observed(production):
        def _stream_media(self,media_id,ticket,*,head_only=False):
            self._r134_request_ns=time.monotonic_ns()
            return super()._stream_media(media_id,ticket,head_only=head_only)
        def send_response(self,code,message=None):
            self._r134_observed=traffic.begin(self.command,urlsplit(self.path).path,self.headers.get('Range'),code,getattr(self,'_r134_request_ns',None))
            return super().send_response(code,message)
        def send_header(self,name,value):
            r=getattr(self,'_r134_observed',None)
            if r and name.lower() in ('content-length','content-range','content-type','cache-control','accept-ranges'):
                with traffic.lock:r['headers'][name.lower()]=str(value)
            return super().send_header(name,value)
        def end_headers(self):
            super().end_headers();r=getattr(self,'_r134_observed',None)
            if traffic.paced(r):self.wfile=BodyWriter(self.wfile,r,traffic)
        def finish(self):
            r=getattr(self,'_r134_observed',None)
            if r:traffic.mutate(r,endedNs=time.monotonic_ns())
            return super().finish()
    return Observed

# Observe only actual HTML media events in the real stage. Read no playback
# token or local path from event text. No dispatch, synthetic event or play
# override. Video paint evidence is read from getVideoPlaybackQuality/canvas.
EVENT_OBSERVER="""(()=>{const result=[],ids=new WeakMap();let seq=0;const nodeId=n=>{if(!ids.has(n))ids.set(n,++seq);return ids.get(n)};
  Object.defineProperty(window,'__r134VideoTrace',{value:()=>result.slice(),configurable:false,writable:false});
  for(const type of ['loadedmetadata','loadeddata','canplay','play','playing','pause','timeupdate','waiting','stalled','seeking','seeked','error','ended','emptied','abort'])
    document.addEventListener(type,e=>{const v=e.target;if(!(v instanceof HTMLVideoElement)||!v.matches('#libraryPreviewStage video,#transcriptPlayerStage video'))return;
      result.push({node:nodeId(v),surface:v.closest('#libraryPreviewStage')?'library':'transcript',type:e.type,trusted:e.isTrusted,time:v.currentTime,wallTime:performance.now(),paused:v.paused,ended:v.ended,seeking:v.seeking,ready:v.readyState,network:v.networkState,error:v.error?.code||null,frames:v.getVideoPlaybackQuality?.().totalVideoFrames??null,buffered:Array.from({length:v.buffered.length},(_,i)=>[v.buffered.start(i),v.buffered.end(i)])});},true);
})();"""


def isolate(context,page,origin,media_id,net):
    def allowed(req):
        u=urlsplit(req.url);return (f'{u.scheme}://{u.netloc}'==origin and (req.method in ('GET','HEAD') or (req.method=='POST' and u.path==f'/v1/media/{media_id}/playback-ticket'))) or u.scheme=='data'
    def route(reqroute):
        q=reqroute.request
        if allowed(q):reqroute.continue_()
        else:net['blocked'].append({'method':q.method,'origin':urlsplit(q.url).netloc,'path':public_path(q.url)});reqroute.abort()
    context.route('**/*',route);context.add_init_script(f"sessionStorage.setItem('galaxy.headless.token',{json.dumps(TOKEN)})")
    context.add_init_script("""(()=>{const owned=OWNED,helper=HELPER,original=window.fetch.bind(window),probes=[],unexpected=[];
      Object.defineProperty(window,'__r134Network',{value:()=>({probes:probes.slice(),unexpected:unexpected.slice()}),configurable:false,writable:false});
      window.fetch=function(input,init){const req=input instanceof Request?input:null;let u;try{u=new URL(req?req.url:String(input),location.href)}catch{unexpected.push('invalid URL');return Promise.reject(new TypeError('Fixture rejected URL'))}
        if(u.origin===owned||u.protocol==='data:')return original(input,init);
        const method=String(init?.method??req?.method??'GET').toUpperCase(),h=new Headers(init?.headers??req?.headers??{});
        const d={origin:u.origin,path:u.pathname,query:!!u.search,hash:!!u.hash,method,headerNames:[...h.keys()],preview:h.get('x-galaxy-preview'),cache:init?.cache??req?.cache??null,frame:location.pathname};
        if(u.origin===helper&&u.pathname==='/health'&&!u.search&&!u.hash&&method==='GET'&&h.get('x-galaxy-preview')==='1'&&d.headerNames.length===1&&d.cache==='no-store'&&init?.body==null){probes.push({...d,stack:String(new Error().stack||'')});return Promise.reject(new TypeError('Fixture local preview helper intentionally offline'))}
        unexpected.push(d);return Promise.reject(new TypeError('Fixture rejected non-owned fetch'));};})();""".replace('OWNED',json.dumps(origin)).replace('HELPER',json.dumps(HELPER)))
    context.add_init_script(EVENT_OBSERVER)
    cdp=context.new_cdp_session(page);cdp.send('Network.enable');cdp.send('Network.setBlockedURLs',{'urls':[HELPER+'/*']})
    def ext(url):u=urlsplit(url);return u.scheme!='data' and f'{u.scheme}://{u.netloc}'!=origin
    def response(r):
        u=urlsplit(r.url);m=PLAYBACK.fullmatch(u.path);t=TICKET.fullmatch(u.path)
        if ext(r.url):net['externalResponses'].append({'origin':u.netloc,'status':r.status});return
        if m or t:net['browserResponses'].append({'kind':'stream' if m else 'ticket','ticketKey':key(m[1]) if m else None,'mediaId':m[2] if m else t[1],'status':r.status,'range':r.request.headers.get('range'),'contentLength':r.headers.get('content-length'),'timeNs':time.monotonic_ns()})
        elif u.path.startswith('/v1/'):net['apiReads'].append({'path':u.path,'status':r.status})
    page.on('response',response)
    def failure(r):
        u=urlsplit(r.url);m=PLAYBACK.fullmatch(u.path)
        if ext(r.url):net['externalFailures'].append({'origin':u.netloc,'failure':r.failure})
        elif m:net['browserStreamFailures'].append({'ticketKey':key(m[1]),'range':r.headers.get('range'),'failure':r.failure,'timeNs':time.monotonic_ns()})
    page.on('requestfailed',failure)
    cdp.on('Network.requestWillBeSent',lambda e:net['cdpExternalRequests'].append({'path':public_path(e['request']['url']),'origin':urlsplit(e['request']['url']).netloc}) if ext(e['request']['url']) else None)
    cdp.on('Network.responseReceived',lambda e:net['cdpExternalResponses'].append({'origin':urlsplit(e['response']['url']).netloc,'status':e['response']['status']}) if ext(e['response']['url']) else None)
    return cdp

class SceneBlocked(RuntimeError):pass

def run(args):
    source=args.source.resolve();before=identity(source);assert before=={'commit':args.expect_commit,'tree':args.expect_tree,'clean':True}
    out=args.out.resolve();out.mkdir(parents=True,exist_ok=False);sys.path[:0]=[str(source/'scripts'),str(source/'local-engine')]
    support=own_support(source);report={'scope':__doc__,'sourceBefore':before,'viewport':[args.width,args.height],'checks':{},'scenes':{},'passed':False}
    def check(name,v):assert name not in report['checks'],name;report['checks'][name]=bool(v);print('PASS' if v else 'FAIL',name,flush=True);return bool(v)
    def require(name,v):
        if not check(name,v):raise SceneBlocked(name)
    traffic=Traffic()
    try:
      with tempfile.TemporaryDirectory(prefix='owned-r134-playback-ui-') as tmp:
        base=Path(tmp);from native_test_runtime import isolated_runtime
        os.environ.update(isolated_runtime(base/'runtime'))
        for k,n in (('HOME','home'),('XDG_CONFIG_HOME','config'),('XDG_CACHE_HOME','cache'),('XDG_DATA_HOME','home-data'),('XDG_STATE_HOME','home-state'),('XDG_RUNTIME_DIR','xdg-runtime')):
            d=base/n;d.mkdir(mode=0o700);os.environ[k]=str(d)
        os.environ.update({k:'http://127.0.0.1:9' for k in ('HTTP_PROXY','HTTPS_PROXY','ALL_PROXY','http_proxy','https_proxy','all_proxy')});os.environ.update(NO_PROXY='127.0.0.1,localhost',no_proxy='127.0.0.1,localhost')
        dl,st,pr,data=(base/x for x in ('downloads','state','program','data'))
        for d in (dl,st,pr,data):d.mkdir()
        a,b,fixtures=make_files(base);report['fixtures']=fixtures
        media_file=dl/'Owned R134 active playback.mp4';media_file.write_bytes(a)
        from playwright.sync_api import sync_playwright
        # Start Playwright's local driver before the R133 strict Python
        # socket/process guard. Chromium starts via that driver; its network
        # is independently constrained below by proxy, routes and CDP.
        with sync_playwright() as pw, support.LocalOnly() as guarded:
          from headless_api import GalaxyApiServer,GalaxyApiRequestHandler
          from headless_media_api import HeadlessMediaApi,HeadlessMediaContext
          from headless_transcript_api import HeadlessTranscriptApi,HeadlessTranscriptContext
          from headless_service import HeadlessRuntime
          from media_library import sync_media_library,list_media_items
          from ai_workspace import transcript_path
          import headless_web_dashboard
          assert headless_web_dashboard._DASHBOARD_ROOT.resolve()==(source/'local-engine/web-dashboard').resolve()
          ctx=HeadlessMediaContext(pr,st,dl);sync_media_library(ctx,[{'state':'completed','filePath':str(media_file),'fileName':media_file.name,'label':media_file.stem,'durationSeconds':DURATION}]);items=list_media_items(ctx);assert len(items)==1
          media_id=items[0]['id'];report['mediaId']=media_id
          tctx=HeadlessTranscriptContext(pr,data,st,dl);transcript_path(tctx,media_id).write_text('1\n00:00:01,000 --> 00:00:04,000\nOwned early caption\n\n2\n00:00:17,000 --> 00:00:21,000\nOwned later caption\n',encoding='utf-8')
          trans=HeadlessTranscriptApi(dl,context=tctx);trans.index(media_id);runtime=HeadlessRuntime(dl,max_queue_size=2)
          guarded.phase='server';server=GalaxyApiServer(('127.0.0.1',0),runtime,TOKEN,'127.0.0.1',HeadlessMediaApi(dl,context=ctx),trans)
          guarded.port=server.server_port;guarded.phase='runtime';server.RequestHandlerClass=monitored_handler(GalaxyApiRequestHandler,traffic)
          worker=threading.Thread(target=server.serve_forever,daemon=True);worker.start();origin=f'http://127.0.0.1:{server.server_port}'
          launch={'headless':True,'chromium_sandbox':True,'args':['--disable-background-networking','--disable-sync','--disable-component-update','--disable-domain-reliability','--no-first-run','--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE 127.0.0.1','--proxy-server=http://127.0.0.1:9','--proxy-bypass-list=<-loopback>;'+urlsplit(origin).netloc]}
          if args.chromium:launch['executable_path']=str(args.chromium.resolve())
          try:
            browser=pw.chromium.launch(**launch)
            try:
              surfaces=('library','transcript') if args.scene=='both' else (args.scene,);faults=('version','truncate') if args.fault=='both' else (args.fault,)
              for surface in surfaces:
               for fault in faults:
                name=surface+'-'+fault;traffic.scene=name;traffic.pace_ids={media_id};traffic.stop.clear()
                scene={'screenshots':[],'network':{k:[] for k in ('blocked','externalResponses','externalFailures','cdpExternalRequests','cdpExternalResponses','browserResponses','apiReads','browserStreamFailures')},'pageErrors':[],'cspErrors':[]};report['scenes'][name]=scene
                held_path=base/(name+'-held-original.mp4');assert media_file.read_bytes()==a
                context=browser.new_context(viewport={'width':args.width,'height':args.height},device_scale_factor=1,color_scheme='light',reduced_motion='reduce',service_workers='block');page=context.new_page();page.set_default_timeout(8000)
                isolate(context,page,origin,media_id,scene['network']);page.on('pageerror',lambda e:scene['pageErrors'].append(redact(e)))
                page.on('console',lambda m:scene['cspErrors'].append(redact(m.text)) if m.type=='error' and 'Content Security Policy' in m.text else None)
                def k(label,v):return check(name+'_'+label,v)
                def req(label,v):require(name+'_'+label,v)
                def wait(pred,seconds=12):
                    limit=time.monotonic()+seconds
                    while time.monotonic()<limit:
                        if pred():return True
                        page.wait_for_timeout(80)
                    return False
                def shot(label):dest=f'{name}-{label}.png';page.screenshot(path=str(out/dest),timeout=12000);scene['screenshots'].append(dest)
                def row():return page.locator('#libraryBody tr').filter(has_text=media_file.stem)
                def preview():return row().locator('[data-library-preview]')
                def media():return page.locator(('#libraryPreviewStage' if surface=='library' else '#transcriptPlayerStage')+' video')
                def status():
                    loc=page.locator('#libraryPreviewStatus' if surface=='library' else '#transcriptPlayerStatus');return {'text':loc.inner_text(),'tone':loc.get_attribute('data-tone') or ''}
                def obs(el):
                    if not el:return None
                    v=el.evaluate("""e=>({connected:e.isConnected,paused:e.paused,ended:e.ended,seeking:e.seeking,time:e.currentTime,duration:Number.isFinite(e.duration)?e.duration:null,ready:e.readyState,network:e.networkState,frames:e.getVideoPlaybackQuality?.().totalVideoFrames??null,error:e.error?.code||null,width:e.videoWidth,height:e.videoHeight,hasSrc:e.hasAttribute('src'),src:e.getAttribute('src'),buffered:Array.from({length:e.buffered.length},(_,i)=>[e.buffered.start(i),e.buffered.end(i)])})""");m=PLAYBACK.fullmatch(urlsplit(v.pop('src') or '').path);v['ticketKey']=key(m[1]) if m else None;return v
                def pixel(el):
                    return el.evaluate("""e=>{if(e.readyState<2||!e.videoWidth)return null;try{const c=document.createElement('canvas');c.width=e.videoWidth;c.height=e.videoHeight;const ctx=c.getContext('2d');ctx.drawImage(e,0,0);return Array.from(ctx.getImageData(20,20,1,1).data).slice(0,3)}catch(e){return null}}""")
                def is_color(rgb,color):return rgb is not None and len(rgb)==3 and (rgb[0]>=145 and rgb[2]<90 if color=='red' else rgb[2]>=145 and rgb[0]<90)
                def track():return page.evaluate('window.__r134VideoTrace()')
                def count_tickets():return sum(r['kind']=='ticket' and r['mediaId']==media_id and r['method']=='POST' for r in traffic.snapshot(name))
                def native_play():
                    m=media();box=m.bounding_box();assert box and box['height']>=55;m.click(position={'x':24,'y':box['height']-48})
                def native_seek():
                    m=media();box=m.bounding_box();assert box and box['width']>100;m.click(position={'x':int(box['width']*.74),'y':box['height']-22})
                def later_tr():return page.locator('#transcriptResults [data-transcript-seek]').nth(1)
                def explicit_reopen():
                    if surface=='library':page.locator('#libraryPreviewRetry').click()
                    else:later_tr().click()
                try:
                    response=page.goto(origin+'/dashboard/',wait_until='domcontentloaded',timeout=20000);req('unchanged_actual_csp',response.headers.get('content-security-policy','')==CSP)
                    page.wait_for_function("document.querySelector('#previewHelperState')?.dataset.state==='offline'&&document.querySelector('#metricEngine')?.textContent==='在线'",timeout=12000)
                    page.locator('[data-view="library"]').click();req('actual_indexed_row_and_preview',wait(lambda:preview().count()==1))
                    if surface=='library':preview().click()
                    else:
                        row().locator('[data-media-transcript]').click();req('actual_two_transcript_timestamps',wait(lambda:page.locator('#transcriptResults [data-transcript-seek]').count()==2));page.locator('#transcriptResults [data-transcript-seek]').first.click()
                    req('actual_metadata',wait(lambda:media().count()==1 and media().evaluate('e=>e.readyState>=1'),18));m=media().element_handle();initial=obs(m);scene['initialMetadata']=initial
                    req('actual_duration_controls_and_old_ticket',initial['duration'] and abs(initial['duration']-DURATION)<.1 and initial['ticketKey'] and initial['width']==320 and initial['height']==180 and isinstance(initial['frames'],int) and count_tickets()==1)
                    if surface=='library':req('metadata_no_false_playing',initial['paused'] and status()['tone']!='success');native_play()
                    req('actual_play_clock_and_decoded_frames',wait(lambda:(lambda v:not v['paused'] and v['time']>initial['time']+.35 and isinstance(v['frames'],int) and v['frames']>initial['frames'] and is_color(pixel(m),'red'))(obs(m)),18));playing=obs(m);old=playing['ticketKey'];scene['beforeFaultPlaying']={'video':playing,'pixel':pixel(m),'status':status(),'events':track()};k('playing_status_after_real_clock',status()['tone']=='success');shot('actual-playing-before-fault')
                    if surface=='transcript':k('actual_segment_highlight_before_fault',page.locator('#transcriptResults .segment.is-active').count()==1)
                    # Require an actually unbuffered later seek, never assume
                    # that a small file or local socket still needs new bytes.
                    target=17.0 if surface=='transcript' else DURATION*.74
                    req('later_seek_target_not_cached',not any(lo-.2<=target<=hi+.2 for lo,hi in playing['buffered']))
                    before_records=traffic.snapshot(name);scene['beforeFaultServer']=before_records;mutated_ns=time.monotonic_ns()
                    if fault=='version':os.replace(media_file,held_path);media_file.write_bytes(b);assert held_path.read_bytes()==a and media_file.read_bytes()==b
                    else:
                        # Do not client-abort for this scene. Modify the actual
                        # already-open inode while its first real stream is
                        # still paced, and check actual server short delivery.
                        active=[r for r in before_records if r['kind']=='stream' and r['ticketKey']==old and r['status'] in (200,206) and r['endedNs'] is None and r['headers'].get('content-length') and r['bodyBytes']<int(r['headers']['content-length'])]
                        req('real_stream_still_in_flight_before_truncate',bool(active));old_inode=media_file.stat().st_ino
                        with media_file.open('r+b') as f:f.truncate(0);f.flush();os.fsync(f.fileno())
                        assert media_file.stat().st_ino==old_inode
                        def server_short():return [r for r in traffic.snapshot(name) if r['kind']=='stream' and r['ticketKey']==old and r['status'] in (200,206) and r['endedNs'] and r['endedNs']>=mutated_ns and r['headers'].get('content-length') and r['bodyBytes']<int(r['headers']['content-length']) and not r['writeFailure']]
                        k('actual_server_short_transfer_without_client_write_failure',wait(lambda:bool(server_short()),12));scene['shortTransfers']=server_short()
                    scene['mutationNs']=mutated_ns;scene['actualReplacement']={'size':media_file.stat().st_size,'sha256':sha(media_file.read_bytes()),'inode':media_file.stat().st_ino}
                    if fault=='version':
                        if surface=='library':native_seek()
                        else:later_tr().click()
                        # Observe actual HTML seeking, not dispatch or fake network.
                        req('actual_user_seek_event_to_uncached_time',wait(lambda:any(e['trusted'] and e['type']=='seeking' and e.get('time',0)>12 and not any(lo-.1<=e['time']<=hi+.1 for lo,hi in e['buffered']) for e in track()),6))
                    # For truncate, the active response may emit a genuine
                    # decoder error without another request. If still mounted,
                    # explicit seeking is a separate follow-up to exercise 409.
                    def old_rejected():return [r for r in traffic.snapshot(name) if r['kind']=='stream' and r['ticketKey']==old and r['requestNs'] is not None and r['requestNs']>=mutated_ns and r['range'] and r['status']==409]
                    if fault=='truncate' and media().count()==1 and not old_rejected():
                        scene['beforePostTruncateSeek']=obs(m)
                        if surface=='library':native_seek()
                        else:later_tr().click()
                    if fault=='version':k('actual_server_old_ticket_range_409',wait(lambda:bool(old_rejected()),14))
                    else:wait(lambda:bool(old_rejected()) or media().count()==0 or any(e['type']=='error' for e in track()),8)
                    scene['oldRejections']=old_rejected()
                    k('no_successful_old_ticket_range_after_file_changed',not any(r['kind']=='stream' and r['ticketKey']==old and r['requestNs'] is not None and r['requestNs']>=mutated_ns and r['status'] in (200,206) for r in traffic.snapshot(name)))
                    # Wait for the browser's actual decoder error, not just
                    # server status. If Chromium only buffers forever, this
                    # is not accepted as successful recovery.
                    actual_error=wait(lambda:any(e['type']=='error' and e['trusted'] and e['surface']==surface for e in track()),18)
                    k('actual_post_playback_media_error_event',actual_error);scene['afterFault']={'oldVideo':obs(m),'events':track(),'status':status(),'oldPixel':pixel(m),'server':traffic.snapshot(name)};shot('after-fault')
                    # Give pending browser event callbacks a bounded chance to
                    # settle; no mocked status or ticket requests, no auto-retry.
                    page.wait_for_timeout(400);after=obs(m);st1=status();scene['settledAfterFault']={'oldVideo':after,'status':st1,'events':track(),'ticketCount':count_tickets()}
                    k('error_feedback_stays_error_not_ready_or_finished',actual_error and st1['tone']=='error')
                    k('old_player_stopped_released_no_src',actual_error and not after['connected'] and after['paused'] and not after['hasSrc'])
                    k('no_automatic_new_playback_ticket',count_tickets()==1)
                    if surface=='library':k('explicit_retry_visible_after_real_error',actual_error and page.locator('#libraryPreviewRetry').is_visible())
                    else:k('no_stale_transcript_active_segment_after_error',actual_error and page.locator('#transcriptResults .segment.is-active').count()==0)
                    # A real stale source fault is a prerequisite to recovery.
                    # Old server may never emit 409; don't count this as green.
                    if fault=='version':req('version_fault_precondition_real_409_for_old_request',bool(old_rejected()))
                    else:req('truncate_failure_precondition_real_short',bool(scene.get('shortTransfers')))
                    if fault=='truncate':media_file.write_bytes(b);assert media_file.read_bytes()==b
                    traffic.pace_ids=set()
                    if surface=='library':req('retry_control_actual_available',page.locator('#libraryPreviewRetry').is_visible())
                    explicit_reopen();k('explicit_recovery_issues_exactly_one_fresh_ticket',wait(lambda:count_tickets()==2,8))
                    fresh_ready=wait(lambda:media().count()==1 and media().evaluate('e=>e.readyState>=1') and obs(media().element_handle())['ticketKey']!=old,12)
                    req('fresh_current_file_media_element_actual',fresh_ready);new=media().element_handle();new_initial=obs(new);scene['recoveryReady']={'video':new_initial,'status':status()};shot('explicit-recovery-ready')
                    if surface=='library':k('fresh_ticket_metadata_is_not_play_success',new_initial['paused'] and status()['tone']!='success');native_play()
                    req('fresh_ticket_actual_blue_frames_and_clock',wait(lambda:(lambda v:not v['paused'] and v['time']>new_initial['time']+.25 and isinstance(v['frames'],int) and v['frames']>new_initial['frames'] and is_color(pixel(new),'blue'))(obs(new)),12));scene['recoveryPlaying']={'video':obs(new),'pixel':pixel(new),'status':status()};shot('explicit-new-file-playing')
                    if surface=='library':page.locator('#libraryPreviewClose').click()
                    else:page.locator('[data-view="downloads"]').click()
                    k('actual_close_or_leave_releases_new_player',wait(lambda:(lambda v:not v['connected'] and v['paused'] and not v['hasSrc'])(obs(new)),4));scene['afterClose']=obs(new);shot('after-close-or-leave')
                except SceneBlocked as exc:scene['blockedPrecondition']=str(exc)
                except BaseException as exc:scene['exception']=redact(traceback.format_exc());k('harness_completed_without_exception',False)
                finally:
                    try:
                        scene['finalTrace']=track();scene['finalStatus']=status();scene['preNativeNetwork']=page.evaluate('window.__r134Network()')
                    except Exception as exc:scene['finalReadbackError']=redact(exc)
                    observed=scene.get('preNativeNetwork',{});probes=observed.get('probes',[])
                    k('exact_helper_attempt_pre_native_fetch_only',len(probes)==1 and probes[0]['origin']==HELPER and probes[0]['path']=='/health' and 'helperHealth' in probes[0]['stack'] and not observed.get('unexpected'))
                    k('zero_external_browser_records_and_no_provider_post',not any(scene['network'][x] for x in ('blocked','externalResponses','externalFailures','cdpExternalRequests','cdpExternalResponses')))
                    k('no_page_or_csp_errors',not scene['pageErrors'] and not scene['cspErrors']);scene['finalServer']=traffic.snapshot(name)
                    traffic.stop.set();context.close()
                    deadline=time.monotonic()+4
                    while time.monotonic()<deadline and any(r['endedNs'] is None for r in traffic.snapshot(name)):time.sleep(.025)
                    k('actual_scene_http_handlers_drained_before_restore',all(r['endedNs'] is not None for r in traffic.snapshot(name)))
                    if held_path.exists():assert held_path.read_bytes()==a;media_file.unlink();os.replace(held_path,media_file)
                    elif media_file.read_bytes()!=a:media_file.write_bytes(a)
                    k('owned_fixture_restored_exact_bytes',media_file.read_bytes()==a)
            finally:browser.close()
            check('global_no_unexpected_python_io',not guarded.denied);report['pythonIsolation']=guarded.report();check('actual_download_jobs_remain_empty',not runtime.list_jobs())
          finally:traffic.stop.set();runtime.stop();server.shutdown();server.server_close();worker.join(timeout=4)
      report['sourceAfter']=identity(source);check('source_unchanged',before==report['sourceAfter']);report['passed']=all(report['checks'].values()) and all(not s.get('exception') and not s.get('blockedPrecondition') for s in report['scenes'].values())
    except BaseException:report['exception']=redact(traceback.format_exc());raise
    finally:
        (out/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8');print(json.dumps({'passed':report['passed'],'checks':len(report['checks']),'failed':[k for k,v in report['checks'].items() if not v]},ensure_ascii=False))
    return 0 if report['passed'] else 1

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--source',type=Path,required=True);p.add_argument('--expect-commit',required=True);p.add_argument('--expect-tree',required=True);p.add_argument('--out',type=Path,required=True);p.add_argument('--chromium',type=Path);p.add_argument('--width',type=int,default=1440);p.add_argument('--height',type=int,default=900);p.add_argument('--scene',choices=('library','transcript','both'),default='both');p.add_argument('--fault',choices=('version','truncate','both'),default='version');raise SystemExit(run(p.parse_args()))
