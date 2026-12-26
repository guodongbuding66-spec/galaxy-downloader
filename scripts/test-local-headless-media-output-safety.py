"""Permanent real production headless HTTP output-safety regression.
Exactly allowlisted fixture loopback URLs are injected only in test process.
No production URL safety changes, no external services, no user-owned files modified.
"""
from pathlib import Path
from collections import Counter
import argparse,hashlib,json,os,queue,shutil,subprocess,sys,threading,time
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from urllib.parse import urlsplit,parse_qs
from urllib.request import Request,urlopen
from urllib.error import HTTPError
from unittest.mock import patch
p=argparse.ArgumentParser();p.add_argument('--source',type=Path,default=Path(__file__).resolve().parents[1]);p.add_argument('--screens','--output',dest='output',type=Path,required=True);a=p.parse_args()
source=a.source.resolve();out=a.output.resolve();out.mkdir(parents=True)
sys.path[:0]=[str(source/'local-engine'),str(source/'scripts')]
from native_test_runtime import isolated_runtime
os.environ.update(isolated_runtime(out/'private-runtime'))
(out/'home').mkdir()
os.environ['HOME']=str(out/'home')
for key in ('HTTP_PROXY','HTTPS_PROXY','ALL_PROXY','http_proxy','https_proxy','all_proxy'):
 os.environ[key]='http://127.0.0.1:9'
os.environ['NO_PROXY']=os.environ['no_proxy']='127.0.0.1,localhost'
import headless_service as hs
from headless_api import GalaxyApiServer
from headless_media_api import HeadlessMediaApi,HeadlessMediaContext
from headless_output_tracking import new_output_tracking_id,tracked_output_paths,clear_output_tracking
from url_policy import validated_public_http_url
from yt_dlp.version import __version__ as ytdlp_version
ffmpeg=shutil.which('ffmpeg')
clips={}
for k,f in [('A','testsrc2=size=112x80:rate=8'),('B','color=red:size=112x80:rate=8'),('C','testsrc2=size=112x80:rate=8,hue=h=90')]:
 path=out/f'owned-{k}.mp4'
 subprocess.run([ffmpeg,'-hide_banner','-loglevel','error','-f','lavfi','-i',f,'-t','1.5','-an','-c:v','libx264','-threads','1','-y',str(path)],check=True)
 clips[k]=path.read_bytes()
def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()
def pixel_digest(path):
 try:
  data=subprocess.check_output([ffmpeg,'-nostdin','-v','error','-i',str(path),'-map','0:v:0','-pix_fmt','yuv420p','-f','rawvideo','-'],timeout=10,stderr=subprocess.PIPE)
  return {'sha256':hashlib.sha256(data).hexdigest(),'bytes':len(data)}
 except (subprocess.CalledProcessError,OSError,subprocess.TimeoutExpired):return None
pixels={k:pixel_digest(out/f'owned-{k}.mp4') for k in clips}
assert pixels['A']!=pixels['B']
allowed=set();requests=[];counter=Counter();lock=threading.Lock()
held=threading.Event();release=threading.Event();gate={}
html=b'<!doctype html><html><head><title>Owned Collection</title></head><body><video controls src="/collection/one.mp4"></video><video controls src="/collection/two.mp4"></video></body></html>'
class Fixture(BaseHTTPRequestHandler):
 def log_message(self,*_):pass
 def content(self,body=True):
  parsed=urlsplit(self.path)
  if parsed.path=='/empty.html':
   payload=b'<!doctype html><p>Owned empty collection fixture</p>';ctype='text/html; charset=utf-8'
  elif parsed.path.endswith('.html'):
   payload=html;ctype='text/html; charset=utf-8'
  else:
   assert parsed.path.endswith('.mp4'),self.path
   kind=parse_qs(parsed.query).get('sample',['B' if parsed.path.endswith('/two.mp4') else 'A'])[0]
   assert kind in clips
   payload=clips[kind];ctype='video/mp4'
  header=self.headers.get('Range');start=0;end=len(payload)-1;total=len(payload)
  if header:
   x,y=header.removeprefix('bytes=').split('-');start=int(x);end=int(y) if y else end
  data=payload[start:end+1]
  with lock:
   counter[self.path,self.command]+=1
   hold=body and gate.get('path')==self.path and gate.get('count')==counter[self.path,self.command]
   requests.append({'path':self.path,'method':self.command,'range':header,'bytesPromised':len(data) if body else 0,'held':hold,'mediaSha':hashlib.sha256(payload).hexdigest()})
  self.send_response(206 if header else 200);self.send_header('Content-Type',ctype);self.send_header('Content-Length',str(len(data)));self.send_header('Accept-Ranges','bytes')
  if header:self.send_header('Content-Range',f'bytes {start}-{end}/{total}')
  self.end_headers()
  if body:
   try:
    if hold:
     self.wfile.write(data[:1024]);self.wfile.flush();held.set();release.wait(25)
     self.wfile.write(data[1024:])
    else:self.wfile.write(data)
   except (BrokenPipeError,ConnectionResetError,OSError):pass
 def do_GET(self):self.content()
 def do_HEAD(self):self.content(False)
