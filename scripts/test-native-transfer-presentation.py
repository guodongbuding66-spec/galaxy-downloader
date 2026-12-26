"""Actual native Tk transfer presentation, with self-authored loopback media.

The baseline option measures the old idle state only. The regular run exercises
real yt-dlp downloads and pause, restart, cancellation and failure in the native
window. No synthetic status is used for those assertions.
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
import tkinter as tk
from tkinter import ttk
from unittest.mock import patch

from PIL import ImageGrab

DEFAULT_SOURCE = Path(__file__).resolve().parents[1]


def descendants(widget):
    yield widget
    for child in widget.winfo_children():
        if not isinstance(child, tk.Toplevel):
            yield from descendants(child)


def ancestors(widget):
    parent = widget.master
    while parent is not None:
        yield parent
        parent = parent.master


def bounds(widget):
    x, y = widget.winfo_rootx(), widget.winfo_rooty()
    return x, y, x + widget.winfo_width(), y + widget.winfo_height()


def within(widget):
    x, y, right, bottom = bounds(widget)
    return all(a <= x and b <= y and c >= right and d >= bottom
               for a, b, c, d in map(bounds, ancestors(widget)))


def reveal(app, widget):
    from native_workbench_test_views import ensure_target_view
    ensure_target_view(app, widget)
    for canvas in (p for p in ancestors(widget) if isinstance(p, tk.Canvas)):
        app.update_idletasks()
        region = canvas.bbox("all")
        if not region or region[3] <= region[1]:
            continue
        offset = canvas.canvasy(widget.winfo_rooty() - canvas.winfo_rooty())
        canvas.yview_moveto((offset - region[1] - max(0, (canvas.winfo_height() - widget.winfo_height()) // 2))
                            / (region[3] - region[1]))
    app.update_idletasks()


def click(app, widget):
    reveal(app, widget)
    assert within(widget), (str(widget), bounds(widget))
    x, y, right, bottom = bounds(widget)
    assert app.winfo_containing((x + right) // 2, (y + bottom) // 2) is widget
    cx, cy = widget.winfo_width() // 2, widget.winfo_height() // 2
    widget.event_generate("<Enter>", x=cx, y=cy)
    widget.event_generate("<ButtonPress-1>", x=cx, y=cy)
    widget.event_generate("<ButtonRelease-1>", x=cx, y=cy)
    app.update_idletasks()


def screen(app, path):
    app.update_idletasks()
    app.update()
    # Let the real Tk/X server finish repainting the newly visible region.
    time.sleep(.075)
    app.update_idletasks()
    opts = {"bbox": bounds(app), "all_screens": True}
    if sys.platform.startswith("linux"):
        opts["xdisplay"] = os.environ.get("DISPLAY")
    image = ImageGrab.grab(**opts)
    assert image.size == (app.winfo_width(), app.winfo_height())
    image.save(path)


def label_widget(app, text):
    return next(w for w in descendants(app) if isinstance(w, tk.Label)
                and str(w.cget("text")) == text)


def run(args):
    source = args.source.resolve()
    sys.path[:0] = [str(source / "local-engine"), str(source / "scripts")]
    from native_test_runtime import isolated_runtime
    from yt_dlp import YoutubeDL as RealYDL
    from yt_dlp.extractor.common import InfoExtractor

    args.screens.mkdir(parents=True, exist_ok=True)
    ffmpeg = shutil.which("ffmpeg")
    assert ffmpeg
    with tempfile.TemporaryDirectory(prefix="galaxy-transfer-presentation-") as tmp:
        home = Path(tmp)
        os.environ.update(isolated_runtime(home / "runtime"))
        if args.appearance == "light":
            from desktop_appearance import save_mode
            save_mode("light")
        os.environ.update({"HTTP_PROXY": "http://127.0.0.1:9", "HTTPS_PROXY": "http://127.0.0.1:9",
                           "ALL_PROXY": "http://127.0.0.1:9", "NO_PROXY": "127.0.0.1,localhost",
                           "http_proxy": "http://127.0.0.1:9", "https_proxy": "http://127.0.0.1:9",
                           "no_proxy": "127.0.0.1,localhost"})
        if args.tk_scale:
            original_init = tk.Tk.__init__

            def scaled(widget, *values, **kwargs):
                original_init(widget, *values, **kwargs)
                widget.tk.call("tk", "scaling", args.tk_scale)

            tk.Tk.__init__ = scaled
        video = home / "owned.mp4"
        subprocess.run([ffmpeg, "-nostdin", "-hide_banner", "-loglevel", "error", "-f", "lavfi",
                        "-i", "testsrc2=size=320x180:rate=24", "-t", "5", "-an", "-c:v", "libx264",
                        "-preset", "ultrafast", "-crf", "18", "-threads", "1", "-y", str(video)],
                       check=True, timeout=20)
        body = video.read_bytes()
        digest = hashlib.sha256(body).hexdigest()

        def frame_sha(path: Path) -> str:
            frames = subprocess.check_output([ffmpeg, "-nostdin", "-v", "error", "-i", str(path),
                                              "-map", "0:v:0", "-pix_fmt", "yuv420p", "-f", "rawvideo", "-"], timeout=15)
            return hashlib.sha256(frames).hexdigest()

        decoded_digest = frame_sha(video)
        requests = []

        class Fixture(BaseHTTPRequestHandler):
            def log_message(self, *_args):
                pass

            def do_GET(self):
                requests.append((self.path, self.headers.get("Range")))
                if self.path == "/missing.mp4":
                    self.send_error(404)
                    return
                assert self.path in {"/transfer.mp4", "/cancel.mp4"}, self.path
                self.send_response(200)
                self.send_header("Content-Type", "video/mp4")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                try:
                    for i in range(0, len(body), 4096):
                        self.wfile.write(body[i:i + 4096])
                        self.wfile.flush()
                        time.sleep(.013)
                except (OSError, BrokenPipeError):
                    return

        server = ThreadingHTTPServer(("127.0.0.1", 0), Fixture)
        server_thread = threading.Thread(target=server.serve_forever, daemon=True)
        server_thread.start()
        origin = f"http://127.0.0.1:{server.server_port}"
        approved = {origin + "/" + name for name in ("transfer", "cancel", "missing")}

        class OwnedFixtureIE(InfoExtractor):
            _VALID_URL = r"http://127\.0\.0\.1:\d+/(?P<id>transfer|cancel|missing)$"

            def _real_extract(self, url):
                assert url in approved
                identifier = self._match_id(url)
                return {
                    "id": identifier, "title": "Owned " + identifier, "duration": 5,
                    "url": origin + "/" + identifier + ".mp4", "ext": "mp4",
                    "width": 320, "height": 180, "vcodec": "avc1.64001e", "acodec": "none",
                    "filesize": len(body), "protocol": "http",
                }

        class FixtureYDL(RealYDL):
            def __init__(self, options):
                super().__init__(options)
                self.add_info_extractor(OwnedFixtureIE())

            def extract_info(self, url, *values, **kwargs):
                if url in approved:
                    kwargs["ie_key"] = "OwnedFixture"
                return super().extract_info(url, *values, **kwargs)

        import entrypoint
        if not args.baseline:
            from desktop_design_tokens import THEME_MODE
            assert THEME_MODE == args.appearance
        engine = entrypoint.engine
        app = engine.EngineWindow(None)
        app.geometry(args.geometry + "+10+10")
        errors = []
        failures = []
        app.report_callback_exception = lambda *exc: errors.append(str(exc[1]))
        app.tk.createcommand("bgerror", lambda msg: errors.append(str(msg)))
        report = {"geometry": args.geometry, "tkScale": float(app.tk.call("tk", "scaling")),
                  "baseline": args.baseline, "appearance": args.appearance, "ownedBytes": len(body), "ownedSHA256": digest,
                  "ownedDecodedVideoSHA256": decoded_digest, "states": []}
        phase = "idle"
        deadline = time.monotonic() + 75

        def state():
            with app._state_lock:
                return dict(app._bridge_snapshot)

        def advanced_button():
            return next(w for w in descendants(app) if isinstance(w, tk.Button)
                        and str(w.cget("text")).startswith("高级下载设置"))

        def top():
            for canvas in (item for item in descendants(app) if isinstance(item, tk.Canvas)):
                canvas.yview_moveto(0)
            app.update_idletasks()

        def measure_idle():
            top()
            advanced = advanced_button()
            heading = label_widget(app, "当前任务")
            bar = app._galaxy_progress_bar
            metrics = [w for w in descendants(app) if isinstance(w, tk.Label)
                       and str(w.cget("text")) in {"速度", "剩余时间", "当前文件已下载"}]
            row = {"state": "ready", "progressLabel": app._percent_text_var.get(),
                   "progressMapped": bool(bar.winfo_ismapped()),
                   "visibleMetricLabels": sum(bool(w.winfo_ismapped()) for w in metrics),
                   "advancedFirstViewport": within(advanced),
                   "distanceCurrentToAdvanced": advanced.winfo_rooty() - heading.winfo_rooty(),
                   "allMainActionsFirstViewport": all(within(w) for w in (
                       app.cancel_button, app.folder_button, app._job_detail_button, app._open_file_button)),
                   "advancedBounds": bounds(advanced)}
            report["states"].append(row)
            screen(app, args.screens / "idle.png")
            if args.baseline:
                assert row["progressMapped"] and row["visibleMetricLabels"] == 3
                return
            assert not row["progressMapped"] and row["visibleMetricLabels"] == 0
            if args.geometry == "1366x900" and not args.tk_scale:
                assert row["advancedFirstViewport"] and row["allMainActionsFirstViewport"], row
            click(app, advanced)
            assert app._advanced_open and app._advanced_panel.winfo_ismapped()
            click(app, advanced)
            assert not app._advanced_open and not app._advanced_panel.winfo_ismapped()
            report["emptyQueueIdentity"] = str(app._galaxy_queue_empty_label)
            app.after(900, check_idle_stability)

        def check_idle_stability():
            nonlocal phase
            try:
                assert str(app._galaxy_queue_empty_label) == report["emptyQueueIdentity"]
                report["stableEmptyQueue"] = True
                begin("transfer")
                phase = "pause-download"
            except Exception as exc:
                finish(exc)

        def begin(name):
            app.job = engine.Job(source_url=origin + "/" + name, include_audio=False,
                                 video_quality="best", browser="none")
            app.start_job()

        def capture_state(name, expected):
            status = state()
            display = app._galaxy_transfer_presentation
            assert status["state"] == expected, status
            assert app._galaxy_status_display_var.get(), status
            active = expected in {"starting", "resuming", "downloading", "processing"}
            if active:
                assert display.progress.winfo_ismapped()
            else:
                assert not display.progress.winfo_ismapped()
                assert not display.metrics.winfo_ismapped()
                assert not app._galaxy_progress_indeterminate
            available = [key for index, (key, cell, variable, _) in enumerate(display.cells)
                         if cell.winfo_ismapped() and variable.get().strip()]
            if expected == "downloading":
                assert app._percent_text_var.get().endswith("%") and "%" in app._percent_text_var.get()
                assert str(app._galaxy_progress_bar.cget("mode")) == "determinate"
                percent = int(app._percent_text_var.get().rsplit(" ", 1)[-1].rstrip("%"))
                assert round(float(app._galaxy_progress_bar.cget("value"))) == percent
                assert "downloaded" in available, (status, available)
                assert all(index in display.visible for index, (_key, cell, _, _) in enumerate(display.cells) if cell.winfo_ismapped())
                for _, cell, _, val in display.cells:
                    if cell.winfo_ismapped():
                        assert val.winfo_reqwidth() <= val.winfo_width() + 2, (str(val), val.winfo_reqwidth(), val.winfo_width())
            if expected == "paused":
                assert "暂存" in app._galaxy_detail_display_var.get()
            if expected == "failed":
                assert app._galaxy_detail_display_var.get() and not app.last_path
            if expected == "completed":
                assert str(app._open_file_button.cget("state")) != "disabled"
                assert app.last_path and app.last_path.is_file(), ("missing confirmed output", app.last_path)
                actual_decoded = frame_sha(app.last_path)
                assert actual_decoded == decoded_digest, ("decoded output mismatch", actual_decoded, decoded_digest)
                assert app.bridge_status()["verifiedOutputCount"] == 1, app.bridge_status()
                assert app._percent_text_var.get() == "100%", app._percent_text_var.get()
                report["finalVideoSHA256"] = hashlib.sha256(app.last_path.read_bytes()).hexdigest()
                report["finalDecodedVideoSHA256"] = actual_decoded
            canvases = [p for p in ancestors(display.current) if isinstance(p, tk.Canvas)]
            fits_status = all(display.current.winfo_height() <= p.winfo_height() for p in canvases)
            reveal(app, display.current if fits_status else display.state_line)
            assert within(display.state_line), (str(display.state_line), bounds(display.state_line))
            if fits_status:
                assert within(display.current), bounds(display.current)
                assert all(within(cell) for _, cell, _, _ in display.cells if cell.winfo_ismapped())
            expected_active = 1 if active else 0
            assert app._queue_count_var.get().startswith(f"当前 {expected_active} ·"), app._queue_count_var.get()
            screen(app, args.screens / (name + ".png"))
            row = {key: status.get(key) for key in ("state", "busy", "progress", "progressDeterminate", "progressScope",
                                                   "outputOutcome", "verifiedOutputCount")}
            row.update({"case": name, "title": app._galaxy_status_display_var.get(),
                        "detail": app._galaxy_detail_display_var.get(),
                        "progressLabel": app._percent_text_var.get(), "progressMapped": bool(display.progress.winfo_ismapped()),
                        "progressBarMode": str(app._galaxy_progress_bar.cget("mode")),
                        "displayBarValue": float(app._galaxy_progress_bar.cget("value")),
                        "queueDisplay": app._queue_count_var.get(), "queuePauseLabel": app._queue_pause_button.cget("text"),
                        "statusFitsViewport": fits_status,
                        "metricKeys": available, "metricRegion": bounds(display.metrics) if display.metrics.winfo_ismapped() else None,
                        "statusRegion": bounds(display.current)})
            report["states"].append(row)
            print(json.dumps(row, ensure_ascii=False), flush=True)

        def settled(expected):
            status = state()
            if status.get("state") != expected:
                return False
            wanted = {
                "downloading": "正在下载", "paused": "已暂停", "completed": "下载完成",
                "failed": "下载失败", "cancelled": "已取消",
            }[expected]
            actual = app._galaxy_status_display_var.get()
            if actual != wanted:
                return False
            display = app._galaxy_transfer_presentation
            return bool(display.metrics.winfo_ismapped()) if expected == "downloading" else not display.progress.winfo_ismapped()

        def poll():
            nonlocal phase
            try:
                assert time.monotonic() < deadline, (phase, state())
                if phase == "idle":
                    measure_idle()
                    if args.baseline:
                        return finish()
                    phase = "idle-stability"
                elif phase == "pause-download" and settled("downloading"):
                    capture_state("downloading", "downloading")
                    assert app.pause_active_job(), "actual native pause action was rejected"
                    phase = "paused"
                elif phase == "paused" and not app.running and app.bridge_status().get("canResume") and settled("paused"):
                    capture_state("paused", "paused")
                    assert app.resume_job(), "actual native resume action was rejected"
                    phase = "resuming"
                elif phase == "resuming" and not app.running and settled("completed"):
                    capture_state("completed", "completed")
                    assert len([path for path, _ in requests if path == "/transfer.mp4"]) >= 2
                    assert all(value is None for path, value in requests if path == "/transfer.mp4"), requests
                    begin("cancel")
                    phase = "cancel-download"
                elif phase == "cancel-download" and settled("downloading"):
                    click(app, app.cancel_button)
                    phase = "cancelled"
                elif phase == "cancelled" and not app.running and settled("cancelled"):
                    capture_state("cancelled", "cancelled")
                    begin("missing")
                    phase = "failed"
                elif phase == "failed" and not app.running and settled("failed"):
                    capture_state("failed", "failed")
                    assert all(len(row["metricKeys"]) == 0 for row in report["states"][1:]
                               if row["state"] in {"paused", "completed", "cancelled", "failed"})
                    return finish()
                app.after(65, poll)
            except Exception as exc:
                finish(exc)

        def finish(exc=None):
            if exc is not None:
                failures.append(repr(exc))
                app.cancel_event.set()
            report.update({"errors": errors, "failures": failures, "requests": requests})
            (args.screens / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2))
            app.after(50, app.quit)

        real_validate = engine._validated_source_url

        import pause_resume_policy
        real_dormant = pause_resume_policy._valid_dormant_source

        def fixture_only(value):
            return value if value in approved else real_validate(value)

        def fixture_dormant_only(value):
            return (isinstance(value, str) and value in approved) or real_dormant(value)

        # The dormant store now rejects literal loopback before execution;
        # prove this test-only exception is limited to the same three fixtures.
        assert all(not real_dormant(value) for value in approved)
        assert all(fixture_dormant_only(value) for value in approved)
        assert not fixture_dormant_only(origin + "/unapproved")
        assert not fixture_dormant_only("http://127.0.0.1:1/")

        try:
            # The real resume path revalidates its saved Job payload. Admit
            # only our three synthetic, explicitly controlled loopback URLs
            # in this fixture process; production admission remains intact.
            with patch.object(engine, "YoutubeDL", FixtureYDL), patch.object(engine, "external_ytdlp_path", return_value=None), patch.object(
                engine, "_validated_source_url", side_effect=fixture_only
            ), patch.object(pause_resume_policy, "_valid_dormant_source", side_effect=fixture_dormant_only):
                app.after(300, poll)
                app.mainloop()
            assert not failures and not errors, report
            assert args.baseline or len(report["states"]) == 6, report
        finally:
            app.cancel_event.set()
            app.destroy()
            server.shutdown()
            server.server_close()
            server_thread.join(timeout=2)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=DEFAULT_SOURCE)
    parser.add_argument("--screens", type=Path, required=True)
    parser.add_argument("--geometry", default="1366x900")
    parser.add_argument("--tk-scale", type=float)
    parser.add_argument("--appearance", choices=("dark", "light"), default="dark")
    parser.add_argument("--baseline", action="store_true")
    run(parser.parse_args())
