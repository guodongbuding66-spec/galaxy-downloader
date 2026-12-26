"""Focused actual native profile/nfo preservation with authorized owned source."""
from pathlib import Path
import argparse,hashlib,json,os,shutil,subprocess,sys,threading,xml.etree.ElementTree as ET
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
p=argparse.ArgumentParser();p.add_argument('--source',type=Path,default=Path(__file__).resolve().parents[1]);p.add_argument('--screens','--output',dest='output',type=Path,required=True);a=p.parse_args()
if not sys.platform.startswith('linux') or not os.environ.get('DISPLAY'):
 raise RuntimeError('This actual native regression requires Linux/Xvfb DISPLAY')
source=a.source.resolve();out=a.output.resolve();out.mkdir(parents=True)
sys.path[:0]=[str(source/'local-engine'),str(source/'scripts')]
from native_test_runtime import isolated_runtime
ffmpeg=shutil.which('ffmpeg')
clip=out/'owned-source.mp4'
subprocess.run([ffmpeg,'-hide_banner','-loglevel','error','-f','lavfi','-i','testsrc2=size=112x80:rate=8','-t','1.5','-an','-c:v','libx264','-threads','1','-y',str(clip)],check=True)
payload=clip.read_bytes();requests=[]
unrelated=out/'owned-unrelated.mp4'
subprocess.run([ffmpeg,'-hide_banner','-loglevel','error','-f','lavfi','-i','color=red:size=112x80:rate=8','-t','1.5','-an','-c:v','libx264','-threads','1','-y',str(unrelated)],check=True)
class Handler(BaseHTTPRequestHandler):
 def log_message(self,*_):pass
 def do_GET(self):
  requests.append(self.path)
  self.send_response(200);self.send_header('Content-Length',str(len(payload)));self.send_header('Content-Type','video/mp4');self.end_headers()
  try:self.wfile.write(payload)
  except (BrokenPipeError,ConnectionResetError):pass
server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
threading.Thread(target=server.serve_forever,daemon=True).start()
def all_files(root):
 return {str(p.relative_to(root)):hashlib.sha256(p.read_bytes()).hexdigest() for p in root.rglob('*') if p.is_file() and not p.is_symlink()}
results=[]
try:
 for backend in ('embedded','external'):
  for case in ('profile','profile-conflict','nfo-conflict','nfo-fresh','nfo-json-conflict','profile-nfo','profile-nfo-json-conflict'):
   root=out/f'rt-{backend}-{case}';isolated_runtime(root);target=root/'downloads';target.mkdir()
   flags=[];sentinel=None
   if case in ('profile','profile-conflict','profile-nfo','profile-nfo-json-conflict'):
    flags=['--profile-dir','客户订单/2026','--profile-filename','自制 %(id)s.%(ext)s']
    if case in ('profile-nfo','profile-nfo-json-conflict'):
     flags+=['--nfo']
     if case=='profile-nfo-json-conflict':
      sentinel=target/'owned [owned].info.json'
      sentinel.write_text('{"note": "user metadata, not owned by downloader"}\n')
    expected=target/'客户订单'/'2026'/'自制 owned.mp4'
    if case=='profile-conflict':
     expected.parent.mkdir(parents=True)
     shutil.copyfile(unrelated,expected)
     sentinel=expected
   else:
    flags=['--nfo']
    expected=target/'owned [owned].nfo'
    if case=='nfo-conflict':
     expected.write_text('<movie><title>Owned user-authored NFO.</title></movie>\n')
     sentinel=expected
    elif case=='nfo-json-conflict':
     sentinel=target/'owned [owned].info.json'
     sentinel.write_text('{"note": "This is a user-owned unrelated JSON fixture"}\n')
   original=all_files(target);idx=len(requests)
   evidence=out/f'{backend}-{case}'
   args=[sys.executable,str(Path(__file__).with_name('native_media_output_test_worker.py')),'--source',str(source),'--runtime',str(root),'--output',str(evidence),'--url',f'http://127.0.0.1:{server.server_port}/{backend}-{case}/owned.mp4','--backend',backend,*flags]
   with (out/f'{backend}-{case}.log').open('w') as log:
    proc=subprocess.run(args,stdout=log,stderr=subprocess.STDOUT,timeout=75)
   report=json.loads((evidence/'report.json').read_text()) if (evidence/'report.json').is_file() else {}
   item={'backend':backend,'case':case,'rc':proc.returncode,'before':original,'after':all_files(target),'report':report,'requests':requests[idx:],
         'expectedExists':expected.is_file(),'sentinelPreserved':all_files(target).get(str(sentinel.relative_to(target)))==original.get(str(sentinel.relative_to(target))) if sentinel else None}
   results.append(item);print(json.dumps(item,ensure_ascii=False),flush=True)
finally:
 server.shutdown();server.server_close();(out/'report.json').write_text(json.dumps({'cases':results},indent=2,ensure_ascii=False))

assert len(results)==14,len(results)
for x in results:
 b,c=x['backend'],x['case'];t=x['report']['terminal'];after=x['after']
 assert x['rc']==0 and not x['report']['errors'] and not x['report']['failures'],x
 target=out/f'rt-{b}-{c}'/'downloads'
 if c=='profile-conflict':
  assert t['state']=='failed' and x['sentinelPreserved'] and x['before']==after,x
 elif c=='nfo-conflict':
  assert t['state']=='completed' and t['nfoSidecarStatus']=='failed' and x['sentinelPreserved'] and not any(k.endswith('.info.json') for k in after),x
 else:
  assert t['state']=='completed' and x['expectedExists'],x
  if 'nfo' in c:
   assert t['nfoSidecarStatus']=='saved' and t['nfoSidecarSavedCount']==1,x
   nfo=target/'owned [owned].nfo'
   assert ET.parse(nfo).getroot().findtext('title')=='owned',nfo
   assert all(not k.endswith('.info.json') or k in x['before'] for k in after),x
   if 'json-conflict' in c:assert x['sentinelPreserved'],x
print('14 actual profile and NFO cases passed with parsed XML and original user fixture SHA invariants')
