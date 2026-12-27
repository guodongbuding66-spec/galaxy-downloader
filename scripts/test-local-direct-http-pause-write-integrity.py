"""Actual native direct-file pause/resume after an owned loopback origin changes.

No Tk, external media, user data, credentials or external network. The direct
transport is production Aria2TransferSession; all bytes are deterministic,
self-generated. Run only after the root grants an isolated test slot.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import sys
import tempfile
import threading
import time
from unittest.mock import patch
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


def run(args):
    source=args.source.resolve()
    def git(*a):return subprocess.check_output(["git","-C",str(source),*a],text=True).strip()
    head=git("rev-parse","HEAD")
    tree=git("rev-parse","HEAD^{tree}")
    # CI may have untracked interpreter caches from earlier gates. The
    # tracked tree, including all production module blobs, must be exact.
    if head!=args.expect_commit or git("status","--porcelain","--untracked-files=no"):
        raise RuntimeError("Require the named exact clean tracked source checkout")
    args.out.mkdir(parents=True,exist_ok=False)
    sys.path.insert(0,str(source/"local-engine"))
    from aria2_transfer import Aria2TransferSession,Aria2TransferOptions,direct_integrity_note
    from verified_http_ranges import PREFIX_BYTES,RANGE_BYTES,MAX_RANGE_CONNECTIONS
    from direct_http_stream import SingleHttpResponseTransfer
    assert Path(sys.modules[Aria2TransferSession.__module__].__file__).resolve().is_relative_to(source)
    temp=tempfile.TemporaryDirectory(prefix="galaxy-r112-synthetic-")
    root=Path(temp.name)
    N=8*1024*1024
    A=hashlib.shake_256(b"Galaxy R112 self-authored byte version A").digest(N)
    B=hashlib.shake_256(b"Galaxy R112 self-authored byte version B").digest(N)
    sha=lambda b:hashlib.sha256(b).hexdigest()
    def file_sha(path):
        h=hashlib.sha256()
        with path.open("rb") as f:
            for block in iter(lambda:f.read(256*1024),b""):h.update(block)
        return h.hexdigest()
    TAG_A='"r112-owned-v1"';TAG_B='"r112-owned-v2"'
    LM="Sun, 27 Dec 2026 06:00:00 GMT" # intentionally unchanged for case 3
    pause_cases=("etag-pause-412","etag-pause-new-206","last-modified-pause-same-date")
    single_cases=("single-full","single-chunked","short-write","flush-truncated")
    cases=(*pause_cases,*single_cases)
    chunked_cases={"single-chunked","flush-truncated"}
    phase={c:0 for c in cases}
    gates={c:threading.Event() for c in cases}
    requests={c:[] for c in cases}
    lock=threading.Lock()
    checks={};observations={};errors=[];sessions=[];events=[];start_clock=time.monotonic()
    # The ordinary local fixture is explicitly bound to 127.0.0.1. Reject
    # accidental Python network activity outside the owned loopback server.
    def loopback_only(event,values):
        if event in {"socket.connect","socket.bind"}:
            address=values[1]
            if isinstance(address,tuple) and address[0] not in {"127.0.0.1","::1","localhost"}:
                raise AssertionError("Non-loopback socket prohibited in this fixture")
        elif event in {"socket.getaddrinfo","socket.gethostbyname"}:
            if values[0] not in {None,"127.0.0.1","::1","localhost"}:
                raise AssertionError("Non-loopback name lookup prohibited")
    sys.addaudithook(loopback_only)
    os.environ.update({k:"127.0.0.1,localhost" for k in ("NO_PROXY","no_proxy")})
    def record_event(case,event,**values):
        with lock:events.append({"case":case,"event":event,
                                 "ms":round((time.monotonic()-start_clock)*1000,1),**values})
    def require(case,key,value):
        checks[f"{case}/{key}"]=bool(value)
        if not value:raise AssertionError(f"{case}/{key}")
    class Fixture(BaseHTTPRequestHandler):
        protocol_version="HTTP/1.1"
        def log_message(self,*_):
            pass
        def do_GET(self):
            case=self.path.removeprefix("/")
            if case not in phase:
                self.send_error(404);return
            with lock:
                current=phase[case]
            raw=self.headers.get("Range")
            match=re.fullmatch(r"bytes=(\d+)-(\d+)",raw or "")
            if raw and not match:
                self.send_error(400);return
            first,last=(int(match[1]),int(match[2])) if match else (0,N-1)
            if not (0<=first<=last<N):
                self.send_error(416);return
            data=A if current==0 else B
            tag=TAG_A if current==0 else TAG_B
            code=206 if match else 200
            if case=="etag-pause-412" and current!=0 and match:
                code=412
            row={"phase":current,"range":raw,"if_match":self.headers.get("If-Match"),
                 "first":first,"last":last,"status":code,
                 "etag":None if case.startswith("last-modified") or case in single_cases else tag,
                 "last_modified":LM if case.startswith("last-modified") else None,
                 "chunked":case in chunked_cases,"declared_length":None if case in chunked_cases else (0 if code==412 else last-first+1)}
            with lock:requests[case].append(row)
            self.send_response(code);self.send_header("Connection","close")
            self.send_header("Accept-Ranges","bytes")
            if case in chunked_cases:self.send_header("Transfer-Encoding","chunked")
            else:self.send_header("Content-Length","0" if code==412 else str(last-first+1))
            if case.startswith("last-modified"):
                self.send_header("Last-Modified",LM)
            elif case not in single_cases:
                self.send_header("ETag",tag)
            if code==206:
                self.send_header("Content-Range",f"bytes {first}-{last}/{N}")
            self.end_headers()
            if code==412:return
            try:
                for offset in range(first,last+1,64*1024):
                    end=min(offset+64*1024,last+1)
                    block=data[offset:end]
                    if case in chunked_cases:
                        self.wfile.write(f"{len(block):x}\r\n".encode()+block+b"\r\n")
                    else:self.wfile.write(block)
                    self.wfile.flush()
                    # Strong path: first full 2MiB range completes, other
                    # ranges halt after a short fragment for deterministic
                    # real pause with at least one committed span.
                    if current==0 and match and first!=PREFIX_BYTES and offset==first:
                        gates[case].wait(15)
                    # Weak validator alone: stall after 1MiB of a full GET.
                    elif current==0 and case.startswith("last-modified") and end==PREFIX_BYTES:
                        gates[case].wait(15)
                if case in chunked_cases:
                    self.wfile.write(b"0\r\n\r\n");self.wfile.flush()
            except (BrokenPipeError,ConnectionResetError,OSError):
                pass
    server=ThreadingHTTPServer(("127.0.0.1",0),Fixture)
    server.daemon_threads=True
    server_thread=threading.Thread(target=server.serve_forever,daemon=True)
    server_thread.start()
    origin=f"http://127.0.0.1:{server.server_port}/"
    def wait_for(case,predicate,description,seconds=20):
        end=time.monotonic()+seconds
        while time.monotonic()<end:
            if predicate():return
            time.sleep(.015)
        raise TimeoutError(f"{case}: {description}")
    def rows(case,p=None):
        with lock:return [dict(r) for r in requests[case] if p is None or r["phase"]==p]
    def change_phase(case,value):
        with lock:phase[case]=value
    def stage_has_prefix(s):
        stage=s.snapshot().checkpoint_directory
        file=stage/"fixture.bin" if stage else None
        try:return bool(file and file.is_file() and file.stat().st_size>=PREFIX_BYTES)
        except OSError:return False
    def finish_state(case,session,expected):
        # Terminal states are reached by production worker, not injected.
        wait_for(case,lambda:session.state in {"completed","failed","cancelled"},f"expected {expected}")
        session.join(5)
        snap=session.snapshot()
        require(case,f"actual_terminal_{expected}",snap.state==expected)
        return snap
    try:
        for case in pause_cases:
            target=root/case
            # No real aria2 binary needed for the production no-SHA path;
            # ensure accidental child startup would be an immediate failure.
            def forbid_child(*a,**kw):
                raise AssertionError("Native no-SHA transport must not launch an external process")
            session=Aria2TransferSession(root/"not-an-executable",Aria2TransferOptions(
                origin+case,target,"fixture.bin",connections=2,sha256="",max_attempts=3,
                enable_strong_etag=True),popen_factory=forbid_child,retry_base_seconds=0)
            sessions.append(session)
            session.start()
            if case.startswith("etag"):
                wait_for(case,lambda:session.snapshot().verified_range_bytes>=PREFIX_BYTES+RANGE_BYTES,
                         "first complete native ETag span")
            else:
                wait_for(case,lambda:stage_has_prefix(session),"first actual single-response bytes")
            require(case,"pause_admitted",session.pause())
            wait_for(case,lambda:session.state=="paused","native paused state")
            session.join(5);gates[case].set()
            snap=session.snapshot()
            stage=snap.checkpoint_directory
            require(case,"exact_old_stage_exists",stage is not None and (stage/"fixture.bin").is_file())
            file=stage/"fixture.bin";old_sha=file_sha(file);old_size=file.stat().st_size
            require(case,"no_output_at_pause",session.confirmed_output_path() is None
                    and not (target/"fixture.bin").exists())
            old_spans=[]
            if case.startswith("etag"):
                require(case,"real_strong_checkpoint_not_complete",snap.strong_etag_verified
                        and not snap.restart_required and PREFIX_BYTES+RANGE_BYTES<=snap.verified_range_bytes<N)
                with file.open("rb") as f:
                    for x in session._range_checkpoint.spans():
                        f.seek(x.start);actual=f.read(x.end-x.start)
                        require(case,f"verified_original_span_{x.start}",sha(actual)==x.digest.hex()==sha(A[x.start:x.end]))
                        old_spans.append((x.start,x.end,x.digest.hex()))
            else:
                require(case,"last_modified_not_treated_as_strong",not snap.strong_etag_verified
                        and snap.restart_required and PREFIX_BYTES<=old_size<N)
                require(case,"single_response_old_prefix_exact",old_sha==sha(A[:old_size]))
            record_event(case,"paused",size=old_size,sha256=old_sha,verified=snap.verified_range_bytes)
            change_phase(case,1)
            require(case,"resume_admitted_after_origin_changes",session.resume())
            if case.startswith("etag"):
                bad=finish_state(case,session,"failed")
                after=rows(case,1)
                require(case,"resume_attempted_range_if_match_original",bool(after)
                        and all(r["range"] and r["if_match"]==TAG_A for r in after))
                require(case,"no_automatic_full_restart",len(after)<=MAX_RANGE_CONNECTIONS
                        and all(r["status"]==(412 if case=="etag-pause-412" else 206) for r in after))
                require(case,"no_reuse_of_previously_verified_ranges",
                        all(not any(r["first"]<end and r["last"]+1>start for start,end,_ in old_spans)
                            for r in after))
                require(case,"changed_version_failed_closed",bad.progress.percent<100
                        and not bad.strong_etag_verified and bad.restart_required
                        and session._range_checkpoint is not None and not session._range_checkpoint.valid
                        and session.confirmed_output_path() is None and not (target/"fixture.bin").exists())
                require(case,"no_new_version_bytes_written_to_old_stage",file_sha(file)==old_sha
                        and file.stat().st_size==old_size)
                record_event(case,"resume_rejected",error=bad.error,requests=len(after),
                             old_sha256=file_sha(file))
                change_phase(case,2)
                require(case,"explicit_retry_admitted",session.retry())
                done=finish_state(case,session,"completed")
                final_requests=rows(case,2)
                require(case,"explicit_retry_fresh_full_response_only",len(final_requests)==1
                        and not final_requests[0]["range"] and final_requests[0]["if_match"] is None
                        and final_requests[0]["status"]==200)
            else:
                done=finish_state(case,session,"completed")
                after=rows(case,1)
                require(case,"unchanged_weak_timestamp_still_fresh_full_response",len(after)==1
                        and not after[0]["range"] and after[0]["if_match"] is None
                        and after[0]["last_modified"]==LM)
            final=target/"fixture.bin"
            require(case,"completed_exact_new_version",done.state=="completed" and done.progress.percent==100
                    and session.confirmed_output_path()==final and final.stat().st_size==N
                    and file_sha(final)==sha(B))
            require(case,"old_version_not_mixed_or_deleted",old_sha==file_sha(file)
                    and file.stat().st_size==old_size and stage in done.retained_checkpoint_directories)
            require(case,"explicit_zero_restart_not_claimed_strong",done.restarts_without_sha==1
                    and not done.strong_etag_verified)
            observations[case]={"old_bytes":old_size,"old_sha256":old_sha,"verified_spans":old_spans,
                                "new_bytes":final.stat().st_size,"new_sha256":file_sha(final),
                                "note":direct_integrity_note(done),"state":done.state}
            record_event(case,"completed_new_version",sha256=file_sha(final))

        # Normal complete single response and normal unknown-length
        # (properly framed chunked) response, then distinct storage faults.
        for case in single_cases:
            target=root/case
            calls=[]
            original_open=Path.open
            class FaultWriter:
                def __init__(self,handle):self.handle=handle
                def __enter__(self):
                    self.handle.__enter__()
                    return self
                def __exit__(self,*exc):return self.handle.__exit__(*exc)
                def __getattr__(self,name):return getattr(self.handle,name)
                def write(self,data):
                    if case=="short-write" and not calls and len(data)>1:
                        accepted=self.handle.write(data[:len(data)//2])
                        calls.append({"requested":len(data),"reported":accepted})
                        return accepted
                    return self.handle.write(data)
                def flush(self):
                    self.handle.flush()
                    if case=="flush-truncated" and not calls:
                        before=os.fstat(self.handle.fileno()).st_size
                        self.handle.truncate(before-65536);self.handle.flush()
                        calls.append({"before":before,"after":os.fstat(self.handle.fileno()).st_size})
            def fixture_open(path,*a,**kw):
                handle=original_open(path,*a,**kw)
                mode=a[0] if a else kw.get("mode","r")
                if (case in {"short-write","flush-truncated"} and mode=="xb"
                        and path.name=="fixture.bin" and path.parent.parent==target
                        and path.parent.name.startswith(".galaxy-aria2-")):
                    return FaultWriter(handle)
                return handle
            def forbid_short_child(*a,**kw):raise AssertionError("No external child for native no-SHA fixture")
            s=Aria2TransferSession(root/"not-an-executable",Aria2TransferOptions(
                origin+case,target,"fixture.bin",connections=1,max_attempts=1,sha256=""),
                popen_factory=forbid_short_child,retry_base_seconds=0)
            sessions.append(s)
            with patch.object(Path,"open",fixture_open):
                s.start()
                wait_for(case,lambda:s.state in {"completed","failed","cancelled"},"single response terminal")
                s.join(5)
            snap=s.snapshot();final=target/"fixture.bin"
            require(case,"actual_origin_one_complete_response",len(rows(case))==1 and rows(case)[0]["status"]==200
                    and rows(case)[0]["range"] is None and rows(case)[0]["etag"] is None)
            require(case,"actual_http_framing_contract",rows(case)[0]["declared_length"]==(None if case in chunked_cases else N)
                    and rows(case)[0]["chunked"]==(case in chunked_cases))
            if case=="short-write":
                require(case,"actual_short_write_injection_once",len(calls)==1 and calls[0]["reported"]<calls[0]["requested"])
            elif case=="flush-truncated":
                require(case,"actual_post_flush_truncation_once",len(calls)==1 and calls[0]["before"]==N
                        and calls[0]["after"]==N-65536)
            else:
                require(case,"ordinary_single_body_exact",not calls and snap.state=="completed"
                        and snap.progress.percent==100 and s.confirmed_output_path()==final
                        and final.is_file() and final.stat().st_size==N and file_sha(final)==sha(A))
            observations[case]={"injection":("controlled short-write return from own file wrapper" if case=="short-write"
                    else "controlled truncate after flush on own file wrapper" if case=="flush-truncated" else None),
                    "calls":calls,"state":snap.state,"progress":snap.progress.percent,
                    "published":final.exists(),"confirmed":s.confirmed_output_path() is not None,
                    "actual_output_size":final.stat().st_size if final.exists() else None,
                    "actual_output_sha256":file_sha(final) if final.exists() else None,
                    "fixture_bytes":N,"fixture_sha256":sha(A),"error":snap.error}
            if snap.checkpoint_directory is not None:
                partial=snap.checkpoint_directory/"fixture.bin"
                if partial.is_file():
                    observations[case]["retained_partial_bytes"]=partial.stat().st_size
                    observations[case]["retained_partial_sha256"]=file_sha(partial)
            if case in {"short-write","flush-truncated"}:
                # Soft red so the original wrong-published digest survives.
                checks[f"{case}/local_write_fault_must_not_complete_or_publish"]=(snap.state=="failed"
                        and snap.progress.percent<100 and s.confirmed_output_path() is None and not final.exists())
                if snap.state=="failed":
                    require(case,"fault_retains_safe_partial",
                            snap.checkpoint_directory is not None and
                            (snap.checkpoint_directory/"fixture.bin").is_file())
                    expected=A[:calls[0]["reported"]] if case=="short-write" else A[:N-65536]
                    partial=snap.checkpoint_directory/"fixture.bin"
                    require(case,"retained_bytes_exact_fault_prefix",partial.stat().st_size==len(expected)
                            and file_sha(partial)==sha(expected))
    except BaseException as exc:
        errors.append(repr(exc))
    finally:
        for gate in gates.values():gate.set()
        for session in sessions:
            try:
                if session.state not in {"completed","failed","cancelled"}:session.cancel()
                session.join(5)
            except Exception as exc:errors.append(repr(exc))
        server.shutdown();server.server_close();server_thread.join(3)
        temp.cleanup()
    report={"commit":head,"tree":tree,
            "product_blobs":{n:git("rev-parse",f"HEAD:local-engine/{n}") for n in
                             ("aria2_transfer.py","verified_http_ranges.py","direct_http_stream.py","aria2_output_guard.py")},
            "fixture_bytes":N,"original_sha256":sha(A),"changed_sha256":sha(B),
            "checks":checks,"observations":observations,"requests":requests,"events":events,
            "errors":errors,"source_clean":not git("status","--porcelain","--untracked-files=no"),
            "scope":"Owned binary fixture, direct HTTP loopback, no Tk/external child; real pause source change and distinct synthetic storage fault injection.",
            "passed":len(observations)==len(cases) and bool(checks) and all(checks.values()) and not errors}
    (args.out/"report.json").write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps({"passed":report["passed"],"checks":len(checks),"errors":errors,
                      "observations":observations},ensure_ascii=False))
    return 0 if report["passed"] else 1


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--source",type=Path,required=True)
    p.add_argument("--expect-commit",required=True)
    p.add_argument("--out",type=Path,required=True)
    raise SystemExit(run(p.parse_args()))
