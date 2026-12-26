"""Same-volume private staging and no-replace publication for local cleanup.

Media and its audit sidecar cannot be committed as a single portable atomic
operation. Prepare both before publication; commit media first, then its
audit. If an intervening conflict prevents the audit, retain all existing
entries and the uncommitted audit and report a failed, incomplete publication.
Never unlink a final path or recursively delete an unverified staging tree.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import stat
import unicodedata
from typing import Any, Callable

from aria2_output_guard import safe_output_basename, Aria2TransferError
from native_media_output import (
    _dir_identity, _entry_exists, _file_stamp, _private_directory,
    _publish_no_replace, _read_checked, _same_published_entry,
    MediaOutputError,
)


def _error(message: str):
    # Import lazily: media_cleanup defines the public exception types and
    # uses this helper for all three processing backends.
    from media_cleanup import MediaCleanupError
    return MediaCleanupError(message)


def _cancelled(message: str):
    from media_cleanup import MediaCleanupCancelled
    return MediaCleanupCancelled(message)


def lexical_output_path(value: Path) -> Path:
    """Resolve the parent, never the destination entry (which may be a link)."""
    raw = Path(value).expanduser()
    try:
        safe_output_basename(raw.name)
        return raw.parent.resolve() / raw.name
    except (OSError, ValueError, RuntimeError, Aria2TransferError) as exc:
        raise _error("输出路径无效；请选择安全的文件名和目录。") from exc


def manifest_path(output: Path) -> Path:
    return output.with_suffix(output.suffix + ".cleanup.json")


def _fold(value: str) -> str:
    return unicodedata.normalize("NFC", value).casefold()


def slot_available(path: Path, *, paired: bool = False) -> bool:
    """Treat dangling links, directories and portable name aliases as occupied."""
    targets = (path, manifest_path(path)) if paired else (path,)
    try:
        for target in targets:
            safe_output_basename(target.name)
            if _entry_exists(target):
                return False
        try:
            names = {_fold(name) for name in os.listdir(path.parent)}
        except FileNotFoundError:
            names = set()
        return all(_fold(target.name) not in names for target in targets)
    except (OSError, ValueError, Aria2TransferError) as exc:
        raise _error("无法安全确认输出名称是否可用。") from exc


class CleanupPublication:
    """One operation owns a new private staging directory, never a final name."""

    def __init__(self, target: Path, *, paired: bool = False, cancel_event=None):
        # Public callers already canonicalize only the parent. Do not
        # resolve it again: a new symlink at that parent must fail closed.
        self.target = Path(target)
        if not self.target.is_absolute():
            self.target = lexical_output_path(self.target)
        else:
            try:
                safe_output_basename(self.target.name)
            except Aria2TransferError as exc:
                raise _error("输出文件名无效。") from exc
        self.audit_target = manifest_path(self.target) if paired else None
        self.cancel_event = cancel_event
        self.media_committed = False
        self.audit_committed = False
        self.check_cancel()
        try:
            self.target.parent.mkdir(parents=True, exist_ok=True)
            self.parent_identity = _dir_identity(self.target.parent)
            if not slot_available(self.target, paired=paired):
                raise _error("目标成品或审计文件已存在；不会覆盖，请选择其他名称后重试。")
            self.stage = _private_directory(self.target.parent, self.parent_identity, ".galaxy-cleanup-")
            self.stage_identity = _dir_identity(self.stage)
            if self.stage_identity[0] != self.parent_identity[0]:
                raise MediaOutputError("暂存目录与目标不在同一卷。")
        except (OSError, MediaOutputError) as exc:
            raise _error(f"无法建立安全的本地清理暂存：{exc}") from exc
        self.media = self.stage / ("media" + self.target.suffix.lower())
        self.audit = self.stage / "audit.json"

    def __enter__(self):
        return self

    def is_cancelled(self) -> bool:
        return bool(self.cancel_event is not None and self.cancel_event.is_set())

    def check_cancel(self) -> None:
        if not self.media_committed and self.is_cancelled():
            raise _cancelled("清理任务已取消；不会发布或覆盖文件。")

    def assert_identity(self) -> None:
        if (_dir_identity(self.target.parent) != self.parent_identity or
                _dir_identity(self.stage) != self.stage_identity):
            raise _error("目标或暂存目录已移动/更换；不会向替代目录发布。")

    def prepare_media(self) -> Path:
        self.check_cancel()
        self.assert_identity()
        if _entry_exists(self.media):
            raise _error("本任务暂存文件已被占用；不会覆盖。")
        return self.media

    def confirm_media_entry(self) -> None:
        self.assert_identity()
        if _file_stamp(self.media)[3] <= 0:
            raise _error("暂存成品为空或无法确认。")

    def write_json(self, payload: dict[str, Any], *, audit: bool = False) -> None:
        self.check_cancel()
        self.assert_identity()
        target = self.audit if audit else self.media
        # Exclusive creation even within private staging. Never truncate a
        # file that appeared after allocation.
        with target.open("x", encoding="utf-8") as handle:
            json.dump(payload, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
            handle.flush()

    def _hash(self, path: Path) -> tuple[str, tuple[int, ...]]:
        try:
            digest, stamp, _ = _read_checked(path, self.is_cancelled)
        except MediaOutputError:
            self.check_cancel()
            raise
        if stamp[3] <= 0:
            raise _error("暂存结果为空；不会发布。")
        return digest, stamp

    def _publish(self, source: Path, target: Path, stamp: tuple[int, ...], *,
                 cancel_before_commit: bool) -> None:
        _publish_no_replace(
            source, target, self.stage, self.target.parent, self.stage_identity,
            self.parent_identity, self.is_cancelled if cancel_before_commit else (lambda: False), stamp,
        )

    def commit(self, audit_payload: Callable[[str], dict[str, Any]] | None = None) -> str:
        """Return the verified output digest only after complete publication."""
        if (audit_payload is None) != (self.audit_target is None):
            raise _error("清理审计发布参数不完整。")
        self.check_cancel()
        self.assert_identity()
        digest, media_stamp = self._hash(self.media)
        if audit_payload is not None:
            self.write_json(audit_payload(digest), audit=True)
            _audit_digest, audit_stamp = self._hash(self.audit)
        self.check_cancel()
        self.assert_identity()
        # A conflict detected for either name here publishes neither.
        if not slot_available(self.target, paired=self.audit_target is not None):
            raise _error("目标成品或审计文件已被占用；不会覆盖，暂存保留。")
        try:
            self._publish(self.media, self.target, media_stamp, cancel_before_commit=True)
        except MediaOutputError:
            self.check_cancel()
            raise
        self.media_committed = True
        # The shared publisher validates inode/size/mtime and refuses links.
        # Check again before and after completing the paired receipt.
        final_stamp = _file_stamp(self.target)
        if not _same_published_entry(final_stamp, media_stamp):
            raise _error("发布后的成品身份无法确认。")
        if self.audit_target is not None:
            # Media publication is the commit point: finish the audit if
            # possible, even if cancellation raced after the atomic commit.
            self._publish(self.audit, self.audit_target, audit_stamp, cancel_before_commit=False)
            self.audit_committed = True
            final_audit_stamp = _file_stamp(self.audit_target)
            if not _same_published_entry(final_audit_stamp, audit_stamp):
                raise _error("发布后的审计文件身份无法确认。")
        if (_dir_identity(self.target.parent) != self.parent_identity or
                _file_stamp(self.target) != final_stamp or
                (self.audit_target is not None and _file_stamp(self.audit_target) != final_audit_stamp)):
            raise _error("发布后成品、审计或目录已发生变化，不能确认任务完成。")
        return digest

    def _remove_empty_stage(self) -> bool:
        """Only rmdir a confirmed empty private directory; never unlink files."""
        try:
            self.assert_identity()
            if os.name == "nt":
                self.stage.rmdir()
            else:
                flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0)
                fd = os.open(self.target.parent, flags)
                try:
                    parent = os.fstat(fd)
                    child = os.stat(self.stage.name, dir_fd=fd, follow_symlinks=False)
                    if ((parent.st_dev, parent.st_ino) != self.parent_identity or
                            (child.st_dev, child.st_ino) != self.stage_identity or
                            not stat.S_ISDIR(child.st_mode)):
                        return False
                    os.rmdir(self.stage.name, dir_fd=fd)
                finally:
                    os.close(fd)
            return True
        except (OSError, RuntimeError):
            return False  # Nonempty, changed, or no longer reachable: retain.

    def __exit__(self, exc_type, exc, traceback):
        removed = self._remove_empty_stage()
        if exc is None or not isinstance(exc, Exception):
            return False
        from media_cleanup import MediaCleanupCancelled
        cancelled = isinstance(exc, MediaCleanupCancelled) and not self.media_committed
        notes = []
        if self.media_committed:
            notes.append(f"媒体 {self.target.name} 已提交，但未能确认完整发布；不会撤销或删除任何最终路径")
        if not removed:
            notes.append(f"保留任务暂存 {self.stage.name}（如原目录已移动，暂存可能随之移动）")
        message = "；".join([*notes, str(exc).rstrip("。； ")]) + "。"
        error = _cancelled(message) if cancelled else _error(message)
        if not removed:
            # Safe relative recovery name for local UI; never persist an
            # absolute private path or source URL in task state.
            error.retained_stage_name = self.stage.name
        raise error from exc
