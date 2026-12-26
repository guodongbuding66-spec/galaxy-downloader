"""Actual HTTP/ffmpeg playback contract with self-generated silent media."""
from __future__ import annotations

import argparse
import hashlib
from http.server import ThreadingHTTPServer
import json
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
from types import SimpleNamespace
from urllib.error import HTTPError
from urllib.request import Request, urlopen

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "local-engine"))
from headless_service import HeadlessRequestHandler
from headless_media_playback_http import HeadlessMediaPlaybackHttpMixin, _MEDIA_PLAYBACK_TICKETS
from headless_music_media_http import HeadlessMusicMediaHttpMixin, _MUSIC_PLAYBACK_TICKETS
from headless_learning_media_http import HeadlessLearningMediaHttpMixin, _PLAYBACK_TICKETS
from media_library import sync_media_library, list_media_items

TOKEN = "owned-local-test-ticket"


class Handler(HeadlessLearningMediaHttpMixin, HeadlessMediaPlaybackHttpMixin, HeadlessMusicMediaHttpMixin, HeadlessRequestHandler):
    @property
    def media_api(self):
        return self.server.media_api

    @property
    def music_api(self):
        return self.server.music_api

    @property
    def learning_api(self):
        return self.server.learning_api

    def log_message(self, *_args):
        pass


def request(url, method="GET", headers=None):
    try:
        response = urlopen(Request(url, method=method, headers=headers or {}), timeout=5)
    except HTTPError as error:
        response = error
    with response:
        return response.status, dict(response.headers), response.read()


