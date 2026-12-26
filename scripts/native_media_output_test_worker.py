"""One actual native Galaxy process per controlled test attempt.
Loopback admission uses only a trusted internal Job; production public URL guard unchanged.
"""
from pathlib import Path
import argparse,hashlib,json,os,sys,time,threading,subprocess,shutil,traceback
from unittest.mock import patch
from PIL import ImageGrab
p=argparse.ArgumentParser()
p.add_argument('--source',type=Path,default=Path(__file__).resolve().parents[1])
p.add_argument('--runtime',type=Path,required=True)
p.add_argument('--screens','--output',dest='output',type=Path,required=True)
p.add_argument('--url',required=True)
p.add_argument('--backend',choices=('embedded','external'),required=True)
p.add_argument('--archive',action='store_true')
p.add_argument('--nfo',action='store_true')
p.add_argument('--profile-dir',default='')
p.add_argument('--profile-filename',default='')
p.add_argument('--cancel-marker',type=Path)
a=p.parse_args()
source=a.source.resolve();out=a.output.resolve();out.mkdir()
os.environ.update({'GALAXY_HOME':str(a.runtime.resolve()),'GALAXY_PORTABLE':'0'})
os.environ.update({'HTTP_PROXY':'http://127.0.0.1:9','HTTPS_PROXY':'http://127.0.0.1:9','ALL_PROXY':'http://127.0.0.1:9','http_proxy':'http://127.0.0.1:9','https_proxy':'http://127.0.0.1:9','NO_PROXY':'127.0.0.1,localhost','no_proxy':'127.0.0.1,localhost'})
sys.path[:0]=[str(source/'local-engine'),str(source/'scripts')]
import entrypoint
from job_history import load_history
engine=entrypoint.engine
from archive_policy import download_archive_path
app=engine.EngineWindow(None)
app.geometry('1200x760+5+5')
errors=[];failures=[];snapshot={};cancel_clicked=False
app.report_callback_exception=lambda *x:errors.append(str(x[1]))
app.tk.createcommand('bgerror',lambda msg:errors.append(str(msg)))
external_path=os.environ.get('GALAXY_QA_YTDLP') or shutil.which('yt-dlp')
if not external_path or not Path(external_path).is_file():
 raise RuntimeError('A real yt-dlp CLI is required: install it on PATH or set GALAXY_QA_YTDLP')
external=Path(external_path).resolve()
ffmpeg=shutil.which('ffmpeg')
def begin():
 global started
 kwargs={'include_nfo':a.nfo}
 if a.profile_dir or a.profile_filename:
  kwargs.update(download_profile_id='owned-r37',download_profile_name='测试自制文件',profile_directory=a.profile_dir,profile_filename=a.profile_filename)
 app.job=engine.Job(source_url=a.url,include_audio=False,video_quality='best',browser='none',collection_mode='single',skip_previously_downloaded=a.archive,**kwargs)
 app.start_job()
 started=time.monotonic();app.after(75,poll)
def poll():
 global snapshot,cancel_clicked
 try:
  assert time.monotonic()-started<60,app.bridge_status()
  current=app.bridge_status()
  if a.cancel_marker and a.cancel_marker.exists() and not cancel_clicked:
   cancel_clicked=True
   app.cancel_button.invoke()  # actual Tk button command, not a fake engine
  if current.get('busy') or getattr(app,'_active_resume_job_id',''):
   app.after(75,poll);return
  lst=app.last_path
  history=load_history(engine)
  snapshot={'state':current.get('state'),'progress':current.get('progress'),'detail':current.get('detail'),'outputOutcome':current.get('outputOutcome'),
    'verifiedOutputCount':current.get('verifiedOutputCount'),'reusedOutputCount':current.get('reusedOutputCount'),'verifiedItemCount':current.get('verifiedItemCount'),
    'expectedItemCount':current.get('expectedItemCount'),'lastPath':str(lst or ''),'lastPathExists':bool(lst and Path(lst).is_file()),
    'history':history[0] if history else None,'cancelClicked':cancel_clicked,
    'nfoSidecarStatus':current.get('nfoSidecarStatus'), 'nfoSidecarWarning':current.get('nfoSidecarWarning'), 'nfoSidecarSavedCount':current.get('nfoSidecarSavedCount'),
    'archiveLines':download_archive_path(engine).read_text().splitlines() if download_archive_path(engine).is_file() else []}
  recovery=getattr(app,'_media_recovery_dir',None)
  snapshot['recoveryDir']=str(recovery or '')
  snapshot['recoveryExists']=bool(recovery and Path(recovery).is_dir())
  # Exercise the real Tk open-folder button. Intercept only the OS file
  # manager subprocess, so this headless CI never launches an external app.
  if recovery and sys.platform.startswith('linux'):
   opened=[]
   with patch.object(engine.subprocess,'Popen',side_effect=lambda argv,*_args,**_kwargs:opened.append(list(argv))):
    app.folder_button.invoke()
   snapshot['folderOpenArgs']=opened
  app.update_idletasks();app.update()
  ImageGrab.grab(**({'xdisplay':os.environ['DISPLAY']} if sys.platform.startswith('linux') else {})).save(out/'terminal.png')
  if lst and Path(lst).is_file():
   # read only this test's actual output. Never external/path-returned content.
   candidate=Path(lst)
   try:
    candidate.resolve().relative_to(a.runtime.resolve())
   except ValueError:
    snapshot['pathOutsideRuntime']=True
   else:
    if not candidate.is_symlink():
     shutil.copyfile(candidate,out/'actual.mp4')
  app.after(100,app.close_app)
 except BaseException:
  failures.append(traceback.format_exc())
  app.after(50,app.close_app)
try:
 with patch.object(engine,'ffmpeg_dir',return_value=Path(ffmpeg).parent),patch.object(engine,'external_ytdlp_path',return_value=external if a.backend=='external' else None):
  app.after(100,begin);app.mainloop()
finally:
 (out/'report.json').write_text(json.dumps({'terminal':snapshot,'errors':errors,'failures':failures},ensure_ascii=False,indent=2))
 assert snapshot and not errors and not failures,(errors,failures)
