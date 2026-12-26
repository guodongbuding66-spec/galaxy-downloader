"""Real Tk + embedded yt-dlp + ffmpeg test of final-media publication/progress.

All tracks are generated here. The fixture extractor supplies local URLs to
real yt-dlp; file-manager handoff is captured instead of launching an app.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "local-engine"))

from native_test_runtime import isolated_runtime
from PIL import ImageGrab
import tkinter as tk
import tkinter.font as tkfont
from yt_dlp import YoutubeDL as RealYDL
from yt_dlp.extractor.common import InfoExtractor


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--screens", type=Path, required=True)
    parser.add_argument("--reduce-motion", action="store_true")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--cancel", action="store_true")
    modes.add_argument("--fail", action="store_true")
    args = parser.parse_args()
    shell = args.screens
    shell.mkdir(parents=True, exist_ok=True)
    name = "cancel" if args.cancel else ("fail" if args.fail else "success")
    if args.reduce_motion:
        name += "-reduced-motion"
        os.environ["GALAXY_REDUCE_MOTION"] = "1"
    ffmpeg = shutil.which("ffmpeg")
    ffprobe = shutil.which("ffprobe")
    assert ffmpeg and ffprobe, "Install real ffmpeg and ffprobe"

    def ffmpeg_run(*arguments: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [ffmpeg, "-v", "error", *arguments],
            capture_output=True, text=True, check=True, timeout=30,
        )

    def probe(path: Path) -> dict:
        result = subprocess.run(
            [ffprobe, "-v", "error", "-show_entries",
             "stream=codec_type,codec_name:format=duration", "-of", "json", str(path)],
            capture_output=True, text=True, check=True, timeout=15,
        )
        return json.loads(result.stdout)

    def decoded_hash(path: Path, track: str) -> str:
        return ffmpeg_run("-i", str(path), "-map", track, "-f", "hash", "-hash", "sha256", "-").stdout.strip()

    with tempfile.TemporaryDirectory(prefix="galaxy-owned-merge-") as directory:
        root = Path(directory)
        os.environ.update(isolated_runtime(root / "runtime"))
        video, audio = root / "video.mp4", root / "audio.m4a"
        ffmpeg_run("-f", "lavfi", "-i", "testsrc2=size=320x180:rate=24", "-t", "4",
                   "-c:v", "libx264", "-threads", "1", "-pix_fmt", "yuv420p", "-an", "-y", str(video))
        ffmpeg_run("-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo", "-t", "4",
                   "-c:a", "aac", "-b:a", "96k", "-vn", "-y", str(audio))
        if args.fail:
            audio.write_bytes(b"owned invalid audio fixture" * 256)
        assets = {"/video.mp4": video, "/audio.m4a": audio}
        requests: list[str] = []

        class Source(BaseHTTPRequestHandler):
            def log_message(self, *_args):
                pass

            def do_GET(self):
                requests.append(self.path)
                source = assets.get(self.path)
                if source is None:
                    self.send_error(404)
                    return
                body = source.read_bytes()
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Content-Type", "video/mp4" if source == video else "audio/mp4")
                self.end_headers()
                self.wfile.write(body)

        server = ThreadingHTTPServer(("127.0.0.1", 0), Source)
        server_thread = threading.Thread(target=server.serve_forever, daemon=True)
        server_thread.start()
        origin = f"http://127.0.0.1:{server.server_port}"
        url = origin + "/owned"

        class OwnedFixtureIE(InfoExtractor):
            _VALID_URL = r"http://127\.0\.0\.1:\d+/owned"

            def _real_extract(self, value):
                assert value == url
                return {
                    "id": "owned-merge", "title": "Owned silent merge fixture", "duration": 4,
                    "formats": [
                        {"format_id": "v", "url": origin + "/video.mp4", "ext": "mp4",
                         "vcodec": "avc1.64001e", "acodec": "none", "width": 320, "height": 180,
                         "filesize": video.stat().st_size, "protocol": "http"},
                        {"format_id": "a", "url": origin + "/audio.m4a", "ext": "m4a",
                         "vcodec": "none", "acodec": "mp4a.40.2", "abr": 96,
                         "filesize": audio.stat().st_size, "protocol": "http"},
                    ],
                }

        class FixtureYDL(RealYDL):
            def __init__(self, options):
                super().__init__(options)
                self.add_info_extractor(OwnedFixtureIE())

            def extract_info(self, source, *values, **kwargs):
                if source == url:
                    kwargs["ie_key"] = "OwnedFixture"
                return super().extract_info(source, *values, **kwargs)

        import entrypoint
        import desktop_extras as extras
        from task_center import _active_row
        engine = entrypoint.engine
        app = engine.EngineWindow(None)
        app.geometry("1366x900+10+10")
        progress, post, opened, errors = [], [], [], []
        merge_enter = threading.Event()
        release = threading.Event()
        outdir = engine.default_download_dir()
        original_p, original_pp = app.progress_hook, app.postprocessor_hook
        app.report_callback_exception = lambda *exc: errors.append(str(exc[1]))
        report: dict = {"case": name, "generatedFixture": True}
        failure: list[Exception] = []
        deadline = time.monotonic() + 45
        merge_seen = 0.0
        terminal_seen = 0.0

        def snapshot() -> dict:
            with app._state_lock:
                return {
                    key: app._bridge_snapshot.get(key)
                    for key in ("state", "status", "busy", "progress", "progressScope", "progressDeterminate")
                }

        def prog(event):
            original_p(event)
            progress.append({
                **snapshot(), "hookStatus": event.get("status"),
                "format": (event.get("info_dict") or {}).get("format_id"),
                "lastPath": str(app.last_path or ""),
            })

        def pp(event):
            original_pp(event)
            post.append({**snapshot(), "hookStatus": event.get("status"),
                         "processor": event.get("postprocessor"), "lastPath": str(app.last_path or "")})
            if event.get("status") == "started" and event.get("postprocessor") == "Merger":
                merge_enter.set()
                assert release.wait(15), "merger fixture did not release"

        app.progress_hook, app.postprocessor_hook = prog, pp

        def click_visible(button) -> None:
            # Scroll each ancestor rather than clicking a hidden mapped widget.
            parent = button.master
            while parent:
                if isinstance(parent, tk.Canvas):
                    region = tuple(map(float, parent.cget("scrollregion").split()))
                    desired = parent.canvasy(0) + button.winfo_rooty() - parent.winfo_rooty()
                    desired += (button.winfo_height() - parent.winfo_height()) / 2
                    if region[3] > region[1]:
                        parent.yview_moveto((desired - region[1]) / (region[3] - region[1]))
                        app.update_idletasks()
                parent = getattr(parent, "master", None)
            # Process actual expose/redraw events after scroll (update_idletasks
            # alone can show blank labels even when the center is hit-testable).
            app.update()
            x, y = button.winfo_width() // 2, button.winfo_height() // 2
            left, top = button.winfo_rootx(), button.winfo_rooty()
            right, bottom = left + button.winfo_width(), top + button.winfo_height()
            parent = button.master
            while parent:
                pl, pt = parent.winfo_rootx(), parent.winfo_rooty()
                assert pl <= left and pt <= top and right <= pl + parent.winfo_width() and bottom <= pt + parent.winfo_height()
                parent = getattr(parent, "master", None)
            font = tkfont.Font(master=app, font=button.cget("font"))
            label = str(button.cget("text"))
            assert label and button.winfo_width() >= font.measure(label) + 12
            assert button.winfo_height() >= max(44, font.metrics("linespace") + 8)
            for px in (left + 4, left + x, right - 5):
                assert app.winfo_containing(px, top + y) is button
            report.setdefault("buttonGeometry", []).append({"text": label, "bbox": [left, top, right, bottom], "textWidth": font.measure(label), "lineHeight": font.metrics("linespace"), "state": str(button.cget("state")), "allAncestorsAndThreeHitPoints": True})
            button.event_generate("<Enter>", x=x, y=y)
            button.event_generate("<ButtonPress-1>", x=x, y=y)
            button.event_generate("<ButtonRelease-1>", x=x, y=y)

        def screenshot(suffix: str) -> None:
            app.update()
            time.sleep(0.08)
            app.update()
            ImageGrab.grab(xdisplay=os.environ.get("DISPLAY")).save(shell / f"{name}-{suffix}.png")

        def start():
            app.job = engine.Job(source_url=url, include_audio=True, video_quality="best", audio_quality="best", browser="none")
            app.start_job()

        def poll():
            nonlocal merge_seen, terminal_seen
            try:
                assert time.monotonic() < deadline, snapshot()
                button = app._open_file_button
                if merge_enter.is_set() and not release.is_set():
                    if not merge_seen:
                        merge_seen = time.monotonic()
                    if time.monotonic() - merge_seen < 0.8:
                        app.after(25, poll)
                        return
                    app.update_idletasks()
                    report["merging"] = snapshot()
                    report["mergingLabel"] = app._percent_text_var.get()
                    report["mergingBarMode"] = str(app._galaxy_progress_bar.cget("mode"))
                    report["mergingOpenState"] = str(button.cget("state"))
                    report["taskCenterProgress"] = _active_row(app)["when"]
                    assert report["taskCenterProgress"] == "处理中"
                    assert report["merging"]["state"] == "processing"
                    assert report["merging"]["progress"] < 100
                    assert report["merging"]["progressDeterminate"] is False
                    assert report["mergingLabel"] == "处理中 · 进度未知"
                    assert app._galaxy_status_display_var.get() == "正在处理"
                    assert app._galaxy_detail_display_var.get() == "正在合并视频与音频；最终文件尚未完成。"
                    if args.reduce_motion:
                        assert not app._galaxy_progress_bar.winfo_ismapped()
                        assert not app._galaxy_progress_indeterminate
                        assert app._galaxy_transfer_presentation.progress_label.winfo_ismapped()
                        report["reducedMotionStaticUnknownProgress"] = True
                    else:
                        assert report["mergingBarMode"] == "indeterminate"
                        assert app._galaxy_progress_bar.winfo_ismapped()
                    assert not app.last_path and report["mergingOpenState"] == "disabled"
                    assert extras._current_file(app) is None
                    click_visible(button)
                    assert not opened
                    screenshot("merging")
                    if args.cancel:
                        # Cooperative cancellation: command is accepted while
                        # the real FFmpeg postprocessor is about to execute.
                        click_visible(app.cancel_button)
                        assert app.cancel_event.is_set()
                    release.set()
                if not app.running and report.get("merging"):
                    if not terminal_seen:
                        terminal_seen = time.monotonic()
                    if time.monotonic() - terminal_seen < 0.8:
                        app.after(25, poll)
                        return
                    report["terminal"] = snapshot()
                    report["terminalOpenState"] = str(button.cget("state"))
                    assert report["terminal"]["busy"] is False
                    assert all(row["progress"] < 100 for row in progress + post)
                    assert all(not row["lastPath"] for row in progress + post)
                    assert requests == ["/video.mp4", "/audio.m4a"]
                    assert not errors, errors
                    if args.cancel or args.fail:
                        assert report["terminal"]["state"] == ("cancelled" if args.cancel else "failed")
                        assert report["terminal"]["progress"] < 100
                        assert report["terminalOpenState"] == "disabled"
                        assert extras._current_file(app) is None and not opened
                    else:
                        assert report["terminal"]["state"] == "completed"
                        assert report["terminal"]["progress"] == 100
                        assert report["terminalOpenState"] == "normal"
                        click_visible(button)
                        assert len(opened) == 1
                        final = Path(opened[0])
                        assert final == app.last_path and final.is_file()
                        assert final.parent == outdir and final.suffix == ".mp4"
                        info = probe(final)
                        assert {row["codec_type"]: row["codec_name"] for row in info["streams"]} == {"video": "h264", "audio": "aac"}
                        assert abs(float(info["format"]["duration"]) - 4) < 0.05
                        # Decode both original and final streams: the final
                        # artifact must contain the actual original tracks.
                        video_hash, audio_hash = decoded_hash(video, "0:v:0"), decoded_hash(audio, "0:a:0")
                        assert decoded_hash(final, "0:v:0") == video_hash
                        assert decoded_hash(final, "0:a:0") == audio_hash
                        ffmpeg_run("-i", str(final), "-f", "null", "-")
                        report["final"] = {
                            "name": final.name, "bytes": final.stat().st_size,
                            "sha256": hashlib.sha256(final.read_bytes()).hexdigest(),
                            "probe": info, "decodedVideoHash": video_hash,
                            "decodedAudioHash": audio_hash, "actualOpenTargetMatched": True,
                        }
                        # A subsequent start cannot leave the completed path
                        # openable while a new job is preparing.
                    screenshot("terminal")
                    if not args.cancel and not args.fail:
                        app._reset_job_ui()
                        assert app.last_path is None and extras._current_file(app) is None
                    app.after(100, app.close_app)
                    return
                app.after(25, poll)
            except Exception as exc:
                failure.append(exc)
                release.set()
                app.after(100, app.close_app)

        try:
            with patch.object(engine, "YoutubeDL", FixtureYDL), patch.object(engine, "ffmpeg_dir", return_value=Path(ffmpeg).parent), patch.object(engine, "external_ytdlp_path", return_value=None), patch.object(extras, "_open_path", side_effect=lambda path, **_: opened.append(str(path))):
                app.after(100, start)
                app.after(125, poll)
                app.mainloop()
        finally:
            release.set()
            server.shutdown()
            server.server_close()
            server_thread.join(timeout=5)
            report.update(progressEvents=progress, postEvents=post, requests=requests, tkErrors=errors)
            if failure:
                report["failure"] = repr(failure[0])
            (shell / f"{name}.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
        if failure:
            raise failure[0]
        assert "terminal" in report, report
        print(f"Real Tk merge {name}: PASS", flush=True)


if __name__ == "__main__":
    main()
