from __future__ import annotations

"""Expose aria2 transfers as first-class Galaxy local tasks."""

import threading
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from aria2_transfer import Aria2Progress, Aria2TransferSnapshot, direct_integrity_note
from job_history import record_aria2_terminal_history, register_history_clear_hook
from local_task_provider import (
    LocalTaskActionResult,
    LocalTaskSnapshot,
    install_local_task_provider_bridge,
    register_local_task_provider,
)

_PROVIDER_ID = "aria2"
_PROVIDER_LABEL = "aria2"
_MAX_RETAINED_TERMINAL = 40
_TERMINAL = frozenset({"completed", "failed", "cancelled"})
_ACTIVE = frozenset({"queued", "running", "retrying", "pausing", "cancelling"})
_STATE_MAP = {
    "queued": "queued", "running": "active", "retrying": "active", "pausing": "active",
    "paused": "paused", "cancelling": "active", "cancelled": "cancelled",
    "completed": "completed", "failed": "failed",
}


@dataclass
class _TrackedSession:
    task_id: str
    session: Any
    title: str
    task_type: str
    history_engine: Any = None
    history_generation: int | None = None
    history_status: str = ""
    hidden_before_generation: int = 0


_HISTORY_ENGINE = None
_LOCK = threading.RLock()
_SESSIONS: dict[str, _TrackedSession] = {}


def _source_kind(source: str) -> str:
    """Label the input transport, not a downloaded filename or payload type.

    HTTP and HTTPS can carry arbitrary content, including a torrent file.
    Inspect their scheme *before* looking at a local file suffix. A Windows
    drive letter is not a URL protocol. Unknown inputs remain generic.
    """
    try:
        scheme = urlsplit(source).scheme.lower()
    except ValueError:
        return "aria2"
    if scheme in {"http", "https"}:
        return scheme.upper()
    if scheme == "magnet":
        return "Magnet"
    if scheme and not (len(scheme) == 1 and source[1:2] == ":"):
        return "aria2"
    return "Torrent" if Path(source.replace("\\", "/")).suffix.lower() == ".torrent" else "aria2"


def _title_for_session(session: Any, source: str, task_type: str) -> str:
    if task_type == "Magnet":
        return "Magnet 下载"
    if task_type == "Torrent":
        name = Path(source.replace("\\", "/")).name.strip()
        return name[:180] or "Torrent 下载"
    # Never derive a title from a remote URL. Its path, query or fragment
    # could include credentials or signed access parameters.
    name = str(getattr(getattr(session, "options", None), "file_name", "") or "").strip()
    return name[:180] or f"{task_type} 下载"


def _snapshot(session: Any) -> Aria2TransferSnapshot:
    value = session.snapshot()
    if not isinstance(value, Aria2TransferSnapshot):
        raise TypeError("aria2 session returned an invalid snapshot")
    return value


def _prune_locked() -> None:
    terminal_ids: list[str] = []
    for task_id, record in _SESSIONS.items():
        try:
            if _snapshot(record.session).state in _TERMINAL:
                terminal_ids.append(task_id)
        except Exception:
            terminal_ids.append(task_id)
    overflow = max(0, len(terminal_ids) - _MAX_RETAINED_TERMINAL)
    for task_id in terminal_ids[:overflow]:
        _SESSIONS.pop(task_id, None)


def register_aria2_session(session: Any, *, title: str = "", engine_module: Any = None) -> str:
    if session is None or not callable(getattr(session, "snapshot", None)):
        raise TypeError("aria2 session must expose snapshot()")
    with _LOCK:
        # Reopening a presenter or a concurrent caller must not create two
        # rows for one running worker. Preserve its initial title and ID.
        # Distinct session objects may intentionally have the same source.
        for existing in _SESSIONS.values():
            if existing.session is session:
                return existing.task_id
        task_id = f"aria2-{uuid.uuid4().hex[:16]}"
        source = str(getattr(getattr(session, "options", None), "source", "") or "").strip()
        task_type = _source_kind(source)
        engine = engine_module if engine_module is not None else _HISTORY_ENGINE
        record = _TrackedSession(task_id, session, str(title or "").strip()[:180] or _title_for_session(session, source, task_type), task_type, engine)
        terminal_listener = getattr(session, "set_terminal_listener", None)
        if engine is not None and callable(terminal_listener):
            register_history_clear_hook(_hide_terminal_history_before)

            def on_terminal(snapshot: Aria2TransferSnapshot) -> None:
                # Do not acquire _LOCK here; session lock is already held.
                # Preserve the R15 privacy contract: a server-provided or
                # URL-derived basename can contain a private path token. It
                # can be located live, but only an explicit local filename
                # is eligible for terminal history's verified output path.
                explicit_name = getattr(getattr(session, "options", None), "file_name", "")
                output = (session.confirmed_output_path() if explicit_name and
                          task_type in {"HTTP", "HTTPS"} and snapshot.state == "completed" else None)
                generation, status = record_aria2_terminal_history(engine, task_id, task_type, snapshot.state, completed_file=output)
                record.history_generation = generation
                record.history_status = status
            terminal_listener(on_terminal)
        _SESSIONS[task_id] = record
        _prune_locked()
        return task_id


