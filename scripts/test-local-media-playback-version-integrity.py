"""Real HTTP playback version and bounded read verification.

Production /v1/media/playback only, true SQLite index and owned loopback.
Two tiny self-authored silent H.264 videos use valid MP4 free boxes to extend
their file sizes beyond two 1 MiB reads. No large decoded images, external
media, GUI, user files or additional dependencies. Read telemetry wraps the
real opened file without altering read arguments or bytes. Scheduled mutation
is controlled test timing, not evidence of a naturally occurring race.
"""
from __future__ import annotations
import argparse, hashlib, http.client, importlib.util, json, os, re, shutil, struct, subprocess, sys, tempfile, threading, time
from pathlib import Path
from urllib.parse import urlsplit
from unittest.mock import patch

SUPPORT=Path(__file__).with_name('test-local-media-playback-read-identity.py')
assert SUPPORT.is_file(), 'the frozen original81 support must be present'
spec=importlib.util.spec_from_file_location('r133_version_support',SUPPORT)
support=importlib.util.module_from_spec(spec);spec.loader.exec_module(support)
TOKEN=support.TOKEN
BLOCK=1024*1024
LENGTH=2*BLOCK+65536
LARGE_START=65536
LARGE_END=LARGE_START+BLOCK+16383
SMALL_START=LARGE_START
SMALL_END=SMALL_START+63


def make_large_videos(root,ffmpeg,ffprobe):
    path,other,_,_,_,_,_ = support.make_videos(root,ffmpeg,ffprobe)
    # Same actual tiny video, valid trailing free boxes with distinct bytes.
    # This exercises I/O size/stream boundaries, not large decoded pixels.
    for p,byte in ((path,0xa3),(other,0x4c)):
        n=LENGTH-p.stat().st_size;assert n>2*BLOCK-8192
        with p.open('ab') as f:
            f.write(struct.pack('>I4s',n,b'free'))
            remaining=n-8
            while remaining:
                count=min(BLOCK,remaining);f.write(bytes([byte])*count);remaining-=count
    fixtures={}
    for p in (path,other):
        probe=json.loads(subprocess.check_output([ffprobe,'-v','error','-show_entries','stream=codec_type,codec_name,width,height:format=duration','-of','json',str(p)],text=True,timeout=15))
        assert len(probe['streams'])==1 and probe['streams'][0]['codec_type']=='video' and probe['streams'][0]['codec_name']=='h264'
        assert probe['streams'][0]['width']==96 and probe['streams'][0]['height']==64 and abs(float(probe['format']['duration'])-1.5)<.1
        fixtures[p.name]={'identity':support.file_identity(p),'sha256':support.sha(p.read_bytes()),'probe':probe}
    a,b=path.read_bytes(),other.read_bytes()
    assert len(a)==len(b)==LENGTH and a!=b and a[LARGE_START:LARGE_END+1]!=b[LARGE_START:LARGE_END+1]
    return path,other,a,b,fixtures


def request(port,path,method='GET',headers=None):
    assert path.startswith('/v1/') and not urlsplit(path).netloc
    conn=http.client.HTTPConnection('127.0.0.1',port,timeout=8)
    reply={'status':None,'headers':{},'body':b'','error':None}
    try:
        conn.request(method,path,body=b'{}' if method=='POST' else None,headers={'Connection':'close',**(headers or {})})
        response=conn.getresponse();reply['status']=response.status
        reply['headers']={k.lower():v for k,v in response.getheaders()}
        # Bound the client-side observation by the owned fixture size.
        try:
            reply['body']=response.read(LENGTH+4096)
            size=reply['headers'].get('content-length')
            if method!='HEAD' and size is not None and len(reply['body'])!=int(size):
                reply['error']='incomplete declared content length'
        except http.client.IncompleteRead as exc:
            reply['body']=exc.partial;reply['error']='incomplete declared content length'
    except (OSError,http.client.HTTPException) as exc:
        reply['error']=f'{type(exc).__name__}: {exc}'
    finally:conn.close()
    assert len(reply['body'])<=LENGTH+4096
    return reply


