"""Actual owned parser subprocesses and loopback HTTP boundary regression.

The process fixture merely records argv; --cookies-from-browser is never
executed against a real browser. Synthetic header test values are not
credentials. The only network traffic is the owned local HTTP server.
"""
from __future__ import annotations

import http.client
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "local-engine"), str(ROOT / "scripts")]
from native_test_runtime import isolated_runtime
from parse_cancellation import ParseCancelled, open_parse_response


class SourceBoundary(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.runtime = tempfile.TemporaryDirectory(prefix="owned-source-boundary-")
        cls.environment = patch.dict(os.environ, {
            **isolated_runtime(Path(cls.runtime.name) / "runtime"),
            "no_proxy": "127.0.0.1,localhost", "NO_PROXY": "127.0.0.1,localhost",
            "http_proxy": "http://127.0.0.1:9", "https_proxy": "http://127.0.0.1:9",
            "HTTP_PROXY": "http://127.0.0.1:9", "HTTPS_PROXY": "http://127.0.0.1:9",
            "ALL_PROXY": "http://127.0.0.1:9",
        })
        cls.environment.start()
        import entrypoint, bridge, web_document, home_depot_direct, home_depot_policy
        cls.entrypoint, cls.bridge, cls.web = entrypoint, bridge, web_document
        cls.direct, cls.product = home_depot_direct, home_depot_policy
        cls.owned = Path(cls.runtime.name)
        cls.argv_file = cls.owned / "owned-parser-argv.jsonl"
        cls.executable = cls.owned / "owned-parser"
        cls.executable.write_text(
            f"#!{sys.executable}\n"
            "import os, sys, json, pathlib, time\n"
            f"with pathlib.Path({str(cls.argv_file)!r}).open('a') as handle:"
            " handle.write(json.dumps(sys.argv[1:])+'\\n')\n"
            "mode=os.environ['GALAXY_OWNED_PARSER_MODE']\n"
            "if mode=='timeout': time.sleep(60)\n"
            "if '--cookies-from-browser' in sys.argv:"
            " print(json.dumps({'title':'Owned parser result','formats':[]})); raise SystemExit(0)\n"
            "if mode=='login': print('ERROR: login required',file=sys.stderr)\n"
            "else: print('ERROR: HTTP Error '+mode+': Authentication service temporarily unavailable',file=sys.stderr)\n"
            "raise SystemExit(1)\n", encoding="utf-8",
        )
        if os.name == "posix":
            cls.executable.chmod(0o700)

    @classmethod
    def tearDownClass(cls):
        cls.environment.stop()
        cls.runtime.cleanup()

    def setUp(self):
        self.requests = []
        self.release = threading.Event()
        self.header_entered = threading.Event()
        self.body_entered = threading.Event()
        test = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_args):
                pass

            def do_POST(self):
                self.rfile.read(int(self.headers.get("Content-Length", "0")))
                self.respond()

            def do_GET(self):
                self.respond()

            def respond(self):
                test.requests.append((self.path, self.headers.get("Cookie")))
                if self.path in {"/cross", "/same", "/private", "/credential"}:
                    targets = {
                        "/cross": f"http://localhost:{test.server.server_port}/landing",
                        "/same": test.origin + "/landing",
                        "/private": test.origin + "/blocked",
                        "/credential": f"http://owned:synthetic@localhost:{test.server.server_port}/landing",
                    }
                    self.send_response(302)
                    self.send_header("Location", targets[self.path])
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                if self.path.startswith("/status/"):
                    self.send_response(int(self.path.rsplit("/", 1)[-1]))
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                if self.path == "/landing":
                    body = b"<html><body>Owned test document</body></html>"
                elif self.path == "/challenge":
                    body = b"<html><body>Verify you are human (owned test fixture)</body></html>"
                else:
                    body = None
                if body is not None:
                    self.send_response(200)
                    self.send_header("Content-Type", "text/html")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                    return
                if self.path == "/slow-header":
                    self.connection.sendall(b"HTTP/1.1 200 OK\r\nX-Owned-Slow: ")
                    test.header_entered.set()
                elif self.path in {"/slow-body", "/direct-slow"}:
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json" if self.path == "/direct-slow" else "text/html")
                    self.send_header("Content-Length", "4096")
                    self.end_headers()
                else:
                    raise AssertionError("unexpected local request: " + self.path)
                # Continuous bytes arrive long before an idle socket timeout.
                for _ in range(2000):
                    try:
                        self.wfile.write(b"x")
                        self.wfile.flush()
                    except OSError:
                        return
                    if test.release.wait(.04):
                        return

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server_thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.server_thread.start()
        self.origin = f"http://127.0.0.1:{self.server.server_port}"
        self.product_source = "https://www.homedepot.com/p/owned-fixture/700380885"
        self.media_source = "https://owned.example.invalid/media"
        self.argv_file.unlink(missing_ok=True)

    def tearDown(self):
        self.release.set()
        self.server.shutdown()
        self.server.server_close()
        self.server_thread.join(2)

    def allowed(self, url):
        return (
            url in {self.product_source, self.media_source, f"http://localhost:{self.server.server_port}/landing",
                    f"http://owned:synthetic@localhost:{self.server.server_port}/landing"}
            or (url.startswith(self.origin + "/") and url != self.origin + "/blocked")
        )

    def argv(self):
        return [json.loads(line) for line in self.argv_file.read_text().splitlines()]

    @unittest.skipUnless(os.name == "posix", "owned executable uses POSIX shebang")
    def test_real_parser_500_429_403_never_admit_login_or_document_fallback(self):
        e, b = self.entrypoint, self.bridge
        for status, code in (("500", "SERVICE_UNAVAILABLE"), ("429", "RATE_LIMITED"), ("403", "ACCESS_DENIED"),
                             ("404", "NOT_FOUND"), ("410", "NOT_FOUND"), ("451", "CONTENT_RESTRICTED")):
            with self.subTest(status=status):
                self.argv_file.unlink(missing_ok=True)
                with (patch.dict(os.environ, {"GALAXY_OWNED_PARSER_MODE": status}),
                      patch.object(b, "_yt_dlp_path", return_value=self.executable),
                      patch.object(b, "_valid_source_url", side_effect=self.allowed),
                      patch.object(e, "is_public_http_url", side_effect=self.allowed),
                      patch.object(e, "prefer_media_first", return_value=True),
                      patch.object(e, "parse_web_document") as static,
                      patch.object(e, "parse_dynamic_web_document") as dynamic):
                    result = e._hybrid_parse(self.media_source, "edge", cancel_event=threading.Event())
                self.assertEqual(result["code"], code)
                self.assertFalse(result["success"])
                self.assertEqual(len(self.argv()), 1)
                self.assertNotIn("--cookies-from-browser", self.argv()[0])
                static.assert_not_called()
                dynamic.assert_not_called()
                self.assertEqual(self.requests, [])

    @unittest.skipUnless(os.name == "posix", "owned executable uses POSIX shebang")
    def test_real_subprocess_timeout_is_not_document_or_login_admission(self):
        e, b = self.entrypoint, self.bridge
        with (patch.dict(os.environ, {"GALAXY_OWNED_PARSER_MODE": "timeout"}),
              patch.object(b, "_yt_dlp_path", return_value=self.executable),
              patch.object(b, "_valid_source_url", side_effect=self.allowed),
              patch.object(b, "LOCAL_PARSE_TIMEOUT_SECONDS", .25),
              patch.object(e, "is_public_http_url", side_effect=self.allowed),
              patch.object(e, "prefer_media_first", return_value=True),
              patch.object(e, "parse_web_document") as static,
              patch.object(e, "parse_dynamic_web_document") as dynamic):
            result = e._hybrid_parse(self.media_source, "edge", cancel_event=threading.Event())
        self.assertEqual(result["code"], "SERVICE_UNAVAILABLE")
        self.assertEqual(result["status"], 504)
        self.assertEqual(len(self.argv()), 1)
        self.assertNotIn("--cookies-from-browser", self.argv()[0])
        static.assert_not_called()
        dynamic.assert_not_called()

    @unittest.skipUnless(os.name == "posix", "owned executable uses POSIX shebang")
    def test_real_explicit_login_contract_not_removed(self):
        e, b = self.entrypoint, self.bridge
        for browser in ("none", "edge"):
            self.argv_file.unlink(missing_ok=True)
            with (patch.dict(os.environ, {"GALAXY_OWNED_PARSER_MODE": "login"}),
                  patch.object(b, "_yt_dlp_path", return_value=self.executable),
                  patch.object(b, "_valid_source_url", side_effect=self.allowed)):
                result = e._original_media_parse(self.media_source, browser, cancel_event=threading.Event())
            attempts = self.argv()
            self.assertNotIn("--cookies-from-browser", attempts[0])
            if browser == "none":
                self.assertEqual(result["code"], "AUTH_REQUIRED")
                self.assertEqual(len(attempts), 1)
            else:
                self.assertTrue(result["success"])
                self.assertEqual(len(attempts), 2)
                index = attempts[1].index("--cookies-from-browser")
                self.assertEqual(attempts[1][index+1], browser)

    def test_actual_static_transport_denials_are_terminal(self):
        e, web = self.entrypoint, self.web
        cases = (("/status/500", "SERVICE_UNAVAILABLE"), ("/status/429", "RATE_LIMITED"),
                 ("/status/403", "ACCESS_DENIED"), ("/status/401", "AUTH_REQUIRED"),
                 ("/status/404", "NOT_FOUND"), ("/status/410", "NOT_FOUND"),
                 ("/status/451", "CONTENT_RESTRICTED"),
                 ("/challenge", "AUTH_REQUIRED"), ("/private", "ACCESS_DENIED"),
                 ("/credential", "ACCESS_DENIED"))
        for path, code in cases:
            with self.subTest(path=path):
                self.requests.clear()
                with (patch.object(e, "is_public_http_url", side_effect=self.allowed),
                      patch.object(web, "_safe_http_url", side_effect=self.allowed),
                      patch.object(e, "prefer_media_first", return_value=False),
                      patch.object(e, "parse_dynamic_web_document") as dynamic,
                      patch.object(e, "_original_media_parse") as media):
                    result = e._hybrid_parse(self.origin + path, "none", cancel_event=threading.Event())
                self.assertEqual(result["code"], code)
                self.assertEqual(self.requests, [(path, None)])
                dynamic.assert_not_called()
                media.assert_not_called()

    def test_actual_same_origin_cookie_retained_cross_origin_stripped_with_and_without_token(self):
        for token in (None, threading.Event()):
            for path, expected in (("/same", "owned-fixture=synthetic"), ("/cross", None)):
                with self.subTest(path=path, interactive=token is not None):
                    self.requests.clear()
                    with (patch.object(self.web, "_safe_http_url", side_effect=self.allowed),
                          patch.object(self.web, "_browser_cookie_header", return_value="owned-fixture=synthetic")):
                        body, _final = self.web._fetch_html(self.origin + path, "edge", cancel_event=token)
                    self.assertIn("Owned test document", body)
                    self.assertEqual(self.requests, [(path, "owned-fixture=synthetic"), ("/landing", expected)])

    def test_credentialed_redirect_refused_even_if_url_validator_is_permissive(self):
        request = urllib.request.Request("https://owned.example.invalid/start")
        with patch.object(self.web, "_safe_http_url", return_value=True) as validate:
            with self.assertRaises(self.web.DocumentAccessError):
                self.web._SafeRedirectHandler().redirect_request(
                    request, None, 302, "redirect", {}, "https://owned:synthetic@other.example.invalid/landing")
            validate.assert_not_called()
        self.assertEqual(self.requests, [])

    def test_https_downgrade_denied_before_following(self):
        request = urllib.request.Request("https://owned.example.invalid/start",
                                         headers={"Cookie": "owned-fixture=synthetic"})
        with patch.object(self.web, "_safe_http_url", return_value=True):
            with self.assertRaises(self.web.DocumentAccessError):
                self.web._SafeRedirectHandler().redirect_request(
                    request, None, 302, "redirect", {}, "http://owned.example.invalid/landing")
        self.assertEqual(self.requests, [])

    def _slow_boundary(self, mode, direct=False):
        self.requests.clear()
        self.release.clear()
        self.header_entered.clear()
        self.body_entered.clear()
        token, result = threading.Event(), []
        e, web = self.entrypoint, self.web
        target = self.origin + ("/direct-slow" if direct else "/slow-" + mode)
        native_read = http.client.HTTPResponse.read
        read_size = self.direct._MAX_RESPONSE_BYTES + 1 if direct else web.MAX_HTML_BYTES + 1

        def traced_read(response, *args, **kwargs):
            if args and args[0] == read_size:
                self.body_entered.set()
            return native_read(response, *args, **kwargs)

        def worker():
            if direct:
                result.append(self.direct.parse_home_depot_direct(self.product_source, "none", cancel_event=token))
            else:
                result.append(e._hybrid_parse(target, "none", cancel_event=token))

        thread = threading.Thread(target=worker)
        try:
            with (patch.object(e, "is_public_http_url", side_effect=self.allowed),
                  patch.object(web, "_safe_http_url", side_effect=self.allowed),
                  patch.object(e, "prefer_media_first", return_value=False),
                  patch.object(e, "parse_dynamic_web_document") as dynamic,
                  patch.object(e, "_original_media_parse") as media,
                  patch.object(self.direct, "_ENDPOINTS", (target, self.origin + "/status/200")),
                  patch.object(http.client.HTTPResponse, "read", traced_read)):
                thread.start()
                self.assertTrue((self.header_entered if mode == "header" else self.body_entered).wait(3))
                time.sleep(.08)
                begin = time.monotonic()
                token.set()
                thread.join(1.2)
                self.assertFalse(thread.is_alive(), "actual drip response did not release worker")
                self.assertLess(time.monotonic() - begin, 1.2)
                self.assertEqual(result[0]["code"], "PARSE_CANCELLED")
                dynamic.assert_not_called()
                media.assert_not_called()
                self.assertEqual(len(self.requests), 1)
        finally:
            self.release.set()
            token.set()
            thread.join(4)

    def test_actual_cancel_during_unfinished_headers_and_body(self):
        for mode in ("header", "body"):
            with self.subTest(mode=mode):
                self._slow_boundary(mode)
                time.sleep(.08)

    def test_actual_direct_graphql_slow_body_cancel(self):
        self._slow_boundary("body", direct=True)

    def test_actual_header_and_body_total_deadline_with_no_cancel(self):
        for path in ("/slow-header", "/slow-body"):
            with self.subTest(path=path):
                self.release.clear()
                begin = time.monotonic()
                token = threading.Event()
                with self.assertRaises(TimeoutError):
                    with open_parse_response(
                        urllib.request.Request(self.origin + path),
                        self.web._SafeRedirectHandler(), timeout=.25, cancel_event=token,
                    ) as response:
                        response.read(4096)
                self.assertLess(time.monotonic() - begin, 1.5)
                self.assertFalse(token.is_set(), "deadline is not a user cancellation")
                self.release.set()
                time.sleep(.08)

    def test_actual_direct_5xx_429_403_have_no_second_endpoint_or_graphql_browser(self):
        for status, expected in ((503, "SERVICE_UNAVAILABLE"), (429, "RATE_LIMITED"), (403, "ACCESS_DENIED"),
                                 (404, "NOT_FOUND"), (410, "NOT_FOUND"), (451, "CONTENT_RESTRICTED")):
            with self.subTest(status=status):
                self.requests.clear()
                path = f"/status/{status}"
                with (patch.object(self.web, "_safe_http_url", side_effect=self.allowed),
                      patch.object(self.direct, "_ENDPOINTS", (self.origin + path, self.origin + "/status/200")),
                      patch.object(self.product, "parse_home_depot_graphql") as dynamic):
                    result = self.entrypoint.parse_web_document(self.product_source, "edge", cancel_event=threading.Event())
                self.assertEqual(result["code"], expected)
                self.assertEqual(self.requests, [(path, None)])
                dynamic.assert_not_called()

    def test_actual_direct_401_only_admits_explicit_login_boundary(self):
        for browser in ("none", "edge"):
            self.requests.clear()
            with (patch.object(self.web, "_safe_http_url", side_effect=self.allowed),
                  patch.object(self.direct, "_ENDPOINTS", (self.origin + "/status/401", self.origin + "/status/200")),
                  patch.object(self.product, "parse_home_depot_graphql",
                               return_value={"success": True, "data": {"title": "owned explicit login boundary"}}) as dynamic):
                result = self.entrypoint.parse_web_document(self.product_source, browser, cancel_event=threading.Event())
            self.assertEqual(self.requests, [("/status/401", None)])
            if browser == "none":
                self.assertEqual(result["code"], "AUTH_REQUIRED")
                dynamic.assert_not_called()
            else:
                self.assertTrue(result["success"])
                dynamic.assert_called_once()


if __name__ == "__main__":
    unittest.main(verbosity=2)
