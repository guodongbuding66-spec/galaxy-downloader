"""Real transcript pending-intent audit. Only owned silent synthetic videos,
real indexed SQLite/media ticket HTTP and Chromium's native media elements.
Hold one actual production response before socket headers. No fabricated
responses, state mutation, synthetic clicks or media events. Check pending
POST then explicit navigation, and already mounted metadata-pending second
real timestamp activation. Reuse the established isolated R134 fixture.
"""
from __future__ import annotations
import argparse, importlib.util, json, os, shutil, subprocess, sys, tempfile, threading, time, traceback
from pathlib import Path
from urllib.parse import urlsplit


def load_fixture(source):
    p=source/'scripts/test-local-headless-active-playback-failure.py'
    spec=importlib.util.spec_from_file_location('owned_r134_active_fixture',p)
    m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
    return m


class Gate:
    """Delay only delivery of a real successful ticket/stream response."""
    def __init__(self):
        self.lock=threading.Lock();self.clear()
    def clear(self):
        with self.lock:
            self.kind=None;self.media_id=None;self.entered=threading.Event();self.release=threading.Event();self.events=[];self.calls=0
    def arm(self,kind,media_id):
        with self.lock:self.kind=kind;self.media_id=media_id
    def hold(self,kind,media_id,status,method):
        with self.lock:
            if self.kind!=kind or self.media_id!=media_id or self.calls or not ((kind=='ticket' and status==200 and method=='POST') or (kind=='stream' and status in (200,206) and method=='GET')):return
            self.calls+=1;self.events.append({'event':'real_response_ready_before_headers','kind':kind,'mediaId':media_id,'status':status,'thread':threading.get_ident(),'timeNs':time.monotonic_ns()});self.entered.set()
        completed=self.release.wait(25)
        with self.lock:self.events.append({'event':'released_actual_response','thread':threading.get_ident(),'timeNs':time.monotonic_ns(),'timedOut':not completed})
        if not completed:raise TimeoutError('owned fixture response gate timed out')
    def unhold(self):
        with self.lock:self.events.append({'event':'controller_release','thread':threading.get_ident(),'timeNs':time.monotonic_ns()})
        self.release.set()
    def trace(self):
        with self.lock:return list(self.events)


