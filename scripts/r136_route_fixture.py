"""Two independent real Headless playback route QA entrypoints.

Music fixtures are self-authored AAC silence; Learning fixtures are silent
H.264 solid colors. Valid ISO-BMFF free boxes extend each file to 2.16 MiB.
Real SQLite library, actual Music/Learning contexts and production HTTP
server; tests pause actual path-resolution or header publication boundaries,
then another thread changes only our fixture file. Controlled schedules,
not natural-race evidence. No GUI, external media, provider or user file.
"""
from __future__ import annotations
import argparse, hashlib, http.client, importlib, importlib.util, json, os, re, shutil, socket, struct, subprocess, sys, tempfile, threading, time
from pathlib import Path
from urllib.parse import urlsplit
from unittest.mock import patch
spec=importlib.util.spec_from_file_location('r133_original81_support',Path(__file__).with_name('test-local-media-playback-read-identity.py'))
support=importlib.util.module_from_spec(spec);spec.loader.exec_module(support)
TOKEN='owned-r136-route-version-fixture'
BLOCK=1024*1024
LENGTH=2*BLOCK+65536
SMALL=(65536,65599)
LARGE=(65536,65536+BLOCK+16383)


def make_fixture(root,route,ffmpeg,ffprobe):
    suffix='.m4a' if route=='music' else '.mp4'
    a=root/'downloads'/('owned-source'+suffix);b=root/('owned-replacement'+suffix)
    for p,color in ((a,'red'),(b,'blue')):
        if route=='music':
            # No musical content: only anullsrc, one mono AAC stream.
            opts=['-f','lavfi','-i','anullsrc=r=48000:cl=mono','-t','1.5','-c:a','aac','-b:a','64k','-vn','-movflags','+faststart']
        else:
            opts=['-f','lavfi','-i',f'color=c={color}:s=96x64:r=12:d=1.5','-an','-c:v','libx264','-threads','1','-pix_fmt','yuv420p','-movflags','+faststart']
        subprocess.run([ffmpeg,'-nostdin','-v','error',*opts,'-y',str(p)],check=True,timeout=15,stdin=subprocess.DEVNULL)
    for p,byte in ((a,0xa3),(b,0x4c)):
        n=LENGTH-p.stat().st_size;assert n>2*BLOCK-8192 and n<3*BLOCK
        with p.open('ab') as f:
            f.write(struct.pack('>I4s',n,b'free'));remaining=n-8
            while remaining:
                size=min(remaining,BLOCK);f.write(bytes([byte])*size);remaining-=size
    fixtures={}
    for p in (a,b):
        probe=json.loads(subprocess.check_output([ffprobe,'-v','error','-show_entries','stream=codec_type,codec_name,width,height:format=duration','-of','json',str(p)],text=True,timeout=15))
        assert len(probe['streams'])==1
        stream=probe['streams'][0]
        if route=='music':assert stream['codec_type']=='audio' and stream['codec_name']=='aac'
        else:assert stream['codec_type']=='video' and stream['codec_name']=='h264' and stream['width']==96 and stream['height']==64
        assert abs(float(probe['format']['duration'])-1.5)<.1
        fixtures[p.name]={'identity':support.file_identity(p),'sha256':support.sha(p.read_bytes()),'probe':probe}
    av,bv=a.read_bytes(),b.read_bytes()
    assert len(av)==len(bv)==LENGTH and av[SMALL[0]:SMALL[1]+1]!=bv[SMALL[0]:SMALL[1]+1]
    return a,b,av,bv,fixtures


def request(port,path,method='GET',headers=None):
    assert path.startswith('/v1/') and not urlsplit(path).netloc
    c=http.client.HTTPConnection('127.0.0.1',port,timeout=8);r={'status':None,'headers':{},'body':b'','error':None}
    try:
        c.request(method,path,body=b'{}' if method=='POST' else None,headers={'Connection':'close',**(headers or {})})
        response=c.getresponse();r['status']=response.status;r['headers']={k.lower():v for k,v in response.getheaders()}
        try:
            r['body']=response.read(LENGTH+4096)
            n=r['headers'].get('content-length')
            if method!='HEAD' and n is not None and len(r['body'])!=int(n):r['error']='incomplete declared content length'
        except http.client.IncompleteRead as e:r['body']=e.partial;r['error']='incomplete declared content length'
    except (OSError,http.client.HTTPException) as e:r['error']=f'{type(e).__name__}: {e}'
    finally:c.close()
    assert len(r['body'])<=LENGTH+4096
    return r


