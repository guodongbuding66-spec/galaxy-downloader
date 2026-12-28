"""Real production /v1/media/playback HTTP read-identity regression.

Only two tiny self-authored silent H.264 videos in an isolated temporary root.
The real SQLite media index, authorized ticket endpoints, production request
handler, real local HTTP socket and real file reads are used. A test-only
scheduler pauses the real handler at two explicit boundaries: just after the
real indexed path resolver returns, and just before its actual success
response headers. A separate thread then moves/replaces the owned file. This
is controlled interleaving, NOT proof of a naturally observed timing race.
No external site, media, user file, GUI, browser or dependency installation.
"""
from __future__ import annotations

import argparse
from contextlib import ExitStack
import hashlib
import http.client
import json
import os
from pathlib import Path
import shutil
import socket
import stat
import struct
import subprocess
import sys
import tempfile
import threading
import time
from urllib.parse import urlsplit
from unittest.mock import patch

TOKEN = 'owned-r133-playback-read-fixture'


def sha(data):
    return hashlib.sha256(data).hexdigest()


def identity(source):
    def git(*args):
        return subprocess.check_output(['git','-C',str(source),*args],text=True).strip()
    return {'commit':git('rev-parse','HEAD'),'tree':git('rev-parse','HEAD^{tree}'),
            'clean':not bool(git('status','--porcelain'))}


def file_identity(p, *, follow=False):
    s=p.stat() if follow else p.lstat()
    return {'device':s.st_dev,'inode':s.st_ino,'size':s.st_size,'mtimeNs':s.st_mtime_ns,
            'regular':stat.S_ISREG(s.st_mode),'symlink':stat.S_ISLNK(s.st_mode)}


def same_original(p, expected, contents):
    return p.exists() and not p.is_symlink() and file_identity(p)==expected and p.read_bytes()==contents


def current_matching_fds(expected):
    # Read-only Linux descriptor identity telemetry; no fd content read.
    if not Path('/proc/self/fd').is_dir():
        return {'supported':False,'descriptors':[]}
    descriptors=[]
    for name in os.listdir('/proc/self/fd'):
        try:
            s=os.fstat(int(name))
        except (ValueError,OSError):
            continue
        if (s.st_dev,s.st_ino)==(expected['device'],expected['inode']):
            descriptors.append({'fd':int(name),'size':s.st_size,'regular':stat.S_ISREG(s.st_mode)})
    return {'supported':True,'descriptors':descriptors}


def make_videos(base, ffmpeg, ffprobe):
    first=base/'downloads'/'owned-source.mp4'
    second=base/'owned-outside-downloads.mp4'
    for p,c in ((first,'red'),(second,'blue')):
        subprocess.run([ffmpeg,'-nostdin','-v','error','-f','lavfi','-i',
                        f'color=c={c}:s=96x64:r=12:d=1.5','-an','-c:v','libx264',
                        '-threads','1','-pix_fmt','yuv420p','-movflags','+faststart','-y',str(p)],
                       check=True,timeout=15,stdin=subprocess.DEVNULL)
    # Equal lengths via valid ISO-BMFF free box; distinct SHA/Range bytes.
    length=max(first.stat().st_size,second.stat().st_size)+32
    assert 1000<length<128*1024
    for p in (first,second):
        need=length-p.stat().st_size
        assert need>=8
        with p.open('ab') as f:
            f.write(struct.pack('>I4s',need,b'free')+b'\0'*(need-8))
    evidence={}
    for p in (first,second):
        probe=json.loads(subprocess.check_output(
            [ffprobe,'-v','error','-show_entries','stream=codec_type,codec_name,width,height:format=duration',
             '-of','json',str(p)],text=True,timeout=10))
        assert len(probe['streams'])==1 and probe['streams'][0]['codec_type']=='video'
        assert probe['streams'][0]['codec_name']=='h264' and probe['streams'][0]['width']==96 and probe['streams'][0]['height']==64
        assert abs(float(probe['format']['duration'])-1.5)<.1
        evidence[p.name]={'sha256':sha(p.read_bytes()),'identity':file_identity(p),'probe':probe}
    a,b=first.read_bytes(),second.read_bytes()
    assert len(a)==len(b)==length and sha(a)!=sha(b)
    different=next(i for i,(x,y) in enumerate(zip(a,b)) if x!=y)
    start=max(0,different-8);end=min(length-1,different+55)
    assert a[start:end+1]!=b[start:end+1] and end>start
    return first,second,a,b,start,end,evidence


