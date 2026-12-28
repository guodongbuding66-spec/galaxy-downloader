from __future__ import annotations

"""Controllable aria2 transfer sessions for Galaxy Local Engine.

Upstream provenance
-------------------
Upstream: https://github.com/OpenSelena/omniget
Upstream path: src-tauri/omniget-core/src/core/tools/aria2.rs
Upstream revision: 73289076c7b4eade5eb85ab6f3948e30cec96a5e
License: GPL-3.0
Galaxy modifications: Ported the aria2 command/progress model to Python and added
pause/resume/cancel/retry lifecycle handling for the native Galaxy engine (2026-10-10).

Lifecycle design also follows the host-neutral queue semantics used by VidBee:
Upstream: https://github.com/nexmoe/VidBee
Upstream path: packages/task-queue/src/api/index.ts
Upstream revision: feeea6b2b5f451e62774c87c25f3056d583f494f
License: MIT
Galaxy modifications: Adapted queued/running/paused/completed/failed/cancelled
state semantics and bounded retry behavior; no TypeScript runtime code is required.
"""

import os
import re
import subprocess
import threading
import time
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Callable, Iterable
from urllib.parse import urlparse

from aria2_output_guard import (
    Aria2OutputGuard, Aria2TransferError,
    directory_identity as _directory_identity, safe_output_basename,
)
from direct_http_stream import SingleHttpResponseTransfer
from verified_http_ranges import RangeCheckpoint, VerifiedETagTransfer

ARIA2_PROGRESS_RE = re.compile(
    r"\((?P<percent>\d+)%\).*?DL:(?P<speed>[^\s\]]+)",
    re.IGNORECASE,
)
ARIA2_CONNECTIONS_RE = re.compile(r"\bCN:(?P<connections>\d+)", re.IGNORECASE)
ARIA2_ETA_RE = re.compile(r"\bETA:(?P<eta>[^\s\]]+)", re.IGNORECASE)
SHA256_RE = re.compile(r"^[A-Fa-f0-9]{64}$")
TERMINAL_STATES = frozenset({"completed", "failed", "cancelled"})
ACTIVE_STATES = frozenset({"queued", "running", "retrying", "pausing", "cancelling"})


@dataclass(frozen=True)
class Aria2Progress:
    percent: int = 0
    speed: str = ""
    eta: str = ""
    connections: int = 0


@dataclass(frozen=True)
class Aria2TransferOptions:
    source: str
    destination: Path
    file_name: str = ""
    connections: int = 16
    sha256: str = ""
    headers: tuple[str, ...] = ()
    seed_time_minutes: int = 0
    max_attempts: int = 3
    enable_strong_etag: bool = True


@dataclass(frozen=True)
class Aria2TransferSnapshot:
    state: str
    attempt: int
    max_attempts: int
    progress: Aria2Progress
    destination: Path
    error: str = ""
    returncode: int | None = None
    manual_resumes: int = 0
    checkpoint_directory: Path | None = None
    direct_without_sha: bool = False
    restart_required: bool = False
    publication_pending: bool = False
    strong_etag_verified: bool = False
    verified_range_bytes: int = 0
    verified_range_total: int = 0
    restarts_without_sha: int = 0
    retained_checkpoint_directories: tuple[Path, ...] = ()


