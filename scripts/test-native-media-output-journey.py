"""Linux/Xvfb actual yt-dlp + Tk process restart safety regression.
Each scenario controls only self-authored media and its own runtime under output.
Parent serves source at a stable loopback URL across independent native processes.
No external requests, public admission bypass, or source edits.
"""
from pathlib import Path
from collections import Counter
import argparse, hashlib, json, os, shutil, struct, subprocess, sys, threading, time
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from urllib.parse import urlsplit,parse_qs
p=argparse.ArgumentParser()
p.add_argument('--source',type=Path,default=Path(__file__).resolve().parents[1])
p.add_argument('--screens','--output',dest='output',type=Path,required=True)

a=p.parse_args()
if not sys.platform.startswith('linux') or not os.environ.get('DISPLAY'):
 raise RuntimeError('This actual native regression requires Linux/Xvfb DISPLAY')
source=a.source.resolve();out=a.output.resolve();out.mkdir(parents=True)
sys.path[:0]=[str(source/'local-engine'),str(source/'scripts')]
from native_test_runtime import isolated_runtime
ffmpeg=shutil.which('ffmpeg')
clips={}
for key, filter_spec in [('a','testsrc2=size=112x80:rate=8'),('b','color=color=red:size=112x80:rate=8')]:
 path=out/f'owned-{key}.mp4'
 subprocess.run([ffmpeg,'-hide_banner','-loglevel','error','-f','lavfi','-i',filter_spec,'-t','1.5','-an','-c:v','libx264','-threads','1','-y',str(path)],check=True)
 clips[key]=path.read_bytes()
def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()
def decode(path):
 if not path.is_file():return None
 data=subprocess.check_output([ffmpeg,'-nostdin','-v','error','-i',str(path),'-map','0:v:0','-pix_fmt','yuv420p','-f','rawvideo','-'],timeout=15)
 return {'sha256':hashlib.sha256(data).hexdigest(),'bytes':len(data)}
pixel={key:decode(out/f'owned-{key}.mp4') for key in clips}
assert pixel['a']['sha256'] != pixel['b']['sha256']
lock=threading.Lock();requests=[];path_counts=Counter();gate={};phase_ready=threading.Event();phase_release=threading.Event()
class Handler(BaseHTTPRequestHandler):
 def log_message(self,*_):pass
 def respond(self,body):
  parsed=urlsplit(self.path)
  assert parsed.path.endswith('/owned.mp4'),self.path
  query=parse_qs(parsed.query);kind=query.get('sample',query.get('id',['a']))[0]
  assert kind in clips
  src=clips[kind]
  start=0;end=len(src)-1
  header=self.headers.get('Range')
  if header:
   hi,lo=header.removeprefix('bytes=').split('-');start=int(hi);end=int(lo) if lo else end
  payload=src[start:end+1]
  with lock:
   path_counts[self.path,self.command]+=1
   count=path_counts[self.path,self.command]
   hold=body and gate.get('path')==self.path and count==gate.get('count')
   requests.append({'path':self.path,'method':self.command,'range':header,'bytesPromised':len(payload) if body else 0,'held':hold})
  self.send_response(206 if header else 200);self.send_header('Content-Length',str(len(payload)));self.send_header('Content-Type','video/mp4');self.send_header('Accept-Ranges','bytes')
  if header:self.send_header('Content-Range',f'bytes {start}-{end}/{len(src)}')
  self.end_headers()
  if body:
   try:
    if hold:
     self.wfile.write(payload[:1024]);self.wfile.flush();phase_ready.set()
     phase_release.wait(25)
     self.wfile.write(payload[1024:])
    else:self.wfile.write(payload)
   except (ConnectionResetError,BrokenPipeError):pass
 def do_GET(self):self.respond(True)
 def do_HEAD(self):self.respond(False)
server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
threading.Thread(target=server.serve_forever,daemon=True).start()
results=[];worker=Path(__file__).resolve().with_name('native_media_output_test_worker.py')
def files(target):
 result={}
 if not target.is_dir():return result
 for path in sorted(target.iterdir()):
  if path.is_symlink():
   result[path.name]={'symlink':os.readlink(path)}
  elif path.is_file():
   result[path.name]={'sha256':sha(path),'size':path.stat().st_size}
 return result
