"""Actual Tk current-task actions/status, on self-authored silent loopback media.

Real embedded yt-dlp downloads are used. Folder/file system handoffs are
captured in the isolated fixture; no actual external explorer or media access.
The only extractor/admission adapter recognizes owned loopback fixture URLs.
"""
from __future__ import annotations
import argparse
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import tkinter as tk
from unittest.mock import patch
from PIL import ImageGrab

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/'local-engine'),str(ROOT/'scripts')]
from native_test_runtime import isolated_runtime

EXPECTED_STATES=('ready','downloading','paused','completed','cancelled','partial','failed')


def main(args):
    out=args.screens.resolve();out.mkdir(parents=True,exist_ok=False)
    with tempfile.TemporaryDirectory(prefix='owned-current-actions-',dir=out.parent) as td:
        home=Path(td);os.environ.update(isolated_runtime(home/'runtime'))
        from desktop_appearance import save_mode, read_mode
        if args.theme=='light':save_mode('light')
        assert read_mode()==args.theme
        original=tk.Tk.__init__
        def scaled(widget,*a,**kw):
            original(widget,*a,**kw);widget.tk.call('tk','scaling',args.tk_scale)
        tk.Tk.__init__=scaled
        from yt_dlp import YoutubeDL as RealYDL
        from yt_dlp.extractor.common import InfoExtractor
        ffmpeg=shutil.which('ffmpeg');assert ffmpeg,'actual local FFmpeg fixture generator required'
        video=home/'owned.mp4'
        subprocess.run([ffmpeg,'-nostdin','-hide_banner','-loglevel','error','-f','lavfi',
            '-i','testsrc2=size=320x180:rate=24','-t','5','-an','-c:v','libx264','-preset','ultrafast',
            '-crf','18','-threads','1','-y',str(video)],check=True,timeout=20)
        body=video.read_bytes();source_hash=hashlib.sha256(body).hexdigest()
        def frame_sha(path):
            result=subprocess.check_output([ffmpeg,'-nostdin','-v','error','-i',str(path),'-map','0:v:0','-pix_fmt','yuv420p','-f','rawvideo','-'],timeout=20)
            return hashlib.sha256(result).hexdigest()
        source_frames=frame_sha(video)
        requests=[]
        class Handler(BaseHTTPRequestHandler):
            def log_message(self,*_):pass
            def do_GET(self):
                requests.append((self.path,self.headers.get('Range')))
                if self.path=='/asset/missing.mp4':
                    self.send_error(404);return
                if not self.path.startswith('/asset/'):
                    self.send_error(404);return
                self.send_response(200);self.send_header('Content-Type','video/mp4')
                self.send_header('Content-Length',str(len(body)));self.end_headers()
                slow=self.path in ('/asset/transfer.mp4','/asset/cancel.mp4')
                try:
                    for i in range(0,len(body),4096):
                        self.wfile.write(body[i:i+4096]);self.wfile.flush()
                        if slow:time.sleep(.045)
                except (BrokenPipeError,OSError):pass
        server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
        server_thread=threading.Thread(target=server.serve_forever,daemon=True);server_thread.start()
        origin=f'http://127.0.0.1:{server.server_port}'
        approved={origin+'/'+name for name in ('transfer','cancel','partial-collection','missing')}
        class FixtureIE(InfoExtractor):
            _VALID_URL=r'http://127\.0\.0\.1:\d+/(?P<id>[a-z0-9-]+)$'
            def entry(self,identity):
                return {'id':identity,'title':'Owned '+identity,'duration':5,'url':origin+'/asset/'+identity+'.mp4',
                        'ext':'mp4','width':320,'height':180,'vcodec':'avc1.64001e','acodec':'none','filesize':len(body),'protocol':'http'}
            def _real_extract(self,url):
                assert url in approved
                identity=self._match_id(url)
                if identity=='partial-collection':
                    return self.playlist_result([self.entry('partial-one'),self.entry('partial-two')],playlist_id=identity,playlist_title=identity)
                return self.entry(identity)
        class FixtureYDL(RealYDL):
            def __init__(self,options):
                super().__init__(options);self.add_info_extractor(FixtureIE())
            def extract_info(self,url,*a,**kw):
                if url in approved:kw['ie_key']='Fixture'
                return super().extract_info(url,*a,**kw)
        import entrypoint
        import desktop_extras as extras
        import desktop_ui as ui
        from desktop_design_tokens import COLOR
        from media_policy import aria2c_available
        engine=entrypoint.engine
        # Actual discovered components, not a status payload fabricated by
        # the fixture. User-managed tools and external installation untouched.
        facts={'ffmpeg':engine.ffmpeg_dir() is not None,
               'externalYtdlp':engine.external_ytdlp_path(engine.app_dir()) is not None,
               'embeddedYtdlp':callable(engine.YoutubeDL),'aria2':aria2c_available(engine)}
        app=engine.EngineWindow(None)
        app.geometry(args.geometry+'+10+10')
        pointer_mod=runpy.run_path(str(ROOT/'scripts/test-native-media-cleanup-batch-ui.py'))
        transfer_mod=runpy.run_path(str(ROOT/'scripts/test-native-transfer-presentation.py'))
        Pointer=pointer_mod['Pointer'];fully_visible=pointer_mod['fully_visible'];descendants=pointer_mod['descendants'];bounds=pointer_mod['bounds']
        reveal=transfer_mod['reveal'];screen=transfer_mod['screen']
        pointer=Pointer();errors=[];failures=[];rows=[];screens=[]
        app.report_callback_exception=lambda *exc:errors.append(str(exc[1]))
        app.tk.createcommand('bgerror',lambda msg:errors.append(str(msg)))
        report={'theme':args.theme,'geometry':args.geometry,'tkScale':float(app.tk.call('tk','scaling')),
                'componentFacts':facts,'states':rows,'screens':screens,'errors':errors,'requests':requests,
                'sourceSHA256':source_hash,'sourceFramesSHA256':source_frames,'checks':{}}
        checks=report['checks']
        controls={'cancel':app.cancel_button,'details':app._job_detail_button,'folder':app.folder_button,'file':app._open_file_button}
        action_parent=app.cancel_button.master
        identity={k:(str(w),str(w.cget('command'))) for k,w in controls.items()}
        real_popen=subprocess.Popen
        folder_handoffs=[];file_handoffs=[];detail_windows=[]
        def settle(seconds=.10):
            end=time.monotonic()+seconds
            while time.monotonic()<end:app.update();time.sleep(.01)
        def hit(w):
            reveal(app,w);settle(.10);return fully_visible(w,w.winfo_toplevel())
        def click(w):
            assert hit(w),(str(w),bounds(w))
            w.focus_force();settle(.05);pointer.click(w);settle(.12)
        def snap(name):
            path=out/(name+'.png');screen(app,path);screens.append(path.name)
        def actual_state():
            return app.bridge_status()
        def wait(pred,timeout=25):
            end=time.monotonic()+timeout
            while time.monotonic()<end:
                app.update();time.sleep(.025)
                if pred():return
            raise AssertionError(('actual state timeout',actual_state()))
        def begin(name,collection=False):
            app.job=engine.Job(source_url=origin+'/'+name,include_audio=False,video_quality='best',browser='none',
                collection_mode='selected' if collection else 'single',collection_items=(1,3) if collection else ())
            app.start_job()
        def settled(state):
            return actual_state().get('state')==state and not app.running
        def measure(w):
            visible=hit(w)
            return {'identity':str(w),'command':str(w.cget('command')),'text':str(w.cget('text')),
                    'state':str(w.cget('state')),'kind':str(getattr(w,'_kind','')),
                    'bg':str(w.cget('bg')),'fg':str(w.cget('fg')),'rect':bounds(w),
                    'width':w.winfo_width(),'height':w.winfo_height(),'reqWidth':w.winfo_reqwidth(),
                    'reqHeight':w.winfo_reqheight(),'rowY':w.winfo_y(),'colX':w.winfo_x(),'hit':visible}
        def capture(name):
            status=actual_state()
            if name=='partial':
                assert status['state']=='failed' and status.get('outputOutcome')=='partial'
            else:assert status['state']==name,(name,status)
            items={k:measure(w) for k,w in controls.items()}
            # Position relative to the common action frame is invariant
            # under scrolling to reveal any individual button.
            rows_used=len({v['rowY'] for v in items.values()})
            needed=sum(v['reqWidth'] for v in items.values())+3*7
            framewidth=action_parent.winfo_width()
            expected_rows=1 if needed<=framewidth else 2
            main=action_parent.master;slaves=main.pack_slaves()
            current=app._galaxy_transfer_presentation.current
            attached=current in slaves and action_parent in slaves and slaves.index(action_parent)==slaves.index(current)+1
            enabled={k:v['state']!='disabled' for k,v in items.items()}
            completed=name=='completed';partial=name=='partial';active=name=='downloading'
            expected={'cancel':active,'details':True,'folder':True,'file':completed or partial}
            checks[f'{name}AllActionsReachable']=all(v['hit'] and v['height']>=44 and v['width']>=44 and v['height']>=v['reqHeight']-2 and v['width']>=v['reqWidth']-2 for v in items.values())
            checks[f'{name}Semantics']=enabled==expected
            checks[f'{name}StableActionIdentity']=all((v['identity'],v['command'])==identity[k] for k,v in items.items())
            checks[f'{name}CompactLayout']=attached and rows_used==expected_rows and (rows_used!=1 or all(v['width']<=v['reqWidth']+4 for v in items.values()))
            primary=[k for k,v in items.items() if v['kind']=='primary' and enabled[k]]
            checks[f'{name}ContextualEmphasis']=primary==(['file'] if completed else []) and (not active or items['cancel']['bg']==COLOR['button_danger']) and (not partial or '已完成' in items['file']['text'])
            # Screenshot the actual status and current action frame after
            # revealing it. Each individual hit is independently proven.
            reveal(app,action_parent);settle(.13);snap(name+'-actions')
            output=app.last_path
            verified=None
            if completed or partial:
                assert output and output.is_file() and status.get('verifiedOutputCount')==1
                assert frame_sha(output)==source_frames
                verified={'bytes':output.stat().st_size,'sha256':hashlib.sha256(output.read_bytes()).hexdigest(),'framesSHA256':frame_sha(output)}
                checks[f'{name}VerifiedFile']=verified['framesSHA256']==source_frames
            else:
                checks[f'{name}NoOpenableOutput']=extras._current_file(app) is None
            row={'case':name,'bridgeState':status['state'],'outputOutcome':status.get('outputOutcome'),
                 'verifiedOutputCount':status.get('verifiedOutputCount'),'busy':bool(status.get('busy')),
                 'rowCount':rows_used,'expectedRows':expected_rows,'neededWidth':needed,'frameWidth':framewidth,
                 'frameHeight':action_parent.winfo_height(),'attached':attached,'actions':items,'primaryEnabled':primary,'verified':verified}
            rows.append(row);print(json.dumps({'case':name,'rowCount':rows_used,'expectedRows':expected_rows,'attached':attached,'enabled':enabled,'primary':primary},ensure_ascii=False),flush=True)
        def folder_action(name):
            def intercept(argv,*a,**kw):
                if isinstance(argv,(list,tuple)) and argv and argv[0]=='xdg-open':
                    folder_handoffs.append((name,Path(argv[1])));return None
                return real_popen(argv,*a,**kw)
            n=len(folder_handoffs)
            with patch.object(engine.subprocess,'Popen',side_effect=intercept):click(controls['folder'])
            checks[f'{name}FolderHandoff']=len(folder_handoffs)==n+1 and folder_handoffs[-1][1].resolve().is_relative_to(home.resolve())
        def details_action(name):
            prev=set(str(w) for w in app.winfo_children() if isinstance(w,tk.Toplevel))
            click(controls['details'])
            matches=[w for w in app.winfo_children() if isinstance(w,tk.Toplevel) and str(w) not in prev and '任务详情' in w.title()]
            checks[f'{name}DetailsOpened']=len(matches)==1 and bool(matches[0].winfo_exists())
            if matches:
                w=matches[0];detail_windows.append(name);w.focus_force();settle(.08);pointer.key('Escape');settle(.15)
                # The scope is the existing task-details action. Avoid
                # falsely claiming its internal close if a legacy dialog
                # requires destruction after the actual opening probe.
                if w.winfo_exists():w.destroy();settle(.08)
        def file_action(name):
            n=len(file_handoffs);path=app.last_path;w=controls['file']
            assert hit(w)
            w.focus_force();settle(.10)
            before=bounds(w);x0,y0,x1,y1=before;x=(x0+x1)//2;y=(y0+y1)//2
            with patch.object(extras,'_open_path',side_effect=lambda p,**_:file_handoffs.append((name,Path(p)))):
                # Native hover and pressed feedback with real pointer, no
                # layout movement or synthetic direct command invocation.
                assert pointer.xtst.XTestFakeMotionEvent(pointer.d,-1,x,y,0)
                pointer.x11.XSync(pointer.d,0);settle(.08)
                hover=str(w.cget('bg'))
                assert pointer.xtst.XTestFakeButtonEvent(pointer.d,1,1,0)
                pointer.x11.XSync(pointer.d,0);settle(.08)
                pressed={'fill':str(w.cget('bg')),'relief':str(w.cget('relief')),'rect':bounds(w)}
                snap(name+'-file-pressed')
                assert pointer.xtst.XTestFakeButtonEvent(pointer.d,1,0,0)
                pointer.x11.XSync(pointer.d,0);settle(.15)
            checks[f'{name}FileHandoff']=len(file_handoffs)==n+1 and file_handoffs[-1][1]==path
            checks[f'{name}NativeFeedback']=hover==w._hover and pressed['fill']==w._hover and pressed['relief']=='sunken' and pressed['rect']==before and bounds(w)==before
            report.setdefault('nativeFeedback',{})[name]={'hover':hover,'pressed':pressed,'before':before}
        def disabled_file_action(name):
            # Actual disabled button must not dispatch even if a user clicks
            # it or stale path metadata remains in a terminal receipt.
            n=len(file_handoffs);w=controls['file']
            with patch.object(extras,'_open_path',side_effect=lambda p,**_:file_handoffs.append((name,Path(p)))), patch.object(extras.messagebox,'showinfo') as info:
                click(w)
            return len(file_handoffs)==n and not info.called and str(w.cget('state'))=='disabled'
        def check_missing_completed_file():
            path=app.last_path;assert path and path.is_file()
            held=home/'owned-held.mp4';path.rename(held)
            try:
                wait(lambda:str(controls['file'].cget('state'))=='disabled')
                settle(.20)
                checks['deletedOutputNotActionable']=disabled_file_action('temporarily-missing') and extras._current_file(app) is None and controls['file']._kind=='secondary'
                reveal(app,action_parent);settle(.12);snap('completed-file-missing')
            finally:
                held.rename(path)
            wait(lambda:str(controls['file'].cget('state'))!='disabled')
            # Restore the very same verified fixture bytes, not an unrelated
            # same-name response. R37 protects file creation separately.
            settle(.25)
            checks['restoredVerifiedOutputActionable']=(extras._current_file(app)==path and frame_sha(path)==source_frames and controls['file']._kind=='primary')
        def component_check():
            title=next(w for w in descendants(app) if isinstance(w,tk.Label) and w.cget('text')=='本机组件')
            box=title.master;reveal(app,box);settle(.10)
            labels=[str(w.cget('text')) for w in descendants(box) if isinstance(w,tk.Label) and w.cget('text')]
            report['componentLabels']=labels
            presentation=getattr(app,'_galaxy_component_status',None)
            if presentation is None:
                checks['componentTruthfulText']=False
                checks['componentTextFits']=False
            else:
                expected={
                    'ffmpeg':('FFmpeg','已检测到' if facts['ffmpeg'] else '未检测到'),
                    'externalYtdlp':('yt-dlp（外部）','已检测到' if facts['externalYtdlp'] else '未检测到'),
                    'embeddedYtdlp':('内置引擎','可用' if facts['embeddedYtdlp'] else '不可用'),
                    'aria2':('aria2（可选）','已检测到' if facts['aria2'] else '未检测到'),
                }
                observed={}
                for key,row in presentation.rows.items():
                    reveal(app,row.row);settle(.11)
                    observed[key]={'name':row.name.cget('text'),'status':row.status.cget('text'),
                        'nameWidth':row.name.winfo_width(),'nameRequired':row.name.winfo_reqwidth(),
                        'statusWidth':row.status.winfo_width(),'statusRequired':row.status.winfo_reqwidth(),
                        'visible':fully_visible(row.name,app) and fully_visible(row.status,app)}
                report['componentRows']=observed
                checks['componentTruthfulText']=set(observed)==set(expected) and all((observed[k]['name'],observed[k]['status'])==expected[k] for k in expected)
                checks['componentTextFits']=all(row['visible'] and row['nameRequired']<=row['nameWidth']+2 and row['statusRequired']<=row['statusWidth']+2 for row in observed.values())
            snap('components')
        def finish():
            report['folderHandoffs']=[{'case':name,'insideOwnedFixture':path.resolve().is_relative_to(home.resolve())} for name,path in folder_handoffs]
            report['fileHandoffs']=[{'case':name,'insideOwnedFixture':path.resolve().is_relative_to(home.resolve())} for name,path in file_handoffs]
            report['detailsOpened']=detail_windows
            checks['noCallbackErrors']=not errors
            report['failures']=failures
            report['result']='PASS' if all(checks.values()) and not failures and not errors else 'FAIL'
            (out/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf8')
            print('RESULT',report['result'],len(checks),[k for k,v in checks.items() if not v],failures,flush=True)
            app.after(20,app.quit)
        def sequence():
            try:
                settle(.25)
                capture('ready');checks['readyDisabledFileNoDispatch']=disabled_file_action('ready');folder_action('ready');details_action('ready');component_check()
                begin('transfer')
                wait(lambda:actual_state()['state']=='downloading' and app._galaxy_status_display_var.get()=='正在下载')
                capture('downloading');folder_action('downloading')
                assert app.pause_active_job()
                wait(lambda:settled('paused') and actual_state().get('canResume'))
                capture('paused');details_action('paused')
                assert app.resume_job()
                wait(lambda:settled('completed'))
                settle(.25);capture('completed');file_action('completed');folder_action('completed');details_action('completed');check_missing_completed_file()
                begin('cancel')
                wait(lambda:actual_state()['state']=='downloading')
                click(controls['cancel'])
                wait(lambda:settled('cancelled'))
                settle(.20);capture('cancelled');checks['cancelledDisabledFileNoDispatch']=disabled_file_action('cancelled')
                begin('partial-collection',True)
                wait(lambda:settled('failed') and actual_state().get('outputOutcome')=='partial')
                settle(.25);capture('partial');file_action('partial');folder_action('partial');details_action('partial')
                begin('missing')
                wait(lambda:settled('failed'))
                settle(.25);capture('failed');checks['failedDisabledFileNoDispatch']=disabled_file_action('failed');folder_action('failed');details_action('failed')
                checks['allActualStates']=tuple(r['case'] for r in rows)==EXPECTED_STATES
                checks['ownedOnlyMedia']=all(path.startswith('/asset/') for path,_ in requests)
                checks['actualTransportEvidence']=any(path=='/asset/transfer.mp4' for path,_ in requests) and any(path=='/asset/missing.mp4' for path,_ in requests) and any(path=='/asset/partial-one.mp4' for path,_ in requests)
            except Exception as exc:
                failures.append(repr(exc));app.cancel_event.set()
                try:snap('failure')
                except Exception:pass
            finally:finish()
        real_validate=engine._validated_source_url
        import pause_resume_policy
        real_dormant=pause_resume_policy._valid_dormant_source
        def fixture_dormant_only(value):
            return (isinstance(value,str) and value in approved) or real_dormant(value)
        assert all(not real_dormant(value) for value in approved)
        assert all(fixture_dormant_only(value) for value in approved)
        assert not fixture_dormant_only(origin+"/unapproved")
        assert not fixture_dormant_only("http://127.0.0.1:1/")
        try:
            with patch.object(engine,'YoutubeDL',FixtureYDL),patch.object(engine,'external_ytdlp_path',return_value=None),patch.object(
                engine,'_validated_source_url',side_effect=lambda url:url if url in approved else real_validate(url)), patch.object(pause_resume_policy,'_valid_dormant_source',side_effect=fixture_dormant_only):
                app.after(300,sequence);app.mainloop()
        finally:
            pointer.close();app.cancel_event.set()
            if app.winfo_exists():app.destroy()
            server.shutdown();server.server_close();server_thread.join(timeout=2)
        assert report['result']=='PASS',([k for k,v in checks.items() if not v],failures,errors)

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--screens',type=Path,required=True)
    p.add_argument('--theme',choices=('dark','light'),required=True);p.add_argument('--tk-scale',type=float,required=True)
    p.add_argument('--geometry',choices=('1366x900','1020x720','920x560'),required=True);main(p.parse_args())
