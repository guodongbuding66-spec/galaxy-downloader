"""Actual compact workbench and queue controls with two owned silent downloads.

No external website, account, credentials, paid service or protected media.
Only the extractor/URL admission maps the test's own loopback sources.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import os
import runpy
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import tkinter as tk
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tkinter import font as tkfont
from unittest.mock import patch

from PIL import ImageGrab

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "local-engine"), str(ROOT / "scripts")]
from native_test_runtime import isolated_runtime


def sha(data):
    return hashlib.sha256(data).hexdigest()


def run(args):
    out = args.screens.resolve()
    out.mkdir(parents=True, exist_ok=False)
    checks, observations, screens, errors, requests = {}, {}, [], [], []
    report = {"theme": args.theme, "geometry": args.geometry, "tkScale": args.tk_scale,
              "sourceSHA256": sha((ROOT / "local-engine/desktop_native_v17.py").read_bytes()),
              "checks": checks, "observations": observations, "screens": screens, "errors": errors,
              "ownedRequests": requests}
    with tempfile.TemporaryDirectory(prefix="owned-compact-workbench-", dir=out.parent) as tmp:
        runtime = Path(tmp)
        os.environ.update(isolated_runtime(runtime / "runtime"))
        os.environ["REDUCE_MOTION"] = "1"
        os.environ["GALAXY_REDUCE_MOTION"] = "1"
        from desktop_appearance import save_mode, read_mode
        if args.theme == "light":
            save_mode("light")
        assert read_mode() == args.theme
        original = tk.Tk.__init__

        def scaled(widget, *a, **kw):
            original(widget, *a, **kw)
            widget.tk.call("tk", "scaling", args.tk_scale)

        tk.Tk.__init__ = scaled
        # These are committed self-authored, silent media fixtures whose
        # original hashes are checked before any download is admitted.
        expected = {"A": "154bca31b0f6738333cb34ec75e7ebbbe096bb7eed43b0bafd8f4e4f890ff752",
                    "B": "eb1968d6e3d663698b7075e8dfd4f14fc4a2ceeae2db0aa617d792511561f315"}
        samples = {k: (ROOT / "fixtures" / f"media-queue-{k}.mp4").read_bytes() for k in ("A", "B")}
        assert {k: sha(v) for k, v in samples.items()} == expected
        ffmpeg = shutil.which("ffmpeg")
        assert ffmpeg
        def decoded(path):
            return sha(subprocess.check_output([ffmpeg, "-nostdin", "-v", "error", "-i", str(path), "-map", "0:v:0", "-pix_fmt", "yuv420p", "-f", "rawvideo", "-"], timeout=20))
        decoded_expected = {k: decoded(ROOT / "fixtures" / f"media-queue-{k}.mp4") for k in samples}
        release_a = threading.Event()
        first_request = threading.Event()

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_args):
                pass

            def do_GET(self):
                key = self.path.removeprefix("/asset/")
                if key not in samples or not self.path.startswith("/asset/"):
                    self.send_error(404)
                    return
                requests.append({"asset": key, "range": self.headers.get("Range")})
                if key == "A":
                    first_request.set()
                    assert release_a.wait(35), "self-owned first asset was not released"
                body = samples[key]
                self.send_response(200)
                self.send_header("Content-Type", "video/mp4")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        server_thread = threading.Thread(target=server.serve_forever, daemon=True)
        server_thread.start()
        origin = f"http://127.0.0.1:{server.server_port}"
        # A syntactically public literal is an opaque fixture identity only;
        # the controlled extractor never contacts it and resolves solely to
        # the owned loopback server above (as the existing native queue gate).
        source_base = "https://1.1.1.1/owned-compact/"
        allowed = {source_base + k for k in samples}
        from yt_dlp import YoutubeDL as RealYDL
        from yt_dlp.extractor.common import InfoExtractor
        from job_history import load_history

        class FixtureIE(InfoExtractor):
            _VALID_URL = r"https://1\.1\.1\.1/owned-compact/(?P<id>[AB])$"

            def _real_extract(self, url):
                assert url in allowed
                key = self._match_id(url)
                return {"id": key, "title": "Owned-compact-" + key, "duration": 1,
                        "url": origin + "/asset/" + key, "ext": "mp4", "protocol": "http",
                        "vcodec": "avc1", "acodec": "none", "filesize": len(samples[key])}

        class FixtureYDL(RealYDL):
            def __init__(self, options):
                super().__init__(options)
                self.add_info_extractor(FixtureIE())

            def extract_info(self, url, *a, **kw):
                assert url in allowed, "not an owned source identity"
                kw["ie_key"] = "Fixture"
                return super().extract_info(url, *a, **kw)

        import entrypoint
        import desktop_ui as ui
        engine = entrypoint.engine
        app = engine.EngineWindow(None)
        app.geometry(args.geometry + "+10+10")
        helper = runpy.run_path(str(ROOT / "scripts/test-native-media-cleanup-batch-ui.py"))
        Pointer, descendants, bounds, fully_visible = (helper[k] for k in ("Pointer", "descendants", "bounds", "fully_visible"))
        pointer = Pointer()
        app.report_callback_exception = lambda *exc: errors.append(str(exc[1]))
        app.tk.createcommand("bgerror", lambda msg: errors.append(str(msg)))

        def canvas_for(widget):
            p = widget.master
            while p is not None and not isinstance(p, tk.Canvas):
                p = p.master
            assert isinstance(p, tk.Canvas)
            return p

        main_canvas, rail_canvas = canvas_for(app._quick_url_entry), canvas_for(app._queue_panel)
        main_outer, rail_outer = main_canvas.master, rail_canvas.master
        body = main_outer.master
        toggle = getattr(app, "_compact_workbench_switch", None)
        label = getattr(app, "_compact_workbench_count_label", None)
        compact = lambda: toggle is not None and toggle.winfo_ismapped()
        expect_compact = args.tk_scale > 2 or int(args.geometry.split("x")[0]) < 1140

        def settle(seconds=.08):
            end = time.monotonic() + seconds
            while time.monotonic() < end:
                app.update()
                time.sleep(.008)

        def wait(pred, timeout=15):
            end = time.monotonic() + timeout
            while time.monotonic() < end:
                settle(.025)
                if pred():
                    return
            raise AssertionError(("timeout", app.bridge_status()))

        def shot(name):
            settle(.09)
            p = out / (name + ".png")
            ImageGrab.grab(xdisplay=os.environ["DISPLAY"], bbox=bounds(app)).save(p)
            screens.append(p.name)

        def show_target(widget):
            if isinstance(widget, tk.Widget):
                p = widget.master
                while p is not None and not isinstance(p, tk.Canvas):
                    p = p.master
                if isinstance(p, tk.Canvas):
                    region = p.bbox("all")
                    assert region
                    top = p.canvasy(widget.winfo_rooty() - p.winfo_rooty())
                    p.yview_moveto((top - region[1] - (p.winfo_height() - widget.winfo_height()) / 2) / (region[3] - region[1]))
                    settle(.06)
            assert fully_visible(widget, app), (str(widget), bounds(widget))
            x, y, r, b = bounds(widget)
            assert all(app.winfo_containing(px, (y+b)//2) is widget for px in (x+4, (x+r)//2, r-5))

        def click(widget):
            show_target(widget)
            widget.focus_force()
            settle(.05)
            pointer.click(widget)
            settle(.11)

        def toggle_key():
            show_target(toggle)
            toggle.focus_force()
            settle(.055)
            pointer.key("space")
            settle(.12)
            assert app.focus_get() is toggle

        def metric(name):
            state = app.bridge_status()
            row = {"mainMapped": bool(main_outer.winfo_ismapped()), "railMapped": bool(rail_outer.winfo_ismapped()),
                   "mainHeight": main_outer.winfo_height(), "railHeight": rail_outer.winfo_height(),
                   "bodyHeight": body.winfo_height(), "mainRoot": bounds(main_outer), "railRoot": bounds(rail_outer),
                   "phaseHits": [fully_visible(w, app) for w in app._workbench_phase_widgets],
                   "viewToggleMapped": bool(compact()), "count": app._queue_count_var.get(),
                   "busy": state["busy"], "waiting": state["queueLength"], "paused": state.get("queuePaused")}
            if label is not None and compact():
                row.update({"summary": str(label.cget("textvariable")),
                            "summaryValue": str(label.getvar(label.cget("textvariable"))),
                            "summaryWidth": label.winfo_width(), "summaryReqWidth": label.winfo_reqwidth(),
                            "summaryHeight": label.winfo_height(), "summaryReqHeight": label.winfo_reqheight(),
                            "toggleBounds": bounds(toggle), "toggleHeight": toggle.winfo_height(),
                            "toggleWidth": toggle.winfo_width(), "toggleText": str(toggle.cget("text"))})
            observations[name] = row
            return row

        def main_only():
            return main_outer.winfo_ismapped() and not rail_outer.winfo_ismapped() and compact()

        def rail_only():
            return rail_outer.winfo_ismapped() and not main_outer.winfo_ismapped() and compact()

        def assert_summary():
            assert label is not None and compact()
            value = str(label.getvar(label.cget("textvariable")))
            assert value == app._queue_count_var.get()
            assert fully_visible(label, app) and label.winfo_width() >= label.winfo_reqwidth() - 2
            assert label.winfo_height() >= label.winfo_reqheight() - 2
            show_target(toggle)
            f = tkfont.Font(master=app, font=toggle.cget("font"))
            assert toggle.winfo_height() >= 44 and toggle.winfo_width() >= f.measure(toggle.cget("text")) + 12
            return True

        def submit(key, preview=False):
            replies = []
            def request():
                replies.append(app.submit_bridge_job({"sourceUrl": source_base + key,
                    "displayTitle": "Owned-compact-" + key, "includeAudio": False, "browser": "none", "previewOnly": preview}))
            # Production bridge calls admission from another thread. Keep
            # Tk's own event loop pumping its real synchronous handoff.
            caller = threading.Thread(target=request)
            caller.start()
            wait(lambda: bool(replies))
            caller.join(4)
            receipt = replies[0]
            report.setdefault("admissions", []).append({"fixture": key, "previewOnly": preview, "code": receipt.code, "accepted": receipt.accepted})
            return receipt.code

        preview_calls = []
        preview_release = threading.Event()
        def preview_adapter(url, browser, *, cancel_event=None):
            assert url in allowed and browser == "none" and cancel_event is not None
            preview_calls.append(url)
            assert preview_release.wait(15), "owned preview was not released"
            return {"success": True, "data": {"title": "Owned explicit handoff", "platform": "owned-fixture",
                "formatCatalog": {"videoOptions": [{"id": "video:owned", "formatId": "owned", "label": "Owned MP4", "streamType": "video-only"}],
                                  "audioOptions": [], "defaultVideoId": "video:owned"}}}

        def actual_output(key):
            candidates = [p for p in engine.default_download_dir().rglob("*.mp4")
                          if f"Owned-compact-{key}" in p.name]
            if len(candidates) != 1:
                return None
            p = candidates[0]
            return {"bytes": p.stat().st_size, "sha256": sha(p.read_bytes()), "framesSHA256": decoded(p)}

        def completed():
            s = app.bridge_status()
            return not s["busy"] and not s["queueLength"] and s["state"] == "completed"

        def sequence():
            try:
                settle(.22)
                main_canvas.yview_moveto(0)
                if rail_outer.winfo_ismapped():
                    rail_canvas.yview_moveto(0)
                settle(.08)
                idle = metric("idle")
                shot("01-idle-first-screen")
                if expect_compact:
                    checks["compactFirstScreenOwnsWorkspace"] = (idle["mainMapped"] and not idle["railMapped"]
                        and idle["mainHeight"] >= .80 * idle["bodyHeight"] and all(idle["phaseHits"]) and idle["viewToggleMapped"])
                else:
                    checks["wideThreeColumnLayoutPreserved"] = idle["mainMapped"] and idle["railMapped"] and not compact()
                if not args.baseline:
                    if expect_compact:
                        checks["compactSummaryReachableAndExact"] = main_only() and assert_summary()
                        # Actual toggle and native keyboard Space; the same
                        # widgets/commands survive, no duplicate hidden view.
                        click(toggle)
                        rail_idle = metric("idleQueue")
                        checks["queueUsesSameFullViewportAfterClick"] = rail_only() and abs(rail_idle["railHeight"]-idle["mainHeight"]) <= 2 and assert_summary()
                        show_target(app._queue_pause_button)
                        shot("02-empty-queue-expanded")
                        # Verify real pane-scoped keyboard order: focus the
                        # toggle, Tab should not land in an unmapped pane.
                        seen = []
                        toggle.focus_force()
                        settle(.05)
                        for _ in range(75):
                            pointer.key("Tab")
                            settle(.015)
                            w = app.focus_get()
                            assert w is not None and w.winfo_ismapped(), str(w)
                            if w is toggle:
                                break
                            seen.append(str(w))
                        checks["keyboardNeverEntersHiddenWorkspace"] = bool(seen) and all(not p.startswith(str(main_outer)+".") for p in seen)
                        toggle_key()
                        checks["keyboardReturnsToWorkspace"] = main_only() and assert_summary()
                        main_canvas.yview_moveto(.35)
                        settle(.06)
                        oldview = main_canvas.yview()[0]
                        click(toggle)
                        rail_canvas.yview_moveto(.5)
                        settle(.06)
                        toggle_key()
                        checks["independentScrollPositionSurvivesSwitch"] = main_only() and abs(main_canvas.yview()[0]-oldview) < .01
                        main_canvas.yview_moveto(0)
                        settle(.07)
                    else:
                        assert main_outer.winfo_ismapped() and rail_outer.winfo_ismapped()

                checks["firstOwnedAdmission"] = submit("A") == "ACCEPTED"
                wait(first_request.is_set)
                wait(lambda: app.bridge_status()["busy"] and app._queue_count_var.get().startswith("当前 1"))
                metric("busy")
                shot("03-active-first-screen")
                checks["secondOwnedAdmissionQueues"] = submit("B") == "QUEUED"
                wait(lambda: app.bridge_status()["queueLength"] == 1 and "等待 1" in app._queue_count_var.get())
                queued = metric("queued")
                shot("04-active-with-waiting")
                if expect_compact and not args.baseline:
                    checks["busyQueueUpdatesWithoutAutomaticLayoutSwitch"] = main_only() and assert_summary() and not queued["railMapped"] and queued["mainHeight"] == idle["mainHeight"]
                    click(toggle)
                    checks["activeQueuePanelReachable"] = rail_only() and assert_summary()
                show_target(app._queue_pause_button)
                assert app._queue_pause_button.cget("text") == "完成后暂停"
                # Queue identity and actual waiting row are visible in the
                # real rail, not merely in a fabricated status payload.
                row_label = next((w for w in descendants(app._queue_panel) if isinstance(w, tk.Label)
                                  and "Owned-compact-B" in str(w.cget("text"))), None)
                checks["realWaitingRowVisible"] = row_label is not None
                if row_label is not None:
                    show_target(row_label)
                    row = row_label.master.master
                    row_cancel = next((w for w in descendants(row) if isinstance(w, tk.Button) and w.cget("text") in {"×", "移除"}), None)
                    assert row_cancel is not None
                    show_target(row_cancel)
                    observations["waitingRowControl"] = {"width": row_cancel.winfo_width(), "height": row_cancel.winfo_height(), "hit": fully_visible(row_cancel, app)}
                    row_cancel.focus_force()
                    settle(1.45)
                    # Two existing queue timer cycles pass; neither row
                    # identity nor its actual keyboard focus should disappear.
                    checks["unchangedWaitingRowKeepsWidgetAndFocus"] = bool(row_cancel.winfo_exists()) and app.focus_get() is row_cancel
                shot("05-active-queue-row")
                click(app._queue_pause_button)
                wait(lambda: app.bridge_status()["queuePaused"])
                release_a.set()
                wait(lambda: not app.bridge_status()["busy"] and app.bridge_status()["queueLength"] == 1 and app.bridge_status()["state"] == "completed")
                wait(lambda: "已暂停" in app._queue_count_var.get() and "当前 0" in app._queue_count_var.get())
                checks["actualPausePreservesWaitingNoOvertake"] = [r["asset"] for r in requests] == ["A"] and app.bridge_status()["queueLength"] == 1 and app.bridge_status()["queuePaused"]
                metric("paused")
                shot("06-paused-waiting")
                if expect_compact and not args.baseline:
                    toggle_key()
                    checks["pausedSummaryVisibleInWorkspace"] = main_only() and assert_summary() and "已暂停" in label.getvar(label.cget("textvariable"))
                    shot("07-paused-summary")
                    click(toggle)
                click(app._queue_pause_button)
                wait(completed, 25)
                wait(lambda: app._queue_count_var.get() == "当前 0 · 等待 0")
                outputs = {k: actual_output(k) for k in samples}
                report["outputs"] = outputs
                checks["actualFIFOAndCompleteDecodedFiles"] = ([r["asset"] for r in requests] == ["A","B"]
                    and all(outputs[k] and outputs[k]["framesSHA256"] == decoded_expected[k] for k in samples)
                    and all(any(x.get("state") == "completed" and "Owned-compact-"+k in str(x.get("fileName")) for x in load_history(engine)) for k in samples))
                checks["emptyQueueOriginalControlsRemain"] = (
                    app._queue_clear_button.cget("state") == "disabled"
                    and app._galaxy_queue_empty_label is not None and bool(app._galaxy_queue_empty_label.winfo_viewable())
                    and not any("Owned-compact-" in str(w.cget("text")) for w in descendants(app._queue_panel) if isinstance(w, tk.Label)))
                metric("completed")
                shot("08-completed-queue")
                if not args.baseline and expect_compact:
                    for target in (app._queue_pause_button, app._queue_clear_button, app._history_button, app._transcript_button, app._update_button):
                        show_target(target)
                        assert target.winfo_height() >= 44
                    checks["allExistingQueueActionsReachable"] = True
                    assert rail_only()
                    # Explicit browser preview is different from background
                    # queue activity: it must navigate back to the workspace.
                    with (patch.object(entrypoint, "prefer_media_first", return_value=True),
                          patch.object(entrypoint, "_original_media_parse", side_effect=preview_adapter)):
                        assert submit("A", preview=True) == "PREVIEW_ACCEPTED"
                        wait(lambda: len(preview_calls) == 1 and app._quick_parsing)
                        assert main_only()
                        token = app._quick_parse_token
                        assert app._quick_parse_cancel_button.winfo_viewable()
                        click(toggle)
                        assert rail_only() and not app._quick_parse_cancel_button.winfo_viewable()
                        toggle_key()
                        checks["switchPreservesPendingPreviewGeneration"] = bool(
                            main_only() and app._quick_parse_token is token and not token.is_set()
                            and app._quick_parsing and len(preview_calls) == 1 and app._quick_parse_cancel_button.winfo_viewable())
                        preview_release.set()
                        wait(lambda: app._quick_preview is not None and app._quick_preview.title == "Owned explicit handoff")
                    checks["explicitPreviewHandoffMakesWorkspaceVisible"] = main_only() and app._quick_preview.source_url == source_base+"A" and len(requests) == 2
                    show_target(app._quick_title_label)
                    shot("09-explicit-preview-workspace")
                if not args.baseline and args.tk_scale < 2:
                    # Real native resize in both directions: compact one pane,
                    # wide retains both; keep selected focus if in the rail.
                    app.geometry("1020x720+10+10")
                    settle(.18)
                    assert compact()
                    if main_only():
                        click(toggle)
                    app._queue_pause_button.focus_force()
                    settle(.10)
                    app.geometry("1366x900+10+10")
                    settle(.18)
                    checks["resizeWideRestoresBothPanes"] = main_outer.winfo_ismapped() and rail_outer.winfo_ismapped() and not compact()
                    shot("10-wide-restored")
                    app.geometry("1020x720+10+10")
                    settle(.18)
                    checks["resizeCompactPreservesFocusedPane"] = rail_only() and app.focus_get() is app._queue_pause_button and assert_summary()
                    shot("11-compact-resize-focus")
                    toggle_key()
                if not args.baseline and args.tk_scale > 2:
                    app.geometry("1020x720+10+10")
                    settle(.16)
                    checks["highDPIScaledResizeRemainsSingleWorkspace"] = main_only() and assert_summary()
                    app.geometry(args.geometry+"+10+10")
                    settle(.16)
                    checks["highDPIReturnRemainsSingleWorkspace"] = main_only() and assert_summary()
                    shot("10-high-dpi-resized")
            except BaseException as exc:
                report["failure"] = repr(exc)
                try:
                    shot("failure")
                except Exception:
                    pass
            finally:
                release_a.set()
                preview_release.set()
                app.after(20, app.quit)

        try:
            with (patch.object(engine, "YoutubeDL", FixtureYDL),
                  patch.object(engine, "external_ytdlp_path", return_value=None),
                  patch.object(engine, "_validated_source_url", side_effect=lambda u: u if u in allowed else (_ for _ in ()).throw(AssertionError("unowned source")))):
                app.after(150, sequence)
                app.mainloop()
        finally:
            pointer.close()
            app.cancel_event.set()
            if app.winfo_exists():
                app.destroy()
            server.shutdown()
            server.server_close()
            server_thread.join(3)
        report["result"] = "PASS" if checks and all(checks.values()) and not errors and not report.get("failure") else "FAIL"
        (out / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf8")
        print(json.dumps(checks, ensure_ascii=False), flush=True)
        assert report["result"] == "PASS", (checks, errors, report.get("failure"))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--screens", type=Path, required=True)
    parser.add_argument("--geometry", required=True)
    parser.add_argument("--tk-scale", type=float, required=True)
    parser.add_argument("--theme", choices=("light", "dark"), required=True)
    parser.add_argument("--baseline", action="store_true")
    run(parser.parse_args())
