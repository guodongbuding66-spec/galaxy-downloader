"""Real strong-validator HTTP ranges, Task Center controls and adversarial fixtures.

All bytes are generated locally. No third-party, media, torrent or credentials.
"""
from __future__ import annotations

import argparse
from collections import defaultdict
import hashlib
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import shutil
import socket
import sys
import tempfile
import threading
import time
import tkinter as tk
from tkinter import ttk
from unittest.mock import patch
from PIL import ImageGrab

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"local-engine"))
from aria2_transfer import Aria2TransferOptions,Aria2TransferSession,direct_integrity_note
from aria2_output_guard import _stage_manifest
from aria2_task_provider import register_aria2_session
from verified_http_ranges import PREFIX_BYTES,RANGE_BYTES,MAX_RANGE_CONNECTIONS
from http_open_gate import OPEN_RESPONSE_DEADLINE

N=8*1024*1024
A=hashlib.shake_256(b"Galaxy R20 test-owned version A").digest(N)
B=hashlib.shake_256(b"Galaxy R20 test-owned version B").digest(N)
SHA=lambda data:hashlib.sha256(data).hexdigest()
TAG='"owned-strong-v1"';TAG_B='"owned-strong-v2"'
STALL={"stable-resume","local-modified","hash-recheck","stage-replaced","disk-resume","cancel"}
PROTOCOL_ERRORS={"changed","status-412","status-416","ignored-200","weak-range","missing-range-etag","wrong-total","wrong-start","wrong-end","wrong-length","duplicate-range","encoded-range","multipart-range","redirect-range","cross-range","mid-version"}
FALLBACKS={"weak","missing","duplicate-etag","no-accept-ranges","vary-star","tiny","conditional","single-option"}


