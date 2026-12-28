"""Shared path-only authority for local history and the media library.

A stored path is an index key, not a trusted checksum or an open descriptor.
Keep the old root-contained name for durable history; never substitute a
symlink target for it. A currently unsafe name is not an actionable path.
"""
from __future__ import annotations

import os
import stat
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO


@dataclass(frozen=True)
class DownloadReadProof:
    # A request-local snapshot of the original checked name and ordinary
    # identity chain. This is never stored in history or treated as a receipt.
    path: Path
    configured_root: Path
    chain: tuple[tuple[Path, tuple[int, int, int], bool], ...]
    file_stamp: tuple[int, ...]

    def __fspath__(self) -> str:
        return str(self.path)

    @property
    def size(self) -> int:
        return self.file_stamp[3]


@dataclass(frozen=True)
class DownloadPath:
    path: Path
    available: bool
    size: int = 0
    read_proof: DownloadReadProof | None = None


class DownloadReadError(OSError):
    pass


def _absolute(value: object, *, configured_root: bool = False) -> Path:
    path = Path(str(value)).expanduser()
    if not configured_root and not path.is_absolute():
        raise ValueError("download record requires an explicit absolute path")
    if ".." in path.parts:
        raise ValueError("relative parent component is not a download path")
    return path.absolute()


def _plain(info: os.stat_result, *, directory: bool) -> bool:
    # Windows junctions and other reparse points are not necessarily symlinks.
    reparse = bool(getattr(info, "st_file_attributes", 0)
                   & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0))
    return not reparse and (stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode))


def _identity(info: os.stat_result) -> tuple[int, int, int]:
    return info.st_dev, info.st_ino, stat.S_IFMT(info.st_mode)


def _read_stamp(info: os.stat_result) -> tuple[int, ...]:
    if not _plain(info, directory=False) or not info.st_ino:
        raise DownloadReadError("media source identity is unavailable")
    # Windows path stat and fstat can expose different ctime semantics.
    # Compare their common creation time where available.
    identity_time = (getattr(info, "st_birthtime_ns", info.st_ctime_ns)
                     if os.name == "nt" else info.st_ctime_ns)
    return (*_identity(info), info.st_size, info.st_mtime_ns, identity_time)


def _root(engine_module) -> tuple[Path, Path | None, tuple[int, int, int] | None]:
    configured = _absolute(engine_module.default_download_dir(), configured_root=True)
    # The configured root may have a platform-canonical ancestor, but the
    # root entry itself cannot be a substituted link or reparse point.
    try:
        info = configured.lstat()
        if not _plain(info, directory=True):
            return configured, None, None
        canonical = configured.resolve(strict=True)
        actual = canonical.lstat()
        if not _plain(actual, directory=True) or _identity(actual) != _identity(info):
            return configured, None, None
        return configured, canonical, _identity(info)
    except (OSError, RuntimeError, ValueError):
        return configured, None, None


def _relative(candidate: Path, *roots: Path | None) -> Path | None:
    for root in roots:
        if root is None:
            continue
        try:
            relative = candidate.relative_to(root)
        except ValueError:
            continue
        if relative.parts:
            return relative
    return None


def stored_download_path(engine_module, value: object) -> Path | None:
    """Retain only an EXISTING history record's original, root-contained name.

    This is for persistence of already saved records, never opening files or
    admitting new records. No descendant alias is resolved during storage.
    """
    if not value:
        return None
    try:
        candidate = _absolute(value)
        configured, canonical, _identity_at_root = _root(engine_module)
        return candidate if _relative(candidate, canonical, configured) is not None else None
    except (OSError, RuntimeError, ValueError):
        return None