def _hide_terminal_history_before(engine_module, generation: int) -> None:
    # Keep session identity and active work alive. Only conceal terminal
    # views that predate this clear; a new retry/terminal is a new event.
    with _LOCK:
        for record in _SESSIONS.values():
            if record.history_engine is engine_module:
                record.hidden_before_generation = max(record.hidden_before_generation, generation)


def aria2_tasks_active() -> bool:
    with _LOCK:
        records = tuple(_SESSIONS.values())
    for record in records:
        try:
            if _snapshot(record.session).state in _ACTIVE:
                return True
        except Exception:
            continue
    return False


def cancel_active_aria2_tasks() -> int:
    with _LOCK:
        records = tuple(_SESSIONS.values())
    changed = 0
    for record in records:
        try:
            snapshot = _snapshot(record.session)
            if snapshot.state in _ACTIVE or snapshot.state == "paused":
                changed += 1 if bool(record.session.cancel()) else 0
        except Exception:
            continue
    return changed


def aria2_task_location(task_id: str) -> Path | None:
    """Verified local output/checkpoint location for the native Task Center."""
    with _LOCK:
        record = _SESSIONS.get(str(task_id or ""))
    if record is None:
        return None
    accessor = getattr(record.session, "local_output_location", None)
    try:
        return accessor() if callable(accessor) else None
    except Exception:
        return None


def aria2_task_requires_restart(task_id: str) -> bool:
    with _LOCK:
        record = _SESSIONS.get(str(task_id or ""))
    try:
        return record is not None and _snapshot(record.session).restart_required
    except Exception:
        return False


def _detail(snapshot: Aria2TransferSnapshot) -> str:
    progress = snapshot.progress
    parts: list[str] = []
    if progress.speed: parts.append(f"速度 {progress.speed}/s")
    if progress.eta: parts.append(f"剩余 {progress.eta}")
    if progress.connections: parts.append(f"连接 {progress.connections}")
    if snapshot.attempt: parts.append(f"尝试 {snapshot.attempt}/{snapshot.max_attempts}")
    if snapshot.manual_resumes:
        action = "手动继续" if snapshot.direct_without_sha and not snapshot.strong_etag_verified else "手动续传"
        parts.append(f"{action} {snapshot.manual_resumes} 次")
    if snapshot.error and snapshot.state in {"failed", "retrying"}: parts.append(snapshot.error[:220])
    return " · ".join(parts) or "aria2c 本机传输"


def _actions(snapshot: Aria2TransferSnapshot) -> tuple[str, ...]:
    if snapshot.state in {"running", "retrying"}:
        return ("pause", "cancel")
    if snapshot.state == "paused":
        return ("resume", "cancel")
    if snapshot.state in {"queued", "pausing", "cancelling"}:
        return ("cancel",)
    if snapshot.state == "failed":
        return ("retry",)
    return ()


def _recovery_label(snapshot: Aria2TransferSnapshot) -> str:
    """Presentation only; retained bytes are not evidence of safe resume."""
    if snapshot.state == "cancelled":
        return "不提供恢复"
    if snapshot.state not in {"paused", "failed"}:
        return ""
    paused = snapshot.state == "paused"
    if snapshot.publication_pending:
        return "待核验发布"
    if snapshot.direct_without_sha:
        if snapshot.restart_required:
            return "从头下载" if paused else "从头重试"
        if snapshot.strong_etag_verified:
            if paused and snapshot.verified_range_bytes > 0:
                return "核验后续传"
            return "核验后继续" if paused else "核验后重试"
        return "从零开始" if paused else "从头重试"
    if snapshot.checkpoint_directory:
        return "核验后继续" if paused else "核验后重试"
    return "继续任务" if paused else "重试任务"


