"""Actual Tk + yt-dlp embedded/CLI terminal receipt regression.

All media is generated here; the test extractor provides controlled local
playlist metadata to the real backends. Archive deletion applies only to this
fixture's own output, never the user download directory.
"""
from __future__ import annotations
import argparse, json, os, sys, tempfile, time, threading, shutil, subprocess, importlib.util, hashlib, traceback
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch
from PIL import ImageGrab
p=argparse.ArgumentParser();p.add_argument('--screens',type=Path,required=True);args=p.parse_args();args.source=Path(__file__).resolve().parents[1];args.output=args.screens
sys.path[:0]=[str(args.source/'local-engine'),str(args.source/'scripts')]
from native_test_runtime import isolated_runtime
ffmpeg=shutil.which('ffmpeg');ffprobe=shutil.which('ffprobe');assert ffmpeg and ffprobe
args.output.mkdir(parents=True,exist_ok=True)
# Capture actual versions so a CI-only codec/metadata difference is visible.
# No versions, runtimes or output assertions are substituted.
from yt_dlp.version import __version__ as ytdlp_version
environment={'python':sys.version,'ytDlp':ytdlp_version,
 'ffmpeg':subprocess.run([ffmpeg,'-version'],capture_output=True,text=True,check=True,timeout=10).stdout.splitlines()[0],
 'ffprobe':subprocess.run([ffprobe,'-version'],capture_output=True,text=True,check=True,timeout=10).stdout.splitlines()[0]}
