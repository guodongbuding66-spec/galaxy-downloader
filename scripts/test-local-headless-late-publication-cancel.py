"""Real Headless HTTP cancellation between two actual no-replace publications.

Two locally generated silent MP4s are downloaded by the real yt-dlp and
Headless worker. Only the fixture URL admission and scheduling immediately
AFTER the real first primary publication are controlled. Actual auth, queue,
worker, cancel, receipt guards, bytes, retry and API state are unmodified.
"""
from __future__ import annotations

import argparse
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request,urlopen
from urllib.parse import urlsplit

TOKEN='owned-r128-headless-late-publication-test'


def source_identity(source):
    def git(*args):
        return subprocess.check_output(['git','-C',str(source),*args],text=True).strip()
    return {'commit':git('rev-parse','HEAD'),'tree':git('rev-parse','HEAD^{tree}'),
            'clean':not bool(git('status','--porcelain'))}


def digest(path):return hashlib.sha256(path.read_bytes()).hexdigest()


def run(args):
    source=args.source.resolve();before=source_identity(source)
    assert before['clean'] and before['commit']==args.expect_commit and before['tree']==args.expect_tree
    out=args.out.resolve();out.mkdir(parents=True,exist_ok=False);sys.path[:0]=[str(source/'scripts'),str(source/'local-engine')]
    report={'scope':__doc__,'sourceBefore':before,'checks':{},'cases':{},'fixtureRequests':[],
            'forbiddenNetwork':[],'stateTransitions':{},'publishedAtBarrier':{},'passed':False}
    def check(name,value):
        report['checks'][name]=bool(value);print('PASS' if value else 'FAIL',name,flush=True)
    def file_info(path):
        st=path.stat();return {'name':path.name,'sha256':digest(path),'bytes':st.st_size,'dev':st.st_dev,'ino':st.st_ino}
    def files_under(root):return {p.name:file_info(p) for p in sorted(root.glob('*.mp4')) if p.is_file() and not p.is_symlink()}
    try:
        with tempfile.TemporaryDirectory(prefix='owned-r128-headless-cancel-') as tmp:
            base=Path(tmp);downloads=base/'downloads';assets=base/'assets';state=base/'state';program=base/'program'
            for p in (downloads,assets,state,program):p.mkdir()
            from native_test_runtime import isolated_runtime
            os.environ.update(isolated_runtime(base/'runtime'))
            for key,name in (('HOME','home'),('XDG_CONFIG_HOME','config'),('XDG_CACHE_HOME','cache'),
                             ('XDG_DATA_HOME','data-home'),('XDG_STATE_HOME','state-home')):
                p=base/name;p.mkdir();os.environ[key]=str(p)
            os.environ.update({k:'http://127.0.0.1:9' for k in ('HTTP_PROXY','HTTPS_PROXY','ALL_PROXY','http_proxy','https_proxy','all_proxy')})
            os.environ.update(NO_PROXY='127.0.0.1,localhost',no_proxy='127.0.0.1,localhost')
            ffmpeg,ffprobe=shutil.which('ffmpeg'),shutil.which('ffprobe');assert ffmpeg and ffprobe
            clips={}
            for key,flt in (('A','testsrc2=size=112x80:rate=8'),('B','color=red:size=112x80:rate=8')):
                p=assets/f'{key}.mp4'
                subprocess.run([ffmpeg,'-nostdin','-hide_banner','-loglevel','error','-f','lavfi','-i',flt,
                                '-t','1.5','-an','-c:v','libx264','-threads','1','-movflags','+faststart',str(p)],check=True,timeout=20)
                probe=json.loads(subprocess.check_output([ffprobe,'-v','error','-show_entries','stream=codec_type,codec_name,width,height:format=duration','-of','json',str(p)],timeout=10))
                clips[key]=p.read_bytes();report.setdefault('ownedAssets',{})[key]={'sha256':digest(p),'bytes':p.stat().st_size,'probe':probe}
            known_hashes={key:hashlib.sha256(data).hexdigest() for key,data in clips.items()}
            check('two_distinct_real_silent_self_generated_mp4s',len(set(known_hashes.values()))==2 and all(
                  [stream['codec_type'] for stream in asset['probe']['streams']]==['video']
                  and abs(float(asset['probe']['format']['duration'])-1.5)<.1 for asset in report['ownedAssets'].values()))
            guard=downloads/'owned-unrelated-guard.txt';guard.write_text('Owned unrelated file stays unchanged\n',encoding='utf-8');guard_before=file_info(guard)
            html=b'<!doctype html><html><head><title>Owned Collection</title></head><body><video controls src="/collection/one.mp4"></video><video controls src="/collection/two.mp4"></video></body></html>'
            paths={'/collection/index.html':(html,'text/html; charset=utf-8'),'/collection/one.mp4':(clips['A'],'video/mp4'),'/collection/two.mp4':(clips['B'],'video/mp4')}
            replacement_html=html.replace(b'Owned Collection',b'Owned Replacement Collection').replace(b'/collection/',b'/replacement/')
            paths.update({'/replacement/index.html':(replacement_html,'text/html; charset=utf-8'),
                          '/replacement/one.mp4':(clips['A'],'video/mp4'),'/replacement/two.mp4':(clips['B'],'video/mp4')})
            lock=threading.Lock()
            class Fixture(BaseHTTPRequestHandler):
                def log_message(self,*_):pass
                def serve(self,body):
                    path=urlsplit(self.path).path
                    if path not in paths:self.send_error(404);return
                    payload,ctype=paths[path];total=len(payload);start,end=0,total-1
                    header=self.headers.get('Range')
                    if header:
                        parts=header.removeprefix('bytes=').split('-',1)
                        try:start=int(parts[0]);end=min(int(parts[1]),end) if parts[1] else end
                        except (ValueError,IndexError):self.send_error(416);return
                        if start<0 or start>end:self.send_error(416);return
                    data=payload[start:end+1]
                    with lock:report['fixtureRequests'].append({'path':path,'method':self.command,'range':header,'bytes':len(data) if body else 0})
                    self.send_response(206 if header else 200);self.send_header('Content-Type',ctype)
                    self.send_header('Content-Length',str(len(data)));self.send_header('Accept-Ranges','bytes')
                    if header:self.send_header('Content-Range',f'bytes {start}-{end}/{total}')
                    self.end_headers()
                    if body:
                        try:self.wfile.write(data)
                        except OSError:pass
                def do_GET(self):self.serve(True)
                def do_HEAD(self):self.serve(False)
            fixture=ThreadingHTTPServer(('127.0.0.1',0),Fixture)
            fixture_thread=threading.Thread(target=fixture.serve_forever,daemon=True);fixture_thread.start()
            source_url=f'http://127.0.0.1:{fixture.server_port}/collection/index.html'
            replacement_url=f'http://127.0.0.1:{fixture.server_port}/replacement/index.html'
            import headless_service as hs
            from headless_api import GalaxyApiServer
            from headless_media_api import HeadlessMediaContext,HeadlessMediaApi
            from native_media_output import MediaOutputSession
            from url_policy import validated_public_http_url
            media=HeadlessMediaApi(downloads,context=HeadlessMediaContext(program,state,downloads))
            runtime=hs.HeadlessRuntime(downloads,max_queue_size=2)
            server=GalaxyApiServer(('127.0.0.1',0),runtime,TOKEN,'127.0.0.1',media)
            api_thread=threading.Thread(target=server.serve_forever,daemon=True);api_thread.start()
            origin=f'http://127.0.0.1:{server.server_port}'
            approved_ports={fixture.server_port,server.server_port}
            real_connect=socket.socket.connect;real_connect_ex=socket.socket.connect_ex;real_getaddrinfo=socket.getaddrinfo
            def verify_addr(address):
                if not isinstance(address,tuple) or len(address)<2 or address[0] not in ('127.0.0.1','localhost') or address[1] not in approved_ports:
                    report['forbiddenNetwork'].append('non-fixture socket address blocked')
                    raise AssertionError('Only owned fixture/API loopback sockets permitted')
            def guard_connect(sock,address):verify_addr(address);return real_connect(sock,address)
            def guard_connect_ex(sock,address):verify_addr(address);return real_connect_ex(sock,address)
            def guard_getaddrinfo(host,port,*aa,**kw):
                try:verify_addr((host,int(port)))
                except (TypeError,ValueError):raise AssertionError('Unexpected service resolution')
                return real_getaddrinfo(host,port,*aa,**kw)
            def api(path,method='GET',payload=None):
                headers={'Authorization':'Bearer '+TOKEN,'Accept':'application/json'}
                if payload is not None:headers['Content-Type']='application/json'
                request=Request(origin+path,method=method,headers=headers,data=json.dumps(payload).encode() if payload is not None else None)
                try:
                    with urlopen(request,timeout=7) as r:return r.status,json.load(r)
                except HTTPError as e:
                    with e:return e.code,json.load(e)
            def job(job_id):
                code,data=api('/v1/jobs/'+job_id);assert code==200,data;return data['job']
            def wait_terminal(job_id,label):
                deadline=time.monotonic()+25;states=[]
                while time.monotonic()<deadline:
                    row=job(job_id);key=(row['state'],row['progress'],row['verifiedOutputCount'],row['attempt'])
                    if not states or states[-1]!=key:states.append(key)
                    if row['state'] in hs.TERMINAL_STATES:
                        report['stateTransitions'][label]=states;return row
                    time.sleep(.05)
                raise AssertionError(f'{label} terminal wait exceeded: {row}')
            def recovery_files(row):
                name=row.get('recoveryDirectoryName') or ''
                if not name:return {}
                assert name.startswith('.galaxy-media-') and '/' not in name and '\\' not in name
                recovery=base/name;assert recovery.is_dir() and not recovery.is_symlink()
                return {str(p.relative_to(recovery)):file_info(p) for p in sorted(recovery.rglob('*.mp4')) if p.is_file() and not p.is_symlink()}
            payload={'sourceUrl':source_url,'includeAudio':False,'browser':'none','collectionMode':'selected','selectedItems':[1,2]}
            published=threading.Event();release=threading.Event();gate={'armed':True,'reportKey':'publishedAtBarrier'}
            real_publish=MediaOutputSession._publish_one
            def gated_publish(session,source,*,primary):
                result=real_publish(session,source,primary=primary)
                if primary and gate['armed']:
                    gate['armed']=False
                    target,reused=result
                    assert target.is_relative_to(downloads) and target.is_file() and not target.is_symlink() and not reused
                    evidence=file_info(target);evidence['sourcePrimaryVerifiedByPublisher']=True
                    report[gate['reportKey']]=evidence
                    published.set()
                    if not release.wait(15):raise AssertionError('Timed out awaiting actual HTTP cancel request')
                return result
            def allow_only_fixture(value):
                return value if value in (source_url,replacement_url) else validated_public_http_url(value)
            try:
                with (patch.object(socket.socket,'connect',guard_connect),patch.object(socket.socket,'connect_ex',guard_connect_ex),
                      patch.object(socket,'getaddrinfo',guard_getaddrinfo)):
                    denied_code,denied=api('/v1/download','POST',payload)
                    check('production_loopback_admission_still_rejects_without_fixture_hook',denied_code>=400 and not report['fixtureRequests'] and not runtime.list_jobs())
                    with (patch.object(hs,'validated_public_http_url',side_effect=allow_only_fixture),
                          patch.object(MediaOutputSession,'_publish_one',gated_publish)):
                        code,accepted=api('/v1/download','POST',payload);assert code==202,accepted;job_id=accepted['job']['id']
                        assert published.wait(20),job(job_id)
                        at_barrier=files_under(downloads)
                        before_cancel=job(job_id)
                        check('real_first_publication_exists_before_cancel',len(at_barrier)==1 and report['publishedAtBarrier']['name'] in at_barrier
                              and at_barrier[report['publishedAtBarrier']['name']]['sha256']==known_hashes['A']
                              and before_cancel['state']=='running' and before_cancel['attempt']==1)
                        cancel_code,cancel_response=api('/v1/jobs/'+job_id+'/cancel','POST')
                        check('actual_http_cancel_accepted_while_publication_blocked',cancel_code==200 and cancel_response['job']['id']==job_id
                              and cancel_response['job']['state']=='cancelling')
                        release.set();terminal=wait_terminal(job_id,'cancelled')
                        after=files_under(downloads);retained=recovery_files(terminal)
                        code,listed=api('/v1/jobs');assert code==200
                        code,status=api('/v1/status');assert code==200
                        report['cases']['cancelled']={'beforeCancel':before_cancel,'cancelHttpCode':cancel_code,'cancelReceipt':cancel_response['job'],
                            'terminal':terminal,'actualFiles':after,'recoveryFiles':retained,
                            'listed':next(r for r in listed['jobs'] if r['id']==job_id),
                            'statusListed':next(r for r in status['jobs'] if r['id']==job_id)}
                        check('cancelled_is_terminal_not_completion',terminal['state']=='cancelled' and terminal['outputOutcome']=='cancelled'
                              and terminal['progress']<100 and terminal['attempt']==1)
                        check('already_published_first_file_preserved_exact_identity_and_hash',after==at_barrier and guard_before==file_info(guard))
                        check('second_download_remains_private_not_published_after_cancel',len(after)==1
                              and any(r['sha256']==known_hashes['B'] for r in retained.values())
                              and all(r['sha256']!=known_hashes['B'] for r in after.values()))
                        check('cancelled_receipt_counts_actual_verified_published_primary',terminal['verifiedOutputCount']==len(after)==1
                              and terminal['verifiedItemCount']==1)
                        check('cancelled_receipt_expected_selected_count_is_retained',terminal['expectedItemCount']==2)
                        check('cancelled_terminal_progress_matches_verified_selected_ratio',terminal['progress']==50.0)
                        check('cancelled_receipt_detail_honestly_discloses_retained_verified_prefix',
                              '1' in terminal['detail'] and any(text in terminal['detail'].lower() for text in ('verified','核验','核对')))
                        check('actual_jobs_and_status_consistent_with_cancelled_terminal',report['cases']['cancelled']['listed']==terminal
                              and report['cases']['cancelled']['statusListed']==terminal)
                        check('cancelled_public_payload_no_private_path_or_credential',str(base) not in json.dumps(terminal)
                              and TOKEN not in json.dumps(terminal))
                        # An ordinary Headless retry has no verified cross-job
                        # reuse by design. It must not overwrite the first
                        # file or report an unverified complete collection.
                        retry_code,retry_receipt=api('/v1/jobs/'+job_id+'/retry','POST')
                        check('actual_retry_same_job_new_attempt',retry_code==202 and retry_receipt['job']['id']==job_id
                              and retry_receipt['job']['attempt']==2 and retry_receipt['job']['state'] in ('queued','running'))
                        retry_terminal=wait_terminal(job_id,'retry');retry_after=files_under(downloads)
                        report['cases']['retry']={'httpCode':retry_code,'receipt':retry_receipt['job'],'terminal':retry_terminal,'actualFiles':retry_after,
                                                  'recoveryFiles':recovery_files(retry_terminal)}
                        check('retry_preserves_original_first_identity_and_publishes_only_second',len(retry_after)==2
                              and all(retry_after[k]==v for k,v in after.items())
                              and {r['sha256'] for r in retry_after.values()}==set(known_hashes.values()) and file_info(guard)==guard_before)
                        check('retry_without_reuse_reports_partial_not_false_complete',retry_terminal['state']=='failed'
                              and retry_terminal['outputOutcome']=='partial' and retry_terminal['verifiedOutputCount']==1
                              and retry_terminal['verifiedItemCount']==1 and retry_terminal['expectedItemCount']==2 and retry_terminal['progress']<100)
                        check('real_fixture_two_mp4s_were_received_on_both_attempts',all(sum(r['method']=='GET' and r['path']==p for r in report['fixtureRequests'])>=2
                              for p in ('/collection/one.mp4','/collection/two.mp4')))
                        # Negative control: another owned collection publishes
                        # one true file, but a concurrent owned replacement
                        # changes the named target identity before cancellation.
                        # A publication event alone is not final-path authority.
                        gate.update(armed=True,reportKey='replacementBarrier');published.clear();release.clear()
                        code,accepted=api('/v1/download','POST',{**payload,'sourceUrl':replacement_url});assert code==202
                        replacement_id=accepted['job']['id'];assert published.wait(20),job(replacement_id)
                        replacement_barrier=report['replacementBarrier'];target=downloads/replacement_barrier['name']
                        assert target.name not in retry_after and replacement_barrier['sha256']==known_hashes['A']
                        replacement_file=base/'owned-concurrent-replacement.mp4';shutil.copyfile(assets/'B.mp4',replacement_file)
                        os.replace(replacement_file,target);replacement_identity=file_info(target)
                        check('replacement_negative_control_changes_file_identity_and_bytes',replacement_identity['ino']!=replacement_barrier['ino']
                              and replacement_identity['sha256']==known_hashes['B'])
                        cancel_code,cancel_response=api('/v1/jobs/'+replacement_id+'/cancel','POST')
                        assert cancel_code==200 and cancel_response['job']['state']=='cancelling'
                        release.set();replaced_terminal=wait_terminal(replacement_id,'replacement-cancel');replaced_files=files_under(downloads)
                        replaced_recovery=recovery_files(replaced_terminal)
                        report['cases']['replacementCancelled']={'terminal':replaced_terminal,'actualFiles':replaced_files,
                            'recoveryFiles':replaced_recovery,'actualReplacement':replacement_identity,'cancelReceipt':cancel_response['job']}
                        check('replacement_cancelled_receipt_does_not_count_invalidated_publication',replaced_terminal['state']=='cancelled'
                              and replaced_terminal['outputOutcome']=='cancelled' and replaced_terminal['verifiedOutputCount']==0
                              and replaced_terminal['verifiedItemCount']==0 and replaced_terminal['expectedItemCount']==2
                              and replaced_terminal['progress']==0.0 and 'verified final file' not in replaced_terminal['detail'])
                        check('replacement_and_earlier_user_files_untouched_and_unpublished_second_private',
                              replaced_files=={**retry_after,target.name:replacement_identity}
                              and guard_before==file_info(guard) and any(r['sha256']==known_hashes['B'] for r in replaced_recovery.values()))
                check('no_non_fixture_network_connected_or_attempted',not report['forbiddenNetwork'])
            finally:
                release.set();runtime.stop();server.shutdown();server.server_close();api_thread.join(timeout=4)
                fixture.shutdown();fixture.server_close();fixture_thread.join(timeout=4)
        report['sourceAfter']=source_identity(source);check('source_unchanged',report['sourceAfter']==before)
        report['passed']=all(report['checks'].values())
    except BaseException:
        import traceback
        report['exception']=traceback.format_exc();raise
    finally:
        (out/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
        print(json.dumps({'passed':report['passed'],'checks':len(report['checks']),
                          'failed':[k for k,v in report['checks'].items() if not v]},ensure_ascii=False))
    return 0 if report['passed'] else 1


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--source',type=Path,default=Path(__file__).resolve().parents[1]);p.add_argument('--expect-commit',required=True);p.add_argument('--expect-tree',required=True);p.add_argument('--out',type=Path,required=True)
    raise SystemExit(run(p.parse_args()))
