"""Actual owned HTTP single-response local-byte and file-identity receipt gate.
No user files, media, GUIs, external child or external network. Production
Aria2TransferSession receives a real 200 Content-Length / chunked stream from
an isolated loopback origin. With the real first 1MiB already written, hold
only the remaining HTTP body and independently change this fixture's staged
prefix or replace its pathname. The legitimate response then completes. Test
normal exact bytes and require altered stages never be published as success.
"""
from __future__ import annotations
import argparse, hashlib, json, os, stat, subprocess, sys, tempfile, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

N=4*1024*1024
PREFIX=1024*1024
CHANGED=64*1024
BLOCK=64*1024
CASES=('normal-length','normal-chunked','overwrite-length','overwrite-chunked','replace-path-length')
CHUNKED={'normal-chunked','overwrite-chunked'}
MUTATE={'overwrite-length','overwrite-chunked','replace-path-length'}
A=hashlib.shake_256(b'Galaxy R143 owned network bytes A').digest(N)
B=hashlib.shake_256(b'Galaxy R143 owned foreign bytes B').digest(N)

def sha(b):return hashlib.sha256(b).hexdigest()
def file_sha(p):
    h=hashlib.sha256()
    with p.open('rb') as handle:
        for part in iter(lambda:handle.read(256*1024),b''):h.update(part)
    return h.hexdigest()
def info(p):
    if not p.is_file():return None
    s=p.lstat();assert stat.S_ISREG(s.st_mode) and not p.is_symlink()
    return {'size':s.st_size,'device':s.st_dev,'inode':s.st_ino,'mtimeNs':s.st_mtime_ns,'ctimeNs':s.st_ctime_ns,'sha256':file_sha(p)}

class Blocked(RuntimeError):pass