fixture_server=ThreadingHTTPServer(('127.0.0.1',0),Fixture)
threading.Thread(target=fixture_server.serve_forever,daemon=True).start()
base=f'http://127.0.0.1:{fixture_server.server_port}'
def url(path):
 value=base+path;allowed.add(value);return value
def test_validate(value):
 return value if value in allowed else validated_public_http_url(value)
TOKEN='owned-headless-output-fixture-authorization-token'
def api(base,path,method='GET',body=None,auth=True,origin=None):
 headers={'Authorization':'Bearer '+TOKEN} if auth else {}
 if origin:headers['Origin']=origin
 if body is not None:headers['Content-Type']='application/json'
 req=Request(base+path,data=json.dumps(body).encode() if body is not None else None,headers=headers,method=method)
 try:
  with urlopen(req,timeout=7) as response:return response.status,json.loads(response.read())
 except HTTPError as exc:
  with exc:return exc.code,json.loads(exc.read())
def file_state(root):
 entries={}
 if not root.is_dir():return entries
 for path in sorted(root.rglob('*')):
  if path.is_symlink():entries[str(path.relative_to(root))]={'symlink':os.readlink(path)}
  elif path.is_file():
   row={'sha256':sha(path),'bytes':path.stat().st_size}
   if path.suffix=='.mp4':row['pixels']=pixel_digest(path)
   entries[str(path.relative_to(root))]=row
 return entries
class Case:
 def __init__(self,name):
  self.path=out/name;self.path.mkdir()
  self.root=self.path/'downloads';self.root.mkdir()
  state=self.path/'state';state.mkdir();program=self.path/'program';program.mkdir()
  self.runtime=hs.HeadlessRuntime(self.root,max_queue_size=4)
  media=HeadlessMediaApi(self.root,context=HeadlessMediaContext(program,state,self.root))
  self.server=GalaxyApiServer(('127.0.0.1',0),self.runtime,TOKEN,'127.0.0.1',media)
  self.thread=threading.Thread(target=self.server.serve_forever,daemon=True);self.thread.start()
  self.base=f'http://127.0.0.1:{self.server.server_port}'
  self.sub,self.channel=self.runtime.events.subscribe()
 def close(self):
  release.set();self.runtime.events.unsubscribe(self.sub)
  self.runtime.stop();self.server.shutdown();self.server.server_close();self.thread.join(3)
 def __enter__(self):return self
 def __exit__(self,*_):self.close()
 def job(self,job):
  code,p=api(self.base,f'/v1/jobs/{job}');assert code==200,p
  return p['job']
 def submit(self,source_url,**opts):
  track_id=new_output_tracking_id()
  code,p=api(self.base,'/v1/download','POST',{'sourceUrl':source_url,'includeAudio':False,'_outputTrackingId':track_id,**opts})
  assert code==202,p
  return p['job']['id'],track_id,p
 def wait_until(self,job,deadline=30):
  until=time.monotonic()+deadline;states=[]
  while time.monotonic()<until:
   record=self.job(job)
   key=(record['state'],record['progress'],record['fileName'])
   if not states or states[-1]!=key:states.append(key)
   if record['state'] in hs.TERMINAL_STATES:
    return record,states
   time.sleep(.05)
  raise AssertionError(f'job timeout: {record}')
 def events(self,job):
  events=[]
  while True:
   try:event=self.channel.get_nowait()
   except queue.Empty:break
   if event.get('job',{}).get('id')==job:events.append(event)
  return events
