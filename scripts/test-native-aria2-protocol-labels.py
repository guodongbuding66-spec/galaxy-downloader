"""Real Linux Tk Task Center source labels and identity checks.

Only the self-generated HTTP fixture is downloaded. The generated local
torrent and magnet are registered for projection but deliberately never started;
this is not a BitTorrent peer, tracker or DHT test.
"""
from __future__ import annotations

import argparse
import hashlib
import os
from pathlib import Path
import shutil
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import tkinter.font as tkfont
from tkinter import ttk

from PIL import ImageGrab

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "local-engine"))
from aria2_task_provider import register_aria2_session
from aria2_transfer import Aria2TransferOptions, Aria2TransferSession
from transfer_center import start_torrent_transfer

BODY = bytes(range(256)) * 16384
DIGEST = hashlib.sha256(BODY).hexdigest()


def walk(widget):
    yield widget
    for child in widget.winfo_children():
        yield from walk(child)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--screens", type=Path, required=True)
    args = parser.parse_args()
    args.screens.mkdir(parents=True, exist_ok=True)
    from native_test_runtime import isolated_runtime
    runtime = tempfile.TemporaryDirectory(prefix="galaxy-native-fixture-")
    os.environ.update(isolated_runtime(Path(runtime.name)/"runtime"))
    executable = shutil.which("aria2c")
    assert executable, "Real aria2c is required"

    import entrypoint
    from task_center import _show_task_center
    from local_task_provider import local_task_rows

    requests = []

    class Fixture(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_GET(self):
            requests.append(self.path)
            self.send_response(200)
            self.send_header("Content-Length", str(len(BODY)))
            self.end_headers()
            try:
                for start in range(0, len(BODY), 32768):
                    self.wfile.write(BODY[start:start+32768])
                    time.sleep(.025)
            except (BrokenPipeError, ConnectionResetError):
                pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Fixture)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    app = entrypoint.engine.EngineWindow(None)
    app.geometry("1366x900+10+10")
    app.update()
    callback_errors = []
    app.report_callback_exception = lambda *exc: callback_errors.append(str(exc[1]))
    sessions = []

    def wait(predicate, label, seconds=20):
        deadline = time.monotonic()+seconds
        while time.monotonic() < deadline:
            app.update()
            if predicate():
                return
            time.sleep(.02)
        raise AssertionError(f"Timed out: {label}")

    def rows(widget):
        tree = next(w for w in walk(widget) if isinstance(w, ttk.Treeview))
        def values():
            return [tree.item(i, "values") for i in tree.get_children()]
        wait(lambda: len(values()) >= 4, "four protocol rows")
        return tree, values()

    def open_dialog():
        _show_task_center(app, entrypoint.engine)
        dialog = app._task_center_window
        dialog.geometry("1366x860+20+12")
        dialog.lift()
        app.update()
        return dialog

    def shot(name):
        app.update_idletasks()
        app.update()
        ImageGrab.grab(xdisplay=os.environ.get("DISPLAY")).save(args.screens / (name+".png"))

    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        # A valid self-generated minimal single-file v1 metainfo with no
        # tracker; never admit a peer transfer in this test.
        name = b"fixture.bin"
        info = (b"d6:lengthi" + str(len(BODY)).encode() + b"e4:name" +
                str(len(name)).encode() + b":" + name + b"12:piece lengthi" +
                str(len(BODY)).encode() + b"e6:pieces20:" + hashlib.sha1(BODY).digest() + b"e")
        torrent = folder / "fixture.torrent"
        torrent.write_bytes(b"d4:info"+info+b"e")
        magnet_uri = "magnet:?xt=urn:btih:" + hashlib.sha1(info).hexdigest()

        try:
            http = Aria2TransferSession(Path(executable), Aria2TransferOptions(
                f"http://127.0.0.1:{server.server_port}/file.bin", folder / "http",
                file_name="fixture-http.bin", connections=1, sha256=DIGEST, max_attempts=1))
            # URL ends in .torrent (including query), but its *source* is
            # HTTP(S). It must not be presented as a local file or leak query.
            https = Aria2TransferSession(Path(executable), Aria2TransferOptions(
                "https://example.invalid/metadata.torrent?token=synthetic-qa.torrent",
                folder / "https", connections=1, max_attempts=1))
            magnet = start_torrent_transfer(entrypoint.engine, magnet_uri)
            local = start_torrent_transfer(entrypoint.engine, str(torrent))
            sessions.extend((http, https, magnet, local))
            ids = [register_aria2_session(s) for s in sessions]
            duplicate_id = register_aria2_session(http, title="Do not create another row")
            http.start()
            dialog = open_dialog()
            wait(lambda: http.state == "running", "real HTTP running")
            tree, actual = rows(dialog)
            shot("01-protocol-live")
            assert duplicate_id == ids[0] and len(actual) == 4, (duplicate_id, ids, actual)
            expected_titles = ("fixture-http.bin", "HTTPS 下载", "Magnet 下载", "fixture.torrent")
            expected_types = ("HTTP", "HTTPS", "Magnet", "Torrent")
            expected = dict(zip(expected_titles, expected_types))
            assert {r[4]: r[2] for r in actual} == expected, actual
            assert all("synthetic-qa" not in str(r) for r in actual), actual
            font_name = ttk.Style(dialog).lookup("Galaxy.TaskCenter.Treeview", "font") or "TkDefaultFont"
            font = tkfont.Font(root=dialog, font=font_name)
            assert max(font.measure(value) for value in expected.values()) + 12 <= tree.column("quality", "width")

            wait(lambda: http.state == "completed", "real HTTP completed")
            assert (folder/"http"/"fixture-http.bin").read_bytes() == BODY
            # Destroy/reopen only the dialog, retaining the application-owned
            # task registry. No across-process persistence claim.
            dialog.destroy()
            dialog = open_dialog()
            _, actual = rows(dialog)
            assert {r[4]: r[2] for r in actual} == expected, actual
            assert [r[0] for r in actual if r[4]=="fixture-http.bin"] == ["完成"],actual
            assert register_aria2_session(http) == ids[0]
            assert {r["providerTaskId"] for r in local_task_rows() if r["providerName"] == "aria2"} == set(ids)
            assert all(s.state=="queued" and s._process is None for s in (https,magnet,local))
            assert requests == ["/file.bin"],requests
            assert not callback_errors,callback_errors
            shot("02-protocol-after-reopen")
            print("REAL Tk source labels",expected,"HTTP bytes",len(BODY),"SHA-256",DIGEST,
                  "one request, no duplicate registration, no remote or peer transfers",flush=True)
        finally:
            for s in sessions:
                s.cancel()
                s.join(5)
            app.close_app()
            server.shutdown()
            server.server_close()


if __name__ == "__main__":
    main()
