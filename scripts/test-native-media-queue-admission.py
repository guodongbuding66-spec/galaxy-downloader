"""Native Tk + actual HTTP LocalBridge media-queue admission regression.
The extractor is a controlled adapter mapping synthetic public job IDs to an
owned loopback HTTP server. Real URL admission, app UI, job queue, worker
ownership, progress/pause/resume/history and Bridge remain unchanged.
No external platform or website is contacted. Not a platform-download test.
"""
from __future__ import annotations
import argparse,hashlib,json,os,subprocess,sys,tempfile,threading,time,traceback
import urllib.error,urllib.parse,urllib.request
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from pathlib import Path
import tkinter as tk
from tkinter import ttk
from PIL import ImageGrab

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'local-engine'))
from native_test_runtime import isolated_runtime, task_center_model_values

def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--screens',type=Path,required=True)
    args=ap.parse_args();evidence=args.screens.resolve();evidence.mkdir(parents=True,exist_ok=True)
    runtime=tempfile.TemporaryDirectory(prefix='galaxy-media-queue-qa-')
    os.environ.update(isolated_runtime(Path(runtime.name)/'runtime'))
    import entrypoint
    from task_center import _show_task_center
    from job_history import load_history
    from job_queue import MAX_QUEUED_MEDIA_JOBS
    from native_media_output import current_session

    sha=lambda b:hashlib.sha256(b).hexdigest()
    samples={x:(ROOT/'fixtures'/f'media-queue-{x}.mp4').read_bytes() for x in 'ABC'}
    source_hashes={'A':'154bca31b0f6738333cb34ec75e7ebbbe096bb7eed43b0bafd8f4e4f890ff752','B':'eb1968d6e3d663698b7075e8dfd4f14fc4a2ceeae2db0aa617d792511561f315','C':'e3d5ccb5bd21eee149a869a0b05daf7ea19f7b65b6d85ba709a1c9af8c258530'}
    assert {k:sha(v) for k,v in samples.items()}==source_hashes
    fixtures={k:samples[k if k in samples else 'A'] for k in ['A','B','C','F','G','H','P','R',*[f'Q{i:02d}' for i in range(MAX_QUEUED_MEDIA_JOBS)],'OVERFLOW']}
    out=entrypoint.engine.default_download_dir();out.mkdir(exist_ok=True,parents=True)
    requests=[];events=[];errors=[];request_lock=threading.Lock();release_a=threading.Event()
    release_f=threading.Event();outer_entered=threading.Event();release_outer=threading.Event()
    prestart_entered=threading.Event();release_prestart=threading.Event()
    partial_ready=threading.Event();resume_entered=threading.Event();release_resume=threading.Event()

    class Fixture(BaseHTTPRequestHandler):
        def log_message(self,*_):pass
        def do_GET(self):
            name=self.path.strip('/');assert name in fixtures
            data=fixtures[name];header=self.headers.get('Range')
            start=0 if not header else int(header.removeprefix('bytes=').removesuffix('-'))
            assert 0<=start<len(data)
            with request_lock:requests.append({'id':name,'offset':start})
            if name=='A':assert release_a.wait(25)
            if name=='F':assert release_f.wait(25)
            self.send_response(206 if header else 200)
            self.send_header('Content-Type','video/mp4');self.send_header('Content-Length',str(len(data)-start))
            if header:self.send_header('Content-Range',f'bytes {start}-{len(data)-1}/{len(data)}')
            self.end_headers();self.wfile.write(data[start:])
    server=ThreadingHTTPServer(('127.0.0.1',0),Fixture)
    threading.Thread(target=server.serve_forever,daemon=True).start()
    opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))

    class ControlledExtractor:
        def __init__(self,opts):self.opts=opts
        def __enter__(self):return self
        def __exit__(self,*_):pass
        def extract_info(self,url,download=True):
            parsed=urllib.parse.urlsplit(url)
            assert parsed.scheme=='https' and parsed.hostname=='1.1.1.1' and parsed.path.startswith('/owned-queue-fixture/')
            name=parsed.path.rsplit('/',1)[-1];assert name in fixtures and not parsed.query
            # Honor the guarded yt-dlp per-item staging directory. The fixture
            # keeps its deterministic basename, but never bypasses publication.
            template=self.opts['outtmpl']['default']
            parent=Path(str(Path(template).parent).replace('%(extractor_key)s','Generic').replace('%(id)s',name).replace('%(playlist_index|single)s','single').replace('%%','%'))
            assert '%(' not in str(parent)
            session=current_session()
            assert session is not None and session.current is not None
            assert parent.is_relative_to(session.current.directory),parent
            parent.mkdir(parents=True,exist_ok=True)
            dst=parent/(name+'.mp4');part=dst.with_suffix('.mp4.part')
            info={'extractor_key':'Generic','id':name,'title':'Owned fixture '+name,'ext':'mp4','webpage_url':url,'filepath':str(dst),'filename':str(dst)}
            if download:
                offset=part.stat().st_size if part.exists() else 0
                assert offset==0,'unexpected inherited checkpoint in new attempt'
                req=urllib.request.Request(f'http://127.0.0.1:{server.server_port}/{name}',headers={'Range':f'bytes={offset}-'} if offset else {})
                hooks=self.opts.get('progress_hooks',[])
                with opener.open(req,timeout=30) as resp:
                    if name=='P' and not partial_ready.is_set():
                        data=resp.read(512);assert data==fixtures[name][:512]
                        part.write_bytes(data)
                        for hook in hooks:hook({'status':'downloading','downloaded_bytes':len(data),'total_bytes':len(fixtures[name]),'filename':str(part)})
                        partial_ready.set()
                        assert app.cancel_event.wait(15),'pause did not signal worker'
                        for hook in hooks:hook({'status':'downloading','downloaded_bytes':len(data),'total_bytes':len(fixtures[name]),'filename':str(part)})
                        raise entrypoint.engine.DownloadCancelled('fixture paused')
                    if name=='P' and partial_ready.is_set():
                        assert offset==0;resume_entered.set()
                        assert release_resume.wait(15)
                    data=resp.read();assert len(data)==int(resp.headers['Content-Length'])
                body=(part.read_bytes() if offset else b'')+data
                assert body==fixtures[name]
                dst.write_bytes(body)
                if part.exists():part.unlink()
                for hook in hooks:hook({'status':'finished','filename':str(dst)})
                # Real yt-dlp emits a trusted MoveFiles receipt after the final
                # owned body has been written. The controlled adapter must model
                # that boundary too; a download progress hook alone is not proof.
                for hook in self.opts.get('postprocessor_hooks', []):
                    hook({'status':'started','postprocessor':'MoveFiles','info_dict':info})
                    hook({'status':'finished','postprocessor':'MoveFiles','info_dict':info})
            return info
        def prepare_filename(self,info):return info['filepath']

    entrypoint.engine.YoutubeDL=ControlledExtractor
    entrypoint.engine.external_ytdlp_path=lambda *_:None
    original_worker=entrypoint.engine.EngineWindow._run_job
    def hold_outer_finalizer(window):
        name=urllib.parse.urlsplit(window.job.source_url).path.rsplit('/',1)[-1]
        original_worker(window)
        if name=='F':
            # The base downloader has already completed, but this last outer
            # worker frame hasn't returned. It still owns the job/window.
            outer_entered.set();assert release_outer.wait(20)
    entrypoint.engine.EngineWindow._run_job=hold_outer_finalizer
    original_start=entrypoint.engine.EngineWindow.start_job
    def hold_prestart(window):
        name=urllib.parse.urlsplit(window.job.source_url).path.rsplit('/',1)[-1]
        if name=='H':
            # H has been popped, but the wrapped start_job has not yet even
            # persisted its resume record or created the worker. /status is
            # served by a separate thread while this Tk callback is blocked.
            prestart_entered.set();assert release_prestart.wait(15)
        return original_start(window)
    entrypoint.engine.EngineWindow.start_job=hold_prestart
    app=entrypoint.engine.EngineWindow(None)
    app.geometry('1366x900+10+10')
    app.report_callback_exception=lambda *exc:errors.append(str(exc[1]))
    def ui(fn,*args):
        result=[];done=threading.Event()
        def go():
            try:result.append(fn(*args))
            except BaseException as error:result.append(error)
            finally:done.set()
        app.after(0,go);assert done.wait(10),'Tk handoff timeout'
        if isinstance(result[0],BaseException):raise result[0]
        return result[0]
    def walk(w):
        yield w
        for c in w.winfo_children():yield from walk(c)
    def button(title):
        dialog=app._task_center_window
        return next((w for w in walk(dialog) if isinstance(w,tk.Button) and str(w.cget('text'))==title and w.winfo_ismapped() and str(w.cget('state'))!='disabled'),None)
    def click(title):
        wait(lambda:ui(lambda:button(title) is not None),'mapped button '+title)
        ui(lambda:button(title).invoke())
    def visible(title):
        tree=next(w for w in walk(app._task_center_window) if isinstance(w,ttk.Treeview))
        return any(title in ' '.join(map(str,task_center_model_values(tree,i))) for i in tree.get_children())
    def shot(name,title=None):
        if title:wait(lambda:ui(visible,title),'visible '+title)
        def capture():
            app.update_idletasks()
            kwargs={'xdisplay':os.environ['DISPLAY']} if sys.platform.startswith('linux') else {}
            ImageGrab.grab(**kwargs).save(evidence/(name+'.png'))
        ui(capture)
    bridge=os.environ['GALAXY_LOCAL_BRIDGE_PORT']
    def http(path,payload=None):
        raw=json.dumps(payload).encode() if payload is not None else None
        req=urllib.request.Request('http://127.0.0.1:'+bridge+path,data=raw,headers={'Content-Type':'application/json'} if raw is not None else {})
        try:
            with opener.open(req,timeout=5) as res:return res.status,json.load(res)
        except urllib.error.HTTPError as err:return err.code,json.load(err)
    def snapshot():
        _,s=http('/status');return s
    def wait(predicate,what,seconds=20):
        deadline=time.monotonic()+seconds
        while time.monotonic()<deadline:
            if predicate():return
            time.sleep(.025)
        raise AssertionError('Timed out '+what+' '+str(snapshot().get('state')))
    def order():return [r['id'] for r in requests]
    def waiting():return [r['label'] for r in snapshot()['queuedJobs']]
    def log(label,extra=None):
        s=snapshot()
        item={'event':label,'state':s['state'],'busy':s['busy'],'paused':s.get('queuePaused'),'waiting':waiting(),'requests':list(requests),'files':{p.name:sha(p.read_bytes()) for p in out.glob('*.mp4')},'extra':extra}
        events.append(item);print(json.dumps(item,ensure_ascii=False),flush=True)
    def submit(name):
        return http('/download',{'sourceUrl':'https://1.1.1.1/owned-queue-fixture/'+name,'displayTitle':'Owned fixture '+name,'includeAudio':False,'browser':'none'})
    def accepted(name,code):
        status,result=submit(name);assert (status,result['code'])==(202,code),(status,result)
        return result
    def idle():return not snapshot()['busy']
    def completed_idle(expected_order,last,*,paused_waiters=False):
        # Check monotonic facts first, then take the authoritative state sample.
        # No combining an older idle sample with a newer HTTP request.
        if order()!=expected_order or not (out/(last+'.mp4')).is_file():return False
        if not any(x.get('state')=='completed' and x.get('fileName')==last+'.mp4' for x in load_history(entrypoint.engine)):return False
        state=snapshot()
        return not state['busy'] and state['state']=='completed' and (paused_waiters or state['queueLength']==0)
    def scenario():
        try:
            accepted('A','ACCEPTED');wait(lambda:order()==['A'],'A request')
            accepted('B','QUEUED')
            ui(_show_task_center,app,entrypoint.engine);ui(lambda:app._task_center_window.geometry('1320x840+20+20'))
            click('完成后暂停');assert snapshot()['queuePaused']
            release_a.set();wait(lambda:completed_idle(['A'],'A',paused_waiters=True),'A finalized')
            assert order()==['A'] and waiting()==['Owned fixture B']
            accepted('C','QUEUED');assert order()==['A'] and waiting()==['Owned fixture B','Owned fixture C']
            assert not (out/'C.mp4').exists()
            log('paused_admission_no_overtake');shot('01-paused-B-C','Owned fixture C')
            click('继续队列');wait(lambda:completed_idle(['A','B','C'],'C'),'FIFO completion')
            log('fifo_after_resume');shot('02-fifo-completed')

            # Empty/idle pause, full queue capacity, explicit per-item cancel.
            click('完成后暂停');assert snapshot()['queuePaused'] and idle()
            for n in range(MAX_QUEUED_MEDIA_JOBS):accepted(f'Q{n:02d}','QUEUED')
            code,denial=submit('OVERFLOW');assert (code,denial['code'])==(409,'QUEUE_FULL')
            assert len(waiting())==MAX_QUEUED_MEDIA_JOBS and order()==['A','B','C'] and idle()
            log('paused_empty_full_capacity',{'denied':denial['code']});shot('03-full-paused-queue','Owned fixture Q00')
            ids=[x['id'] for x in snapshot()['queuedJobs']]
            for job_id in ids:
                code,result=http('/queue/cancel',{'jobId':job_id})
                assert (code,result['code'])==(200,'QUEUE_ITEM_CANCELLED')
            code,result=http('/queue/cancel',{'jobId':ids[0]})
            assert (code,result['code'])==(404,'QUEUE_ITEM_NOT_FOUND')
            click('继续队列');assert idle() and not waiting() and order()==['A','B','C']
            log('cancelled_waiters_never_dispatched')

            # Finalizer ownership prevents both a fresh/queued submission and
            # resume from seeing a false-free slot after running=False.
            accepted('F','ACCEPTED');wait(lambda:order()[-1]=='F','F request')
            accepted('G','QUEUED');release_f.set()
            assert outer_entered.wait(15)
            assert not app.running and snapshot()['busy'] is True
            accepted('H','QUEUED')
            assert order()==['A','B','C','F'] and waiting()==['Owned fixture G','Owned fixture H']
            assert http('/resume',{'jobId':'notactive'})[0]==409
            log('outer_finalizer_holds_slot');shot('04-finalizer-holds-G-H','Owned fixture H')
            release_outer.set()
            assert prestart_entered.wait(15),'H did not enter controlled prestart'
            prestart=snapshot()
            assert prestart['queueLength']==0 and 'H' not in order()
            observed={'busy':prestart['busy'],'queueLength':prestart['queueLength'],'requests':list(requests),'state':prestart['state'],'running':app.running}
            (evidence/'prestart-status.json').write_text(json.dumps(observed,indent=2))
            print(json.dumps({'prestart_observed':observed},ensure_ascii=False),flush=True)
            assert prestart['busy'] is True,'false free slot while H is dequeued but not yet started'
            assert http('/resume',{'jobId':'notactive'})[0]==409
            log('dequeued_prestart_reservation_holds_slot')
            release_prestart.set()
            wait(lambda:completed_idle(['A','B','C','F','G','H'],'H'),'post-finalizer FIFO')
            log('outer_finalizer_released_fifo')

            # Real Pause/Resume Bridge and checkpoint. The media guard keeps
            # the interrupted private partial but safely restarts from zero.
            # Queue and job identity must still remain stable.
            accepted('P','ACCEPTED');assert partial_ready.wait(15)
            active=snapshot()['activeJobId'];assert active
            code,result=http('/pause',{});assert (code,result['code'])==(202,'PAUSE_REQUESTED')
            wait(lambda:idle() and snapshot()['queuePaused'] and snapshot()['canResume'],'P paused')
            private_parts=list(out.parent.glob('.galaxy-media-*/attempt-*/items/Generic/P/single/P.mp4.part'))
            assert len(private_parts)==1,private_parts
            paused_part=private_parts[0]
            assert paused_part.read_bytes()==fixtures['P'][:512]
            assert not (out/'P.mp4.part').exists() and not (out/'P.mp4').exists()
            assert any(x['id']==active and x['state']=='paused' and x['resumeMode']=='restart' for x in snapshot()['resumeJobs'])
            accepted('R','QUEUED');assert order()[-1]=='P' and not (out/'R.mp4').exists()
            log('paused_active_job_holds_new_admission');shot('05-paused-checkpoint-R','Owned fixture R')
            code,result=http('/resume',{'jobId':active});assert (code,result['code'])==(202,'RESUME_STARTED')
            assert resume_entered.wait(15);assert snapshot()['activeJobId']==active
            code,result=http('/resume',{'jobId':active});assert (code,result['code'])==(409,'ENGINE_BUSY')
            assert order()[-2:]==['P','P'] and not (out/'R.mp4').exists()
            release_resume.set()
            wait(lambda:completed_idle(['A','B','C','F','G','H','P','P','R'],'R'),'P resumed then R')
            assert [x['offset'] for x in requests if x['id']=='P']==[0,0]
            assert paused_part.read_bytes()==fixtures['P'][:512]
            assert not snapshot()['queuePaused'] and not waiting() and not snapshot()['resumeJobs']
            log('one_resume_restarted_safely_then_queue');shot('06-recovery-finished')

            expected=['A','B','C','F','G','H','P','P','R']
            assert order()==expected
            paths={p.stem:p for p in out.glob('*.mp4')}
            assert set(paths)==set(expected)
            for k,p in paths.items():
                assert p.read_bytes()==fixtures[k]
                (evidence/p.name).write_bytes(p.read_bytes())
            history=load_history(entrypoint.engine)
            # Every reported successful terminal file is the corresponding
            # fixture, not a later job's last_path. No canceled checkpoint is
            # falsely recorded as completed.
            completed=[h for h in history if h.get('state')=='completed']
            assert len(completed)==8,completed
            history_summary={}
            for item in completed:
                name=urllib.parse.urlsplit(item['retryPayload']['sourceUrl']).path.rsplit('/',1)[-1]
                assert name in paths and name not in history_summary
                assert item['fileName']==name+'.mp4' and Path(item['filePath']).resolve()==paths[name].resolve()
                history_summary[name]=item['fileName']
            assert set(history_summary)==set(paths)
            assert not errors,errors
            commit=subprocess.check_output(['git','-C',str(ROOT),'rev-parse','HEAD'],text=True).strip()
            tree=subprocess.check_output(['git','-C',str(ROOT),'rev-parse','HEAD^{tree}'],text=True).strip()
            tracked_changes=subprocess.run(['git','-C',str(ROOT),'diff','--quiet','HEAD'],check=False).returncode!=0
            report={'passed':True,'commit':commit,'tree':tree,'trackedChanges':tracked_changes,'scope':__doc__,'order':requests,'successfulOutputs':{k:sha(p.read_bytes()) for k,p in paths.items()},'historyCompleted':history_summary,'events':events,'tkErrors':errors}
            (evidence/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2))
        except BaseException as error:
            errors.append(str(error));traceback.print_exc()
            release_prestart.set()
            try:shot('failure')
            except BaseException:pass
        finally:
            release_a.set();release_f.set();release_outer.set();release_prestart.set();release_resume.set()
            app.cancel_event.set()
            try:app.after(0,app.close_app)
            except Exception:pass
    threading.Thread(target=scenario,daemon=True).start()
    app.after(90000,app.close_app);app.mainloop()
    server.shutdown();server.server_close();runtime.cleanup()
    if errors:raise AssertionError(errors)
    assert (evidence/'report.json').exists()
if __name__=='__main__':main()
