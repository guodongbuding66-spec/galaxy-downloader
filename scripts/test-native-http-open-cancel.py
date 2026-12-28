"""Real pre-header HTTP/TLS cancellation and absolute response-header deadline.

All endpoints, certificate and bytes are generated on loopback. The local
certificate is trusted only for its controlled positive TLS fixture.
"""
from __future__ import annotations

import argparse
from collections import defaultdict
import hashlib
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import json
import os
from pathlib import Path
import shutil
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import tkinter as tk
from tkinter import ttk
from unittest.mock import patch
from PIL import ImageGrab

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"local-engine"))
from aria2_transfer import Aria2TransferSession,Aria2TransferOptions
from aria2_task_provider import register_aria2_session
from http_open_gate import OPEN_RESPONSE_DEADLINE

BODY=hashlib.shake_256(b"Galaxy owned HTTP header lifecycle fixture").digest(1024*1024)


def walk(w):
    yield w
    for child in w.winfo_children():yield from walk(child)


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument("--screens",type=Path,required=True);args=parser.parse_args();args.screens.mkdir(parents=True,exist_ok=True)
    from native_test_runtime import isolated_runtime, task_center_model_values
    runtime=tempfile.TemporaryDirectory(prefix="galaxy-open-gate-fixture-");root=Path(runtime.name)
    os.environ.update(isolated_runtime(root/"runtime"))
    import entrypoint
    from task_center import _show_task_center
    from job_history import load_history
    engine=entrypoint.engine;app=engine.EngineWindow(None);app.geometry("1366x900+10+10");app.update()
    output=engine.default_download_dir()/"open-gate";output.mkdir(parents=True)
    started=defaultdict(threading.Event);release=threading.Event();requests=defaultdict(int);sessions=[];results=[];errors=[];lock=threading.Lock()
    app.report_callback_exception=lambda *exc:errors.append(str(exc[1]))

    class Fixture(BaseHTTPRequestHandler):
        protocol_version="HTTP/1.1"
        def log_message(self,*_):pass
        def do_GET(self):
            name=self.path.lstrip("/")
            with lock:requests[name]+=1;index=requests[name]
            if name=="redirect-deadline":
                time.sleep(3)
                self.send_response(302);self.send_header("Content-Length","0");self.send_header("Location","/deadline-slow");self.end_headers();return
            if name=="pause-header" and index==2:
                self.send_response(200);self.send_header("Content-Length",str(len(BODY)));self.end_headers();self.wfile.write(BODY);return
            try:
                # A byte arrives every 150ms, so the ordinary 10s socket
                # inactivity timeout never expires. No complete headers/body.
                self.connection.sendall(b"HTTP/1.1 200 OK\r\nX-Owned-Slow: ");started[name].set()
                while not release.wait(.15):self.connection.sendall(b"a")
            except (OSError,ConnectionResetError,BrokenPipeError):pass
            self.close_connection=True

    http=ThreadingHTTPServer(("127.0.0.1",0),Fixture);threading.Thread(target=http.serve_forever,daemon=True).start()
    executable=shutil.which("openssl");assert executable,"openssl required to create local test certificate"
    cert=root/"owned-fixture.pem";key=root/"owned-fixture.key"
    subprocess.run([executable,"req","-x509","-newkey","rsa:2048","-nodes","-days","1","-subj","/CN=127.0.0.1","-addext","subjectAltName=IP:127.0.0.1","-keyout",str(key),"-out",str(cert)],check=True,capture_output=True,timeout=15)
    tls=ThreadingHTTPServer(("127.0.0.1",0),Fixture);ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);ctx.load_cert_chain(cert,key);tls.socket=ctx.wrap_socket(tls.socket,server_side=True)
    threading.Thread(target=tls.serve_forever,daemon=True).start()
    def wait(pred,label,timeout=25):
        deadline=time.monotonic()+timeout
        while time.monotonic()<deadline:
            app.update()
            if pred():return
            time.sleep(.015)
        raise AssertionError(label)
    def new(case,*,secure=False,track=False):
        base=f"{'https' if secure else 'http'}://127.0.0.1:{tls.server_port if secure else http.server_port}/"
        s=Aria2TransferSession(Path("unused-native-http"),Aria2TransferOptions(base+case,output/case,"fixture.bin",max_attempts=1));sessions.append(s)
        task=register_aria2_session(s,title="Header QA "+case) if track else None
        return s,task
    def show(case):
        _show_task_center(app,engine);d=app._task_center_window;d.geometry("1366x860+20+12");d.lift();app.update();tree=next(w for w in walk(d) if isinstance(w,ttk.Treeview))
        def row():return next((x for x in tree.get_children() if "Header QA "+case in " ".join(map(str,task_center_model_values(tree,x)))),None)
        wait(lambda:row() is not None,"actual task row");tree.see(row());tree.selection_set(row());tree.event_generate("<<TreeviewSelect>>");app.update();return d
    def click(d,label):
        def button():return next((w for w in walk(d) if isinstance(w,tk.Button) and w.cget("text")==label and str(w.cget("state"))!="disabled"),None)
        wait(lambda:button() is not None,"button "+label);b=button();x=b.winfo_width()//2;y=b.winfo_height()//2
        assert app.winfo_containing(b.winfo_rootx()+x,b.winfo_rooty()+y) is b
        b.event_generate("<Enter>",x=x,y=y);b.event_generate("<ButtonPress-1>",x=x,y=y);app.update();b.event_generate("<ButtonRelease-1>",x=x,y=y);app.update()
    def shot(name):
        app.update_idletasks();app.update();ImageGrab.grab(xdisplay=os.environ.get("DISPLAY")).save(args.screens/(name+".png"))
    def stopped(s,state):
        wait(lambda:s.state==state,"stopped "+state,timeout=4);s.join(2)
        assert s._thread and not s._thread.is_alive() and not (s.options.destination/"fixture.bin").exists()

    try:
        s,tid=new("http-cancel",track=True);s.start();wait(started["http-cancel"].is_set,"server partial header");d=show("http-cancel");t=time.monotonic();click(d,"取消任务");stopped(s,"cancelled");elapsed=time.monotonic()-t
        assert requests["http-cancel"]==1;assert next(r for r in load_history(engine) if r["id"]==tid)["state"]=="cancelled";shot("01-http-pre-header-cancelled");d.destroy();results.append({"case":"http-pre-header-cancel","seconds":round(elapsed,3),"workerExited":True})
        s,_=new("pause-header");s.start();wait(started["pause-header"].is_set,"pause header started");t=time.monotonic();assert s.pause();stopped(s,"paused");elapsed=time.monotonic()-t;assert s.resume();wait(lambda:s.state=="completed","fresh complete response");s.join(2);assert (s.options.destination/"fixture.bin").read_bytes()==BODY and requests["pause-header"]==2;results.append({"case":"http-pre-header-pause-resume","seconds":round(elapsed,3),"sha":hashlib.sha256(BODY).hexdigest()})
        # Socket opening hooks must not accidentally disable TLS certificate
        # verification. Generated leaf is not in the normal trusted store.
        with patch.dict(os.environ,{},clear=False):
            os.environ.pop("SSL_CERT_FILE",None);os.environ.pop("SSL_CERT_DIR",None)
            s,_=new("tls-untrusted",secure=True);s.start();stopped(s,"failed");assert not requests["tls-untrusted"]
        results.append({"case":"tls-untrusted-cert-rejected","serverRequests":0})
        with patch.dict(os.environ,{"SSL_CERT_FILE":str(cert)}):
            s,_=new("tls-cancel",secure=True,track=True);s.start();wait(started["tls-cancel"].is_set,"verified TLS partial header");d=show("tls-cancel");t=time.monotonic();click(d,"取消任务");stopped(s,"cancelled");elapsed=time.monotonic()-t;shot("02-tls-pre-header-cancelled");d.destroy();results.append({"case":"tls-pre-header-cancel","seconds":round(elapsed,3),"workerExited":True,"trustedOwnedCertificate":True})
        s,tid=new("redirect-deadline",track=True);t=time.monotonic();s.start();wait(started["deadline-slow"].is_set,"redirected continuous header bytes");wait(lambda:s.state=="failed","absolute opening deadline",timeout=OPEN_RESPONSE_DEADLINE+3);elapsed=time.monotonic()-t;s.join(2)
        assert OPEN_RESPONSE_DEADLINE-.5<=elapsed<=OPEN_RESPONSE_DEADLINE+3,(elapsed,OPEN_RESPONSE_DEADLINE,s.snapshot())
        assert "响应头总时限" in s.snapshot().error and not s._thread.is_alive() and not (s.options.destination/"fixture.bin").exists()
        assert requests["redirect-deadline"]==requests["deadline-slow"]==1;assert next(r for r in load_history(engine) if r["id"]==tid)["state"]=="failed";d=show("redirect-deadline");shot("03-opening-deadline-failed");d.destroy();results.append({"case":"redirect-and-dripping-header-total-deadline","seconds":round(elapsed,3),"configured":OPEN_RESPONSE_DEADLINE,"workerExited":True})
        assert not errors,errors
        report={"checks":len(results),"results":results,"scope":"real Tk, loopback HTTP/TLS; local generated cert, normal verification; total opening header deadline while socket available, not OS DNS bound"}
        (args.screens/"http-open-cancel-report.json").write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n");print(json.dumps(report,ensure_ascii=False),flush=True)
    finally:
        release.set()
        for s in sessions:s.cancel();s.join(3)
        app.close_app();http.shutdown();http.server_close();tls.shutdown();tls.server_close();runtime.cleanup()


if __name__=="__main__":main()
