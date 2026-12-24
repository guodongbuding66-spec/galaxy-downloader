#!/usr/bin/env python3
"""Offline synthetic acceptance for scoped, exact-file production smoke."""
import dataclasses
import hashlib
import importlib.util
import io
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
import urllib.error
import urllib.parse

spec = importlib.util.spec_from_file_location(
    "production_smoke", Path(__file__).with_name("local-parser-production-smoke.py")
)
smoke = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = smoke
spec.loader.exec_module(smoke)

BASE = "https://galaxy.example"
BODY = b"synthetic deterministic video-free data" * 4000
SOURCE = "https://example.invalid/approved.bin"
FIXTURE = smoke.Fixture(
    "synthetic", "generic", SOURCE, "video", "/api/web-document",
    source=SOURCE, mime="video/mp4", length=len(BODY),
    sha256=hashlib.sha256(BODY).hexdigest(), check_range=True,
)


class Response(io.BytesIO):
    def __init__(self, body, status=200, headers=None):
        super().__init__(body)
        self.status = status
        self.headers = headers or {}
        self.read_calls = []

    def read(self, amount=-1):
        self.read_calls.append(amount)
        return super().read(amount)


def payload_for(fixture=FIXTURE):
    return {"success": True, "data": {
        "platform": "generic", "url": fixture.url,
        "originDownloadVideoUrl": fixture.source,
        "downloadVideoUrl": "/api/proxy-media?" + urllib.parse.urlencode({"url": fixture.source, "name": "fixture.mp4"}),
    }}