def direct_integrity_note(snapshot: Aria2TransferSnapshot) -> str:
    """Shared live UI wording; never turn retained bytes into resume claims."""
    if not snapshot.direct_without_sha:
        return ""
    if snapshot.state == "cancelled":
        return "已取消；旧暂存不会自动用于续传。"
    if snapshot.publication_pending and snapshot.state in {"paused", "failed", "queued"}:
        return "完整响应已暂存；核验通过并处理目标冲突后，重试发布无需联网。"
    if snapshot.strong_etag_verified:
        if snapshot.state == "completed":
            return "强 ETag 同版本区间下载完成；已核验全部区间及本地字节，非可信文件 SHA-256 摘要保证。"
        if snapshot.state in {"paused","failed","retrying","queued"}:
            return f"已核验 {snapshot.verified_range_bytes:,}/{snapshot.verified_range_total:,} 字节；继续须重新核验本地字节和服务端强 ETag。"
        if snapshot.verified_range_total and snapshot.verified_range_bytes==snapshot.verified_range_total:
            return "全部区间已到齐，正在复核本地字节并安全发布；尚未完成。"
        return f"强 ETag 同版本核验区间：{snapshot.verified_range_bytes:,}/{snapshot.verified_range_total:,} 字节。"
    if snapshot.restart_required and snapshot.state in {"paused", "failed", "retrying", "queued"}:
        return "未提供 SHA-256；继续或重试将从零重新下载，旧暂存保留，不拼接不同版本。"
    if snapshot.restarts_without_sha:
        if snapshot.state == "completed":
            return f"已从零重新下载 {snapshot.restarts_without_sha} 次；旧暂存未自动删除。本地文件与本次接收字节一致，未提供可信源文件 SHA-256。"
        if snapshot.state in {"running", "queued", "retrying", "pausing"}:
            return f"正在从零重新下载（第 {snapshot.restarts_without_sha} 次）；旧暂存保留。"
        return f"已尝试从零重新下载 {snapshot.restarts_without_sha} 次，任务尚未完成；旧暂存保留。"
    if snapshot.state == "completed":
        return "本机 HTTP 单响应下载完成；本地文件与本次接收字节一致，未提供可信源文件 SHA-256。"
    if snapshot.state == "failed":
        return "本机 HTTP 单响应未完成；未发布成品。"
    return "未提供 SHA-256，使用本机 HTTP 单响应下载；部分文件不作断点拼接。"


@dataclass(frozen=True)
class Aria2TransferResult:
    destination: Path
    state: str
    attempts: int
    returncode: int


def parse_aria2_progress(line: object) -> Aria2Progress | None:
    """Parse aria2's compact status line.

    Example: ``[#2089b0 12MiB/100MiB(12%) CN:16 DL:5.0MiB ETA:10s]``.
    This intentionally accepts lines where ETA is absent near completion.
    """

    text = str(line or "").strip()
    match = ARIA2_PROGRESS_RE.search(text)
    if not match:
        return None
    connection_match = ARIA2_CONNECTIONS_RE.search(text)
    eta_match = ARIA2_ETA_RE.search(text)
    try:
        percent = max(0, min(100, int(match.group("percent") or 0)))
        connections = max(0, int(connection_match.group("connections") or 0)) if connection_match else 0
    except (TypeError, ValueError):
        return None
    return Aria2Progress(
        percent=percent,
        speed=str(match.group("speed") or ""),
        eta=str(eta_match.group("eta") or "") if eta_match else "",
        connections=connections,
    )


def _is_torrent_source(source: str) -> bool:
    if source.lower().startswith("magnet:"):
        return True
    try:
        scheme = urlparse(source).scheme.lower()
    except ValueError:
        return False
    # HTTP(S) links are direct file sources, even when their suffix says
    # .torrent. A Windows drive letter is not a network protocol.
    return (not scheme or (len(scheme) == 1 and source[1:2] == ":")) and Path(source).suffix.lower() == ".torrent"


def _reject_fragment_manifest(source: str) -> None:
    """Keep HLS/DASH manifests on yt-dlp/FFmpeg, never aria2.

    OmniGet's current security line explicitly avoids handing fragmented
    manifests to aria2. Galaxy keeps the same boundary rather than treating
    aria2 as a generic external downloader for HLS/DASH URLs.
    """

    if source.lower().startswith("magnet:"):
        return
    try:
        path = urlparse(source).path.lower()
    except ValueError:
        path = source.lower()
    if path.endswith((".m3u8", ".mpd")):
        raise Aria2TransferError("HLS/DASH 清单必须交给 yt-dlp/FFmpeg，不能直接交给 aria2c")


def _safe_file_name(value: object) -> str:
    text = str(value or "").strip()
    if not text:
        return ""
    if any(char in text for char in ("\r", "\n", "\x00")):
        raise Aria2TransferError("输出文件名包含非法字符")
    name = Path(text.replace("\\", "/")).name.strip(" .")
    if not name or name in {".", ".."}:
        raise Aria2TransferError("输出文件名无效")
    return safe_output_basename(name)


