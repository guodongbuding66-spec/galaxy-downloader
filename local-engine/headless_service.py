from __future__ import annotations

import argparse
import json
import math
import os
import queue
import re
import secrets
import signal
import threading
import time
import uuid
from contextlib import suppress
from dataclasses import dataclass, field
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from media_format_catalog import (
    build_media_format_catalog,
    exact_format_selector,
    public_media_format_catalog,
    validate_format_id,
)
from url_policy import validated_public_http_url
from native_media_output import MediaOutputError, MediaOutputSession, PublishedFolderReceipt, _dir_identity
from yt_dlp import YoutubeDL

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 17837
MAX_REQUEST_BYTES = 64 * 1024
MAX_QUEUE_SIZE = 25
MAX_JOBS = 500
MAX_EVENT_SUBSCRIBERS = 32
TERMINAL_STATES = frozenset({"completed", "failed", "cancelled"})
_JOB_ID_RE = re.compile(r"^[a-f0-9]{32}$")


class HeadlessServiceError(RuntimeError):
    pass


class HeadlessConflict(HeadlessServiceError):
    pass


class HeadlessCancelled(RuntimeError):
    pass


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _safe_host(value: str) -> str:
    try:
        return str(urlparse(value).hostname or "")[:160]
    except ValueError:
        return ""


def _safe_detail(value: object, limit: int = 1200) -> str:
    text = " ".join(str(value or "").replace("\x00", " ").split()).strip()
    text = re.sub(r"(?i)(authorization|api[-_ ]?key|token|secret)\s*[:=]\s*[^\s,;]+", r"\1=[REDACTED]", text)
    return text[:limit]


def _loopback_host(host: str) -> bool:
    return host.strip().lower() in {"127.0.0.1", "::1", "localhost"}


def _download_root(value: object | None = None) -> Path:
    raw = str(value or os.getenv("GALAXY_DOWNLOAD_DIR") or "").strip()
    root = Path(raw).expanduser() if raw else Path.home() / "Downloads" / "Galaxy"
    if root.is_symlink():
        raise HeadlessServiceError("download root cannot be a symbolic link")
    root = root.resolve(strict=False)
    root.mkdir(parents=True, exist_ok=True)
    return root


def _bounded_int(value: object, default: int, low: int, high: int) -> int:
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return default
    return max(low, min(parsed, high))


def _bounded_float(value: object, default: float, low: float, high: float) -> float:
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return default
    if not math.isfinite(parsed):
        return default
    return max(low, min(parsed, high))


def _set_event() -> threading.Event:
    event = threading.Event()
    event.set()
    return event


def _format_selector(payload: dict[str, Any]) -> str:
    include_audio = bool(payload.get("includeAudio", True))
    video_id = payload.get("videoFormatId")
    audio_id = payload.get("audioFormatId")
    if video_id or audio_id:
        clean_video = validate_format_id(video_id) if video_id else None
        clean_audio = validate_format_id(audio_id) if audio_id else None
        return exact_format_selector(
            video_format_id=clean_video,
            audio_format_id=clean_audio,
            include_audio=include_audio,
            selected_video_has_audio=bool(payload.get("selectedVideoHasAudio", not bool(clean_audio))),
        )
    return "bestvideo+bestaudio/best" if include_audio else "bestvideo/best"


def _collection_selection(payload: dict[str, Any]) -> tuple[str, tuple[int, ...]]:
    mode = str(payload.get("collectionMode") or "single").lower()
    if mode not in {"single", "all", "selected"}:
        raise HeadlessServiceError("unsupported collection mode")
    if mode != "selected":
        return mode, ()
    selected = payload.get("selectedItems")
    if not isinstance(selected, list) or not 1 <= len(selected) <= 10000:
        raise HeadlessServiceError("selected collection requires selectedItems")
    if any(type(index) is not int or not 1 <= index <= 100000 for index in selected):
        raise HeadlessServiceError("invalid selected collection index")
    return mode, tuple(dict.fromkeys(selected))


def _positive_output_index(value: object) -> int | None:
    return value if type(value) is int and 1 <= value <= 100000 else None


def _download_options(payload: dict[str, Any], root: Path, progress_hook) -> dict[str, Any]:
    mode, selection = _collection_selection(payload)
    options: dict[str, Any] = {
        "ignoreconfig": True,
        "quiet": True,
        "no_warnings": True,
        "continuedl": False,
        "retries": 5,
        "fragment_retries": 5,
        "concurrent_fragment_downloads": _bounded_int(payload.get("concurrentFragments"), 4, 1, 8),
        "format": _format_selector(payload),
        "paths": {"home": str(root)},
        "outtmpl": {"default": "%(title).180B [%(id)s].%(ext)s"},
        "progress_hooks": [progress_hook],
        "noplaylist": mode == "single",
    }
    if selection:
        options["playlist_items"] = ",".join(map(str, selection))
    elif mode == "single":
        # noplaylist alone does not restrict an explicit playlist link.
        options["playlist_items"] = "1"
    if bool(payload.get("includeSubtitle", False)):
        options["writesubtitles"] = True
        options["writeautomaticsub"] = True
        options["subtitlesformat"] = "srt/best"
        languages = payload.get("subtitleLanguages")
        if isinstance(languages, list):
            cleaned: list[str] = []
            for item in languages:
                language = str(item or "").strip()[:32]
                if language and re.fullmatch(r"[A-Za-z0-9_-]{1,32}", language) and language not in cleaned:
                    cleaned.append(language)
                if len(cleaned) >= 16:
                    break
            if cleaned:
                options["subtitleslangs"] = cleaned
    if bool(payload.get("includeCover", False)):
        options["writethumbnail"] = True
    rate_mbps = _bounded_int(payload.get("rateLimitMbps"), 0, 0, 10_000)
    if rate_mbps:
        options["ratelimit"] = rate_mbps * 1024 * 1024
    return options