class SmokeContractTests(unittest.TestCase):
    def setUp(self):
        self.forbid_external = patch.object(smoke.OPENER, "open", side_effect=AssertionError("network is forbidden"))
        self.forbid_external.start()
        self.addCleanup(self.forbid_external.stop)

    def test_metadata_only_never_follows_any_returned_file(self):
        for fixture in smoke.FIXTURES[:2]:
            with self.subTest(fixture=fixture.key), patch.object(smoke, "request_json", return_value=(200, {
                "success": True, "data": {"platform": fixture.platform, "downloadVideoUrl": "https://unknown.invalid/movie.mp4"}
            })), patch.object(smoke, "read_approved_file", side_effect=AssertionError("must not read media")) as media:
                result = smoke.probe_fixture(BASE, fixture, 10)
                self.assertEqual(result.state, "METADATA-ONLY")
                self.assertIn("file NOT verified", result.detail)
                media.assert_not_called()

    def test_metadata_explicit_denials_are_not_retried_or_counted_as_pass(self):
        fixture = smoke.FIXTURES[1]
        for status in (401, 403):
            with self.subTest(status=status), patch.object(smoke, "request_json", side_effect=urllib.error.HTTPError(
                BASE, status, "denied", {"content-type": "application/json"}, io.BytesIO(b'{"code":"ACCESS_DENIED"}')
            )), patch.object(smoke, "read_approved_file") as media:
                result = smoke.probe_fixture(BASE, fixture, 10)
                self.assertEqual(result.state, "BLOCKED")
                self.assertFalse(result.passed)
                self.assertFalse(result.retryable)
                media.assert_not_called()
        with patch.object(smoke, "request_json", return_value=(200, {"success": False, "code": "DRM_PROTECTED"})):
            self.assertEqual(smoke.probe_fixture(BASE, fixture, 10).state, "BLOCKED")

    def test_exact_file_sha_size_and_range(self):
        file = Response(BODY, headers={"content-type": FIXTURE.mime, "content-length": str(len(BODY))})
        n = smoke.RANGE_BYTES
        partial = Response(BODY[:n], 206, {"content-type": FIXTURE.mime, "content-length": str(n),
                                            "content-range": f"bytes 0-{n-1}/{len(BODY)}"})
        with patch.object(smoke, "request_json", return_value=(200, payload_for())), patch.object(
            smoke, "request", side_effect=[file, partial]
        ) as req:
            result = smoke.probe_fixture(BASE, FIXTURE, 10)
            self.assertEqual(result.state, "FILE-VERIFIED")
            self.assertTrue(result.passed)
            self.assertEqual(file.read_calls, [len(BODY)+1])
            self.assertEqual(partial.read_calls, [n+1])
            self.assertEqual(req.call_count, 2)
            self.assertEqual(req.call_args.kwargs["Range"], f"bytes=0-{n-1}")

    def test_wrong_file_length_mime_or_hash_cannot_pass(self):
        fixture = dataclasses.replace(FIXTURE, check_range=False)
        cases = [
            Response(BODY, headers={"content-type": fixture.mime, "content-length": str(len(BODY)+1)}),
            Response(BODY, headers={"content-type": "text/html"}),
            Response(b"X" + BODY[1:], headers={"content-type": fixture.mime}),
            Response(BODY + b"X", headers={"content-type": fixture.mime}),
            Response(BODY, 206, headers={"content-type": fixture.mime}),
        ]
        for response in cases:
            with self.subTest(status=response.status, headers=response.headers), patch.object(
                smoke, "request_json", return_value=(200, payload_for(fixture))
            ), patch.object(smoke, "request", return_value=response):
                result = smoke.probe_fixture(BASE, fixture, 10)
                self.assertFalse(result.passed)
                self.assertFalse(result.retryable)
        self.assertEqual(cases[0].read_calls, [])
        self.assertEqual(cases[1].read_calls, [])

    def test_wrong_range_cannot_pass_even_after_complete_sha_match(self):
        file = Response(BODY, headers={"content-type": FIXTURE.mime})
        n = smoke.RANGE_BYTES
        bad_range = Response(BODY[:n], 206, {"content-type": FIXTURE.mime, "content-range": f"bytes 1-{n}/{len(BODY)}"})
        with patch.object(smoke, "request_json", return_value=(200, payload_for())), patch.object(
            smoke, "request", side_effect=[file,bad_range]
        ):
            self.assertEqual(smoke.probe_fixture(BASE, FIXTURE, 10).state, "FAILED")

    def test_unapproved_returned_source_relay_or_duplicates_not_fetched(self):
        for key, value in [
            ("url", "https://example.invalid/other"),
            ("originDownloadVideoUrl", "https://example.invalid/other"),
            ("downloadVideoUrl", "https://external.invalid/api/proxy-media?url="+SOURCE),
            ("downloadVideoUrl", "/api/proxy-media?url="+SOURCE+"&url=https://example.invalid/other"),
            ("downloadVideoUrl", "/api/unexpected?url="+SOURCE),
            ("downloadVideoUrl", "/api/proxy-media?url=https://example.invalid/other"),
        ]:
            payload = payload_for()
            payload["data"][key] = value
            with self.subTest(key=key, value=value), patch.object(smoke, "request_json", return_value=(200,payload)), patch.object(
                smoke, "read_approved_file"
            ) as media:
                self.assertEqual(smoke.probe_fixture(BASE, FIXTURE, 10).state, "FAILED")
                media.assert_not_called()

    def test_approved_podcast_identity_and_photo_originals_no_arbitrary_redirects(self):
        apple = smoke.FIXTURES[2]
        commons = smoke.Fixture("synthetic-photo", "generic", "https://example.invalid/page", "image",
                                "/api/web-document", source="https://example.invalid/photo.jpg",
                                mime="image/jpeg", length=17, sha256="0"*64)
        data = {"platform": apple.platform, "url": apple.url, "currentEpisodeId": apple.episode_id,
                "originDownloadAudioUrl": apple.metadata_origin,
                "downloadAudioUrl": "/api/local-media?"+urllib.parse.urlencode({
                    "platform": "apple_podcasts", "source": apple.url, "episodeId": apple.episode_id,
                })}
        with self.assertRaises(ValueError):
            smoke.approved_relay(BASE, apple, data)
        with patch.object(smoke, "request_json", return_value=(200, {"success": True, "data": data})), patch.object(
            smoke, "read_approved_file", side_effect=AssertionError("podcast relay must not fetch media")
        ) as media:
            self.assertEqual(smoke.probe_fixture(BASE, apple, 10).state, "METADATA-ONLY")
            data["currentEpisodeId"] = "999"
            self.assertEqual(smoke.probe_fixture(BASE, apple, 10).state, "FAILED")
            data["currentEpisodeId"] = apple.episode_id
            data["originDownloadAudioUrl"] = "https://unknown.invalid/unverified.mp3"
            self.assertEqual(smoke.probe_fixture(BASE, apple, 10).state, "FAILED")
            media.assert_not_called()
        photo = {"url": commons.url, "images": [{"url": commons.source, "downloadUrl": commons.source}]}
        good = smoke.approved_relay(BASE, commons, photo)
        self.assertIn("exact=1", good)
        photo["images"][0]["downloadUrl"] = "https://unknown.invalid/untrusted.jpg"
        with self.assertRaises(ValueError):
            smoke.approved_relay(BASE, commons, photo)
        self.assertIsNone(smoke.NoRedirect().redirect_request(None,None,302,"redirect",{}, "https://unknown.invalid/file"))

    def test_transient_scope_and_nonpassing_access_error(self):
        for status, retryable in [(503, True), (408, True), (429, False), (403, False), (404, False)]:
            with self.subTest(status=status):
                exc = urllib.error.HTTPError(BASE, status, "error", {}, io.BytesIO(b""))
                result = smoke.http_failure(exc, "metadata")
                self.assertEqual(result.retryable, retryable)
                self.assertFalse(result.passed)

    def test_fixture_contract_is_scoped_and_old_dj_sample_removed(self):
        self.assertEqual(len(smoke.FIXTURES), 3)
        self.assertEqual(sum(f.full_file for f in smoke.FIXTURES), 0)
        self.assertTrue(all(f.parse_path in {"/api/local-parse", "/api/vimeo-native"} for f in smoke.FIXTURES))
        self.assertFalse(any("urbana-podcast" in f.url for f in smoke.FIXTURES))
        with patch.object(smoke, "FIXTURES", (FIXTURE,)), patch.object(sys, "argv", ["smoke"]), patch.object(
            smoke, "run_once", side_effect=AssertionError("must not run a live file")
        ):
            with self.assertRaisesRegex(RuntimeError, "metadata-only"):
                smoke.main()

    def test_request_json_validates_status_and_mime_before_reading(self):
        for status, mime in [(200, "video/mp4"), (200,"text/html"), (200,""), (302,"application/json"), (206,"application/json")]:
            response = Response(b"not metadata", status, {"content-type": mime})
            with self.subTest(status=status,mime=mime), patch.object(smoke, "request", return_value=response):
                if status == 200:
                    with self.assertRaisesRegex(RuntimeError, "not JSON"):
                        smoke.request_json(BASE, 10)
                else:
                    self.assertEqual(smoke.request_json(BASE, 10), (status,None))
                self.assertEqual(response.read_calls, [])
        good = Response(b'{"success":true}', headers={"content-type":"application/json; charset=utf-8"})
        with patch.object(smoke, "request", return_value=good):
            self.assertEqual(smoke.request_json(BASE, 10), (200,{"success":True}))
            self.assertEqual(good.read_calls,[smoke.MAX_JSON_BYTES+1])

    def test_redirect_and_denial_error_bodies_never_read(self):
        for status in (301,302,307,308,401,403):
            body = Response(b'{"code":"ACCESS_DENIED"}')
            exc = urllib.error.HTTPError(BASE,status,"error",{"content-type":"application/json"},body)
            result = smoke.http_failure(exc,"metadata")
            self.assertFalse(result.passed)
            self.assertFalse(result.retryable)
            self.assertEqual(body.read_calls, [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