def _safe_headers(values: Iterable[object]) -> tuple[str, ...]:
    headers: list[str] = []
    for value in values:
        text = str(value or "").strip()
        if not text:
            continue
        if any(char in text for char in ("\r", "\n", "\x00")):
            raise Aria2TransferError("HTTP Header 包含非法换行")
        headers.append(text[:4096])
        if len(headers) >= 32:
            break
    return tuple(headers)


def normalize_options(options: Aria2TransferOptions) -> Aria2TransferOptions:
    source = str(options.source or "").strip()
    if not source:
        raise Aria2TransferError("aria2 source 不能为空")
    _reject_fragment_manifest(source)
    destination = Path(options.destination).expanduser()
    try:
        if destination.is_symlink():
            raise Aria2TransferError("aria2 下载目录不能是符号链接，请恢复原下载目录后重试。")
        destination.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        # A user may move the folder or disconnect its volume between
        # admission and resume. Never remove a conflicting user-owned file.
        raise Aria2TransferError("下载目录不可用。请恢复原下载目录并确认写入权限，再重试。") from exc
    try:
        connections = max(1, min(int(options.connections), 16))
        max_attempts = max(1, min(int(options.max_attempts), 5))
        seed_time = max(0, min(int(options.seed_time_minutes), 60))
    except (TypeError, ValueError) as exc:
        raise Aria2TransferError("aria2 数值参数无效") from exc
    sha256 = str(options.sha256 or "").strip()
    if sha256 and not SHA256_RE.fullmatch(sha256):
        raise Aria2TransferError("SHA-256 必须是 64 位十六进制")
    return Aria2TransferOptions(
        source=source,
        destination=destination,
        file_name=_safe_file_name(options.file_name),
        connections=connections,
        sha256=sha256.lower(),
        headers=_safe_headers(options.headers),
        seed_time_minutes=seed_time,
        max_attempts=max_attempts,
        enable_strong_etag=bool(options.enable_strong_etag),
    )


def build_aria2_command(executable: Path, options: Aria2TransferOptions) -> list[str]:
    """Construct a fresh one-shot command, without automatic resume.

    Actual desktop tasks use Aria2TransferSession and its private output
    guard; a raw command does not provide session-owned atomic publication.
    Limit this diagnostic/benchmark helper to an empty caller-owned directory.
    """
    opts = normalize_options(options)
    if _directory_identity(opts.destination) is None:
        raise Aria2TransferError("无法验证诊断下载目录身份。")
    try:
        if any(opts.destination.iterdir()):
            raise Aria2TransferError("原始诊断命令需要独立空目录；普通下载请使用受保护任务。")
    except OSError as exc:
        raise Aria2TransferError("无法检查诊断下载目录。") from exc
    return _command_from_options(executable, opts)


def _command_from_options(executable: Path, opts: Aria2TransferOptions, *, continuing: bool = False) -> list[str]:
    torrent = _is_torrent_source(opts.source)
    if not torrent and not opts.sha256:
        raise Aria2TransferError("无 SHA-256 的直接下载必须使用受保护的单一完整 HTTP 响应任务。")
    connections = opts.connections
    command = [
        str(executable),
        "--dir",
        str(opts.destination),
        "-x",
        str(connections),
        "-s",
        str(connections),
        "-k",
        "1M",
        f"--continue={'true' if continuing else 'false'}",
        "--auto-file-renaming=false",
        "--allow-overwrite=false",
        "--summary-interval=1",
        "--console-log-level=warn",
        "--download-result=hide",
        "--file-allocation=none",
    ]
    if torrent:
        command.extend(("--bt-seed-unverified=false", "--check-integrity=true", f"--seed-time={opts.seed_time_minutes}"))
    else:
        # A direct URL must not silently turn into a torrent or metalink
        # multi-file task because of a response filename/content type.
        command.extend(("--follow-torrent=false", "--follow-metalink=false"))
    if opts.file_name:
        command.extend(("--out", opts.file_name))
    if opts.sha256:
        command.append(f"--checksum=sha-256={opts.sha256}")
    for header in opts.headers:
        command.append(f"--header={header}")
    command.extend(("--", opts.source))
    return command