def _recovery_action_message(snapshot: Aria2TransferSnapshot, action: str, changed: bool) -> str:
    if not changed:
        return "任务状态未改变，请核对当前状态。"
    if snapshot.publication_pending:
        return "已请求核验并发布暂存；处理结果以任务状态为准。"
    if snapshot.restart_required:
        request = "从头下载" if action == "resume" else "从头重试"
        return f"已请求{request}；旧暂存保留。"
    if snapshot.direct_without_sha and snapshot.strong_etag_verified:
        return "已请求继续核验；重新核验本地字节和服务端强 ETag 后才能复用区间。"
    if snapshot.direct_without_sha:
        return "已请求从零开始；未提供可信 SHA-256 摘要。"
    request = "继续" if action == "resume" else "重试"
    return f"已请求{request}任务；仅在核验允许时复用断点。"


def _provider_snapshots() -> tuple[LocalTaskSnapshot, ...]:
    with _LOCK:
        records = tuple(_SESSIONS.values())
    output: list[LocalTaskSnapshot] = []
    for record in records:
        try:
            snapshot = _snapshot(record.session)
        except Exception:
            continue
        if (snapshot.state in _TERMINAL and record.history_generation is not None
                and record.history_generation < record.hidden_before_generation):
            continue
        state = _STATE_MAP.get(snapshot.state, "failed")
        progress = max(0.0, min(float(snapshot.progress.percent), 100.0))
        failure = "aria2 传输失败" if snapshot.state == "failed" else ""
        advice = ""
        note = direct_integrity_note(snapshot)
        if note:
            advice = note
        elif snapshot.state == "failed":
            advice = "可在任务中心重试；仅复用本任务已核验的暂存断点。"
        elif snapshot.state == "paused":
            advice = "可从任务中心继续；取消则保留本任务暂存文件。"
        if snapshot.state == "failed" and snapshot.error:
            # Put the actual failure reason before the recovery instructions.
            # The bounded task-center viewport must not hide a validator
            # change behind generic restart advice; full details remain below.
            advice = snapshot.error[:220] + ("\n" + advice if advice else "")
        if snapshot.retained_checkpoint_directories:
            previous = "、".join(path.name for path in snapshot.retained_checkpoint_directories)
            advice += f" 旧暂存位于下载目录：{previous}。"
        if snapshot.checkpoint_directory and snapshot.state in {"paused", "failed", "cancelled"}:
            advice = (advice + " " if advice else "") + "选中任务，点击“暂存目录”查看保留文件。"
        if snapshot.state in _TERMINAL and record.history_status == "failed":
            advice = (advice + " " if advice else "") + "本次历史记录未能保存；传输结果不受影响。"
        output.append(LocalTaskSnapshot(
            task_id=record.task_id,
            state=state,
            title=record.title,
            provider_label=("HTTP 核验区间" if snapshot.strong_etag_verified else "HTTP 单流") if snapshot.direct_without_sha else _PROVIDER_LABEL,
            task_type=record.task_type,
            progress_percent=progress,
            detail=_detail(snapshot),
            advice=advice,
            failure_label=failure,
            actions=_actions(snapshot),
            recovery_label=_recovery_label(snapshot),
        ))
    return tuple(output)


def _provider_action(task_id: str, action: str) -> LocalTaskActionResult:
    with _LOCK:
        record = _SESSIONS.get(str(task_id or ""))
    if record is None:
        return LocalTaskActionResult(False, False, "aria2 任务不存在或已清理。")
    try:
        snapshot = _snapshot(record.session)
        if action == "pause" and snapshot.state in {"running", "retrying"}:
            changed = bool(record.session.pause())
            return LocalTaskActionResult(True, changed, "已请求暂停并保留任务暂存；恢复方式待核验。" if changed else "任务状态未改变，请核对当前状态。")
        if action == "resume" and snapshot.state == "paused":
            changed = bool(record.session.resume())
            return LocalTaskActionResult(True, changed, _recovery_action_message(snapshot, "resume", changed))
        if action == "cancel" and (snapshot.state in _ACTIVE or snapshot.state == "paused"):
            changed = bool(record.session.cancel())
            return LocalTaskActionResult(True, changed, "aria2 任务已请求取消。")
        if action == "retry" and snapshot.state == "failed":
            changed = bool(record.session.retry())
            return LocalTaskActionResult(True, changed, _recovery_action_message(snapshot, "retry", changed))
    except Exception as exc:
        return LocalTaskActionResult(False, False, f"aria2 任务操作失败：{exc}")
    return LocalTaskActionResult(False, False, "当前 aria2 状态不允许这个操作。")