def parse_media(source_url: object) -> dict[str, Any]:
    url = validated_public_http_url(str(source_url or ""))
    options = {
        "ignoreconfig": True,
        "quiet": True,
        "no_warnings": True,
        "skip_download": True,
        "noplaylist": True,
        "socket_timeout": 20,
        "retries": 2,
        "extractor_retries": 2,
        "playlistend": 50,
    }
    with YoutubeDL(options) as ydl:
        info = ydl.extract_info(url, download=False)
    if not isinstance(info, dict):
        raise HeadlessServiceError("parser did not return media metadata")
    formats = info.get("formats") if isinstance(info.get("formats"), list) else []
    catalog = public_media_format_catalog(build_media_format_catalog(formats))
    return {
        "success": True,
        "title": str(info.get("title") or info.get("fulltitle") or "")[:300],
        "platform": str(info.get("extractor_key") or info.get("extractor") or "")[:100],
        "durationSeconds": _bounded_int(info.get("duration"), 0, 0, 365 * 24 * 3600),
        "thumbnail": str(info.get("thumbnail") or "")[:2000],
        "formatCatalog": catalog,
    }


@dataclass
class HeadlessJob:
    job_id: str
    source_host: str
    state: str = "queued"
    progress: float = 0.0
    detail: str = ""
    file_name: str = ""
    output_outcome: str = ""
    verified_output_count: int = 0
    verified_item_count: int = 0
    expected_item_count: int | None = None
    recovery_directory_name: str = ""
    terminal_progress: float | None = field(default=None, repr=False)
    attempt: int = 1
    generation: int = 1
    created_at: str = field(default_factory=_utc_now)
    updated_at: str = field(default_factory=_utc_now)
    cancel_event: threading.Event = field(default_factory=threading.Event, repr=False)
    resume_event: threading.Event = field(default_factory=_set_event, repr=False)

    def public_payload(self) -> dict[str, Any]:
        return {
            "id": self.job_id,
            "sourceHost": self.source_host,
            "state": self.state,
            "progress": round(max(0.0, min(float(self.progress), 100.0)), 1),
            "detail": self.detail,
            "fileName": self.file_name,
            "outputOutcome": self.output_outcome,
            "verifiedOutputCount": self.verified_output_count,
            "verifiedItemCount": self.verified_item_count,
            "expectedItemCount": self.expected_item_count,
            "recoveryDirectoryName": self.recovery_directory_name,
            "attempt": max(1, int(self.attempt)),
            "createdAt": self.created_at,
            "updatedAt": self.updated_at,
        }


@dataclass(frozen=True)
class _DownloadSpec:
    source_url: str
    payload: dict[str, Any]


@dataclass(frozen=True)
class _QueuedDownload:
    job_id: str
    generation: int


class EventBroker:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._subscribers: dict[str, queue.Queue[dict[str, Any]]] = {}

    def subscribe(self) -> tuple[str, queue.Queue[dict[str, Any]]]:
        with self._lock:
            if len(self._subscribers) >= MAX_EVENT_SUBSCRIBERS:
                raise HeadlessServiceError("too many event subscribers")
            subscriber_id = uuid.uuid4().hex
            channel: queue.Queue[dict[str, Any]] = queue.Queue(maxsize=100)
            self._subscribers[subscriber_id] = channel
            return subscriber_id, channel

    def unsubscribe(self, subscriber_id: str) -> None:
        with self._lock:
            self._subscribers.pop(subscriber_id, None)

    def publish(self, event: dict[str, Any]) -> None:
        with self._lock:
            channels = list(self._subscribers.values())
        for channel in channels:
            try:
                channel.put_nowait(dict(event))
            except queue.Full:
                with suppress(queue.Empty):
                    channel.get_nowait()
                with suppress(queue.Full):
                    channel.put_nowait(dict(event))