def run(args):
    source=args.source.resolve();basefixture=load_fixture(source)
    before=basefixture.identity(source);assert before=={'commit':args.expect_commit,'tree':args.expect_tree,'clean':True}
    out=args.out.resolve();out.mkdir(parents=True,exist_ok=False)
    sys.path[:0]=[str(source/'scripts'),str(source/'local-engine')]
    support=basefixture.own_support(source);report={'scope':__doc__,'sourceBefore':before,'viewport':[args.width,args.height],'checks':{},'scenes':{},'passed':False}
    def check(name,v):assert name not in report['checks'],name;report['checks'][name]=bool(v);print('PASS' if v else 'FAIL',name,flush=True);return bool(v)
    class Precondition(RuntimeError):pass
    gate=Gate();traffic=basefixture.Traffic()
    try:
      with tempfile.TemporaryDirectory(prefix='owned-r135-pending-ui-') as tmp:
        base=Path(tmp);from native_test_runtime import isolated_runtime
        os.environ.update(isolated_runtime(base/'runtime'))
        for k,n in (('HOME','home'),('XDG_CONFIG_HOME','config'),('XDG_CACHE_HOME','cache'),('XDG_DATA_HOME','home-data'),('XDG_STATE_HOME','home-state'),('XDG_RUNTIME_DIR','xdg-runtime')):
            d=base/n;d.mkdir(mode=0o700);os.environ[k]=str(d)
        os.environ.update({k:'http://127.0.0.1:9' for k in ('HTTP_PROXY','HTTPS_PROXY','ALL_PROXY','http_proxy','https_proxy','all_proxy')});os.environ.update(NO_PROXY='127.0.0.1,localhost',no_proxy='127.0.0.1,localhost')
        dl,st,pr,data=(base/x for x in ('downloads','state','program','data'))
        for d in (dl,st,pr,data):d.mkdir()
        a,b,fixtures=basefixture.make_files(base);report['fixtures']=fixtures
        media_file=dl/'Owned R135 pending intent.mp4';media_file.write_bytes(a)
        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw, support.LocalOnly() as guarded:
          from headless_api import GalaxyApiServer,GalaxyApiRequestHandler
          from headless_media_api import HeadlessMediaApi,HeadlessMediaContext
          from headless_transcript_api import HeadlessTranscriptApi,HeadlessTranscriptContext
          from headless_service import HeadlessRuntime
          from media_library import sync_media_library,list_media_items
          from ai_workspace import transcript_path
          import headless_web_dashboard
          assert headless_web_dashboard._DASHBOARD_ROOT.resolve()==(source/'local-engine/web-dashboard').resolve()
          ctx=HeadlessMediaContext(pr,st,dl);sync_media_library(ctx,[{'state':'completed','filePath':str(media_file),'fileName':media_file.name,'label':media_file.stem,'durationSeconds':basefixture.DURATION}]);items=list_media_items(ctx);assert len(items)==1
          media_id=items[0]['id'];report['mediaId']=media_id
          tctx=HeadlessTranscriptContext(pr,data,st,dl);transcript_path(tctx,media_id).write_text('1\n00:00:01,000 --> 00:00:04,000\nOwned early caption\n\n2\n00:00:17,000 --> 00:00:21,000\nOwned later caption\n',encoding='utf-8')
          trans=HeadlessTranscriptApi(dl,context=tctx);trans.index(media_id);runtime=HeadlessRuntime(dl,max_queue_size=2)
          observed=basefixture.monitored_handler(GalaxyApiRequestHandler,traffic)
          class PendingHandler(observed):
            def send_response(self,code,message=None):
                pathname=urlsplit(self.path).path;t=basefixture.TICKET.fullmatch(pathname);s=basefixture.PLAYBACK.fullmatch(pathname)
                if t:gate.hold('ticket',t[1],code,self.command)
                elif s:gate.hold('stream',s[2],code,self.command)
                return super().send_response(code,message)
          guarded.phase='server';server=GalaxyApiServer(('127.0.0.1',0),runtime,basefixture.TOKEN,'127.0.0.1',HeadlessMediaApi(dl,context=ctx),trans)
          guarded.port=server.server_port;guarded.phase='runtime';server.RequestHandlerClass=PendingHandler
          worker=threading.Thread(target=server.serve_forever,daemon=True);worker.start();origin=f'http://127.0.0.1:{server.server_port}'
          launch={'headless':True,'chromium_sandbox':True,'args':['--disable-background-networking','--disable-sync','--disable-component-update','--disable-domain-reliability','--no-first-run','--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE 127.0.0.1','--proxy-server=http://127.0.0.1:9','--proxy-bypass-list=<-loopback>;'+urlsplit(origin).netloc]}
          if args.chromium:launch['executable_path']=str(args.chromium.resolve())
          try:
            browser=pw.chromium.launch(**launch)
            try:
              for name in ('ticket-navigation','metadata-latest') if args.scene=='both' else (args.scene,):
                gate.clear();traffic.scene=name;traffic.pace_ids=set();traffic.stop.clear()
                scene={'screenshots':[],'network':{k:[] for k in ('blocked','externalResponses','externalFailures','cdpExternalRequests','cdpExternalResponses','browserResponses','apiReads','browserStreamFailures')},'pageErrors':[],'cspErrors':[],'ticketFailures':[]};report['scenes'][name]=scene
                context=browser.new_context(viewport={'width':args.width,'height':args.height},device_scale_factor=1,color_scheme='light',reduced_motion='reduce',service_workers='block');page=context.new_page();page.set_default_timeout(8000)
                basefixture.isolate(context,page,origin,media_id,scene['network']);page.on('pageerror',lambda e:scene['pageErrors'].append(basefixture.redact(e)))
                page.on('console',lambda m:scene['cspErrors'].append(basefixture.redact(m.text)) if m.type=='error' and 'Content Security Policy' in m.text else None)
                page.on('requestfailed',lambda q:scene['ticketFailures'].append({'mediaId':media_id,'failure':q.failure,'timeNs':time.monotonic_ns()}) if urlsplit(q.url).path==f'/v1/media/{media_id}/playback-ticket' and f'{urlsplit(q.url).scheme}://{urlsplit(q.url).netloc}'==origin else None)
                # Read-only stage mount observer, so a briefly hidden mount
                # cannot pass merely because a later cleanup removes it.
                context.add_init_script("""(()=>{const seen=[];let watch;Object.defineProperty(window,'__r135Mounts',{value:()=>seen.slice()});const start=()=>{const stage=document.getElementById('transcriptPlayerStage');if(!stage)return false;new MutationObserver(records=>{for(const r of records)for(const n of r.addedNodes)if(n instanceof HTMLMediaElement)seen.push({at:performance.now(),hidden:document.querySelector('#transcriptView').classList.contains('is-hidden'),mediaTag:n.tagName});}).observe(stage,{childList:true});watch?.disconnect();return true};if(!start()){watch=new MutationObserver(start);watch.observe(document,{subtree:true,childList:true});}})();""")
                def k(label,v):return check(name+'_'+label,v)
                def req(label,v):
                    if not k(label,v):raise Precondition(label)
                def wait(pred,seconds=12):
                    limit=time.monotonic()+seconds
                    while time.monotonic()<limit:
                        if pred():return True
                        page.wait_for_timeout(50)
                    return False
                def shot(label):
                    dest=f'{name}-{label}.png';page.screenshot(path=str(out/dest),timeout=12000);scene['screenshots'].append(dest)
                def media():return page.locator('#transcriptPlayerStage video')
                def buttons():return page.locator('#transcriptResults [data-transcript-seek]')
                def visible():return page.locator('#transcriptView').is_visible()
                def status():
                    loc=page.locator('#transcriptPlayerStatus');return {'text':loc.text_content(),'tone':loc.get_attribute('data-tone') or ''}
                def current():
                    nodes=media();return nodes.first.evaluate("""e=>({connected:e.isConnected,paused:e.paused,seeking:e.seeking,error:e.error?.code||null,time:e.currentTime,duration:Number.isFinite(e.duration)?e.duration:null,ready:e.readyState,frames:e.getVideoPlaybackQuality().totalVideoFrames,src:!!e.getAttribute('src')})""") if nodes.count()==1 else None
                def count_tickets():return sum(r['kind']=='ticket' and r['mediaId']==media_id and r['method']=='POST' for r in traffic.snapshot(name))
                def active_times():return page.locator('#transcriptResults .segment.is-active [data-transcript-seek]').evaluate_all('ns=>ns.map(n=>({time:Number(n.dataset.transcriptSeek),aria:n.getAttribute("aria-current")}))')
                def tracks():return page.evaluate('window.__r134VideoTrace()')
                def mounts():return page.evaluate('window.__r135Mounts()')
                def playing_in(low,high):
                    v=current();return bool(v and not v['paused'] and not v['seeking'] and v['error'] is None and v['ready']>=2 and v['frames']>0 and low<v['time']<high)
                try:
                    response=page.goto(origin+'/dashboard/',wait_until='domcontentloaded',timeout=20000);req('unchanged_actual_csp',response.headers.get('content-security-policy','')==basefixture.CSP)
                    page.wait_for_function("document.querySelector('#previewHelperState')?.dataset.state==='offline'&&document.querySelector('#metricEngine')?.textContent==='在线'",timeout=12000)
                    page.locator('[data-view="library"]').click();row=page.locator('#libraryBody tr').filter(has_text=media_file.stem);req('actual_indexed_row',wait(lambda:row.locator('[data-media-transcript]').count()==1))
                    row.locator('[data-media-transcript]').click();req('actual_two_timestamp_controls',wait(lambda:visible() and buttons().count()==2) and buttons().evaluate_all('ns=>ns.map(n=>Number(n.dataset.transcriptSeek))')==[1,17])
                    gate.arm('ticket' if name=='ticket-navigation' else 'stream',media_id)
                    buttons().first.click();req('actual_production_response_ready_held',wait(gate.entered.is_set,8));scene['heldBeforeAction']={'gate':gate.trace(),'media':current(),'status':status(),'mounts':mounts()}
                    if name=='ticket-navigation':
                        req('pending_ticket_not_mounted_or_delivered',media().count()==0 and not any(r['kind']=='ticket' for r in scene['network']['browserResponses']) and gate.calls==1)
                        page.locator('[data-view="downloads"]').click();req('actual_user_left_transcript_while_ticket_held',not visible() and page.locator('#downloadsView').is_visible() and not gate.release.is_set());shot('left-view-pending-ticket');gate.unhold()
                        # Proof that the real server response either finished
                        # or the browser explicitly canceled it, not a held
                        # test request that was never settled.
                        req('actual_delayed_ticket_response_settled',wait(lambda:any(r['kind']=='ticket' and r['endedNs'] is not None for r in traffic.snapshot(name)) and (bool(scene['ticketFailures']) or any(r['kind']=='ticket' for r in scene['network']['browserResponses'])),10))
                        page.wait_for_timeout(1000)
                        hidden={'mounted':media().count(),'status':status(),'tracks':tracks(),'mounts':mounts(),'server':traffic.snapshot(name),'active':active_times()};scene['afterLateDelivery']=hidden;shot('late-ticket-settled')
                        k('late_ticket_never_mounts_or_streams_hidden_player',hidden['mounted']==0 and not hidden['mounts'] and not hidden['tracks'] and not any(r['kind']=='stream' for r in hidden['server']) and not hidden['active'])
                        k('late_ticket_does_not_publish_hidden_playing_status',hidden['status']['tone'] not in ('success','error'))
                        page.locator('[data-view="transcript"]').click();req('explicit_reopen_timestamp_available',wait(lambda:visible() and buttons().count()==2));buttons().first.click()
                        req('normal_explicit_early_timestamp_autoplay_seek',wait(lambda:playing_in(1.05,5),12));scene['normalReopen']={'media':current(),'status':status(),'active':active_times(),'ticketCount':count_tickets()};shot('normal-early-reopen')
                        k('normal_reopen_exactly_one_fresh_ticket_and_segment',count_tickets()==2 and active_times()==[{'time':1,'aria':'true'}])
                    else:
                        req('pending_metadata_real_mounted_player_no_stream_response',media().count()==1 and current()['ready']==0 and current()['duration'] is None and not any(r['kind']=='stream' for r in scene['network']['browserResponses']))
                        buttons().nth(1).click();req('second_real_timestamp_clicked_before_metadata_release',not gate.release.is_set() and not any(e['type']=='loadedmetadata' for e in tracks()));scene['secondIntent']={'media':current(),'status':status(),'active':active_times(),'events':tracks()};shot('later-timestamp-pending-metadata');gate.unhold()
                        req('actual_pending_metadata_released_and_loaded',wait(lambda:any(e['type']=='loadedmetadata' and e['trusted'] for e in tracks()) and media().count()==1 and current()['ready']>=1,12))
                        # Once a real clock advances, sample the actual first
                        # playing position; do not wait for an erroneous early
                        # playback to naturally reach the late timestamp.
                        req('actual_decoded_media_clock_after_release',wait(lambda:playing_in(.05,22),8));first=current();scene['firstRealPlaying']={'media':first,'status':status(),'active':active_times(),'events':tracks()};shot('first-real-playing-after-release')
                        k('latest_timestamp_playback_no_rewind_to_first_intent',17<=first['time']<21 and active_times()==[{'time':17,'aria':'true'}])
                        k('same_healthy_mount_does_not_issue_extra_ticket',count_tickets()==1 and len(mounts())==1)
                        # Genuine healthy same-media seek remains same ticket
                        # and starts normal clock at the newly requested time.
                        buttons().first.click();req('normal_same_ticket_early_timestamp_autoplay_seek',wait(lambda:playing_in(1.05,4.8),8));scene['healthySeek']={'media':current(),'active':active_times(),'ticketCount':count_tickets()};shot('healthy-same-ticket-seek')
                        k('healthy_same_media_seek_preserves_one_ticket_and_active_segment',count_tickets()==1 and active_times()==[{'time':1,'aria':'true'}])
                except Precondition as exc:scene['blockedPrecondition']=str(exc)
                except BaseException:scene['exception']=basefixture.redact(traceback.format_exc());k('harness_completed_without_exception',False)
                finally:
                    if not gate.release.is_set():gate.unhold()
                    scene['gate']=gate.trace();k('exactly_one_real_gate_with_controller_release',gate.calls==1 and len([e for e in scene['gate'] if e['event']=='controller_release'])==1 and not any(e.get('timedOut') for e in scene['gate']))
                    try:
                        scene['finalTrace']=tracks();scene['mounts']=mounts();scene['preNativeNetwork']=page.evaluate('window.__r134Network()');scene['finalStatus']=status()
                    except Exception as exc:scene['finalReadbackError']=basefixture.redact(exc)
                    o=scene.get('preNativeNetwork',{});probes=o.get('probes',[])
                    k('exact_helper_attempt_pre_native_fetch_only',len(probes)==1 and probes[0]['origin']==basefixture.HELPER and probes[0]['path']=='/health' and 'helperHealth' in probes[0]['stack'] and not o.get('unexpected'))
                    k('zero_external_browser_records_and_no_provider_post',not any(scene['network'][x] for x in ('blocked','externalResponses','externalFailures','cdpExternalRequests','cdpExternalResponses')))
                    k('no_page_or_csp_errors',not scene['pageErrors'] and not scene['cspErrors']);traffic.stop.set();context.close()
                    deadline=time.monotonic()+4
                    while time.monotonic()<deadline and any(r['endedNs'] is None for r in traffic.snapshot(name)):time.sleep(.025)
                    scene['finalServer']=traffic.snapshot(name);k('actual_scene_http_handlers_drained',all(r['endedNs'] is not None for r in scene['finalServer']));k('owned_file_untouched',media_file.read_bytes()==a)
            finally:browser.close()
            check('global_no_unexpected_python_io',not guarded.denied);report['pythonIsolation']=guarded.report();check('actual_download_jobs_remain_empty',not runtime.list_jobs())
          finally:gate.release.set();traffic.stop.set();runtime.stop();server.shutdown();server.server_close();worker.join(timeout=4)
      report['sourceAfter']=basefixture.identity(source);check('source_unchanged',before==report['sourceAfter']);report['passed']=all(report['checks'].values()) and all(not s.get('exception') and not s.get('blockedPrecondition') for s in report['scenes'].values())
    except BaseException:report['exception']=basefixture.redact(traceback.format_exc());raise
    finally:
        (out/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8');print(json.dumps({'passed':report['passed'],'checks':len(report['checks']),'failed':[k for k,v in report['checks'].items() if not v]},ensure_ascii=False))
    return 0 if report['passed'] else 1

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--source',type=Path,required=True);p.add_argument('--expect-commit',required=True);p.add_argument('--expect-tree',required=True);p.add_argument('--out',type=Path,required=True);p.add_argument('--chromium',type=Path);p.add_argument('--width',type=int,default=1440);p.add_argument('--height',type=int,default=900);p.add_argument('--scene',choices=('ticket-navigation','metadata-latest','both'),default='both');raise SystemExit(run(p.parse_args()))
