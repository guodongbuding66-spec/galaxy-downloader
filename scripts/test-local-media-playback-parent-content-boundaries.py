"""Supplementary real /v1/media/playback boundary audit, separate from original 81.

Owned tiny silent video fixtures, real SQLite and loopback HTTP. Root/parent
exchange, same-inode pre-open overwrite, and HEAD identity are strict gates.
Three post-verification/cross-request content-version observations are separate
diagnostics, not claimed fixed by the path/descriptor identity patch.
Path-based fallback and reparse metadata are Linux simulations, not Windows.
The scheduler intentionally delays actual handler boundaries; no natural-race
claim, no replaced media resolver result, no GUI or external provider.
"""
from __future__ import annotations
import argparse, hashlib, importlib.util, json, os, shutil, socket, sys, tempfile, threading, time
from pathlib import Path
from urllib.parse import urlsplit
from unittest.mock import patch

SUPPORT=Path(__file__).with_name('test-local-media-playback-read-identity.py')
spec=importlib.util.spec_from_file_location('r133_original81_support',SUPPORT)
support=importlib.util.module_from_spec(spec);spec.loader.exec_module(support)
TOKEN=support.TOKEN


def run(args):
    source=args.source.resolve();before=support.identity(source)
    assert before=={'commit':args.expect_commit,'tree':args.expect_tree,'clean':True},before
    out=args.out.resolve();out.mkdir(parents=True,exist_ok=False)
    sys.path[:0]=[str(source/'scripts'),str(source/'local-engine')]
    r={'scope':__doc__,'sourceBefore':before,'checks':{},'cases':{},'diagnosticChecks':{},
       'diagnostics':{},'fallbackSimulation':{},'passed':False}
    def ck(name,condition):
        assert name not in r['checks'];r['checks'][name]=bool(condition)
        print('PASS' if condition else 'FAIL',name,flush=True)
    def diag(name,condition):
        r['diagnosticChecks'][name]=bool(condition)
        print('DIAGNOSTIC_OK' if condition else 'DIAGNOSTIC_RISK',name,flush=True)
    def dims(p):
        st=p.lstat();return (st.st_dev,st.st_ino)
    try:
        with tempfile.TemporaryDirectory(prefix='owned-r133-parent-boundary-') as d:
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
            orig,other,a,b,start,end,fixtures=support.make_videos(root,ffmpeg,ffprobe)
            downloads=root/'downloads';parent=downloads/'nested';parent.mkdir()
            path=parent/orig.name;os.replace(orig,path)
            original_id=support.file_identity(path);other_id=support.file_identity(other)
            r['fixtures']=fixtures;r['fixtureNestedIdentity']=original_id
            range_a=a[start:end+1];range_b=b[start:end+1];rng=f'bytes={start}-{end}'
            r['range']={'start':start,'end':end,'originalSha256':support.sha(range_a),'substituteSha256':support.sha(range_b)}
            directory_ids={'root':dims(downloads),'parent':dims(parent)}
            ck('tiny_distinct_silent_fixture_equal_length_and_distinct_range',len(a)==len(b) and a!=b and range_a!=range_b)
            guard=support.LocalOnly()
            with guard:
                from headless_api import GalaxyApiServer,GalaxyApiRequestHandler
                from headless_service import HeadlessRuntime
                from headless_media_api import HeadlessMediaApi,HeadlessMediaContext
                import headless_media_playback_http as playback
                from media_library import sync_media_library,list_media_items,resolve_media_item_path
                assert Path(playback.__file__).resolve()==(source/'local-engine/headless_media_playback_http.py').resolve()
                context=HeadlessMediaContext(root/'program',root/'state',downloads)
                assert sync_media_library(context,[{'state':'completed','filePath':str(path),'fileName':path.name,'label':'Owned nested video'}])==1
                items=list_media_items(context);assert len(items)==1
                mid=items[0]['id']
                ck('actual_nested_sqlite_item_resolves_original_only',resolve_media_item_path(context,mid)==path)
                runtime=HeadlessRuntime(downloads,max_queue_size=2)
                media=HeadlessMediaApi(downloads,context=context)
                guard.phase='server';server=GalaxyApiServer(('127.0.0.1',0),runtime,TOKEN,'127.0.0.1',media)
                port=server.server_port;guard.port=port;guard.phase='run'
                worker=threading.Thread(target=server.serve_forever,daemon=True);worker.start()
                registry=playback._MEDIA_PLAYBACK_TICKETS;registry.clear()
                def req(url,mode='range'):
                    if mode=='head':return support.raw_head(port,url)
                    return support.request(port,url,headers={'Range':rng} if mode=='range' else None)
                def issue():
                    j=support.request(port,f'/v1/media/{mid}/playback-ticket','POST',{'Authorization':'Bearer '+TOKEN,'Content-Type':'application/json'})
                    assert j['status']==200 and j['error'] is None
                    p=json.loads(j['body'])['playback'];assert p['mediaId']==mid and p['mediaType']=='video' and p['expiresInSeconds']==300
                    return p['url']
                def good(reply,mode='range',body=None):
                    expect=(range_a if mode=='range' else a) if body is None else body
                    if mode=='head':return reply['status']==200 and not reply['body'] and reply['headers'].get('content-length')==str(len(a))
                    if mode=='range':
                        return (reply['status']==206 and reply['error'] is None and reply['body']==expect
                                and reply['headers'].get('content-range')==f'bytes {start}-{end}/{len(a)}'
                                and reply['headers'].get('content-length')==str(len(expect)))
                    return reply['status']==200 and reply['error'] is None and reply['body']==expect and reply['headers'].get('content-length')==str(len(expect))
                def rejected(reply,mode):
                    if reply['status'] not in (404,409,410,412,423) or reply['error'] is not None:return False
                    if not reply['headers'].get('content-type','').startswith('application/json'):return False
                    if mode=='head':return not reply['body']
                    try:j=json.loads(reply['body'])
                    except (ValueError,UnicodeError):return False
                    return j.get('ok') is False and bool(j.get('error'))
                def restore_check(name):
                    ck(name+'_original_and_outside_bytes_identity_restored',
                       support.same_original(path,original_id,a) and support.same_original(other,other_id,b)
                       and dims(downloads)==directory_ids['root'] and dims(parent)==directory_ids['parent'])
                    reply=req(issue(),'range')
                    ck(name+'_fresh_ticket_range_after_restore',good(reply))
                def execute(name,phase,mode,mutation,restore):
                    url=issue();entered=threading.Event();mutated=threading.Event();trace=[];errors=[]
                    def mark(event,**kw):
                        trace.append({'event':event,'thread':threading.get_ident(),'timeNs':time.monotonic_ns(),**kw})
                    def gate():
                        mark('handler-paused',phase=phase);entered.set()
                        assert mutated.wait(5),'mutation not completed'
                        assert not errors,errors
                        mark('handler-resumed')
                    def mutate():
                        try:
                            assert entered.wait(5),'handler did not reach boundary'
                            fds=support.current_matching_fds(original_id)
                            details=mutation()
                            mark('owned-mutation-completed',fdEvidence=fds,details=details)
                        except BaseException as e:
                            errors.append(f'{type(e).__name__}: {e}');mark('mutation-error')
                        finally:mutated.set()
                    original_resolver=playback._playable_source
                    original_send=GalaxyApiRequestHandler.send_response
                    def observed_resolver(api,requested):
                        result=original_resolver(api,requested)
                        assert result[0]==mid and Path(result[1])==path
                        mark('real-proof-returned')
                        if phase=='after-proof':gate()
                        return result
                    def observed_send(handler,status,message=None):
                        if urlsplit(handler.path).path==url and handler.command==('HEAD' if mode=='head' else 'GET'):
                            mark('real-response-started',status=status)
                            if phase=='before-headers':gate()
                        return original_send(handler,status,message)
                    t=threading.Thread(target=mutate,daemon=True);t.start()
                    try:
                        with patch.object(playback,'_playable_source',observed_resolver),patch.object(GalaxyApiRequestHandler,'send_response',observed_send):
                            reply=req(url,mode)
                        ev=[x['event'] for x in trace]
                        ready=(not errors and ev.count('real-proof-returned')==1 and ev.count('handler-paused')==1
                               and ev.count('owned-mutation-completed')==1 and ev.count('handler-resumed')==1
                               and ev.index('handler-paused')<ev.index('owned-mutation-completed')<ev.index('handler-resumed')
                               and next(x['thread'] for x in trace if x['event']=='handler-paused')!=next(x['thread'] for x in trace if x['event']=='owned-mutation-completed'))
                        ck(name+'_real_controlled_boundary_and_mutation',ready)
                        return reply,{'trace':trace,'errors':errors,'response':support.public_reply(reply,range_a if mode=='range' else a,range_b if mode=='range' else b)}
                    finally:
                        t.join(6);assert not t.is_alive()
                        restore()
                def write_after_proof(value,*,truncate=False):
                    st=path.stat()
                    def mutate():
                        # Preserve the same inode and (for equal-size overwrite)
                        # deliberately restore original mtime. POSIX ctime
                        # still records the actual change.
                        time.sleep(.005)
                        with path.open('r+b') as f:
                            if truncate:f.truncate(start)
                            else:f.write(value);f.truncate(len(value))
                            f.flush();os.fsync(f.fileno())
                        os.utime(path,ns=(st.st_atime_ns,st.st_mtime_ns))
                        now=path.stat()
                        return {'sameInode':(st.st_dev,st.st_ino)==(now.st_dev,now.st_ino),'sameMtime':st.st_mtime_ns==now.st_mtime_ns,
                                'sameLength':st.st_size==now.st_size,'ctimeChanged':st.st_ctime_ns!=now.st_ctime_ns,
                                'actualSize':now.st_size,'actualSha256':support.sha(path.read_bytes())}
                    def restore():
                        path.write_bytes(a);os.utime(path,ns=(st.st_atime_ns,st.st_mtime_ns))
                    return mutate,restore
                def leaf_exchange():
                    held=root/'held-leaf.mp4'
                    def mutate():
                        os.replace(path,held);path.write_bytes(b)
                        return {'oldHeldIdentity':support.file_identity(held),'replacementSha256':support.sha(path.read_bytes())}
                    def restore():
                        if held.exists():
                            path.unlink();os.replace(held,path)
                    return mutate,restore
                try:
                    ck('control_real_full_range_and_head_original',good(req(issue(),'full'),'full') and good(req(issue())) and good(req(issue(),'head'),'head'))
                    for what,target in (('root',downloads),('parent',parent)):
                        for variant in ('ordinary','alias'):
                            for mode in ('full','range'):
                                name=f'{what}-{variant}-{mode}'
                                relative=path.relative_to(target);held=root/f'held-{name}';alias=root/f'owned-alias-{name}'
                                def mutate():
                                    os.replace(target,held)
                                    new_base=alias if variant=='alias' else target
                                    (new_base/relative).parent.mkdir(parents=True)
                                    (new_base/relative).write_bytes(b)
                                    if variant=='alias':target.symlink_to(alias,target_is_directory=True)
                                    return {'heldRootIdentity':dims(held),'heldOriginalIdentity':support.file_identity(held/relative),
                                            'heldOriginalSha256':support.sha((held/relative).read_bytes()),'substituteSha256':support.sha((new_base/relative).read_bytes())}
                                def restore():
                                    if not held.exists():return
                                    if variant=='alias':
                                        if target.is_symlink():target.unlink()
                                        repl=alias
                                    else:repl=target
                                    leaf=repl/relative
                                    if leaf.exists():leaf.unlink()
                                    for p in leaf.parent.parents:
                                        if p==repl.parent:break
                                        if p==repl:break
                                    if leaf.parent!=repl:leaf.parent.rmdir()
                                    repl.rmdir();os.replace(held,target)
                                response,e=execute(name,'after-proof',mode,mutate,restore);r['cases'][name]=e
                                details=next(x['details'] for x in e['trace'] if x['event']=='owned-mutation-completed')
                                ck(name+'_original_held_inode_sha_and_different_directory_preserved',
                                   tuple(details['heldRootIdentity'])==directory_ids[what] and details['heldOriginalIdentity']==original_id
                                   and details['heldOriginalSha256']==support.sha(a) and details['substituteSha256']==support.sha(b))
                                ck(name+'_explicit_failure_never_streams_substitute',rejected(response,mode))
                                restore_check(name)
                    for mode in ('full','range'):
                        name=f'same-inode-restored-mtime-before-open-{mode}'
                        mutate,restore=write_after_proof(b)
                        response,e=execute(name,'after-proof',mode,mutate,restore);r['cases'][name]=e
                        x=next(x['details'] for x in e['trace'] if x['event']=='owned-mutation-completed')
                        ck(name+'_actual_same_inode_size_mtime_but_ctime_and_bytes_changed',
                           x['sameInode'] and x['sameLength'] and x['sameMtime'] and x['ctimeChanged'] and x['actualSha256']==support.sha(b))
                        ck(name+'_explicit_failure_never_streams_changed_content',rejected(response,mode))
                        restore_check(name)
                    for phase in ('after-proof','before-headers'):
                        name=f'head-ordinary-replace-{phase}';mutate,restore=leaf_exchange()
                        response,e=execute(name,phase,'head',mutate,restore);r['cases'][name]=e
                        if phase=='after-proof':
                            ck(name+'_explicit_head_error_no_body',rejected(response,'head'))
                        else:
                            fds=next(x['fdEvidence'] for x in e['trace'] if x['event']=='owned-mutation-completed')
                            ck(name+'_head_original_fd_retained_and_no_body',good(response,'head') and bool(fds['descriptors']))
                        restore_check(name)

                    # Deliberately NOT part of the successful path-identity
                    # claim: same inode modified after final check, and new
                    # ordinary file between independently scoped HTTP requests.
                    for variant in ('in-place-write','in-place-truncate'):
                        name='diagnostic-after-final-check-'+variant
                        mutate,restore=write_after_proof(b,truncate=variant=='in-place-truncate')
                        response,e=execute(name,'before-headers','range',mutate,restore);r['diagnostics'][name]=e
                        x=next(x['details'] for x in e['trace'] if x['event']=='owned-mutation-completed')
                        ck(name+'_actual_same_inode_changed_before_send',x['sameInode'] and x['ctimeChanged'])
                        diag(name+'_original_exact_range_or_explicit_rejection',good(response) or rejected(response,'range'))
                        restore_check(name)
                    name='diagnostic-one-ticket-two-range-requests-ordinary-replacement'
                    url=issue();first=req(url);ck(name+'_first_original_range',good(first))
                    mutate,restore=leaf_exchange()
                    try:
                        details=mutate();second=req(url);fresh=req(issue())
                        r['diagnostics'][name]={'first':support.public_reply(first,range_a,range_b),'secondSameTicket':support.public_reply(second,range_a,range_b),
                                                'freshTicket':support.public_reply(fresh,range_b,range_a),'mutation':details}
                        diag(name+'_old_ticket_original_or_explicit_version_failure',good(second) or rejected(second,'range'))
                        ck(name+'_fresh_ticket_new_ordinary_path_works',good(fresh,body=range_b))
                    finally:restore()
                    restore_check(name)
                    ck('no_download_job_created',not runtime.list_jobs())
                finally:
                    registry.clear();runtime.stop();server.shutdown();server.server_close();worker.join(5)

                # Force the path-only fallback on actual Linux files. The
                # simulated bit tests exercise metadata checks, not Win32.
                if args.fallback:
                    import local_download_paths as paths
                    def get_proof():
                        p=paths.inspect_download_path(context,path,capture_read_proof=True)
                        assert p is not None and p.read_proof is not None
                        return p.read_proof
                    proof=get_proof()
                    with patch.object(os,'supports_dir_fd',set()):
                        with paths.open_verified_download(proof) as handle:
                            ck('fallback_simulated_path_based_valid_file_exact_bytes',handle.read()==a)
                    # Force no O_NOFOLLOW to model absent POSIX open flags;
                    # swap name after precheck but before real os.open, so
                    # actual descriptor mismatch must fail closed.
                    proof=get_proof();original_open=os.open;held=root/'fallback-held.mp4';observed=[]
                    def swapped_open(value,*aa,**kk):
                        if Path(value)==path and not observed:
                            os.replace(path,held);path.symlink_to(other);observed.append('alias before actual open')
                        return original_open(value,*aa,**kk)
                    try:
                        with patch.object(os,'supports_dir_fd',set()),patch.object(os,'O_NOFOLLOW',0),patch.object(os,'open',swapped_open):
                            try:
                                h=paths.open_verified_download(proof);h.close();fail=False
                            except paths.DownloadReadError:fail=True
                        ck('fallback_simulated_no_nofollow_real_alias_swap_refused_by_fstat',fail and len(observed)==1 and support.same_original(held,original_id,a))
                    finally:
                        if held.exists():path.unlink();os.replace(held,path)
                    proof=get_proof();original_fstat=os.fstat;tags=[]
                    class Tagged:
                        def __init__(self,info):self.info=info;self.st_file_attributes=0x400
                        def __getattr__(self,key):return getattr(self.info,key)
                    def tagged_fstat(fd):
                        st=original_fstat(fd)
                        if (st.st_dev,st.st_ino)==(original_id['device'],original_id['inode']):
                            tags.append(fd);return Tagged(st)
                        return st
                    with patch.object(os,'supports_dir_fd',set()),patch.object(os,'fstat',tagged_fstat):
                        try:
                            h=paths.open_verified_download(proof);h.close();fail=False
                        except paths.DownloadReadError:fail=True
                    ck('fallback_simulated_windows_reparse_bit_on_real_fd_refused',fail and len(tags)==1)
                    r['fallbackSimulation']={'actualOs':os.name,'scope':'Linux path fallback forced, one actual symlink exchange and simulated Windows metadata bit; not Windows tests','aliasObserved':observed,'taggedDescriptorCount':len(tags)}
                    ck('fallback_original_and_unrelated_target_preserved',support.same_original(path,original_id,a) and support.same_original(other,other_id,b))
                r['network']=guard.report()
                ck('only_owned_loopback_and_exact_setup_probes',not guard.denied and all(x['host']=='127.0.0.1' and x['port']==port for x in guard.connections))
        r['sourceAfter']=support.identity(source);ck('source_unchanged',r['sourceAfter']==before)
        r['passed']=all(r['checks'].values())
    except BaseException:
        import traceback
        r['exception']=traceback.format_exc()
        if 'guard' in locals():r['network']=guard.report()
        raise
    finally:
        if 'sourceAfter' not in r:r['sourceAfter']=support.identity(source)
        r['diagnosticFailures']=[k for k,v in r['diagnosticChecks'].items() if not v]
        (out/'report.json').write_text(json.dumps(r,ensure_ascii=False,indent=2))
        print(json.dumps({'acceptancePassed':r['passed'],'checks':len(r['checks']),'failed':[k for k,v in r['checks'].items() if not v],'diagnosticFailures':r['diagnosticFailures']},ensure_ascii=False))
    return 0 if r['passed'] else 1

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--source',type=Path,required=True)
    p.add_argument('--expect-commit',required=True);p.add_argument('--expect-tree',required=True);p.add_argument('--out',type=Path,required=True)
    p.add_argument('--ffmpeg',type=Path);p.add_argument('--ffprobe',type=Path);p.add_argument('--fallback',action='store_true')
    raise SystemExit(run(p.parse_args()))