class HeadlessRuntime:
    def __init__(self, download_root: Path, *, max_queue_size: int = MAX_QUEUE_SIZE) -> None:
        initial_root = Path(download_root).expanduser().absolute()
        if initial_root.is_symlink():
            raise HeadlessServiceError("download root cannot be a symbolic link")
        initial_root.mkdir(parents=True, exist_ok=True)
        self._download_identity = _dir_identity(initial_root)
        self.download_root = initial_root.resolve(strict=True)
        if _dir_identity(self.download_root) != self._download_identity:
            raise HeadlessServiceError("download root identity changed")
        self._capacity = max(1, min(int(max_queue_size), MAX_QUEUE_SIZE))
        self._queue: queue.Queue[_QueuedDownload | None] = queue.Queue(maxsize=self._capacity * 4)
        self._jobs: dict[str, HeadlessJob] = {}
        self._specs: dict[str, _DownloadSpec] = {}
        self._lock = threading.RLock()
        self._stopping = threading.Event()
        self._active_job: tuple[str, int] | None = None
        self.events = EventBroker()
        self._worker = threading.Thread(target=self._run, name="GalaxyHeadlessWorker", daemon=True)
        self._worker.start()

    def _logical_queued_locked(self) -> int:
        return sum(1 for item in self._jobs.values() if item.state == "queued")

    def _prune_locked(self) -> None:
        if len(self._jobs) <= MAX_JOBS:
            return
        removable = [item for item in self._jobs.values() if item.state in TERMINAL_STATES]
        removable.sort(key=lambda item: item.updated_at)
        for item in removable[: max(0, len(self._jobs) - MAX_JOBS)]:
            self._jobs.pop(item.job_id, None)
            self._specs.pop(item.job_id, None)

    def _put_token_locked(self, job: HeadlessJob) -> None:
        if self._queue.full():
            raise HeadlessServiceError("download queue is temporarily full")
        self._queue.put_nowait(_QueuedDownload(job.job_id, job.generation))

    def _touch_locked(
        self,
        job: HeadlessJob,
        *,
        state: str | None = None,
        detail: str | None = None,
    ) -> dict[str, Any]:
        if state is not None:
            job.state = state
        if detail is not None:
            job.detail = detail
        job.updated_at = _utc_now()
        return job.public_payload()

    def submit(self, payload: dict[str, Any]) -> HeadlessJob:
        if self._stopping.is_set():
            raise HeadlessServiceError("headless service is shutting down")
        if not isinstance(payload, dict):
            raise HeadlessServiceError("download request must be a JSON object")
        source = validated_public_http_url(str(payload.get("sourceUrl") or ""))
        _format_selector(payload)
        _collection_selection(payload)
        if payload.get("skipPreviouslyDownloaded"):
            raise HeadlessServiceError("headless archive skipping is not supported")
        job_id = uuid.uuid4().hex
        job = HeadlessJob(job_id=job_id, source_host=_safe_host(source))
        with self._lock:
            if self._stopping.is_set():
                raise HeadlessServiceError("headless service is shutting down")
            if self._logical_queued_locked() >= self._capacity:
                raise HeadlessServiceError("download queue is full")
            self._jobs[job_id] = job
            self._specs[job_id] = _DownloadSpec(source, dict(payload))
            try:
                self._put_token_locked(job)
            except Exception:
                self._jobs.pop(job_id, None)
                self._specs.pop(job_id, None)
                raise
            self._prune_locked()
            # The broker is bounded/nonblocking. Publish within the mutation
            # lock so a dequeued worker cannot emit running before queued.
            self.events.publish({"event": "job.queued", "job": job.public_payload()})
        return job

    def get(self, job_id: object) -> HeadlessJob | None:
        clean = str(job_id or "").strip().lower()
        if not _JOB_ID_RE.fullmatch(clean):
            return None
        with self._lock:
            return self._jobs.get(clean)

    def list_jobs(self, *, limit: int = 100) -> list[dict[str, Any]]:
        safe_limit = max(1, min(int(limit), 500))
        with self._lock:
            rows = [item.public_payload() for item in self._jobs.values()]
        rows.sort(key=lambda item: item["createdAt"], reverse=True)
        return rows[:safe_limit]

    def pause(self, job_id: object) -> HeadlessJob:
        job = self.get(job_id)
        if job is None:
            raise HeadlessServiceError("job not found")
        with self._lock:
            if job.state in {"paused", "pausing"}:
                snapshot = job.public_payload()
            elif job.state == "queued":
                job.generation += 1
                job.resume_event.clear()
                snapshot = self._touch_locked(job, state="paused", detail="paused")
            elif job.state == "running":
                job.resume_event.clear()
                snapshot = self._touch_locked(job, state="pausing", detail="pausing")
            else:
                raise HeadlessConflict(f"job cannot be paused from state {job.state}")
            self.events.publish({"event": "job.pause-requested", "job": snapshot})
        return job

    def resume(self, job_id: object) -> HeadlessJob:
        job = self.get(job_id)
        if job is None:
            raise HeadlessServiceError("job not found")
        with self._lock:
            if self._stopping.is_set():
                raise HeadlessServiceError("headless service is shutting down")
            if job.state not in {"paused", "pausing"}:
                raise HeadlessConflict(f"job cannot be resumed from state {job.state}")
            active = self._active_job == (job.job_id, job.generation)
            if active:
                job.resume_event.set()
                snapshot = self._touch_locked(job, state="running", detail="downloading")
            else:
                if self._logical_queued_locked() >= self._capacity:
                    raise HeadlessServiceError("download queue is full")
                if self._queue.full():
                    raise HeadlessServiceError("download queue is temporarily full")
                job.resume_event.set()
                snapshot = self._touch_locked(job, state="queued", detail="queued")
                self._put_token_locked(job)
            self.events.publish({"event": "job.resumed", "job": snapshot})
        return job

    def cancel(self, job_id: object) -> HeadlessJob:
        job = self.get(job_id)
        if job is None:
            raise HeadlessServiceError("job not found")
        with self._lock:
            if job.state in TERMINAL_STATES:
                return job
            # A worker may have dequeued a token while its job is still
            # queued. Invalidate that generation rather than treating a mere
            # reserved token as an admitted/running transfer.
            active = self._active_job == (job.job_id, job.generation) and job.state != "queued"
            job.cancel_event.set()
            job.resume_event.set()
            if active:
                snapshot = self._touch_locked(job, state="cancelling", detail="cancelling")
            else:
                job.generation += 1
                job.file_name = ""
                snapshot = self._touch_locked(job, state="cancelled", detail="cancelled")
            self.events.publish({"event": "job.cancel-requested", "job": snapshot})
        return job

    def retry(self, job_id: object) -> HeadlessJob:
        job = self.get(job_id)
        if job is None:
            raise HeadlessServiceError("job not found")
        with self._lock:
            if self._stopping.is_set():
                raise HeadlessServiceError("headless service is shutting down")
            if job.state not in {"failed", "cancelled"}:
                raise HeadlessConflict(f"job cannot be retried from state {job.state}")
            if job.job_id not in self._specs:
                raise HeadlessServiceError("job retry metadata is unavailable")
            if self._logical_queued_locked() >= self._capacity:
                raise HeadlessServiceError("download queue is full")
            if self._queue.full():
                raise HeadlessServiceError("download queue is temporarily full")
            job.generation += 1
            job.attempt = min(job.attempt + 1, 1_000_000)
            job.progress = 0.0
            job.file_name = ""
            job.output_outcome = ""
            job.verified_output_count = 0
            job.verified_item_count = 0
            job.expected_item_count = None
            job.recovery_directory_name = ""
            job.terminal_progress = None
            job.cancel_event = threading.Event()
            job.resume_event = _set_event()
            snapshot = self._touch_locked(job, state="queued", detail="queued")
            self._put_token_locked(job)
            self.events.publish({"event": "job.retried", "job": snapshot})
        return job

    def _status_locked(self) -> dict[str, Any]:
        rows = [item.public_payload() for item in self._jobs.values()]
        rows.sort(key=lambda item: item["createdAt"], reverse=True)
        active = None if self._active_job is None else self._owned_worker_locked(*self._active_job)
        return {
            "service": "Galaxy Headless API",
            "protocol": 2,
            "active": int(active is not None and active.state != "queued"),
            "queued": sum(1 for item in rows if item["state"] == "queued"),
            "paused": sum(1 for item in rows if item["state"] in {"paused", "pausing"}),
            "capacity": self._capacity,
            "jobs": rows[:50],
        }

    def status(self) -> dict[str, Any]:
        with self._lock:
            return self._status_locked()

    def subscribe_status(self) -> tuple[str, queue.Queue[dict[str, Any]], dict[str, Any]]:
        # No mutation can publish an event between subscription and this
        # initial status. The stream therefore cannot replay an older queued
        # event after an initial completed snapshot.
        with self._lock:
            subscriber_id, channel = self.events.subscribe()
            return subscriber_id, channel, self._status_locked()

    def job_snapshot(self, job_id: object) -> dict[str, Any] | None:
        with self._lock:
            job = self.get(job_id)
            return job.public_payload() if job is not None else None

    def _owned_worker_locked(self, job_id: str, generation: int) -> HeadlessJob | None:
        job = self._jobs.get(job_id)
        if (job is None or job.generation != generation or
                self._active_job != (job_id, generation) or job.state in TERMINAL_STATES):
            return None
        return job

    def _claim_queued(self, task: _QueuedDownload) -> bool:
        """Atomically admit the dequeued generation; stale tokens cannot start I/O."""
        with self._lock:
            job = self._owned_worker_locked(task.job_id, task.generation)
            if (job is None or job.state != "queued" or self._stopping.is_set() or
                    job.cancel_event.is_set() or not job.resume_event.is_set()):
                return False
            snapshot = self._touch_locked(job, state="running", detail="downloading")
            self.events.publish({"event": "job.updated", "job": snapshot})
            return True

    def _wait_if_paused(self, job_id: str, generation: int) -> bool:
        while not self._stopping.is_set():
            with self._lock:
                job = self._owned_worker_locked(job_id, generation)
                if job is None:
                    return False
                if job.cancel_event.is_set():
                    raise HeadlessCancelled("download cancelled")
                if job.resume_event.is_set() and job.state == "running":
                    return True
                if job.state != "paused":
                    snapshot = self._touch_locked(job, state="paused", detail="paused")
                    self.events.publish({"event": "job.paused", "job": snapshot})
                resume_event = job.resume_event
            resume_event.wait(timeout=0.2)
        raise HeadlessCancelled("headless service is shutting down")

    def _commit_progress(self, task: _QueuedDownload, *, progress: float, detail: str, file_name: str) -> None:
        while True:
            if not self._wait_if_paused(task.job_id, task.generation):
                raise HeadlessCancelled("download superseded")
            with self._lock:
                job = self._owned_worker_locked(task.job_id, task.generation)
                if job is None or job.cancel_event.is_set() or self._stopping.is_set():
                    raise HeadlessCancelled("download cancelled or superseded")
                # A new pause may have been accepted after the wait returned.
                # Stay in the hook until the owner really resumes.
                if job.state != "running" or not job.resume_event.is_set():
                    continue
                job.progress = max(0.0, min(progress, 99.0))
                job.file_name = file_name
                snapshot = self._touch_locked(job, detail=detail)
                self.events.publish({"event": "job.updated", "job": snapshot})
                return

    def _commit_terminal(self, task: _QueuedDownload, state: str, detail: str, file_name: str = "", *,
                         publications: tuple[tuple[PublishedFolderReceipt, int | None], ...] = (),
                         cancelled_mode: str = "", selected: tuple[int, ...] = (),
                         cancelled_expected: int | None = None,
                         verified_completion_paths: tuple[Path, ...] = ()) -> None:
        """Check control and ownership under the lock that commits the terminal state."""
        def surviving_publications(eligible: set[Path] | None = None) -> dict[Path, set[int]]:
            surviving: dict[Path, set[int]] = {}
            for publication, index in publications:
                if eligible is not None and publication.path not in eligible:
                    continue
                if publication.current_folder() is None:
                    continue
                indexes = surviving.setdefault(publication.path, set())
                if index is not None:
                    indexes.add(index)
            return surviving

        def verified_item_count(surviving: dict[Path, set[int]]) -> int:
            valid_indexes = {next(iter(indexes)) for indexes in surviving.values() if len(indexes) == 1}
            if cancelled_mode == "selected":
                return len(valid_indexes.intersection(selected))
            if cancelled_mode == "single":
                return min(1, len(surviving))
            return len(valid_indexes)

        while True:
            with self._lock:
                job = self._owned_worker_locked(task.job_id, task.generation)
                if job is None:
                    return
                cancelled = job.cancel_event.is_set() or self._stopping.is_set() or state == "cancelled"
                if cancelled:
                    job.file_name = ""
                    job.output_outcome = "cancelled"
                    # Only this attempt's actual primary publication events
                    # have immutable final-path identity evidence. A cancel
                    # may race with finish or a pending terminal pause, so
                    # recheck these final identities now, without the stage.
                    surviving = surviving_publications()
                    job.verified_output_count = len(surviving)
                    job.verified_item_count = verified_item_count(surviving)
                    job.expected_item_count = cancelled_expected
                    # Terminal task progress describes verified completion
                    # when the requested denominator is known, not bytes
                    # downloaded into staging. Cancellation never earns 100%.
                    if cancelled_expected is not None and cancelled_expected > 0:
                        job.progress = min(99.0, 100.0 * job.verified_item_count / cancelled_expected)
                    else:
                        job.progress = min(99.0, max(0.0, job.progress))
                    cancelled_detail = "cancelled"
                    if surviving:
                        cancelled_detail += (f"; verified final files preserved in download folder: {len(surviving)}"
                                             "; whole task not confirmed complete")
                    if job.recovery_directory_name:
                        cancelled_detail += "; temporary files retained beside download folder"
                    snapshot = self._touch_locked(job, state="cancelled", detail=cancelled_detail)
                elif state == "completed" and (job.state != "running" or not job.resume_event.is_set()):
                    # Completion is not published while a pause is accepted.
                    # A later resume or cancel determines the terminal result.
                    if job.state != "paused":
                        paused = self._touch_locked(job, state="paused", detail="paused after download; files retained; resume to finalize status")
                        self.events.publish({"event": "job.paused", "job": paused})
                    resume_event = job.resume_event
                    snapshot = None
                else:
                    if state == "completed":
                        # A successful publication is not a permanent promise:
                        # the destination may change while completion is paused.
                        # Recheck only the immutable, original completion paths
                        # now; do not count replacements, aliases or new files.
                        proposed = set(verified_completion_paths)
                        surviving = surviving_publications(proposed)
                        items = verified_item_count(surviving)
                        if (surviving and set(surviving) == proposed and len(surviving) == job.verified_output_count
                                and items == job.verified_item_count):
                            job.progress = 100.0
                            job.file_name = file_name
                        else:
                            state = "failed"
                            job.output_outcome = "partial" if surviving else "no-output"
                            job.verified_output_count = len(surviving)
                            job.verified_item_count = items
                            expected = job.expected_item_count
                            job.progress = (min(99.0, 100.0 * items / expected)
                                            if expected and expected > 0 else 0.0)
                            job.file_name = next((path.name[:240] for path in reversed(verified_completion_paths)
                                                  if path in surviving), "")
                            completion_diagnostics = detail.partition(";")[2]
                            detail = (f"partial: {len(surviving)} verified final file(s); other outputs not confirmed"
                                      if surviving else "no confirmed final output")
                            detail += "; final output identity changed before completion; existing files preserved"
                            if completion_diagnostics:
                                detail += ";" + completion_diagnostics
                    else:
                        if job.terminal_progress is not None:
                            job.progress = job.terminal_progress
                        job.file_name = file_name if job.verified_output_count and state == "failed" else ""
                    snapshot = self._touch_locked(job, state=state, detail=detail)
                if snapshot is not None:
                    self.events.publish({"event": "job.updated", "job": snapshot})
                    return
            resume_event.wait(timeout=0.2)

    def _worker_cancelled(self, task: _QueuedDownload) -> bool:
        with self._lock:
            job = self._owned_worker_locked(task.job_id, task.generation)
            return job is None or job.cancel_event.is_set() or self._stopping.is_set()

    def _execute(self, task: _QueuedDownload) -> None:
        # A progress event and prepare_filename are not receipts. Keep safe
        # metadata separately and only admit an actual final post_hook path.
        session: MediaOutputSession | None = None
        final_paths: list[Path] = []
        move_metadata: dict[Path, dict[str, Any]] = {}
        verified: list[dict[str, Any]] = []
        state, detail, outcome = "failed", "no confirmed final output", "no-output"
        expected: int | None = None
        verified_items = 0
        progress_override: float | None = None
        recovery = ""
        admitted = False
        mode = ""
        selection: tuple[int, ...] = ()
        info = None
        receipts: list[dict[str, Any]] = []

        def progress_hook(event: dict[str, Any]) -> None:
            status = str(event.get("status") or "")
            total = _bounded_float(
                event.get("total_bytes") or event.get("total_bytes_estimate"),
                0.0, 0.0, 10**15,
            )
            downloaded = _bounded_float(event.get("downloaded_bytes"), 0.0, 0.0, 10**15)
            progress = downloaded * 100.0 / total if total > 0 else 0.0
            status_detail = "merging" if status == "finished" else "downloading"
            self._commit_progress(task, progress=progress, detail=status_detail, file_name="")

        def capture_move(event: dict[str, Any]) -> None:
            if not self._wait_if_paused(task.job_id, task.generation):
                raise HeadlessCancelled("download superseded")
            if event.get("status") != "finished" or event.get("postprocessor") not in {"MoveFiles", "MoveFilesAfterDownload"}:
                return
            info = event.get("info_dict")
            if not isinstance(info, dict):
                return
            raw = info.get("filepath") or info.get("_filename")
            if not isinstance(raw, str) or not raw:
                return
            path = Path(raw)
            finaldir = info.get("__finaldir")
            if isinstance(finaldir, str) and finaldir:
                path = Path(finaldir) / path.name
            path = path.absolute()
            receipt = {
                "id": info.get("id"), "extractor_key": info.get("extractor_key"),
                "playlist_index": _positive_output_index(info.get("playlist_index")),
                "playlist_count": _positive_output_index(info.get("playlist_count")),
            }
            if tracking_id:
                # Do not retain the full extractor info (may contain signed
                # source URLs and private request data).
                from headless_course_metadata_tracking import _udemy_metadata
                receipt["course_metadata"] = _udemy_metadata(info)
            move_metadata[path] = receipt

        def capture_final(filename: str) -> None:
            if not self._wait_if_paused(task.job_id, task.generation):
                raise HeadlessCancelled("download superseded")
            if isinstance(filename, str) and filename:
                path = Path(filename).absolute()
                if path not in final_paths:
                    final_paths.append(path)

        tracking_id = ""
        try:
            with self._lock:
                spec = self._specs.get(task.job_id)
            if spec is None or not self._claim_queued(task):
                return
            admitted = True
            if not self._wait_if_paused(task.job_id, task.generation):
                raise HeadlessCancelled("download superseded")
            mode, selection = _collection_selection(spec.payload)
            if _dir_identity(self.download_root) != self._download_identity:
                raise MediaOutputError("download directory changed; original files preserved")
            if spec.payload.get("_outputTrackingId") not in (None, ""):
                from headless_output_tracking import _clean_tracking_id
                tracking_id = _clean_tracking_id(spec.payload["_outputTrackingId"])
            # Keep authorization/format/extractor option wrappers, but defer
            # the legacy tracking hooks until the receipt is genuinely in the
            # final directory. A staged file must not enter the course library.
            payload = dict(spec.payload)
            payload.pop("_outputTrackingId", None)
            options = _download_options(payload, self.download_root, progress_hook)
            # The shared native guard expects absolute templates under the
            # original root. Headless options use a relative default template.
            template_value = options.get("outtmpl")
            templates = dict(template_value) if isinstance(template_value, dict) else {"default": str(template_value or "")}
            options["outtmpl"] = {
                key: str(self.download_root / value) if not Path(value).is_absolute() else value
                for key, value in templates.items()
            }
            if not self._wait_if_paused(task.job_id, task.generation):
                raise HeadlessCancelled("download superseded")
            # Receipt reuse is deliberately disabled for headless jobs.
            # The state directory argument is unused in this mode; no new
            # persistent key or source fingerprint is written.
            session = MediaOutputSession(
                self.download_root, self.download_root, spec.payload,
                "headless-v1", lambda: self._worker_cancelled(task),
            )
            session.can_reuse = False
            if session.identity != self._download_identity:
                raise MediaOutputError("download directory changed; original files preserved")
            options = session.embedded_options(options)
            options["postprocessor_hooks"] = [*(options.get("postprocessor_hooks") or []), capture_move]
            options["post_hooks"] = [*(options.get("post_hooks") or []), capture_final]
            if not self._wait_if_paused(task.job_id, task.generation):
                raise HeadlessCancelled("download superseded")
            with YoutubeDL(options) as ydl:
                if not self._wait_if_paused(task.job_id, task.generation):
                    raise HeadlessCancelled("download superseded")
                info = ydl.extract_info(spec.source_url, download=True)
            if not self._wait_if_paused(task.job_id, task.generation):
                raise HeadlessCancelled("download superseded")
            receipts = [{"filepath": path, **move_metadata.get(path, {})} for path in final_paths]
            # Final callback proves a postprocessed output path; the shared
            # guard still checks current bytes, file/root identity and
            # ownership before the actual atomic no-replace publication.
            for receipt in session.publish_receipts(receipts):
                path = receipt["filepath"]
                try:
                    session.verify_published(path)
                except (OSError, RuntimeError, ValueError):
                    session.conflicts.append("final output identity changed")
                    continue
                verified.append(receipt)
                if tracking_id:
                    from headless_output_tracking import _record_output
                    from headless_course_metadata_tracking import _record_published_metadata
                    _record_output(tracking_id, self.download_root, path)
                    metadata = receipt.get("course_metadata")
                    if isinstance(metadata, dict):
                        _record_published_metadata(tracking_id, self.download_root, path, metadata)

            indexes = {_positive_output_index(item.get("playlist_index")) for item in verified}
            indexes.discard(None)
            counts = {_positive_output_index(item.get("playlist_count")) for item in receipts}
            counts.discard(None)
            is_collection = isinstance(info, dict) and (info.get("_type") in {"playlist", "multi_video"} or "entries" in info)
            if mode == "selected":
                expected = len(selection)
                verified_items = len(indexes.intersection(selection))
                complete = indexes == set(selection) and len(verified) == expected
            elif mode == "single":
                expected = 1
                verified_items = min(1, len(verified))
                complete = len(verified) == 1 and (not is_collection or indexes == {1})
            elif is_collection:
                top_count = _positive_output_index(info.get("playlist_count"))
                if top_count is not None:
                    counts.add(top_count)
                if not counts and isinstance(info.get("entries"), list):
                    counts.add(len(info["entries"]))
                expected = next(iter(counts)) if len(counts) == 1 else None
                verified_items = len(indexes)
                complete = bool(expected and len(verified) == expected and indexes == set(range(1, expected + 1)))
            else:
                expected = 1
                verified_items = min(1, len(verified))
                complete = len(verified) == 1
            if not verified:
                outcome, detail, progress_override = "no-output", "no confirmed final output", 0.0
            elif complete and not session.conflicts:
                state, outcome = "completed", "complete"
                detail = f"completed: {len(verified)} verified final file(s)"
            else:
                outcome = "partial"
                detail = f"partial: {len(verified)} verified final file(s); other outputs not confirmed"
                if expected:
                    progress_override = min(99.0, 100.0 * verified_items / expected)
            if session.conflicts:
                detail += "; existing files preserved; output conflict or identity check failed"
            if session.warnings:
                detail += "; additional output metadata could not be saved"
        except HeadlessCancelled:
            state, detail, outcome = "cancelled", "cancelled", "cancelled"
        except Exception as exc:
            state, detail, outcome = "failed", _safe_detail(exc), "failed"
            # The public job status should not expose private filesystem
            # locations or a signed URL. Keep the safe host and diagnostic.
            paths = [str(self.download_root)]
            if session is not None:
                paths.append(str(session.stage))
            for private_path in paths:
                detail = detail.replace(private_path, "[download location]")
            detail = re.sub(r"https?://[^\s]+", lambda match: _safe_host(match.group()) or "[source]", detail, flags=re.I)
        finally:
            # The shared publisher may raise on cancellation between two
            # atomic publications, before its return list can reach the
            # normal verifier. Capture only explicit, successful current-
            # attempt publications; never scan or infer from final names.
            # Keep immutable final evidence even if finish removes staging
            # or a pending completion is cancelled later.
            publications: list[tuple[PublishedFolderReceipt, int | None]] = []
            if session is not None:
                for receipt in session.published_primary_receipts():
                    try:
                        path = Path(receipt["filepath"])
                        path.relative_to(session.root)
                        publication = session.verified_folder_receipt(path)
                    except (OSError, RuntimeError, ValueError):
                        continue
                    publications.append((publication, _positive_output_index(receipt.get("playlist_index"))))
            cancelled_mode = mode
            cancelled_expected = expected
            if mode == "selected":
                cancelled_expected = len(selection)
            elif mode == "single":
                cancelled_expected = 1
            elif isinstance(info, dict):
                if info.get("_type") in {"playlist", "multi_video"} or "entries" in info:
                    counts = {_positive_output_index(item.get("playlist_count")) for item in receipts}
                    counts.discard(None)
                    top_count = _positive_output_index(info.get("playlist_count"))
                    if top_count is not None:
                        counts.add(top_count)
                    if not counts and isinstance(info.get("entries"), list):
                        counts.add(len(info["entries"]))
                    cancelled_expected = next(iter(counts)) if len(counts) == 1 else None
                else:
                    cancelled_mode, cancelled_expected = "single", 1
            if session is not None:
                try:
                    retained = session.finish()
                    if retained is not None and retained == session.recovery_directory():
                        recovery = retained.name
                except (OSError, RuntimeError, ValueError):
                    # Keep any uncertain staging content rather than delete
                    # it. No guessed recovery location goes into API status.
                    pass
            if admitted:
                with self._lock:
                    job = self._owned_worker_locked(task.job_id, task.generation)
                    if job is not None:
                        job.output_outcome = outcome
                        job.verified_output_count = len(verified)
                        job.verified_item_count = verified_items
                        job.expected_item_count = expected
                        job.recovery_directory_name = recovery
                        job.terminal_progress = progress_override
                if recovery:
                    detail += "; temporary files retained beside download folder"
                final_name = verified[-1]["filepath"].name[:240] if verified else ""
                self._commit_terminal(task, state, detail, final_name, publications=tuple(publications),
                                      cancelled_mode=cancelled_mode, selected=selection,
                                      cancelled_expected=cancelled_expected,
                                      verified_completion_paths=tuple(Path(item["filepath"]) for item in verified)
                                      if state == "completed" else ())

    def _run(self) -> None:
        while not self._stopping.is_set():
            try:
                item = self._queue.get(timeout=0.5)
            except queue.Empty:
                continue
            try:
                if item is None:
                    return
                with self._lock:
                    job = self._jobs.get(item.job_id)
                    if job is None or job.generation != item.generation or job.state != "queued":
                        continue
                    self._active_job = (item.job_id, item.generation)
                try:
                    self._execute(item)
                finally:
                    with self._lock:
                        if self._active_job == (item.job_id, item.generation):
                            self._active_job = None
            finally:
                self._queue.task_done()

    def stop(self) -> None:
        with self._lock:
            # Serialize shutdown with token admission; an old reserved token
            # must not cancel a newer generation queued under the same ID.
            self._stopping.set()
            if self._active_job is not None:
                job = self._owned_worker_locked(*self._active_job)
                if job is not None:
                    job.cancel_event.set()
                    job.resume_event.set()
                    if job.state == "queued":
                        job.generation += 1
                        snapshot = self._touch_locked(job, state="cancelled", detail="cancelled")
                        self.events.publish({"event": "job.updated", "job": snapshot})
        with suppress(queue.Full):
            self._queue.put_nowait(None)
        if self._worker.is_alive():
            self._worker.join(timeout=3.0)


