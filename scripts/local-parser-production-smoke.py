#!/usr/bin/env python3
"""Production parser metadata checks only; no production media relay downloads.

Vimeo, Dailymotion and the pinned LibriVox Apple episode provide metadata/
manifest regression coverage. The runner never follows their returned media
URLs. It does not invoke direct-file parse/relay paths because a Worker-side
upstream redirect could silently replace the previously approved media source.
Complete-file SHA/size/MIME/Range and refusal semantics are verified locally
with fixed synthetic fixtures in the test suite; no live download is claimed.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import hashlib
import json
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Any

DEFAULT_BASE_URL = "https://galaxy-downloader.guodongbuding66.workers.dev"
USER_AGENT = "GalaxyDownloaderProductionSmoke/2.2 (+GitHub Actions)"
MAX_JSON_BYTES = 4 * 1024 * 1024
RANGE_BYTES = 64 * 1024
ACCESS_CODES = {"AUTH_REQUIRED", "ACCESS_DENIED", "DRM_PROTECTED", "FORBIDDEN"}


@dataclass(frozen=True)
class Fixture:
    key: str
    platform: str
    url: str
    media_type: str
    parse_path: str = "/api/local-parse"
    source: str | None = None
    mime: str | None = None
    length: int | None = None
    sha256: str | None = None
    episode_id: str | None = None
    metadata_origin: str | None = None
    check_range: bool = False

    @property
    def full_file(self) -> bool:
        return self.source is not None


FIXTURES = (
    # User-reported Vimeo regression and public Dailymotion extractor sample.
    # Their complete files/audio tracks have NOT been authorized/verified;
    # keep metadata regression coverage, never fetch media for these inputs.
    Fixture("vimeo", "vimeo", "https://vimeo.com/1222036529?share=copy&fl=cl&fe=ci",
            "video", "/api/vimeo-native"),
    Fixture("dailymotion", "dailymotion", "https://www.dailymotion.com/video/x5kesuj", "video"),
    # LibriVox public-domain spoken poem (Books genre):
    # https://librivox.org/short-poetry-collection-030/
    # Verify metadata/episode/enclosure identity only. The podcast relay
    # resolves the enclosure again, so do not fetch possibly changed media.
    Fixture("apple-librivox", "apple_podcasts",
            "https://podcasts.apple.com/us/podcast/a-description-of-the-morning/id741316174?i=1000541851917",
            "audio", episode_id="1000541851917",
            metadata_origin="https://www.archive.org/download/shortpoetry_030_librivox/adescriptionofmorning_swift_epp_64kb.mp3"),
    # The previous MDN CC0 silent MP4, Commons CC0 photograph and NASA
    # historical spoken MP3 were individually verified with exact SHA256 in
    # prior acceptance. Do NOT re-fetch them from this production script: the
    # live Worker can follow an upstream redirect before returning its result.

)


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        # Never turn an approved first-party request into a request for an
        # arbitrary new external asset supplied by a parser/proxy response.
        return None


OPENER = urllib.request.build_opener(NoRedirect())


@dataclass(frozen=True)
class ProbeResult:
    state: str
    detail: str
    retryable: bool = False

    @property
    def passed(self) -> bool:
        return self.state in {"FILE-VERIFIED", "METADATA-ONLY"}


def parse_endpoint(base_url: str, fixture: Fixture) -> str:
    return f"{base_url.rstrip('/')}{fixture.parse_path}?{urllib.parse.urlencode({'url': fixture.url})}"


def origin(value: str) -> tuple[str, str | None, int | None]:
    parsed = urllib.parse.urlsplit(value)
    if parsed.scheme not in {"https", "http"} or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError("invalid first-party URL")
    return parsed.scheme, parsed.hostname, parsed.port or (443 if parsed.scheme == "https" else 80)


def request(url: str, timeout: int, **headers: str):
    return OPENER.open(urllib.request.Request(url, headers={
        "User-Agent": USER_AGENT, "Accept-Encoding": "identity", **headers,
    }, method="GET"), timeout=timeout)


def request_json(url: str, timeout: int) -> tuple[int, Any]:
    with request(url, timeout, Accept="application/json") as response:
        status = int(response.status)
        # Refuse unexpected status and media/HTML before reading even one
        # byte. A 200 from a misrouted parser is not necessarily metadata.
        if status != 200:
            return status, None
        content_type = response.headers.get("content-type", "").split(";", 1)[0].strip().lower()
        if content_type != "application/json" and not (
            content_type.startswith("application/") and content_type.endswith("+json")
        ):
            raise RuntimeError("metadata response was not JSON")
        payload = response.read(MAX_JSON_BYTES + 1)
        if len(payload) > MAX_JSON_BYTES:
            raise RuntimeError("metadata response exceeded size limit")
        return status, json.loads(payload.decode("utf-8"))


def first_media_url(data: dict[str, Any], media_type: str) -> str | None:
    if media_type == "audio":
        value = data.get("downloadAudioUrl") or data.get("originDownloadAudioUrl")
        return value if isinstance(value, str) and value else None
    qualities = data.get("qualityOptions")
    for option in qualities if isinstance(qualities, list) else []:
        if isinstance(option, dict) and isinstance(option.get("downloadUrl"), str) and option["downloadUrl"]:
            return option["downloadUrl"]
    value = data.get("downloadVideoUrl") or data.get("originDownloadVideoUrl")
    return value if isinstance(value, str) and value else None


def one_query(query: dict[str, list[str]], key: str, expected: str) -> None:
    if query.get(key) != [expected]:
        raise ValueError(f"unexpected or ambiguous relay {key}")


def approved_relay(base_url: str, fixture: Fixture, data: dict[str, Any]) -> str:
    """Bind a synthetic full-file test to its exact fixture and local route.

    The production inventory is metadata-only and main() forbids full files.
    """
    if not fixture.full_file or not fixture.source:
        raise ValueError("metadata-only fixture cannot request file bytes")
    if data.get("url") != fixture.url:
        raise ValueError("parser did not identify the requested exact source")
    if fixture.media_type == "image":
        images = data.get("images")
        if not isinstance(images, list) or len(images) != 1 or not isinstance(images[0], dict):
            raise ValueError("unexpected image gallery instead of approved original")
        item = images[0]
        if item.get("url") != fixture.source or item.get("downloadUrl") != fixture.source:
            raise ValueError("image source did not match approved original")
        value = "/api/proxy-image?" + urllib.parse.urlencode({
            "url": fixture.source, "mode": "download", "exact": "1",
        })
    else:
        key = "Audio" if fixture.media_type == "audio" else "Video"
        value = data.get(f"download{key}Url")
        if not isinstance(value, str) or data.get(f"originDownload{key}Url") != fixture.source:
            raise ValueError("normalized media source did not match approved original")
    resolved = urllib.parse.urljoin(base_url.rstrip("/") + "/", value)
    parsed = urllib.parse.urlsplit(resolved)
    if origin(resolved) != origin(base_url) or parsed.fragment:
        raise ValueError("relay URL escaped first-party origin")
    query = urllib.parse.parse_qs(parsed.query, keep_blank_values=True, strict_parsing=True)
    if fixture.episode_id:
        raise ValueError("podcast episode relays are metadata-only")
    if fixture.media_type == "image":
        if parsed.path != "/api/proxy-image" or set(query) != {"url", "mode", "exact"}:
            raise ValueError("unexpected image relay")
        one_query(query, "url", fixture.source)
        one_query(query, "mode", "download")
        one_query(query, "exact", "1")
    else:
        if parsed.path != "/api/proxy-media" or set(query) - {"url", "name"}:
            raise ValueError("unexpected direct-media relay")
        one_query(query, "url", fixture.source)
        if "name" in query and len(query["name"]) != 1:
            raise ValueError("ambiguous relay filename")
    return resolved


def read_approved_file(url: str, fixture: Fixture, timeout: int) -> bytes:
    if not fixture.full_file or not fixture.mime or not fixture.length or not fixture.sha256:
        raise ValueError("missing fixture authorization/identity")
    with request(url, timeout, Accept=fixture.mime) as response:
        content_type = response.headers.get("content-type", "").split(";", 1)[0].strip().lower()
        content_length = response.headers.get("content-length")
        if response.status != 200 or content_type != fixture.mime:
            raise RuntimeError(f"expected HTTP 200 {fixture.mime}, got {response.status} {content_type}")
        if response.headers.get("content-encoding", "identity").lower() != "identity":
            raise RuntimeError("unexpected content encoding")
        if content_length is not None and content_length != str(fixture.length):
            raise RuntimeError("declared file length differs from approved fixture")
        body = response.read(fixture.length + 1)
    if len(body) != fixture.length or hashlib.sha256(body).hexdigest() != fixture.sha256:
        raise RuntimeError("complete file size/SHA256 differs from approved fixture")
    if fixture.check_range:
        size = min(fixture.length, RANGE_BYTES)
        with request(url, timeout, Accept=fixture.mime, Range=f"bytes=0-{size-1}") as response:
            content_type = response.headers.get("content-type", "").split(";", 1)[0].strip().lower()
            if (response.status != 206 or content_type != fixture.mime
                    or response.headers.get("content-range") != f"bytes 0-{size-1}/{fixture.length}"
                    or response.headers.get("content-encoding", "identity").lower() != "identity"
                    or response.headers.get("content-length", str(size)) != str(size)
                    or response.read(size + 1) != body[:size]):
                raise RuntimeError("approved file byte-range response mismatch")
    return body


def http_failure(exc: urllib.error.HTTPError, phase: str) -> ProbeResult:
    code = None
    try:
        # Explicit denial/redirect needs no response body. For other errors,
        # inspect only bounded JSON diagnostics, not an arbitrary media body.
        content_type = (exc.headers.get("content-type", "") if exc.headers else "").split(";", 1)[0].strip().lower()
        if exc.code not in {401, 403} and not 300 <= exc.code < 400 and (
            content_type == "application/json" or content_type.startswith("application/") and content_type.endswith("+json")
        ):
            detail = exc.read(4096).decode("utf-8", errors="replace")
            try:
                payload = json.loads(detail)
                code = payload.get("code") if isinstance(payload, dict) else None
            except ValueError:
                code = None
    except (OSError, ValueError):
        code = None
    finally:
        exc.close()
    label = f"{phase} HTTP {exc.code}" + (f" {code}" if code else "")
    if exc.code in {401, 403} or code in ACCESS_CODES:
        return ProbeResult("BLOCKED", label + "; access denied, file NOT verified")
    if exc.code == 429:
        return ProbeResult("FAILED", label + "; rate limited, file NOT verified")
    return ProbeResult("FAILED", label + "; file NOT verified", exc.code == 408 or 500 <= exc.code <= 599)


def probe_fixture(base_url: str, fixture: Fixture, timeout: int) -> ProbeResult:
    try:
        status, payload = request_json(parse_endpoint(base_url, fixture), timeout)
    except urllib.error.HTTPError as exc:
        return http_failure(exc, "metadata")
    except (TimeoutError, urllib.error.URLError) as exc:
        return ProbeResult("FAILED", f"metadata transport error: {type(exc).__name__}; file NOT verified", True)
    except Exception as exc:
        return ProbeResult("FAILED", f"metadata error: {type(exc).__name__}; file NOT verified")

    if status != 200 or not isinstance(payload, dict) or payload.get("success") is not True:
        code = payload.get("code") if isinstance(payload, dict) else None
        if status in {401, 403} or code in ACCESS_CODES:
            return ProbeResult("BLOCKED", f"metadata HTTP {status}, {code}; access denied, file NOT verified")
        return ProbeResult("FAILED", f"metadata HTTP {status}, {code}; file NOT verified", status == 408 or 500 <= status <= 599)
    data = payload.get("data")
    if not isinstance(data, dict) or data.get("platform") != fixture.platform:
        return ProbeResult("FAILED", "metadata platform mismatch; file NOT verified")
    if not fixture.full_file:
        if fixture.episode_id and (
            data.get("url") != fixture.url or data.get("currentEpisodeId") != fixture.episode_id
            or data.get("originDownloadAudioUrl") != fixture.metadata_origin
        ):
            return ProbeResult("FAILED", "podcast metadata identity mismatch; file NOT verified")
        if not first_media_url(data, fixture.media_type):
            return ProbeResult("FAILED", "metadata result has no media identification; file NOT verified")
        return ProbeResult("METADATA-ONLY", "normalized metadata/manifest only; complete file NOT verified, no media bytes requested")
    try:
        target = approved_relay(base_url, fixture, data)
        body = read_approved_file(target, fixture, timeout)
    except urllib.error.HTTPError as exc:
        return http_failure(exc, "approved file")
    except (TimeoutError, urllib.error.URLError) as exc:
        return ProbeResult("FAILED", f"file transport error: {type(exc).__name__}; file NOT verified", True)
    except Exception as exc:
        return ProbeResult("FAILED", f"approved file check failed: {exc}; file NOT verified")
    extra = " + exact HTTP 206 prefix" if fixture.check_range else ""
    return ProbeResult("FILE-VERIFIED", f"HTTP 200 {fixture.mime}, complete {len(body)} bytes, SHA256 {fixture.sha256}{extra}")


def run_once(base_url: str, timeout: int, fixtures: tuple[Fixture, ...]) -> dict[str, ProbeResult]:
    with concurrent.futures.ThreadPoolExecutor(max_workers=len(fixtures)) as pool:
        futures = {pool.submit(probe_fixture, base_url, fixture, timeout): fixture for fixture in fixtures}
        results = {futures[future].key: future.result() for future in concurrent.futures.as_completed(futures)}
    for fixture in fixtures:
        result = results[fixture.key]
        print(f"[{result.state}] {fixture.key}: {result.detail}", flush=True)
    return results


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", default=DEFAULT_BASE_URL)
    parser.add_argument("--timeout", type=int, default=15)
    parser.add_argument("--attempts", type=int, default=12)
    parser.add_argument("--retry-delay", type=int, default=15)
    args = parser.parse_args()
    origin(args.base_url)
    pending = FIXTURES
    # Fail closed if a future change attempts to add any live file fixture.
    if any(fixture.full_file for fixture in pending):
        raise RuntimeError("production smoke is metadata-only; full files must use local synthetic tests")
    results: dict[str, ProbeResult] = {}
    for attempt in range(1, max(1, args.attempts) + 1):
        print(f"\nProduction smoke attempt {attempt}/{args.attempts}: {args.base_url}", flush=True)
        batch = run_once(args.base_url, args.timeout, pending)
        results.update(batch)
        pending = tuple(fixture for fixture in pending if not batch[fixture.key].passed and batch[fixture.key].retryable)
        if not pending or attempt >= args.attempts:
            break
        print(f"Retrying transient failures in {args.retry_delay}s; explicit denials/mismatches are not retried.", flush=True)
        time.sleep(max(0, args.retry_delay))

    metadata = sum(result.state == "METADATA-ONLY" for result in results.values())
    failures = sum(result.state != "METADATA-ONLY" for result in results.values())
    print(f"\nLive metadata-only checks: {metadata}; blocked/failed: {failures}. Complete live downloads NOT RUN / UNVERIFIED; local synthetic file checks are separate.", flush=True)
    return int(failures != 0 or len(results) != len(FIXTURES))


if __name__ == "__main__":
    raise SystemExit(main())