class LocalOnly:
    """Strict owned loopback guard plus exact urllib3 import capability probe."""
    def __init__(self):
        self.port=None;self.phase='import'
        self.probes=[];self.denied=[];self.connections=[]
        self._stack=ExitStack()

    def __enter__(self):
        original_bind=socket.socket.bind
        original_connect=socket.socket.connect
        original_connect_ex=socket.socket.connect_ex
        original_gai=socket.getaddrinfo
        original_ghba=socket.gethostbyaddr
        original_ghbn=socket.gethostbyname
        original_ghbne=socket.gethostbyname_ex
        def reject(op,address):
            self.denied.append({'operation':op,'address':repr(address)[:220]})
            raise OSError('Fixture denied non-owned operation')
        def allow_address(address):
            return (isinstance(address,tuple) and len(address)==2 and
                    address[0]=='127.0.0.1' and self.port is not None and address[1]==self.port)
        def bind(s,address):
            if self.phase=='server' and s.family==socket.AF_INET and s.type&socket.SOCK_STREAM and address==('127.0.0.1',0):
                self.probes.append({'kind':'owned-ephemeral-server-bind','address':list(address)})
                return original_bind(s,address)
            frame=sys._getframe(1)
            if (self.phase=='import' and frame.f_globals.get('__name__')=='urllib3.util.connection' and
                frame.f_code.co_name=='_has_ipv6' and s.family==socket.AF_INET6 and s.type&socket.SOCK_STREAM and
                address==('::1',0) and not any(x['kind']=='urllib3-ipv6-capability' for x in self.probes)):
                self.probes.append({'kind':'urllib3-ipv6-capability','address':list(address)})
                return original_bind(s,address)
            return reject('bind',address)
        def connect(s,address):
            if allow_address(address):
                self.connections.append({'operation':'connect','host':address[0],'port':address[1]})
                return original_connect(s,address)
            return reject('connect',address)
        def connect_ex(s,address):
            if allow_address(address):
                self.connections.append({'operation':'connect_ex','host':address[0],'port':address[1]})
                return original_connect_ex(s,address)
            return reject('connect_ex',address)
        def gai(host,port,*args,**kwargs):
            if allow_address((host,port)):
                return original_gai(host,port,*args,**kwargs)
            return reject('getaddrinfo',(host,port))
        def ghba(host):
            if host=='127.0.0.1':
                return original_ghba(host)
            return reject('gethostbyaddr',host)
        def ghbn(host):
            if host=='127.0.0.1':
                return original_ghbn(host)
            return reject('gethostbyname',host)
        def ghbne(host):
            if host=='127.0.0.1':
                return original_ghbne(host)
            return reject('gethostbyname_ex',host)
        self._stack.enter_context(patch.object(socket.socket,'bind',bind))
        self._stack.enter_context(patch.object(socket.socket,'connect',connect))
        self._stack.enter_context(patch.object(socket.socket,'connect_ex',connect_ex))
        self._stack.enter_context(patch.object(socket.socket,'sendto',lambda _s,*a,**k:reject('sendto',a[-1] if a else None)))
        self._stack.enter_context(patch.object(socket,'getaddrinfo',gai))
        self._stack.enter_context(patch.object(socket,'gethostbyaddr',ghba))
        self._stack.enter_context(patch.object(socket,'gethostbyname',ghbn))
        self._stack.enter_context(patch.object(socket,'gethostbyname_ex',ghbne))
        # Preserve the class interface for yt-dlp's import-time subclass,
        # while refusing every actual process creation in this runtime.
        class DeniedPopen(subprocess.Popen):
            def __init__(self,*args,**kwargs):
                frame=sys._getframe(1);value=args[0] if args else kwargs.get('args')
                if (self_guard.phase=='import' and value==['/sbin/ldconfig','-p'] and
                    frame.f_globals.get('__name__')=='ctypes.util' and frame.f_code.co_name=='_findSoname_ldconfig' and
                    frame.f_locals.get('name')=='gmp' and not kwargs.get('shell') and not kwargs.get('executable') and
                    not any(x['kind']=='ctypes-gmp-ldconfig' for x in self_guard.probes)):
                    probe={'kind':'ctypes-gmp-ldconfig','argv':value,'phase':'import','executed':False}
                    self_guard.probes.append(probe)
                    super().__init__(*args,**kwargs);probe['executed']=True;return
                reject('Popen',{'argv':value,'phase':self_guard.phase,'caller':frame.f_code.co_name})
        self_guard=self
        self._stack.enter_context(patch.object(subprocess,'Popen',DeniedPopen))
        return self

    def __exit__(self,*exc):
        return self._stack.__exit__(*exc)

    def report(self):
        return {'ownedPort':self.port,'setupProbes':self.probes,'connections':self.connections,'denied':self.denied}