def run(backend,case,runtime,path,*,archive=False,trigger=None):
 target=runtime/'downloads';target.mkdir(exist_ok=True)
 case_out=out/f'{backend}-{case}'
 before=files(target);entries_before=sorted(x.name for x in target.iterdir())
 url=f'http://127.0.0.1:{server.server_port}{path}'
 cmd=[sys.executable,str(worker),'--source',str(source),'--runtime',str(runtime),'--output',str(case_out),'--url',url,'--backend',backend]
 if archive:cmd+=['--archive']
 cancel_marker=out/f'{backend}-{case}-cancel'
 if trigger=='cancel':cmd+=['--cancel-marker',str(cancel_marker)]
 with lock:
  reqstart=len(requests)
  phase_ready.clear();phase_release.clear();gate.clear()
  if trigger:
   gate.update(path=path,count=path_counts[path,'GET']+2) # actual Generic first recognition then actual download
 with (out/f'{backend}-{case}.log').open('w') as log:
  proc=subprocess.Popen(cmd,stdout=log,stderr=subprocess.STDOUT,env=os.environ.copy())
  observed_trigger=False
  stage_entries=[]
  moved=None
  if trigger:
   deadline=time.monotonic()+20
   while time.monotonic()<deadline and proc.poll() is None and not phase_ready.wait(0.1):pass
   if phase_ready.is_set():
    observed_trigger=True
    # Wait briefly for downloader's part file to appear after headers.
    until=time.monotonic()+2
    while time.monotonic()<until:
     stage_entries=[str(p.relative_to(runtime)) for p in target.rglob('*')]
     for stage in runtime.glob('.galaxy-*'):
      stage_entries.append(stage.name)
      if stage.is_dir() and not stage.is_symlink():
       stage_entries.extend(str(p.relative_to(runtime)) for p in stage.rglob('*'))
     if any(p.endswith('.part') or '.part-' in p for p in stage_entries):break
     time.sleep(.05)
    if trigger=='late-file':
     shutil.copyfile(out/'owned-b.mp4',target/'owned [owned].mp4')
    elif trigger=='replace-root':
     moved=runtime/'downloads-original'
     target.rename(moved);target.mkdir()
     (target/'replacement-user-guard.txt').write_text('Do not modify this independent authored file\n')
    elif trigger=='cancel':
     cancel_marker.write_text('trigger')
     time.sleep(1.0) # allow live Tk button to fire before release
   phase_release.set()
  try:rc=proc.wait(timeout=75)
  except subprocess.TimeoutExpired:
   proc.kill();proc.wait();raise
 if rc:
  raise RuntimeError(f'{backend}:{case} native subprocess {rc}; see {case_out}')
 report=json.loads((case_out/'report.json').read_text())
 terminal=report['terminal']
 actual=case_out/'actual.mp4'
 record={'backend':backend,'case':case,'url':url,'before':before,'after':files(target),'entriesBefore':entries_before,'entriesAfter':sorted(x.name for x in target.iterdir()),
  'terminal':terminal,'requests':requests[reqstart:],'errors':report['errors'],'failures':report['failures'],
  'triggerObserved':observed_trigger,'triggerStageEntries':stage_entries,'actualPixels':decode(actual),'actualSHA':sha(actual) if actual.is_file() else '',
  'movedRootFiles':files(moved) if moved else None}
 results.append(record);print(json.dumps(record,ensure_ascii=False),flush=True)
 return record
def path_of(backend,case):return f'/{backend}-{case}/owned.mp4?sample=a'
def new_runtime(backend,name):
 runtime=out/f'rt-{backend}-{name}';isolated_runtime(runtime);(runtime/'downloads').mkdir();return runtime
try:
 for b in ('embedded','external'):
  rt=new_runtime(b,'known')
  path=path_of(b,'known').replace('sample=a','id=a')
  first=run(b,'known-initial',rt,path)
  expected=rt/'downloads'/'owned [owned].mp4'
  assert expected.exists(),first
  first_sha=sha(expected)
  same=run(b,'known-restart-reuse',rt,path)
  # Independently restart with a corrupted local receipt proof. The
  # fixture owns this state file; the actual final media is untouched.
  receipt_path=rt/'state'/'native-media-receipts-v1.json'
  saved_receipts=receipt_path.read_bytes()
  corrupted=json.loads(saved_receipts)
  assert corrupted['records'] and all('proof' in entry for entry in corrupted['records'])
  for entry in corrupted['records']:
   entry['proof']='0'*64 if entry['proof']!='0'*64 else '1'*64
  receipt_path.write_text(json.dumps(corrupted),encoding='utf-8')
  try:
   invalid_receipt=run(b,'invalid-receipt-proof',rt,path)
  finally:
   receipt_path.write_bytes(saved_receipts)
  diff=run(b,'same-name-different-url',rt,path.replace('id=a','id=b'))
  # The next case tampers with our own previously verified file, retaining
  # its prior mtime to test whether content proof is actually checked.
  stamp=expected.stat()
  # Valid unrelated MP4 with an ISO BMFF free atom, exactly same
  # byte count as the verified output and same mtime, but wrong pixels.
  payload=(out/'owned-b.mp4').read_bytes()
  gap=stamp.st_size-len(payload)
  assert gap>=8
  payload+=struct.pack('>I4s',gap,b'free')+bytes(gap-8)
  expected.write_bytes(payload)
  os.utime(expected,ns=(stamp.st_atime_ns,stamp.st_mtime_ns))
  assert expected.stat().st_size==stamp.st_size and expected.stat().st_mtime_ns==stamp.st_mtime_ns
  assert decode(expected)==pixel['b']
  tamper=run(b,'tampered-known-file',rt,path)
  rt2=new_runtime(b,'untrusted')
  target=rt2/'downloads';expected2=target/'owned [owned].mp4'
  shutil.copyfile(out/'owned-b.mp4',expected2)
  prior=run(b,'untrusted-archive-collision',rt2,path_of(b,'untrusted'),archive=True)
  expected2.unlink()
  expected2.symlink_to('missing-user-target.mp4')
  dangling=run(b,'dangling-symlink',rt2,path_of(b,'dangling'))
  rt3=new_runtime(b,'late')
  late=run(b,'late-file-collision',rt3,path_of(b,'late'),archive=True,trigger='late-file')
  rt4=new_runtime(b,'replace')
  (rt4/'downloads'/'original-user-guard.txt').write_text('Owned original guard\n')
  moved=run(b,'directory-replaced',rt4,path_of(b,'replace'),trigger='replace-root')
  rt5=new_runtime(b,'cancel')
  cancelled=run(b,'cancel-during-transfer',rt5,path_of(b,'cancel'),archive=True,trigger='cancel')
  # Keep snapshots for independent assessment; strict assertions run after
  # all scenarios, so baseline red results aren't discarded by early stop.