def inspect_download_path(engine_module, value: object, *, capture_read_proof: bool = False) -> DownloadPath | None:
    """Validate the exact local name without following descendant aliases.

    A safely missing file is kept in the index, but is not available to open.
    Reparse points, nonordinary entries and uncertain directory identity are
    refused. This is a point-in-time metadata check, not a content receipt.
    """
    if not value:
        return None
    try:
        candidate = _absolute(value)
        configured, root, identity_at_root = _root(engine_module)
        if root is None:
            return None
        relative = _relative(candidate, root, configured)
        if relative is None:
            return None
        target = root / relative
        chain: list[tuple[Path, tuple[int, int, int], bool]] = []
        current = root
        root_info = root.lstat()
        if not _plain(root_info, directory=True):
            return None
        if capture_read_proof and _identity(root_info) != identity_at_root:
            return None
        chain.append((root, _identity(root_info), True))
        result = DownloadPath(target, False)
        file_stamp: tuple[int, ...] | None = None
        for index, part in enumerate(relative.parts):
            current /= part
            directory = index < len(relative.parts) - 1
            try:
                info = current.lstat()
            except FileNotFoundError:
                # Every reachable parent was checked. A missing tail is a
                # legitimate unavailable record, not authority to create it.
                break
            if not _plain(info, directory=directory):
                return None
            chain.append((current, _identity(info), directory))
            if not directory:
                result = DownloadPath(target, True, max(0, int(info.st_size)))
                if capture_read_proof:
                    file_stamp = _read_stamp(info)
        # Detect a parent or final entry exchanged during this check.
        for path, identity, directory in chain:
            now = path.lstat()
            if not _plain(now, directory=directory) or _identity(now) != identity:
                return None
            if capture_read_proof and not directory and _read_stamp(now) != file_stamp:
                return None
        if capture_read_proof and result.available and file_stamp is not None:
            if not all(identity[1] for _, identity, _ in chain):
                return None
            proof = DownloadReadProof(target, configured, tuple(chain), file_stamp)
            return DownloadPath(target, True, result.size, proof)
        return result
    except (OSError, RuntimeError, ValueError):
        return None


def _assert_read_name(proof: DownloadReadProof) -> None:
    if len(proof.chain) < 2 or proof.chain[-1][0] != proof.path:
        raise DownloadReadError("media source identity is unavailable")
    configured = proof.configured_root.lstat()
    if not _plain(configured, directory=True) or _identity(configured) != proof.chain[0][1]:
        raise DownloadReadError("media download root changed")
    for path, expected, directory in proof.chain:
        now = path.lstat()
        if not _plain(now, directory=directory) or _identity(now) != expected:
            raise DownloadReadError("media source changed")
        if not directory and _read_stamp(now) != proof.file_stamp:
            raise DownloadReadError("media source changed")


def open_verified_download(proof: DownloadReadProof) -> BinaryIO:
    """Open exactly the original checked file, not a newly substituted name.

    Hold the opened descriptor for the caller. The name/parent checks and
    descriptor identity comparison all precede response headers.
    """
    directories: list[int] = []
    fd: int | None = None
    try:
        _assert_read_name(proof)
        file_flags = (os.O_RDONLY | getattr(os, "O_BINARY", 0) |
                      getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0))
        # On POSIX, walk from the checked root using pinned non-following
        # directory descriptors, verifying each before opening its child.
        # On platforms without dir_fd, use the same pre/post named identity
        # checks and require the actually opened file's identity to match.
        if (os.name != "nt" and os.open in os.supports_dir_fd and
                getattr(os, "O_DIRECTORY", 0) and getattr(os, "O_NOFOLLOW", 0)):
            dir_flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
            for path, expected, directory in proof.chain[:-1]:
                if not directory:
                    raise DownloadReadError("media source identity is unavailable")
                child = (os.open(path.name, dir_flags, dir_fd=directories[-1])
                         if directories else os.open(path, dir_flags))
                directories.append(child)
                actual = os.fstat(child)
                if not _plain(actual, directory=True) or _identity(actual) != expected:
                    raise DownloadReadError("media parent directory changed")
            fd = os.open(proof.path.name, file_flags, dir_fd=directories[-1])
        else:
            fd = os.open(proof.path, file_flags)
        if _read_stamp(os.fstat(fd)) != proof.file_stamp:
            raise DownloadReadError("media source changed")
        _assert_read_name(proof)
        # Playback performs its own bounded, version-checked reads. Avoid
        # hidden BufferedReader read-ahead beyond the requested block.
        handle = os.fdopen(fd, "rb", buffering=0)
        fd = None
        return handle
    except (OSError, RuntimeError, ValueError) as exc:
        raise DownloadReadError("media source changed or is unavailable") from exc
    finally:
        if fd is not None:
            os.close(fd)
        for directory_fd in reversed(directories):
            os.close(directory_fd)

def verified_download_version(handle: BinaryIO, proof: DownloadReadProof) -> tuple[int, ...]:
    """Check a held descriptor against its request-local, original proof.

    Include the descriptor's actual change time as well as the portable
    path/descriptor stamp. This is metadata version evidence, not a content
    hash or an immutable filesystem snapshot.
    """
    try:
        info = os.fstat(handle.fileno())
        stamp = _read_stamp(info)
        if stamp != proof.file_stamp:
            raise DownloadReadError("media source changed")
        return (*stamp, info.st_ctime_ns)
    except (OSError, RuntimeError, ValueError) as exc:
        raise DownloadReadError("media source changed or is unavailable") from exc
