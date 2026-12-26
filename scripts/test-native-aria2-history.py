"""Real aria2, Tk task center and three independent process lifetimes.

Uses self-generated loopback bytes only. The third process proves Clear does
not reappear after another restart. No automatic restart/replay is exercised
or permitted; history rows have no original source or retry payload.
"""
from __future__ import annotations

import argparse
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from urllib.parse import urlsplit
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "local-engine"))
BODY = hashlib.shake_256(b"Galaxy owned native history QA").digest(1024*1024)
DIGEST = hashlib.sha256(BODY).hexdigest()
SLOW_BODY = hashlib.shake_256(b"Galaxy owned partial history fixture").digest(8*1024*1024)
SLOW_DIGEST = hashlib.sha256(SLOW_BODY).hexdigest()
SLOW_PREFIX_BYTES = 2*1024*1024
QUERY_SECRET = "synthetic-query-secret-8627"
HEADER_SECRET = "synthetic-header-secret-4926"
TITLE_SECRET = "synthetic-title-secret-3649"


def child_phase(args):
    import entrypoint
    import job_history as history
    from aria2_task_provider import register_aria2_session, _provider_snapshots
    from aria2_transfer import Aria2TransferOptions, Aria2TransferSession
    from task_center import _show_task_center, _task_rows
    from workspace_policy import save_workspace_preferences
    import tkinter as tk
    from tkinter import ttk
    from PIL import ImageGrab

    engine = entrypoint.engine
    app = engine.EngineWindow(None)
    app.geometry("1366x900+10+10")
    app.update()
    output = engine.default_download_dir() / "aria2"
    sessions = []
    errors = []
    app.report_callback_exception = lambda *exc: errors.append(str(exc[1]))
    executable = shutil.which("aria2c")
    assert executable

    def wait(predicate, label, timeout=20):
        deadline = time.monotonic()+timeout
        while time.monotonic() < deadline:
            app.update()
            if predicate():
                return
            time.sleep(.02)
        raise AssertionError(label)

    def read():
        return history.load_history(engine)

    def new(path, name, *, secret=False):
        url = args.origin + "/" + path + (f"?token={QUERY_SECRET}" if secret else "")
        session = Aria2TransferSession(Path(executable), Aria2TransferOptions(
            source=url,destination=output,file_name=name,connections=1,sha256=SLOW_DIGEST if path=="slow" else DIGEST,
            headers=(f"Authorization: Bearer {HEADER_SECRET}",) if secret else (),
            max_attempts=1))
        sessions.append(session)
        key = register_aria2_session(session,title=TITLE_SECRET if secret else "")
        return session,key

    def complete(session, name):
        session.start()
        wait(lambda: session.state == "completed", "complete "+name)
        session.join(5)
        data = (output/name).read_bytes()
        assert data == BODY and hashlib.sha256(data).hexdigest() == DIGEST

    def item(key):
        values = [r for r in read() if r["id"] == key]
        assert len(values) == 1, (key,values)
        return values[0]

    def walk(w):
        yield w
        for c in w.winfo_children():
            yield from walk(c)

    def verify_native_rows(expected_ids, *, live, suffix=""):
        internal = [r for r in _task_rows(app,engine) if
                    r.get("providerName") == "aria2" or
                    (r.get("kind") == "history" and r.get("item",{}).get("providerId") == "aria2")]
        keys = [r.get("providerTaskId") if r.get("kind")=="provider" else r["item"]["id"] for r in internal]
        assert len(keys)==len(set(keys)) and set(keys)==expected_ids,(internal,expected_ids)
        assert all(r["kind"] == ("provider" if live else "history") for r in internal),internal
        if not live:
            assert all(not r["item"]["retryable"] and not r["item"]["smartRetryable"]
                       and not r["item"]["sourceUrl"] and not r["item"]["retryPayload"] for r in internal)
        _show_task_center(app,engine)
        dialog=app._task_center_window
        dialog.geometry("1366x860+20+12")
        dialog.lift()
        tree=next(w for w in walk(dialog) if isinstance(w,ttk.Treeview))
        # The actual list is refreshed by its own renderer, not a handbuilt UI.
        wait(lambda: len(tree.get_children())==len(expected_ids),"actual task rows rendered")
        if not live and expected_ids:
            tree.selection_set(tree.get_children()[0])
            tree.event_generate("<<TreeviewSelect>>")
            app.update()
            for button in (w for w in walk(dialog) if isinstance(w,tk.Button) and str(w.cget("text")) in {
                    "原参数重试","重新下载","智能重试","重试任务","继续任务"}):
                assert str(button.cget("state"))=="disabled",button.cget("text")
        app.update()
        ImageGrab.grab(xdisplay=os.environ.get("DISPLAY")).save(args.screens/(args.phase+suffix+".png"))
        dialog.destroy()
        return internal

    try:
        if args.phase == "write":
            save_workspace_preferences(engine,{"historyEnabled":True,"historyLimit":20})
            # More than the minimum allowed history limit; no network
            # is used for queued cancellation records.
            limit_ids=[]
            for i in range(23):
                s,k=new("never",f"queued-limit-{i}.bin");s.cancel();limit_ids.append(k)
            assert len(read()) == 20 and {r["id"] for r in read()} == set(limit_ids[-20:])
            assert history.clear_history(engine)==20
            assert not read() and not _provider_snapshots(), _provider_snapshots()
            # An already-terminal record hidden by clear cannot resurrect just
            # because the same session is passed to registration again.
            assert register_aria2_session(s)==k and not _provider_snapshots()

            # A genuinely new terminal after clear is eligible. A failed
            # session can still be retried intentionally under its same ID.
            retry,k_retry=new("retry","retry.bin")
            retry.start();wait(lambda:retry.state=="failed","real 404")
            assert item(k_retry)["state"]=="failed"
            history.clear_history(engine)
            assert not _provider_snapshots() and not read()
            assert retry.retry()
            wait(lambda:retry.state=="completed","manual retry")
            assert (output/"retry.bin").read_bytes()==BODY
            assert item(k_retry)["state"]=="completed"

            # Verify ordinary failed -> successful upsert without intervening
            # clear, not just a new record after a cleared failure.
            retry2,k_retry2=new("retry2","retry2.bin")
            retry2.start();wait(lambda:retry2.state=="failed","second real 404")
            assert item(k_retry2)["state"]=="failed"
            assert retry2.retry()
            wait(lambda:retry2.state=="completed","second retry")
            assert item(k_retry2)["state"]=="completed"
            assert (output/"retry2.bin").read_bytes()==BODY
            one,k_one=new("ok","owned.bin",secret=True)
            one.set_listener(lambda _s:None)
            one.set_listener(None)  # UI listener is replaceable; history is not.
            complete(one,"owned.bin")
            assert item(k_one)["fileName"]=="owned.bin"
            assert Path(item(k_one)["filePath"]).read_bytes()==BODY
            assert item(k_one)["label"]=="owned.bin"

            # Both queued and paused cancellation paths must write terminal
            # results, but neither may claim a partial output is completed.
            queued,k_queued=new("never","queued.bin");assert queued.cancel()
            assert item(k_queued)["state"]=="cancelled" and not item(k_queued)["filePath"]
            paused,k_paused=new("slow","paused.bin");paused.start()
            # Some aria2 builds keep a small file entirely in the disk cache
            # until process exit. Wait for a controlled real server prefix and
            # the child's own positive transfer progress, not live disk size.
            wait(lambda: args.slow_ready.is_file() and paused.snapshot().progress.percent>=10,
                 "controlled server prefix and real aria2 progress")
            assert args.slow_ready.read_text()==str(SLOW_PREFIX_BYTES)
            assert paused.state=="running" and not (output/"paused.bin").exists()
            assert paused.pause()
            wait(lambda:paused.state=="paused","paused")
            paused.join(5)
            checkpoint=paused.snapshot().checkpoint_directory
            assert checkpoint is not None
            partial_path=checkpoint/"paused.bin"
            control_path=checkpoint/"paused.bin.aria2"
            partial=partial_path.read_bytes()
            control=control_path.read_bytes()
            assert 65536<len(partial)<=SLOW_PREFIX_BYTES and partial==SLOW_BODY[:len(partial)]
            assert control and not (output/"paused.bin").exists()
            assert not [r for r in read() if r["id"]==k_paused]
            assert paused.cancel()
            assert item(k_paused)["state"]=="cancelled" and not item(k_paused)["filePath"]
            assert partial_path.read_bytes()==partial and control_path.read_bytes()==control
            assert not (output/"paused.bin").exists()

            # Simultaneous real children share the existing history writer and
            # must not lose one another's terminal records.
            a,k_a=new("parallel-a","parallel-a.bin");b,k_b=new("parallel-b","parallel-b.bin")
            a.start();b.start()
            wait(lambda:a.state==b.state=="completed","parallel completion")
            assert (output/"parallel-a.bin").read_bytes()==(output/"parallel-b.bin").read_bytes()==BODY
            assert item(k_a)["state"]==item(k_b)["state"]=="completed"

            save_workspace_preferences(engine,{"historyEnabled":False,"historyLimit":20})
            off,k_off=new("disabled","disabled.bin");complete(off,"disabled.bin")
            assert not [r for r in read() if r["id"]==k_off]
            save_workspace_preferences(engine,{"historyEnabled":True,"historyLimit":20})

            with patch.object(history,"_write_history",side_effect=OSError("synthetic disk failure")):
                failed_write,k_write=new("write-failure","write-failure.bin")
                complete(failed_write,"write-failure.bin")
            assert not [r for r in read() if r["id"]==k_write]
            rows=[r for r in _provider_snapshots() if r.task_id==k_write]
            assert len(rows)==1 and rows[0].state=="completed" and "未能保存" in rows[0].advice

            expected={k_retry,k_retry2,k_one,k_queued,k_paused,k_a,k_b}
            assert {r["id"] for r in read()}==expected
            raw=history._history_path(engine).read_text(encoding="utf-8")
            assert all(secret not in raw for secret in (QUERY_SECRET,HEADER_SECRET,TITLE_SECRET,"http://","https://","magnet:","Authorization"))
            assert all(not r["sourceUrl"] and not r["retryPayload"] and not r["retryable"] for r in read())
            # Live terminal rows for disabled storage and failed writes are
            # still visible this process; neither becomes durable.
            verify_native_rows(expected|{k_off,k_write},live=True)
            result=dict(ids=sorted(expected),sha256=DIGEST,bytes=len(BODY),
                        historyDisabledExcluded=True,writeFailureExcluded=True,privacy=True,limit=True,liveDeduplicated=True,
                        pausedPrefixBytes=len(partial),pausedPrefixSha=hashlib.sha256(partial).hexdigest(),
                        pausedControlBytes=len(control),serverPrefixBytes=SLOW_PREFIX_BYTES)
        elif args.phase == "read":
            expected=set(json.loads(args.expected))
            assert not _provider_snapshots(), "A fresh process must not have replayable live sessions"
            assert {r["id"] for r in read()}==expected
            assert (output/"owned.bin").read_bytes()==BODY
            verify_native_rows(expected,live=False)
            count=history.clear_history(engine)
            assert count==len(expected) and not read()
            verify_native_rows(set(),live=False,suffix="-after-clear")
            result=dict(ids=sorted(expected),cleared=count,recordsAfterClear=0,replayableLiveRows=0)
        else:
            assert not _provider_snapshots() and not read()
            assert (output/"owned.bin").read_bytes()==BODY
            verify_native_rows(set(),live=False,suffix="-after-clear")
            result=dict(historyRows=0,fileStillIntact=True,replayableLiveRows=0)
        assert not errors,errors
        print(json.dumps(result,ensure_ascii=False),flush=True)
    finally:
        for s in sessions:
            s.cancel();s.join(5)
        app.destroy()


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--screens",type=Path,required=True)
    parser.add_argument("--phase",choices=("write","read","cleared"))
    parser.add_argument("--origin")
    parser.add_argument("--expected")
    parser.add_argument("--slow-ready",type=Path)
    args=parser.parse_args()
    args.screens=args.screens.resolve()
    args.screens.mkdir(parents=True,exist_ok=True)
    if args.phase:
        child_phase(args)
        return
    assert shutil.which("aria2c"),"Real aria2c required"
    requests={}
    lock=threading.Lock()
    slow_release=threading.Event()
    slow_ready=None

    class Fixture(BaseHTTPRequestHandler):
        def log_message(self,*_):
            pass

        def do_GET(self):
            path=urlsplit(self.path).path
            with lock:
                requests[path]=requests.get(path,0)+1
                count=requests[path]
            if path in ("/retry","/retry2") and count==1:
                self.send_error(404)
                return
            self.send_response(200)
            data=SLOW_BODY if path=="/slow" else BODY
            self.send_header("Content-Length",str(len(data)))
            self.end_headers()
            try:
                limit=SLOW_PREFIX_BYTES if path=="/slow" else len(data)
                for i in range(0,limit,16384):
                    self.wfile.write(data[i:i+16384])
                if path=="/slow":
                    self.wfile.flush()
                    marker_tmp=slow_ready.with_suffix(".tmp")
                    marker_tmp.write_text(str(limit))
                    marker_tmp.replace(slow_ready)
                    # Never send the remaining bytes; only the genuine pause
                    # can end this child while the response is still partial.
                    slow_release.wait(40)
            except (BrokenPipeError,ConnectionResetError):
                pass

    with tempfile.TemporaryDirectory() as tmp, ThreadingHTTPServer(("127.0.0.1",0),Fixture) as server:
        slow_ready=Path(tmp)/"slow-prefix-sent"
        threading.Thread(target=server.serve_forever,daemon=True).start()
        from native_test_runtime import isolated_runtime
        env=os.environ.copy()
        env.update(isolated_runtime(Path(tmp)/"runtime"),
                   PYTHONDONTWRITEBYTECODE="1",HTTP_PROXY="http://127.0.0.1:9",
                   HTTPS_PROXY="http://127.0.0.1:9",ALL_PROXY="http://127.0.0.1:9",
                   NO_PROXY="127.0.0.1,localhost",http_proxy="http://127.0.0.1:9",
                   https_proxy="http://127.0.0.1:9",no_proxy="127.0.0.1,localhost")
        common=[sys.executable,str(Path(__file__).resolve()),"--screens",str(args.screens),
                "--origin",f"http://127.0.0.1:{server.server_port}","--slow-ready",str(slow_ready)]
        def run(phase,extra=()):
            completed=subprocess.run([*common,"--phase",phase,*extra],env=env,text=True,
                                     capture_output=True,timeout=90)
            assert completed.returncode==0,(phase,completed.stdout,completed.stderr)
            return json.loads(completed.stdout.strip().splitlines()[-1])
        try:
            first=run("write")
            slow_release.set()
            before=dict(requests)
            second=run("read",("--expected",json.dumps(first["ids"])))
            third=run("cleared")
            assert requests==before,"Reading/clearing terminal history attempted a download"
            assert "/never" not in requests and requests["/retry"]==requests["/retry2"]==2 and requests["/slow"]==1,requests
            report=dict(firstProcess=first,secondProcess=second,thirdProcess=third,requests=requests,
                        noAutomaticReplay=True)
            (args.screens/"history-restart-report.json").write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n")
            print(json.dumps(report,ensure_ascii=False),flush=True)
        finally:
            slow_release.set()
            server.shutdown()


if __name__ == "__main__":
    main()
