"""Real isolated HTTP/local bytes, controlled timing only at the verification
read and post-receipt guard entry. Prove actual cancel never publishes, late
stage mutation never becomes ready, and manual retry uses a fresh artifact.
No fake result, user file, external network or UI.
"""
import argparse,hashlib,json,os,subprocess,sys,tempfile,threading,time
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
p=argparse.ArgumentParser(description=__doc__);p.add_argument('--source',type=Path,required=True);p.add_argument('--expect-commit',required=True);p.add_argument('--expect-tree',required=True);p.add_argument('--out',type=Path,required=True);args=p.parse_args();source=args.source.resolve()
def git(*v):return subprocess.check_output(['git','-C',str(source),*v],text=True).strip()
def identity():return {'commit':git('rev-parse','HEAD'),'tree':git('rev-parse','HEAD^{tree}'),'clean':not git('status','--porcelain','--untracked-files=no')}
before=identity();assert before=={'commit':args.expect_commit,'tree':args.expect_tree,'clean':True};args.out.mkdir(parents=True,exist_ok=False)
N=4*1024*1024;A=hashlib.shake_256(b'R143 boundary source').digest(N);B=hashlib.shake_256(b'R143 boundary mutation').digest(65536);sha=lambda x:hashlib.sha256(x).hexdigest();file_sha=lambda p:sha(p.read_bytes())
report={'scope':__doc__,'sourceBefore':before,'checks':{},'requests':[],'events':[],'cases':{},'denied':[],'passed':False};port=[None];active=[True];checks=report['checks']
def ck(n,b):assert n not in checks;checks[n]=bool(b);print('PASS' if b else 'FAIL',n,flush=True);return bool(b)
def req(n,b):
 if not ck(n,b):raise AssertionError(n)
def audit(e,v):
 if not active[0]:return
 bad=False
 if e=='socket.bind':bad=not isinstance(v[1],tuple) or v[1][0]!='127.0.0.1' or v[1][1]!=0
 elif e=='socket.connect':bad=not isinstance(v[1],tuple) or v[1][0]!='127.0.0.1' or v[1][1]!=port[0]
 elif e in {'socket.getaddrinfo','socket.gethostbyname'}:bad=v[0] not in {None,'127.0.0.1'}
 elif e in {'subprocess.Popen','os.system','os.exec'}:bad=True
 if bad:report['denied'].append(e);raise RuntimeError('non-owned traffic or process')