with tempfile.TemporaryDirectory(prefix='galaxy-owned-output-') as d:
 root=Path(d);os.environ.update(isolated_runtime(root/'runtime'));source=root/'owned.mp4'
 subprocess.run([ffmpeg,'-v','error','-f','lavfi','-i','testsrc2=size=160x90:rate=15','-t','2','-c:v','libx264','-threads','1','-an','-y',str(source)],check=True)
 served=[]
 class Source(BaseHTTPRequestHandler):
  def log_message(self,*a):pass
  def do_GET(self):
   served.append(self.path)
   if not self.path.startswith('/asset/'): self.send_error(404);return
   data=source.read_bytes();self.send_response(200);self.send_header('Content-Length',str(len(data)));self.send_header('Content-Type','video/mp4');self.end_headers();self.wfile.write(data)
 server=ThreadingHTTPServer(('127.0.0.1',0),Source);thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start();origin=f'http://127.0.0.1:{server.server_port}'
 # Genuine extractor gives real yt-dlp locally controlled playlist metadata.
 fixture=root/'owned_fixture.py'
 fixture.write_text(f"""from yt_dlp import YoutubeDL
from yt_dlp.extractor.common import InfoExtractor
class OwnedFixtureIE(InfoExtractor):
    _VALID_URL = r'http://127\\.0\\.0\\.1:\\d+/(?P<id>[a-z0-9-]+)$'
    def _entry(self, identifier):
        return {{'id':identifier,'title':'Owned '+identifier,'url':{origin!r}+'/asset/'+identifier+'.mp4','ext':'mp4','vcodec':'avc1.64001e','acodec':'none','width':160,'height':90,'duration':2,'filesize':{source.stat().st_size},'protocol':'http'}}
    def _real_extract(self, source):
        name=self._match_id(source)
        if name.endswith('-empty'):
            return self.playlist_result([],playlist_id=name,playlist_title=name)
        if name.endswith('-collection'):
            return self.playlist_result([self._entry(name+'-1'), self._entry(name+'-2')],playlist_id=name,playlist_title=name)
        return self._entry(name)
class OwnedYDL(YoutubeDL):
    def __init__(self,options):
        super().__init__(options)
        self.add_info_extractor(OwnedFixtureIE())
    def extract_info(self,source,*args,**kwargs):
        if source.startswith({origin!r}+'/'):kwargs['ie_key']='OwnedFixture'
        return super().extract_info(source,*args,**kwargs)
""")
 spec=importlib.util.spec_from_file_location('owned_fixture',fixture);mod=importlib.util.module_from_spec(spec);sys.modules['owned_fixture']=mod;spec.loader.exec_module(mod)
 executable=root/'owned-ytdlp';executable.write_text(f"#!{sys.executable}\nimport yt_dlp\nfrom owned_fixture import OwnedYDL\nyt_dlp.YoutubeDL=OwnedYDL\nyt_dlp.main()\n");executable.chmod(0o700)
 print("importing entrypoint",flush=True)
 import entrypoint
 import desktop_extras as extras
 print("entrypoint imported",flush=True)
 from archive_policy import download_archive_path
 from job_history import load_history
 engine=entrypoint.engine;print("constructing window",flush=True);app=engine.EngineWindow(None);print("window constructed",flush=True);app.geometry('1366x900+10+10');outdir=engine.default_download_dir();reports=[];failures=[];observations=[];failure_details=[];selected_backend='embedded';pending=[];errors=[];app.report_callback_exception=lambda *e:(errors.append(str(e[1])),print("TK CALLBACK ERROR",e[1],flush=True),app.after(50,app.close_app))
 for label in ('embedded','external'):
  pending.extend([
   (label,'empty-all',label+'-empty','all',(),False,False),
   (label,'missing-selected-index',label+'-collection','selected',(1,3),False,False),
   (label,'all-two',label+'-collection','all',(),False,False),
   (label,'selected-valid',label+'-collection','selected',(1,2),False,False),
   (label,'selected-empty',label+'-collection','selected',(3,),False,False),
   (label,'existing-initial',label+'-existing','single',(),False,False),
   (label,'existing-reuse',label+'-existing','single',(),False,False),
   (label,'archive-initial',label+'-archive','single',(),True,False),
   (label,'archive-skip-existing',label+'-archive','single',(),True,False),
   (label,'archive-skip-after-delete',label+'-archive','single',(),True,True),
  ])
 current=None;started=0.0;baseline=set();before_hashes={};request_count=0;terminal_seen=None
 def next_job():
  global current,selected_backend,started,baseline,before_hashes,request_count,terminal_seen
  if not pending:app.after(100,app.close_app);return
  current=pending.pop(0);print("starting",current,flush=True);selected_backend,case,ident,mode,indices,archive,delete=current
  if delete:
   victims=[path for path in outdir.iterdir() if path.is_file() and ident in path.name]
   assert victims
   for victim in victims:victim.unlink()  # Own fixture only.
  baseline={f.name for f in outdir.iterdir() if f.is_file()};before_hashes={f.name:hashlib.sha256(f.read_bytes()).hexdigest() for f in outdir.iterdir() if f.is_file()};request_count=len(served);terminal_seen=None
  app.job=engine.Job(source_url=origin+'/'+ident,include_audio=False,video_quality='best',browser='none',collection_mode=mode,collection_items=indices,skip_previously_downloaded=archive)
  started=time.monotonic();app.start_job();app.after(100,poll)
 def poll():
  global terminal_seen
  receipt=None
  try:
   assert time.monotonic()-started<35, current
   if app.running or getattr(app,'_active_resume_job_id',''):
    app.after(100,poll);return
   if terminal_seen is None:terminal_seen=time.monotonic()
   if time.monotonic()-terminal_seen<.75:app.after(50,poll);return
   selected_backend,case,ident,mode,indices,archive,_=current
   with app._state_lock:snap={k:app._bridge_snapshot.get(k) for k in ('state','status','progress','detail','busy','outputOutcome','verifiedOutputCount','verifiedItemCount','expectedItemCount')}
   files=sorted(f.name for f in outdir.iterdir() if f.is_file())
   receipt={'backend':selected_backend,'case':case,'selectedIndices':indices,'snapshot':snap,'lastPath':str(app.last_path or ''),'lastPathExists':bool(app.last_path and app.last_path.exists()),'newFiles':sorted(set(files)-baseline),'matchingFiles':[f for f in files if ident in f],'requests':served[request_count:],'archiveEntries':download_archive_path(engine).read_text().splitlines() if download_archive_path(engine).is_file() else []}
   matching=[outdir/name for name in receipt['matchingFiles']]
   receipt['matchingHashes']={path.name:hashlib.sha256(path.read_bytes()).hexdigest() for path in matching}
   # Keep the real terminal observation BEFORE any of the assertions
   # below, not just successfully validated cases. A bare AssertionError
   # otherwise loses the exact failed candidate from the uploaded report.
   receipt['currentFileBeforeAssertions']=str(extras._current_file(app) or '')
   receipt['backendReceiptCount']=len(getattr(app,'_output_receipts',[]))
   receipt['ffprobeObservations']={}
   observations.append(receipt)
   assert snap['busy'] is False, ('terminal busy',snap)
   if case in {'empty-all','selected-empty'}:
    assert snap['state']=='failed' and snap['outputOutcome']=='no-output' and snap['progress']==0, ('empty selection receipt',snap)
    assert snap['verifiedOutputCount']==0 and not app.last_path and not receipt['newFiles'] and not receipt['requests'], ('unexpected output/request without a verified item',receipt)
    assert extras._current_file(app) is None, ('empty selection open-file action',receipt)
   elif case=='missing-selected-index':
    assert snap['state']=='failed' and snap['outputOutcome']=='partial' and snap['progress']==50, ('selected partial terminal state',snap)
    assert snap['verifiedOutputCount']==1 and snap['verifiedItemCount']==1 and snap['expectedItemCount']==2, ('selected partial counts',snap)
    assert '3' in snap['detail'] and len(receipt['newFiles'])==1 and extras._current_file(app)==app.last_path, ('selected partial missing index/new file/open action',receipt)
   elif case in {'archive-skip-existing','archive-skip-after-delete'}:
    expected='archive-skip' if selected_backend=='embedded' else 'archive-unverified'
    assert snap['state']=='failed' and snap['outputOutcome']==expected and snap['progress']==0, ('archive terminal result',expected,snap)
    assert snap['verifiedOutputCount']==0 and not app.last_path and not receipt['newFiles'] and not receipt['requests'], ('unexpected output/request without a verified item',receipt)
    if case=='archive-skip-existing':assert len(matching)==1 and receipt['matchingHashes'][matching[0].name]==before_hashes[matching[0].name], ('archive existing content changed',receipt)
    else:assert not matching, ('archive skip after delete recreated output',receipt)
   else:
    assert snap['state']=='completed' and snap['outputOutcome']=='complete' and snap['progress']==100, ('complete terminal state',snap)
    expected=2 if case in {'all-two','selected-valid'} else 1
    assert snap['verifiedOutputCount']==expected and len(matching)==expected and extras._current_file(app)==app.last_path, ('complete count/open action',expected,receipt)
    if case in {'existing-reuse','selected-valid'}:
     assert not receipt['requests'] and not receipt['newFiles'], ('verified reuse requested or created extra files',receipt)
     assert all(receipt['matchingHashes'][path.name]==before_hashes[path.name] for path in matching), ('verified reuse altered content',receipt)
   if case=='missing-selected-index' or snap['state']=='completed':
    for path in matching:
     result=subprocess.run([ffprobe,'-v','error','-show_entries','stream=codec_type,codec_name:format=duration','-of','json',str(path)],capture_output=True,text=True,check=True,timeout=10)
     info=json.loads(result.stdout)
     receipt['ffprobeObservations'][path.name]=info
     assert info['streams']==[{'codec_name':'h264','codec_type':'video'}] and abs(float(info['format']['duration'])-2)<.05, ('actual ffprobe output',path.name,info)
   history=load_history(engine)
   receipt['historyObservation']=history[:1]
   assert history and history[0]['state']==snap['state'], ('history terminal state',receipt['historyObservation'],snap)
   if snap['state']=='failed':
    assert history[0]['smartRetryable'] is False, ('unexpected smart retry',history[0])
    if snap['outputOutcome']=='partial':assert Path(history[0]['filePath'])==app.last_path, ('partial history vs actual file',history[0],str(app.last_path))
   receipt['historyState']=history[0]['state'];receipt['smartRetryable']=history[0]['smartRetryable']
   receipt['openFileVerified']=bool(extras._current_file(app));reports.append(receipt);print(json.dumps(receipt,ensure_ascii=False),flush=True)
   if case in ('empty-all','missing-selected-index','archive-skip-after-delete','archive-skip-existing','selected-empty'):
    app.update();time.sleep(.08);app.update();ImageGrab.grab(xdisplay=os.environ.get('DISPLAY')).save(args.output/f'{selected_backend}-{case}.png')
   app.after(100,next_job)
  except Exception as e:
   trace=traceback.format_exc()
   failures.append(repr(e))
   failure={'case':current,'error':repr(e),'traceback':trace,'terminalObservation':receipt}
   # Gather additional evidence after the original assertion failed. Do
   # not wait for it to become true, rewrite status, or retry downloads.
   try:
    with app._state_lock:failure['snapshotAfterFailure']={k:app._bridge_snapshot.get(k) for k in ('state','status','progress','detail','busy','outputOutcome','verifiedOutputCount','verifiedItemCount','expectedItemCount')}
    failure['historyAfterFailure']=load_history(engine)[:1]
    failure['currentFileAfterFailure']=str(extras._current_file(app) or '')
    failure['ownedFilesAfterFailure']=[f.name for f in outdir.iterdir() if f.is_file()]
    # Only this generated silent media and its own terminal output
    # files are copied. Never publish runtime state or private staging.
    fixture_artifact=args.output/'failed-owned-source.mp4'
    shutil.copyfile(source,fixture_artifact)
    failure['fixtureArtifact']={'name':fixture_artifact.name,'sha256':hashlib.sha256(fixture_artifact.read_bytes()).hexdigest()}
    copied=[]
    for index,path in enumerate(sorted(outdir.iterdir())):
     if not current or current[2] not in path.name or path.is_symlink() or not path.is_file():continue
     suffix=path.suffix if path.suffix.lower() in {'.mp4','.mkv','.webm','.mov','.m4a','.mp3','.part'} else '.bin'
     artifact=args.output/f'failed-owned-{current[0]}-{current[1]}-{index}{suffix}'
     shutil.copyfile(path,artifact)
     copied.append({'file':path.name,'artifact':artifact.name,'sha256':hashlib.sha256(artifact.read_bytes()).hexdigest()})
    failure['ownedOutputArtifacts']=copied
   except Exception as evidence_error:
    failure['artifactEvidenceError']=repr(evidence_error)
   try:
    if current:ImageGrab.grab(xdisplay=os.environ.get('DISPLAY')).save(args.output/f'{current[0]}-{current[1]}-failure.png')
   except Exception as screenshot_error:
    failure['screenshotError']=repr(screenshot_error)
   failure_details.append(failure)
   print('ACTUAL ASSERTION FAILURE',trace,flush=True)
   print('FAILURE OBSERVATION',json.dumps(failure,ensure_ascii=False,default=str),flush=True)
   app.after(100,app.close_app)
 with patch.object(engine,'YoutubeDL',mod.OwnedYDL),patch.object(engine,'ffmpeg_dir',return_value=Path(ffmpeg).parent),patch.object(engine,'external_ytdlp_path',side_effect=lambda *_: executable if selected_backend=='external' else None):
  print("entering mainloop",flush=True);app.after(100,next_job);app.mainloop();print("mainloop done",flush=True)
 server.shutdown();server.server_close();thread.join(timeout=5)
 (args.output/'receipts.json').write_text(json.dumps({'environment':environment,'cases':reports,'observationsBeforeAssertions':observations,'failureDetails':failure_details,'errors':errors,'failures':failures},ensure_ascii=False,indent=2,default=str)+'\n')
 assert not failures and not errors,(failures,errors)
 assert len(reports)==20,(len(reports),pending)