def _job_action_id(path: str, action: str) -> str | None:
    prefix = "/v1/jobs/"
    suffix = f"/{action}"
    if not path.startswith(prefix) or not path.endswith(suffix):
        return None
    job_id = path[len(prefix) : -len(suffix)].strip("/")
    return job_id or None


class HeadlessRequestHandler(BaseHTTPRequestHandler):
    server_version = "GalaxyHeadless/2"

    @property
    def runtime(self) -> HeadlessRuntime:
        return self.server.runtime  # type: ignore[attr-defined]

    @property
    def auth_token(self) -> str:
        return self.server.auth_token  # type: ignore[attr-defined]

    @property
    def bound_host(self) -> str:
        return self.server.bound_host  # type: ignore[attr-defined]

    def log_message(self, format: str, *args) -> None:  # noqa: A002
        return

    def _browser_origin_allowed(self) -> bool:
        origin = str(self.headers.get("Origin") or "").strip()
        return not origin

    def _valid_host_header(self) -> bool:
        raw = str(self.headers.get("Host") or "").strip()
        if not raw:
            return False
        candidate = raw
        if candidate.startswith("[") and "]" in candidate:
            candidate = candidate[1 : candidate.index("]")]
        elif ":" in candidate:
            candidate = candidate.rsplit(":", 1)[0]
        candidate = candidate.strip().lower()
        if _loopback_host(self.bound_host):
            return _loopback_host(candidate)
        return candidate == self.bound_host.lower() or _loopback_host(candidate)

    def _authorized(self) -> bool:
        if not self._valid_host_header() or not self._browser_origin_allowed():
            return False
        if not self.auth_token:
            return True
        header = str(self.headers.get("Authorization") or "")
        if not header.startswith("Bearer "):
            return False
        return secrets.compare_digest(header[7:].strip(), self.auth_token)

    def _json(self, status: int, payload: dict[str, Any]) -> None:
        body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _read_json(self) -> dict[str, Any]:
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError as exc:
            raise HeadlessServiceError("invalid Content-Length") from exc
        if length <= 0 or length > MAX_REQUEST_BYTES:
            raise HeadlessServiceError("request body is empty or too large")
        raw = self.rfile.read(length)
        try:
            payload = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError) as exc:
            raise HeadlessServiceError("request body is not valid JSON") from exc
        if not isinstance(payload, dict):
            raise HeadlessServiceError("request JSON must be an object")
        return payload

    def _sse(self) -> None:
        try:
            subscriber_id, channel, initial_status = self.runtime.subscribe_status()
        except HeadlessServiceError as exc:
            self._json(429, {"ok": False, "error": str(exc)})
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "keep-alive")
        self.send_header("X-Accel-Buffering", "no")
        self.end_headers()
        deadline = time.monotonic() + 60
        try:
            initial = json.dumps(
                {"event": "status", "status": initial_status},
                ensure_ascii=False,
                separators=(",", ":"),
            )
            self.wfile.write(f"data:{initial}\n\n".encode("utf-8"))
            self.wfile.flush()
            while time.monotonic() < deadline:
                try:
                    event = channel.get(timeout=10)
                    encoded = json.dumps(event, ensure_ascii=False, separators=(",", ":"))
                    self.wfile.write(f"data:{encoded}\n\n".encode("utf-8"))
                except queue.Empty:
                    self.wfile.write(b":keepalive\n\n")
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, OSError):
            return
        finally:
            self.runtime.events.unsubscribe(subscriber_id)

    def do_GET(self) -> None:  # noqa: N802
        path = self.path.split("?", 1)[0]
        if path in {"/health", "/v1/health"}:
            self._json(200, {"ok": True, "service": "Galaxy Headless API", "protocol": 2})
            return
        if not self._authorized():
            self._json(401, {"ok": False, "error": "unauthorized"})
            return
        if path == "/v1/status":
            self._json(200, {"ok": True, **self.runtime.status()})
            return
        if path == "/v1/jobs":
            self._json(200, {"ok": True, "jobs": self.runtime.list_jobs()})
            return
        if path == "/v1/events":
            self._sse()
            return
        if path.startswith("/v1/jobs/"):
            job = self.runtime.job_snapshot(path.split("/", 3)[-1])
            if job is None:
                self._json(404, {"ok": False, "error": "job not found"})
            else:
                self._json(200, {"ok": True, "job": job})
            return
        self._json(404, {"ok": False, "error": "not found"})

    def do_POST(self) -> None:  # noqa: N802
        path = self.path.split("?", 1)[0]
        if not self._authorized():
            self._json(401, {"ok": False, "error": "unauthorized"})
            return
        try:
            for action in ("cancel", "pause", "resume", "retry"):
                job_id = _job_action_id(path, action)
                if job_id is None:
                    continue
                if action == "cancel":
                    job = self.runtime.cancel(job_id)
                    status = 200
                elif action == "pause":
                    job = self.runtime.pause(job_id)
                    status = 200
                elif action == "resume":
                    job = self.runtime.resume(job_id)
                    status = 200
                else:
                    job = self.runtime.retry(job_id)
                    status = 202
                self._json(status, {"ok": True, "job": self.runtime.job_snapshot(job.job_id) or job.public_payload()})
                return

            payload = self._read_json()
            if path == "/v1/parse":
                result = parse_media(payload.get("sourceUrl"))
                self._json(200, {"ok": True, "result": result})
                return
            if path == "/v1/download":
                job = self.runtime.submit(payload)
                self._json(202, {"ok": True, "job": self.runtime.job_snapshot(job.job_id) or job.public_payload()})
                return
            self._json(404, {"ok": False, "error": "not found"})
        except HeadlessConflict as exc:
            self._json(409, {"ok": False, "error": _safe_detail(exc)})
        except HeadlessServiceError as exc:
            detail = _safe_detail(exc)
            status = 404 if detail == "job not found" else 429 if "queue" in detail and "full" in detail else 400
            self._json(status, {"ok": False, "error": detail})
        except Exception as exc:
            self._json(502, {"ok": False, "error": _safe_detail(exc)})


class GalaxyHeadlessServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, address, runtime: HeadlessRuntime, auth_token: str, bound_host: str) -> None:
        self.runtime = runtime
        self.auth_token = auth_token
        self.bound_host = bound_host
        super().__init__(address, HeadlessRequestHandler)


def run_server(
    *,
    host: str = DEFAULT_HOST,
    port: int = DEFAULT_PORT,
    download_root: Path | None = None,
    auth_token: str = "",
) -> int:
    clean_host = str(host or DEFAULT_HOST).strip()
    clean_port = _bounded_int(port, DEFAULT_PORT, 1, 65535)
    token = str(auth_token or "").strip()
    if not _loopback_host(clean_host) and len(token) < 24:
        raise HeadlessServiceError("a bearer token with at least 24 characters is required for non-loopback binding")
    runtime = HeadlessRuntime(download_root or _download_root())
    server = GalaxyHeadlessServer((clean_host, clean_port), runtime, token, clean_host)
    stopping = threading.Event()

    def stop_handler(_signum, _frame) -> None:
        if stopping.is_set():
            return
        stopping.set()
        threading.Thread(target=server.shutdown, daemon=True).start()

    for signal_name in ("SIGINT", "SIGTERM"):
        value = getattr(signal, signal_name, None)
        if value is not None:
            with suppress(OSError, RuntimeError, ValueError):
                signal.signal(value, stop_handler)
    try:
        print(f"Galaxy Headless API listening on {clean_host}:{clean_port}", flush=True)
        server.serve_forever(poll_interval=0.5)
    finally:
        server.server_close()
        runtime.stop()
    return 0