finally:
 phase_release.set();server.shutdown();server.server_close()
 meta={'commit':subprocess.check_output(['git','rev-parse','HEAD'],cwd=source,text=True).strip(),
  'tree':subprocess.check_output(['git','rev-parse','HEAD^{tree}'],cwd=source,text=True).strip(),
  'owned':pixel,'cases':results}
 (out/'report.json').write_text(json.dumps(meta,ensure_ascii=False,indent=2))
 assert len(results)==20,len(results)
for b in ('embedded','external'):
 first,same,invalid_receipt,different,tamper,archive,dangling,late,replaced,cancelled=[x for x in results if x['backend']==b]
 assert first['terminal']['state']=='completed' and first['actualPixels']==pixel['a'],first
 assert same['terminal']['state']=='completed' and same['actualSHA']==first['actualSHA'] and same['before']==same['after'] and same['entriesBefore']==same['entriesAfter'],same
 for conflict in (invalid_receipt,different,tamper,archive,dangling):
  assert conflict['terminal']['state']!='completed' and conflict['before']==conflict['after'] and conflict['entriesBefore']==conflict['entriesAfter'],conflict
 assert len(invalid_receipt['requests'])>=2,invalid_receipt
 assert len(same['requests'])<=1 and same['terminal']['reusedOutputCount']==1 and '未确认远端是否更新' in same['terminal']['detail'],same
 assert not archive['terminal']['archiveLines'],archive
 assert late['triggerObserved'] and late['terminal']['state']!='completed' and not late['terminal']['archiveLines'],late
 assert late['after']['owned [owned].mp4']['sha256']==sha(out/'owned-b.mp4'),late
 assert replaced['triggerObserved'] and replaced['terminal']['state']!='completed' and list(replaced['after'])==['replacement-user-guard.txt'] and replaced['entriesAfter']==['replacement-user-guard.txt'],replaced
 assert replaced['movedRootFiles']['original-user-guard.txt']==replaced['before']['original-user-guard.txt'],replaced
 assert cancelled['triggerObserved'] and cancelled['terminal']['cancelClicked'] and cancelled['terminal']['state']=='cancelled' and not cancelled['after'] and not cancelled['entriesAfter'] and not cancelled['terminal']['archiveLines'],cancelled
 for retained in (invalid_receipt,different,tamper,archive,dangling,late,replaced,cancelled):
  terminal=retained['terminal'];recovery=Path(terminal['recoveryDir'])
  assert terminal['recoveryExists'] and recovery.name.startswith('.galaxy-media-'),retained
  assert terminal['folderOpenArgs']==[['xdg-open',str(recovery)]],retained
# Decode every complete retained conflict artifact, not just file counts.
proof=[]
for runtime in sorted(out.glob('rt-*')):
 for stage in sorted(runtime.glob('.galaxy-media-*')):
  for file in sorted(stage.rglob('*')):
   if file.is_symlink() or not file.is_file():continue
   row={'runtime':runtime.name,'stage':stage.name,'relative':str(file.relative_to(stage)),'sha256':sha(file),'size':file.stat().st_size}
   if file.suffix=='.mp4':row['pixels']=decode(file)
   proof.append(row)
(out/'stage-proof.json').write_text(json.dumps(proof,ensure_ascii=False,indent=2))
for b in ('embedded','external'):
 def pixels_for(name):
  return Counter(r['pixels']['sha256'] for r in proof if r['runtime']==f'rt-{b}-{name}' and 'pixels' in r)
 assert pixels_for('known')==Counter([pixel['a']['sha256'],pixel['a']['sha256'],pixel['b']['sha256']])
 assert pixels_for('untrusted')==Counter([pixel['a']['sha256'],pixel['a']['sha256']])
 assert pixels_for('late')==Counter([pixel['a']['sha256']])
 assert pixels_for('replace')==Counter([pixel['a']['sha256']])
 assert any(x['runtime']==f'rt-{b}-cancel' and x['relative'].endswith('.part') for x in proof)
print('20 actual native process cases passed, 14 complete retained artifacts decoded, recovery control verified')
