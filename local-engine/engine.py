from __future__ import annotations

import os
import re
import subprocess
import sys
import threading
import tkinter as tk
from dataclasses import asdict, dataclass
from pathlib import Path
from tkinter import messagebox, ttk
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse

from yt_dlp import YoutubeDL
from yt_dlp.utils import DownloadCancelled

from bridge import LocalBridge, bridge_is_running, post_job_to_running_engine
from job_scheduler import media_worker_running, media_worker_slot_busy
from desktop_task_identity import begin_task_ui_run, invalidate_task_ui_run, mark_task_ui_metrics_ready
from external_ytdlp import (
    ExternalYtDlpError,
    build_external_command,
    download_with_external_ytdlp,
    external_ytdlp_path,
)
from native_media_output import (
    CancelledFolderNavigation, MediaOutputSession, PublishedFolderReceipt,
    current_session, use_session, MediaOutputError,
)
from wechat_channels import WeChatChannelsError, download_wechat_channels, is_wechat_channels_url

_galaxy_native_media_output_guard = True
APP_NAME = "Galaxy Local Engine"
PROTOCOL = "galaxy-downloader"
SUPPORTED_BROWSERS = {"none", "edge", "chrome", "firefox", "brave", "chromium", "opera", "vivaldi"}
COLLECTION_MODES = {"single", "all", "selected"}
MAX_SELECTED_COLLECTION_ITEMS = 500


def resource_path(name: str) -> Path:
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    return base / name


def read_version() -> str:
    path = resource_path("VERSION")
    try:
        version = path.read_text(encoding="utf-8").strip()
    except OSError as exc:
        raise RuntimeError(f"Missing bundled VERSION file: {path}") from exc
    if not re.fullmatch(r"\d+\.\d+\.\d+", version):
        raise RuntimeError(f"Invalid VERSION value: {version!r}")
    return version


VERSION = read_version()


@dataclass(frozen=True)
class Job:
    source_url: str
    video_quality: str = "best"
    audio_quality: str = "best"
    include_audio: bool = True
    include_subtitle: bool = False
    subtitle_lang: str | None = None
    include_cover: bool = False
    browser: str = "none"
    collection_mode: str = "single"
    collection_items: tuple[int, ...] = ()

    @property
    def playlist(self) -> bool:
        """Backward-compatible view used by older download helpers."""
        return self.collection_mode != "single"


def _bool(value: str | None, default: bool = False) -> bool:
    if value is None:
        return default
    return value.lower() in {"1", "true", "yes", "on"}


def _validated_source_url(value: str) -> str:
    source_url = value.strip()
    source = urlparse(source_url)
    if source.scheme not in {"http", "https"} or not source.netloc:
        raise ValueError("A valid http(s) media URL is required")
    return source_url


def _validated_browser(value: str | None) -> str:
    browser = (value or "none").lower().strip()
    return browser if browser in SUPPORTED_BROWSERS else "none"


def _validated_collection_items(value: object) -> tuple[int, ...]:
    if value is None:
        return ()
    raw_values: list[object]
    if isinstance(value, str):
        raw_values = [item.strip() for item in value.split(",") if item.strip()]
    elif isinstance(value, (list, tuple, set)):
        raw_values = list(value)
    else:
        raw_values = [value]

    result: list[int] = []
    for raw in raw_values:
        try:
            item = int(raw)
        except (TypeError, ValueError):
            continue
        if item <= 0 or item in result:
            continue
        result.append(item)
        if len(result) >= MAX_SELECTED_COLLECTION_ITEMS:
            break
    return tuple(result)


def _validated_collection_mode(
    value: object,
    *,
    legacy_playlist: bool = False,
    selected_items: tuple[int, ...] = (),
) -> str:
    mode = str(value or "").strip().lower()
    if mode not in COLLECTION_MODES:
        mode = "all" if legacy_playlist else "single"
    if mode == "selected" and not selected_items:
        return "single"
    return mode


def _collection_item_spec(job: Job) -> str | None:
    if job.collection_mode == "single":
        return "1"
    if job.collection_mode == "selected":
        return ",".join(str(item) for item in job.collection_items) or "1"
    return None


def parse_job(raw: str) -> Job:
    parsed = urlparse(raw)
    if parsed.scheme.lower() != PROTOCOL:
        raise ValueError("Unsupported protocol")
    action = (parsed.netloc or parsed.path.lstrip("/")).lower()
    if action != "download":
        raise ValueError("Unsupported action")

    query = parse_qs(parsed.query)
    source_url = _validated_source_url(unquote(query.get("url", [""])[0]))
    subtitle_lang = query.get("subtitle_lang", [""])[0].strip() or None
    selected_items = _validated_collection_items(query.get("items", [""])[0])
    legacy_playlist = _bool(query.get("playlist", ["0"])[0])
    collection_mode = _validated_collection_mode(
        query.get("collection", [""])[0],
        legacy_playlist=legacy_playlist,
        selected_items=selected_items,
    )
    return Job(
        source_url=source_url,
        video_quality=query.get("video", ["best"])[0].strip() or "best",
        audio_quality=query.get("audio", ["best"])[0].strip() or "best",
        include_audio=_bool(query.get("include_audio", ["1"])[0], True),
        include_subtitle=_bool(query.get("subtitle", ["0"])[0]),
        subtitle_lang=subtitle_lang,
        include_cover=_bool(query.get("cover", ["0"])[0]),
        browser=_validated_browser(query.get("browser", ["none"])[0]),
        collection_mode=collection_mode,
        collection_items=selected_items if collection_mode == "selected" else (),
    )


