"""Extended real native history retry identity + owned HTTP bytes. Legacy consent, batch metadata and offline query allowlists.
Production Job, terminal history creation/append/reload and manager retry
worker/receipt dispatch execute unchanged. At the queue admission boundary,
a headless fixture owner validates the exact Job payload and performs a real
bounded HTTP GET to the single owned loopback server, storing the returned
bytes separately. No Tk window, actual native downloader/decoder, external
media/network, private credentials or user files; no fake HTTP response.
"""
from __future__ import annotations
import argparse,hashlib,http.client,http.server,importlib.util,io,json,os,sys,tempfile,threading,time,traceback,wave
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from urllib.parse import urlsplit,parse_qs
SUPPORT_SHA='0975459fdd68cc8155a063f07bcb9779d1c947dd02b137bc93c47d336a93a07e'
MARKER='OWNED_SYNTHETIC_NOT_A_CREDENTIAL_143'
def sha(b):return hashlib.sha256(b).hexdigest()
def load(path,name):
    spec=importlib.util.spec_from_file_location(name,path);mod=importlib.util.module_from_spec(spec);spec.loader.exec_module(mod);return mod
def silent(frames):
    buf=io.BytesIO()
    with wave.open(buf,'wb') as w:
        w.setnchannels(1);w.setsampwidth(2);w.setframerate(8000);w.writeframes(bytes(frames*2))
    data=buf.getvalue()
    with wave.open(io.BytesIO(data),'rb') as w:assert w.getnframes()==frames and w.readframes(frames)==bytes(frames*2)
    return data
def ident(p):
    st=p.stat();return dict(sha256=sha(p.read_bytes()),size=st.st_size,inode=st.st_ino,device=st.st_dev,mtimeNs=st.st_mtime_ns)