def run(args):
    source=args.source.resolve();before=support.identity(source)
    assert before=={'commit':args.expect_commit,'tree':args.expect_tree,'clean':True},before
    out=args.out.resolve();out.mkdir(parents=True,exist_ok=False)
    r={'scope':__doc__,'sourceBefore':before,'checks':{},'cases':{},'blockLimit':BLOCK,'fixtureLength':LENGTH,'passed':False}
    sys.path[:0]=[str(source/'scripts'),str(source/'local-engine')]
    def ck(name,condition):
        assert name not in r['checks'];r['checks'][name]=bool(condition)
        print('PASS' if condition else 'FAIL',name,flush=True)
    def evidence(reply,original=None,alternate=None):
        return support.public_reply(reply,original,alternate)
    def version_error(reply,mode='get'):
        if reply['status']!=409 or reply['error'] is not None or not reply['headers'].get('content-type','').startswith('application/json'):
            return False
        if mode=='head':return not reply['body']
        try:p=json.loads(reply['body'])
        except (ValueError,UnicodeError):return False
        return p.get('ok') is False and p.get('code')=='MEDIA_PLAYBACK_SOURCE_CHANGED' and bool(p.get('error'))
    def exact(reply,body,span=None):
        if span is None:
            return reply['status']==200 and reply['error'] is None and reply['body']==body and reply['headers'].get('content-length')==str(len(body))
        start,end=span
        return (reply['status']==206 and reply['error'] is None and reply['body']==body[start:end+1]
                and reply['headers'].get('content-length')==str(end-start+1)
                and reply['headers'].get('content-range')==f'bytes {start}-{end}/{len(body)}')
    try:
        with tempfile.TemporaryDirectory(prefix='owned-r134-version-') as d:
            root=Path(d)
            from native_test_runtime import isolated_runtime
            os.environ.update(isolated_runtime(root/'runtime'))
            for key,name in (('HOME','home'),('XDG_CONFIG_HOME','config'),('XDG_CACHE_HOME','cache'),('XDG_DATA_HOME','data-home'),('XDG_STATE_HOME','state-home'),('XDG_RUNTIME_DIR','xdg-runtime')):
                p=root/name;p.mkdir(mode=0o700);os.environ[key]=str(p)
            os.environ.update({k:'http://127.0.0.1:9' for k in ('HTTP_PROXY','HTTPS_PROXY','ALL_PROXY','http_proxy','https_proxy','all_proxy')})
            os.environ.update(NO_PROXY='127.0.0.1,localhost',no_proxy='127.0.0.1,localhost')
            for name in ('downloads','program','state'):(root/name).mkdir()
            ffmpeg=str(args.ffmpeg.resolve()) if args.ffmpeg else shutil.which('ffmpeg')
            ffprobe=str(args.ffprobe.resolve()) if args.ffprobe else shutil.which('ffprobe')
            assert ffmpeg and ffprobe
            path,other,a,b,fixtures=make_large_videos(root,ffmpeg,ffprobe);r['fixtures']=fixtures
            original_id=support.file_identity(path);other_id=support.file_identity(other)
            ck('actual_silent_valid_videos_identical_length_distinct_versions',len(a)==len(b)==LENGTH and a!=b and support.sha(a[LARGE_START:LARGE_END+1])!=support.sha(b[LARGE_START:LARGE_END+1]))
            guard=support.LocalOnly()
            with guard:
                from headless_api import GalaxyApiServer,GalaxyApiRequestHandler
                from headless_service import HeadlessRuntime
                from headless_media_api import HeadlessMediaApi,HeadlessMediaContext
                import headless_media_playback_http as playback
                from media_library import sync_media_library,list_media_items,resolve_media_item_path
                assert Path(playback.__file__).resolve()==(source/'local-engine/headless_media_playback_http.py').resolve()
                context=HeadlessMediaContext(root/'program',root/'state',root/'downloads')
                assert sync_media_library(context,[{'state':'completed','filePath':str(path),'fileName':path.name,'label':'Owned test video'}])==1
                items=list_media_items(context);assert len(items)==1
                mid=items[0]['id']
                ck('actual_indexed_media_path_exact',resolve_media_item_path(context,mid)==path)
                runtime=HeadlessRuntime(root/'downloads',max_queue_size=2)
                media=HeadlessMediaApi(root/'downloads',context=context)
                guard.phase='server';server=GalaxyApiServer(('127.0.0.1',0),runtime,TOKEN,'127.0.0.1',media)
                port=server.server_port;guard.port=port;guard.phase='run'
                thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
                registry=playback._MEDIA_PLAYBACK_TICKETS;registry.clear()
                auth={'Authorization':'Bearer '+TOKEN,'Content-Type':'application/json'}
                issue_url=f'/v1/media/{mid}/playback-ticket'
                def issue():
                    reply=request(port,issue_url,'POST',auth)
                    assert reply['status']==200 and reply['error'] is None
                    p=json.loads(reply['body'])['playback']
                    assert p['mediaId']==mid and p['mediaType']=='video' and p['expiresInSeconds']==300
                    assert set(p)=={'mediaId','mediaType','url','expiresInSeconds'}
                    assert re.fullmatch(r'/v1/media/playback/[A-Za-z0-9_-]{32,128}/[a-f0-9]{16,64}',p['url'])
                    assert str(path).encode() not in reply['body'] and TOKEN.encode() not in reply['body']
                    return p['url']
                def req(url,span=None):
                    return request(port,url,headers={'Range':f'bytes={span[0]}-{span[1]}'} if span else None)
                def restore_ok(name):
                    ck(name+'_owned_original_and_other_restored',support.same_original(path,original_id,a) and support.same_original(other,other_id,b))
                    ck(name+'_fresh_ticket_after_restore_original',exact(req(issue(),(SMALL_START,SMALL_END)),a,(SMALL_START,SMALL_END)))
                def overwrite(*,truncate=False):
                    st=path.stat()
                    def mutate():
                        time.sleep(.005)
                        with path.open('r+b') as f:
                            if truncate:f.truncate(LARGE_START+BLOCK)
                            else:f.write(b);f.truncate(len(b))
                            f.flush();os.fsync(f.fileno())
                        os.utime(path,ns=(st.st_atime_ns,st.st_mtime_ns))
                        now=path.stat()
                        return {'sameInode':(st.st_dev,st.st_ino)==(now.st_dev,now.st_ino),'sameMtime':st.st_mtime_ns==now.st_mtime_ns,
                                'ctimeChanged':st.st_ctime_ns!=now.st_ctime_ns,'newSize':now.st_size,'newSha256':support.sha(path.read_bytes())}
                    def restore():
                        path.write_bytes(a);os.utime(path,ns=(st.st_atime_ns,st.st_mtime_ns))
                    return mutate,restore
                def exchange():
                    held=root/'owned-held.mp4'
                    def mutate():
                        os.replace(path,held);path.write_bytes(b)
                        return {'heldIdentity':support.file_identity(held),'newSha256':support.sha(path.read_bytes())}
                    def restore():
                        if held.exists():path.unlink();os.replace(held,path)
                    return mutate,restore

                def observed_request(name,url,span=None,trigger=None,mutation=None,restore=None):
                    trace=[];errors=[];entered=threading.Event();changed=threading.Event()
                    def mark(event,**kw):
                        trace.append({'event':event,'threadId':threading.get_ident(),'timeNs':time.monotonic_ns(),**kw})
                    def gate():
                        mark('handler-paused');entered.set();assert changed.wait(5),'mutation timed out';assert not errors,errors;mark('handler-resumed')
                    def mutate():
                        try:
                            assert entered.wait(5),'specified boundary was not reached'
                            fds=support.current_matching_fds(original_id)
                            mark('owned-mutation-completed',fdEvidence=fds,details=mutation())
                        except BaseException as e:errors.append(f'{type(e).__name__}: {e}');mark('mutation-error')
                        finally:changed.set()
                    original_open=playback.open_verified_download
                    original_send=GalaxyApiRequestHandler.send_response
                    class ObservedRead:
                        # No changes to data or reads; only inspect lengths,
                        # then optionally pause the real event sequence.
                        def __init__(self,handle):self.handle=handle;self.reads=0
                        def __enter__(self):self.handle.__enter__();return self
                        def __exit__(self,*e):return self.handle.__exit__(*e)
                        def __getattr__(self,k):return getattr(self.handle,k)
                        def read(self,n=-1):
                            data=self.handle.read(n);self.reads+=1
                            mark('real-read-returned',number=self.reads,requested=n,actual=len(data),sha256=support.sha(data))
                            if trigger==f'after-read-{self.reads}':gate()
                            return data
                    def observed_open(proof):
                        h=original_open(proof);mark('verified-real-open');return ObservedRead(h)
                    def observed_send(handler,status,message=None):
                        if urlsplit(handler.path).path==url and handler.command=='GET':
                            mark('real-response-started',status=status)
                            if trigger=='before-headers':gate()
                        return original_send(handler,status,message)
                    t=None
                    if mutation:
                        t=threading.Thread(target=mutate,daemon=True);t.start()
                    try:
                        with patch.object(playback,'open_verified_download',observed_open),patch.object(GalaxyApiRequestHandler,'send_response',observed_send):
                            reply=req(url,span)
                        ev=[x['event'] for x in trace]
                        reads=[x for x in trace if x['event']=='real-read-returned']
                        limit_ok=bool(reads) and all(0<x['requested']<=BLOCK and 0<=x['actual']<=x['requested'] for x in reads)
                        ck(name+'_actual_read_operations_bounded',limit_ok)
                        if mutation:
                            ready=(not errors and ev.count('handler-paused')==1 and ev.count('owned-mutation-completed')==1 and ev.count('handler-resumed')==1
                                   and ev.index('handler-paused')<ev.index('owned-mutation-completed')<ev.index('handler-resumed') and
                                   next(x['threadId'] for x in trace if x['event']=='handler-paused')!=next(x['threadId'] for x in trace if x['event']=='owned-mutation-completed'))
                            ck(name+'_real_scheduled_mutation_reached',ready)
                        evd={'trace':trace,'errors':errors,'response':evidence(reply,a if span is None else a[span[0]:span[1]+1],b if span is None else b[span[0]:span[1]+1])}
                        r['cases'][name]=evd
                        return reply,evd
                    finally:
                        if t:t.join(6);assert not t.is_alive()
                        if restore:restore()

                try:
                    ck('ticket_without_bearer_denied',request(port,issue_url,'POST')['status']==401)
                    url=issue()
                    body=request(port,issue_url,'POST',auth)['body']
                    p=json.loads(body)['playback']
                    ck('authorized_ticket_response_contains_no_file_proof_or_private_path',set(p)=={'mediaId','mediaType','url','expiresInSeconds'} and str(path).encode() not in body and TOKEN.encode() not in body and b'proof' not in body)
                    h=support.raw_head(port,url)
                    ck('full_head_exact_length_no_body',h['status']==200 and not h['body'] and h['headers'].get('content-length')==str(LENGTH))
                    # Two true >1MiB normal reads; ensure first verified buffer
                    # precedes success headers and no unbounded read is used.
                    for name,span in (('large-normal-full',None),('large-normal-range',(LARGE_START,LARGE_END))):
                        reply,e=observed_request(name,issue(),span)
                        ck(name+'_exact_success',exact(reply,a,span))
                        ev=[x['event'] for x in e['trace']]
                        ck(name+'_first_actual_read_before_success_response',ev.index('real-read-returned')<ev.index('real-response-started'))
                        ck(name+'_multiple_actual_bounded_blocks',sum(x['event']=='real-read-returned' for x in e['trace'])>=2)
                    # Old ticket must not change source version between range
                    # requests; a newly authorized ticket may read the new
                    # ordinary indexed path. HEAD uses the same version gate.
                    for variant,transform in (('ordinary-replace',exchange),('same-inode-mtime-restored',overwrite)):
                        name='version-across-two-requests-'+variant;url=issue()
                        before_reply=req(url,(SMALL_START,SMALL_END));ck(name+'_first_actual_original_range',exact(before_reply,a,(SMALL_START,SMALL_END)))
                        mutate,restore=transform()
                        try:
                            details=mutate();old=req(url,(SMALL_START,SMALL_END));old_head=support.raw_head(port,url)
                            new=issue();fresh=req(new,(SMALL_START,SMALL_END));fresh_head=support.raw_head(port,new)
                            r['cases'][name]={'mutation':details,'first':evidence(before_reply,a[SMALL_START:SMALL_END+1],b[SMALL_START:SMALL_END+1]),
                                              'oldSecond':evidence(old,a[SMALL_START:SMALL_END+1],b[SMALL_START:SMALL_END+1]),'oldHead':evidence(old_head),
                                              'newTicket':evidence(fresh,b[SMALL_START:SMALL_END+1],a[SMALL_START:SMALL_END+1]),'newHead':evidence(fresh_head)}
                            ck(name+'_old_ticket_explicit_version_failure',version_error(old))
                            ck(name+'_old_ticket_head_explicit_version_failure_no_body',version_error(old_head,'head'))
                            ck(name+'_fresh_authorized_ticket_serves_actual_new_version',exact(fresh,b,(SMALL_START,SMALL_END)))
                            ck(name+'_fresh_head_valid',fresh_head['status']==200 and not fresh_head['body'] and fresh_head['headers'].get('content-length')==str(LENGTH))
                        finally:restore()
                        restore_ok(name)
                    # Issuance itself must not publish a new ticket after the
                    # original real resolver has returned but before opening.
                    name='issuance-changed-after-real-proof'
                    mutate,restore=exchange();entered=threading.Event();changed=threading.Event()
                    marks=[];mutation_errors=[]
                    real_source=playback._playable_source
                    def observed_issue_source(api,requested):
                        result=real_source(api,requested)
                        assert result[0]==mid and Path(result[1])==path
                        marks.append(('real-proof-returned',threading.get_ident()))
                        entered.set();assert changed.wait(5) and not mutation_errors
                        marks.append(('handler-resumed',threading.get_ident()))
                        return result
                    def issue_mutator():
                        try:
                            assert entered.wait(5);details=mutate()
                            marks.append(('owned-replacement',threading.get_ident()))
                            r['cases'][name]={'mutation':details}
                        except BaseException as e:mutation_errors.append(str(e))
                        finally:changed.set()
                    t=threading.Thread(target=issue_mutator,daemon=True);t.start()
                    old_count=len(registry._tickets)
                    try:
                        with patch.object(playback,'_playable_source',observed_issue_source):
                            failed_issue=request(port,issue_url,'POST',auth)
                        r['cases'][name].update({'response':evidence(failed_issue),'trace':marks,'mutationErrors':mutation_errors,
                                                 'ticketsBefore':old_count,'ticketsAfter':len(registry._tickets)})
                        ck(name+'_actual_issuance_mutation_boundary',not mutation_errors and [m[0] for m in marks]==['real-proof-returned','owned-replacement','handler-resumed'] and marks[0][1]!=marks[1][1])
                        ck(name+'_explicit_failure_without_new_ticket',version_error(failed_issue) and len(registry._tickets)==old_count and b'playback' not in failed_issue['body'])
                    finally:
                        t.join(6);assert not t.is_alive();restore()
                    restore_ok(name)
                    # An old internally generated registry-only token is not
                    # independently a file-version authorization.
                    unbound,_=registry.issue(mid)
                    no_proof=req(f'/v1/media/playback/{unbound}/{mid}',(SMALL_START,SMALL_END))
                    r['cases']['internal-unbound-ticket']=evidence(no_proof)
                    ck('internal_unbound_registry_token_cannot_stream_http',no_proof['status']==401 and no_proof['headers'].get('content-type','').startswith('application/json'))
                    name='small-real-read-mutated-before-postcheck'
                    mutate,restore=overwrite()
                    reply,e=observed_request(name,issue(),(SMALL_START,SMALL_END),'after-read-1',mutate,restore)
                    ck(name+'_explicit_failure_before_success_headers',version_error(reply))
                    restore_ok(name)
                    # For a small response, the already read/verified content
                    # remains the original snapshot when a late write occurs
                    # precisely at success header publication.
                    name='small-mutation-at-headers'
                    mutate,restore=overwrite()
                    reply,e=observed_request(name,issue(),(SMALL_START,SMALL_END),'before-headers',mutate,restore)
                    ck(name+'_original_buffer_delivered_exactly',exact(reply,a,(SMALL_START,SMALL_END)))
                    restore_ok(name)
                    # For large responses, success headers already announced
                    # the initial length. Any subsequent change must clearly
                    # interrupt the transfer and withhold the affected block.
                    for name,span,trigger,truncate in (
                        ('large-full-write-at-headers',None,'before-headers',False),
                        ('large-range-truncate-at-headers',(LARGE_START,LARGE_END),'before-headers',True),
                        ('large-full-write-after-real-second-read',None,'after-read-2',False),
                    ):
                        mutate,restore=overwrite(truncate=truncate)
                        reply,e=observed_request(name,issue(),span,trigger,mutate,restore)
                        first=a[:BLOCK] if span is None else a[span[0]:span[0]+BLOCK]
                        status=200 if span is None else 206;length=LENGTH if span is None else span[1]-span[0]+1
                        ck(name+'_only_verified_first_block_then_incomplete_transport',
                           reply['status']==status and reply['body']==first and reply['error']=='incomplete declared content length'
                           and reply['headers'].get('content-length')==str(length))
                        if trigger=='after-read-2':
                            reads=[x for x in e['trace'] if x['event']=='real-read-returned']
                            ck(name+'_actual_second_read_not_transmitted',len(reads)==2 and reads[1]['actual']==BLOCK and len(reply['body'])==reads[0]['actual'])
                        restore_ok(name)
                    ck('no_download_jobs_or_new_files',not runtime.list_jobs() and sorted(x.name for x in (root/'downloads').iterdir())==[path.name])
                finally:
                    registry.clear();runtime.stop();server.shutdown();server.server_close();thread.join(5)
                r['network']=guard.report()
                ck('exact_owned_loopback_only',not guard.denied and bool(guard.connections) and all(x['host']=='127.0.0.1' and x['port']==port for x in guard.connections))
        r['sourceAfter']=support.identity(source);ck('source_unchanged',r['sourceAfter']==before)
        r['passed']=all(r['checks'].values())
    except BaseException:
        import traceback
        r['exception']=traceback.format_exc()
        if 'guard' in locals():r['network']=guard.report()
        raise
    finally:
        if 'sourceAfter' not in r:r['sourceAfter']=support.identity(source)
        (out/'report.json').write_text(json.dumps(r,ensure_ascii=False,indent=2))
        print(json.dumps({'passed':r['passed'],'checks':len(r['checks']),'failed':[k for k,v in r['checks'].items() if not v]},ensure_ascii=False))
    return 0 if r['passed'] else 1

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--source',type=Path,required=True);p.add_argument('--expect-commit',required=True);p.add_argument('--expect-tree',required=True)
    p.add_argument('--out',type=Path,required=True);p.add_argument('--ffmpeg',type=Path);p.add_argument('--ffprobe',type=Path)
    raise SystemExit(run(p.parse_args()))