def _install_close_guard(engine_module) -> None:
    window_cls = engine_module.EngineWindow
    if getattr(window_cls, "_galaxy_aria2_close_guard_installed", False):
        return
    original_close = getattr(window_cls, "close_app", None)
    if not callable(original_close):
        return

    def close_with_aria2(window) -> None:
        if not aria2_tasks_active():
            original_close(window)
            return
        if getattr(window, "_galaxy_aria2_close_pending", False):
            return
        window._galaxy_aria2_close_pending = True
        cancel_active_aria2_tasks()
        setter = getattr(window, "set_status", None)
        if callable(setter):
            try: setter("Cancelling", "正在安全停止 aria2/Torrent 传输…")
            except Exception: pass

        def finish_when_idle() -> None:
            if aria2_tasks_active():
                try: window.after(100, finish_when_idle)
                except Exception: pass
                return
            original_close(window)

        try: window.after(100, finish_when_idle)
        except Exception: original_close(window)

    window_cls.close_app = close_with_aria2
    window_cls._galaxy_aria2_close_guard_installed = True


def install_aria2_task_provider(engine_module):
    global _HISTORY_ENGINE
    _HISTORY_ENGINE = engine_module
    register_history_clear_hook(_hide_terminal_history_before)
    if getattr(engine_module, "_galaxy_aria2_task_provider_installed", False):
        return engine_module.EngineWindow
    register_local_task_provider(_PROVIDER_ID, label=_PROVIDER_LABEL, snapshot=_provider_snapshots, action=_provider_action)
    install_local_task_provider_bridge(engine_module)
    _install_close_guard(engine_module)
    engine_module._galaxy_aria2_task_provider_installed = True
    return engine_module.EngineWindow


def run_aria2_task_provider_self_test() -> None:
    class _Options:
        source = "magnet:?xt=urn:btih:0123456789abcdef0123456789abcdef01234567"
        file_name = ""

    class _FakeSession:
        options = _Options()
        def __init__(self) -> None: self.state = "running"
        def snapshot(self) -> Aria2TransferSnapshot:
            return Aria2TransferSnapshot(self.state, 1, 3, Aria2Progress(42, "3.2MiB", "18s", 16), Path("downloads/torrents"), "temporary" if self.state == "failed" else "", 2 if self.state == "failed" else None)
        def pause(self) -> bool:
            if self.state not in {"running", "retrying"}: return False
            self.state = "paused"; return True
        def resume(self) -> bool:
            if self.state != "paused": return False
            self.state = "running"; return True
        def cancel(self) -> bool: self.state = "cancelled"; return True
        def retry(self) -> bool:
            if self.state != "failed": return False
            self.state = "queued"; return True

    fake = _FakeSession()
    task_id = register_aria2_session(fake)
    try:
        row = [item for item in _provider_snapshots() if item.task_id == task_id][0]
        assert row.state == "active" and row.progress_percent == 42.0
        assert row.actions == ("pause", "cancel")
        paused = _provider_action(task_id, "pause")
        assert paused.ok is True and paused.changed is True and fake.state == "paused"
        paused_row = [item for item in _provider_snapshots() if item.task_id == task_id][0]
        assert paused_row.actions == ("resume", "cancel")
        resumed = _provider_action(task_id, "resume")
        assert resumed.ok is True and resumed.changed is True and fake.state == "running"
        cancelled = _provider_action(task_id, "cancel")
        assert cancelled.ok is True and fake.state == "cancelled"
        fake.state = "failed"
        failed = [item for item in _provider_snapshots() if item.task_id == task_id][0]
        assert failed.state == "failed" and failed.actions == ("retry",)
        retried = _provider_action(task_id, "retry")
        assert retried.ok is True and fake.state == "queued"
    finally:
        with _LOCK:
            _SESSIONS.pop(task_id, None)