def job_from_payload(payload: dict[str, Any]) -> Job:
    source_url = _validated_source_url(str(payload.get("sourceUrl") or ""))
    subtitle_value = payload.get("subtitleLanguage")
    subtitle_lang = str(subtitle_value).strip() if subtitle_value else None
    selected_items = _validated_collection_items(payload.get("selectedItems"))
    legacy_playlist = bool(payload.get("playlist", False))
    collection_mode = _validated_collection_mode(
        payload.get("collectionMode"),
        legacy_playlist=legacy_playlist,
        selected_items=selected_items,
    )
    return Job(
        source_url=source_url,
        video_quality=str(payload.get("videoQuality") or "best").strip() or "best",
        audio_quality=str(payload.get("audioQuality") or "best").strip() or "best",
        include_audio=bool(payload.get("includeAudio", True)),
        include_subtitle=bool(payload.get("includeSubtitle", False)),
        subtitle_lang=subtitle_lang,
        include_cover=bool(payload.get("includeCover", False)),
        browser=_validated_browser(str(payload.get("browser") or "none")),
        collection_mode=collection_mode,
        collection_items=selected_items if collection_mode == "selected" else (),
    )


def job_to_payload(job: Job) -> dict[str, Any]:
    return {
        "sourceUrl": job.source_url,
        "videoQuality": job.video_quality,
        "audioQuality": job.audio_quality,
        "includeAudio": job.include_audio,
        "includeSubtitle": job.include_subtitle,
        "subtitleLanguage": job.subtitle_lang,
        "includeCover": job.include_cover,
        "browser": job.browser,
        "collectionMode": job.collection_mode,
        "selectedItems": list(job.collection_items),
        # Keep the old field so pre-0.5 website builds remain understandable.
        "playlist": job.playlist,
    }


def human_bytes(value: float | int | None) -> str:
    if not value:
        return "—"
    size = float(value)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if size < 1024 or unit == "TB":
            return f"{size:.1f} {unit}"
        size /= 1024
    return "—"


def human_speed(value: float | int | None) -> str:
    return "—" if not value else f"{human_bytes(value)}/s"


def format_selector(job: Job) -> str:
    """Select one best video stream and one best audio stream, then merge them.

    `bv*` is intentionally avoided here. It is allowed to select a muxed stream
    that already contains audio, which can make a `bv*+ba` expression request an
    unnecessary extra stream. `bv+ba/b` is yt-dlp's canonical one-video + one-
    audio pattern with a muxed fallback.
    """
    raw_height = re.search(r"(\d{3,4})", job.video_quality)
    height = int(raw_height.group(1)) if raw_height else None
    abr_match = re.search(r"(\d{2,3})", job.audio_quality)
    abr = int(abr_match.group(1)) if abr_match else None

    if not job.include_audio:
        return f"bv[height<={height}]/b[height<={height}]/b" if height else "bv/b"

    audio = f"ba[abr<={abr}]/ba" if abr else "ba"
    if height:
        return f"bv[height<={height}]+{audio}/b[height<={height}]/b"
    return f"bv+{audio}/b"


def app_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def ffmpeg_dir() -> Path | None:
    candidates = [
        app_dir() / "ffmpeg" / "bin",
        app_dir() / "bin",
        app_dir(),
    ]
    for candidate in candidates:
        if (candidate / "ffmpeg.exe").exists() or (candidate / "ffmpeg").exists():
            return candidate
    return None


def default_download_dir() -> Path:
    target = app_dir() / "downloads"
    target.mkdir(parents=True, exist_ok=True)
    return target


def run_self_test() -> int:
    sample = (
        "galaxy-downloader://download?"
        "url=https%3A%2F%2Fexample.com%2Fwatch%3Fv%3Dabc123%26list%3Ddemo"
        "&video=1080p&audio=192&include_audio=1&subtitle=1&subtitle_lang=zh-Hans"
        "&cover=1&browser=edge&collection=selected&items=2%2C4"
    )
    job = parse_job(sample)
    assert job.source_url == "https://example.com/watch?v=abc123&list=demo"
    assert job.video_quality == "1080p"
    assert job.audio_quality == "192"
    assert job.include_audio is True
    assert job.include_subtitle is True
    assert job.subtitle_lang == "zh-Hans"
    assert job.include_cover is True
    assert job.browser == "edge"
    assert job.collection_mode == "selected"
    assert job.collection_items == (2, 4)
    assert job.playlist is True
    selector = format_selector(job)
    assert "height<=1080" in selector
    assert "abr<=192" in selector
    assert selector.startswith("bv[")

    payload_job = job_from_payload(job_to_payload(job))
    assert payload_job == job

    external_command = build_external_command(
        Path("yt-dlp.exe"),
        job.source_url,
        format_selector=selector,
        output_template="%(title)s.%(ext)s",
        ffmpeg_location=Path("ffmpeg"),
        browser=job.browser,
        playlist=job.playlist,
        include_subtitle=job.include_subtitle,
        subtitle_language=job.subtitle_lang,
        include_cover=job.include_cover,
        collection_mode=job.collection_mode,
        selected_items=job.collection_items,
    )
    assert "--ignore-config" in external_command
    assert "--cookies-from-browser" in external_command
    assert "edge" in external_command
    assert "--embed-subs" in external_command
    assert "--embed-thumbnail" in external_command
    assert "--write-thumbnail" not in external_command
    assert "--playlist-items" in external_command
    assert "2,4" in external_command
    assert external_command[-1] == job.source_url

    single_job = job_from_payload({"sourceUrl": "https://example.com/gallery"})
    single_command = build_external_command(
        Path("yt-dlp.exe"),
        single_job.source_url,
        format_selector=format_selector(single_job),
        output_template="%(title)s.%(ext)s",
        ffmpeg_location=None,
        browser="none",
        playlist=single_job.playlist,
        include_subtitle=False,
        subtitle_language=None,
        include_cover=False,
        collection_mode=single_job.collection_mode,
        selected_items=single_job.collection_items,
    )
    assert "--no-playlist" in single_command
    assert single_command[single_command.index("--playlist-items") + 1] == "1"
    assert "--no-write-thumbnail" in single_command

    assert is_wechat_channels_url("https://weixin.qq.com/sph/A8cRzSpWAi")
    assert is_wechat_channels_url(
        "https://channels.weixin.qq.com/finder-preview/pages/sph?id=A8cRzSpWAi"
    )
    assert not is_wechat_channels_url("https://channels.weixin.qq.com/")

    try:
        parse_job("galaxy-downloader://download?url=file%3A%2F%2FC%3A%2Fsecret.txt")
    except ValueError:
        pass
    else:
        raise AssertionError("non-http source was accepted")

    print(f"{APP_NAME} {VERSION} self-test OK")
    return 0


