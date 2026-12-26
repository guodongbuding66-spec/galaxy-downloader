"""Runtime (entrypoint) cancellation gates, owned network and CDP boundaries."""
from __future__ import annotations
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "local-engine"), str(ROOT / "scripts")]
from native_test_runtime import isolated_runtime


class HybridCancellation(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.runtime = tempfile.TemporaryDirectory(prefix="owned-hybrid-parse-")
        cls.environment = patch.dict(os.environ, isolated_runtime(Path(cls.runtime.name) / "runtime"))
        cls.environment.start()
        import entrypoint
        import web_document, dynamic_document, home_depot_direct, home_depot_policy
        cls.entrypoint = entrypoint
        cls.web = web_document
        cls.dynamic = dynamic_document
        cls.direct = home_depot_direct
        cls.product = home_depot_policy

    @classmethod
    def tearDownClass(cls):
        cls.environment.stop()
        cls.runtime.cleanup()

    def test_runtime_installed_wrapper_preserves_original_api_and_token(self):
        e = self.entrypoint
        self.assertIs(e.bridge.parse_with_bundled_ytdlp, e._hybrid_parse)
        token = threading.Event()
        own = "https://owned.example.invalid/media"
        result = {"success": True, "data": {"title": "owned"}}
        with (patch.object(e, "is_public_http_url", return_value=True),
              patch.object(e, "prefer_media_first", return_value=True),
              patch.object(e, "_original_media_parse", return_value=result) as media):
            self.assertEqual(e.bridge.parse_with_bundled_ytdlp(own, "none"), result)
            media.assert_called_once_with(own, "none")
            media.reset_mock()
            self.assertEqual(e.bridge.parse_with_bundled_ytdlp(own, "none", cancel_event=token), result)
            media.assert_called_once_with(own, "none", cancel_event=token)

    def test_cancelled_media_cannot_start_static_or_dynamic_fallback(self):
        e = self.entrypoint
        token = threading.Event()

        def finish(*args, **kwargs):
            self.assertIs(kwargs["cancel_event"], token)
            token.set()
            return {"success": False, "code": "PARSE_FAILED"}

        with (patch.object(e, "is_public_http_url", return_value=True),
              patch.object(e, "prefer_media_first", return_value=True),
              patch.object(e, "_original_media_parse", side_effect=finish),
              patch.object(e, "parse_web_document") as document,
              patch.object(e, "parse_dynamic_web_document") as dynamic):
            result = e._hybrid_parse("https://owned.example.invalid/media", "edge", cancel_event=token)
        self.assertEqual(result["code"], "PARSE_CANCELLED")
        document.assert_not_called()
        dynamic.assert_not_called()

    def test_cancelled_static_never_starts_dynamic_or_media(self):
        e = self.entrypoint
        token = threading.Event()

        def finish(*args, **kwargs):
            self.assertIs(kwargs["cancel_event"], token)
            token.set()
            return {"success": False, "code": "AUTH_REQUIRED"}

        with (patch.object(e, "is_public_http_url", return_value=True),
              patch.object(e, "prefer_media_first", return_value=False),
              patch.object(e, "should_try_web_document", return_value=True),
              patch.object(e, "parse_web_document", side_effect=finish),
              patch.object(e, "parse_dynamic_web_document") as dynamic,
              patch.object(e, "_original_media_parse") as media):
            result = e._hybrid_parse("https://owned.example.invalid/doc", "none", cancel_event=token)
        self.assertEqual(result["code"], "PARSE_CANCELLED")
        dynamic.assert_not_called()
        media.assert_not_called()

    def test_cancelled_dynamic_never_starts_media(self):
        e = self.entrypoint
        token = threading.Event()

        def finish(*args, **kwargs):
            token.set()
            return {"success": False, "code": "DYNAMIC_RENDER_FAILED"}

        with (patch.object(e, "is_public_http_url", return_value=True),
              patch.object(e, "prefer_media_first", return_value=False),
              patch.object(e, "should_try_web_document", return_value=True),
              patch.object(e, "parse_web_document", return_value={"success": False}),
              patch.object(e, "parse_dynamic_web_document", side_effect=finish),
              patch.object(e, "_original_media_parse") as media):
            result = e._hybrid_parse("https://owned.example.invalid/doc", "none", cancel_event=token)
        self.assertEqual(result["code"], "PARSE_CANCELLED")
        media.assert_not_called()

    def test_installed_home_depot_wrapper_never_starts_browser_after_cancel(self):
        e = self.entrypoint
        token = threading.Event()

        def finish(*args, **kwargs):
            self.assertIs(kwargs["cancel_event"], token)
            token.set()
            return {"success": False}

        with (patch.object(self.product, "parse_home_depot_direct", side_effect=finish),
              patch.object(self.product, "parse_home_depot_graphql") as browser):
            # The installed base wrapper still runs, with all external calls
            # replaced by controlled functions; no retailer request is sent.
            result = e.parse_web_document("https://www.homedepot.com/p/700380885", "none", cancel_event=token)
        self.assertEqual(result["code"], "PARSE_CANCELLED")
        browser.assert_not_called()

    def test_real_redirect_after_cancellation_never_reaches_next_owned_path(self):
        self._actual_http_boundary("redirect")

    def test_real_direct_endpoint_failure_after_cancel_never_requests_second(self):
        self._actual_http_boundary("endpoints")

    def _actual_http_boundary(self, kind):
        seen = []
        entered = threading.Event()
        release = threading.Event()
        cancel = threading.Event()

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_args):
                pass

            def do_GET(self):
                self.respond()

            def do_POST(self):
                self.rfile.read(int(self.headers.get("Content-Length", "0")))
                self.respond()

            def respond(self):
                seen.append(self.path)
                if self.path == "/first":
                    entered.set()
                    if not release.wait(5):
                        return
                    self.send_response(302 if kind == "redirect" else 503)
                    if kind == "redirect":
                        self.send_header("Location", "/second")
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                else:
                    raw = b"owned path must not be reached"
                    self.send_response(200)
                    self.send_header("Content-Type", "text/html")
                    self.send_header("Content-Length", str(len(raw)))
                    self.end_headers()
                    self.wfile.write(raw)

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        server_thread = threading.Thread(target=server.serve_forever, daemon=True)
        server_thread.start()
        origin = f"http://127.0.0.1:{server.server_port}"
        result = []
        from parse_cancellation import ParseCancelled
        def run():
            try:
                if kind == "redirect":
                    result.append(self.web._fetch_html(origin + "/first", "none", cancel_event=cancel))
                else:
                    result.append(self.direct.parse_home_depot_direct("https://www.homedepot.com/p/700380885", "none", cancel_event=cancel))
            except BaseException as exc:
                result.append(exc)
        worker = threading.Thread(target=run)
        try:
            with (patch.object(self.web, "_safe_http_url", side_effect=lambda url: url in {origin + "/first", origin + "/second", "https://www.homedepot.com/p/700380885"}),
                  patch.object(self.direct, "_ENDPOINTS", (origin + "/first", origin + "/second")),
                  patch.dict(os.environ, {"no_proxy": "127.0.0.1,localhost", "NO_PROXY": "127.0.0.1,localhost"})):
                worker.start()
                self.assertTrue(entered.wait(5), "actual first request missing")
                cancel.set()
                release.set()
                worker.join(6)
                self.assertFalse(worker.is_alive())
            self.assertEqual(seen, ["/first"])
            if kind == "redirect":
                self.assertIsInstance(result[0], ParseCancelled)
            else:
                self.assertEqual(result[0]["code"], "PARSE_CANCELLED")
        finally:
            release.set()
            cancel.set()
            worker.join(6)
            server.shutdown()
            server.server_close()
            server_thread.join(4)

    def test_cdp_cancel_during_public_dns_never_continues_paused_request(self):
        token = threading.Event()
        ws = Mock()
        from parse_cancellation import ParseCancelled
        with patch.object(self.dynamic.websocket, "create_connection", return_value=ws):
            client = self.dynamic._CdpClient("ws://owned-loopback", cancel_event=token)

        def validated(_url):
            token.set()
            return True

        with patch.object(self.web, "_safe_http_url", side_effect=validated):
            with self.assertRaises(ParseCancelled):
                client._handle_event({"method": "Fetch.requestPaused", "params": {
                    "requestId": "owned", "resourceType": "Document",
                    "request": {"url": "https://owned.example.invalid/doc"}}})
        ws.send.assert_not_called()
        with self.assertRaises(ParseCancelled):
            client.call("Page.navigate", {"url": "https://owned.example.invalid/doc"})
        ws.send.assert_not_called()
        client.close()
        ws.close.assert_called_once()

    @unittest.skipUnless(os.name == "posix", "real executable fixture uses POSIX shebang")
    def test_dynamic_owned_process_is_reaped_and_no_second_browser_starts(self):
        with tempfile.TemporaryDirectory(prefix="owned-fake-browser-") as tmp:
            executable = Path(tmp) / "owned-browser"
            executable.write_text(f"#!{sys.executable}\nimport time\ntime.sleep(60)\n", encoding="utf8")
            executable.chmod(0o700)
            token = threading.Event()
            processes = []
            from parse_cancellation import ensure_active

            def cancel_on_start(port, process, *, cancel_event=None):
                processes.append(process)
                self.assertIsNone(process.poll())
                token.set()
                ensure_active(cancel_event)

            with (patch.object(self.web, "_safe_http_url", return_value=True),
                  patch.object(self.dynamic, "_browser_candidates", return_value=[("owned-a", executable), ("owned-b", executable)]),
                  patch.object(self.dynamic, "_wait_page_ws", side_effect=cancel_on_start)):
                result = self.dynamic.parse_dynamic_web_document("https://owned.example.invalid/doc", "none", cancel_event=token)
            self.assertEqual(result["code"], "PARSE_CANCELLED")
            self.assertEqual(len(processes), 1)
            self.assertIsNotNone(processes[0].poll())


if __name__ == "__main__":
    unittest.main(verbosity=2)