def walk(widget):
    yield widget
    for child in widget.winfo_children():yield from walk(child)


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument("--screens",type=Path,required=True);args=parser.parse_args();args.screens.mkdir(parents=True,exist_ok=True)
    from native_test_runtime import isolated_runtime, task_center_model_values
    runtime=tempfile.TemporaryDirectory(prefix="galaxy-r20-fixture-");os.environ.update(isolated_runtime(Path(runtime.name)/"runtime"))
    import entrypoint
    from task_center import _show_task_center
    from job_history import load_history
    engine=entrypoint.engine;app=engine.EngineWindow(None);app.geometry("1366x900+10+10");app.update()
    root=engine.default_download_dir()/"r20-fixtures";root.mkdir(parents=True,exist_ok=True)
    requests=defaultdict(list);phase=defaultdict(int);peak=defaultdict(int);active=defaultdict(int);lock=threading.Lock();results=[];sessions=[];errors=[]
    stalls=defaultdict(threading.Event);commit=defaultdict(threading.Event);header_started=defaultdict(threading.Event)
    app.report_callback_exception=lambda *exc:errors.append(str(exc[1]))

    class Sink(BaseHTTPRequestHandler):
        def log_message(self,*_):pass
        def do_GET(self):
            with lock:requests["sink"].append({"auth":bool(self.headers.get("Authorization"))})
            self.send_error(500)
    sink=ThreadingHTTPServer(("127.0.0.1",0),Sink);threading.Thread(target=sink.serve_forever,daemon=True).start()

    class Fixture(BaseHTTPRequestHandler):
        protocol_version="HTTP/1.1"
        def log_message(self,*_):pass
        def do_GET(self):
            case=self.path.split("?",1)[0].lstrip("/");range_=self.headers.get("Range","")
            match=re.fullmatch(r"bytes=(\d+)-(\d+)",range_)
            size=N//16 if case=="tiny" else N
            start=int(match[1]) if match else 0;end=int(match[2]) if match else size-1
            current=phase[case]
            row={"range":range_,"start":start,"end":end,"ifMatch":self.headers.get("If-Match"),"phase":current,
                 "auth":self.headers.get("Authorization")=="Bearer owned-test-header","cookie":self.headers.get("Cookie")=="owned=1","sent":0}
            with lock:
                requests[case].append(row)
                if match:active[case]+=1;peak[case]=max(active[case],peak[case])
            try:
                if case=="initial-redirect":
                    self.send_response(302);self.send_header("Location","/redirect-target");self.send_header("Content-Length","0");self.end_headers();return
                if match and case in {"header-cancel","header-deadline","header-pause"} and not current:
                    self.connection.sendall(b"HTTP/1.1 206 Partial Content\r\nX-Slow-Owned: ")
                    header_started[case].set()
                    while not stalls[case].wait(.15):self.connection.sendall(b"x")
                    self.close_connection=True;return
                if match and case in {"redirect-range","cross-range"}:
                    self.send_response(302);self.send_header("Location","/should-not-fetch" if case=="redirect-range" else f"http://127.0.0.1:{sink.server_port}/sink");self.send_header("Content-Length","0");self.end_headers();return
                if match and case in {"status-412","status-416"}:
                    self.send_error(412 if case=="status-412" else 416);return
                status=206 if match else 200;etag=TAG;data=A;declared_total=size;declared_start=start;declared_end=end;length=end-start+1
                if case=="changed" and (match or current):etag=TAG_B;data=B
                if case=="mid-version" and match and start>PREFIX_BYTES:
                    commit[case].wait(10);etag=TAG_B;data=B
                if case=="weak":etag='W/"owned-weak"'
                if case=="weak-range" and match:etag='W/"owned-strong-v1"'
                if case=="ignored-200" and match:status=200;start=0;end=size-1;length=size
                if case=="wrong-total" and match:declared_total+=1
                if case=="wrong-start" and match:declared_start-=1
                if case=="wrong-end" and match:declared_end-=1
                if case=="wrong-length" and match:length-=1
                self.send_response(status);self.send_header("Connection","close")
                if case!="no-accept-ranges":self.send_header("Accept-Ranges","bytes")
                if case!="missing" and not (case=="missing-range-etag" and match):self.send_header("ETag",etag)
                if case=="duplicate-etag":self.send_header("ETag",etag)
                if case=="vary-star":self.send_header("Vary","*")
                if case=="unknown-strong-name":self.send_header("Content-Disposition","attachment; filename=fallback.bin; filename*=UTF-8''%E6%B5%8B%E8%AF%95.bin")
                self.send_header("Content-Length",str(length))
                if status==206:
                    field=f"bytes {declared_start}-{declared_end}/{declared_total}"
                    self.send_header("Content-Range",field)
                    if case=="duplicate-range" and match:self.send_header("Content-Range",field)
                if case=="encoded-range" and match:self.send_header("Content-Encoding","gzip")
                if case=="multipart-range" and match:self.send_header("Content-Type","multipart/byteranges; boundary=owned")
                self.end_headers()
                limit=end+1
                if case=="truncated" and match and not current and start==PREFIX_BYTES:limit=start+262144
                for offset in range(start,limit,32768):
                    block=data[offset:min(limit,offset+32768)];self.wfile.write(block);self.wfile.flush();row["sent"]+=len(block)
                    if match and case in STALL and not current and (start>PREFIX_BYTES or case=="cancel") and row["sent"]>=262144:
                        stalls[case].wait(20)
                    if case.startswith("perf-") or case=="one-resume":time.sleep(.012 if not current else .002)
                    elif match and case in {"stable-resume","parallel","cancel","cancel-final"}:time.sleep(.003)
                if case=="truncated" and match and not current and start==PREFIX_BYTES:
                    self.close_connection=True;self.connection.shutdown(socket.SHUT_RDWR)
            except (BrokenPipeError,ConnectionResetError,OSError):pass
            finally:
                if match:
                    with lock:active[case]-=1
    server=ThreadingHTTPServer(("127.0.0.1",0),Fixture);threading.Thread(target=server.serve_forever,daemon=True).start()
    origin=f"http://127.0.0.1:{server.server_port}/"
    def wait_for(pred,label,timeout=25):
        deadline=time.monotonic()+timeout
        while time.monotonic()<deadline:
            app.update()
            if pred():return
            time.sleep(.015)
        app.update_idletasks()
        ImageGrab.grab(xdisplay=os.environ.get("DISPLAY")).save(args.screens/"timeout.png")
        raise AssertionError(label)
    def new(case,*,connections=16,attempts=1,headers=(),tracked=False,enable=True,name="fixture.bin"):
        s=Aria2TransferSession(Path("aria2-not-needed-for-native").resolve(),Aria2TransferOptions(origin+case,root/case,name,connections=connections,max_attempts=attempts,headers=headers,enable_strong_etag=enable),retry_base_seconds=0)
        sessions.append(s);key=register_aria2_session(s,title="R20 "+case) if tracked else None
        return s,key
    def terminal(s):
        wait_for(lambda:s.state in {"completed","failed","cancelled"},"terminal "+s.options.source);s.join(3);return s.snapshot()
    def exact(s,data=A,name="fixture.bin"):
        snap=terminal(s);p=s.options.destination/name
        assert snap.state=="completed" and snap.progress.percent==100 and p.read_bytes()==data,snap
        assert s.confirmed_output_path()==p
        return snap
    def failed(s):
        snap=terminal(s);assert snap.state=="failed" and snap.progress.percent<100 and not (s.options.destination/"fixture.bin").exists() and s.confirmed_output_path() is None,snap
        return snap
    def spans(s):
        return tuple((v.start,v.end,v.digest.hex()) for v in s._range_checkpoint.spans())
    def verified_pause(s,case,ui=None):
        wait_for(lambda:s.snapshot().verified_range_bytes>=PREFIX_BYTES+RANGE_BYTES,"real fully verified bytes")
        if ui:click(ui,"暂停任务")
        else:assert s.pause()
        wait_for(lambda:s.state=="paused","verified pause");s.join(3);stalls[case].set()
        snap=s.snapshot();old=spans(s);assert snap.strong_etag_verified and not snap.restart_required and snap.verified_range_bytes==sum(end-start for start,end,_ in old)
        assert snap.verified_range_bytes>=PREFIX_BYTES+RANGE_BYTES and snap.verified_range_bytes<N
        path=snap.checkpoint_directory/"fixture.bin"
        with path.open("rb") as handle:
            for start,end,sha in old:handle.seek(start);assert SHA(handle.read(end-start))==sha==SHA(A[start:end])
        assert not (s.options.destination/"fixture.bin").exists()
        return snap,old
    def row_requests(case):return list(requests[case])
    def resume_ranges_only_missing(case,before,old):
        for req in row_requests(case)[before:]:
            assert req["range"] and req["ifMatch"]==TAG and not any(req["start"]<b and req["end"]+1>a for a,b,_ in old),req
    def show(case):
        _show_task_center(app,engine);d=app._task_center_window;d.geometry("1366x860+20+12");d.lift();app.update();tree=next(w for w in walk(d) if isinstance(w,ttk.Treeview))
        def row():return next((r for r in tree.get_children() if "R20 "+case in " ".join(map(str,task_center_model_values(tree,r)))),None)
        wait_for(lambda:bool(row()),"actual task row "+case);tree.see(row());tree.selection_set(row());tree.event_generate("<<TreeviewSelect>>");app.update();return d
    def click(dialog,label):
        def button():return next((w for w in walk(dialog) if isinstance(w,tk.Button) and w.cget("text")==label and str(w.cget("state"))!="disabled"),None)
        wait_for(lambda:button() is not None,"enabled "+label);b=button();x=b.winfo_width()//2;y=b.winfo_height()//2
        assert app.winfo_containing(b.winfo_rootx()+x,b.winfo_rooty()+y) is b,label
        b.event_generate("<Enter>",x=x,y=y);b.event_generate("<ButtonPress-1>",x=x,y=y);app.update();b.event_generate("<ButtonRelease-1>",x=x,y=y);app.update()
    def labels(d):
        # Read actual mapped glyphs from the new scrollable detail widget,
        # not hidden model state or an obsolete Label-only assumption.
        texts=[]
        for w in walk(d):
            if not w.winfo_ismapped():
                continue
            if isinstance(w,tk.Label):
                var=str(w.cget("textvariable"));texts.append(str(app.getvar(var)) if var else str(w.cget("text")))
            elif isinstance(w,tk.Text):
                raw=w.get("1.0","end-1c")
                rendered=[]
                for index,char in enumerate(raw):
                    box=w.bbox(f"1.0+{index}c")
                    rendered.append(char if (box and box[0]>=0 and box[1]>=0 and box[0]+box[2]<=w.winfo_width() and box[1]+box[3]<=w.winfo_height()) else "\n")
                texts.append("".join(rendered))
        return "\n".join(texts)
    def shot(label):
        app.update_idletasks();app.update();ImageGrab.grab(xdisplay=os.environ.get("DISPLAY")).save(args.screens/(label+".png"))
    def result(case,**values):
        results.append({"case":case,**values});print(json.dumps(results[-1],ensure_ascii=False),flush=True)
        # All assertions for this identity have finished and its workers are
        # joined. Remove only this test-owned isolated fixture to bound CI
        # temporary-space use; the product never automatically removes old
        # checkpoints. Hashes, requests and screenshots are already recorded.
        fixture=root/case
        if fixture.is_dir():shutil.rmtree(fixture)


    try:
        s,key=new("stable-resume",tracked=True,headers=("Authorization: Bearer owned-test-header","Cookie: owned=1"));s.start();dialog=show("stable-resume")
        snap,old=verified_pause(s,"stable-resume",dialog);stage=snap.checkpoint_directory
        wait_for(lambda:"已核验" in labels(dialog) and "强 ETag" in labels(dialog),"matched resume note");shot("01-strong-etag-verified-paused")
        before=len(requests["stable-resume"]);phase["stable-resume"]=1;click(dialog,"继续任务");final=exact(s);resume_ranges_only_missing("stable-resume",before,old)
        assert final.strong_etag_verified and final.verified_range_bytes==N and final.restarts_without_sha==0 and not stage.exists()
        assert all(r["auth"] and r["cookie"] for r in requests["stable-resume"])
        row=next(r for r in load_history(engine) if r["id"]==key);assert row["state"]=="completed" and "owned-test-header" not in json.dumps(row) and TAG not in json.dumps(row)
        wait_for(lambda:"强 ETag 同版本区间下载完成" in labels(dialog),"complete verified note");shot("02-strong-etag-resumed-complete");dialog.destroy()
        result("stable-resume",committedBytes=snap.verified_range_bytes,committedSpans=old,requests=row_requests("stable-resume"),sha=SHA(A),historyPrivate=True)
        s,_=new("parallel");s.start();snap=exact(s);assert snap.strong_etag_verified and 1<peak["parallel"]<=MAX_RANGE_CONNECTIONS
        assert all(r["ifMatch"]==TAG for r in requests["parallel"] if r["range"]);result("parallel",peak=peak["parallel"],sha=SHA(A),requests=row_requests("parallel"))
        s,_=new("one",connections=1);s.start();assert exact(s).strong_etag_verified and len(requests["one"])==1;result("one",requests=1)
        s,_=new("one-resume",connections=1);s.start();snap,old=verified_pause(s,"one-resume");before=len(requests["one-resume"]);phase["one-resume"]=1;assert s.resume();exact(s);resume_ranges_only_missing("one-resume",before,old);result("one-resume",committedBytes=snap.verified_range_bytes,rangeRequests=len(requests["one-resume"])-before)
        for case in sorted(FALLBACKS):
            s,_=new(case,headers=("If-Match: "+TAG,) if case=="conditional" else (),enable=case!="single-option");s.start();snap=exact(s,A[:N//16] if case=="tiny" else A)
            assert not snap.strong_etag_verified and len(requests[case])==1 and not requests[case][0]["range"],case;result(case,singleFullResponse=True)
        for case in sorted(PROTOCOL_ERRORS):
            s,key=new(case,attempts=3,tracked=case=="changed",headers=("Authorization: Bearer owned-test-header",) if case=="cross-range" else ());s.start()
            if case=="mid-version":
                wait_for(lambda:s.snapshot().verified_range_bytes>=PREFIX_BYTES+RANGE_BYTES,"first range committed before origin changes")
                commit[case].set()
            snap=failed(s)
            assert not snap.strong_etag_verified and snap.restart_required and s._range_checkpoint is not None and not s._range_checkpoint.valid
            assert sum(not q["range"] for q in requests[case])==1 and len(requests[case])<=1+MAX_RANGE_CONNECTIONS
            assert not requests["sink"] and not requests["should-not-fetch"]
            if case=="mid-version":assert s._range_checkpoint.verified_bytes>=PREFIX_BYTES+RANGE_BYTES
            if case=="changed":
                d=show(case);shot("03-validator-change-rejected");assert "强 ETag" in labels(d);old_path=snap.checkpoint_directory;old_digest=SHA((old_path/"fixture.bin").read_bytes());phase[case]=1;before=len(requests[case]);click(d,"从头重试");done=exact(s,B);assert not done.strong_etag_verified and SHA((old_path/"fixture.bin").read_bytes())==old_digest
                assert len(requests[case])==before+1 and not requests[case][-1]["range"]
                d.destroy();row=next(r for r in load_history(engine) if r["id"]==key);assert row["state"]=="completed"
            result(case,rejected=True,requests=row_requests(case),error=snap.error,safeManualSingleRestart=(case=="changed"))
        s,_=new("truncated");s.start();snap=failed(s);assert snap.strong_etag_verified and not snap.restart_required;old=spans(s);before=len(requests["truncated"]);phase["truncated"]=1;assert s.retry();exact(s);resume_ranges_only_missing("truncated",before,old);result("truncated",committedBefore=snap.verified_range_bytes,resumeRequests=len(requests["truncated"])-before)
        for case in ("local-modified","hash-recheck","stage-replaced","disk-resume"):
            s,_=new(case);s.start();snap,old=verified_pause(s,case);stage=snap.checkpoint_directory;p=stage/"fixture.bin";before=len(requests[case]);phase[case]=1
            if case in {"local-modified","hash-recheck"}:
                st=p.stat()
                with p.open("r+b") as file:file.seek(10);file.write(bytes([A[10]^255]));file.flush()
                os.utime(p,ns=(st.st_atime_ns,st.st_mtime_ns));assert p.stat().st_size==st.st_size and p.stat().st_mtime_ns==st.st_mtime_ns
                if case=="hash-recheck":
                    # A test-only injected metadata admission demonstrates
                    # the independent byte-hash gate even if stamps match.
                    s._output_guard.manifest=_stage_manifest(stage,direct=True)
                assert s.resume();bad=failed(s);assert len(requests[case])==before
                if case=="hash-recheck":assert "区间字节变化" in bad.error and not s._range_checkpoint.valid
                else:assert "暂存文件已变化" in bad.error
                result(case,networkRequests=0,byteHashIndependent=case=="hash-recheck",error=bad.error)
            elif case=="stage-replaced":
                saved=stage.with_name(stage.name+"-saved");stage.rename(saved);stage.mkdir();(stage/"fixture.bin").write_bytes(b"foreign")
                assert s.resume();failed(s);assert len(requests[case])==before and (stage/"fixture.bin").read_bytes()==b"foreign"
                (stage/"fixture.bin").unlink();stage.rmdir();saved.rename(stage);assert s.retry();exact(s);resume_ranges_only_missing(case,before,old);result(case,networkRequestsWhileMoved=0,restored=True)
            else:
                with patch("verified_http_ranges.shutil.disk_usage",return_value=shutil._ntuple_diskusage(100,100,0)):
                    assert s.resume();bad=failed(s);assert "磁盘空间不足" in bad.error and s._range_checkpoint.valid
                assert len(requests[case])==before;assert s.retry();exact(s);resume_ranges_only_missing(case,before,old);result(case,networkRequestsWhileNoSpace=0,recovered=True)
        s,key=new("cancel",tracked=True);s.start();wait_for(lambda:peak["cancel"]>=2 and s.snapshot().strong_etag_verified,"actual live range sockets")
        d=show("cancel");t=time.monotonic();click(d,"取消任务");wait_for(lambda:s.state=="cancelled","range socket cancellation",timeout=4);elapsed=time.monotonic()-t;s.join(3);stalls["cancel"].set()
        assert not (s.options.destination/"fixture.bin").exists() and s._thread and not s._thread.is_alive();assert next(r for r in load_history(engine) if r["id"]==key)["state"]=="cancelled"
        wait_for(lambda:"已取消" in labels(d),"cancel status");shot("04-range-cancelled");d.destroy();result("cancel",elapsed=round(elapsed,3),peak=peak["cancel"],noFinal=True)
        # Connected pre-header I/O must be cancellable even though a byte
        # arrives every 150ms and the normal socket inactivity timeout would
        # never expire. No 206 headers/body is eligible for span commitment.
        s,key=new("header-cancel",tracked=True);s.start();wait_for(header_started["header-cancel"].is_set,"range partial headers")
        d=show("header-cancel");t=time.monotonic();click(d,"取消任务");wait_for(lambda:s.state=="cancelled","range pre-header cancellation",timeout=4);elapsed=time.monotonic()-t;s.join(3)
        assert not s._thread.is_alive() and s.snapshot().verified_range_bytes==PREFIX_BYTES and not (s.options.destination/"fixture.bin").exists()
        stalls["header-cancel"].set();shot("06-range-pre-header-cancelled");d.destroy();result("range-header-cancel",elapsed=round(elapsed,3),verifiedBytes=PREFIX_BYTES)
        s,_=new("header-pause");s.start();wait_for(header_started["header-pause"].is_set,"range pause partial headers");t=time.monotonic();assert s.pause();wait_for(lambda:s.state=="paused","range pre-header pause",timeout=4);elapsed=time.monotonic()-t;s.join(3);stalls["header-pause"].set();old=spans(s);before=len(requests["header-pause"])
        assert s.snapshot().verified_range_bytes==PREFIX_BYTES;phase["header-pause"]=1;assert s.resume();exact(s);resume_ranges_only_missing("header-pause",before,old);result("range-header-pause",elapsed=round(elapsed,3),verifiedBytes=PREFIX_BYTES,sha=SHA(A))
        s,key=new("header-deadline",tracked=True);s.start();wait_for(header_started["header-deadline"].is_set,"range deadline partial headers");t=time.monotonic()
        wait_for(lambda:s.state=="failed","absolute range response header deadline",timeout=OPEN_RESPONSE_DEADLINE+3);elapsed=time.monotonic()-t;s.join(3)
        assert OPEN_RESPONSE_DEADLINE-1<=elapsed<=OPEN_RESPONSE_DEADLINE+3,(elapsed,s.snapshot())
        assert not s._thread.is_alive() and "响应头总时限" in s.snapshot().error and s.snapshot().verified_range_bytes==PREFIX_BYTES
        assert not (s.options.destination/"fixture.bin").exists();stalls["header-deadline"].set();d=show("header-deadline");shot("07-range-header-deadline-failed");d.destroy();result("range-header-deadline",elapsed=round(elapsed,3),configured=OPEN_RESPONSE_DEADLINE,verifiedBytes=PREFIX_BYTES)
        # Real final-body completion with a controlled listener barrier before
        # final local coverage verification. Accepted cancellation must win.
        s,_=new("cancel-final",tracked=True);at_verified=threading.Event();release=threading.Event()
        def listen(snap):
            if snap.state=="running" and snap.verified_range_bytes==N:
                at_verified.set();release.wait(6)
        s.set_listener(listen);s.start();wait_for(at_verified.is_set,"all response ranges finished before final verification")
        d=show("cancel-final");wait_for(lambda:"正在复核本地字节" in labels(d),"actual final verification status")
        assert s.snapshot().progress.percent==99;shot("05-final-verification-not-complete")
        click(d,"取消任务");release.set();wait_for(lambda:s.state=="cancelled","cancel before final publication");s.join(3);d.destroy()
        assert not (s.options.destination/"fixture.bin").exists() and (s.snapshot().checkpoint_directory/"fixture.bin").read_bytes()==A;result("cancel-final",completePrivateFilePreserved=True)
        s,_=new("initial-redirect",headers=("Authorization: Bearer owned-test-header",));s.start();assert exact(s).strong_etag_verified;assert len(requests["initial-redirect"])==1 and all(r["auth"] for r in requests["redirect-target"])
        assert any(r["range"] for r in requests["redirect-target"]);result("initial-redirect",finalUrlBound=True)
        s,key=new("unknown-strong-name",name="",tracked=True);s.start();assert exact(s,name="测试.bin").strong_etag_verified
        r=next(r for r in load_history(engine) if r["id"]==key);assert not r["filePath"] and "测试.bin" not in json.dumps(r,ensure_ascii=False) and TAG not in json.dumps(r)
        result("unknown-strong-name",sha=SHA(A),historyPrivate=True)
        timings={}
        for case,enable,conn in (("perf-single",False,1),("perf-one",True,1),("perf-4",True,4),("perf-16",True,16)):
            s,_=new(case,connections=conn,enable=enable);t=time.monotonic();s.start();exact(s);timings[case]=round(time.monotonic()-t,3)
        assert len(requests["perf-single"])==len(requests["perf-one"])==1 and 1<peak["perf-4"]<=4 and 1<peak["perf-16"]<=4
        result("performance-loopback",seconds=timings,peakRanges={"4":peak["perf-4"],"16":peak["perf-16"]},sameSha=SHA(A),scope="one local fixture throttles each response separately; no public throughput claim")
        assert not errors,errors
        report={"checks":len(results),"results":results,"scope":"real Tk + generated loopback HTTP; strong ETag origin version assertion, not trusted SHA"}
        (args.screens/"verified-ranges-report.json").write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n");print(json.dumps(report,ensure_ascii=False),flush=True)
    finally:
        for event in (*stalls.values(),*commit.values()):event.set()
        for s in sessions:s.cancel();s.join(3)
        app.close_app();server.shutdown();server.server_close();sink.shutdown();sink.server_close();runtime.cleanup()


if __name__=="__main__":main()