def _creation_flags() -> int:
    if os.name != "nt":
        return 0
    return int(getattr(subprocess, "CREATE_NO_WINDOW", 0))


class Aria2TransferSession:
    """One controllable aria2 transfer with bounded retry and resumable pause.

    Pause terminates the current transport and preserves private partial data.
    A direct partial may resume only with a trusted expected SHA-256 or a
    strictly bound strong HTTP ETag and rehashed completed ranges. Otherwise
    continue/retry starts a fresh single response, retaining the prior partial.
    Torrent pieces remain on aria2's separate integrity-checked path.
    """

    def __init__(
        self,
        executable: Path,
        options: Aria2TransferOptions,
        *,
        on_update: Callable[[Aria2TransferSnapshot], None] | None = None,
        popen_factory: Callable[..., subprocess.Popen[str]] | None = None,
        retry_base_seconds: float = 1.0,
    ) -> None:
        self.executable = Path(executable)
        self.options = normalize_options(options)
        self._output_directory_id = _directory_identity(self.options.destination)
        self._output_guard = Aria2OutputGuard(
            self.options.destination, self._output_directory_id,
            self.options.file_name, direct=not _is_torrent_source(self.options.source),
        )
        self._direct_without_sha = self._output_guard.direct and not self.options.sha256
        self._range_checkpoint: RangeCheckpoint | None = None
        self._range_disabled = not self.options.enable_strong_etag
        self._listener = on_update
        self._terminal_listener: Callable[[Aria2TransferSnapshot], None] | None = None
        self._popen_factory = popen_factory or subprocess.Popen
        self._retry_base_seconds = max(0.0, min(float(retry_base_seconds), 30.0))
        self._lock = threading.RLock()
        self._stop_event = threading.Event()
        self._pause_event = threading.Event()
        self._terminal_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._process: subprocess.Popen[str] | SingleHttpResponseTransfer | None = None
        self._state = "queued"
        # Budget measures failed-transfer attempts, not physical launches.
        self._attempt = 0
        self._next_attempt = False
        self._manual_resumes = 0
        self._progress = Aria2Progress()
        self._error = ""
        self._returncode: int | None = None

    @property
    def state(self) -> str:
        with self._lock:
            return self._state

    @property
    def active(self) -> bool:
        return self.state in ACTIVE_STATES

    def set_listener(self, listener: Callable[[Aria2TransferSnapshot], None] | None) -> None:
        with self._lock:
            self._listener = listener
        self._emit()

    def set_terminal_listener(self, listener: Callable[[Aria2TransferSnapshot], None]) -> None:
        """A terminal observer is independent from the replaceable UI listener.

        Publication is synchronous with the terminal state, so a user closing
        after the terminal result cannot race its history write. It receives
        an immutable snapshot and must not acquire the provider registry lock.
        """
        with self._lock:
            if self._terminal_listener is not None:
                raise Aria2TransferError("terminal observer already installed")
            self._terminal_listener = listener
            if self._state in TERMINAL_STATES:
                self._notify_terminal_locked()

    def _notify_terminal_locked(self) -> None:
        observer = self._terminal_listener
        if observer is not None:
            try:
                observer(self.snapshot())
            except Exception:
                pass
        self._terminal_event.set()

    def confirmed_output_path(self) -> Path | None:
        """Return the safely published direct file only after terminal success."""
        with self._lock:
            return self._output_guard.confirmed_output_path() if self._state == "completed" else None

    def local_output_location(self) -> Path | None:
        """A local-only UI location; never persist a partial or source URL."""
        with self._lock:
            if self._state == "completed" and self._output_guard.direct:
                return self._output_guard.confirmed_output_path()
            if self._state in {"paused", "failed", "cancelled", "completed"}:
                return self._output_guard.recovery_directory()
            return None

    def _current_range_checkpoint(self) -> RangeCheckpoint | None:
        if isinstance(self._process, VerifiedETagTransfer):
            return self._process.checkpoint
        return self._range_checkpoint

    def snapshot(self) -> Aria2TransferSnapshot:
        with self._lock:
            checkpoint=self._current_range_checkpoint()
            strong=checkpoint is not None and checkpoint.valid
            return Aria2TransferSnapshot(
                state=self._state,
                attempt=self._attempt,
                max_attempts=self.options.max_attempts,
                progress=self._progress,
                destination=(self._output_guard.stage if self._state == "completed" and
                             not self._output_guard.direct and self._output_guard.stage
                             else self.options.destination),
                error=self._error,
                returncode=self._returncode,
                manual_resumes=self._manual_resumes,
                checkpoint_directory=self._output_guard.stage if self._state != "completed" else None,
                direct_without_sha=self._direct_without_sha,
                restart_required=(self._direct_without_sha and not strong and bool(self._output_guard.manifest)
                                  and not self._output_guard.ready),
                publication_pending=self._output_guard.ready and self._state != "completed",
                strong_etag_verified=strong,
                verified_range_bytes=checkpoint.verified_bytes if strong else 0,
                verified_range_total=checkpoint.total if strong else 0,
                restarts_without_sha=self._output_guard.restarts_without_sha,
                retained_checkpoint_directories=self._output_guard.retained_checkpoint_directories(),
            )

    def _emit(self) -> None:
        snapshot = self.snapshot()
        with self._lock:
            listener = self._listener
        if listener is not None:
            try:
                listener(snapshot)
            except Exception:
                pass

    def _set_state(self, state: str, *, error: str | None = None, returncode: int | None = None) -> str:
        with self._lock:
            # Recheck control flags while publishing state; a cancel accepted
            # between process exit and state publication must not be overwritten.
            controlled = self._controlled_state_after_exit()
            if controlled is not None:
                state = controlled
            if state == "retrying":
                # The preceding attempt genuinely failed. If the user pauses
                # during backoff, remember to admit the next attempt on resume.
                self._next_attempt = True
            if state == "completed":
                try:
                    # Commit the actual artifact under the same state lock:
                    # a previously accepted cancel/pause must win before
                    # publication, while a committed file is terminal.
                    self._output_guard.publish()
                except Aria2TransferError as exc:
                    state = "failed"
                    error = str(exc)
            if state == "completed" and self._progress.percent < 100:
                self._progress = Aria2Progress(
                    percent=100, speed=self._progress.speed,
                    eta="", connections=self._progress.connections,
                )
            self._state = state
            if error is not None:
                self._error = error[:4000]
            if returncode is not None:
                self._returncode = int(returncode)
            if state in TERMINAL_STATES:
                self._output_guard.release()
                self._notify_terminal_locked()
        self._emit()
        return state

    def _launch_locked(self) -> None:
        """Start the next worker before releasing the admission lock."""
        self._stop_event.clear()
        self._pause_event.clear()
        self._terminal_event.clear()
        self._error = ""
        self._returncode = None
        checkpoint=self._range_checkpoint
        if self._direct_without_sha and self._output_guard.manifest and not self._output_guard.ready:
            if checkpoint and checkpoint.valid:
                self._progress=Aria2Progress(min(99,int(100*checkpoint.verified_bytes/checkpoint.total)))
            else:
                self._progress = Aria2Progress()  # No verified version to resume.
        self._state = "queued"
        self._thread = threading.Thread(target=self._run, name="GalaxyAria2Transfer", daemon=True)
        self._thread.start()

    def start(self) -> "Aria2TransferSession":
        with self._lock:
            # A terminal worker may still be unwinding its final notification,
            # although its aria2 child has already exited.
            if self._state == "completed":
                return self
            if (self._thread is not None and self._thread.is_alive()
                    and self._state not in TERMINAL_STATES and self._state != "paused"):
                return self
            if self._state == "paused":
                self._manual_resumes += 1
            elif self._state in TERMINAL_STATES:
                self._reset_budget_locked()
            self._launch_locked()
        self._emit()
        return self

    @staticmethod
    def _terminate_process(process: subprocess.Popen[str] | SingleHttpResponseTransfer | None) -> None:
        if process is None or process.poll() is not None:
            return
        try:
            process.terminate()
        except OSError:
            pass

    def pause(self) -> bool:
        with self._lock:
            if self._state not in {"running", "retrying"}:
                return False
            self._pause_event.set()
            self._state = "pausing"
            process = self._process
        self._emit()
        # The listener can yield until after a resume has launched a new
        # child. Terminate only the process owned by this pause request.
        self._terminate_process(process)
        return True

    def resume(self) -> bool:
        with self._lock:
            if self._state != "paused":
                return False
            self._manual_resumes += 1
            self._launch_locked()
        self._emit()
        return True

    def _reset_budget_locked(self) -> None:
        self._attempt = 0
        self._next_attempt = False
        self._manual_resumes = 0
        self._progress = Aria2Progress()

    def retry(self) -> bool:
        with self._lock:
            if self._state != "failed":
                return False
            self._reset_budget_locked()
            # Atomically admit exactly one replacement worker, even while the
            # old worker is still returning from its failed-state listener.
            self._launch_locked()
        self._emit()
        return True

    def cancel(self) -> bool:
        with self._lock:
            if self._state in TERMINAL_STATES:
                return False
            self._pause_event.clear()
            self._stop_event.set()
            thread_alive = bool(self._thread and self._thread.is_alive())
            if self._state == "paused" or not thread_alive:
                self._state = "cancelled"
                self._output_guard.release()
                self._notify_terminal_locked()
                immediate = True
            else:
                self._state = "cancelling"
                immediate = False
            process = self._process
        self._emit()
        if not immediate:
            self._terminate_process(process)
        return True

    def wait(self, timeout: float | None = None) -> Aria2TransferSnapshot:
        self._terminal_event.wait(timeout=timeout)
        return self.snapshot()

    def join(self, timeout: float | None = None) -> None:
        with self._lock:
            thread = self._thread
        if thread is not None:
            thread.join(timeout=timeout)

    def _controlled_state_after_exit(self) -> str | None:
        if self._stop_event.is_set():
            return "cancelled"
        if self._pause_event.is_set():
            return "paused"
        return None

    def _run(self) -> None:
        while True:
            controlled = self._controlled_state_after_exit()
            if controlled is not None:
                self._set_state(controlled)
                return

            with self._lock:
                if self._attempt == 0 or self._next_attempt:
                    self._attempt += 1
                    self._next_attempt = False
                attempt = self._attempt
                self._returncode = None  # No child has exited on this attempt yet.
            if self._set_state("running", error="") != "running":
                return
            try:
                returncode, detail = self._run_once()
            except Aria2TransferError as exc:
                # The output directory is rechecked on each launch. A local
                # preflight rejection has no child exit code and cannot be
                # cured by automatically retrying the same configuration.
                self._set_state("failed", error=str(exc))
                return

            controlled = self._controlled_state_after_exit()
            if controlled is not None:
                self._set_state(controlled, returncode=returncode)
                return
            if returncode == 0:
                self._set_state("completed", returncode=0)
                return

            if attempt >= self.options.max_attempts:
                self._set_state("failed", error=detail or f"aria2c exited with {returncode}", returncode=returncode)
                return

            if self._set_state("retrying", error=detail or f"aria2c exited with {returncode}", returncode=returncode) != "retrying":
                return
            delay = min(30.0, self._retry_base_seconds * (2 ** max(0, attempt - 1)))
            deadline = time.monotonic() + delay
            while time.monotonic() < deadline:
                controlled = self._controlled_state_after_exit()
                if controlled is not None:
                    self._set_state(controlled, returncode=returncode)
                    return
                time.sleep(min(0.1, max(0.0, deadline - time.monotonic())))

    def _run_single_response(self, stage: Path, file_name: str) -> tuple[int, str]:
        def progress(percent: int, speed: str, eta: str) -> None:
            with self._lock:
                connections=transfer.range_active_connections if transfer.checkpoint else 1
                self._progress = Aria2Progress(percent, speed, eta, connections)
            self._emit()

        transfer = VerifiedETagTransfer(self.options.source, stage, file_name,
                                       self.options.headers, progress,
                                       connections=self.options.connections,
                                       checkpoint=self._range_checkpoint,
                                       enable_ranges=not self._range_disabled)
        with self._lock:
            self._process = transfer
        if self._controlled_state_after_exit() is not None:
            transfer.terminate()
        try:
            try:
                code, detail = transfer.run()
            except Aria2TransferError:
                self._output_guard.child_exited(2)
                raise
            checkpoint=transfer.checkpoint
            if code==0 and checkpoint is None:
                # Ordinary no-SHA responses have a local received-byte receipt
                # too. Do not make the stage ready until the manifest is bound
                # to the actual verified artifact, not a substitute pathname.
                receipt=transfer.local_receipt
                if receipt is None:
                    self._output_guard.child_exited(2)
                    raise Aria2TransferError("缺少本任务单流字节核验凭据，停止发布。")
                self._output_guard.child_exited(code,verified_single_file=(receipt.name,receipt.stamp))
            else:
                self._output_guard.child_exited(code)
            if code==0 and checkpoint is not None:
                # Worker hashes and coverage were verified before returning;
                # require the exact file stamp captured by that verification
                # to be the artifact captured for no-replace publication.
                if (not checkpoint.valid or checkpoint.final_stamp is None or
                        self._output_guard.manifest!=((checkpoint.name,checkpoint.final_stamp),)):
                    checkpoint.valid=False
                    self._output_guard.ready=False
                    raise Aria2TransferError("已核验分段文件在发布前变化，停止发布。")
            return code, detail
        finally:
            with self._lock:
                self._range_checkpoint=transfer.checkpoint
                if self._process is transfer:
                    self._process = None

    def _run_once(self) -> tuple[int, str]:
        if self._controlled_state_after_exit() is not None:
            return -1, ""
        current_dir_id = _directory_identity(self.options.destination)
        if self._output_directory_id is not None and current_dir_id != self._output_directory_id:
            raise Aria2TransferError("下载目录已更换。请恢复原目录后重试，或在新目录中新建任务。")
        prior_restarts = self._output_guard.restarts_without_sha
        if self._range_checkpoint is not None and not self._range_checkpoint.valid:
            # A protocol/version mismatch must not silently try another
            # validator. Only the user's explicit subsequent restart uses
            # the R19 single-response path in a fresh independent stage.
            self._range_checkpoint=None
            self._range_disabled=True
        native=self._range_checkpoint
        stage, file_name, continuing = self._output_guard.prepare(
            allow_direct_resume=not self._direct_without_sha or native is not None,
            native_checkpoint_name=native.name if native is not None else None)
        if self._output_guard.restarts_without_sha != prior_restarts:
            with self._lock:
                self._progress = Aria2Progress()
            self._emit()
        if self._controlled_state_after_exit() is not None:
            return -1, ""
        if self._output_guard.ready:
            # A previous child finished; a failed no-replace publication may
            # be retried from the confirmed staged artifact without networking.
            return 0, ""
        if self._direct_without_sha:
            return self._run_single_response(stage, file_name)
        command = _command_from_options(self.executable, replace(self.options, destination=stage, file_name=file_name), continuing=continuing)
        try:
            process = self._popen_factory(
                command,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
                shell=False,
                creationflags=_creation_flags(),
            )
        except OSError as exc:
            return 127, str(exc)
        with self._lock:
            self._process = process
        # A pause/cancel can land while Popen is publishing its child.
        # Don't wait for a silent child to produce a line before stopping it.
        if self._controlled_state_after_exit() is not None:
            self._terminate_process(process)
        last_line = ""
        try:
            stream = process.stdout
            if stream is not None:
                for line in stream:
                    text = str(line or "").strip()
                    if text:
                        last_line = text[-4000:]
                    progress = parse_aria2_progress(text)
                    if progress is not None:
                        with self._lock:
                            # A child may finish its bytes before safe final
                            # publication succeeds. Only _set_state can show 100%.
                            self._progress = replace(progress, percent=min(progress.percent, 99))
                        self._emit()
                    if self._stop_event.is_set() or self._pause_event.is_set():
                        self._terminate_process(process)
            try:
                returncode = int(process.wait())
            except (OSError, ValueError):
                returncode = int(process.poll() or 1)
            self._output_guard.child_exited(returncode)
            return returncode, last_line
        finally:
            with self._lock:
                if self._process is process:
                    self._process = None


