"""Actual empty-query separator identity plus offline authority boundaries.
Real owned HTTP selector, native Job/history append+reload and production retry
manager worker, with an isolated admission boundary doing the owned HTTP GET.
No GUI, external network, user files or native downloader claim.
"""
from __future__ import annotations
import argparse,hashlib,http.client,http.server,importlib.util,io,json,os,sys,tempfile,threading,traceback,urllib.request,wave
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from urllib.parse import urlsplit
SUPPORT_SHA='0975459fdd68cc8155a063f07bcb9779d1c947dd02b137bc93c47d336a93a07e'
def sha(b):return hashlib.sha256(b).hexdigest()
def load(path,name):
 s=importlib.util.spec_from_file_location(name,path);m=importlib.util.module_from_spec(s);s.loader.exec_module(m);return m
def silent(frames):
 f=io.BytesIO()
 with wave.open(f,'wb') as w:w.setnchannels(1);w.setsampwidth(2);w.setframerate(8000);w.writeframes(bytes(frames*2))
 return f.getvalue()
def main(args):
 source=args.source.resolve();p=source/'scripts/test-local-media-playback-read-identity.py';assert sha(p.read_bytes())==SUPPORT_SHA;support=load(p,'r133_guard')
 before=support.identity(source);assert before=={'commit':args.expect_commit,'tree':args.expect_tree,'clean':True};out=args.out.resolve();out.mkdir(parents=True,exist_ok=False)
 sys.path[:0]=[str(source/'local-engine'),str(source/'scripts')]
 a,b=silent(8000),silent(12000);assert len(a)<65536 and len(b)<65536 and sha(a)!=sha(b)
 report={'scope':__doc__,'sourceBefore':before,'checks':{},'fixtures':{'A':sha(a),'B':sha(b)},'requests':[],'forbiddenGui':[]}
 def ck(n,v):assert n not in report['checks'];report['checks'][n]=bool(v);print('PASS' if v else 'FAIL',n,flush=True)
 def no_gui(*_a,**_kw):report['forbiddenGui'].append('unexpected GUI');raise AssertionError('GUI disabled')
 server=None
 try:
  with tempfile.TemporaryDirectory(prefix='owned-r143-retry-authority-') as d:
   root=Path(d);from native_test_runtime import isolated_runtime
   os.environ.update(isolated_runtime(root/'runtime'))
   for key in ('HOME','XDG_CACHE_HOME','XDG_CONFIG_HOME','XDG_DATA_HOME','XDG_STATE_HOME'):
    path=root/key.lower();path.mkdir();os.environ[key]=str(path)
   for key in ('HTTP_PROXY','HTTPS_PROXY','ALL_PROXY','http_proxy','https_proxy','all_proxy'):os.environ[key]='http://127.0.0.1:9'
   os.environ.update(NO_PROXY='127.0.0.1,localhost',no_proxy='127.0.0.1,localhost')
   program=root/'program';program.mkdir();dl=root/'downloads';dl.mkdir();state=root/'runtime'/'state'
   with support.LocalOnly() as guard:
    import tkinter as tk
    with patch.object(tk.Tk,'__init__',no_gui),patch.object(tk.Toplevel,'__init__',no_gui):
     import engine,job_history,desktop_manager
     from bridge_submission_policy import JobSubmissionResult
     ctx=SimpleNamespace(app_dir=lambda:program,default_download_dir=lambda:dl,state_dir=lambda:state,job_to_payload=engine.job_to_payload,APP_NAME=engine.APP_NAME)
     class H(http.server.BaseHTTPRequestHandler):
      def log_message(self,*_):pass
      def do_GET(self):
       if self.path not in ('/boundary.wav','/boundary.wav?'):self.send_error(404);return
       data=b if self.path.endswith('?') else a
       report['requests'].append({'selector':self.path,'sha256':sha(data),'bytes':len(data)})
       self.send_response(200);self.send_header('Content-Type','audio/wav');self.send_header('Content-Length',str(len(data)));self.end_headers();self.wfile.write(data)
     guard.phase='server';server=http.server.ThreadingHTTPServer(('127.0.0.1',0),H);guard.port=server.server_port;guard.phase='run'
     thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start();origin=f'http://127.0.0.1:{guard.port}'
     def fetch(url):
      u=urlsplit(url);assert u.scheme=='http' and u.hostname=='127.0.0.1' and u.port==guard.port and not u.username and not u.password
      selector=urllib.request.Request(url).selector
      conn=http.client.HTTPConnection(u.hostname,u.port,timeout=4)
      try:
       conn.request('GET',selector);r=conn.getresponse();data=r.read(65537);assert r.status==200 and len(data)==int(r.getheader('Content-Length'))<65536
       return selector,data
      finally:conn.close()
     plain,plain_bytes=fetch(origin+'/boundary.wav');selector,original=fetch(origin+'/boundary.wav?')
     ck('actual_plain_and_trailing_question_select_different_owned_bytes',plain=='/boundary.wav' and selector=='/boundary.wav?' and plain_bytes==a and original==b)
     path=dl/'original-B.wav';path.write_bytes(original);st=path.stat();original_identity=(st.st_ino,st.st_mtime_ns,sha(path.read_bytes()))
     job=engine.Job(source_url=origin+'/boundary.wav?',include_audio=True)
     item=job_history.append_history(ctx,job_history._history_record(ctx,job,{'state':'completed','detail':'Owned B selection'},path,1.5));assert item
     stored=next(r for r in job_history.load_history(ctx) if r['id']==item['id']);assert item==stored
     notices=[];calls=[];done=threading.Event()
     class Owner:
      def after(self,_ms,fn):fn();done.set()
      def _submit_history_retry_job(self,payload,receipt):
       try:
        selected=engine.job_from_payload(payload);sel,data=fetch(selected.source_url);(dl/'retry.wav').write_bytes(data);calls.append({'selector':sel,'sha256':sha(data)})
        receipt.set_result(JobSubmissionResult(True,'Owned fixture',202,'ACCEPTED'))
       except Exception as e:calls.append({'fixtureError':type(e).__name__});receipt.set_result(JobSubmissionResult(False,'Owned fixture error',500,'INTERNAL_ERROR'))
     with patch.object(desktop_manager.messagebox,'showinfo',lambda _title,msg,**_:notices.append(str(msg))),patch.object(desktop_manager.messagebox,'askyesno',lambda *_a,**_kw:True):
      started=desktop_manager._retry_history_item(Owner(),ctx,stored,None)
      if started:assert done.wait(5)
     report['trailingQuery']={'storedSource':stored['sourceUrl'],'storedRetrySource':stored['retryPayload'].get('sourceUrl'),'retryable':stored['retryable'],'status':stored.get('retrySourceStatus'),'started':started,'dispatches':calls,'notices':notices}
     ck('trailing_query_no_false_safe_retry_source',stored.get('retrySourceStatus')==job_history.RETRY_SOURCE_REQUIRES_ORIGINAL and not stored['retryable'] and not stored['retryPayload'])
     ck('trailing_query_never_dispatches_removed_selector',not started and not calls and bool(notices))
     ck('trailing_query_original_file_identity_unchanged',(path.stat().st_ino,path.stat().st_mtime_ns,sha(path.read_bytes()))==original_identity)
     # Offline synthetic authorities use .invalid or documentation-only IPv6;
     # never call them. Safe equivalent forms must retain their authority.
     cases={
      'malformed_port':'http://owned.invalid:bad/asset.wav',
      'out_of_range_port':'http://owned.invalid:65536/asset.wav',
      'port_zero':'http://owned.invalid:0/asset.wav',
      'empty_port':'http://owned.invalid:/asset.wav',
      'valid_ipv6':'http://[2001:db8::1]:8080/asset.wav',
      'valid_ipv6_default':'https://[2001:db8::1]/asset.wav',
      'scoped_ipv6':'http://[fe80::1%25ExampleZone]/asset.wav',
      'empty_userinfo':'http://@owned.invalid/asset.wav',
      'ordinary_port':'http://owned.invalid:8080/asset.wav',
      'queryBeforeFragment':'http://owned.invalid/asset.wav?#fragment',
     }
     results={k:job_history._retry_source_policy(v) for k,v in cases.items()};report['authorityPolicy']={k:{'retry':v[0],'status':v[2]} for k,v in results.items()}
     for k in ('malformed_port','out_of_range_port','port_zero','empty_port','scoped_ipv6','queryBeforeFragment'):
      ck(k+'_requires_original',not results[k][0] and results[k][2]==job_history.RETRY_SOURCE_REQUIRES_ORIGINAL)
     for k in ('valid_ipv6','valid_ipv6_default','ordinary_port'):
      ck(k+'_retains_equivalent_authority',results[k][0]==cases[k] and results[k][2]==job_history.RETRY_SOURCE_SAFE)
     ck('empty_userinfo_not_falsely_exact',results['empty_userinfo'][0]=='http://owned.invalid/asset.wav' and results['empty_userinfo'][2]==job_history.RETRY_SOURCE_UNVERIFIED)
     ck('display_address_remains_privacy_sanitized',stored['sourceUrl']==origin+'/boundary.wav')
     ck('strict_single_owned_loopback_and_no_GUI_or_denied_IO',bool(guard.connections) and not guard.denied and not report['forbiddenGui'] and all(x['port']==guard.port and x['host']=='127.0.0.1' for x in guard.connections));report['pythonIsolation']=guard.report()
    server.shutdown();server.server_close();thread.join(3);server=None
  report['sourceAfter']=support.identity(source);ck('exact_source_clean_unchanged',report['sourceAfter']==before);report['passed']=all(report['checks'].values())
 except BaseException:report['exception']=traceback.format_exc();report['passed']=False;raise
 finally:
  if server is not None:server.shutdown();server.server_close()
  (out/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
  print(json.dumps({'passed':report.get('passed',False),'checks':len(report['checks']),'failed':[k for k,v in report['checks'].items() if not v]}),flush=True)
 return 0 if report['passed'] else 1
if __name__=='__main__':
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('--source',type=Path,required=True);p.add_argument('--expect-commit',required=True);p.add_argument('--expect-tree',required=True);p.add_argument('--out',type=Path,required=True);raise SystemExit(main(p.parse_args()))