results=[]
def run(c,name,path,*,opts=None,trigger=None):
 before=file_state(c.root);entries_before=sorted(x.name for x in c.root.iterdir());initial=len(requests)
 with lock:
  gate.clear();held.clear();release.clear()
  if trigger:gate.update(path=path,count=counter[path,'GET']+2)
 source_url=url(path);job,track_id,accepted=c.submit(source_url,**(opts or {}))
 moved=None;cancel_receipt=None;observed=False;stage_entries=[]
 try:
  if trigger:
   until=time.monotonic()+20
   while time.monotonic()<until and not held.wait(.05):
    if c.job(job)['state'] in hs.TERMINAL_STATES:break
   observed=held.is_set()
   assert observed,(name,c.job(job),requests[initial:])
   end=time.monotonic()+2
   while time.monotonic()<end:
    stage_entries=[str(p.relative_to(c.path)) for p in c.root.rglob('*')]
    for stage in c.path.glob('.galaxy-*'):
     stage_entries.append(stage.name)
     if stage.is_dir() and not stage.is_symlink():
      stage_entries.extend(str(p.relative_to(c.path)) for p in stage.rglob('*'))
    if any(p.endswith('.part') for p in stage_entries):break
    time.sleep(.05)
   if trigger=='late':
    shutil.copyfile(out/'owned-B.mp4',c.root/'owned [owned].mp4')
   elif trigger=='replace':
    moved=c.path/'downloads-original'
    c.root.rename(moved);c.root.mkdir()
    (c.root/'replacement-user-guard.txt').write_text('Owned replacement guard\n')
   elif trigger=='cancel':
    code,cancel_receipt=api(c.base,f'/v1/jobs/{job}/cancel','POST')
    assert code==200,cancel_receipt
   release.set()
  terminal,states=c.wait_until(job)
  files=file_state(c.root)
  recovery_name=terminal.get('recoveryDirectoryName') or ''
  retained={}
  if recovery_name:
   assert recovery_name.startswith('.galaxy-media-') and '/' not in recovery_name and chr(92) not in recovery_name,recovery_name
   recovery=c.path/recovery_name
   assert recovery.is_dir() and not recovery.is_symlink(),recovery
   retained=file_state(recovery)
   # Evidence copies are owned generated clips only, never state/credentials.
   for index,relative in enumerate(key for key in retained if key.endswith('.mp4')):
    clip=recovery/relative
    if clip.is_file() and not clip.is_symlink():
     suffix='' if index==0 else f'-{index+1}'
     shutil.copyfile(clip,out/f'{name}{suffix}-retained-actual.mp4')
  listed=api(c.base,'/v1/jobs')[1]
  current=api(c.base,'/v1/status')[1]
  returned=terminal.get('fileName') or ''
  reported=c.root/returned if returned else None
  tracks=[]
  for fp in tracked_output_paths(track_id,existing_only=False):
   tracks.append({'path':str(fp),'exists':fp.is_file(),'sha256':sha(fp) if fp.is_file() and not fp.is_symlink() else None})
  events=c.events(job)
  public=json.dumps({'accepted':accepted,'terminal':terminal,'jobs':listed,'status':current,'events':events},ensure_ascii=False)
  assert str(out) not in public and source_url not in public and TOKEN not in public,public
  for path in tracks:
   rel=Path(path['path']).relative_to(c.root)
   assert path['exists'] and str(rel) in files and files[str(rel)]['sha256']==path['sha256'],path
  item={'case':name,'sourceUrl':source_url,'options':opts or {},'accepted':accepted,'terminal':terminal,
    'polledStates':states,'events':events,'jobs':listed,'status':current,'before':before,'after':files,'retainedStage':retained,
    'entriesBefore':entries_before,'entriesAfter':sorted(x.name for x in c.root.iterdir()),'reportedPathExists':bool(reported and reported.is_file()),'reportedPixels':pixel_digest(reported) if reported and reported.is_file() else None,
    'tracking':tracks,'requests':requests[initial:],'triggerObserved':observed,'triggerStageEntries':stage_entries,
    'cancelReceipt':cancel_receipt,'movedRootFiles':file_state(moved) if moved else None}
  if reported and reported.is_file() and not reported.is_symlink():
   try:reported.resolve().relative_to(c.root.resolve())
   except ValueError:pass
   else:shutil.copyfile(reported,out/f'{name}-actual.mp4')
  results.append(item);print(json.dumps(item,ensure_ascii=False),flush=True)
  return item
 finally:
  clear_output_tracking(track_id)
  release.set()
