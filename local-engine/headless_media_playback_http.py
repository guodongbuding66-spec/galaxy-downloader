from __future__ import annotations

import mimetypes
import re
import secrets
import threading
import time
from dataclasses import dataclass
from typing import BinaryIO
from urllib.parse import urlsplit

from local_download_paths import DownloadReadError, DownloadReadProof, open_verified_download, verified_download_version
from media_library import resolve_media_item_read_proof

_PLAYBACK_TTL_SECONDS = 300
_MAX_ACTIVE_TICKETS = 1024
_READ_BLOCK_BYTES = 1024 * 1024
_MEDIA_ID_RE = re.compile(r"^[a-f0-9]{16,64}$")
_TICKET_RE = re.compile(r"^[A-Za-z0-9_-]{32,128}$")
_VIDEO_EXTENSIONS = frozenset({".mp4", ".mkv", ".webm", ".mov", ".m4v", ".avi", ".ts"})
_AUDIO_EXTENSIONS = frozenset({".mp3", ".m4a", ".aac", ".flac", ".wav", ".ogg", ".opus"})
_PLAYABLE_EXTENSIONS = _VIDEO_EXTENSIONS | _AUDIO_EXTENSIONS


class MediaPlaybackError(RuntimeError):
    def __init__(self, status: int, message: str, code: str) -> None:
        super().__init__(message)
        self.status = status
        self.code = code


@dataclass(frozen=True)
class _PlaybackTicket:
    media_id: str
    expires_at: float
    proof: DownloadReadProof | None = None
    descriptor_version: tuple[int, ...] | None = None