def request(port,path,method='GET',headers=None):
    assert path.startswith('/v1/') and not urlsplit(path).netloc
    conn=http.client.HTTPConnection('127.0.0.1',port,timeout=7)
    reply={'status':None,'headers':{},'body':b'','error':None}
    try:
        conn.request(method,path,body=b'{}' if method=='POST' else None,
                     headers={'Connection':'close',**(headers or {})})
        response=conn.getresponse();reply['status']=response.status
        reply['headers']={k.lower():v for k,v in response.getheaders()}
        try:
            reply['body']=response.read(256*1024)
            # read(amt) does not itself raise on a short content-length.
            length=reply['headers'].get('content-length')
            if method!='HEAD' and length is not None and len(reply['body'])!=int(length):
                reply['error']='incomplete declared content length'
        except http.client.IncompleteRead as exc:
            reply['body']=exc.partial;reply['error']='incomplete declared content length'
    except (OSError,http.client.HTTPException) as exc:
        reply['error']=f'{type(exc).__name__}: {exc}'
    finally:
        conn.close()
    return reply


def public_reply(reply,expected=None,substitute=None):
    body=reply['body']
    return {'status':reply['status'],'headers':reply['headers'],'bodyBytes':len(body),
            'bodySha256':sha(body),'error':reply['error'],
            'matchesExpectedOriginal':expected is not None and body==expected,
            'matchesSubstitute':substitute is not None and body==substitute}


def raw_head(port,path):
    # Real socket, so success cannot hide an illegitimate HEAD response payload.
    with socket.create_connection(('127.0.0.1',port),timeout=5) as s:
        s.sendall(f'HEAD {path} HTTP/1.0\r\nHost: 127.0.0.1:{port}\r\nConnection: close\r\n\r\n'.encode('ascii'))
        chunks=[]
        while True:
            c=s.recv(65536)
            if not c:break
            chunks.append(c)
            assert sum(map(len,chunks))<256*1024
    header,body=b''.join(chunks).split(b'\r\n\r\n',1)
    lines=header.decode('iso-8859-1').split('\r\n')
    return {'status':int(lines[0].split()[1]),'headers':dict((k.lower(),v) for k,v in (line.split(': ',1) for line in lines[1:])),
            'body':body,'error':None}


class Schedule:
    """A real two-thread barrier; mutates only the named owned test file."""
    def __init__(self,phase,variant,path,other,held,expected,original,substitute):
        self.phase=phase;self.variant=variant;self.path=path;self.other=other;self.held=held
        self.expected=expected;self.original=original;self.substitute=substitute
        self.entered=threading.Event();self.changed=threading.Event()
        self.calls=0;self.trace=[];self.mutation_error=None
        self.thread=threading.Thread(target=self._mutation,daemon=True)

    def _mark(self,kind,**extra):
        self.trace.append({'event':kind,'timeNs':time.monotonic_ns(),'threadId':threading.get_ident(),**extra})

    def wait_here(self,kind,**extra):
        self.calls+=1
        if self.calls!=1:
            raise AssertionError('shooting a second mutation is not allowed')
        self._mark('handler-paused',boundary=kind,**extra)
        self.entered.set()
        if not self.changed.wait(5):
            raise AssertionError('owned mutation timed out')
        if self.mutation_error:
            raise AssertionError(self.mutation_error)
        self._mark('handler-released')

    def _mutation(self):
        try:
            if not self.entered.wait(5):
                raise AssertionError('handler boundary was not reached')
            assert file_identity(self.path)==self.expected and not self.held.exists()
            # Observe original fd identity before the path exchange.
            fds=current_matching_fds(self.expected)
            os.replace(self.path,self.held)
            if self.variant=='ordinary-replacement':
                replacement=self.path.with_name('owned-incoming.mp4')
                assert not replacement.exists()
                replacement.write_bytes(self.substitute)
                os.replace(replacement,self.path)
            elif self.variant=='outside-owned-alias':
                self.path.symlink_to(self.other)
            elif self.variant=='removed':
                assert not self.path.exists()
            else:
                raise AssertionError('unknown mutation')
            self._mark('owned-mutation-completed',originalDescriptorEvidence=fds,
                       heldIdentity=file_identity(self.held),pathAfter=file_identity(self.path) if os.path.lexists(self.path) else None)
        except BaseException as exc:
            self.mutation_error=f'{type(exc).__name__}: {exc}'
            self._mark('mutation-error',error=self.mutation_error)
        finally:
            self.changed.set()

    def restore(self):
        self.thread.join(timeout=6)
        if self.thread.is_alive():
            raise AssertionError('mutation thread did not finish')
        if self.held.exists():
            # Only our test-created alias/ordinary replacement can be removed.
            if os.path.lexists(self.path):
                assert self.path.is_symlink() or self.path.is_file()
                self.path.unlink()
            os.replace(self.held,self.path)