def run_headless_service_self_test() -> None:
    from unittest.mock import patch

    assert _loopback_host("127.0.0.1") is True
    assert _loopback_host("::1") is True
    assert _loopback_host("example.com") is False
    assert _bounded_int("99", 4, 1, 8) == 8
    assert _format_selector({"includeAudio": True}) == "bestvideo+bestaudio/best"
    assert _format_selector({"includeAudio": False}) == "bestvideo/best"
    assert _format_selector(
        {"includeAudio": True, "videoFormatId": "399", "audioFormatId": "251", "selectedVideoHasAudio": False}
    ) == "399+251"
    unsafe_rejected = False
    try:
        _format_selector({"videoFormatId": "137+251"})
    except Exception:
        unsafe_rejected = True
    assert unsafe_rejected, "unsafe exact format selector was accepted"
    assert _job_action_id("/v1/jobs/" + "a" * 32 + "/pause", "pause") == "a" * 32

    with patch("headless_service.validated_public_http_url", side_effect=str):
        class FakeYdl:
            def __init__(self, _options) -> None:
                pass

            def __enter__(self):
                return self

            def __exit__(self, *_args) -> None:
                return None

            def extract_info(self, _url, download=False):
                assert download is False
                return {"title": "Demo", "duration": 10, "formats": []}

        with patch("headless_service.YoutubeDL", FakeYdl):
            parsed = parse_media("https://example.com/video")
            assert parsed["title"] == "Demo" and parsed["durationSeconds"] == 10

    runtime = HeadlessRuntime(Path.cwd(), max_queue_size=1)
    try:
        with patch("headless_service.validated_public_http_url", side_effect=str):
            job = runtime.submit({"sourceUrl": "https://example.com/video"})
            cancelled = runtime.cancel(job.job_id)
            assert cancelled.state in {"cancelled", "cancelling"}
            assert runtime.get("../bad") is None
    finally:
        runtime.stop()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="galaxy-headless", description="Galaxy Local Engine headless API")
    parser.add_argument("--host", default=os.getenv("GALAXY_HEADLESS_HOST", DEFAULT_HOST))
    parser.add_argument("--port", type=int, default=int(os.getenv("GALAXY_HEADLESS_PORT", str(DEFAULT_PORT))))
    parser.add_argument("--download-dir", default=os.getenv("GALAXY_DOWNLOAD_DIR", ""))
    parser.add_argument("--self-test", action="store_true")
    args = parser.parse_args(argv)
    if args.self_test:
        run_headless_service_self_test()
        print("Headless service self-test passed")
        return 0
    token = os.getenv("GALAXY_HEADLESS_TOKEN", "")
    root = _download_root(args.download_dir)
    return run_server(host=args.host, port=args.port, download_root=root, auth_token=token)


if __name__ == "__main__":
    raise SystemExit(main())