def run(args):
    source=args.source.resolve()
    def git(*values):return subprocess.check_output(['git','-C',str(source),*values],text=True).strip()
    before={'commit':git('rev-parse','HEAD'),'tree':git('rev-parse','HEAD^{tree}'),'clean':not git('status','--porcelain','--untracked-files=no')}
    assert before=={'commit':args.expect_commit,'tree':args.expect_tree,'clean':True},before
    product_blobs={n:git('rev-parse',f'HEAD:local-engine/{n}') for n in ('aria2_transfer.py','verified_http_ranges.py','direct_http_stream.py','aria2_output_guard.py')}
    args.out.mkdir(parents=True,exist_ok=False);report={'scope':__doc__,'sourceBefore':before,'productBlobs':product_blobs,'fixture':{'length':N,'prefixLength':PREFIX,'changedLength':CHANGED,'sourceSha256':sha(A),'foreignSha256':sha(B),'overwriteSha256':sha(B[:CHANGED]+A[CHANGED:])},'checks':{},'cases':{},'requests':{c:[] for c in CASES},'events':[],'guardDenied':[],'fixtureErrors':[],'passed':False}
    checks=report['checks'];lock=threading.Lock();started=time.monotonic_ns();sent={c:threading.Event() for c in CASES};release={c:threading.Event() for c in CASES};finished={c:threading.Event() for c in CASES};sessions=[];port=[None];runtime_active=[True]
    def mark(case,event,**extra):
        with lock:report['events'].append({'case':case,'event':event,'elapsedMs':round((time.monotonic_ns()-started)/1e6,2),**extra})
    def ck(case,key,value):
        n=f'{case}/{key}';assert n not in checks;checks[n]=bool(value);print('PASS' if value else 'FAIL',n,flush=True);return bool(value)
    def req(case,key,value):
        if not ck(case,key,value):raise Blocked(case+'/'+key)
    def wait(predicate,seconds=8):
        until=time.monotonic()+seconds
        while time.monotonic()<until:
            if predicate():return True
            time.sleep(.01)
        return False
    def audit(event,values):
        if not runtime_active[0]:return
        denied=False
        if event=='socket.bind':
            address=values[1];denied=not isinstance(address,tuple) or address[0]!='127.0.0.1' or address[1]!=0
        elif event=='socket.connect':
            address=values[1];denied=not isinstance(address,tuple) or address[0]!='127.0.0.1' or address[1]!=port[0]
        elif event in {'socket.getaddrinfo','socket.gethostbyname'}:
            denied=values[0] not in {None,'127.0.0.1'}
        elif event in {'subprocess.Popen','os.system','os.exec'}:denied=True
        if denied:
            report['guardDenied'].append(event);raise AssertionError('Non-owned network or process prohibited')
    try:
      with tempfile.TemporaryDirectory(prefix='galaxy-r143-owned-direct-') as td:
        root=Path(td).resolve();sys.dont_write_bytecode=True
        for k,n in [('HOME','home'),('XDG_CONFIG_HOME','config'),('XDG_CACHE_HOME','cache'),('XDG_DATA_HOME','data'),('XDG_STATE_HOME','state'),('XDG_RUNTIME_DIR','runtime')]:
            folder=root/n;folder.mkdir(mode=0o700);os.environ[k]=str(folder)
        os.environ.update({k:'http://127.0.0.1:9' for k in ('HTTP_PROXY','HTTPS_PROXY','ALL_PROXY','http_proxy','https_proxy','all_proxy')});os.environ.update(NO_PROXY='127.0.0.1',no_proxy='127.0.0.1')
        sys.path.insert(0,str(source/'local-engine'));from aria2_transfer import Aria2TransferSession,Aria2TransferOptions,direct_integrity_note
        assert Path(sys.modules[Aria2TransferSession.__module__].__file__).resolve().is_relative_to(source)
        sys.addaudithook(audit)
        class Fixture(BaseHTTPRequestHandler):
            protocol_version='HTTP/1.1'
            def log_message(self,*_):pass
            def do_GET(self):
                case=self.path.removeprefix('/')
                if case not in CASES:self.send_error(404);return
                row={'method':'GET','range':self.headers.get('Range'),'ifMatch':self.headers.get('If-Match'),'encoding':self.headers.get('Accept-Encoding'),'status':200,'etag':None,'declaredLength':None if case in CHUNKED else N,'chunked':case in CHUNKED,'sentBytes':0,'completeFrame':False}
                with lock:report['requests'][case].append(row)
                self.send_response(200);self.send_header('Connection','close')
                if case in CHUNKED:self.send_header('Transfer-Encoding','chunked')
                else:self.send_header('Content-Length',str(N))
                self.end_headers()
                try:
                    for offset in range(0,N,BLOCK):
                        b=A[offset:offset+BLOCK]
                        self.wfile.write(f'{len(b):x}\r\n'.encode()+b+b'\r\n' if case in CHUNKED else b);self.wfile.flush();row['sentBytes']+=len(b)
                        if row['sentBytes']==PREFIX:
                            mark(case,'actual_source_prefix_sent',bytes=PREFIX);sent[case].set()
                            if not release[case].wait(8):report['fixtureErrors'].append(case+': server body gate timed out');return
                            mark(case,'real_body_gate_released')
                    if case in CHUNKED:self.wfile.write(b'0\r\n\r\n');self.wfile.flush()
                    row['completeFrame']=True;mark(case,'actual_complete_HTTP_response',bytes=row['sentBytes'])
                except (BrokenPipeError,ConnectionResetError,OSError) as exc:
                    row['clientClosed']=type(exc).__name__
                finally:finished[case].set()
        server=ThreadingHTTPServer(('127.0.0.1',0),Fixture);port[0]=server.server_port;server.daemon_threads=True;thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        try:
          for case in CASES:
            target=root/case;target.mkdir();outside=root/(case+'-owned-original-open-file.bin');final=target/'fixture.bin'
            def no_child(*_a,**_kw):report['guardDenied'].append('unexpected_direct_child');raise AssertionError('Native direct fixture must not spawn a child')
            session=Aria2TransferSession(root/'unused-not-executable',Aria2TransferOptions(f'http://127.0.0.1:{port[0]}/{case}',target,'fixture.bin',connections=1,sha256='',max_attempts=1),popen_factory=no_child,retry_base_seconds=0)
            sessions.append(session);session.start()
            def prefix_ready():
                staged=session.snapshot().checkpoint_directory
                p=staged/'fixture.bin' if staged else None
                return bool(sent[case].is_set() and p and p.is_file() and p.stat().st_size==PREFIX)
            req(case,'real_HTTP_prefix_and_actual_stage_ready',wait(prefix_ready,5))
            snap=session.snapshot();stage=snap.checkpoint_directory;assert stage is not None and stage.parent==target and stage.name.startswith('.galaxy-aria2-') and stage.resolve().is_relative_to(root);partial=stage/'fixture.bin';prefix_info=info(partial)
            req(case,'genuine_current_file_before_mutation',snap.state=='running' and prefix_info['size']==PREFIX and prefix_info['sha256']==sha(A[:PREFIX]) and not final.exists() and not release[case].is_set())
            evidence={'actualPrefixBefore':prefix_info,'stateAtGate':snap.state,'sourceBytesAtGate':report['requests'][case][0]['sentBytes'],'mutation':None}
            if case.startswith('overwrite-'):
                # Standard independent file write, no injection into transport,
                # no altered size/inode and no disguised remote response change.
                with partial.open('r+b',buffering=0) as independent:
                    assert independent.write(B[:CHANGED])==CHANGED;os.fsync(independent.fileno())
                after=info(partial);expected_prefix=B[:CHANGED]+A[CHANGED:PREFIX]
                req(case,'actual_same_inode_same_length_wrong_prefix',after['size']==PREFIX and (after['device'],after['inode'])==(prefix_info['device'],prefix_info['inode']) and after['sha256']==sha(expected_prefix) and after['sha256']!=prefix_info['sha256'])
                evidence['mutation']={'kind':'real_independent_same_length_overwrite','after':after};mark(case,'owned_same_inode_prefix_mutated',changedBytes=CHANGED)
            elif case=='replace-path-length':
                # Move the already-open, owned file out of its private stage;
                # install an independent same-name, same-final-size fixture.
                partial.rename(outside)
                with partial.open('xb') as foreign:assert foreign.write(B)==N;foreign.flush();os.fsync(foreign.fileno())
                after=info(partial);moved=info(outside)
                req(case,'actual_foreign_path_and_open_original_distinct',after['size']==N and after['sha256']==sha(B) and (after['device'],after['inode'])!=(prefix_info['device'],prefix_info['inode']) and moved['size']==PREFIX and moved['sha256']==sha(A[:PREFIX]) and (moved['device'],moved['inode'])==(prefix_info['device'],prefix_info['inode']))
                evidence['mutation']={'kind':'real_rename_open_original_and_create_foreign_path','foreign':after,'movedOriginalBeforeRelease':moved};mark(case,'owned_stage_path_replaced')
            mark(case,'controller_release_actual_body');release[case].set()
            req(case,'actual_worker_terminal',wait(lambda:session.state in {'completed','failed','cancelled'},12));session.join(3);snap=session.snapshot()
            req(case,'source_request_no_range_no_validator',len(report['requests'][case])==1 and report['requests'][case][0]['status']==200 and report['requests'][case][0]['range'] is None and report['requests'][case][0]['ifMatch'] is None and report['requests'][case][0]['etag'] is None and report['requests'][case][0]['encoding']=='identity' and snap.direct_without_sha and not snap.strong_etag_verified)
            req(case,'actual_complete_unchanged_HTTP_body',wait(lambda:finished[case].is_set(),3) and report['requests'][case][0]['completeFrame'] and report['requests'][case][0]['sentBytes']==N)
            published=info(final);retained=info(partial);moved=info(outside);confirmed=session.confirmed_output_path()
            evidence.update(state=snap.state,returncode=snap.returncode,progress=snap.progress.percent,error=snap.error,note=direct_integrity_note(snap),published=published,confirmed=bool(confirmed),retainedStage=retained,movedOriginal=moved,attempt=snap.attempt);report['cases'][case]=evidence
            if case not in MUTATE:
                ck(case,'normal_exact_success',snap.state=='completed' and snap.progress.percent==100 and confirmed==final and published is not None and published['size']==N and published['sha256']==sha(A))
            else:
                ck(case,'corrupt_or_foreign_artifact_never_published_as_complete',snap.state=='failed' and snap.progress.percent<100 and confirmed is None and published is None)
                expected=sha(B) if case=='replace-path-length' else sha(B[:CHANGED]+A[CHANGED:])
                ck(case,'rejected_original_stage_preserved_exactly',retained is not None and retained['size']==N and retained['sha256']==expected)
                if case=='replace-path-length':ck(case,'renamed_original_received_exact_source_bytes_and_preserved',moved is not None and moved['size']==N and moved['sha256']==sha(A) and moved['inode']==prefix_info['inode'])
        finally:
          for e in release.values():e.set()
          for s in sessions:
              if s.state not in {'completed','failed','cancelled'}:s.cancel()
              s.join(3)
          server.shutdown();server.server_close();thread.join(3)
        ck('scope','no_unexpected_network_or_child',not report['guardDenied']);ck('scope','no_fixture_gate_error',not report['fixtureErrors'])
    except Blocked as e:report['blockedPrecondition']=str(e)
    except BaseException as e:report['exception']=repr(e);print(repr(e),flush=True)
    finally:
        runtime_active[0]=False
        report['sourceAfter']={'commit':git('rev-parse','HEAD'),'tree':git('rev-parse','HEAD^{tree}'),'clean':not git('status','--porcelain','--untracked-files=no')}
        ck('scope','exact_source_unchanged',report['sourceAfter']==before)
        report['passed']=len(report['cases'])==len(CASES) and all(checks.values()) and not report.get('exception') and not report.get('blockedPrecondition')
        (args.out/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
        print(json.dumps({'passed':report['passed'],'checked':len(checks),'failed':[k for k,v in checks.items() if not v],'cases':len(report['cases']),'exception':report.get('exception'),'blockedPrecondition':report.get('blockedPrecondition')},ensure_ascii=False),flush=True)
    return 0 if report['passed'] else 1

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--source',type=Path,required=True);p.add_argument('--expect-commit',required=True);p.add_argument('--expect-tree',required=True);p.add_argument('--out',type=Path,required=True);raise SystemExit(run(p.parse_args()))