def raw_head(port,path,range_header=None):
    with socket.create_connection(('127.0.0.1',port),timeout=5) as c:
        h=f'HEAD {path} HTTP/1.0\r\nHost: 127.0.0.1:{port}\r\nConnection: close\r\n'
        if range_header:h+=f'Range: {range_header}\r\n'
        c.sendall((h+'\r\n').encode('ascii'));chunks=[]
        while True:
            x=c.recv(65536)
            if not x:break
            chunks.append(x);assert sum(map(len,chunks))<65536
    hdr,body=b''.join(chunks).split(b'\r\n\r\n',1)
    lines=hdr.decode('iso-8859-1').split('\r\n')
    return {'status':int(lines[0].split()[1]),'headers':dict((k.lower(),v) for k,v in (x.split(': ',1) for x in lines[1:])),
            'body':body,'error':None}


def run(route,args):
    assert route in ('music','learning')
    source=args.source.resolve();before=support.identity(source)
    assert before=={'commit':args.expect_commit,'tree':args.expect_tree,'clean':True},before
    out=args.out.resolve();out.mkdir(parents=True,exist_ok=False)
    r={'scope':__doc__,'route':route,'sourceBefore':before,'checks':{},'cases':{},'passed':False}
    sys.path[:0]=[str(source/'scripts'),str(source/'local-engine')]
    def ck(name,success):
        assert name not in r['checks'];r['checks'][name]=bool(success);print('PASS' if success else 'FAIL',name,flush=True)
    def exact(reply,data,span=None):
        if span is None:return reply['status']==200 and reply['error'] is None and reply['body']==data and reply['headers'].get('content-length')==str(len(data))
        start,end=span
        return (reply['status']==206 and reply['error'] is None and reply['body']==data[start:end+1] and
                reply['headers'].get('content-range')==f'bytes {start}-{end}/{len(data)}' and reply['headers'].get('content-length')==str(end-start+1))
    def rejected(reply,head=False):
        if reply['status']!=409 or reply['error'] is not None or not reply['headers'].get('content-type','').startswith('application/json'):return False
        if head:return not reply['body']
        try:p=json.loads(reply['body'])
        except (ValueError,UnicodeError):return False
        return p.get('ok') is False and p.get('code')==route.upper()+'_PLAYBACK_SOURCE_CHANGED' and bool(p.get('error'))
    def public(reply,orig=None,alt=None):return support.public_reply(reply,orig,alt)
    def take(data,span):return data if span is None else data[span[0]:span[1]+1]
    try:
        with tempfile.TemporaryDirectory(prefix=f'owned-r136-{route}-') as d:
            root=Path(d)
            from native_test_runtime import isolated_runtime
            os.environ.update(isolated_runtime(root/'runtime'))
            for key,name in (('HOME','home'),('XDG_CONFIG_HOME','config'),('XDG_CACHE_HOME','cache'),('XDG_DATA_HOME','data-home'),('XDG_STATE_HOME','state-home'),('XDG_RUNTIME_DIR','xdg-runtime')):
                p=root/name;p.mkdir(mode=0o700);os.environ[key]=str(p)
            os.environ.update({k:'http://127.0.0.1:9' for k in ('HTTP_PROXY','HTTPS_PROXY','ALL_PROXY','http_proxy','https_proxy','all_proxy')})
            os.environ.update(NO_PROXY='127.0.0.1,localhost',no_proxy='127.0.0.1,localhost')
            for name in ('downloads','program','state','data'):(root/name).mkdir()
            ffmpeg=str(args.ffmpeg.resolve()) if args.ffmpeg else shutil.which('ffmpeg')
            ffprobe=str(args.ffprobe.resolve()) if args.ffprobe else shutil.which('ffprobe');assert ffmpeg and ffprobe
            path,other,a,b,fixtures=make_fixture(root,route,ffmpeg,ffprobe)
            r['fixtures']=fixtures;original_id=support.file_identity(path);other_id=support.file_identity(other)
            # Non-playable suffix control is just an owned text file, never an audio/video claim.
            negative=root/'downloads'/'owned-nonplayable.txt';negative.write_text('Owned non-media fixture',encoding='utf8')
            ck('actual_distinct_owned_silent_versions_under_3MiB',len(a)==len(b)==LENGTH<3*BLOCK and a!=b)
            guard=support.LocalOnly()
            with guard:
                from headless_api import GalaxyApiServer,GalaxyApiRequestHandler
                from headless_service import HeadlessRuntime
                from headless_media_api import HeadlessMediaApi,HeadlessMediaContext
                from headless_music_api import HeadlessMusicApi,HeadlessMusicContext
                from headless_learning_api import HeadlessLearningApi,HeadlessLearningContext
                from media_library import sync_media_library,list_media_items,resolve_media_item_path
                import headless_media_playback_http as generic
                import headless_music_media_http as musicmod
                import headless_learning_media_http as learnmod
                target=musicmod if route=='music' else learnmod
                resolver_name='_audio_source' if route=='music' else '_playable_source'
                registry=musicmod._MUSIC_PLAYBACK_TICKETS if route=='music' else learnmod._PLAYBACK_TICKETS
                registries=(generic._MEDIA_PLAYBACK_TICKETS,musicmod._MUSIC_PLAYBACK_TICKETS,learnmod._PLAYBACK_TICKETS)
                assert Path(target.__file__).resolve()==(source/'local-engine'/f'headless_{route}_media_http.py').resolve()
                downloads=root/'downloads'
                mctx=HeadlessMediaContext(root/'program',root/'state',downloads)
                mucontext=HeadlessMusicContext(root/'program',root/'data',root/'state',downloads)
                lcontext=HeadlessLearningContext(root/'program',root/'data',root/'state',downloads)
                assert sync_media_library(mctx,[{'state':'completed','filePath':str(p),'fileName':p.name,'label':p.name,'durationSeconds':1.5 if p==path else 0} for p in (path,negative)])==2
                items={x['fileName']:x['id'] for x in list_media_items(mctx)};mid=items[path.name];other_mid=items[negative.name]
                ck('real_shared_owned_SQLite_same_id_route_contexts',
                   all(resolve_media_item_path(c,mid)==path for c in (mctx,mucontext,lcontext)) and resolve_media_item_path(mctx,other_mid)==negative)
                media=HeadlessMediaApi(downloads,context=mctx);music=HeadlessMusicApi(downloads,context=mucontext);learning=HeadlessLearningApi(downloads,context=lcontext)
                if route=='music':
                    music.sync()
                    music.update_song_state(mid,{'lastPosition':.35,'favorite':True})
                    music.update_player({'currentMediaId':mid,'volume':.6})
                    def user_state():
                        song=music.song_detail(mid);track=song.get('song',song)
                        return {'player':music.player()['player'],'track':{k:track.get(k) for k in ('mediaId','lastPosition','favorite','playCount')}}
                else:
                    course=learning.create_course({'name':'Owned QA Course'})['course']
                    item=learning.add_item(course['id'],{'mediaId':mid})['item']
                    learning.set_progress(item['id'],{'progressSeconds':.35,'completed':False})
                    def user_state():
                        x=learning.course_detail(course['id'])['items'][0]
                        return {k:x[k] for k in ('id','mediaId','progressSeconds','completed')}
                state_before=user_state();r['userStateBefore']=state_before
                runtime=HeadlessRuntime(downloads,max_queue_size=2)
                guard.phase='server';server=GalaxyApiServer(('127.0.0.1',0),runtime,TOKEN,'127.0.0.1',media,learning_api=learning,music_api=music)
                port=server.server_port;guard.port=port;guard.phase='run'
                worker=threading.Thread(target=server.serve_forever,daemon=True);worker.start()
                for reg in registries:reg.clear()
                auth={'Authorization':'Bearer '+TOKEN,'Content-Type':'application/json'}
                def issue_path(ns,mediaid):return f'/v1/media/{mediaid}/playback-ticket' if ns=='media' else f'/v1/{ns}/media/{mediaid}/playback-ticket'
                def issue(ns=route):
                    result=request(port,issue_path(ns,mid),'POST',auth);assert result['status']==200,result['status']
                    payload=json.loads(result['body'])['playback']
                    assert payload['mediaId']==mid and payload['expiresInSeconds']==300
                    expected={'mediaId','url','expiresInSeconds'}|({'mediaType'} if ns=='media' else set())
                    assert set(payload)==expected and str(path).encode() not in result['body'] and TOKEN.encode() not in result['body']
                    assert payload['url'].startswith(f'/v1/{ns}/playback/') and payload['url'].endswith('/'+mid)
                    return payload['url']
                def req(url,span=None):
                    return request(port,url,headers={'Range':f'bytes={span[0]}-{span[1]}'} if span else None)
                def restore_ok(name):
                    ck(name+'_original_and_owned_outside_guard_unchanged',support.same_original(path,original_id,a) and support.same_original(other,other_id,b))
                    ck(name+'_fresh_ticket_original_range_after_restore',exact(req(issue(),SMALL),a,SMALL))
                def leaf_exchange(alias=False):
                    held=root/('held-original'+path.suffix)
                    def mutate():
                        os.replace(path,held)
                        if alias:path.symlink_to(other)
                        else:path.write_bytes(b)
                        return {'heldIdentity':support.file_identity(held),'heldSha':support.sha(held.read_bytes()),'replacementSha':support.sha(b),'alias':alias}
                    def restore():
                        if held.exists():path.unlink();os.replace(held,path)
                    return mutate,restore
                def overwrite(truncate=False):
                    st=path.stat()
                    def mutate():
                        time.sleep(.005)
                        with path.open('r+b') as f:
                            if truncate:f.truncate(LARGE[0]+BLOCK)
                            else:f.write(b);f.truncate(len(b))
                            f.flush();os.fsync(f.fileno())
                        os.utime(path,ns=(st.st_atime_ns,st.st_mtime_ns));now=path.stat()
                        return {'sameInode':(st.st_dev,st.st_ino)==(now.st_dev,now.st_ino),'sameMtime':st.st_mtime_ns==now.st_mtime_ns,
                                'ctimeChanged':st.st_ctime_ns!=now.st_ctime_ns,'actualSize':now.st_size,'actualSha':support.sha(path.read_bytes())}
                    def restore():
                        path.write_bytes(a);os.utime(path,ns=(st.st_atime_ns,st.st_mtime_ns))
                    return mutate,restore

                def scheduled(name,phase,mode,span,mutate,restore):
                    url=issue_path(route,mid) if mode=='POST' else issue()
                    entered=threading.Event();changed=threading.Event();trace=[];errors=[]
                    def mark(event,**kw):trace.append({'event':event,'thread':threading.get_ident(),'timeNs':time.monotonic_ns(),**kw})
                    def gate():
                        mark('handler-paused');entered.set();assert changed.wait(5) and not errors;mark('handler-resumed')
                    def do_mutation():
                        try:
                            assert entered.wait(5)
                            fd=support.current_matching_fds(original_id)
                            mark('owned-mutation-completed',fdEvidence=fd,details=mutate())
                        except BaseException as e:errors.append(f'{type(e).__name__}: {e}');mark('mutation-error')
                        finally:changed.set()
                    resolver=getattr(target,resolver_name);send=GalaxyApiRequestHandler.send_response
                    def real_resolver(api,itemid):
                        result=resolver(api,itemid);assert result[0]==mid and Path(result[1])==path
                        mark('actual-indexed-source-returned')
                        if phase=='after-resolver':gate()
                        return result
                    def real_send(handler,status,message=None):
                        if urlsplit(handler.path).path==url and handler.command==mode:
                            mark('actual-response-started',status=status)
                            if phase=='before-headers':gate()
                        return send(handler,status,message)
                    t=threading.Thread(target=do_mutation,daemon=True);t.start()
                    try:
                        count=len(registry._tickets)
                        with patch.object(target,resolver_name,real_resolver),patch.object(GalaxyApiRequestHandler,'send_response',real_send):
                            if mode=='POST':response=request(port,url,'POST',auth)
                            elif mode=='HEAD':response=raw_head(port,url)
                            else:response=req(url,span)
                        steps=[e['event'] for e in trace]
                        ready=(not errors and steps.count('actual-indexed-source-returned')==1 and steps.count('handler-paused')==1 and steps.count('owned-mutation-completed')==1 and steps.count('handler-resumed')==1
                               and steps.index('handler-paused')<steps.index('owned-mutation-completed')<steps.index('handler-resumed')
                               and next(e['thread'] for e in trace if e['event']=='handler-paused')!=next(e['thread'] for e in trace if e['event']=='owned-mutation-completed'))
                        ck(name+'_real_owned_mutation_boundary',ready)
                        r['cases'][name]={'response':public(response,take(a,span),take(b,span)),'trace':trace,'errors':errors,'ticketCountBefore':count,'ticketCountAfter':len(registry._tickets)}
                        return response
                    finally:
                        t.join(6);assert not t.is_alive();restore()

                try:
                    ck('route_requires_bearer_for_ticket',request(port,issue_path(route,mid),'POST')['status']==401)
                    invalid=request(port,issue_path(route,'a'*16),'POST',auth)
                    ck('route_preserves_media_id_syntax_boundary',invalid['status']==(404 if route=='music' else 400))
                    invalid=request(port,issue_path(route,other_mid),'POST',auth)
                    ck('route_preserves_nonplayable_suffix_415',invalid['status']==415)
                    url=issue();token=url.split('/')[-2]
                    reply=req(url);r['cases']['normal-full']=public(reply,a,b);ck('real_authorized_full_exact_bytes',exact(reply,a) and reply['headers'].get('content-type','').startswith('audio/' if route=='music' else 'video/'))
                    reply=req(url,SMALL);r['cases']['normal-range']=public(reply,take(a,SMALL),take(b,SMALL));ck('real_bearerless_range_exact_distinct_bytes',exact(reply,a,SMALL))
                    reply=req(url,LARGE);ck('real_large_range_exact_bytes_over_1MiB',exact(reply,a,LARGE))
                    h=raw_head(port,url);ck('real_HEAD_zero_body_exact_length',h['status']==200 and not h['body'] and h['headers'].get('content-length')==str(LENGTH))
                    h=raw_head(port,url,'bytes=8-15');ck('real_HEAD_ignores_range_zero_body',h['status']==200 and not h['body'] and h['headers'].get('content-length')==str(LENGTH))
                    bad=request(port,url,headers={'Range':f'bytes={LENGTH}-'})
                    ck('real_invalid_range_416_zero_body',bad['status']==416 and not bad['body'] and bad['headers'].get('content-range')==f'bytes */{LENGTH}')
                    ck('real_wrong_media_id_ticket_401',req(f'/v1/{route}/playback/{token}/{other_mid}',SMALL)['status']==401)
                    ck('real_host_origin_rejected_before_media',
                       request(port,url,headers={'Host':f'untrusted.invalid:{port}'})['status']==401 and request(port,url,headers={'Origin':'https://untrusted.invalid'})['status']==401)
                    gen=issue('media');gen_token=gen.split('/')[-2]
                    ck('same_mediaID_generic_token_not_accepted_in_route',req(f'/v1/{route}/playback/{gen_token}/{mid}',SMALL)['status']==401)
                    ck('same_mediaID_route_token_not_accepted_in_generic',req(f'/v1/media/playback/{token}/{mid}',SMALL)['status']==401)
                    if route=='music':
                        lurl=issue('learning');lt=lurl.split('/')[-2]
                        ck('same_audioID_learning_and_music_registries_separate',req(f'/v1/music/playback/{lt}/{mid}',SMALL)['status']==401 and req(f'/v1/learning/playback/{token}/{mid}',SMALL)['status']==401)
                    else:
                        ck('learning_video_token_never_valid_for_music',req(f'/v1/music/playback/{token}/{mid}',SMALL)['status']==401 and request(port,issue_path('music',mid),'POST',auth)['status']==415)
                    real_issue=registry.issue
                    def expired_issue(*a,**kw):
                        return real_issue(*a,**{**kw,'now':time.monotonic()-301})
                    with patch.object(registry,'issue',expired_issue):expired=issue()
                    ck('real_ticket_issued_with_controlled_expired_clock_rejected',req(expired,SMALL)['status']==401 and raw_head(port,expired)['status']==401)

                    # Ordinary or same-inode mutation between independent reads
                    # must never cause an old ticket to switch to new bytes.
                    for variant,transform in (('ordinary-replace',leaf_exchange),('same-inode-write-mtime-restored',overwrite)):
                        name='cross-request-'+variant;url=issue();first=req(url,SMALL);ck(name+'_first_original_range',exact(first,a,SMALL))
                        mutate,restore=transform()
                        try:
                            details=mutate();old_full=req(url);old_range=req(url,SMALL);old_head=raw_head(port,url);fresh=req(issue(),SMALL)
                            r['cases'][name]={'mutation':details,'oldFull':public(old_full,a,b),'oldRange':public(old_range,take(a,SMALL),take(b,SMALL)),'oldHead':public(old_head),'fresh':public(fresh,take(b,SMALL),take(a,SMALL))}
                            ck(name+'_old_ticket_full_409',rejected(old_full))
                            ck(name+'_old_ticket_range_409',rejected(old_range))
                            ck(name+'_old_ticket_HEAD_409_no_body',rejected(old_head,True))
                            ck(name+'_fresh_authorized_ticket_new_version_exact',exact(fresh,b,SMALL))
                        finally:restore()
                        restore_ok(name)

                    for name,phase,mode,span,mutation in (
                        ('issuance-ordinary-replace-after-resolver','after-resolver','POST',None,leaf_exchange),
                        ('range-ordinary-replace-after-resolver','after-resolver','GET',SMALL,leaf_exchange),
                        ('range-owned-alias-after-resolver','after-resolver','GET',SMALL,lambda:leaf_exchange(True)),
                        ('HEAD-ordinary-replace-after-resolver','after-resolver','HEAD',None,leaf_exchange),
                        ('small-range-inplace-write-before-headers','before-headers','GET',SMALL,overwrite),
                        ('large-full-inplace-write-before-headers','before-headers','GET',None,overwrite),
                        ('large-range-truncate-before-headers','before-headers','GET',LARGE,lambda:overwrite(True)),
                    ):
                        mutate,restore=mutation();reply=scheduled(name,phase,mode,span,mutate,restore)
                        if mode=='POST':
                            e=r['cases'][name];ck(name+'_no_ticket_created_and_explicit_409',rejected(reply) and e['ticketCountBefore']==e['ticketCountAfter'])
                        elif phase=='after-resolver':ck(name+'_explicit_failure_not_substitute',rejected(reply,mode=='HEAD'))
                        elif span==SMALL:ck(name+'_verified_original_small_buffer_exact',exact(reply,a,SMALL))
                        else:
                            prefix=a[:BLOCK] if span is None else a[span[0]:span[0]+BLOCK]
                            code=200 if span is None else 206
                            expected=LENGTH if span is None else span[1]-span[0]+1
                            ck(name+'_original_first_block_only_then_incomplete_transport',reply['status']==code and reply['body']==prefix and reply['error']=='incomplete declared content length' and reply['headers'].get('content-length')==str(expected))
                        restore_ok(name)
                    r['userStateAfter']=user_state();ck('HTTP_ticket_streams_never_change_course_or_music_seek_state',r['userStateAfter']==state_before)
                    ck('no_download_jobs_unrelated_files_unchanged',not runtime.list_jobs() and sorted(x.name for x in downloads.iterdir())==sorted([path.name,negative.name]))
                finally:
                    for reg in registries:reg.clear()
                    runtime.stop();server.shutdown();server.server_close();worker.join(5)
                r['network']=guard.report()
                ck('only_exact_owned_loopback_no_forbidden_operations',not guard.denied and bool(guard.connections) and all(x['host']=='127.0.0.1' and x['port']==port for x in guard.connections))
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
        print(json.dumps({'route':route,'passed':r['passed'],'checks':len(r['checks']),'failed':[k for k,v in r['checks'].items() if not v]},ensure_ascii=False))
    return 0 if r['passed'] else 1


def main(route):
    p=argparse.ArgumentParser(description=f'Actual owned {route} route version/identity QA')
    p.add_argument('--source',type=Path,required=True);p.add_argument('--expect-commit',required=True);p.add_argument('--expect-tree',required=True)
    p.add_argument('--out',type=Path,required=True);p.add_argument('--ffmpeg',type=Path);p.add_argument('--ffprobe',type=Path)
    return run(route,p.parse_args())