class MediaPlaybackTicketRegistry:
    """Process-local, media-and-version-scoped tickets for browser Range requests."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._tickets: dict[str, _PlaybackTicket] = {}

    def _prune_locked(self, now: float, *, reserve: bool = False) -> None:
        expired = [token for token, entry in self._tickets.items() if entry.expires_at <= now]
        for token in expired:
            self._tickets.pop(token, None)
        if not reserve or len(self._tickets) < _MAX_ACTIVE_TICKETS:
            return
        oldest = sorted(self._tickets.items(), key=lambda pair: pair[1].expires_at)
        remove_count = max(1, len(self._tickets) - _MAX_ACTIVE_TICKETS + 1)
        for token, _entry in oldest[:remove_count]:
            self._tickets.pop(token, None)

    def issue(self, media_id: str, *, proof: DownloadReadProof | None = None,
              descriptor_version: tuple[int, ...] | None = None,
              now: float | None = None) -> tuple[str, int]:
        if (proof is None) != (descriptor_version is None):
            raise ValueError("playback proof and descriptor version must both be present")
        current = time.monotonic() if now is None else float(now)
        token = secrets.token_urlsafe(32)
        with self._lock:
            self._prune_locked(current, reserve=True)
            self._tickets[token] = _PlaybackTicket(
                media_id=media_id,
                expires_at=current + _PLAYBACK_TTL_SECONDS,
                proof=proof,
                descriptor_version=descriptor_version,
            )
        return token, _PLAYBACK_TTL_SECONDS

    def lookup(self, token: object, media_id: str, *, now: float | None = None) -> _PlaybackTicket | None:
        candidate = str(token or "").strip()
        if not _TICKET_RE.fullmatch(candidate):
            return None
        current = time.monotonic() if now is None else float(now)
        with self._lock:
            self._prune_locked(current)
            entry = self._tickets.get(candidate)
            return entry if entry and entry.media_id == media_id and entry.expires_at > current else None

    def valid(self, token: object, media_id: str, *, now: float | None = None) -> bool:
        return self.lookup(token, media_id, now=now) is not None

    def clear(self) -> None:
        with self._lock:
            self._tickets.clear()


_MEDIA_PLAYBACK_TICKETS = MediaPlaybackTicketRegistry()


def _clean_media_id(value: object) -> str:
    media_id = str(value or "").strip().lower()
    if not _MEDIA_ID_RE.fullmatch(media_id):
        raise MediaPlaybackError(400, "invalid media id", "MEDIA_PLAYBACK_INVALID_MEDIA_ID")
    return media_id


def _playable_source(media_api, media_id: object) -> tuple[str, DownloadReadProof, str]:
    clean = _clean_media_id(media_id)
    context = getattr(media_api, "context", None)
    if context is None:
        raise MediaPlaybackError(503, "media context is unavailable", "MEDIA_PLAYBACK_UNAVAILABLE")
    source = resolve_media_item_read_proof(context, clean)
    if source is None:
        raise MediaPlaybackError(404, "media item not found", "MEDIA_PLAYBACK_NOT_FOUND")
    suffix = source.path.suffix.lower()
    if suffix not in _PLAYABLE_EXTENSIONS:
        raise MediaPlaybackError(415, "media item is not playable", "MEDIA_PLAYBACK_UNSUPPORTED")
    media_type = "video" if suffix in _VIDEO_EXTENSIONS else "audio"
    return clean, source, media_type


def _parse_single_range(value: object, size: int) -> tuple[int, int] | None:
    raw = str(value or "").strip()
    if not raw:
        return None
    if not raw.startswith("bytes=") or "," in raw or size <= 0:
        raise ValueError("invalid range")
    spec = raw[6:].strip()
    if "-" not in spec:
        raise ValueError("invalid range")
    start_raw, end_raw = spec.split("-", 1)
    if not start_raw:
        try:
            suffix = int(end_raw)
        except ValueError as exc:
            raise ValueError("invalid range") from exc
        if suffix <= 0:
            raise ValueError("invalid range")
        start = max(0, size - suffix)
        return start, size - 1
    try:
        start = int(start_raw)
    except ValueError as exc:
        raise ValueError("invalid range") from exc
    if start < 0 or start >= size:
        raise ValueError("invalid range")
    if not end_raw:
        return start, size - 1
    try:
        end = int(end_raw)
    except ValueError as exc:
        raise ValueError("invalid range") from exc
    if end < start:
        raise ValueError("invalid range")
    return start, min(end, size - 1)


def _require_version(handle: BinaryIO, proof: DownloadReadProof, version: tuple[int, ...]) -> None:
    if verified_download_version(handle, proof) != version:
        raise DownloadReadError("media source changed")


def _read_verified_block(handle: BinaryIO, proof: DownloadReadProof,
                         version: tuple[int, ...], count: int) -> bytes:
    if not 0 < count <= _READ_BLOCK_BYTES:
        raise DownloadReadError("invalid media read size")
    _require_version(handle, proof, version)
    try:
        block = handle.read(count)
    except OSError as exc:
        raise DownloadReadError("media source changed or is unavailable") from exc
    # The actual block is not eligible for transmission until its descriptor
    # has passed the same version check after the read.
    _require_version(handle, proof, version)
    if len(block) != count:
        raise DownloadReadError("media source changed")
    return block


class HeadlessMediaPlaybackHttpMixin:
    """Issue bounded tickets and stream only indexed local video/audio media."""

    def _media_playback_error(self, exc: MediaPlaybackError) -> None:
        self._json(exc.status, {"ok": False, "error": str(exc), "code": exc.code})

    def _stream_media(self, media_id: str, ticket: str, *, head_only: bool = False) -> None:
        if not self._valid_host_header() or not self._browser_origin_allowed():
            self._json(401, {"ok": False, "error": "unauthorized"})
            return
        media_api = getattr(self, "media_api", None)
        if media_api is None:
            self._json(503, {"ok": False, "error": "media api is unavailable"})
            return
        try:
            clean = _clean_media_id(media_id)
        except MediaPlaybackError as exc:
            self._media_playback_error(exc)
            return
        entry = _MEDIA_PLAYBACK_TICKETS.lookup(ticket, clean)
        # Registry-only tokens used for capacity bookkeeping are not HTTP
        # authorizations unless issuance attached the original source proof.
        if entry is None or entry.proof is None or entry.descriptor_version is None:
            self._json(401, {"ok": False, "error": "invalid or expired playback ticket"})
            return
        try:
            _clean, source, _media_type = _playable_source(media_api, clean)
        except MediaPlaybackError as exc:
            self._media_playback_error(exc)
            return

        # The original ticket must never authorize a new version merely
        # because the same library path and ID happen to exist again.
        if source != entry.proof:
            self._media_playback_error(MediaPlaybackError(
                409, "media source changed or is unavailable", "MEDIA_PLAYBACK_SOURCE_CHANGED"))
            return
        try:
            handle = open_verified_download(source)
        except DownloadReadError:
            self._media_playback_error(MediaPlaybackError(
                409, "media source changed or is unavailable", "MEDIA_PLAYBACK_SOURCE_CHANGED"))
            return
        try:
            with handle:
                version = entry.descriptor_version
                size = source.size
                try:
                    _require_version(handle, source, version)
                except DownloadReadError:
                    self._media_playback_error(MediaPlaybackError(
                        409, "media source changed or is unavailable", "MEDIA_PLAYBACK_SOURCE_CHANGED"))
                    return
                try:
                    byte_range = _parse_single_range(self.headers.get("Range"), size) if not head_only else None
                except ValueError:
                    self.send_response(416)
                    self.send_header("Content-Range", f"bytes */{size}")
                    self.send_header("Content-Length", "0")
                    self.send_header("Accept-Ranges", "bytes")
                    self.send_header("Cache-Control", "no-store")
                    self.send_header("X-Content-Type-Options", "nosniff")
                    self.send_header("Referrer-Policy", "no-referrer")
                    self.end_headers()
                    return

                content_type = mimetypes.guess_type(source.path.name)[0] or "application/octet-stream"
                if byte_range is None:
                    start, end, status = 0, max(0, size - 1), 200
                    length = size
                else:
                    start, end = byte_range
                    status = 206
                    length = end - start + 1

                # Read and verify the first bounded buffer BEFORE success
                # headers. For small responses it is the entire body.
                remaining = 0 if head_only else length
                block = b""
                try:
                    if remaining:
                        if start:
                            handle.seek(start)
                        block = _read_verified_block(handle, source, version,
                                                     min(_READ_BLOCK_BYTES, remaining))
                    else:
                        _require_version(handle, source, version)
                except OSError:
                    self._media_playback_error(MediaPlaybackError(
                        409, "media source changed or is unavailable", "MEDIA_PLAYBACK_SOURCE_CHANGED"))
                    return

                self.send_response(status)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(length))
                self.send_header("Accept-Ranges", "bytes")
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("Referrer-Policy", "no-referrer")
                if status == 206:
                    self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
                self.end_headers()
                while remaining:
                    self.wfile.write(block)
                    remaining -= len(block)
                    if remaining:
                        # Do not hold the preceding block while reading its
                        # successor. No response-sized buffering or disk copy.
                        del block
                        try:
                            block = _read_verified_block(handle, source, version,
                                                         min(_READ_BLOCK_BYTES, remaining))
                        except DownloadReadError:
                            # Success headers are already on the wire. Do not
                            # send the changed block or another HTTP status;
                            # closing makes the declared length incomplete.
                            self.close_connection = True
                            return
        except (BrokenPipeError, ConnectionResetError, OSError):
            self.close_connection = True
            return

    def do_GET(self) -> None:  # noqa: N802
        parts = [part for part in urlsplit(self.path).path.split("/") if part]
        if len(parts) == 5 and parts[:3] == ["v1", "media", "playback"]:
            ticket, media_id = parts[3], parts[4]
            self._stream_media(media_id, ticket)
            return
        super().do_GET()

    def do_HEAD(self) -> None:  # noqa: N802
        parts = [part for part in urlsplit(self.path).path.split("/") if part]
        if len(parts) == 5 and parts[:3] == ["v1", "media", "playback"]:
            ticket, media_id = parts[3], parts[4]
            self._stream_media(media_id, ticket, head_only=True)
            return
        parent = getattr(super(), "do_HEAD", None)
        if parent is not None:
            parent()
        else:
            self.send_error(501, "Unsupported method ('HEAD')")

    def do_POST(self) -> None:  # noqa: N802
        parts = [part for part in urlsplit(self.path).path.split("/") if part]
        if not (
            len(parts) == 4
            and parts[:2] == ["v1", "media"]
            and parts[3] == "playback-ticket"
        ):
            super().do_POST()
            return
        if not self._authorized():
            self._json(401, {"ok": False, "error": "unauthorized"})
            return
        media_api = getattr(self, "media_api", None)
        if media_api is None:
            self._json(503, {"ok": False, "error": "media api is unavailable"})
            return
        try:
            media_id, source, media_type = _playable_source(media_api, parts[2])
            # Bind only an actually checked descriptor version. No path or
            # internal proof enters the opaque, short-lived response.
            with open_verified_download(source) as handle:
                version = verified_download_version(handle, source)
            ticket, ttl = _MEDIA_PLAYBACK_TICKETS.issue(
                media_id, proof=source, descriptor_version=version)
        except MediaPlaybackError as exc:
            self._media_playback_error(exc)
            return
        except OSError:
            self._media_playback_error(MediaPlaybackError(
                409, "media source changed or is unavailable", "MEDIA_PLAYBACK_SOURCE_CHANGED"))
            return
        self._json(
            200,
            {
                "ok": True,
                "playback": {
                    "mediaId": media_id,
                    "mediaType": media_type,
                    "url": f"/v1/media/playback/{ticket}/{media_id}",
                    "expiresInSeconds": ttl,
                },
            },
        )
