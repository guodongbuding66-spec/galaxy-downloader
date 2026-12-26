"""Private same-volume image workspaces and atomic no-replace publication.

Only files created or verified in this workspace are ever cleaned. A changed
root, changed entry, or external link is retained rather than followed or
deleted. Final user paths are never unlinked, opened for writing, or replaced.
"""
from __future__ import annotations

import os
from pathlib import Path
import stat
import unicodedata
from contextlib import contextmanager
from typing import Callable

from aria2_output_guard import safe_output_basename
from native_media_output import (
    MediaOutputError, _dir_identity, _file_stamp, _ordinary_stamp,
    _private_directory, _publish_no_replace, _read_checked, _same_published_entry,
)


def available_image_path(directory: Path, stem: str, extension: str) -> Path:
    """Skip existing final names, aliases, and all legacy .part entries."""
    names = {unicodedata.normalize("NFC", name).casefold() for name in os.listdir(directory)}
    for index in range(1, 10000):
        suffix = "" if index == 1 else f"-{index}"
        name = safe_output_basename(f"{stem}{suffix}.{extension}")
        folded = unicodedata.normalize("NFC", name).casefold()
        if folded not in names and folded + ".part" not in names:
            return directory / name
    raise MediaOutputError("无法分配新的图片文件名。")


