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


@dataclass(frozen=True)
class DownloadPath:
    path: Path
    available: bool
    size: int = 0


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


def _root(engine_module) -> tuple[Path, Path | None]:
    configured = _absolute(engine_module.default_download_dir(), configured_root=True)
    # The configured root may have a platform-canonical ancestor, but the
    # root entry itself cannot be a substituted link or reparse point.
    try:
        info = configured.lstat()
        if not _plain(info, directory=True):
            return configured, None
        canonical = configured.resolve(strict=True)
        actual = canonical.lstat()
        if not _plain(actual, directory=True) or _identity(actual) != _identity(info):
            return configured, None
        return configured, canonical
    except (OSError, RuntimeError, ValueError):
        return configured, None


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
        configured, canonical = _root(engine_module)
        return candidate if _relative(candidate, canonical, configured) is not None else None
    except (OSError, RuntimeError, ValueError):
        return None


def inspect_download_path(engine_module, value: object) -> DownloadPath | None:
    """Validate the exact local name without following descendant aliases.

    A safely missing file is kept in the index, but is not available to open.
    Reparse points, nonordinary entries and uncertain directory identity are
    refused. This is a point-in-time metadata check, not a content receipt.
    """
    if not value:
        return None
    try:
        candidate = _absolute(value)
        configured, root = _root(engine_module)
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
        chain.append((root, _identity(root_info), True))
        result = DownloadPath(target, False)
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
        # Detect a parent or final entry exchanged during this check.
        for path, identity, directory in chain:
            now = path.lstat()
            if not _plain(now, directory=directory) or _identity(now) != identity:
                return None
        return result
    except (OSError, RuntimeError, ValueError):
        return None