def raw_head(port: int, path: str, extra="") -> tuple[int, dict, bytes]:
    # urllib discards HEAD payloads, so use raw HTTP to prove the server sent
    # no bytes, including error responses.
    with socket.create_connection(("127.0.0.1", port), timeout=5) as connection:
        connection.sendall(f"HEAD {path} HTTP/1.0\r\nHost: 127.0.0.1:{port}\r\n{extra}Connection: close\r\n\r\n".encode("ascii"))
        chunks = []
        while True:
            body = connection.recv(65536)
            if not body:
                break
            chunks.append(body)
    header, body = b"".join(chunks).split(b"\r\n\r\n", 1)
    lines = header.decode("iso-8859-1").split("\r\n")
    return int(lines[0].split()[1]), dict(line.split(": ", 1) for line in lines[1:]), body


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--report", type=Path)
    args = parser.parse_args()
    ffmpeg, ffprobe = shutil.which("ffmpeg"), shutil.which("ffprobe")
    assert ffmpeg and ffprobe

    def generate(*argv):
        subprocess.run([ffmpeg, "-v", "error", *argv], check=True, timeout=30)

    report = []
    with tempfile.TemporaryDirectory(prefix="galaxy-owned-playback-") as directory:
        root = Path(directory)
        media, state = root / "downloads", root / "state"
        media.mkdir()
        state.mkdir()
        video, audio = media / "owned.mp4", media / "owned.m4a"
        generate("-f", "lavfi", "-i", "testsrc2=size=320x180:rate=24",
                 "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo", "-t", "4",
                 "-c:v", "libx264", "-threads", "1", "-c:a", "aac", "-movflags", "+faststart", "-y", str(video))
        generate("-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo", "-t", "4", "-c:a", "aac", "-y", str(audio))

        class Context:
            app_dir = staticmethod(lambda: root)
            default_download_dir = staticmethod(lambda: media)
            state_dir = staticmethod(lambda: state)

        sync_media_library(Context, [
            {"state": "completed", "filePath": str(p), "fileName": p.name, "label": p.name}
            for p in (video, audio)
        ])
        items = {item["fileName"]: item["id"] for item in list_media_items(Context)}
        assert len(items) == 2
        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        server.bound_host = "127.0.0.1"
        server.auth_token = TOKEN
        server.media_api = server.music_api = server.learning_api = SimpleNamespace(context=Context)
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        port = server.server_port
        origin = f"http://127.0.0.1:{port}"
        try:
            for namespace, path, registry in (
                ("media", video, _MEDIA_PLAYBACK_TICKETS),
                ("music/media", audio, _MUSIC_PLAYBACK_TICKETS),
                ("learning/media", video, _PLAYBACK_TICKETS),
            ):
                registry.clear()
                media_id = items[path.name]
                other_id = next(value for value in items.values() if value != media_id)
                issue = f"{origin}/v1/{namespace}/{media_id}/playback-ticket"
                assert request(issue, "POST")[0] == 401
                code, _, result = request(issue, "POST", {"Authorization": "Bearer " + TOKEN})
                assert code == 200
                playback = json.loads(result)["playback"]["url"]
                url = origin + playback
                status, headers, content = request(url)
                assert status == 200 and content == path.read_bytes()
                assert headers["Content-Length"] == str(len(content))
                assert headers["Accept-Ranges"] == "bytes"
                probe = subprocess.run(
                    [ffprobe, "-v", "error", "-show_entries", "stream=codec_type,codec_name:format=duration", "-of", "json", url],
                    capture_output=True, text=True, check=True, timeout=15,
                )
                info = json.loads(probe.stdout)
                assert float(info["format"]["duration"]) == 4.0
                assert {row["codec_type"] for row in info["streams"]} == ({"audio"} if path == audio else {"audio", "video"})
                subprocess.run([ffmpeg, "-v", "error", "-ss", "2", "-i", url, "-t", "0.5", "-f", "null", "-"],
                               check=True, timeout=15)
                head_status, head_headers, body = raw_head(port, playback)
                assert head_status == 200 and not body
                assert head_headers["Content-Length"] == str(len(content))
                assert head_headers["Content-Type"] == headers["Content-Type"]
                assert head_headers["Cache-Control"] == "no-store" and head_headers["Accept-Ranges"] == "bytes"
                # Range semantics are defined for GET only. A HEAD request
                # with Range still reports the full representation metadata.
                range_head_status, range_head_headers, body = raw_head(port, playback, "Range: bytes=11-31\r\n")
                assert range_head_status == 200 and not body
                assert range_head_headers["Content-Length"] == str(len(content))
                range_status, range_headers, part = request(url, headers={"Range": "bytes=11-31"})
                assert range_status == 206 and part == content[11:32]
                assert range_headers["Content-Range"] == f"bytes 11-31/{len(content)}"
                assert request(url, headers={"Range": f"bytes={len(content)}-"})[0] == 416
                wrong_id = playback.rsplit("/", 1)[0] + "/" + other_id
                wrong_token = playback.rsplit("/", 2)[0] + "/" + ("x" * 43) + "/" + media_id
                for target, extra in ((wrong_id, ""), (wrong_token, ""), (playback, "Origin: https://untrusted.example\r\n")):
                    code, _, body = raw_head(port, target, extra)
                    assert code == 401 and not body, (namespace, code)
                for _ in range(1023):
                    registry.issue(media_id)
                assert len(registry._tickets) == 1024
                # Reading/validating a ticket may prune expired tokens, but
                # must never evict any live token merely to reserve capacity.
                assert request(url)[0] == 200
                assert raw_head(port, playback)[0] == 200
                assert len(registry._tickets) == 1024
                code, _, newer = request(issue, "POST", {"Authorization": "Bearer " + TOKEN})
                assert code == 200 and len(registry._tickets) == 1024
                assert request(url)[0] == 401
                assert raw_head(port, playback)[0] == 401
                assert request(origin + json.loads(newer)["playback"]["url"])[0] == 200
                token, ttl = registry.issue(media_id, now=0)
                assert registry.valid(token, media_id, now=ttl - 1)
                assert not registry.valid(token, other_id, now=ttl - 1)
                assert not registry.valid(token, media_id, now=ttl)
                report.append({
                    "case": namespace, "fullSha256": hashlib.sha256(content).hexdigest(),
                    "fullBytes": len(content), "probe": info, "actualSeekDecode": True,
                    "headStatus": head_status, "headBodyBytes": 0, "rangeHeadStatus": range_head_status,
                    "rangeGetStatus": range_status, "rangeBytes": len(part), "authGuardsPassed": True,
                    "capacity": 1024, "oldestStillValidAtCapacity": True,
                    "oldestEvictedOnNewIssue": True, "expiryEnforced": True,
                })
                print(f"Actual HTTP playback {namespace}: PASS", flush=True)
        finally:
            server.shutdown()
            server.server_close()
            worker.join(timeout=5)
            for registry in (_MEDIA_PLAYBACK_TICKETS, _MUSIC_PLAYBACK_TICKETS, _PLAYBACK_TICKETS):
                registry.clear()
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    main()
