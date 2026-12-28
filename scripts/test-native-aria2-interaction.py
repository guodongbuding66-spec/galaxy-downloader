"""Linux source Tk + real aria2 integration with self-generated loopback data.

Run with a dedicated display/home. No media providers, external URLs, or
installer/signing/release actions. Provider admission uses its normal task
registration; pause/resume/cancel/retry use the visible Task Center buttons.
"""
from __future__ import annotations

import argparse
import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import tkinter as tk
from tkinter import ttk
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from PIL import ImageGrab

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "local-engine"))
from aria2_transfer import Aria2TransferOptions, Aria2TransferSession  # noqa: E402
from aria2_task_provider import register_aria2_session  # noqa: E402

BODY = bytes(range(256)) * 16384
DIGEST = hashlib.sha256(BODY).hexdigest()


def walk(widget):
    yield widget
    for child in widget.winfo_children():
        yield from walk(child)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--screens", type=Path, required=True)
    parser.add_argument("--only-directory-recovery", action="store_true")
    args = parser.parse_args()
    args.screens.mkdir(parents=True, exist_ok=True)
    from native_test_runtime import isolated_runtime, task_center_model_values
    runtime = tempfile.TemporaryDirectory(prefix="galaxy-native-fixture-")
    os.environ.update(isolated_runtime(Path(runtime.name)/"runtime"))
    executable = shutil.which("aria2c")
    assert executable, "Real aria2c is required"
    # All application/request data are isolated; any incidental unapproved
    # external request is denied by the test environment.
    import entrypoint
    from task_center import _show_task_center

    restore = threading.Event()
    notified = threading.Event()
    return_listener = threading.Event()
    requests: list[tuple[str, int]] = []
    requests_lock = threading.Lock()

    class Fixture(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_GET(self):
            if self.path == "/retry" and not restore.is_set():
                with requests_lock:
                    requests.append((self.path, -1))
                self.send_error(404)
                return
            start = 0
            range_header = self.headers.get("Range", "")
            if range_header:
                assert range_header.startswith("bytes=")
                start = int(range_header.split("=")[1].split("-")[0])
            with requests_lock:
                requests.append((self.path, start))
            if start >= len(BODY):
                self.send_response(416)
                self.send_header("Content-Range", f"bytes */{len(BODY)}")
                self.end_headers()
                return
            self.send_response(206 if range_header else 200)
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Length", str(len(BODY)-start))
            if range_header:
                self.send_header("Content-Range", f"bytes {start}-{len(BODY)-1}/{len(BODY)}")
            self.end_headers()
            try:
                for i in range(start, len(BODY), 32768):
                    self.wfile.write(BODY[i:i+32768])
                    if self.path != "/retry":
                        time.sleep(.035)
            except (BrokenPipeError, ConnectionResetError):
                pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Fixture)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    sessions = []
    release_spawn = threading.Event()
    ready_to_spawn = threading.Event()
    launches = []
    delayed_pause_entered = threading.Event()
    delayed_pause_release = threading.Event()
    completion_entered = threading.Event()
    completion_release = threading.Event()
    result = []
    app = entrypoint.engine.EngineWindow(None)
    app.geometry("1366x900+10+10")
    app.update()
    app.report_callback_exception = lambda *exc: result.append(("Tcl callback error", str(exc[1])))

    def wait(predicate, label, seconds=20):
        deadline = time.monotonic()+seconds
        while time.monotonic() < deadline:
            app.update()
            if predicate():
                return
            time.sleep(.02)
        raise AssertionError(f"Timed out: {label}")

    def shot(name):
        app.update_idletasks()
        app.update()
        ImageGrab.grab(xdisplay=os.environ.get("DISPLAY")).save(args.screens / (name+".png"))

    def find_button(dialog, title):
        return next((w for w in walk(dialog) if isinstance(w, tk.Button) and str(w.cget("text")) == title), None)

    def click(dialog, title):
        def ready():
            w = find_button(dialog, title)
            return w is not None and w.winfo_ismapped() and str(w.cget("state")) != "disabled"
        wait(ready, title)
        widget = find_button(dialog, title)
        x, y = max(1,widget.winfo_width()//2), max(1,widget.winfo_height()//2)
        assert widget.winfo_width() > 12 and widget.winfo_height() > 10, title
        assert app.winfo_containing(widget.winfo_rootx()+x, widget.winfo_rooty()+y) == widget, f"Unreachable: {title}"
        widget.event_generate("<Enter>", x=x,y=y)
        widget.event_generate("<ButtonPress-1>",x=x,y=y)
        app.update()
        widget.event_generate("<ButtonRelease-1>",x=x,y=y)
        app.update()

    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        def new(name, listener=None, factory=None, *, target=folder, attempts=1):
            session = Aria2TransferSession(Path(executable), Aria2TransferOptions(
                f"http://127.0.0.1:{server.server_port}/{name}", target,
                file_name=name+".bin", connections=1, sha256=DIGEST, max_attempts=attempts),
                on_update=listener,popen_factory=factory)
            task_id = register_aria2_session(session,title="QA "+name)
            sessions.append(session)
            return session,task_id

        def visible_status(dialog,name,label):
            tree = next(w for w in walk(dialog) if isinstance(w,ttk.Treeview))
            wait(lambda: any((values:=tree.item(item,"values"))[0]==label
                       and "QA "+name in " ".join(task_center_model_values(tree,item)) for item in tree.get_children()),
                 "rendered state "+name+" "+label)

        def selected(dialog, name):
            tree = next(w for w in walk(dialog) if isinstance(w,ttk.Treeview))
            def row():
                return next((item for item in tree.get_children() if "QA "+name in " ".join(task_center_model_values(tree,item))),None)
            wait(lambda: bool(row()), "visible row "+name)
            item = row()
            tree.see(item)
            tree.selection_set(item)
            tree.event_generate("<<TreeviewSelect>>")
            app.update()

        try:
            # Pause a live transfer, then move its output directory out of
            # the way. A conflicting ordinary file must not be overwritten.
            _show_task_center(app,entrypoint.engine)
            directory_dialog = app._task_center_window
            directory_dialog.geometry("1366x860+20+12")
            directory_dialog.lift()
            dest = folder / "output"
            moved = folder / "saved-output"
            blocked, _ = new("directory-recovery", target=dest, attempts=3)
            blocked.start()
            selected(directory_dialog,"directory-recovery")
            wait(lambda: blocked.snapshot().progress.percent >= 10,"real data before directory move")
            click(directory_dialog,"暂停任务")
            wait(lambda: blocked.state == "paused","pause before directory move")
            visible_status(directory_dialog,"directory-recovery","暂停")
            shot("12-directory-paused")
            dest.rename(moved)
            marker = b"Existing user-owned file; do not overwrite."
            dest.write_bytes(marker)
            before = sum(path == "/directory-recovery" for path, _ in requests)
            click(directory_dialog,"继续任务")
            wait(lambda: not blocked._thread.is_alive(),"output preflight must settle")
            assert dest.read_bytes() == marker
            assert sum(path == "/directory-recovery" for path, _ in requests) == before
            if blocked.state != "failed":
                visible_status(directory_dialog,"directory-recovery","进行中")
                shot("13-directory-incorrect-state")
            assert blocked.state == "failed",blocked.snapshot()
            visible_status(directory_dialog,"directory-recovery","失败")
            assert blocked.snapshot().attempt == 1,blocked.snapshot()
            assert "下载目录" in blocked.snapshot().error,blocked.snapshot()
            shot("13-directory-unavailable")
            dest.unlink()
            click(directory_dialog,"重试任务")
            wait(lambda: blocked.state == "failed","missing directory")
            assert not dest.exists(), "worker must not recreate the output path"
            dest.mkdir()
            assert moved.stat().st_ino and dest.stat().st_ino, "Linux fixture requires directory identity"
            click(directory_dialog,"重试任务")
            wait(lambda: blocked.state == "failed","replaced directory")
            assert "目录已更换" in blocked.snapshot().error,blocked.snapshot()
            assert not list(dest.iterdir())
            assert sum(path == "/directory-recovery" for path, _ in requests) == before
            visible_status(directory_dialog,"directory-recovery","失败")
            shot("13b-directory-replaced")
            dest.rmdir()
            moved.rename(dest)
            click(directory_dialog,"重试任务")
            wait(lambda: blocked.state == "completed","retry after restoring directory")
            assert (dest/"directory-recovery.bin").read_bytes() == BODY
            offsets = [offset for path,offset in requests if path == "/directory-recovery"]
            assert any(offset > 0 for offset in offsets),offsets
            visible_status(directory_dialog,"directory-recovery","完成")
            shot("14-directory-restored")
            print("REAL Tk directory recovery: preserved foreign file; absent folder not recreated; replacement untouched; zero requests while unavailable;",
                  "resumed offsets",offsets,"bytes",len(BODY),"sha256",DIGEST,flush=True)
            if args.only_directory_recovery:
                assert not result,result
                return
            directory_dialog.destroy()
            shot("01-main")
            active, _ = new("resume")
            cancelled, _ = new("cancel")
            active.start()
            cancelled.start()
            _show_task_center(app,entrypoint.engine)
            dialog = app._task_center_window
            dialog.geometry("1366x860+20+12")
            dialog.lift()
            selected(dialog,"resume")
            shot("02-active-two-tasks")
            wait(lambda: active.snapshot().progress.percent >= 10,"real bytes before pause")
            click(dialog,"暂停任务")
            wait(lambda: active.state=="paused","paused real process")
            visible_status(dialog,"resume","暂停")
            shot("03-paused")
            assert active.snapshot().progress.percent < 100
            click(dialog,"继续任务")
            wait(lambda: active.state=="completed","resumed")
            assert (folder/"resume.bin").read_bytes()==BODY
            assert (active.snapshot().attempt,active.snapshot().manual_resumes)==(1,1),active.snapshot()
            assert any(path=="/resume" and offset>0 for path,offset in requests),requests
            visible_status(dialog,"resume","完成")
            shot("04-resumed-complete")
            # Start another independently registered transfer so cancellation is
            # tested while it is actually running (not a completed neighbour).
            if cancelled.state=="completed":
                cancelled,_=new("cancel-late")
                cancelled.start()
                cancel_name="cancel-late"
            else:
                cancel_name="cancel"
            selected(dialog,cancel_name)
            wait(lambda: cancelled.state=="running","running to cancel")
            click(dialog,"取消任务")
            wait(lambda: cancelled.state=="cancelled","cancelled")
            visible_status(dialog,cancel_name,"取消")
            shot("05-cancelled")

            def listener(snapshot):
                if snapshot.state=="failed" and not notified.is_set():
                    notified.set()
                    return_listener.wait(15)

            failed,_=new("retry",listener)
            failed.start()
            wait(lambda: notified.is_set(),"real HTTP 404")
            selected(dialog,"retry")
            visible_status(dialog,"retry","失败")
            shot("06-failed-retry-enabled")
            restore.set()
            click(dialog,"重试任务")
            return_listener.set()
            wait(lambda: failed.state=="completed","retry actually starts")
            assert (folder/"retry.bin").read_bytes()==BODY
            assert (failed.snapshot().attempt,failed.snapshot().manual_resumes)==(1,0),failed.snapshot()
            assert sum(path=="/retry" for path,_ in requests)==2,requests
            visible_status(dialog,"retry","完成")
            shot("07-retry-complete")
            def hold_running(snapshot):
                if snapshot.state=="running":
                    ready_to_spawn.set()
                    release_spawn.wait(15)

            def actual_spawn(*args,**kwargs):
                launches.append(True)
                return subprocess.Popen(*args,**kwargs)

            early,_=new("cancel-before-spawn",hold_running,actual_spawn)
            early.start()
            wait(ready_to_spawn.is_set,"pre-spawn running notification")
            selected(dialog,"cancel-before-spawn")
            click(dialog,"取消任务")
            release_spawn.set()
            wait(lambda: early.state=="cancelled","cancel before Popen")
            assert not launches, "Cancellation must not spawn a download afterwards"
            assert not any(path=="/cancel-before-spawn" for path,_ in requests)
            visible_status(dialog,"cancel-before-spawn","取消")
            shot("08-cancel-before-spawn")

            # Real delayed pause callback on an old process, followed by a
            # new UI resume. Its tail must never terminate that new child.
            def hold_pause(snapshot):
                if snapshot.state=="pausing" and threading.current_thread().name=="DelayedPause":
                    delayed_pause_entered.set()
                    delayed_pause_release.wait(20)

            owner,_=new("ownership",hold_pause,actual_spawn)
            launches.clear()
            entrants=[threading.Thread(target=owner.start) for _ in range(2)]
            for entrant in entrants: entrant.start()
            for entrant in entrants: entrant.join(3)
            wait(lambda: owner.snapshot().progress.percent>=10,"owned real process")
            assert len(launches)==1, "Duplicate start spawned multiple processes"
            original_process=owner._process
            old_pause=threading.Thread(target=owner.pause,name="DelayedPause",daemon=True)
            old_pause.start()
            wait(delayed_pause_entered.is_set,"old pause callback blocked")
            wait(lambda: owner.state=="paused","old process exited paused")
            old_snapshot=owner.snapshot()
            selected(dialog,"ownership")
            click(dialog,"继续任务")
            wait(lambda: owner._process is not None and owner._process is not original_process,"replacement child")
            delayed_pause_release.set()
            old_pause.join(3)
            wait(lambda: owner.state=="completed","new worker survives old pause tail")
            assert (folder/"ownership.bin").read_bytes()==BODY
            assert (owner.snapshot().attempt,owner.snapshot().manual_resumes)==(1,1),owner.snapshot()
            assert len(launches)==2 and any(path=="/ownership" and offset>0 for path,offset in requests)
            visible_status(dialog,"ownership","完成")
            shot("09-old-pause-new-owner")

            # Deterministically yield before publishing a real successful
            # child exit; a cancellation that wins admission must own state.
            final,_=new("cancel-at-commit")
            original_set_state=final._set_state
            def hold_final(state, **kwargs):
                if state=="completed":
                    completion_entered.set()
                    completion_release.wait(20)
                return original_set_state(state, **kwargs)
            final._set_state=hold_final
            final.start()
            wait(completion_entered.is_set,"actual process exit before completion publication")
            selected(dialog,"cancel-at-commit")
            click(dialog,"取消任务")
            completion_release.set()
            wait(lambda: final.state=="cancelled","cancel owned terminal state")
            visible_status(dialog,"cancel-at-commit","取消")
            assert not (folder/"cancel-at-commit.bin").exists(), "Cancelled before commit must not publish"
            assert (final.snapshot().checkpoint_directory/"cancel-at-commit.bin").read_bytes()==BODY
            shot("10-cancel-wins-completion")

            # Feed a genuinely earlier paused notification to the Torrent tab
            # after binding the completed local test session. This is a UI
            # notification replay, not a network torrent-download test.
            from desktop_transfers_legacy import _show_transfer_center
            dialog.destroy()
            app._galaxy_aria2_torrent_session=owner
            _show_transfer_center(app, entrypoint.engine)
            transfers=app._transfer_center_window
            transfers._galaxy_aria2_render(old_snapshot)
            app.update()
            resume_control=find_button(transfers,"继续")
            assert resume_control is not None and str(resume_control.cget("state"))=="disabled", "stale renderer restored pause controls"
            # Confirm the actual visible label doesn't silently clamp the
            # number; the manual resume is shown as its own count.
            label_text=[]
            for label in (w for w in walk(transfers) if isinstance(w,tk.Label)):
                variable=str(label.cget("textvariable"))
                label_text.append(str(label.getvar(variable) if variable else label.cget("text")))
            assert any("尝试 1/1" in t and "手动续传 1 次" in t for t in label_text),label_text
            shot("11-old-notification-current-session")
            assert not result,result
            print("REAL Tk + aria2", "pause/resume/cancel/retry", "sha256",DIGEST,"requests",requests,flush=True)
        finally:
            return_listener.set()
            release_spawn.set()
            delayed_pause_release.set()
            completion_release.set()
            for session in sessions:
                session.cancel()
                session.join(3)
            app.close_app()
            server.shutdown()
            server.server_close()


if __name__ == "__main__":
    main()
