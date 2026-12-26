"""Real Tk and loopback HTTP: dormant recovery must never resolve source DNS.

Four authored fixture names have deterministic local DNS latency. No source
server is contacted; the final, explicitly admitted worker is intercepted at
the execution boundary to inspect the real installed Job without downloading.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import runpy
import socket
import sys
import tempfile
import threading
import time
import tkinter as tk
from tkinter import ttk
import urllib.request
from unittest.mock import patch
from PIL import ImageGrab
from native_test_runtime import isolated_runtime

SOURCE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SOURCE / "local-engine"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--screens", type=Path, required=True)
    args = parser.parse_args()
    output = args.screens.resolve()
    output.mkdir(parents=True, exist_ok=False)

    with tempfile.TemporaryDirectory(prefix="galaxy-dormant-recovery-") as tmp:
        os.environ.update(isolated_runtime(Path(tmp) / "runtime"))
        from desktop_appearance import save_mode
        save_mode("light")
        import entrypoint
        from desktop_hooks import show_desktop_presenter

        engine = entrypoint.engine
        app = engine.EngineWindow(None)
        app.geometry("1366x900+10+10")
        app.update()
        errors = []
        app.report_callback_exception = lambda *exc: errors.append(str(exc[1]))
        app.tk.createcommand("bgerror", lambda message: errors.append(str(message)))
        store = app._resume_store
        hosts = [f"owned-resume-{i}.fixture.invalid" for i in range(4)]
        ids = {f"OWN{i}" for i in range(4)}
        resolver = socket.getaddrinfo
        requests = []
        control = {"delay": 0.0, "answers": "public"}
        timings, payloads, dialogs, worker_calls = {}, {}, [], []
        worker_started = threading.Event()
        native = runpy.run_path(str(SOURCE / "scripts/test-native-media-cleanup-batch-ui.py"))
        pointer = native["Pointer"]()

        def controlled(host, *args, **kwargs):
            if host in hosts:
                requests.append({"host": host, "answers": control["answers"]})
                time.sleep(control["delay"])
                if control["answers"] == "offline":
                    raise socket.gaierror(socket.EAI_AGAIN, "owned offline fixture")
                if control["answers"] == "mixed":
                    addresses = ("1.1.1.1", "127.0.0.1")
                else:
                    addresses = ("1.1.1.1",) if control["answers"] == "public" else ("127.0.0.1",)
                return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (address, 0)) for address in addresses]
            if host in (None, "localhost", "127.0.0.1", "::1"):
                return resolver(host, *args, **kwargs)
            raise socket.gaierror(socket.EAI_NONAME, "non-fixture DNS blocked by test")

        def controlled_worker():
            # Real start_job() has admitted this exact Job. No network worker
            # is allowed to reach yt-dlp or the synthetic public DNS answer.
            worker_calls.append(engine.job_to_payload(app.job))
            worker_started.set()

        def timed(name, fn):
            n = len(requests)
            start = time.monotonic()
            value = fn()
            calls = requests[n:]
            timings[name] = {
                "seconds": round(time.monotonic() - start, 4),
                "fixtureDnsCalls": len(calls),
                "hosts": [call["host"] for call in calls],
            }
            return value

        def settle(seconds=.05):
            end = time.monotonic() + seconds
            while time.monotonic() < end:
                app.update()
                time.sleep(.005)

        def status_http():
            url = "http://127.0.0.1:" + os.environ["GALAXY_LOCAL_BRIDGE_PORT"] + "/status"
            with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(url, timeout=15) as response:
                assert response.status == 200
                return json.load(response)

        def http_results(count=1):
            values = []
            def worker():
                try:
                    values.append(status_http())
                except Exception as exc:
                    values.append(exc)
            threads = [threading.Thread(target=worker) for _ in range(count)]
            for thread in threads:
                thread.start()
            end = time.monotonic() + 18
            while any(thread.is_alive() for thread in threads) and time.monotonic() < end:
                app.update()
                time.sleep(.005)
            for thread in threads:
                thread.join(.1)
            assert len(values) == count and not any(isinstance(value, Exception) for value in values), values
            return values

        def get_ids(rows):
            return {row["id"] for row in rows}

        def shot(widget, name):
            box = native["bounds"](widget)
            ImageGrab.grab(xdisplay=os.environ["DISPLAY"], bbox=box).save(output / (name + ".png"))

        def raw_children(path):
            for child in app.tk.splitlist(app.tk.call("winfo", "children", path)):
                yield str(child)
                yield from raw_children(child)

        def actual_warning():
            """Find the real Tcl modal and physically dismiss its OK button."""
            deadline = time.monotonic() + 6
            def poll():
                for path in raw_children("."):
                    if "__tk__messagebox" not in path:
                        continue
                    if str(app.tk.call("winfo", "class", path)) not in ("Button", "TButton"):
                        continue
                    if str(app.tk.call(path, "cget", "-text")).casefold() != "ok":
                        continue
                    if not int(app.tk.call("winfo", "ismapped", path)):
                        continue
                    modal = str(app.tk.call("winfo", "toplevel", path))
                    labels = [
                        str(app.tk.call(child, "cget", "-text"))
                        for child in raw_children(modal)
                        if str(app.tk.call("winfo", "class", child)) in ("Label", "TLabel")
                    ]
                    x, y, w, h = [int(app.tk.call("winfo", field, modal))
                                  for field in ("rootx", "rooty", "width", "height")]
                    ImageGrab.grab(bbox=(x, y, x+w, y+h)).save(output / "private-dns-warning.png")
                    px = int(app.tk.call("winfo", "rootx", path)) + int(app.tk.call("winfo", "width", path))//2
                    py = int(app.tk.call("winfo", "rooty", path)) + int(app.tk.call("winfo", "height", path))//2
                    assert str(app.tk.call("winfo", "containing", px, py)) == path
                    dialogs.append(labels)
                    pointer.xtst.XTestFakeMotionEvent(pointer.d, -1, px, py, 0)
                    pointer.xtst.XTestFakeButtonEvent(pointer.d, 1, 1, 0)
                    pointer.xtst.XTestFakeButtonEvent(pointer.d, 1, 0, 0)
                    pointer.x11.XSync(pointer.d, 0)
                    return
                if time.monotonic() < deadline:
                    app.after(25, poll)
            app.after(25, poll)

        try:
            with patch("url_policy.socket.getaddrinfo", side_effect=controlled), patch.object(app, "_run_owned_job", controlled_worker):
                for index, host in enumerate(hosts):
                    raw = {
                        "sourceUrl": f"https://{host}/asset?token=owned-{index}",
                        "videoQuality": "720p", "videoFormatId": "137",
                        "audioFormatId": "140", "collectionMode": "selected",
                        "selectedItems": [2, 4], "includeNfo": True,
                        "networkRetryProfile": "resilient", "rateLimitMbps": 5,
                        "concurrentFragments": 2, "subtitleLanguages": ["zh-Hans"],
                        "batchId": "a"*32, "batchIndex": index+1, "batchSize": 4,
                    }
                    ident = f"OWN{index}"
                    payloads[ident] = engine.job_to_payload(engine.job_from_payload(raw))
                    assert store.upsert({
                        "id": ident, "state": "paused", "payload": payloads[ident],
                        "resumeMode": "continue", "progress": 20+index, "label": ident,
                    })

                control.update(delay=.25, answers="offline")
                original = store.path.read_bytes()
                for index in range(3):
                    status = timed(f"status{index+1}", http_results)[0]
                    assert get_ids(status["resumeJobs"]) == ids
                    assert all(row["resumeMode"] == "restart" for row in status["resumeJobs"])
                    assert not any(word in json.dumps(status["resumeJobs"]) for word in ("owned-0", "sourceUrl", "payload"))
                assert get_ids(timed("localRecords", app.get_resume_jobs)) == ids
                assert store.path.read_bytes() == original

                # Progress capture and restart recovery are also purely local.
                def save_progress():
                    record = store.get("OWN0")
                    record.update(state="running", progress=37)
                    return store.upsert(record)
                assert timed("persistProgress", save_progress)["progress"] == 37
                recovered = timed("recoverAfterRestart", store.recover_after_restart)
                assert next(row for row in recovered if row["id"] == "OWN0")["state"] == "interrupted"
                assert {row["id"]: row["payload"] for row in recovered} == payloads
                original = store.path.read_bytes()

                def show():
                    show_desktop_presenter(app, "history")
                    app.update()
                timed("taskCenterOpen", show)
                dialog = app._task_center_window
                tree = next(widget for widget in native["descendants"](dialog) if isinstance(widget, ttk.Treeview))
                assert len(tree.get_children()) == 4
                shot(dialog, "task-center")
                selected = next(i for i in tree.get_children() if tree.item(i, "values")[4] == "OWN0")
                tree.selection_set(selected)
                tree.focus(selected)
                tree.event_generate("<<TreeviewSelect>>")
                settle()
                restart = native["button"](dialog, "重新开始")
                assert restart.cget("state") != "disabled"
                control["answers"] = "private"
                def click_refused():
                    restart.focus_force()
                    settle(.02)
                    actual_warning()
                    pointer.click(restart)
                    settle(.06)
                timed("explicitUiPrivateRefused", click_refused)
                assert len(dialogs) == 1
                assert any("恢复记录会保留" in text and "网络" in text for text in dialogs[0])
                assert not worker_calls and not app.running and store.path.read_bytes() == original
                shot(dialog, "after-private-rejection")
                dialog.destroy()
                app.update()

                control["answers"] = "mixed"
                assert timed("explicitMixedRefused", lambda: app.resume_job("OWN1")) is False
                control["answers"] = "offline"
                assert timed("explicitOfflineRefused", lambda: app.resume_job("OWN2")) is False
                assert not worker_calls and store.path.read_bytes() == original

                # More expensive resolver, multiple real HTTP clients. A
                # local status read must not compound the resolver delay.
                control["delay"] = .8
                assert all(get_ids(reply["resumeJobs"]) == ids
                           for reply in timed("concurrentStatus", lambda: http_results(3)))
                assert timed("discardUnrelated", lambda: app.discard_resume_job("OWN3"))
                remaining = timed("postDiscardStatus", http_results)[0]
                remaining_ids = get_ids(remaining["resumeJobs"])
                assert remaining_ids == ids - {"OWN3"}
                assert not any(word in json.dumps(remaining["resumeJobs"]) for word in ("sourceUrl", "payload", "owned-2"))

                # Historical wrapper settings are retained without network
                # admission. A profile removed since capture is not silently
                # substituted or executed; full parser rejects explicit resume.
                obsolete = dict(payloads["OWN1"], downloadProfileId="deleted-owned-profile")
                assert timed("saveObsolete", lambda: store.upsert({
                    "id": "OBSOLETE", "state": "paused", "payload": obsolete,
                }))
                assert store.get("OBSOLETE")["payload"] == obsolete
                control.update(answers="public", delay=.25)
                before_obsolete = store.path.read_bytes()
                assert timed("explicitObsoleteRefused", lambda: app.resume_job("OBSOLETE")) is False
                assert not worker_calls and store.path.read_bytes() == before_obsolete
                assert timed("discardObsolete", lambda: app.discard_resume_job("OBSOLETE"))

                # Real explicit resume succeeds through full installed
                # URL/Job validation when DNS is restored, with only the
                # actual download worker replaced by a no-I/O observer.
                assert timed("explicitPublicAdmitted", lambda: app.resume_job("OWN0")) is True
                assert worker_started.wait(2) and len(worker_calls) == 1
                assert worker_calls[0] == payloads["OWN0"], ("wrapper payload changed", worker_calls[0])
                assert store.get("OWN0")["id"] == "OWN0"
                assert store.get("OWN0")["payload"] == payloads["OWN0"]
                assert app._active_resume_job_id == "OWN0"
                app.running = False
                app._galaxy_worker_in_flight = False

                passive = {key: value for key, value in timings.items() if not key.startswith("explicit")}
                active = {key: value for key, value in timings.items() if key.startswith("explicit")}
                # DNS call counts are deterministic, not tied to CI speed.
                assert all(value["fixtureDnsCalls"] == 0 for value in passive.values()), passive
                expected = {
                    "explicitUiPrivateRefused": hosts[0], "explicitMixedRefused": hosts[1],
                    "explicitOfflineRefused": hosts[2], "explicitObsoleteRefused": hosts[1],
                    "explicitPublicAdmitted": hosts[0],
                }
                assert set(active) == set(expected)
                for key, host in expected.items():
                    assert active[key]["hosts"] == [host], (key, active[key])
                assert not errors, errors
        finally:
            report = {
                "fixtureDomains": len(hosts), "delaySeconds": [.25, .8], "timings": timings,
                "dialogMessages": dialogs, "controlledWorkerAdmissions": len(worker_calls),
                "wrapperPayloadMatched": bool(worker_calls and worker_calls[0] == payloads["OWN0"]),
                "actualSourceDownloads": 0, "errors": errors,
            }
            (output / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
            print(json.dumps(report, ensure_ascii=False), flush=True)
            pointer.close()
            app.bridge.stop()
            app.destroy()


if __name__ == "__main__":
    main()