try:
 with Case('known') as c:
  denied=api(c.base,'/v1/download','POST',{'sourceUrl':base+'/known/owned.mp4?sample=A'})
  bad_auth=api(c.base,'/v1/jobs',auth=False)
  bad_origin=api(c.base,'/v1/jobs',origin='https://untrusted.invalid')
  assert denied[0]!=202 and bad_auth[0]==401 and bad_origin[0]==401,(denied,bad_auth,bad_origin)
  with patch('headless_service.validated_public_http_url',side_effect=test_validate):
   f=run(c,'known-initial','/known/owned.mp4?sample=A')
   assert f['terminal']['state']=='completed' and f['reportedPixels']==pixels['A'],f
   run(c,'known-same-url-repeat','/known/owned.mp4?sample=A')
   run(c,'different-query-same-name','/known/owned.mp4?sample=B')
   target=c.root/'owned [owned].mp4'
   original=target.stat();shutil.copyfile(out/'owned-B.mp4',target)
   os.utime(target,ns=(original.st_atime_ns,original.st_mtime_ns))
   run(c,'tampered-known-media','/known/owned.mp4?sample=A')
 with patch('headless_service.validated_public_http_url',side_effect=test_validate):
  with Case('untrusted') as c:
   (c.root/'owned [owned].mp4').write_bytes(clips['B'])
   run(c,'untrusted-same-name','/untrusted/owned.mp4?sample=A')
  with Case('dangling') as c:
   (c.root/'owned [owned].mp4').symlink_to('missing-owned-target.mp4')
   run(c,'dangling-symlink','/dangling/owned.mp4?sample=A')
  with Case('late') as c:
   run(c,'late-file-collision','/late/owned.mp4?sample=A',trigger='late')
  with Case('replace') as c:
   (c.root/'original-user-guard.txt').write_text('Owned original guard\n')
   run(c,'directory-replaced','/replace/owned.mp4?sample=A',trigger='replace')
  with Case('cancel') as c:
   run(c,'cancel-in-transfer','/cancel/owned.mp4?sample=A',trigger='cancel')
   run(c,'cancel-next-job','/cancel/next.mp4?sample=B')
  with Case('archive') as c:
   prior=len(requests)
   code,response=api(c.base,'/v1/download','POST',{'sourceUrl':url('/archive/owned.mp4?sample=A'),'skipPreviouslyDownloaded':True,'includeAudio':False})
   result={'case':'archive-unsupported-rejection','code':code,'response':response,'requests':requests[prior:],
           'jobs':api(c.base,'/v1/jobs')[1],'after':file_state(c.root)}
   results.append(result);print(json.dumps(result,ensure_ascii=False),flush=True)
  with Case('collection') as c:
   run(c,'collection-all','/collection/page.html',opts={'collectionMode':'all'})
  with Case('collection-selected') as c:
   run(c,'collection-selected','/collection/page.html',opts={'collectionMode':'selected','selectedItems':[2]})
  with Case('collection-single') as c:
   run(c,'collection-single','/collection/page.html',opts={'collectionMode':'single'})
  with Case('collection-missing') as c:
   run(c,'collection-selected-missing','/collection/page.html',opts={'collectionMode':'selected','selectedItems':[3]})
  with Case('collection-partial') as c:
   run(c,'collection-selected-partial','/collection/page.html',opts={'collectionMode':'selected','selectedItems':[1,3]})
  with Case('cancel-cross-source') as c:
   run(c,'cancel-A-private-stage','/cancel-cross/owned.mp4?sample=A',trigger='cancel')
   run(c,'new-C-same-name-after-cancel','/cancel-cross/owned.mp4?sample=C')
  with Case('legacy-part') as c:
   (c.root/'owned [owned].mp4.part').write_bytes(clips['A'][:1024])
   run(c,'legacy-untrusted-part-C','/legacy/owned.mp4?sample=C')
  # An actual configured yt-dlp InfoExtractor makes a real GET to this
  # self-authored empty page and returns a deliberate empty playlist. This
  # tests the empty-provider-result contract, not an external platform.
  from yt_dlp import YoutubeDL as RealYDL
  from yt_dlp.extractor.common import InfoExtractor
  class OwnedEmptyIE(InfoExtractor):
   _VALID_URL=r'http://127\.0\.0\.1:\d+/empty\.html'
   def _real_extract(self,value):
    self._download_webpage(value,'owned-empty')
    return self.playlist_result([],playlist_id='owned-empty',playlist_title='Owned Empty')
  class OwnedEmptyYDL(RealYDL):
   def __init__(self,options):
    super().__init__(options)
    self.add_info_extractor(OwnedEmptyIE())
   def extract_info(self,value,*args,**kwargs):
    if value==base+'/empty.html':
     kwargs['ie_key']='OwnedEmpty'
    return super().extract_info(value,*args,**kwargs)
  with patch.object(hs,'YoutubeDL',OwnedEmptyYDL):
   with Case('empty-collection') as c:
    run(c,'empty-collection','/empty.html',opts={'collectionMode':'all'})
