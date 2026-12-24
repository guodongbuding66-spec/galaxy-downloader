"""Verify authorized fixture scoping and smoke report semantics without network."""
from __future__ import annotations

import importlib.util
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from contextlib import redirect_stdout
from urllib.parse import parse_qs, urlsplit
from unittest.mock import patch

spec = importlib.util.spec_from_file_location("container_live_smoke", Path(__file__).with_name("container-live-smoke.py"))
smoke = importlib.util.module_from_spec(spec)
spec.loader.exec_module(smoke)


class Response:
    status = 200

    def __init__(self, body, mime, length=None):
        self.body = body
        self.headers = {"content-type": mime, "Content-Length": str(len(body) if length is None else length)}

    def read(self, n):
        return self.body[:n]

    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass


# These are deliberately inert test bytes, not an actual audio/video recording.
MP4_HEADER_FIXTURE = b"\x00\x00\x00\x18ftyp" + b"\x00" * 2048


class SmokeTests(unittest.TestCase):
    def test_only_known_cc0_fixture_is_requested_and_other_platforms_are_untested(self):
        requested = []

        def fake_http(request, **_):
            url = urlsplit(request.full_url)
            self.assertEqual((url.scheme, url.netloc), ("http", "127.0.0.1:8080"))
            source = parse_qs(url.query)["url"]
            self.assertEqual(source, ["https://interactive-examples.mdn.mozilla.net/media/cc0-videos/flower.mp4"])
            requested.append(url.path)
            if url.path == "/api/parse":
                return Response(json.dumps({"success": True, "data": {
                    "platform": "generic", "kind": "video",
                    "downloadVideoUrl": "/api/download?url=" + source[0],
                    "qualityOptions": [{"quality": "best"}],
                }}).encode(), "application/json")
            if url.path == "/api/download":
                return Response(MP4_HEADER_FIXTURE, "video/mp4")
            self.fail(f"Unexpected path {url.path}")

        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {
            "GALAXY_SMOKE_TINY_DOWNLOAD_URL": "https://example.invalid/not-an-authorized-fixture"
        }), patch.object(smoke, "API_BASE", "http://127.0.0.1:8080"), patch.object(
            smoke, "OUTPUT_DIR", Path(tmp)
        ), patch.object(smoke.urllib.request, "urlopen", side_effect=fake_http), redirect_stdout(io.StringIO()):
            self.assertEqual(smoke.main(), 0)
            report = json.loads((Path(tmp) / "container-live-smoke.json").read_text())
            markdown = (Path(tmp) / "container-live-smoke.md").read_text()
        self.assertEqual(requested, ["/api/parse", "/api/download"])
        self.assertEqual(report["fixture"]["license"], "CC0")
        self.assertTrue(report["downloadE2E"]["ok"])
        for platform, result in report["platforms"].items():
            self.assertEqual(result["status"], "NOT_TESTED")
            self.assertEqual(result["attempts"], [])
            self.assertTrue(result["apiParse"]["skipped"])
            self.assertIn(f"| {platform} | **NOT_TESTED**", markdown)

    def test_empty_parse_data_is_not_a_pass(self):
        response = Response(b'{"success": true, "data": {}}', "application/json")
        with patch.object(smoke.urllib.request, "urlopen", return_value=response):
            self.assertFalse(smoke.api_parse_probe(smoke.TINY_DOWNLOAD_FIXTURE)["ok"])

    def test_reject_fake_media_and_truncated_full_file(self):
        cases = [
            Response(b"<html>" + b"x" * 2048, "text/html"),
            Response(b"not mp4" + b"x" * 2048, "video/mp4"),
            Response(MP4_HEADER_FIXTURE, "video/mp4", length=len(MP4_HEADER_FIXTURE) + 1),
            Response(MP4_HEADER_FIXTURE, "application/json"),
        ]
        cases.append(Response(MP4_HEADER_FIXTURE, "video/mp4"))
        cases[-1].status = 206
        for response in cases:
            with self.subTest(response=response), patch.object(smoke.urllib.request, "urlopen", return_value=response):
                self.assertFalse(smoke.tiny_download_probe()["ok"])

    def test_failed_generic_download_is_not_a_successful_script(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(smoke, "OUTPUT_DIR", Path(tmp)), patch.object(
            smoke, "api_parse_probe", return_value={"ok": True}
        ), patch.object(smoke, "tiny_download_probe", return_value={"ok": False}), redirect_stdout(io.StringIO()):
            self.assertEqual(smoke.main(), 1)
            self.assertIn("Tiny generic media: **FAIL**", (Path(tmp) / "container-live-smoke.md").read_text())


if __name__ == "__main__":
    unittest.main()