def mark(n):report['events'].append({'event':n,'atNs':time.monotonic_ns()})
try:
 with tempfile.TemporaryDirectory(prefix='galaxy-r143-receipt-boundary-') as d:
  root=Path(d).resolve()
  for k in ('HOME','XDG_CONFIG_HOME','XDG_CACHE_HOME','XDG_DATA_HOME','XDG_STATE_HOME','XDG_RUNTIME_DIR'):os.environ[k]=str(root)
  os.environ.update({k:'http://127.0.0.1:9' for k in ('HTTP_PROXY','HTTPS_PROXY','ALL_PROXY','http_proxy','https_proxy','all_proxy')});os.environ.update(NO_PROXY='127.0.0.1',no_proxy='127.0.0.1')
  sys.path.insert(0,str(source/'local-engine'));from aria2_transfer import Aria2TransferSession,Aria2TransferOptions,direct_integrity_note;from aria2_output_guard import Aria2OutputGuard,_entry_stamp
  assert Path(sys.modules[Aria2TransferSession.__module__].__file__).resolve().is_relative_to(source)
  sys.addaudithook(audit)
  class H(BaseHTTPRequestHandler):
   protocol_version='HTTP/1.1'
   def log_message(self,*v):pass
   def do_GET(self):
    assert self.path in ('/cancel','/late');row={'path':self.path,'range':self.headers.get('Range'),'ifMatch':self.headers.get('If-Match'),'bytes':0,'complete':False};report['requests'].append(row);self.send_response(200);self.send_header('Content-Length',str(N));self.send_header('Connection','close');self.end_headers()
    try:
     for i in range(0,N,65536):chunk=A[i:i+65536];self.wfile.write(chunk);self.wfile.flush();row['bytes']+=len(chunk)
     row['complete']=True
    except OSError:pass
  server=ThreadingHTTPServer(('127.0.0.1',0),H);port[0]=server.server_port;server.daemon_threads=True;worker=threading.Thread(target=server.serve_forever,daemon=True);worker.start();sessions=[];releases=[]
  def new(name):
   dest=root/name;dest.mkdir();s=Aria2TransferSession(root/'not-a-child',Aria2TransferOptions(f'http://127.0.0.1:{port[0]}/{name}',dest,'owned.bin',connections=1,sha256='',max_attempts=1),popen_factory=lambda *_a,**_k:(_ for _ in ()).throw(AssertionError('no child allowed')),retry_base_seconds=0);sessions.append(s);return s,dest
  try:
   s,dest=new('cancel');gate=threading.Event();release=threading.Event();releases.append(release);actual_fdopen=os.fdopen;observed={}
   class ReaderGate:
    def __init__(self,h):self.h=h
    def __enter__(self):self.h.__enter__();return self
    def __exit__(self,*v):return self.h.__exit__(*v)
    def __getattr__(self,n):return getattr(self.h,n)
    def read(self,n):
     data=self.h.read(n)
     if not gate.is_set():
      observed.update(bytesRead=len(data),sha256=sha(data),requested=n);mark('real_file_verification_first_block_read');gate.set()
      if not release.wait(5):raise TimeoutError('owned verification read gate')
     return data
   def observed_fdopen(fd,*v,**kw):
    h=actual_fdopen(fd,*v,**kw);mode=v[0] if v else kw.get('mode','r');stage=s.snapshot().checkpoint_directory;expected=stage/'owned.bin' if stage else None
    if mode=='rb' and expected and expected.is_file() and os.fstat(fd).st_ino==expected.stat().st_ino and os.fstat(fd).st_dev==expected.stat().st_dev:return ReaderGate(h)
    return h
   with patch.object(os,'fdopen',observed_fdopen):
    s.start();req('cancel_real_read_after_complete_network',gate.wait(5));snapshot=s.snapshot();stage=snapshot.checkpoint_directory;assert stage and stage.parent==dest;file=stage/'owned.bin'
    req('cancel_real_verification_block_exact',observed['bytesRead']==observed['requested']==256*1024 and observed['sha256']==sha(A[:256*1024]) and file.stat().st_size==N and file_sha(file)==sha(A) and not (dest/'owned.bin').exists() and not snapshot.publication_pending)
    t=time.monotonic_ns();req('cancel_actual_user_session_control_accepted',s.cancel());mark('accepted_cancel_during_real_read');release.set();snap=s.wait(8);s.join(2);latency=(time.monotonic_ns()-t)/1e6
   ck('cancel_terminal_without_final_publication',snap.state=='cancelled' and snap.progress.percent<100 and s.confirmed_output_path() is None and not (dest/'owned.bin').exists() and not snap.publication_pending)
   ck('cancel_complete_owned_stage_bytes_preserved',file.is_file() and file_sha(file)==sha(A));report['cases']['cancel']={'state':snap.state,'progress':snap.progress.percent,'stageSha256':file_sha(file),'cancelMs':latency,'observedRead':observed}
   s,dest=new('late');gate=threading.Event();release=threading.Event();releases.append(release);original_exit=Aria2OutputGuard.child_exited;received={}
   def guarded_exit(g,code,**kw):
    if g.destination==dest and code==0 and not gate.is_set():
     receipt=kw.get('verified_single_file');assert receipt is not None;received['receiptName']=receipt[0];received['receiptStamp']=list(receipt[1]);received['readyBeforeCapture']=g.ready;mark('real_completed_receipt_before_original_guard');gate.set()
     if not release.wait(5):raise TimeoutError('owned receipt delivery gate')
    return original_exit(g,code,**kw)
   with patch.object(Aria2OutputGuard,'child_exited',guarded_exit):
    s.start();req('late_real_worker_receipt_before_capture',gate.wait(5));snapshot=s.snapshot();stage=snapshot.checkpoint_directory;assert stage and stage.parent==dest;file=stage/'owned.bin';req('late_receipt_exact_private_artifact_not_ready',received['receiptName']=='owned.bin' and tuple(received['receiptStamp'])==_entry_stamp(file.lstat()) and file_sha(file)==sha(A) and not received['readyBeforeCapture'] and not snapshot.publication_pending)
    with file.open('r+b',buffering=0) as h:assert h.write(B)==len(B);os.fsync(h.fileno())
    mutated=sha(B+A[len(B):]);req('late_real_mutation_after_receipt_same_length',file.stat().st_size==N and file_sha(file)==mutated and _entry_stamp(file.lstat())!=tuple(received['receiptStamp']));mark('late_mutation_before_manifest_capture');release.set();snap=s.wait(8);s.join(2)
   ck('late_changed_manifest_never_ready_or_published',snap.state=='failed' and not snap.publication_pending and snap.progress.percent<100 and not (dest/'owned.bin').exists() and s.confirmed_output_path() is None and file_sha(file)==mutated)
   req('late_failed_receipt_can_explicitly_restart',s.retry());snap2=s.wait(8);s.join(2);final=dest/'owned.bin';ck('retry_fresh_actual_source_bytes_no_wrong_stage_reuse',snap2.state=='completed' and snap2.progress.percent==100 and s.confirmed_output_path()==final and file_sha(final)==sha(A) and stage in snap2.retained_checkpoint_directories and file_sha(file)==mutated and snap2.restarts_without_sha==1)
   report['cases']['late']={'firstState':snap.state,'firstProgress':snap.progress.percent,'firstError':snap.error,'oldSha256':file_sha(file),'newState':snap2.state,'newSha256':file_sha(final),'retainedOldStage':str(stage.name),'receipt':received,'integrityNote':direct_integrity_note(snap2)}
   ck('all_three_actual_HTTP_requests_complete_without_ranges',len(report['requests'])==3 and all(r['complete'] and r['bytes']==N and r['range'] is None and r['ifMatch'] is None for r in report['requests']) and [r['path'] for r in report['requests']]==['/cancel','/late','/late']);ck('zero_unexpected_network_or_process',not report['denied'])
  finally:
   for e in releases:e.set()
   for s in sessions:
    if s.state not in {'completed','failed','cancelled'}:s.cancel()
    s.join(2)
   server.shutdown();server.server_close();worker.join(3)
except BaseException as exc:report['exception']=repr(exc);print(repr(exc),flush=True)
finally:
 active[0]=False;report['sourceAfter']=identity();ck('exact_source_unchanged',report['sourceAfter']==before);report['passed']=all(checks.values()) and len(report['cases'])==2 and not report.get('exception');(args.out/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2));print(json.dumps({'passed':report['passed'],'checks':len(checks),'failed':[k for k,v in checks.items() if not v],'exception':report.get('exception')},ensure_ascii=False))
raise SystemExit(0 if report['passed'] else 1)
