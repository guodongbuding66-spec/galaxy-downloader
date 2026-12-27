"""Native Tk/XTest original-image cancellation and atomic close admission.

Normal case downloads an authored PNG from a real loopback HTML page and
verifies exact bytes. Late/forced-close fixtures intentionally ignore the
owned cancellation token; their submit observer never downloads anything.
"""
from __future__ import annotations

import argparse
import hashlib
import http.client
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
import json
import os
from pathlib import Path
import runpy
import sys
import tempfile
import threading
import time
import tkinter as tk
from unittest.mock import patch

from PIL import Image, ImageDraw, ImageGrab
from native_test_runtime import isolated_runtime

SOURCE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SOURCE / "local-engine"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scenario", choices=("normal", "late", "close", "force", "http-close"), required=True)
    parser.add_argument("--geometry", default="1366x900")
    parser.add_argument("--tk-scale", default=1.333, type=float)
    parser.add_argument("--theme", choices=("dark", "light"), default="light")
    parser.add_argument("--screens", type=Path, required=True)
    args = parser.parse_args()
    output = args.screens.resolve()
    output.mkdir(parents=True, exist_ok=False)
    report = {"scenario": args.scenario, "checks": {}, "errors": [], "requests": [], "controlledSubmitCalls": []}
    checks, errors, requests = report["checks"], report["errors"], report["requests"]

    with tempfile.TemporaryDirectory(prefix="owned-original-admission-", dir=output.parent) as tmp:
        root = Path(tmp)
        os.environ.update(isolated_runtime(root / "runtime"))
        os.environ.update({"REDUCE_MOTION": "1", "GALAXY_REDUCE_MOTION": "1"})
        from desktop_appearance import save_mode
        save_mode(args.theme)
        old_init = tk.Tk.__init__
        def scaled_init(widget, *a, **kw):
            old_init(widget, *a, **kw)
            widget.tk.call("tk", "scaling", args.tk_scale)
        tk.Tk.__init__ = scaled_init
        import entrypoint as entry
        import bridge, image_download, desktop_original_images as original, web_document as web

        app = entry.engine.EngineWindow(None)
        app.geometry(args.geometry + "+10+10")
        app.update()
        app.report_callback_exception = lambda *exc: errors.append(str(exc[1]))
        app.tk.createcommand("bgerror", lambda message: errors.append(str(message)))
        destroyed = threading.Event()
        app.bind("<Destroy>", lambda event: destroyed.set() if event.widget is app else None, add="+")
        native = runpy.run_path(str(SOURCE / "scripts/test-native-media-cleanup-batch-ui.py"))
        pointer = native["Pointer"]()

        image = Image.new("RGB", (64, 48), (28, 70, 120))
        ImageDraw.Draw(image).rectangle((12, 9, 40, 32), fill=(244, 183, 45))
        data = BytesIO()
        image.save(data, format="PNG")
        png = data.getvalue()
        sha = hashlib.sha256(png).hexdigest()
        release_page = threading.Event()
        release_image = threading.Event()
        image_entered = threading.Event()
        read_entered = threading.Event()
        submissions = []
        main_thread = threading.get_ident()

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_args):
                pass
            def do_GET(self):
                requests.append(self.path)
                if self.path == "/page":
                    html = (
                        "<html><head><title>Owned image fixture</title>"
                        f'<meta property="og:image" content="{origin}/owned.png">'
                        '<meta name="description" content="Self-authored geometric image fixture, no third-party media.">'
                        "</head><body><article><p>Self-authored geometric image fixture, no third-party media.</p>"
                        f'<img src="{origin}/owned.png" alt="Owned geometric figure">'
                        "</article></body></html>"
                    ).encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "text/html")
                    self.send_header("Content-Length", str(len(html)))
                    self.end_headers()
                    self.wfile.write(html)
                elif self.path == "/owned.png":
                    self.send_response(200)
                    self.send_header("Content-Type", "image/png")
                    self.send_header("Content-Length", str(len(png)))
                    self.end_headers()
                    image_entered.set()
                    if release_image.wait(8):
                        try:
                            self.wfile.write(png)
                        except OSError:
                            pass
                elif self.path == "/slow-page":
                    self.send_response(200)
                    self.send_header("Content-Type", "text/html")
                    self.send_header("Content-Length", "4096")
                    self.end_headers()
                    while not release_page.wait(.04):
                        try:
                            self.wfile.write(b"x")
                            self.wfile.flush()
                        except OSError:
                            break
                else:
                    raise AssertionError("unexpected owned route: " + self.path)

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        server_thread = threading.Thread(target=server.serve_forever, daemon=True)
        server_thread.start()
        origin = f"http://127.0.0.1:{server.server_port}"
        allowed = {origin + "/page", origin + "/slow-page", origin + "/owned.png"}
        owned_urls = [origin + "/page", origin + "/slow-page"]
        native_read = http.client.HTTPResponse.read
        downloads = root / "downloads"
        downloads.mkdir()
        real_submit = original.start_image_download_job

        def allowed_url(url):
            if url not in allowed:
                raise AssertionError("not an owned URL")
            return url

        def traced_read(response, *a, **kw):
            if a and a[0] == web.MAX_HTML_BYTES+1:
                read_entered.set()
            return native_read(response, *a, **kw)

        def observed_submit(payload):
            assert payload["sourceUrl"] in owned_urls
            submissions.append({
                "source": "page" if payload["sourceUrl"].endswith("/page") else "slow-page",
                "imageCount": len(payload["images"]),
                "onTkThread": threading.get_ident() == main_thread,
                "afterDestroy": destroyed.is_set(),
                "closing": bool(getattr(app, "_galaxy_close_pending", False)),
            })
            if args.scenario == "normal":
                return real_submit(payload)
            return False, "Controlled fixture; no image request"

        def settle(seconds=.06):
            end = time.monotonic() + seconds
            while time.monotonic() < end:
                app.update()
                time.sleep(.005)

        def wait(condition, timeout=5):
            end = time.monotonic() + timeout
            while not condition() and time.monotonic() < end:
                settle(.03)
            assert condition(), ("timeout", app._quick_state_var.get())

        def reveal(widget):
            parent = widget.master
            while parent is not None and parent is not app:
                if isinstance(parent, tk.Canvas):
                    rect = parent.bbox("all")
                    top = parent.canvasy(widget.winfo_rooty() - parent.winfo_rooty())
                    parent.yview_moveto((top - rect[1] - (parent.winfo_height() - widget.winfo_height())/2) / (rect[3]-rect[1]))
                    settle(.06)
                parent = parent.master

        def physical_click(widget):
            reveal(widget)
            assert native["fully_visible"](widget, app), native["bounds"](widget)
            widget.focus_force()
            settle(.04)
            pointer.click(widget)
            settle(.06)

        def shot(name, target=None):
            if target is not None:
                reveal(target)
            settle()
            ImageGrab.grab(xdisplay=os.environ["DISPLAY"], bbox=native["bounds"](app)).save(output / (name + ".png"))

        def start(url):
            app._quick_url_var.set(url)
            settle()
            physical_click(app._original_images_button)

        def pending():
            return app._quick_original_images_busy and app._quick_original_images_token is not None

        def normal():
            start(owned_urls[1])
            wait(read_entered.is_set)
            assert pending()
            old = app._quick_original_images_token
            worker = app._quick_original_images_workers[-1]
            cancel = app._quick_parse_cancel_button
            assert native["fully_visible"](cancel, app), ("cancel invisible after original image click", native["bounds"](cancel))
            assert cancel.winfo_height() >= 44 and cancel.winfo_width() >= cancel.winfo_reqwidth()
            shot("01-original-parse-pending")
            begin = time.monotonic()
            physical_click(cancel)
            wait(lambda: not worker.is_alive(), 1.2)
            checks["actualSlowParserCancelled"] = old.is_set() and not pending() and not submissions
            checks["actualWorkerCancelSeconds"] = round(time.monotonic()-begin, 4)
            assert "已取消本次原图解析" in app._quick_state_var.get()
            assert requests == ["/slow-page"]
            shot("02-original-parse-cancelled")

            start(owned_urls[0])
            wait(image_entered.is_set, 6)
            assert image_download._IMAGE_JOB_LOCK.locked() and not pending()
            assert len(submissions) == 1 and submissions[0]["onTkThread"]
            # A second press during real image transfer must not even parse a
            # second page or invoke a second image-job admission.
            physical_click(app._original_images_button)
            assert "未重复提交" in app._quick_state_var.get()
            assert requests == ["/slow-page", "/page", "/owned.png"]
            checks["runningImageDuplicateRefusedWithoutNewParse"] = len(submissions) == 1
            shot("03-running-image-duplicate-blocked", app._original_images_button)
            release_image.set()
            wait(lambda: not image_download._IMAGE_JOB_LOCK.locked(), 6)
            state = image_download.image_job_status()
            assert state["status"] == "Completed" and state["progress"] == 100 and state["completed"] == 1, state
            downloaded = Path(state["lastPath"])
            assert downloaded.parent == downloads
            actual = downloaded.read_bytes()
            assert actual == png and hashlib.sha256(actual).hexdigest() == sha
            with Image.open(downloaded) as parsed:
                parsed.load()
                assert parsed.size == (64, 48)
            (output / "owned-downloaded.png").write_bytes(actual)
            checks["actualImageBytesVerified"] = True
            checks["actualImageSha256"] = sha
            checks["actualImageDimensions"] = [64, 48]
            shot("04-original-download-complete", app._original_images_button)
            app.quit()

        controlled_calls = []
        def controlled_parse(url, browser, *, cancel_event=None):
            assert url in owned_urls and browser == "none"
            call = {"token": cancel_event, "release": threading.Event(), "done": threading.Event()}
            controlled_calls.append(call)
            assert call["release"].wait(15)
            call["done"].set()
            return call.get("result", {"success": True, "data": {"title": "Owned image fixture", "images": [origin + "/owned.png"]}})

        def late():
            # A real, already-selected media preview must survive cancelling
            # an independent original-image parse on the same intent.
            app._quick_url_var.set(owned_urls[1])
            settle()
            physical_click(app._quick_parse_button)
            wait(lambda: len(controlled_calls) == 1)
            preview_call = controlled_calls[0]
            preview_call["result"] = {"success": True, "data": {
                "title": "Owned prior media preview", "platform": "owned", "duration": 2,
                "formatCatalog": {"videoOptions": [{"id": "video:owned", "formatId": "owned",
                    "label": "320p MP4", "streamType": "muxed", "height": 320}],
                    "audioOptions": [], "defaultVideoId": "video:owned"},
            }}
            preview_call["release"].set()
            wait(lambda: getattr(app._quick_preview, "has_exact_formats", False))
            previous_preview = app._quick_preview
            start(owned_urls[1])
            wait(lambda: len(controlled_calls) == 2)
            first = controlled_calls[1]
            assert first["token"] is not None
            assert native["fully_visible"](app._quick_parse_cancel_button, app)
            assert app._quick_preview is previous_preview and app._quick_download_button.cget("state") == "disabled"
            # Real keyboard Escape on the quick URL entry.
            reveal(app._quick_url_entry)
            app._quick_url_entry.focus_force()
            settle(.04)
            pointer.key("Escape")
            wait(lambda: not pending())
            assert first["token"].is_set()
            assert app._quick_preview is previous_preview and app._quick_download_button.cget("state") != "disabled"
            checks["cancelPreservesIndependentCurrentMediaPreview"] = True
            shot("01-late-original-escape")
            start(owned_urls[0])
            wait(lambda: len(controlled_calls) == 3)
            second = controlled_calls[2]
            assert second["token"] is not first["token"] and pending()
            first["release"].set()
            wait(first["done"].is_set)
            settle(.12)
            assert pending() and app._quick_original_images_token is second["token"] and not submissions
            checks["lateCancelledResultCannotSubmitOrReleaseCurrent"] = True
            shot("02-old-result-ignored", app._quick_parse_cancel_button)
            second["release"].set()
            wait(lambda: not pending())
            assert len(submissions) == 1 and submissions[0]["source"] == "page"
            assert submissions[0]["onTkThread"] and not submissions[0]["afterDestroy"]
            checks["explicitRetrySubmittedCurrentIntentOnce"] = True
            shot("03-current-explicit-retry")
            app.quit()

        close_started = None
        close_worker = None
        close_token = None
        def close_case():
            nonlocal close_started, close_worker, close_token
            start(owned_urls[1])
            if args.scenario == "http-close":
                wait(read_entered.is_set)
            else:
                wait(lambda: len(controlled_calls) == 1)
            close_token = app._quick_original_images_token
            close_worker = app._quick_original_images_workers[-1]
            assert close_token is not None and close_worker.is_alive()
            shot("01-before-close", app._quick_parse_cancel_button)
            close_started = time.monotonic()
            if args.scenario == "force":
                app.destroy()
            else:
                app.close_app()
                if args.scenario == "close":
                    # Noncooperative source remains in flight through the
                    # actual production grace, not released by this callback.
                    assert app._galaxy_close_pending
                    shot("02-close-awaiting-parser")
            assert close_token.is_set()

        def journey():
            try:
                if args.scenario == "normal":
                    normal()
                elif args.scenario == "late":
                    late()
                else:
                    close_case()
            except BaseException as exc:
                errors.append(repr(exc))
                app.quit()

        try:
            with (patch.object(entry.engine, "_validated_source_url", side_effect=allowed_url),
                  patch.object(entry, "is_public_http_url", side_effect=lambda url: url in allowed),
                  patch.object(web, "_safe_http_url", side_effect=lambda url: url in allowed),
                  patch.object(image_download, "validated_public_http_url", side_effect=allowed_url),
                  patch.object(image_download, "_download_dir", return_value=downloads),
                  patch.object(original, "start_image_download_job", side_effect=observed_submit),
                  patch.object(entry, "parse_dynamic_web_document") as dynamic,
                  patch.object(entry, "_original_media_parse") as media,
                  patch.object(http.client.HTTPResponse, "read", traced_read)):
                if args.scenario in {"late", "close", "force"}:
                    with patch.object(bridge, "parse_with_bundled_ytdlp", side_effect=controlled_parse):
                        app.after(100, journey)
                        app.mainloop()
                else:
                    app.after(100, journey)
                    app.mainloop()
                assert not errors, errors
                if args.scenario in {"close", "force", "http-close"}:
                    assert destroyed.is_set() and close_token.is_set() and close_started is not None
                    elapsed = time.monotonic() - close_started
                    checks["actualRootClosedSeconds"] = round(elapsed, 4)
                    if args.scenario == "close":
                        assert elapsed >= entry.ORIGINAL_IMAGE_PARSE_CLOSE_GRACE_SECONDS-.15
                        assert elapsed < entry.ORIGINAL_IMAGE_PARSE_CLOSE_GRACE_SECONDS+2
                        assert close_worker.is_alive()
                    elif args.scenario == "http-close":
                        assert elapsed < 2 and not close_worker.is_alive()
                        assert requests == ["/slow-page"]
                    for call in controlled_calls:
                        call["release"].set()
                    close_worker.join(2)
                    assert not close_worker.is_alive() and not submissions
                    checks["noSubmissionAfterWindowClose"] = True
                assert dynamic.call_count == media.call_count == 0
                assert all(item["onTkThread"] and not item["afterDestroy"] and not item["closing"] for item in submissions)
                assert not errors, errors
        finally:
            release_page.set()
            release_image.set()
            for call in controlled_calls:
                call["release"].set()
            report["controlledSubmitCalls"] = submissions
            report["sourcePngSha256"] = sha
            (output / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
            print(json.dumps(report, ensure_ascii=False), flush=True)
            pointer.close()
            if not destroyed.is_set():
                app.bridge.stop()
                app.destroy()
            server.shutdown()
            server.server_close()
            server_thread.join(2)


if __name__ == "__main__":
    main()