def main(args):
    source=args.source.resolve();support_path=source/'scripts/test-local-media-playback-read-identity.py';assert sha(support_path.read_bytes())==SUPPORT_SHA
    support=load(support_path,'r133_guard');before=support.identity(source);assert before=={'commit':args.expect_commit,'tree':args.expect_tree,'clean':True},before
    out=args.out.resolve();out.mkdir(parents=True,exist_ok=False);sys.path[:0]=[str(source/'scripts'),str(source/'local-engine')]
    a,b=silent(8000),silent(12000);assert len(a)<65536 and len(b)<65536 and a!=b
    report={'scope':__doc__,'sourceBefore':before,'checks':{},'fixtures':{'A':{'sha256':sha(a),'bytes':len(a),'duration':1.0},'B':{'sha256':sha(b),'bytes':len(b),'duration':1.5}},'cases':{},'requests':[],'forbiddenGui':[]}
    def ck(n,v):
        assert n not in report['checks'],n;report['checks'][n]=bool(v);print('PASS' if v else 'FAIL',n,flush=True);return bool(v)
    def fail_gui(*_a,**_k):report['forbiddenGui'].append('unexpected GUI');raise AssertionError('GUI disabled')
    server=None;thread=None
    try:
      with tempfile.TemporaryDirectory(prefix='owned-r143-history-source-') as d:
        root=Path(d);from native_test_runtime import isolated_runtime
        os.environ.update(isolated_runtime(root/'runtime'))
        for key in ('HOME','XDG_CACHE_HOME','XDG_CONFIG_HOME','XDG_DATA_HOME','XDG_STATE_HOME'):
            path=root/key.lower();path.mkdir();os.environ[key]=str(path)
        for key in ('HTTP_PROXY','HTTPS_PROXY','ALL_PROXY','http_proxy','https_proxy','all_proxy'):os.environ[key]='http://127.0.0.1:9'
        os.environ.update(NO_PROXY='127.0.0.1,localhost',no_proxy='127.0.0.1,localhost')
        program=root/'program';program.mkdir();dl=root/'downloads';dl.mkdir();state=root/'runtime'/'state'
        with support.LocalOnly() as guard:
          import tkinter as tk
          with patch.object(tk.Tk,'__init__',fail_gui),patch.object(tk.Toplevel,'__init__',fail_gui):
            import engine,job_history,desktop_manager,task_center
            from bridge_submission_policy import JobSubmissionResult
            from failure_policy import smart_retry_payload
            ctx=SimpleNamespace(app_dir=lambda:program,default_download_dir=lambda:dl,state_dir=lambda:state,job_to_payload=engine.job_to_payload,APP_NAME=engine.APP_NAME)
            fail_count=0;lock=threading.Lock()
            class Handler(http.server.BaseHTTPRequestHandler):
                def log_message(self,*_):pass
                def do_GET(self):
                    nonlocal fail_count
                    u=urlsplit(self.path);q=parse_qs(u.query);variant=q.get('variant',['A'])[0]
                    if u.path not in ('/plain.wav','/asset.wav','/failed.wav') or variant not in ('A','B'):
                        self.send_error(404);return
                    with lock:
                        failed=u.path=='/failed.wav' and variant=='B' and fail_count==0
                        if failed:fail_count+=1
                        status=503 if failed else 200
                        data=b'Owned temporary fixture failure' if failed else b if variant=='B' else a
                        report['requests'].append({'path':u.path,'variant':variant,'hasSyntheticPrivateMarker':q.get('token')==[MARKER],'status':status,'bytes':len(data),'sha256':sha(data)})
                    self.send_response(status);self.send_header('Content-Type','text/plain' if failed else 'audio/wav');self.send_header('Content-Length',str(len(data)));self.end_headers();self.wfile.write(data)
            guard.phase='server';server=http.server.ThreadingHTTPServer(('127.0.0.1',0),Handler);guard.port=server.server_port;guard.phase='run';thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
            origin=f'http://127.0.0.1:{server.server_port}'
            def fetch(url):
                u=urlsplit(url);assert u.scheme=='http' and u.hostname=='127.0.0.1' and u.port==guard.port and not u.username and not u.password and not u.fragment
                conn=http.client.HTTPConnection(u.hostname,u.port,timeout=4)
                try:
                    conn.request('GET',u.path+('?' + u.query if u.query else ''))
                    response=conn.getresponse();data=response.read(65537);assert len(data)<65536 and int(response.getheader('Content-Length'))==len(data)
                    return response.status,data
                finally:conn.close()
            guard_file=dl/'unrelated-owned-preserve.txt';guard_file.write_bytes(b'Owned unrelated fixture preserve');guard_before=ident(guard_file)
            originals={}
            def save_history(name,url,expect,failed=False):
                code,body=fetch(url)
                if failed:
                    ck(name+'_actual_original_HTTP_503',code==503)
                    path=None;detail='HTTP Error 503 Service Unavailable '+url
                else:
                    ck(name+'_actual_original_HTTP_and_SHA',code==200 and body==expect)
                    path=dl/(name+'-original.wav');path.write_bytes(body);originals[name]=(path,ident(path));detail='Owned successful fixture'
                job=engine.Job(source_url=url,include_audio=True,video_quality='best',audio_quality='best',browser='none')
                record=job_history._history_record(ctx,job,{'state':'failed' if failed else 'completed','detail':detail},path,1.0)
                item=job_history.append_history(ctx,record);assert item is not None
                reloaded=[r for r in job_history.load_history(ctx) if r['id']==item['id']];assert len(reloaded)==1 and reloaded[0]==item
                return reloaded[0]
            def retry(name,item,smart=False,legacy_answer=None,smart_ui=False,source_override=None):
                event=threading.Event();calls=[];notices=[];questions=[]
                class Owner:
                    def after(self,_ms,fn):fn();event.set()
                    def _submit_history_retry_job(self,payload,receipt):
                        try:
                            # Actual validated Job conversion after the real
                            # history retry worker selected the payload.
                            job=engine.job_from_payload(payload);u=urlsplit(job.source_url)
                            code,data=fetch(job.source_url)
                            path=dl/(name+'-retry.wav')
                            if code==200:
                                assert not path.exists();path.write_bytes(data)
                            calls.append({'path':u.path,'queryPresent':bool(u.query),'queryKeys':sorted(parse_qs(u.query)),'http':code,'sha256':sha(data),'bytes':len(data),'skipArchive':payload.get('skipPreviouslyDownloaded'),'savedFile':path.name if code==200 else None})
                            receipt.set_result(JobSubmissionResult(code==200,'Owned fixture receipt',202 if code==200 else 409,'ACCEPTED' if code==200 else 'BAD_REQUEST'))
                        except BaseException as exc:
                            calls.append({'fixtureError':type(exc).__name__});receipt.set_result(JobSubmissionResult(False,'Owned fixture error',500,'INTERNAL_ERROR'))
                owner=Owner()
                def notice(_title,text,**_):
                    notices.append(str(text));return None
                def ask(_title,text,**kwargs):
                    questions.append({'text':str(text),'default':kwargs.get('default'),'answer':bool(legacy_answer)})
                    return bool(legacy_answer)
                with patch.object(desktop_manager.messagebox,'showinfo',notice),patch.object(desktop_manager.messagebox,'askyesno',ask):
                    if source_override is not None:
                        payload=dict(item.get('retryPayload') or {});payload['sourceUrl']=source_override
                        started=desktop_manager._submit_history_retry(owner,ctx,item,payload)
                    elif smart and smart_ui:
                        task_center._smart_retry(owner,ctx,item,None)
                        started=bool(questions and questions[-1]['answer'])
                    elif smart:
                        payload=smart_retry_payload(item)
                        started=desktop_manager._submit_history_retry(owner,ctx,item,payload) if payload else False
                    else:started=desktop_manager._retry_history_item(owner,ctx,item,None)
                    if started:assert event.wait(5),'actual retry receipt did not settle'
                pending,feedback=desktop_manager._history_retry_status(owner,item)
                assert not pending and not any('fixtureError' in x for x in calls)
                return {'started':started,'dispatches':calls,'notices':notices,'questions':questions,'feedback':feedback}
            # Existing pure path identity remains retryable.
            plain=save_history('plain',origin+'/plain.wav',a)
            plain_retry=retry('plain',plain);report['cases']['plain']={'retryable':plain['retryable'],'retry':plain_retry}
            ck('plain_history_exact_source_and_retryable',plain['retryable'] and plain['retryPayload']['sourceUrl']==origin+'/plain.wav')
            ck('plain_actual_retry_fetches_identical_A',plain_retry['started'] and len(plain_retry['dispatches'])==1 and plain_retry['dispatches'][0]['sha256']==sha(a) and not plain_retry['dispatches'][0]['skipArchive'])
            # Nonsecret variant is essential to resource identity. A stripped
            # generic query must not produce an apparently valid retry of A.
            variant=save_history('variant',origin+'/asset.wav?variant=B',b)
            variant_retry=retry('variant',variant);report['cases']['variant']={'retryable':variant['retryable'],'storedSource':variant['sourceUrl'],'storedRetrySource':variant['retryPayload'].get('sourceUrl'),'retry':variant_retry}
            ck('generic_query_stays_redacted_not_persisted',variant['sourceUrl']==origin+'/asset.wav' and 'variant=' not in json.dumps(variant))
            ck('unknown_identity_query_is_not_marked_safe_original_retry',not variant['retryable'] and not variant['retryPayload'].get('sourceUrl'))
            ck('unknown_identity_query_no_wrong_retry_dispatch',not variant_retry['started'] and not variant_retry['dispatches'] and bool(variant_retry['notices']))
            ck('variant_retry_never_saves_default_A_as_B',not any(r.get('sha256')==sha(a) for r in variant_retry['dispatches']))
            # A real original 503 on a query-selected B is followed by an
            # actual smart retry using its saved source. The synthetic private
            # marker is never stored in the report or history.
            failed_url=origin+'/failed.wav?variant=B&token='+MARKER
            failed=save_history('failed',failed_url,b,failed=True)
            smart=retry('failed-smart',failed,smart=True);report['cases']['failed']={'retryable':failed['retryable'],'smartRetryable':failed['smartRetryable'],'failureCategory':failed['failureCategory'],'storedSource':failed['sourceUrl'],'storedRetrySource':failed['retryPayload'].get('sourceUrl'),'retry':smart}
            ck('actual_503_remains_network_diagnostic',failed['failureCategory']=='network')
            ck('unknown_failed_variant_has_no_safe_standard_or_smart_retry',not failed['retryable'] and not failed['smartRetryable'] and smart_retry_payload(failed) is None)
            ck('smart_retry_never_fetches_default_A_for_original_B',not smart['started'] and not smart['dispatches'])
            # Existing known source-identity exception is checked offline
            # with an explicitly fictional identifier, never a network call.
            yt,_host=job_history._retry_source_url('https://www.youtube.com/watch?v=OWNED_NOT_A_REAL_VIDEO_ID&si='+MARKER)
            ck('known_youtube_identity_allowlist_preserved_offline',yt=='https://www.youtube.com/watch?v=OWNED_NOT_A_REAL_VIDEO_ID')
            ck('new_plain_source_has_proof_and_no_prompt',plain.get('retrySourceStatus')==job_history.RETRY_SOURCE_SAFE and not plain_retry['questions'])
            ck('blocked_variant_has_clear_original_link_advice',variant.get('retrySourceStatus')==job_history.RETRY_SOURCE_REQUIRES_ORIGINAL and '重新输入原始链接' in variant.get('failureAdvice','') and any('重新输入原始链接' in n for n in variant_retry['notices']))
            ck('blocked_failed_has_clear_advice_and_no_smart_override',failed.get('retrySourceStatus')==job_history.RETRY_SOURCE_REQUIRES_ORIGINAL and '重新输入原始链接' in failed['failureAdvice'] and not smart_retry_payload({**failed,'retryPayload':{'sourceUrl':origin+'/failed.wav'}}))
            mismatch=retry('mismatched-exact',plain,source_override=origin+'/asset.wav?variant=B')
            ck('actual_lower_dispatch_rejects_source_substitution',not mismatch['started'] and not mismatch['dispatches'])
            # Old sanitized records cannot establish the discarded URL
            # provenance. A user must explicitly choose the historical
            # address, for BOTH real standard and smart UI paths.
            history_path=state/job_history.HISTORY_FILENAME
            saved=json.loads(history_path.read_text(encoding='utf-8'))
            legacy_seed={'id':'legacy-unmarked-owned','state':'failed','label':'Owned legacy sanitized history','sourceUrl':origin+'/display-only.wav','detail':'HTTP Error 503 Service Unavailable','retryPayload':{'sourceUrl':origin+'/plain.wav','browser':'none','includeAudio':True}}
            raw_legacy={'id':'legacy-raw-unknown-query','state':'failed','label':'Owned legacy raw synthetic fixture','sourceUrl':origin+'/asset.wav','detail':'HTTP Error 503 Service Unavailable','retryPayload':{'sourceUrl':origin+'/asset.wav?variant=B&token='+MARKER,'batchId':'a'*32,'batchIndex':2,'batchSize':4,'browser':'none'}}
            history_path.write_text(json.dumps([legacy_seed,raw_legacy,*saved],ensure_ascii=False),encoding='utf-8');legacy_disk=history_path.read_bytes()
            def row(id):
                values=[x for x in job_history.load_history(ctx) if x['id']==id];assert len(values)==1;return values[0]
            legacy=row(legacy_seed['id']);raw_blocked=row(raw_legacy['id'])
            ck('legacy_read_does_not_rewrite_history_or_infer_provenance',history_path.read_bytes()==legacy_disk and 'retrySourceStatus' not in legacy and legacy['retryable'] and legacy['smartRetryable'] and job_history.retry_source_advice(legacy)==job_history.RETRY_SOURCE_LEGACY_ADVICE)
            ck('legacy_raw_unknown_query_has_no_unsafe_dispatch_authority',raw_blocked['retrySourceStatus']==job_history.RETRY_SOURCE_REQUIRES_ORIGINAL and not raw_blocked['retryable'] and not raw_blocked['smartRetryable'] and raw_blocked['retryPayload']=={})
            ck('legacy_raw_unknown_query_batch_metadata_preserved',tuple(raw_blocked[k] for k in ('batchId','batchIndex','batchSize'))==('a'*32,2,4))
            cancel=retry('legacy-standard-cancel',legacy,legacy_answer=False)
            agree=retry('legacy-standard-confirm',legacy,legacy_answer=True)
            smart_cancel=retry('legacy-smart-cancel',legacy,smart=True,legacy_answer=False,smart_ui=True)
            smart_agree=retry('legacy-smart-confirm',legacy,smart=True,legacy_answer=True,smart_ui=True)
            report['legacyConsent']={'standardCancel':cancel,'standardConfirm':agree,'smartCancel':smart_cancel,'smartConfirm':smart_agree}
            ck('legacy_standard_default_no_warning_before_http',len(cancel['questions'])==1 and cancel['questions'][0]['default']=='no' and '无法核实' in cancel['questions'][0]['text'] and not cancel['started'] and not cancel['dispatches'])
            ck('legacy_standard_confirm_only_saved_historical_address',len(agree['questions'])==1 and agree['started'] and len(agree['dispatches'])==1 and agree['dispatches'][0]['path']=='/plain.wav' and agree['dispatches'][0]['sha256']==sha(a))
            ck('legacy_smart_default_no_warning_before_http',len(smart_cancel['questions'])==1 and smart_cancel['questions'][0]['default']=='no' and '无法核实' in smart_cancel['questions'][0]['text'] and not smart_cancel['started'] and not smart_cancel['dispatches'])
            ck('legacy_smart_confirm_only_saved_historical_address',len(smart_agree['questions'])==1 and smart_agree['started'] and len(smart_agree['dispatches'])==1 and smart_agree['dispatches'][0]['path']=='/plain.wav' and smart_agree['dispatches'][0]['sha256']==sha(a))
            raw_attempt=retry('raw-legacy-blocked',raw_blocked)
            ck('raw_legacy_unsafe_action_no_http_even_direct_call',not raw_attempt['started'] and not raw_attempt['dispatches'])
            # Real production batch identity wrapper; terminal history must
            # preserve safe group metadata even when the original source
            # cannot be retained. No new transfer is needed for this control.
            from batch_identity import install_batch_identity_policy
            install_batch_identity_policy(engine);ctx.job_to_payload=engine.job_to_payload
            group=engine.job_from_payload({'sourceUrl':origin+'/asset.wav?variant=B&token='+MARKER,'batchId':'b'*32,'batchIndex':3,'batchSize':5})
            g_record=job_history._history_record(ctx,group,{'state':'failed','detail':'HTTP Error 503 Service Unavailable'},None,0)
            g_saved=job_history.append_history(ctx,g_record);assert g_saved is not None;g_reload=row(g_saved['id'])
            ck('new_unknown_query_batch_identity_persists_after_real_append_reload',g_reload['retrySourceStatus']==job_history.RETRY_SOURCE_REQUIRES_ORIGINAL and g_reload['retryPayload']=={} and tuple(g_reload[k] for k in ('batchId','batchIndex','batchSize'))==('b'*32,3,5))
            ck('unrelated_append_preserves_legacy_address_and_no_inferred_marker',row(legacy_seed['id'])==legacy and tuple(row(raw_legacy['id'])[k] for k in ('batchId','batchIndex','batchSize'))==('a'*32,2,4))
            # No actual external URL requests. Only the source-policy
            # function is invoked on fictional identity strings.
            safe_known='https://www.youtube.com/watch?v=OWNED_NOT_REAL&list=OWNED_LIST&index=2'
            ck('known_youtube_safe_tracking_and_identity_fields_preserved',job_history._retry_source_url(safe_known+'&si='+MARKER+'&feature=share')[0]==safe_known)
            invalid_queries=[safe_known+'&variant=other',safe_known+'&v=other','https://www.youtube.com/watch?si='+MARKER,'https://www.youtube.com/watch?v='+('a'*201),safe_known+'&token='+MARKER,'https://www.youtube.com/watch?v=','https://www.youtube.com/watch?v=bad%20id']
            ck('unknown_duplicate_truncated_empty_youtube_identity_never_retryable',all(not job_history._retry_source_url(u)[0] for u in invalid_queries))
            unsafe_payload={'sourceUrl':origin+'/asset.wav?variant=B&token='+MARKER,'batchId':'c'*32,'batchIndex':1,'batchSize':2}
            ck('direct_retry_payload_sanitation_blocks_raw_unknown_query',job_history._safe_retry_payload(unsafe_payload)=={})
            # If an original user-info/fragment field was stripped under the
            # prior privacy policy, it cannot establish exact provenance.
            unverified_job=engine.Job(source_url=origin+'/plain.wav#'+MARKER)
            unverified_record=job_history._history_record(ctx,unverified_job,{'state':'failed','detail':'HTTP Error 503 Service Unavailable'},None,0)
            u_saved=job_history.append_history(ctx,unverified_record);assert u_saved is not None
            ck('redacted_fragment_not_falsely_certified_as_exact_original',u_saved['retrySourceStatus']==job_history.RETRY_SOURCE_UNVERIFIED and u_saved['retryPayload']['sourceUrl']==origin+'/plain.wav' and job_history.retry_source_advice(u_saved)==job_history.RETRY_SOURCE_LEGACY_ADVICE)
            raw=history_path.read_text(encoding='utf-8')
            ck('durable_history_has_no_private_marker_or_unknown_query',MARKER not in raw and 'variant=' not in raw and 'token=' not in raw)
            ck('original_files_and_unrelated_fixture_unchanged',all(ident(p)==expected for p,expected in originals.values()) and ident(guard_file)==guard_before)
            ck('all_requests_only_owned_loopback',bool(guard.connections) and all(c['host']=='127.0.0.1' and c['port']==guard.port for c in guard.connections))
            ck('no_unexpected_gui_or_io',not report['forbiddenGui'] and not guard.denied)
            report['pythonIsolation']=guard.report()
            report['historyRows']=len(job_history.load_history(ctx))
          server.shutdown();server.server_close();thread.join(3);server=None
      after=support.identity(source);report['sourceAfter']=after;ck('exact_source_clean_unchanged',after==before)
      # Do not retain any fixture marker text in outward evidence.
      assert MARKER not in json.dumps(report,ensure_ascii=False)
      report['passed']=all(report['checks'].values())
    except BaseException:
      report['exception']=traceback.format_exc().replace(MARKER,'<synthetic-marker-redacted>');report['passed']=False
      raise
    finally:
      if server is not None:server.shutdown();server.server_close()
      (out/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
      print(json.dumps({'passed':report.get('passed',False),'checks':len(report['checks']),'failed':[n for n,v in report['checks'].items() if not v]}),flush=True)
    return 0 if report['passed'] else 1
if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--source',type=Path,required=True);p.add_argument('--expect-commit',required=True);p.add_argument('--expect-tree',required=True);p.add_argument('--out',type=Path,required=True);raise SystemExit(main(p.parse_args()))
