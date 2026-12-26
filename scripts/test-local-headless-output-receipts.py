"""Real headless HTTP, yt-dlp final receipts, FFmpeg and course tracking.

Every asset is generated here (including silent audio). Only the listed
loopback URLs are admitted by the fixture hook; the real URL policy remains
in place for everything else. Never read actual account/browser data.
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
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "local-engine"))
from yt_dlp import YoutubeDL
from yt_dlp.extractor.common import InfoExtractor
import headless_service as hs
from headless_course_metadata_tracking import install_headless_course_metadata_tracking, tracked_course_metadata
from headless_output_tracking import install_headless_output_tracking, new_output_tracking_id, tracked_output_paths
from url_policy import validated_public_http_url


TOKEN = "owned-headless-receipt-fixture"


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def state(root: Path) -> dict[str, str]:
    return {p.name: sha(p) for p in root.iterdir() if p.is_file() and not p.is_symlink()}


def api(base: str, path: str, payload: dict | None = None) -> tuple[int, dict]:
    headers = {"Authorization": "Bearer " + TOKEN}
    if payload is not None:
        headers["Content-Type"] = "application/json"
    request = Request(base + path, data=json.dumps(payload).encode() if payload is not None else None, headers=headers)
    try:
        with urlopen(request, timeout=8) as response:
            return response.status, json.load(response)
    except HTTPError as exc:
        with exc:
            return exc.code, json.load(exc)


def run(report_path: Path) -> None:
    os.environ.update({
        "HTTP_PROXY": "http://127.0.0.1:9", "HTTPS_PROXY": "http://127.0.0.1:9",
        "ALL_PROXY": "http://127.0.0.1:9", "NO_PROXY": "127.0.0.1,localhost",
        "http_proxy": "http://127.0.0.1:9", "https_proxy": "http://127.0.0.1:9",
        "no_proxy": "127.0.0.1,localhost",
    })
    ffmpeg, ffprobe = shutil.which("ffmpeg"), shutil.which("ffprobe")
    assert ffmpeg and ffprobe
    install_headless_output_tracking()
    install_headless_course_metadata_tracking()
    with tempfile.TemporaryDirectory(prefix="galaxy-owned-headless-receipts-") as tmp:
        folder = Path(tmp).resolve()
        downloads, assets = folder / "downloads", folder / "assets"
        downloads.mkdir()
        assets.mkdir()

        def make(name: str, *args: str) -> Path:
            path = assets / name
            subprocess.run([ffmpeg, "-nostdin", "-hide_banner", "-loglevel", "error",
                            *args, "-y", str(path)], check=True, timeout=20)
            return path

        video = make("video.mp4", "-f", "lavfi", "-i", "testsrc2=size=112x80:rate=8",
                     "-t", "2", "-an", "-c:v", "libx264", "-threads", "1")
        audio = make("audio.m4a", "-f", "lavfi", "-i", "anullsrc=channel_layout=mono:sample_rate=16000",
                     "-t", "2", "-vn", "-c:a", "aac", "-b:a", "24k")
        cover = make("cover.jpg", "-f", "lavfi", "-i", "color=blue:size=112x80",
                     "-frames:v", "1", "-threads", "1", "-c:v", "mjpeg")
        subtitle = assets / "subtitle.vtt"
        subtitle.write_text("WEBVTT\n\n00:00:00.000 --> 00:00:01.500\nOwned test subtitle\n", encoding="utf-8")
        assets_by_path = {
            "/video.mp4": (video.read_bytes(), "video/mp4"),
            "/audio.m4a": (audio.read_bytes(), "audio/mp4"),
            "/cover.jpg": (cover.read_bytes(), "image/jpeg"),
            "/subtitle.vtt": (subtitle.read_bytes(), "text/vtt"),
            "/empty": (b"<!doctype html><p>Owned empty collection</p>", "text/html"),
        }
        requests: list[dict] = []

        class MediaHandler(BaseHTTPRequestHandler):
            def log_message(self, *_args): pass

            def do_GET(self):
                from urllib.parse import urlsplit
                key = urlsplit(self.path).path
                if key not in assets_by_path:
                    self.send_error(404)
                    return
                content, mime = assets_by_path[key]
                requests.append({"path": key, "bytes": len(content)})
                self.send_response(200)
                self.send_header("Content-Type", mime)
                self.send_header("Content-Length", str(len(content)))
                self.end_headers()
                try:
                    self.wfile.write(content)
                except OSError:
                    pass

        source = ThreadingHTTPServer(("127.0.0.1", 0), MediaHandler)
        origin = f"http://127.0.0.1:{source.server_port}"
        source_thread = threading.Thread(target=source.serve_forever, daemon=True)
        source_thread.start()
        approved = {origin + p for p in ("/empty", "/lesson", "/sidecar")}

        class OwnedUdemyIE(InfoExtractor):
            _VALID_URL = r"http://127\.0\.0\.1:\d+/(?P<id>empty|lesson|sidecar)"

            @classmethod
            def ie_key(cls):
                # Use the genuine metadata adapter on a locally created
                # extractor result, not a real Udemy account/course.
                return "Udemy"

            def _real_extract(self, url):
                name = self._match_id(url)
                if name == "empty":
                    self._download_webpage(url, "owned-empty")
                    return self.playlist_result([], playlist_id="owned-empty", playlist_title="Owned Empty")
                identifier = "owned-" + name
                return {
                    "id": identifier, "title": "Owned " + name,
                    "duration": 2,
                    "chapter": "Owned chapter", "chapter_number": 1,
                    "description": "OWNED_TEST_SECRET not for tracked metadata",
                    "formats": [
                        {"format_id": "v", "url": origin + "/video.mp4?token=OWNED_TEST_SECRET",
                         "ext": "mp4", "vcodec": "avc1.64001e", "acodec": "none",
                         "width": 112, "height": 80, "filesize": video.stat().st_size},
                        {"format_id": "a", "url": origin + "/audio.m4a",
                         "ext": "m4a", "vcodec": "none", "acodec": "mp4a.40.2", "filesize": audio.stat().st_size},
                    ],
                    "thumbnails": [{"url": origin + "/cover.jpg"}],
                    "subtitles": {"en": [{"url": origin + "/subtitle.vtt?token=OWNED_TEST_SECRET", "ext": "vtt"}]},
                }

        class OwnedYDL(YoutubeDL):
            def __init__(self, options):
                super().__init__(options)
                self.add_info_extractor(OwnedUdemyIE())

            def extract_info(self, url, *args, **kwargs):
                if url in approved:
                    kwargs["ie_key"] = "Udemy"
                return super().extract_info(url, *args, **kwargs)

        def validate(value):
            return value if value in approved else validated_public_http_url(value)

        cases = []
        runtime = hs.HeadlessRuntime(downloads)
        server = hs.GalaxyHeadlessServer(("127.0.0.1", 0), runtime, TOKEN, "127.0.0.1")
        server_thread = threading.Thread(target=server.serve_forever, daemon=True)
        server_thread.start()
        endpoint = f"http://127.0.0.1:{server.server_port}"

        def pixels(path: Path) -> str:
            body = subprocess.check_output([ffmpeg, "-nostdin", "-v", "error", "-i", str(path),
                                            "-map", "0:v:0", "-pix_fmt", "yuv420p", "-f", "rawvideo", "-"], timeout=15)
            return hashlib.sha256(body).hexdigest()

        def execute(name: str, url: str, **kwargs) -> tuple[dict, list[Path], dict]:
            tracking_id = new_output_tracking_id()
            before = state(downloads)
            start = len(requests)
            code, response = api(endpoint, "/v1/download", {
                "sourceUrl": url, "includeAudio": True, "includeCover": True,
                "includeSubtitle": True, "subtitleLanguages": ["en"], "_outputTrackingId": tracking_id,
                **kwargs,
            })
            assert code == 202, response
            job_id = response["job"]["id"]
            deadline = time.monotonic() + 25
            while time.monotonic() < deadline:
                _, response = api(endpoint, "/v1/jobs/" + job_id)
                result = response["job"]
                if result["state"] in hs.TERMINAL_STATES:
                    break
                time.sleep(.025)
            else:
                raise AssertionError("headless output fixture timed out")
            tracked = tracked_output_paths(tracking_id)
            metadata = tracked_course_metadata(tracking_id)
            item = {"case": name, "job": result, "before": before, "after": state(downloads),
                    "requests": requests[start:], "tracked": [p.name for p in tracked],
                    "metadata": {p.name: v for p, v in metadata.items()}}
            cases.append(item)
            assert "OWNED_TEST_SECRET" not in json.dumps(item["metadata"])
            assert str(downloads) not in json.dumps(result)
            print(json.dumps(item, ensure_ascii=False), flush=True)
            return result, tracked, metadata

        try:
            # Actual admission still rejects loopback in production.
            code, denial = api(endpoint, "/v1/download", {"sourceUrl": origin + "/empty"})
            assert code == 502 and not denial["ok"] and not requests
            with patch.object(hs, "validated_public_http_url", side_effect=validate), patch.object(hs, "YoutubeDL", OwnedYDL):
                result, paths, metadata = execute("empty", origin + "/empty", collectionMode="all")
                assert result["state"] == "failed" and result["progress"] == 0 and not result["fileName"]
                assert result["verifiedOutputCount"] == 0 and not paths and not metadata and not state(downloads)
                result, paths, metadata = execute("merge-course-metadata", origin + "/lesson")
                assert result["state"] == "completed" and result["progress"] == 100, result
                assert result["verifiedOutputCount"] == result["verifiedItemCount"] == 1
                output = downloads / result["fileName"]
                assert paths == [output] and set(metadata) == {output}
                assert metadata[output]["providerItemId"] == "udemy:asset:owned-lesson"
                assert metadata[output]["subtitleTracks"] == [{"language": "en", "kind": "manual"}]
                assert pixels(output) == pixels(video)
                probe = json.loads(subprocess.check_output([ffprobe, "-v", "error", "-show_entries",
                                                          "stream=codec_type,codec_name:format=duration", "-of", "json", str(output)], timeout=10))
                assert {s["codec_type"] for s in probe["streams"]} == {"video", "audio"}, probe
                assert abs(float(probe["format"]["duration"]) - 2) < .2
                assert (output.with_suffix(".jpg")).read_bytes() == cover.read_bytes()
                assert (output.with_suffix(".en.vtt")).read_bytes() == subtitle.read_bytes()
                cases[-1]["ffprobe"] = probe
                cases[-1]["decodedVideoSHA256"] = pixels(output)
                before = state(downloads)
                result, paths, metadata = execute("same-name-course-conflict", origin + "/lesson")
                assert result["state"] == "failed" and result["verifiedOutputCount"] == 0
                assert result["recoveryDirectoryName"].startswith(".galaxy-media-")
                assert not paths and not metadata and state(downloads) == before
                existing = downloads / "Owned sidecar [owned-sidecar].jpg"
                existing.write_bytes(b"owned old auxiliary content")
                result, paths, metadata = execute("sidecar-conflict", origin + "/sidecar")
                assert result["state"] == "failed" and result["outputOutcome"] == "partial", result
                assert result["verifiedOutputCount"] == 1 and result["progress"] < 100
                assert existing.read_bytes() == b"owned old auxiliary content"
                final = downloads / result["fileName"]
                assert final.is_file() and paths == [final] and set(metadata) == {final}
                assert pixels(final) == pixels(video)
                assert all(state(downloads)[name] == digest for name, digest in before.items())
                for payload in ({"collectionMode": "selected", "selectedItems": []},
                                {"collectionMode": "selected", "selectedItems": [True]},
                                {"skipPreviouslyDownloaded": True}):
                    previous = len(requests)
                    code, denial = api(endpoint, "/v1/download", {"sourceUrl": origin + "/lesson", **payload})
                    assert code == 400 and not denial["ok"] and len(requests) == previous, (code, denial, payload)
                    cases.append({"case": "rejected-option", "payload": payload, "response": denial})
        finally:
            report_path.parent.mkdir(parents=True, exist_ok=True)
            report_path.write_text(json.dumps({"cases": cases, "ownedSources": {p.name: sha(p) for p in assets.iterdir()}},
                                              ensure_ascii=False, indent=2), encoding="utf-8")
            runtime.stop()
            server.shutdown()
            server.server_close()
            source.shutdown()
            source.server_close()
            server_thread.join(timeout=2)
            source_thread.join(timeout=2)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--report", type=Path, required=True)
    run(parser.parse_args().report)
    print("Actual headless output receipts, silent FFmpeg merge and course tracking passed")