finally:
 release.set();fixture_server.shutdown();fixture_server.server_close()
 report={'commit':subprocess.check_output(['git','rev-parse','HEAD'],cwd=source,text=True).strip(),'tree':subprocess.check_output(['git','rev-parse','HEAD^{tree}'],cwd=source,text=True).strip(),
   'historicalRedBaseline':'35c319ae365f690c14f6bf447a62f76e097f1722',
   'trackedChanges':subprocess.run(['git','diff','--quiet','HEAD'],cwd=source,check=False).returncode!=0,'ytDlpVersion':ytdlp_version,
   'input':{k:{'sha256':hashlib.sha256(v).hexdigest(),'bytes':len(v),'pixels':pixels[k]} for k,v in clips.items()},
   'unpatchedAdmission':{'fixtureRejected':denied,'missingAuth':bad_auth,'badOrigin':bad_origin},'tests':results}
 (out/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2))
assert len(results)==20,len(results)
by={r['case']:r for r in results}
for name,kind in [('known-initial','A'),('cancel-next-job','B'),('new-C-same-name-after-cancel','C'),('legacy-untrusted-part-C','C')]:
 r=by[name];t=r['terminal']
 assert t['state']=='completed' and t['progress']==100 and t['outputOutcome']=='complete' and t['verifiedOutputCount']==1,r
 assert r['reportedPathExists'] and r['reportedPixels']==pixels[kind],r
 actual=out/f'{name}-actual.mp4';assert sha(actual)==hashlib.sha256(clips[kind]).hexdigest(),r
 assert len(r['tracking'])==1 and r['tracking'][0]['sha256']==sha(actual),r
 assert all(not x.get('range') or x['range'].startswith('bytes=0-') for x in r['requests']),r