def _retain_cancelled_publications(window, session: MediaOutputSession) -> None:
    """Expose only confirmed final files without relabeling a cancelled job."""
    with window._state_lock:
        if window._bridge_snapshot.get("state") != "cancelled":
            return
        previous_progress = window._bridge_snapshot.get("progress", 0.0)
    # Even a cancellation with no final may have a known recovery directory.
    # Keep only immutable identity metadata, never the session or a new path
    # permission. A later click must verify the actual directory again.
    window._media_cancelled_navigation = session.cancelled_folder_navigation()
    verified: dict[Path, set[int]] = {}
    reused_paths: set[Path] = set()
    folders: dict[Path, PublishedFolderReceipt] = {}
    for receipt in session.published_primary_receipts():
        try:
            path = Path(receipt["filepath"])
            path.relative_to(session.root)
            # Recheck the explicit final entry's root, path and ordinary file
            # identity. Do not follow an alias or scan for guessed outputs.
            folder = session.verified_folder_receipt(path)
        except (OSError, RuntimeError, ValueError):
            continue
        folders[path] = folder
        if receipt.get("reused") is True:
            reused_paths.add(path)
        indexes = verified.setdefault(path, set())
        index = EngineWindow._positive_index(receipt.get("playlist_index"))
        if index is not None:
            indexes.add(index)
    count = len(verified)
    window.last_path = next(reversed(verified), None)
    if not count:
        window._update_bridge(verifiedOutputCount=0, verifiedItemCount=0, reusedOutputCount=0)
        return
    window._media_cancelled_navigation = session.cancelled_folder_navigation(folders[window.last_path])
    indexes = {next(iter(values)) for values in verified.values() if len(values) == 1}
    if window.job.collection_mode == "single":
        expected, verified_items = 1, 1
    elif window.job.collection_mode == "selected":
        wanted = set(window.job.collection_items)
        expected, verified_items = len(wanted), len(indexes & wanted)
    else:
        expected, verified_items = window._expected_playlist_count, len(indexes)
    # A cancelled job is never a complete job, even when its last real file
    # reached the final directory before the terminal status was committed.
    progress = min(99.0, max(0.0, float(previous_progress or 0.0)))
    message = f"任务已取消；已核对并保留 {count} 个最终文件在下载目录。未确认整个任务完成。"
    window._update_bridge(outputOutcome="cancelled", verifiedOutputCount=count,
                          verifiedItemCount=verified_items, expectedItemCount=expected,
                          reusedOutputCount=len(reused_paths), progress=progress, detail=message)
    window.ui(window.percent_var.set, progress)
    window.ui(window.detail_var.set, message)