def run_aria2_transfer_self_test() -> None:
    import tempfile
    with tempfile.TemporaryDirectory(prefix="galaxy-aria2-selftest-") as directory:
        _self_test_in(Path(directory))


def _self_test_in(download_dir: Path) -> None:
    parsed = parse_aria2_progress("[#2089b0 12MiB/100MiB(12%) CN:16 DL:5.0MiB ETA:10s]")
    assert parsed == Aria2Progress(percent=12, speed="5.0MiB", eta="10s", connections=16)
    assert parse_aria2_progress("Download complete") is None

    options = normalize_options(
        Aria2TransferOptions(
            source="magnet:?xt=urn:btih:0123456789abcdef0123456789abcdef01234567",
            destination=download_dir,
            connections=99,
            max_attempts=99,
            seed_time_minutes=0,
        )
    )
    assert options.connections == 16
    assert options.max_attempts == 5
    command = build_aria2_command(Path("aria2c"), options)
    assert "--continue=false" in command and "--allow-overwrite=false" in command
    assert "--seed-time=0" in command
    assert command[-2] == "--"
    assert command[-1].startswith("magnet:")

    try:
        normalize_options(
            Aria2TransferOptions(
                source="https://media.example/video/master.m3u8",
                destination=download_dir,
            )
        )
    except Aria2TransferError:
        pass
    else:
        raise AssertionError("HLS manifest was incorrectly accepted by aria2 layer")

    try:
        normalize_options(
            Aria2TransferOptions(
                source="https://example.com/file.zip",
                destination=download_dir,
                headers=("X-Test: ok\r\nInjected: 1",),
            )
        )
    except Aria2TransferError:
        pass
    else:
        raise AssertionError("header injection was accepted")

    class FakeProcess:
        def __init__(self, lines: list[str], returncode: int) -> None:
            self.stdout = iter(lines)
            self._returncode = returncode
            self.terminated = False

        def wait(self) -> int:
            return self._returncode

        def poll(self) -> int | None:
            return self._returncode

        def terminate(self) -> None:
            self.terminated = True
            self._returncode = 143

    calls = 0

    def fake_popen(*_args, **_kwargs):
        nonlocal calls
        calls += 1
        if calls == 1:
            return FakeProcess(["temporary failure\n"], 2)
        command = _args[0]
        stage = Path(command[command.index("--dir")+1])
        (stage/"file.zip").write_bytes(b"self-test result")
        return FakeProcess(["[#1 1MiB/1MiB(100%) CN:4 DL:2MiB]\n"], 0)

    session = Aria2TransferSession(
        Path("aria2c"),
        Aria2TransferOptions(
            source="https://example.com/file.zip",
            destination=download_dir,
            file_name="file.zip",
            sha256="a" * 64,  # Synthetic child exercises the aria2 backend only.
            max_attempts=2,
        ),
        popen_factory=fake_popen,
        retry_base_seconds=0,
    )
    session.start()
    snapshot = session.wait(timeout=2)
    assert snapshot.state == "completed"
    assert snapshot.attempt == 2
    assert snapshot.progress.percent == 100
    assert (download_dir/"file.zip").read_bytes() == b"self-test result"

    paused = Aria2TransferSession(
        Path("aria2c"),
        Aria2TransferOptions(source="https://example.com/file2.zip", destination=download_dir),
    )
    paused._set_state("paused")
    assert paused.cancel() is True
    assert paused.snapshot().state == "cancelled"


if __name__ == "__main__":
    run_aria2_transfer_self_test()
    print("aria2_transfer self-test: OK")
