#!/usr/bin/env python3
"""Check the real production Docker HTTP route with one known CC0 video.

Platform-specific extractor and media access are not verified by this job.
Public availability, a sample listed by yt-dlp, or configured credentials
do not establish that a stream is authorized for automated testing.
Use the small, explicitly CC0 MDN flower example, without cookies or proxies.
"""
from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
OUTPUT_DIR = ROOT / "platform-smoke-artifacts"
CONTAINER = os.getenv("GALAXY_SMOKE_CONTAINER", "galaxy-downloader-live-smoke")
API_BASE = os.getenv("GALAXY_SMOKE_LOCAL_API_BASE", "http://127.0.0.1:8080").rstrip("/")
TIMEOUT = int(os.getenv("GALAXY_SMOKE_TIMEOUT", "110"))

TARGETS = ("youtube", "weibo", "vimeo", "xiaohongshu", "twitch", "rumble")
# Do not accept arbitrary environment overrides, discover extractor examples,
# or probe third-party stream bytes in unattended CI.
TINY_DOWNLOAD_FIXTURE = "https://interactive-examples.mdn.mozilla.net/media/cc0-videos/flower.mp4"
MAX_FIXTURE_BYTES = 8 * 1024 * 1024
NOT_TESTED_REASON = "No explicitly authorized media fixture configured for this platform."


def get_json(url: str, timeout: int = 90) -> tuple[int, dict[str, Any] | None, str | None]:
    request = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": "GalaxyDownloaderSmoke/1.0"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            body = response.read(8 * 1024 * 1024)
            try:
                payload = json.loads(body.decode("utf-8"))
            except Exception as exc:
                return getattr(response, "status", 200), None, f"invalid JSON: {exc}"
            return getattr(response, "status", 200), payload if isinstance(payload, dict) else None, None
    except urllib.error.HTTPError as exc:
        body = exc.read(128 * 1024).decode("utf-8", errors="replace")
        return exc.code, None, body[-3000:]
    except Exception as exc:
        return 0, None, f"{type(exc).__name__}: {exc}"


def api_parse_probe(url: str) -> dict[str, Any]:
    endpoint = f"{API_BASE}/api/parse?{urllib.parse.urlencode({'url': url})}"
    status, payload, error = get_json(endpoint, timeout=TIMEOUT)
    if status != 200 or not payload or payload.get("success") is not True or not isinstance(payload.get("data"), dict):
        return {"ok": False, "status": status, "error": error or payload}
    data = payload["data"]
    quality_options = data.get("qualityOptions") if isinstance(data.get("qualityOptions"), list) else []
    subtitles = data.get("subtitles") if isinstance(data.get("subtitles"), list) else []
    # Validate the public response contract without dereferencing any URL
    # returned from a parser. The download probe uses the fixed fixture only.
    try:
        video_url = urllib.parse.urlsplit(data.get("downloadVideoUrl") or "")
        source = urllib.parse.parse_qs(video_url.query).get("url")
        valid_shape = (
            data.get("platform") == "generic"
            and data.get("kind") == "video"
            and video_url.path == "/api/download"
            and source == [url]
            and bool(quality_options)
        )
    except (TypeError, ValueError, AttributeError):
        valid_shape = False
    return {
        "ok": valid_shape,
        "status": status,
        "platform": data.get("platform"),
        "kind": data.get("kind"),
        "videoAudioMode": data.get("videoAudioMode"),
        "qualityCount": len(quality_options),
        "subtitleCount": len(subtitles),
        "hasVideoUrl": bool(data.get("downloadVideoUrl")),
        "hasAudioUrl": bool(data.get("downloadAudioUrl")),
    }