def run(args):
    source=args.source.resolve();before=identity(source)
    assert before=={'commit':args.expect_commit,'tree':args.expect_tree,'clean':True},before
    out=args.out.resolve();out.mkdir(parents=True,exist_ok=False)
    report={'scope':__doc__,'sourceBefore':before,'checks':{},'cases':{},'passed':False}
    sys.path[:0]=[str(source/'scripts'),str(source/'local-engine')]
    def check(name,condition):
        assert name not in report['checks'],name
        report['checks'][name]=bool(condition);print('PASS' if condition else 'FAIL',name,flush=True)
    try:
        with tempfile.TemporaryDirectory(prefix='owned-r133-playback-identity-') as tmp:
            root=Path(tmp)
            # Prevent accidental runtime migration/config access outside this fixture.
            from native_test_runtime import isolated_runtime
            os.environ.update(isolated_runtime(root/'runtime'))
            for key,name in (('HOME','home'),('XDG_CONFIG_HOME','config'),('XDG_CACHE_HOME','cache'),
                             ('XDG_DATA_HOME','data-home'),('XDG_STATE_HOME','state-home'),('XDG_RUNTIME_DIR','xdg-runtime')):
                p=root/name;p.mkdir(mode=0o700);os.environ[key]=str(p)
            os.environ.update({k:'http://127.0.0.1:9' for k in ('HTTP_PROXY','HTTPS_PROXY','ALL_PROXY','http_proxy','https_proxy','all_proxy')})
            os.environ.update(NO_PROXY='127.0.0.1,localhost',no_proxy='127.0.0.1,localhost')
            for name in ('downloads','program','state'):(root/name).mkdir()
            ffmpeg=str(args.ffmpeg.resolve()) if args.ffmpeg else shutil.which('ffmpeg')
            ffprobe=str(args.ffprobe.resolve()) if args.ffprobe else shutil.which('ffprobe')
            assert ffmpeg and ffprobe
            path,other,a,b,start,end,fixtures=make_videos(root,ffmpeg,ffprobe)
            report['fixtures']=fixtures;report['range']={'start':start,'end':end,'originalSha256':sha(a[start:end+1]),'substituteSha256':sha(b[start:end+1])}
            original_id=file_identity(path);other_id=file_identity(other)
            check('two_distinct_equal_length_real_silent_videos',len(a)==len(b) and sha(a)!=sha(b) and a[start:end+1]!=b[start:end+1])
            guard=LocalOnly()
            with guard:
                from headless_api import GalaxyApiServer,GalaxyApiRequestHandler
                from headless_service import HeadlessRuntime
                from headless_media_api import HeadlessMediaApi,HeadlessMediaContext
                import headless_media_playback_http as playback
                from media_library import sync_media_library,list_media_items,resolve_media_item_path
                assert Path(playback.__file__).resolve()==(source/'local-engine/headless_media_playback_http.py').resolve()
                context=HeadlessMediaContext(root/'program',root/'state',root/'downloads')
                item_count=sync_media_library(context,[{'state':'completed','filePath':str(path),'fileName':path.name,
                                                       'label':'Owned test source','durationSeconds':1.5}])
                items=list_media_items(context)
                assert item_count==1 and len(items)==1
                media_id=items[0]['id'];check('actual_sqlite_index_points_to_only_owned_original',resolve_media_item_path(context,media_id)==path and items[0]['fileName']==path.name)
                media=HeadlessMediaApi(root/'downloads',context=context)
                runtime=HeadlessRuntime(root/'downloads',max_queue_size=2)
                guard.phase='server'
                server=GalaxyApiServer(('127.0.0.1',0),runtime,TOKEN,'127.0.0.1',media)
                port=server.server_port;guard.port=port;guard.phase='run'
                worker=threading.Thread(target=server.serve_forever,daemon=True);worker.start()
                registry=playback._MEDIA_PLAYBACK_TICKETS;registry.clear()
                try:
                    issue=f'/v1/media/{media_id}/playback-ticket'
                    auth={'Authorization':'Bearer '+TOKEN,'Content-Type':'application/json'}
                    check('real_ticket_without_bearer_rejected',request(port,issue,'POST')['status']==401)
                    def issue_ticket():
                        reply=request(port,issue,'POST',auth)
                        assert reply['status']==200 and reply['error'] is None
                        data=json.loads(reply['body'])['playback'];url=data['url']
                        assert data['mediaId']==media_id and data['mediaType']=='video' and data['expiresInSeconds']==300
                        assert url.startswith('/v1/media/playback/') and url.endswith('/'+media_id) and '?' not in url
                        assert str(path) not in url
                        return url
                    url=issue_ticket()
                    rs=request(port,url);report['cases']['control-full']=public_reply(rs,a,b)
                    check('control_real_full_200_exact_bytes_and_length',rs['status']==200 and rs['body']==a and rs['error'] is None and rs['headers']['content-length']==str(len(a)) and rs['headers']['content-type']=='video/mp4')
                    rng=f'bytes={start}-{end}';range_a=a[start:end+1];range_b=b[start:end+1]
                    def range_ok(reply,expected):
                        return reply['status']==206 and reply['error'] is None and reply['body']==expected and reply['headers'].get('content-range')==f'bytes {start}-{end}/{len(a)}' and reply['headers'].get('content-length')==str(len(expected))
                    rs=request(port,url,headers={'Range':rng});report['cases']['control-range']=public_reply(rs,range_a,range_b)
                    check('control_real_range_206_exact_distinct_slice_and_length',range_ok(rs,range_a))
                    h=raw_head(port,url);report['cases']['control-head']=public_reply(h)
                    check('control_real_head_exact_size_no_payload',h['status']==200 and not h['body'] and h['headers'].get('content-length')==str(len(a)))
                    rs=request(port,url,headers={'Range':f'bytes={len(a)}-'});report['cases']['control-invalid-range']=public_reply(rs)
                    check('control_invalid_range_416_zero_body',rs['status']==416 and not rs['body'] and rs['headers'].get('content-range')==f'bytes */{len(a)}')

                    # Positive R129 existing alias refusal (not the new race).
                    held=root/'owned-original-held.mp4'
                    os.replace(path,held);path.symlink_to(other)
                    try:
                        rs=request(port,url,headers={'Range':rng});report['cases']['control-existing-alias']=public_reply(rs,range_a,range_b)
                        check('control_preexisting_alias_does_not_stream_substitute',rs['status'] in (404,409,410,412) and rs['error'] is None and rs['body']!=range_b and rs['headers'].get('content-type','').startswith('application/json'))
                    finally:
                        path.unlink();os.replace(held,path)
                    check('control_original_restored_same_inode_mtime_hash',same_original(path,original_id,a))

                    # Observe real resolver and the exact ticket response boundary.
                    active={'schedule':None,'url':None}
                    original_resolver=playback._playable_source
                    original_send=GalaxyApiRequestHandler.send_response
                    def observed_resolver(api,requested_id):
                        result=original_resolver(api,requested_id)
                        s=active['schedule']
                        if s is not None:
                            clean,found,media_type=result
                            assert clean==media_id and Path(found)==path and media_type=='video'
                            s._mark('real-index-resolver-returned',mediaId=clean,identity=file_identity(path))
                            if s.phase=='after-index-resolve':
                                s.wait_here('after-real-index-resolver-before-caller-open')
                        return result
                    def observed_send(handler,code,message=None):
                        s=active['schedule']
                        if s is not None and handler.command=='GET' and urlsplit(handler.path).path==active['url']:
                            s._mark('real-handler-response-started',status=code)
                            if s.phase=='before-response-headers':
                                s.wait_here('before-actual-response-headers',status=code)
                        return original_send(handler,code,message)
                    def explicit_failure(reply):
                        # Only complete, explicit JSON failure counts; not a truncated 2xx.
                        if reply['status'] not in (404,409,410,412,423) or reply['error'] is not None:return False
                        if not reply['headers'].get('content-type','').startswith('application/json'):return False
                        try:p=json.loads(reply['body'])
                        except (ValueError,UnicodeError):return False
                        return isinstance(p,dict) and p.get('ok') is False and isinstance(p.get('error'),str) and bool(p['error'])

                    # 12 controlled full/Range request interleavings, tiny fixtures.
                    for phase in ('after-index-resolve','before-response-headers'):
                        for variant in ('ordinary-replacement','outside-owned-alias','removed'):
                            for mode in ('full','range'):
                                name=f'{phase}-{variant}-{mode}'
                                assert same_original(path,original_id,a) and same_original(other,other_id,b)
                                url=issue_ticket()
                                schedule=Schedule(phase,variant,path,other,held,original_id,a,b)
                                active.update(schedule=schedule,url=url)
                                schedule.thread.start()
                                try:
                                    with patch.object(playback,'_playable_source',new=observed_resolver),patch.object(GalaxyApiRequestHandler,'send_response',new=observed_send):
                                        reply=request(port,url,headers={'Range':rng} if mode=='range' else None)
                                    expected=range_a if mode=='range' else a;replacement=range_b if mode=='range' else b
                                    original_ok=(range_ok(reply,expected) if mode=='range' else
                                                 reply['status']==200 and reply['error'] is None and reply['body']==expected and reply['headers'].get('content-length')==str(len(expected)))
                                    failure_ok=explicit_failure(reply)
                                    timeline=schedule.trace[:]
                                    evidence=public_reply(reply,expected,replacement)
                                    evidence.update({'phase':phase,'variant':variant,'mode':mode,'timeline':timeline,
                                                     'boundaryCalls':schedule.calls,'mutationError':schedule.mutation_error,
                                                     'safeOriginal':original_ok,'explicitRejection':failure_ok})
                                    report['cases'][name]=evidence
                                    observed_events=[e['event'] for e in timeline]
                                    check(name+'_actual_boundary_reached_once_and_owned_mutation_executed',
                                          schedule.calls==1 and schedule.mutation_error is None and
                                          observed_events.count('real-index-resolver-returned')==1 and
                                          observed_events.count('owned-mutation-completed')==1 and
                                          observed_events.count('handler-released')==1 and
                                          observed_events.index('handler-paused')<observed_events.index('owned-mutation-completed')<observed_events.index('handler-released') and
                                          next(e['threadId'] for e in timeline if e['event']=='owned-mutation-completed') != next(e['threadId'] for e in timeline if e['event']=='handler-paused'))
                                    check(name+'_only_original_exact_bytes_or_explicit_failure',original_ok or failure_ok)
                                    if variant!='removed':
                                        check(name+'_no_substitute_bytes',reply['body']!=replacement)
                                    check(name+'_held_original_and_unrelated_owned_target_preserved',same_original(held,original_id,a) and same_original(other,other_id,b))
                                finally:
                                    active.update(schedule=None,url=None)
                                    schedule.restore()
                                check(name+'_restore_original_identity_and_bytes',same_original(path,original_id,a) and same_original(other,other_id,b))
                                # Fresh ticket and exact Range after restore.
                                post=request(port,issue_ticket(),headers={'Range':rng})
                                report['cases'][name]['afterRestore']=public_reply(post,range_a,range_b)
                                check(name+'_fresh_ticket_range_after_restoring_original',range_ok(post,range_a))
                    check('actual_jobs_remain_empty',not runtime.list_jobs())
                    check('original_and_outside_owned_target_final_integrity',same_original(path,original_id,a) and same_original(other,other_id,b))
                finally:
                    registry.clear();runtime.stop();server.shutdown();server.server_close();worker.join(timeout=5)
                report['network']=guard.report()
                check('owned_loopback_only_no_forbidden_operations',not guard.denied and all(x['host']=='127.0.0.1' and x['port']==port for x in guard.connections) and bool(guard.connections))
        report['sourceAfter']=identity(source);check('source_unchanged',before==report['sourceAfter'])
        report['passed']=all(report['checks'].values())
    except BaseException:
        import traceback
        report['exception']=traceback.format_exc()
        if 'guard' in locals():report['network']=guard.report()
        raise
    finally:
        if 'sourceAfter' not in report:report['sourceAfter']=identity(source)
        (out/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
        print(json.dumps({'passed':report['passed'],'checks':len(report['checks']),
                          'failed':[k for k,v in report['checks'].items() if not v]},ensure_ascii=False))
    return 0 if report['passed'] else 1


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--source',type=Path,required=True);p.add_argument('--expect-commit',required=True);p.add_argument('--expect-tree',required=True)
    p.add_argument('--out',type=Path,required=True);p.add_argument('--ffmpeg',type=Path);p.add_argument('--ffprobe',type=Path)
    raise SystemExit(run(p.parse_args()))
