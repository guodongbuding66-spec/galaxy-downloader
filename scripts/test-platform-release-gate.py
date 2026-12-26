from __future__ import annotations

import sys
import unittest
import os
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from platform_release_gate import (  # noqa: E402
    CRITICAL_PLATFORMS,
    EXPECTED_PLATFORM_COUNT,
    evaluate_report,
    expected_platforms,
    _load_smoke_module,
)


def passing_row(platform: str) -> dict[str, object]:
    return {
        "platform": platform,
        "status": "PASS",
        "fixture_url": f"https://fixtures.example/{platform}",
        "fixture_media": ["video"],
        "parse": {"ok": True, "status": 200, "kind": "json"},
        "video": {"ok": True, "status": 206, "kind": "iso-bmff", "bytes_read": 512},
        "audio": None,
        "cover": None,
        "subtitle": None,
    }


class PlatformReleaseGateTests(unittest.TestCase):
    def setUp(self) -> None:
        self.platforms = expected_platforms()
        self.assertEqual(len(self.platforms), EXPECTED_PLATFORM_COUNT)
        self.assertTrue(CRITICAL_PLATFORMS.issubset(self.platforms))

    def report(self) -> dict[str, object]:
        return {"results": [passing_row(platform) for platform in self.platforms]}

    def test_all_33_pass(self) -> None:
        self.assertEqual(evaluate_report(self.report(), self.platforms), [])

    def test_partial_skip_and_fail_are_blocking(self) -> None:
        for status in ("PARTIAL", "SKIP", "FAIL"):
            payload = self.report()
            payload["results"][0]["status"] = status  # type: ignore[index]
            problems = evaluate_report(payload, self.platforms)
            self.assertTrue(any(status in problem for problem in problems))

    def test_missing_duplicate_and_extra_rows_are_blocking(self) -> None:
        payload = self.report()
        rows = payload["results"]  # type: ignore[assignment]
        rows.pop()  # type: ignore[union-attr]
        rows.append(dict(rows[0]))  # type: ignore[index,union-attr]
        rows.append(passing_row("unexpected"))  # type: ignore[union-attr]
        problems = evaluate_report(payload, self.platforms)
        self.assertTrue(any("duplicate" in problem for problem in problems))
        self.assertTrue(any("missing" in problem for problem in problems))
        self.assertTrue(any("unexpected" in problem for problem in problems))

    def test_pass_without_live_fixture_or_resource_probe_is_blocking(self) -> None:
        payload = self.report()
        row = payload["results"][0]  # type: ignore[index]
        row["fixture_url"] = "fixture-id-only"  # type: ignore[index]
        row["video"] = None  # type: ignore[index]
        problems = evaluate_report(payload, self.platforms)
        self.assertTrue(any("live HTTP(S) fixture" in problem for problem in problems))
        self.assertTrue(any("real primary media prefix" in problem for problem in problems))

    def test_cover_only_and_html_cannot_pass(self) -> None:
        for probe in (None, {"ok": True, "status": 200, "kind": "image", "bytes_read": 200},
                      {"ok": True, "status": 200, "kind": "iso-bmff", "bytes_read": 0}):
            payload = self.report()
            row = payload["results"][0]
            row["video"] = probe
            row["cover"] = {"ok": True, "status": 200, "kind": "image", "bytes_read": 1024}
            self.assertTrue(any("primary media prefix" in problem for problem in evaluate_report(payload, self.platforms)))

    def test_dual_declared_video_only_is_not_pass(self) -> None:
        payload = self.report()
        payload["results"][0]["fixture_media"] = ["video", "audio"]
        self.assertTrue(any("every declared type" in problem for problem in evaluate_report(payload, self.platforms)))

    def test_vimeo_and_dailymotion_are_explicit_critical_gates(self) -> None:
        for critical in CRITICAL_PLATFORMS:
            payload = self.report()
            for row in payload["results"]:  # type: ignore[union-attr]
                if row["platform"] == critical:
                    row["status"] = "FAIL"
            problems = evaluate_report(payload, self.platforms)
            self.assertTrue(any(f"critical platform did not pass: {critical}" in problem for problem in problems))


class PlatformSmokeEvidenceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.smoke = _load_smoke_module()

    def test_default_never_discovers_arbitrary_extractor_fixtures(self) -> None:
        with patch.dict(os.environ, {"PLATFORM_SMOKE_FIXTURES_JSON": ""}), patch.object(
            self.smoke, "discover_yt_dlp_candidates", side_effect=AssertionError("must not discover")
        ):
            fixtures = self.smoke.build_fixture_candidates()
        self.assertEqual([k for k, v in fixtures.items() if v], ["generic"])
        self.assertEqual(fixtures["generic"][0].media, ("video",))
        self.assertIn("/cc0-videos/flower.mp4", fixtures["generic"][0].url)

    def test_only_reviewed_nonmusical_manifest_entries(self) -> None:
        reviewed = {"url": "https://example.invalid/approved", "rights": "user-owned",
                    "content": "non-musical", "media": ["video"]}
        with patch.dict(os.environ, {"PLATFORM_SMOKE_FIXTURES_JSON": json.dumps({
            "youtube": "https://example.invalid/unknown",
            "vimeo": [{**reviewed, "rights": "unknown"}, reviewed],
            "douyin": {**reviewed, "content": "music"},
        })}):
            fixtures = self.smoke.build_fixture_candidates()
        self.assertFalse(fixtures["youtube"])
        self.assertFalse(fixtures["douyin"])
        self.assertEqual(len(fixtures["vimeo"]), 1)
        self.assertEqual(fixtures["vimeo"][0].source, "reviewed-override")

    def test_actual_loopback_media_prefix_and_denial_stop(self) -> None:
        # Real bounded HTTP response handling; controlled, self-created silent
        # fixture. This integration deliberately never contacts any public site.
        smoke = self.smoke
        clip = (ROOT / "fixtures" / "preview-silent.webm").read_bytes()
        calls: list[str] = []
        mode = {"value": "valid"}
        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                endpoint = self.path.split("?")[0]
                calls.append(endpoint)
                if endpoint == "/api/parse":
                    status, mime, body = 200, "application/json", b'{"success":true,"data":{"kind":"video"}}'
                    if mode["value"] == "hls-wrapped":
                        body = b'{"success":true,"data":{"kind":"video","videoAudioMode":"separate","downloadAudioUrl":"https://fixture.invalid/audio"}}'
                    if mode["value"] in ("parse-denied", "parse-denied-400"):
                        if mode["value"] == "parse-denied-400":
                            status = 400
                        body = b'{"success":true,"data":{"details":{"upstreamStatus":"403 "}}}'
                elif endpoint == "/api/download":
                    status, mime, body = 200, "video/webm", clip
                    if mode["value"] == "html":
                        status, mime, body = 200, "text/html", b"<html>not media</html>"
                    elif mode["value"] == "denied":
                        status, mime, body = 403, "text/html", b"<html>denied</html>"
                    elif mode["value"] == "hls-wrapped":
                        status, mime, body = 200, "application/vnd.apple.mpegurl", b"#EXTM3U\n/refused-segment\n"
                    elif mode["value"] == "wrapped":
                        status, mime, body = 200, "application/json", json.dumps({
                            "success": True, "data": {"details": {"upstreamStatus":403},
                                                       "url": origin + "/unexpected"}}).encode()
                elif endpoint == "/refused-segment":
                    status, mime, body = 200, "application/json", b'{"code":" RATE_LIMITED "}'
                else:
                    status, mime, body = 200, "video/webm", clip
                self.send_response(status)
                self.send_header("Content-Type", mime)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            def log_message(self, *_args):
                pass
        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        origin = f"http://127.0.0.1:{server.server_port}"
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        fixture = smoke.FixtureCandidate("https://fixture.invalid/silent", "fixture", media=("video",))
        try:
            for value, expected, requested in (
                ("valid", "PASS", ["/api/parse", "/api/download"]),
                ("html", "FAIL", ["/api/parse", "/api/download"]),
                ("denied", "FAIL", ["/api/parse", "/api/download"]),
                ("wrapped", "FAIL", ["/api/parse", "/api/download"]),
                ("parse-denied", "FAIL", ["/api/parse"]),
                ("parse-denied-400", "FAIL", ["/api/parse"]),
                ("hls-wrapped", "FAIL", ["/api/parse", "/api/download", "/refused-segment"]),
            ):
                calls.clear()
                mode["value"] = value
                candidate = smoke.FixtureCandidate(fixture.url, fixture.source, media=("video", "audio")) if value == "hls-wrapped" else fixture
                result = smoke.run_platform("generic", [candidate, candidate], origin, 3)
                self.assertEqual(result.status, expected, value)
                self.assertEqual(calls, requested, value)
                if value in ("wrapped", "hls-wrapped"):
                    self.assertEqual(result.video.status, 200)
                    self.assertEqual(result.video.kind, "refused")
                if value in ("parse-denied", "parse-denied-400"):
                    self.assertEqual(result.parse.status, 400 if value.endswith("400") else 200)
                    self.assertEqual(result.parse.kind, "refused")
                if value == "valid":
                    self.assertEqual(result.video.kind, "webm")
                    self.assertEqual(result.video.bytes_read, len(clip))
        finally:
            server.shutdown()
            server.server_close()
            thread.join(2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