for name in ('known-same-url-repeat','different-query-same-name','tampered-known-media','untrusted-same-name','dangling-symlink'):
 r=by[name]
 assert r['terminal']['state']=='failed' and r['terminal']['progress']<100 and r['terminal']['verifiedOutputCount']==0,r
 assert r['before']==r['after'] and r['entriesBefore']==r['entriesAfter'] and not r['tracking'],r
 assert len(r['requests'])>=2,r
r=by['late-file-collision']
assert r['triggerObserved'] and r['terminal']['state']=='failed' and not r['tracking'],r
assert r['after']['owned [owned].mp4']['sha256']==hashlib.sha256(clips['B']).hexdigest(),r
r=by['directory-replaced']
assert r['triggerObserved'] and r['terminal']['state']=='failed' and r['entriesAfter']==['replacement-user-guard.txt'] and not r['tracking'],r
assert r['movedRootFiles']['original-user-guard.txt']==r['before']['original-user-guard.txt'],r
for name in ('cancel-in-transfer','cancel-A-private-stage'):
 r=by[name]
 assert r['triggerObserved'] and r['terminal']['state']=='cancelled' and not r['entriesAfter'] and not r['tracking'],r
 assert any('.galaxy-media-' in path and path.endswith('.part') for path in r['triggerStageEntries']),r
 assert any(path.endswith('.part') for path in r['retainedStage']),r
# Retained conflict outputs themselves must contain the actual newly
# requested source, not the unrelated user file. Check exact bytes and decode.
for name,kind in [('known-same-url-repeat','A'),('different-query-same-name','B'),
                  ('tampered-known-media','A'),('untrusted-same-name','A'),
                  ('dangling-symlink','A'),('late-file-collision','A'),('directory-replaced','A')]:
 r=by[name]
 retained=[item for key,item in r['retainedStage'].items() if key.endswith('.mp4')]
 assert len(retained)==1 and retained[0]['sha256']==hashlib.sha256(clips[kind]).hexdigest() and retained[0]['pixels']==pixels[kind],r

r=by['legacy-untrusted-part-C']
assert r['after']['owned [owned].mp4.part']==r['before']['owned [owned].mp4.part'],r
r=by['archive-unsupported-rejection']
assert r['code']==400 and 'archive' in str(r['response']).lower() and not r['requests'] and not r['jobs']['jobs'] and not r['after'],r
for name,expected_count in [('collection-all',2),('collection-single',1),('collection-selected',1)]:
 r=by[name];t=r['terminal']
 assert t['state']=='completed' and t['verifiedOutputCount']==expected_count and t['verifiedItemCount']==expected_count and t['expectedItemCount']==expected_count and t['progress']==100,r
 assert r['reportedPathExists'] and len(r['tracking'])==expected_count and all(x['exists'] for x in r['tracking']),r
 actual_digests=Counter(x['pixels']['sha256'] for x in r['after'].values() if x.get('pixels'))
 expected_pixels=[pixels['A']['sha256'],pixels['B']['sha256']] if name=='collection-all' else [pixels['B']['sha256'] if name=='collection-selected' else pixels['A']['sha256']]
 assert actual_digests==Counter(expected_pixels),r
for name,count in [('collection-selected-missing',0),('collection-selected-partial',1),('empty-collection',0)]:
 r=by[name];t=r['terminal']
 assert t['state']=='failed' and t['progress']<100 and t['verifiedOutputCount']==count and len(r['tracking'])==count,r
 if count:
  assert r['reportedPathExists'] and r['reportedPixels']==pixels['A'],r
 else:
  assert not r['after'] and not r['reportedPathExists'],r
(out/'stage-proof.json').write_text(json.dumps([
 {'case':r['case'],'recoveryDirectoryName':r['terminal']['recoveryDirectoryName'],'files':r['retainedStage']}
 for r in results if r.get('retainedStage')
],ensure_ascii=False,indent=2))
print('20 real production headless HTTP safety, archive admission, and collection cases passed')