class ImageWorkspace:
    """One exclusively created directory with tracked ordinary-file entries."""

    def __init__(self, parent: Path, expected: tuple[int, int] | None = None):
        self.parent = Path(parent).absolute()
        self.parent_identity = _dir_identity(self.parent)
        if expected is not None and expected != self.parent_identity:
            raise MediaOutputError("图片目标目录已经移动或更换。")
        self.directory = _private_directory(self.parent, self.parent_identity, ".galaxy-image-")
        self.identity = _dir_identity(self.directory)
        self.owned: dict[str, tuple[int, int]] = {}
        self.verified: dict[str, tuple[str, tuple[int, ...]]] = {}
        self.retain = False

    def check(self):
        if (_dir_identity(self.parent) != self.parent_identity or
                _dir_identity(self.directory) != self.identity):
            raise MediaOutputError("图片目标或暂存目录已经移动或更换；不会向替代目录发布。")

    def _name(self, path: Path) -> str:
        if path.parent != self.directory:
            raise MediaOutputError("图片工作文件不属于本次独占暂存。")
        return safe_output_basename(path.name)

    @contextmanager
    def _directory_fd(self):
        self.check()
        if os.name == "nt":
            yield None
            return
        flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0)
        descriptor = os.open(self.directory, flags)
        try:
            opened = os.fstat(descriptor)
            if (opened.st_dev, opened.st_ino) != self.identity:
                raise MediaOutputError("图片暂存目录在打开时发生更换。")
            yield descriptor
        finally:
            os.close(descriptor)

    def create(self, name: str):
        path = self.directory / safe_output_basename(name)
        flags = (os.O_WRONLY | os.O_CREAT | os.O_EXCL |
                 getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0))
        with self._directory_fd() as directory:
            descriptor = (os.open(path, flags, 0o600) if directory is None
                          else os.open(name, flags, 0o600, dir_fd=directory))
            try:
                stamp = _ordinary_stamp(os.fstat(descriptor))
                self.owned[name] = stamp[:2]
                self.check()
                return os.fdopen(descriptor, "wb")
            except BaseException:
                os.close(descriptor)
                raise

    def adopt(self, path: Path, stamp: tuple[int, ...] | None = None, expected_sha: str | None = None):
        """Register a just-published/verified artifact inside this private root."""
        self.check()
        name = self._name(path)
        actual = _file_stamp(path)
        if stamp is not None and not _same_published_entry(actual, stamp):
            raise MediaOutputError("已确认图片文件在登记时发生更换。")
        self.owned[name] = actual[:2]
        if expected_sha is not None:
            self.verified[name] = (expected_sha, actual)
        return actual

    def stamp(self, path: Path) -> tuple[int, ...]:
        self.check()
        name = self._name(path)
        actual = _file_stamp(path)
        if self.owned.get(name) != actual[:2]:
            raise MediaOutputError("图片暂存文件身份已更换。")
        receipt = self.verified.get(name)
        if receipt is not None and receipt[1] != actual:
            raise MediaOutputError("已验证图片工作文件发生变化。")
        return actual

    def mark_verified(self, path: Path, cancelled: Callable[[], bool], *, validated_stamp=None):
        before = self.stamp(path)
        if validated_stamp is not None and before != validated_stamp:
            raise MediaOutputError("图片文件在完整验证后发生变化。")
        digest, stamp, _ = _read_checked(path, cancelled)
        if before != stamp:
            raise MediaOutputError("图片文件在核验期间发生变化。")
        self.verified[path.name] = (digest, stamp)
        return digest, stamp

    def receipt(self, path: Path) -> tuple[str, tuple[int, ...]]:
        self.stamp(path)
        receipt = self.verified.get(path.name)
        if receipt is None:
            raise MediaOutputError("图片工作文件没有完整字节核验记录。")
        return receipt

    @contextmanager
    def read(self, path: Path):
        before = self.stamp(path)
        flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
        name = self._name(path)
        with self._directory_fd() as directory:
            descriptor = (os.open(path, flags) if directory is None
                          else os.open(name, flags, dir_fd=directory))
            with os.fdopen(descriptor, "rb") as handle:
                opened = os.fstat(handle.fileno())
                if _ordinary_stamp(opened) != before:
                    raise MediaOutputError("图片暂存文件在打开时发生变化。")
                yield handle
                closed = os.fstat(handle.fileno())
                if (_ordinary_stamp(closed) != before or closed.st_ctime_ns != opened.st_ctime_ns
                        or self.stamp(path) != before):
                    raise MediaOutputError("图片暂存文件在核验期间发生变化。")

    def publish(self, path: Path, destination: Path, cancelled: Callable[[], bool], *,
                expected_sha: str | None = None,
                validated_stamp: tuple[int, ...] | None = None) -> tuple[int, ...]:
        if destination.parent != self.parent:
            raise MediaOutputError("图片成品路径不是本次下载目录。")
        safe_output_basename(destination.name)
        if expected_sha is None:
            expected_sha, validated_stamp = self.receipt(path)
        before = self.stamp(path)
        if validated_stamp is not None and before != validated_stamp:
            raise MediaOutputError("图片暂存内容在完成校验后发生变化。")
        digest, stamp, _ = _read_checked(path, cancelled)
        if stamp != before or (expected_sha is not None and digest != expected_sha):
            raise MediaOutputError("图片暂存完整字节校验失败。")
        # After this point a verified loser is recoverable; never roll back
        # or remove a final path if another process wins the publication.
        self.retain = True
        _publish_no_replace(path, destination, self.directory, self.parent,
                            self.identity, self.parent_identity, cancelled, stamp)
        final = _file_stamp(destination)
        if not _same_published_entry(final, stamp):
            raise MediaOutputError("最终图片身份无法确认。")
        self.retain = False
        self.owned.pop(path.name, None)
        self.verified.pop(path.name, None)
        return final

    def remove(self, path: Path) -> bool:
        """Remove a confirmed private entry only; never recurse into a folder."""
        name = self._name(path)
        expected = self.owned.get(name)
        if expected is None:
            return False
        try:
            with self._directory_fd() as directory:
                info = (path.lstat() if directory is None
                        else os.stat(name, dir_fd=directory, follow_symlinks=False))
                actual = _ordinary_stamp(info)
                receipt = self.verified.get(name)
                if actual[:2] != expected or (receipt is not None and receipt[1] != actual):
                    return False
                if directory is None:
                    path.unlink()
                else:
                    os.unlink(name, dir_fd=directory)
                self.owned.pop(name, None)
                self.verified.pop(name, None)
                return True
        except FileNotFoundError:
            # A folder replacement must not be treated as a successful
            # cleanup. A missing confirmed member is otherwise harmless.
            try:
                self.check()
            except (OSError, MediaOutputError):
                return False
            self.owned.pop(name, None)
            self.verified.pop(name, None)
            return True
        except (OSError, MediaOutputError):
            return False

    def cleanup(self) -> bool:
        if self.retain:
            return False
        for name in tuple(self.owned):
            self.remove(self.directory / name)
        try:
            self.check()
            if os.name == "nt":
                self.directory.rmdir()
            else:
                flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0)
                descriptor = os.open(self.parent, flags)
                try:
                    parent = os.fstat(descriptor)
                    child = os.stat(self.directory.name, dir_fd=descriptor, follow_symlinks=False)
                    if ((parent.st_dev, parent.st_ino) != self.parent_identity or
                            (child.st_dev, child.st_ino) != self.identity or not stat.S_ISDIR(child.st_mode)):
                        return False
                    os.rmdir(self.directory.name, dir_fd=descriptor)
                finally:
                    os.close(descriptor)
            return True
        except (OSError, MediaOutputError):
            return False

    def recovery_note(self) -> str:
        return f"；保留独立暂存 {self.directory.name}（原目录若已移动，暂存可能随之移动）"
