from __future__ import annotations

import mimetypes
import re
from urllib.parse import urlsplit

from headless_media_playback_http import (
    MediaPlaybackTicketRegistry,
    _READ_BLOCK_BYTES,
    _parse_single_range,
    _read_verified_block,
    _require_version,
)
from local_download_paths import DownloadReadError, DownloadReadProof, open_verified_download, verified_download_version
from media_library import resolve_media_item_read_proof

_MEDIA_ID_RE = re.compile(r"^[a-f0-9]{32}$")
_PLAYABLE_EXTENSIONS = frozenset(
    {
        ".mp4",
        ".mkv",
        ".webm",
        ".mov",
        ".m4v",
        ".avi",
        ".ts",
        ".mp3",
        ".m4a",
        ".aac",
        ".flac",
        ".wav",
        ".ogg",
        ".opus",
    }
)


class LearningPlaybackError(RuntimeError):
    def __init__(self, status: int, message: str, code: str) -> None:
        super().__init__(message)
        self.status = status
        self.code = code


class PlaybackTicketRegistry(MediaPlaybackTicketRegistry):
    """Independent learning registry; tokens never carry authority across routes."""


_PLAYBACK_TICKETS = PlaybackTicketRegistry()


def _clean_media_id(value: object) -> str:
    media_id = str(value or "").strip().lower()
    if not _MEDIA_ID_RE.fullmatch(media_id):
        raise LearningPlaybackError(400, "invalid media id", "LEARNING_INVALID_MEDIA_ID")
    return media_id


def _playable_source(learning_api, media_id: object) -> tuple[str, DownloadReadProof]:
    clean = _clean_media_id(media_id)
    source = resolve_media_item_read_proof(learning_api.context, clean)
    if source is None:
        raise LearningPlaybackError(404, "media item not found", "LEARNING_MEDIA_NOT_FOUND")
    if source.path.suffix.lower() not in _PLAYABLE_EXTENSIONS:
        raise LearningPlaybackError(415, "media item is not playable", "LEARNING_MEDIA_NOT_PLAYABLE")
    return clean, source


class HeadlessLearningMediaHttpMixin:
    """Issue bounded playback tickets and stream trusted local course media."""

    def _playback_error(self, exc: LearningPlaybackError) -> None:
        self._json(exc.status, {"ok": False, "error": str(exc), "code": exc.code})

    def _stream_learning_media(self, media_id: str, ticket: str, *, head_only: bool = False) -> None:
        if not self._valid_host_header() or not self._browser_origin_allowed():
            self._json(401, {"ok": False, "error": "unauthorized"})
            return
        learning_api = getattr(self, "learning_api", None)
        if learning_api is None:
            self._json(503, {"ok": False, "error": "learning api is unavailable"})
            return
        try:
            clean = _clean_media_id(media_id)
        except LearningPlaybackError as exc:
            self._playback_error(exc)
            return
        entry = _PLAYBACK_TICKETS.lookup(ticket, clean)
        # Registry-only tokens used for capacity bookkeeping are not HTTP
        # authorizations unless issuance attached the original source proof.
        if entry is None or entry.proof is None or entry.descriptor_version is None:
            self._json(401, {"ok": False, "error": "invalid or expired playback ticket"})
            return
        try:
            _clean, source = _playable_source(learning_api, clean)
        except LearningPlaybackError as exc:
            self._playback_error(exc)
            return

        # The original ticket must never authorize a new version merely
        # because the same library path and ID happen to exist again.
        if source != entry.proof:
            self._playback_error(LearningPlaybackError(
                409, "media source changed or is unavailable", "LEARNING_PLAYBACK_SOURCE_CHANGED"))
            return
        try:
            handle = open_verified_download(source)
        except DownloadReadError:
            self._playback_error(LearningPlaybackError(
                409, "media source changed or is unavailable", "LEARNING_PLAYBACK_SOURCE_CHANGED"))
            return
        try:
            with handle:
                version = entry.descriptor_version
                size = source.size
                try:
                    _require_version(handle, source, version)
                except DownloadReadError:
                    self._playback_error(LearningPlaybackError(
                        409, "media source changed or is unavailable", "LEARNING_PLAYBACK_SOURCE_CHANGED"))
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
                    self._playback_error(LearningPlaybackError(
                        409, "media source changed or is unavailable", "LEARNING_PLAYBACK_SOURCE_CHANGED"))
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
        if len(parts) == 5 and parts[:3] == ["v1", "learning", "playback"]:
            ticket, media_id = parts[3], parts[4]
            self._stream_learning_media(media_id, ticket)
            return
        super().do_GET()

    def do_HEAD(self) -> None:  # noqa: N802
        parts = [part for part in urlsplit(self.path).path.split("/") if part]
        if len(parts) == 5 and parts[:3] == ["v1", "learning", "playback"]:
            ticket, media_id = parts[3], parts[4]
            self._stream_learning_media(media_id, ticket, head_only=True)
            return
        parent = getattr(super(), "do_HEAD", None)
        if parent is not None:
            parent()
        else:
            self.send_error(501, "Unsupported method ('HEAD')")

    def do_POST(self) -> None:  # noqa: N802
        path = urlsplit(self.path).path
        parts = [part for part in path.split("/") if part]
        if not (len(parts) == 5 and parts[:3] == ["v1", "learning", "media"] and parts[4] == "playback-ticket"):
            super().do_POST()
            return
        if not self._authorized():
            self._json(401, {"ok": False, "error": "unauthorized"})
            return
        learning_api = getattr(self, "learning_api", None)
        if learning_api is None:
            self._json(503, {"ok": False, "error": "learning api is unavailable"})
            return
        try:
            media_id, source = _playable_source(learning_api, parts[3])
            # Actual issuance verifies and closes the original descriptor.
            # Never put the private proof or version in the ticket response.
            with open_verified_download(source) as handle:
                version = verified_download_version(handle, source)
            ticket, ttl = _PLAYBACK_TICKETS.issue(
                media_id, proof=source, descriptor_version=version)
        except LearningPlaybackError as exc:
            self._playback_error(exc)
            return
        except OSError:
            self._playback_error(LearningPlaybackError(
                409, "media source changed or is unavailable", "LEARNING_PLAYBACK_SOURCE_CHANGED"))
            return
        self._json(
            200,
            {
                "ok": True,
                "playback": {
                    "mediaId": media_id,
                    "url": f"/v1/learning/playback/{ticket}/{media_id}",
                    "expiresInSeconds": ttl,
                },
            },
        )