def tiny_download_probe() -> dict[str, Any]:
    endpoint = f"{API_BASE}/api/download?{urllib.parse.urlencode({'url': TINY_DOWNLOAD_FIXTURE, 'type': 'video', 'quality': 'best'})}"
    started = time.monotonic()
    request = urllib.request.Request(endpoint, headers={"User-Agent": "GalaxyDownloaderSmoke/1.0"})
    try:
        with urllib.request.urlopen(request, timeout=180) as response:
            body = response.read(MAX_FIXTURE_BYTES + 1)
            content_type = response.headers.get("content-type", "")
            content_length = response.headers.get("Content-Length")
            complete = content_length is None or int(content_length) == len(body)
            return {
                "ok": (
                    getattr(response, "status", 200) == 200
                    and 1024 < len(body) <= MAX_FIXTURE_BYTES
                    and complete
                    and body[4:8] == b"ftyp"
                    and content_type.split(";", 1)[0].lower() in {"video/mp4", "application/octet-stream"}
                ),
                "status": getattr(response, "status", 200),
                "bytes": len(body),
                "contentType": content_type,
                "contentDisposition": response.headers.get("content-disposition"),
                "elapsedMs": round((time.monotonic() - started) * 1000),
            }
    except urllib.error.HTTPError as exc:
        return {
            "ok": False,
            "status": exc.code,
            "error": exc.read(64 * 1024).decode("utf-8", errors="replace")[-2000:],
            "elapsedMs": round((time.monotonic() - started) * 1000),
        }
    except Exception as exc:
        return {
            "ok": False,
            "error": f"{type(exc).__name__}: {exc}",
            "elapsedMs": round((time.monotonic() - started) * 1000),
        }


def markdown_report(report: dict[str, Any]) -> str:
    lines = [
        "# Galaxy Downloader Container live smoke",
        "",
        "Actual media bytes and the HTTP response shape are tested only with the known CC0 MDN flower video. An untested platform is not evidence of either success or failure.",
        "",
        "| Platform | Status | Media bytes | API shape | Notes |",
        "| --- | --- | ---: | --- | --- |",
    ]
    for platform in TARGETS:
        lines.append(f"| {platform} | **NOT_TESTED** | — | — | {NOT_TESTED_REASON} |")
    api_parse = report.get("genericApiParse", {})
    download = report.get("downloadE2E", {})
    lines.extend([
        "",
        "## Full HTTP download route",
        "",
        f"Generic CC0 parse: **{'PASS' if api_parse.get('ok') else 'FAIL'}** · HTTP `{api_parse.get('status', '—')}`.",
        f"Tiny generic media: **{'PASS' if download.get('ok') else 'FAIL'}** · HTTP `{download.get('status', '—')}` · `{download.get('bytes', 0)}` bytes · `{download.get('contentType', '—')}`.",
        "",
        "> Platform coverage requires separately approved media fixtures; no third-party streams or credentials were used by this smoke test.",
    ])
    return "\n".join(lines) + "\n"


def main() -> int:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    report: dict[str, Any] = {
        "container": CONTAINER,
        "apiBase": API_BASE,
        "runtime": {
            "cookiesConfigured": bool(os.getenv("YTDLP_COOKIES_B64", "").strip()),
            "proxyConfigured": bool(os.getenv("YTDLP_PROXY", "").strip()),
            "impersonation": os.getenv("YTDLP_IMPERSONATE", "chrome"),
        },
        "platforms": {},
    }

    for platform in TARGETS:
        report["platforms"][platform] = {
            "status": "NOT_TESTED",
            "selected": None,
            "apiParse": {"ok": False, "skipped": True},
            "attempts": [],
            "reason": NOT_TESTED_REASON,
        }

    report["fixture"] = {"url": TINY_DOWNLOAD_FIXTURE, "license": "CC0"}
    report["genericApiParse"] = api_parse_probe(TINY_DOWNLOAD_FIXTURE)
    report["downloadE2E"] = tiny_download_probe()
    print("[DOWNLOAD-E2E]", json.dumps(report["downloadE2E"], ensure_ascii=False))

    json_path = OUTPUT_DIR / "container-live-smoke.json"
    md_path = OUTPUT_DIR / "container-live-smoke.md"
    json_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    md_path.write_text(markdown_report(report), encoding="utf-8")
    print(md_path.read_text(encoding="utf-8"))
    return 0 if report["genericApiParse"].get("ok") and report["downloadE2E"].get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