class EngineWindow(tk.Tk):
    def __init__(self, job: Job | None):
        super().__init__()
        self.job = job
        self.cancel_event = threading.Event()
        self.last_path: Path | None = None
        self._output_receipts: list[dict[str, Any]] = []
        self._expected_playlist_count: int | None = None
        self._archive_hit = False
        self._media_recovery_dir: Path | None = None
        self._media_recovery_identity: tuple[int, int] | None = None
        self._media_cancelled_navigation: CancelledFolderNavigation | None = None
        self.running = False
        self._galaxy_worker_in_flight = False
        self._galaxy_dispatch_reserved = bool(job)
        self._state_lock = threading.Lock()
        self._bridge_snapshot: dict[str, Any] = {
            "version": VERSION,
            "state": "ready",
            "status": "Ready",
            "detail": "Waiting for a download job",
            "busy": False,
            "progress": 0.0,
            "progressScope": "job",
            "progressDeterminate": True,
            "outputOutcome": "",
            "verifiedOutputCount": 0,
            "reusedOutputCount": 0,
            "speed": "—",
            "eta": "—",
            "downloaded": "—",
        }

        self.title(APP_NAME)
        self.geometry("620x420")
        self.minsize(520, 360)
        self.configure(bg="#f6f8fc")

        self.status_var = tk.StringVar(value="Ready")
        self.detail_var = tk.StringVar(value="Waiting for a download job")
        self.percent_var = tk.DoubleVar(value=0)
        self.speed_var = tk.StringVar(value="—")
        self.eta_var = tk.StringVar(value="—")
        self.size_var = tk.StringVar(value="—")

        self._build_ui()
        self.protocol("WM_DELETE_WINDOW", self.close_app)

        self.bridge = LocalBridge(
            status_provider=self.bridge_status,
            submit_job=self.submit_bridge_job,
            cancel_job=self.cancel_from_bridge,
            open_folder=self.open_folder_from_bridge,
        )
        try:
            self.bridge.start()
        except OSError as exc:
            messagebox.showerror(
                APP_NAME,
                f"Could not start the local website bridge on 127.0.0.1.\n\n{exc}",
            )
            self.after(50, self.destroy)
            return

        if self.job:
            # A protocol startup job is already admitted, even during the
            # window's first paint delay. Later Bridge requests must queue.
            def start_initial() -> None:
                try:
                    self.start_job()
                except Exception:
                    # Do not leave other already-accepted queued jobs
                    # apparently eligible but unable to dispatch.
                    if not media_worker_running(self):
                        self.queue_paused = True
                    raise
                finally:
                    self._galaxy_dispatch_reserved = False
            self.after(120, start_initial)

    def _build_ui(self) -> None:
        style = ttk.Style(self)
        try:
            style.theme_use("vista")
        except tk.TclError:
            pass
        style.configure("Galaxy.Horizontal.TProgressbar", thickness=12)

        wrapper = tk.Frame(self, bg="#f6f8fc", padx=26, pady=24)
        wrapper.pack(fill="both", expand=True)

        tk.Label(
            wrapper,
            text=APP_NAME,
            font=("Segoe UI Variable Display", 20, "bold"),
            bg="#f6f8fc",
            fg="#14213d",
        ).pack(anchor="w")
        tk.Label(
            wrapper,
            text=f"Local media engine · v{VERSION}",
            font=("Segoe UI", 9),
            bg="#f6f8fc",
            fg="#667085",
        ).pack(anchor="w", pady=(2, 20))

        card = tk.Frame(
            wrapper,
            bg="#ffffff",
            highlightthickness=1,
            highlightbackground="#dfe5f0",
            padx=20,
            pady=18,
        )
        card.pack(fill="both", expand=True)

        tk.Label(
            card,
            textvariable=self.status_var,
            font=("Segoe UI", 12, "bold"),
            bg="#ffffff",
            fg="#172b4d",
        ).pack(anchor="w")
        tk.Label(
            card,
            textvariable=self.detail_var,
            font=("Segoe UI", 9),
            bg="#ffffff",
            fg="#667085",
            wraplength=540,
            justify="left",
        ).pack(anchor="w", pady=(5, 14))
        ttk.Progressbar(
            card,
            variable=self.percent_var,
            maximum=100,
            style="Galaxy.Horizontal.TProgressbar",
        ).pack(fill="x")

        stats = tk.Frame(card, bg="#ffffff")
        stats.pack(fill="x", pady=(16, 0))
        for index, (title, var) in enumerate(
            (("Speed", self.speed_var), ("ETA", self.eta_var), ("Downloaded", self.size_var))
        ):
            cell = tk.Frame(stats, bg="#ffffff")
            cell.grid(row=0, column=index, sticky="ew", padx=(0 if index == 0 else 8, 0))
            stats.grid_columnconfigure(index, weight=1)
            tk.Label(
                cell,
                text=title,
                font=("Segoe UI", 8),
                bg="#ffffff",
                fg="#98a2b3",
            ).pack(anchor="w")
            tk.Label(
                cell,
                textvariable=var,
                font=("Segoe UI", 10, "bold"),
                bg="#ffffff",
                fg="#344054",
            ).pack(anchor="w", pady=(2, 0))

        actions = tk.Frame(wrapper, bg="#f6f8fc")
        actions.pack(fill="x", pady=(16, 0))
        self.cancel_button = ttk.Button(actions, text="Cancel", command=self.cancel)
        self.cancel_button.pack(side="left")
        self.cancel_button.state(["disabled"])
        self.folder_button = ttk.Button(actions, text="Open download folder", command=self.open_folder)
        self.folder_button.pack(side="right")

    def ui(self, fn, *args) -> None:
        self.after(0, fn, *args)

    def _update_bridge(self, **changes: Any) -> None:
        with self._state_lock:
            self._bridge_snapshot.update(changes)

    def bridge_status(self) -> dict[str, Any]:
        with self._state_lock:
            snapshot = dict(self._bridge_snapshot)
        # Even after the downloader returns, finalizers still own this slot.
        snapshot["busy"] = bool(snapshot.get("busy")) or media_worker_slot_busy(self)
        snapshot.update(
            {
                "version": VERSION,
                "ffmpegReady": ffmpeg_dir() is not None,
                "ytDlpReady": external_ytdlp_path(app_dir()) is not None,
            }
        )
        return snapshot

    def set_status(self, title: str, detail: str | None = None) -> None:
        state_by_title = {
            "Ready": "ready",
            "Starting": "starting",
            "Extractor ready": "starting",
            "Preparing media": "starting",
            "Retrying with embedded extractor": "starting",
            "Downloading": "downloading",
            "Download finished": "processing",
            "Processing": "processing",
            "Finalizing": "processing",
            "Completed": "completed",
            "Cancelling": "cancelling",
            "Cancelled": "cancelled",
            "Download failed": "failed",
            # Keep existing terminal-state compatibility for all queue/bridge
            # consumers. The title/detail/outputOutcome disambiguate outcomes.
            "No output produced": "failed",
            "Archive skipped": "failed",
            "Partial output": "failed",
        }
        changes: dict[str, Any] = {
            "status": title,
            "state": state_by_title.get(title, "working" if self.running else "ready"),
            "busy": self.running,
        }
        if title == "Completed":
            # Only the terminal success transition may claim the whole job is 100%.
            changes.update(progress=100.0, progressScope="job", progressDeterminate=True, speed="—", eta="—")
        elif title in {"Download finished", "Processing", "Finalizing"}:
            # FFmpeg/yt-dlp postprocessors do not supply a reliable percentage.
            changes.update(progressScope="processing", progressDeterminate=False, speed="—", eta="—")
        elif title in {"Starting", "Extractor ready", "Preparing media", "Retrying with embedded extractor", "Cancelling", "Pausing"}:
            changes.update(progressScope="job", progressDeterminate=False)
        elif title in {"Cancelled", "Paused", "Download failed", "No output produced", "Archive skipped", "Partial output"}:
            changes.update(progressScope="job", progressDeterminate=False, speed="—", eta="—")
        if detail is not None:
            changes["detail"] = detail
        self._update_bridge(**changes)
        if title == "Completed":
            self.ui(self.percent_var.set, 100)
        if "speed" in changes:
            self.ui(self.speed_var.set, changes["speed"])
            self.ui(self.eta_var.set, changes["eta"])
        self.ui(self.status_var.set, title)
        if detail is not None:
            self.ui(self.detail_var.set, detail)

    def progress_hook(self, data: dict) -> None:
        if self.cancel_event.is_set():
            raise DownloadCancelled("Cancelled by user")
        status = data.get("status")
        if status == "downloading":
            downloaded = data.get("downloaded_bytes") or 0
            total = data.get("total_bytes") or data.get("total_bytes_estimate") or 0
            # Download hooks describe the current file/track, not the selected
            # set or the whole collection. Never invent aggregate progress.
            percent = max(0, min(99.0, (downloaded / total * 100))) if total else 0
            speed = human_speed(data.get("speed"))
            eta = data.get("eta")
            eta_text = "—" if eta is None else f"{int(eta)} s"
            size_text = human_bytes(downloaded)
            self._update_bridge(
                progress=percent,
                progressScope="file",
                progressDeterminate=bool(total),
                speed=speed,
                eta=eta_text,
                downloaded=size_text,
                busy=True,
            )
            self.ui(self.percent_var.set, percent)
            self.ui(self.speed_var.set, speed)
            self.ui(self.eta_var.set, eta_text)
            self.ui(self.size_var.set, size_text)
            filename = data.get("filename") or "Downloading media"
            self.set_status("Downloading", Path(filename).name)
        elif status == "finished":
            # A finished download hook may be for a single video/audio track
            # or subtitle. It is not an openable final media file.
            self.set_status("Download finished", "A file or track finished; awaiting remaining downloads and processing")

    def postprocessor_hook(self, data: dict) -> None:
        if self.cancel_event.is_set():
            raise DownloadCancelled("Cancelled by user")
        name = data.get("postprocessor") or "FFmpeg"
        status = data.get("status")
        if status == "started":
            self.set_status("Processing", f"{name} is building the final file")
        elif status == "finished":
            info = data.get("info_dict") or {}
            filepath = info.get("filepath") or info.get("_filename")
            if filepath and name in {"MoveFiles", "MoveFilesAfterDownload"}:
                self._record_output({**info, "filepath": filepath})
            self.set_status("Finalizing", f"{name} completed")

    def _local_stream_progress_hook(
        self,
        percent: float,
        speed: str,
        eta: str,
        downloaded: str,
        total: str,
        detail: str,
    ) -> None:
        size = downloaded or "—"
        if total and total != "—":
            size = f"{size} / {total}"
        percent = max(0, min(99.0, percent))
        self._update_bridge(
            progress=percent,
            progressScope="file",
            progressDeterminate=bool(total and total.strip().lower() not in {"—", "na", "n/a", "unknown"}),
            speed=speed or "—",
            eta=eta or "—",
            downloaded=size,
            busy=True,
        )
        self.ui(self.percent_var.set, percent)
        self.ui(self.speed_var.set, speed or "—")
        self.ui(self.eta_var.set, eta or "—")
        self.ui(self.size_var.set, size)
        self.set_status("Downloading", detail)

    def external_progress_hook(
        self,
        percent: float,
        speed: str,
        eta: str,
        downloaded: str,
        total: str,
    ) -> None:
        self._local_stream_progress_hook(
            percent,
            speed,
            eta,
            downloaded,
            total,
            "Using the bundled yt-dlp extractor on this computer",
        )

    def wechat_progress_hook(
        self,
        percent: float,
        speed: str,
        eta: str,
        downloaded: str,
        total: str,
    ) -> None:
        self._local_stream_progress_hook(
            percent,
            speed,
            eta,
            downloaded,
            total,
            "Downloading WeChat Channels media on this computer",
        )

    def external_status_hook(self, line: str) -> None:
        if not line:
            return
        if line.startswith(("[GalaxyPostprocess]", "[Merger]", "[ExtractAudio]", "[VideoConvertor]", "[VideoRemuxer]", "[Metadata]", "[EmbedSubtitle]", "[EmbedThumbnail]", "[Fixup")):
            self.set_status("Processing", line[:220])
        elif not line.startswith("[download]"):
            self.set_status("Preparing media", line[:220])

    def wechat_status_hook(self, line: str) -> None:
        if not line:
            return
        self.set_status("Preparing media", line[:220])

    def build_options(self) -> dict:
        assert self.job is not None
        output_dir = default_download_dir()
        postprocessors = [
            {
                "key": "FFmpegMetadata",
                "add_metadata": True,
                "add_chapters": True,
                "add_infojson": False,
            }
        ]
        if self.job.include_subtitle:
            postprocessors.extend(
                [
                    {"key": "FFmpegSubtitlesConvertor", "format": "srt", "when": "before_dl"},
                    {"key": "FFmpegEmbedSubtitle"},
                ]
            )
        if self.job.include_cover:
            # Match yt-dlp's --embed-thumbnail behavior: download a temporary
            # thumbnail for the postprocessor, but delete it after embedding.
            postprocessors.append({"key": "EmbedThumbnail", "already_have_thumbnail": False})

        options: dict[str, Any] = {
            "format": format_selector(self.job),
            "outtmpl": str(output_dir / "%(title).180B [%(id)s].%(ext)s"),
            "windowsfilenames": True,
            "noplaylist": self.job.collection_mode == "single",
            "continuedl": True,
            "retries": 10,
            "fragment_retries": 10,
            "extractor_retries": 5,
            "file_access_retries": 5,
            "concurrent_fragment_downloads": 4,
            "merge_output_format": "mp4/mkv",
            "writethumbnail": self.job.include_cover,
            "writesubtitles": self.job.include_subtitle,
            "writeautomaticsub": self.job.include_subtitle,
            "subtitlesformat": "srt/best",
            "subtitleslangs": (
                [self.job.subtitle_lang]
                if self.job.subtitle_lang
                else ["zh-Hans", "zh-Hant", "zh", "en", "ja", "es", "ru"]
            ),
            "postprocessors": postprocessors,
            "progress_hooks": [self.progress_hook],
            "postprocessor_hooks": [self.postprocessor_hook],
            "quiet": True,
            "no_warnings": False,
            "noprogress": True,
            "socket_timeout": 30,
        }
        item_spec = _collection_item_spec(self.job)
        if item_spec:
            options["playlist_items"] = item_spec
        ffmpeg = ffmpeg_dir()
        if ffmpeg:
            options["ffmpeg_location"] = str(ffmpeg)
        if self.job.browser != "none":
            options["cookiesfrombrowser"] = (self.job.browser, None, None, None)
        return options

    def _reset_job_ui(self) -> None:
        self.last_path = None
        self._output_receipts.clear()
        self._expected_playlist_count = None
        self._archive_hit = False
        self._media_recovery_dir = None
        self._media_recovery_identity = None
        self._media_cancelled_navigation = None
        button = getattr(self, "_open_file_button", None)
        if button is not None:
            button.state(["disabled"])
        self.percent_var.set(0)
        self.speed_var.set("—")
        self.eta_var.set("—")
        self.size_var.set("—")
        self._update_bridge(progress=0.0, progressScope="job", progressDeterminate=False, outputOutcome="", verifiedOutputCount=0, verifiedItemCount=0, expectedItemCount=None, reusedOutputCount=0, speed="—", eta="—", downloaded="—")

    def start_job(self) -> None:
        if not self.job or media_worker_running(self):
            return
        # Presentation-only identity, established before the active row can
        # appear. The worker admission, flags and persistence are unchanged.
        ui_run = begin_task_ui_run(self, self.job)
        self._galaxy_worker_in_flight = True
        self.running = True
        try:
            self.cancel_event.clear()
            self._reset_job_ui()
            mark_task_ui_metrics_ready(self, ui_run)
            self.cancel_button.state(["!disabled"])
            self._update_bridge(busy=True, state="starting")
            self.set_status("Starting", self.job.source_url)
            threading.Thread(target=self._run_owned_job, daemon=True).start()
        except Exception:
            # No worker was started if setup or Thread.start failed.
            invalidate_task_ui_run(self, ui_run)
            self.running = False
            self._galaxy_worker_in_flight = False
            self._update_bridge(busy=False, state="failed")
            try:
                self.cancel_button.state(["disabled"])
                self.set_status("Download failed", "Could not start the local media worker")
            except Exception:
                pass
            raise

    def _run_owned_job(self) -> None:
        """Own the slot outside the entire installed _run_job wrapper chain."""
        try:
            self._run_job()
        except Exception:
            # A wrapper can fail before the base downloader starts. Preserve
            # an already-earned terminal result (e.g. history write failed
            # after successful media) but do not leave Starting forever.
            try:
                state = self.bridge_status().get("state")
                if state not in {"completed", "cancelled", "paused", "failed"}:
                    self.set_status("Download failed", "Local media worker stopped before finishing")
            except Exception:
                pass
            raise
        finally:
            self.running = False
            try:
                # Release and dispatch on the same Tk admission thread. The
                # downloader's internal running flag may already be false.
                self.ui(self._release_media_worker_slot)
            except Exception:
                # The UI may have been destroyed by a forced shutdown.
                self._galaxy_worker_in_flight = False
                self._update_bridge(busy=False)

    def _release_media_worker_slot(self) -> None:
        self._galaxy_worker_in_flight = False
        self._update_bridge(busy=False)
        starter = getattr(self, "_start_next_queued_job", None)
        if callable(starter):
            starter()

    def submit_bridge_job(self, payload: dict[str, Any]) -> tuple[bool, str]:
        try:
            job = job_from_payload(payload)
        except ValueError as exc:
            return False, str(exc)

        completed = threading.Event()
        result: dict[str, Any] = {"accepted": False, "message": "Local engine did not accept the job"}

        def accept() -> None:
            if media_worker_slot_busy(self):
                result.update(
                    accepted=False,
                    message="Galaxy Local Engine is already processing another job",
                )
            else:
                self._galaxy_dispatch_reserved = True
                try:
                    self.job = job
                    self.deiconify()
                    self.lift()
                    try:
                        self.focus_force()
                    except tk.TclError:
                        pass
                    self.start_job()
                    result.update(accepted=True, message="Download job accepted")
                finally:
                    self._galaxy_dispatch_reserved = False
            completed.set()

        self.after(0, accept)
        if not completed.wait(timeout=2.0):
            return False, "Timed out while handing the job to the desktop window"
        return bool(result["accepted"]), str(result["message"])

    def cancel_from_bridge(self) -> None:
        self.after(0, self.cancel)

    def open_folder_from_bridge(self) -> None:
        self.after(0, self.open_folder)

    def _run_wechat_channels_job(self) -> bool:
        assert self.job is not None
        self.set_status("Preparing media", "Resolving WeChat Channels with your local browser login")
        session = current_session()
        if session is None:
            raise MediaOutputError("没有本任务独立暂存目录。")
        final_path = download_wechat_channels(
            self.job.source_url,
            session.wechat_directory(),
            self.job.browser,
            cancelled=self.cancel_event.is_set,
            on_progress=self.wechat_progress_hook,
            on_status=self.wechat_status_hook,
        )
        self._record_output({"filepath": final_path})
        return True

    def _run_external_job(self, executable: Path) -> bool:
        assert self.job is not None
        self.set_status("Extractor ready", "Using the verified yt-dlp bundled with Galaxy Local Engine")

        output_dir = default_download_dir()
        try:
            download_with_external_ytdlp(
                executable,
                self.job.source_url,
                format_selector=format_selector(self.job),
                output_template=str(output_dir / "%(title).180B [%(id)s].%(ext)s"),
                ffmpeg_location=ffmpeg_dir(),
                browser=self.job.browser,
                playlist=self.job.playlist,
                include_subtitle=self.job.include_subtitle,
                subtitle_language=self.job.subtitle_lang,
                include_cover=self.job.include_cover,
                collection_mode=self.job.collection_mode,
                selected_items=self.job.collection_items,
                cancelled=self.cancel_event.is_set,
                on_progress=self.external_progress_hook,
                on_status=self.external_status_hook,
                on_output=self._record_output,
            )
        except ExternalYtDlpError as exc:
            if self.cancel_event.is_set():
                raise DownloadCancelled("Cancelled by user") from exc
            # A failed attempt may leave valid files, but do not mix its
            # receipts into a later attempt's claimed collection result.
            self._output_receipts.clear()
            self._archive_hit = False
            self.set_status("Retrying with embedded extractor", str(exc)[:220])
            return False

        return True

    @staticmethod
    def _positive_index(value: object) -> int | None:
        return value if type(value) is int and value > 0 else None

    def _record_output(self, receipt: dict[str, Any]) -> None:
        # Only trusted post-move events may supply a receipt. A predicted
        # prepare_filename or arbitrary directory scan cannot prove output.
        value = receipt.get("filepath")
        if not isinstance(value, (str, Path)) or not value:
            return
        self._output_receipts.append({
            "filepath": Path(value),
            "playlist_index": self._positive_index(receipt.get("playlist_index")),
            "playlist_count": self._positive_index(receipt.get("playlist_count")),
            "id": receipt.get("id"),
            "extractor_key": receipt.get("extractor_key"),
        })

    def _finish_job(self, detail: str | None = None) -> None:
        if self.cancel_event.is_set():
            raise DownloadCancelled("Cancelled by user")
        assert self.job is not None
        # Validate after all postprocessors and the backend have returned.
        # Never delete or alter a previously existing or partial output.
        session = current_session()
        if session is None:
            raise MediaOutputError("没有本任务独立暂存目录，不能确认成品。")
        verified: dict[Path, set[int]] = {}
        reused_paths: set[Path] = set()
        declared_counts: set[int] = set()
        # The extractor can only return paths in its private stage. The
        # publisher validates identity and uses atomic no-replace operations.
        # Never rescan the real download folder or recreate a replaced root.
        download_root = session.root
        published_receipts = session.publish_receipts(self._output_receipts)
        with self._state_lock:
            expected_sidecars = set(self._bridge_snapshot.get("bilibiliDanmakuSavedFormats") or [])
        if expected_sidecars:
            actual_sidecars = expected_sidecars & session.published_auxiliary_formats
            if actual_sidecars != expected_sidecars or session.auxiliary_conflict:
                self._update_bridge(
                    bilibiliDanmakuStatus="partial" if actual_sidecars else "failed",
                    bilibiliDanmakuWarning="部分弹幕辅助文件未安全发布；不会覆盖已有文件，暂存仍保留。",
                    bilibiliDanmakuSavedFormats=sorted(actual_sidecars),
                )
        if self.cancel_event.is_set():
            raise DownloadCancelled("Cancelled by user")
        for receipt in published_receipts:
            try:
                # Keep the publisher's exact confirmed path. Resolving an
                # alias could make a replaced item point at a different,
                # valid publication and corrupt both identity and counts.
                path = Path(receipt["filepath"])
                path.relative_to(download_root)
                session.verify_published(path)
                if not path.is_file() or path.stat().st_size <= 0:
                    continue
            except (OSError, RuntimeError, ValueError) as exc:
                session.conflicts.append("最终成品未通过再次身份核验：" + str(exc)[:160])
                continue
            if receipt.get("reused") is True:
                reused_paths.add(path)
            indexes = verified.setdefault(path, set())
            index = receipt["playlist_index"]
            if index is not None:
                indexes.add(index)
            count = receipt["playlist_count"]
            if count is not None:
                declared_counts.add(count)
        # If different item identities report the same path, the single
        # physical file cannot validate both items.
        indexes = {next(iter(values)) for values in verified.values() if len(values) == 1}
        count = len(verified)
        self.last_path = next(reversed(verified), None)
        archive_enabled = bool(getattr(self.job, "skip_previously_downloaded", False))
        expected: int | None = 1 if self.job.collection_mode == "single" else None
        verified_items = 1 if count and self.job.collection_mode == "single" else len(indexes)
        missing = ""
        if not count:
            if self._archive_hit:
                outcome, title, message = "archive-skip", "Archive skipped", "本次检测到归档跳过，未确认任何最终文件。未自动重新下载。"
            elif archive_enabled:
                outcome, title, message = "archive-unverified", "No output produced", "未确认任何最终文件。归档已开启，可能已跳过或没有可下载项目；未自动重新下载。"
            else:
                outcome, title, message = "no-output", "No output produced", "未确认任何最终文件；可能没有可下载项目，请检查链接或选择。"
        elif self.job.collection_mode == "single":
            outcome, title, message = "complete", "Completed", detail or f"已确认 {count} 个最终文件，已保存至本机下载目录。"
            expected = 1
        else:
            if self.job.collection_mode == "selected":
                wanted = set(self.job.collection_items)
                expected = len(wanted)
                verified_items = len(wanted & indexes)
                complete = bool(wanted) and wanted == indexes
                if not complete:
                    absent = sorted(wanted - indexes)
                    extra = sorted(indexes - wanted)
                    if absent:
                        missing = "；未核对所选项目：" + "、".join(map(str, absent[:20]))
                        if len(absent) > 20:
                            missing += " 等"
                    if extra:
                        missing += "；收到非所选项目的成品：" + "、".join(map(str, extra[:20]))
            else:
                if self._expected_playlist_count is not None:
                    declared_counts.add(self._expected_playlist_count)
                expected = next(iter(declared_counts)) if len(declared_counts) == 1 else None
                complete = bool(expected and len(indexes) == expected and min(indexes) == 1 and max(indexes) == expected)
                if not complete:
                    missing = f"；集合总数 {expected}，已核对 {len(indexes)} 项" if expected else "；无法核对集合总数"
            outcome = "complete" if complete else "partial"
            title = "Completed" if complete else "Partial output"
            message = f"已确认 {count} 个最终文件"
            if complete:
                message += f"，{expected} 项均已核对。"
            else:
                message += missing + "。已保留成品，未自动重新下载。"
                if archive_enabled:
                    message += " 部分项目可能已按归档跳过。"
        if session.conflicts:
            # Even if every primary was published, a requested sidecar
            # conflict cannot be silently marked fully complete.
            outcome = "partial" if count else "no-output"
            title = "Partial output" if count else "No output produced"
            message = (f"已确认 {count} 个成品；" if count else "未确认任何最终文件；")
            message += "输出冲突，未覆盖原文件。新成品/暂存已保留，可通过打开目录查看。"
            message += " " + session.conflicts[0]
        if reused_paths:
            message += f" 已核对并复用 {len(reused_paths)} 个本机以前的成品；未确认远端是否更新。"
        if session.warnings:
            message += " " + session.warnings[0]
        changes: dict[str, Any] = {"outputOutcome": outcome, "verifiedOutputCount": count,
                                  "verifiedItemCount": verified_items, "expectedItemCount": expected,
                                  "reusedOutputCount": len(reused_paths)}
        if outcome != "complete":
            # The last track's 99% is not a collection completion estimate.
            # Show only an explicitly verified fraction, or unknown/zero.
            progress = min(99.0, verified_items * 100 / expected) if expected else 0.0
            changes["progress"] = progress
            self.ui(self.percent_var.set, progress)
        if self.cancel_event.is_set():
            raise DownloadCancelled("Cancelled by user")
        self._update_bridge(**changes)
        self.set_status(title, message)

    def _run_job(self) -> None:
        assert self.job is not None
        session = None
        try:
            from runtime_storage import state_dir
            # Include resolved profile fields/format choices from the final
            # immutable native Job, not only the public profile ID.
            payload = dict(job_to_payload(self.job))
            payload.update(asdict(self.job))
            # Quick intent only governs profile normalization. At this
            # boundary the actual stream/login/output values are resolved;
            # keep existing output receipt identities unchanged and hash
            # those effective values, not the UI provenance marker.
            payload.pop("quickFormatIntent", None)
            payload.pop("quick_format_intent", None)
            session = MediaOutputSession(default_download_dir(),
                                         state_dir(sys.modules[__name__]), payload,
                                         VERSION, self.cancel_event.is_set)
            with use_session(session):
                if is_wechat_channels_url(self.job.source_url):
                    self._run_wechat_channels_job()
                    self._finish_job("The finished WeChat Channels MP4 is saved in the portable downloads folder")
                    return

                external = external_ytdlp_path(app_dir())
                if external and self._run_external_job(external):
                    self._finish_job()
                    return

                # The final options have already passed workspace/profile,
                # media and metadata policies. Redirect here, not earlier,
                # so none of those wrappers can reintroduce the final path.
                with YoutubeDL(session.embedded_options(self.build_options())) as ydl:
                    archive_check = getattr(ydl, "in_download_archive", None)
                    if getattr(self.job, "skip_previously_downloaded", False) and callable(archive_check):
                        def record_archive_hit(info):
                            found = archive_check(info)
                            if found:
                                self._archive_hit = True
                            return found
                        ydl.in_download_archive = record_archive_hit
                    result = ydl.extract_info(self.job.source_url, download=True)
                    if isinstance(result, dict):
                        self._expected_playlist_count = self._positive_index(result.get("playlist_count"))
                self._finish_job()
        except DownloadCancelled:
            self.set_status("Cancelled", "The local download was cancelled")
        except WeChatChannelsError as exc:
            if self.cancel_event.is_set():
                self.set_status("Cancelled", "The local download was cancelled")
            else:
                self.set_status("Download failed", str(exc))
        except Exception as exc:  # noqa: BLE001
            if self.cancel_event.is_set():
                self.set_status("Cancelled", "The local download was cancelled")
            else:
                self.set_status("Download failed", str(exc))
        finally:
            if session is not None:
                try:
                    _retain_cancelled_publications(self, session)
                except Exception:
                    # A best-effort presentation refresh must never prevent
                    # final cleanup or change the actual cancellation state.
                    pass
                try:
                    self._media_recovery_dir = session.finish()
                    self._media_recovery_identity = session.stage_identity if self._media_recovery_dir else None
                except Exception:
                    # Never let a best-effort cleanup failure change the
                    # actual terminal state or prevent queue advancement.
                    self._media_recovery_dir = None
                    self._media_recovery_identity = None
            self.running = False
            self._update_bridge(busy=False)
            self.ui(self.cancel_button.state, ["disabled"])

    def cancel(self) -> None:
        if not self.running:
            return
        self.cancel_event.set()
        self.set_status("Cancelling", "Stopping at the next safe download checkpoint")

    def open_folder(self) -> None:
        recovery = self._media_recovery_dir
        with self._state_lock:
            cancelled = self._bridge_snapshot.get("state") == "cancelled"
        navigation = self._media_cancelled_navigation
        if cancelled or navigation is not None:
            # Do not turn a previously verified cancelled publication into
            # authority to open a replaced path or an unverified default.
            target = navigation.current_folder(recovery) if navigation is not None else None
            if target is None:
                messagebox.showwarning(APP_NAME,
                    "无法确认本次任务的原下载目录或暂存目录，目录可能已移动或更换。未打开替代目录。",
                    parent=self)
                return
        else:
            # Keep existing behavior for ordinary completed/other jobs.
            target = self.last_path.parent if self.last_path and self.last_path.parent.exists() else None
            if recovery is not None:
                try:
                    from native_media_output import _dir_identity, recovery_has_content
                    if _dir_identity(recovery) == self._media_recovery_identity:
                        has_final = target is not None and self.last_path.is_file()
                        if not has_final or recovery_has_content(recovery, self._media_recovery_identity):
                            if _dir_identity(recovery) == self._media_recovery_identity:
                                target = recovery
                except (OSError, MediaOutputError):
                    pass
            if target is None:
                target = default_download_dir()
        try:
            if sys.platform == "win32":
                os.startfile(str(target))  # type: ignore[attr-defined]
            elif sys.platform == "darwin":
                subprocess.Popen(["open", str(target)])
            else:
                subprocess.Popen(["xdg-open", str(target)])
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror(APP_NAME, f"Could not open the folder:\n{exc}")

    def close_app(self) -> None:
        if self.running:
            self.cancel_event.set()
        try:
            self.bridge.stop()
        finally:
            self.destroy()


def main() -> int:
    if "--self-test" in sys.argv:
        return run_self_test()
    if "--version" in sys.argv:
        print(VERSION)
        return 0

    raw = next((arg for arg in sys.argv[1:] if not arg.startswith("--")), None)
    job = None
    if raw:
        try:
            job = parse_job(raw)
        except Exception as exc:  # noqa: BLE001
            root = tk.Tk()
            root.withdraw()
            messagebox.showerror(APP_NAME, f"Invalid Galaxy download request:\n{exc}")
            root.destroy()
            return 2

        # If the desktop app is already open, hand the protocol job to that
        # instance instead of showing a second window.
        if post_job_to_running_engine(job_to_payload(job)):
            return 0
    elif bridge_is_running():
        # Installer/start-menu launches should keep a single resident window.
        return 0

    app = EngineWindow(job)
    app.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
