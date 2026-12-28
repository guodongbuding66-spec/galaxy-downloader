"""Private media attempts, verified local reuse, and no-replace publication.

No extractor or postprocessor may operate on an existing final media name.
The only source of a completion receipt is an actual post-move output from
this job's owned attempt, or a previous safe publication whose bytes were
reverified. The latter is local reuse, not verification of an upstream version.
"""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass, field
import hashlib
import hmac
import json
import os
import secrets
from pathlib import Path, PurePosixPath
import shutil
import stat
import tempfile
import threading
from typing import Any, Callable
import unicodedata
from urllib.parse import urlsplit, parse_qsl
from urllib.request import getproxies

from aria2_output_guard import safe_output_basename, Aria2TransferError

_RECEIPT_FILE = "native-media-receipts-v1.json"
_RECEIPT_KEY = "native-media-receipts-v1.key"
_MAX_RECORDS = 1000
_MAX_STORE_BYTES = 2 * 1024 * 1024
_MAX_ARCHIVE_BYTES = 16 * 1024 * 1024
_MAX_STAGE_FILES = 10000
_MAX_PRESEED_FILES = 128
_MAX_PRESEED_BYTES = 8 * 1024 ** 3
_BLOCK = 1024 * 1024
_CONTEXT = threading.local()
_STORE_LOCK = threading.RLock()
_ARCHIVE_LOCK = threading.RLock()


class MediaOutputError(RuntimeError):
    pass


def _proxy_has_credentials(value: object) -> bool:
    text = str(value or "").strip()
    if not text:
        return False
    try:
        parsed = urlsplit(text if "://" in text else "//" + text)
        return parsed.username is not None or parsed.password is not None
    except ValueError:
        return True


def _public_reuse_scope(payload: dict[str, Any]) -> bool:
    """Only use previous local receipts for a clearly public request.

    Never infer unchanged authorization from a cookie filename, browser
    selection, signed query, header, account, or authenticated proxy.
    """
    source = str(payload.get("sourceUrl") or payload.get("source_url") or "")
    try:
        parsed = urlsplit(source)
        if parsed.username is not None or parsed.password is not None or parsed.fragment:
            return False
        # Known public selection parameters only; unknown/opaque query names
        # can be access grants. A user can still download, just not reuse.
        allowed = {"v", "id", "list", "t", "start", "end", "quality", "format", "episode", "p", "part"}
        if any(key.casefold() not in allowed or len(value) > 128
               for key, value in parse_qsl(parsed.query, keep_blank_values=True)):
            return False
        if any(_proxy_has_credentials(value) for value in getproxies().values()):
            return False
    except (ValueError, OSError):
        return False
    if str(payload.get("browser") or "none") != "none":
        return False
    if payload.get("skipPreviouslyDownloaded") or payload.get("skip_previously_downloaded"):
        return False
    sensitive = ("cookie", "auth", "header", "credential", "password", "username",
                 "account", "token", "signature", "netrc", "clientcert", "apikey")
    for name, value in payload.items():
        normalized = str(name).casefold().replace("_", "").replace("-", "")
        if value and any(marker in normalized for marker in sensitive):
            return False
        if value and "proxy" in normalized and _proxy_has_credentials(value):
            return False
    return True


def _credentialed_options(options: dict[str, Any]) -> bool:
    sensitive = {"cookiefile", "cookiesfrombrowser", "http_headers", "username", "password",
                 "videopassword", "usenetrc", "netrc_location", "netrc_cmd", "client_certificate",
                 "client_certificate_key", "client_certificate_password"}
    return any(options.get(key) for key in sensitive) or _proxy_has_credentials(options.get("proxy"))


def _credentialed_command(command: list[str]) -> bool:
    flags = {"--cookies", "--cookies-from-browser", "--add-header", "--add-headers", "--username", "--password", "-u", "-p",
             "--video-password", "--netrc", "-n", "--netrc-location", "--netrc-cmd", "--client-certificate",
             "--client-certificate-key", "--client-certificate-password"}
    boundary = command.index("--") if "--" in command else len(command)
    for index, arg in enumerate(command[:boundary]):
        name, sep, value = arg.partition("=")
        if name in flags:
            return True
        if name == "--proxy":
            if not sep and index + 1 < boundary:
                value = command[index + 1]
            if _proxy_has_credentials(value):
                return True
    return False


def _reparse(info: os.stat_result) -> bool:
    return bool(getattr(info, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400))


def _dir_identity(path: Path) -> tuple[int, int]:
    info = path.lstat()
    if not stat.S_ISDIR(info.st_mode) or _reparse(info) or not info.st_ino:
        raise MediaOutputError("目录身份无法确认（符号链接或重解析点不允许）。")
    return info.st_dev, info.st_ino


def _stamp(info: os.stat_result, *, windows: bool = os.name == "nt") -> tuple[int, ...]:
    # CPython 3.12+ Windows path stat exposes creation time via the
    # deprecated st_ctime, while fstat may expose FileBasicInfo.ChangeTime.
    # Compare the same creation timestamp between those two views. The
    # open-descriptor change timestamp is checked separately during reads.
    # POSIX continues to compare its original metadata change timestamp.
    identity_time = getattr(info, "st_birthtime_ns", info.st_ctime_ns) if windows else info.st_ctime_ns
    return info.st_dev, info.st_ino, info.st_mode, info.st_size, info.st_mtime_ns, identity_time, info.st_nlink


def _ordinary_stamp(info: os.stat_result) -> tuple[int, ...]:
    if not stat.S_ISREG(info.st_mode) or _reparse(info) or not info.st_ino or info.st_nlink != 1:
        raise MediaOutputError("文件不是独立普通文件；不会使用链接或重解析点。")
    return _stamp(info)


def _file_stamp(path: Path) -> tuple[int, ...]:
    return _ordinary_stamp(path.lstat())


def _stamp_differences(before: tuple[int, ...], after: tuple[int, ...]) -> str:
    names = ("device", "file-id", "mode", "size", "mtime", "identity-time", "links")
    return ",".join(name for name, a, b in zip(names, before, after) if a != b)


def _same_published_entry(a: tuple[int, ...], b: tuple[int, ...]) -> bool:
    # A POSIX hard link changes ctime/link count. Identity, size and mtime
    # must remain exact; mode is compared independently by _file_stamp.
    return (a[0], a[1], a[3], a[4]) == (b[0], b[1], b[3], b[4])


def _components(value: Path | PurePosixPath) -> tuple[str, ...]:
    if value.is_absolute() or value.anchor or not value.parts:
        raise MediaOutputError("输出路径必须是下载目录内的相对路径。")
    try:
        return tuple(safe_output_basename(part) for part in value.parts)
    except Aria2TransferError as exc:
        raise MediaOutputError("输出路径含不安全组件。") from exc


def _relative_record(value: object) -> Path:
    if not isinstance(value, str) or not value or len(value) > 1600 or "\\" in value:
        raise MediaOutputError("成品核验记录路径无效。")
    pure = PurePosixPath(value)
    parts = _components(pure)
    if pure.as_posix() != value or parts[0].casefold().startswith(".galaxy-"):
        raise MediaOutputError("成品核验记录路径无效。")
    return Path(*parts)


def _relative_stage_record(value: object) -> Path:
    if not isinstance(value, str) or len(value) > 1800 or "\\" in value:
        raise MediaOutputError("暂存核验记录路径无效。")
    pure = PurePosixPath(value)
    parts = _components(pure)
    if pure.as_posix() != value or len(parts) < 5 or parts[0] != "items":
        raise MediaOutputError("暂存核验记录路径无效。")
    _relative_record(PurePosixPath(*parts[4:]).as_posix())
    return Path(*parts)


def _check_cancel(cancelled: Callable[[], bool]) -> None:
    if cancelled():
        raise MediaOutputError("任务已取消；不会发布或覆盖文件。")


def _read_checked(path: Path, cancelled: Callable[[], bool],
                  *, target: Path | None = None, max_bytes: int | None = None) -> tuple[str, tuple[int, ...], bytes | None]:
    """Hash an ordinary unlinked file, optionally copy into a new private entry.

    The identity and contents observed by the actual open descriptor must still
    match the named path. A saved receipt alone or restored timestamps never
    authorize reuse.
    """
    before = _file_stamp(path)
    if max_bytes is not None and before[3] > max_bytes:
        raise MediaOutputError("本地核验记录超出安全读取上限。")
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
    digest = hashlib.sha256()
    data = bytearray() if max_bytes is not None else None
    output = None
    try:
        with os.fdopen(os.open(path, flags), "rb") as source:
            opened = os.fstat(source.fileno())
            opened_stamp = _ordinary_stamp(opened)
            if opened_stamp != before:
                raise MediaOutputError("文件在打开时发生变化：" + _stamp_differences(before, opened_stamp))
            # In particular, Windows fstat's actual ChangeTime must remain
            # stable even when path stat represents creation in st_ctime.
            opened_change = opened.st_ctime_ns
            if target is not None:
                output = target.open("xb")
            total = 0
            while True:
                _check_cancel(cancelled)
                block = source.read(_BLOCK)
                if not block:
                    break
                total += len(block)
                if max_bytes is not None and total > max_bytes:
                    raise MediaOutputError("本地核验记录超出安全读取上限。")
                digest.update(block)
                if output is not None:
                    output.write(block)
                if data is not None:
                    data.extend(block)
            closed_snapshot = os.fstat(source.fileno())
            if (_ordinary_stamp(closed_snapshot) != before or closed_snapshot.st_ctime_ns != opened_change
                    or _file_stamp(path) != before):
                raise MediaOutputError("文件在核验期间发生变化。")
            if total != before[3]:
                raise MediaOutputError("文件在核验期间长度变化。")
            if output is not None:
                output.flush()
    finally:
        if output is not None:
            output.close()
    return digest.hexdigest(), before, bytes(data) if data is not None else None


def _entry_exists(path: Path) -> bool:
    try:
        path.lstat()
        return True
    except FileNotFoundError:
        return False


def _identity_chain(root: Path, parent: Path, *, create: bool = False,
                    expected: tuple[int, int] | None = None) -> tuple[tuple[Path, tuple[int, int]], ...]:
    identity = _dir_identity(root)
    if expected is not None and identity != expected:
        raise MediaOutputError("目标或暂存目录已移动/更换。不会向替代目录发布。")
    chain = [(root, identity)]
    for part in parent.relative_to(root).parts:
        safe_output_basename(part)
        directory = chain[-1][0] / part
        if create:
            _assert_chain(tuple(chain))
            if os.name != "nt":
                flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0)
                fd = os.open(chain[-1][0], flags)
                try:
                    info = os.fstat(fd)
                    if (info.st_dev, info.st_ino) != chain[-1][1]:
                        raise MediaOutputError("父目录在创建子目录前发生变化。")
                    try:
                        os.mkdir(part, dir_fd=fd)
                    except FileExistsError:
                        pass
                finally:
                    os.close(fd)
            else:
                try:
                    directory.mkdir()
                except FileExistsError:
                    pass
            _assert_chain(tuple(chain))
        chain.append((directory, _dir_identity(directory)))
    return tuple(chain)


def _assert_chain(chain: tuple[tuple[Path, tuple[int, int]], ...]) -> None:
    if any(_dir_identity(path) != identity for path, identity in chain):
        raise MediaOutputError("目标或暂存目录已移动/更换。不会向替代目录发布。")


def recovery_has_content(root: Path, identity: tuple[int, int]) -> bool:
    """Metadata only, within a verified private stage; uncertainty is content.

    This never confirms final outputs. It distinguishes nested empty folders
    from actual retained files only when the user asks to open a directory.
    """
    directories = [root]
    seen = 0
    try:
        while directories:
            directory = directories.pop()
            chain = _identity_chain(root, directory, expected=identity)
            fd = None
            try:
                if os.name != "nt":
                    flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0)
                    fd = os.open(directory, flags)
                    info = os.fstat(fd)
                    if (info.st_dev, info.st_ino) != chain[-1][1]:
                        return True
                with os.scandir(fd if fd is not None else directory) as entries:
                    for entry in entries:
                        seen += 1
                        if seen > _MAX_STAGE_FILES:
                            return True
                        info = entry.stat(follow_symlinks=False)
                        if not stat.S_ISDIR(info.st_mode) or _reparse(info):
                            return True
                        directories.append(directory / entry.name)
                _assert_chain(chain)
            finally:
                if fd is not None:
                    os.close(fd)
        return False
    except (OSError, RuntimeError, ValueError):
        return True


def _current_directory(chain: tuple[tuple[Path, tuple[int, int]], ...]) -> Path | None:
    """Recheck an already recorded directory, never a resolved replacement."""
    try:
        _assert_chain(chain)
        path = chain[-1][0]
        if path.resolve(strict=True) != path:
            return None
        _assert_chain(chain)
        return path
    except (OSError, RuntimeError, ValueError):
        return None


@dataclass(frozen=True)
class PublishedFolderReceipt:
    path: Path
    directories: tuple[tuple[Path, tuple[int, int]], ...]
    stamp: tuple[int, ...]

    def current_folder(self) -> Path | None:
        if _current_directory(self.directories) is None:
            return None
        try:
            if _file_stamp(self.path) != self.stamp:
                return None
            return _current_directory(self.directories)
        except (OSError, RuntimeError, ValueError):
            return None


@dataclass(frozen=True)
class CancelledFolderNavigation:
    """In-memory navigation evidence, independent of stage or job lifetime."""

    root: tuple[tuple[Path, tuple[int, int]], ...]
    stage: tuple[tuple[Path, tuple[int, int]], ...]
    final: PublishedFolderReceipt | None = None

    def current_folder(self, recovery: Path | None) -> Path | None:
        final = self.final.current_folder() if self.final is not None else None
        owns_recovery = recovery == self.stage[-1][0]
        if owns_recovery and _current_directory(self.stage) is not None:
            # Keep actual partial contents accessible. Empty private
            # directories should not obscure a still-verified final folder.
            if final is None or recovery_has_content(recovery, self.stage[-1][1]):
                stage = _current_directory(self.stage)
                if stage is not None:
                    return stage
        # Stage inspection may take time or the directory may be replaced;
        # a new metadata check of the final remains independent of it.
        if self.final is not None:
            final = self.final.current_folder()
            if final is not None:
                return final
        if owns_recovery:
            stage = _current_directory(self.stage)
            if stage is not None:
                return stage
        return _current_directory(self.root)


def _private_directory(parent: Path, expected: tuple[int, int], prefix: str) -> Path:
    if _dir_identity(parent) != expected:
        raise MediaOutputError("暂存父目录已更换。")
    if os.name == "nt":
        directory = Path(tempfile.mkdtemp(prefix=prefix, dir=parent))
        if _dir_identity(parent) != expected:
            raise MediaOutputError("暂存父目录在创建期间已更换。")
        _dir_identity(directory)
        return directory
    flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(parent, flags)
    try:
        info = os.fstat(fd)
        if (info.st_dev, info.st_ino) != expected:
            raise MediaOutputError("暂存父目录在打开时已更换。")
        for _ in range(16):
            name = prefix + secrets.token_hex(12)
            try:
                os.mkdir(name, mode=0o700, dir_fd=fd)
            except FileExistsError:
                continue
            actual = os.stat(name, dir_fd=fd, follow_symlinks=False)
            directory = parent / name
            if _dir_identity(parent) != expected or _dir_identity(directory) != (actual.st_dev, actual.st_ino):
                raise MediaOutputError("暂存目录在创建期间已更换。")
            return directory
        raise MediaOutputError("无法创建独占暂存目录。")
    finally:
        os.close(fd)


def _publish_no_replace(source: Path, target: Path, source_root: Path,
                        target_root: Path, source_identity: tuple[int, int],
                        target_identity: tuple[int, int],
                        cancelled: Callable[[], bool],
                        stamp: tuple[int, ...] | None = None) -> None:
    """Publish one same-volume ordinary file without replacing an entry."""
    source_chain = _identity_chain(source_root, source.parent, expected=source_identity)
    target_chain = _identity_chain(target_root, target.parent, create=True, expected=target_identity)
    if source_chain[0][1] != source_identity or target_chain[0][1] != target_identity:
        raise MediaOutputError("目标或暂存目录已移动/更换。不会向替代目录发布。")
    _check_cancel(cancelled)
    before = stamp if stamp is not None else _file_stamp(source)
    if _file_stamp(source) != before or before[3] <= 0:
        raise MediaOutputError("暂存成品在发布前发生变化或为空。")
    _assert_chain(source_chain)
    _assert_chain(target_chain)
    if _entry_exists(target):
        raise MediaOutputError("目标同名文件已存在，不会覆盖；保留暂存成品。")
    # Portable case/Unicode conflicts are checked even on case-sensitive
    # systems. Exact-name no-replace is still atomic across other processes.
    folded = unicodedata.normalize("NFC", target.name).casefold()
    if any(unicodedata.normalize("NFC", name).casefold() == folded for name in os.listdir(target.parent)):
        raise MediaOutputError("目标存在大小写或Unicode等价的名称，不会覆盖；保留暂存成品。")
    _check_cancel(cancelled)
    if os.name == "nt":
        # Windows rename is no-replace. Never fall back to replace/copy.
        os.rename(source, target)
    else:
        # Directory descriptors pin the original directories even if a path
        # is concurrently moved. No hard link to an existing destination.
        flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0)
        src_fd = os.open(source.parent, flags)
        try:
            dst_fd = os.open(target.parent, flags)
            try:
                src_info, dst_info = os.fstat(src_fd), os.fstat(dst_fd)
                if (src_info.st_dev, src_info.st_ino) != source_chain[-1][1] or (dst_info.st_dev, dst_info.st_ino) != target_chain[-1][1]:
                    raise MediaOutputError("目录在发布时发生更换。")
                if _stamp(os.stat(source.name, dir_fd=src_fd, follow_symlinks=False)) != before:
                    raise MediaOutputError("暂存文件在发布时发生更换。")
                os.link(source.name, target.name, src_dir_fd=src_fd, dst_dir_fd=dst_fd, follow_symlinks=False)
                linked = os.stat(target.name, dir_fd=dst_fd, follow_symlinks=False)
                if not stat.S_ISREG(linked.st_mode) or _reparse(linked) or not _same_published_entry(_stamp(linked), before):
                    raise MediaOutputError("发布后的文件身份无法确认。")
                # Removing the session's own confirmed link restores the
                # destination to nlink=1 without touching user entries.
                if _same_published_entry(_stamp(os.stat(source.name, dir_fd=src_fd, follow_symlinks=False)), before):
                    os.unlink(source.name, dir_fd=src_fd)
            finally:
                os.close(dst_fd)
        finally:
            os.close(src_fd)
    _assert_chain(target_chain)
    if not _same_published_entry(_file_stamp(target), before):
        raise MediaOutputError("发布后的最终路径身份无法确认。")


def publish_sidecar_no_replace(source: Path, target: Path, *, source_identity: tuple[int, int],
                               target_identity: tuple[int, int], cancelled: Callable[[], bool] = lambda: False) -> None:
    """For the existing separate, same-volume NFO workspace."""
    _publish_no_replace(source, target, source.parent, target.parent,
                        source_identity, target_identity, cancelled)


def current_session() -> MediaOutputSession | None:
    return getattr(_CONTEXT, "session", None)


@contextmanager
def use_session(session: MediaOutputSession):
    previous = current_session()
    _CONTEXT.session = session
    try:
        yield session
    finally:
        _CONTEXT.session = previous


def auxiliary_output_template(original: str) -> str:
    session = current_session()
    return session.auxiliary_template(original) if session is not None else original


def trusted_nfo_template(original: str) -> bool:
    # The independent NFO policy registers its own exclusive info-JSON
    # workspace. Never accept arbitrary typed output paths as an exception.
    from nfo_integration_policy import current_owned_info_template
    return current_owned_info_template() == original


@dataclass
class LocalReceipt:
    key: str
    stage_relative: Path
    target_relative: Path
    sha: str
    root_identity: tuple[int, int]

    def as_dict(self) -> dict[str, Any]:
        return {"key": self.key, "stage": self.stage_relative.as_posix(),
                "target": self.target_relative.as_posix(), "sha256": self.sha,
                "root": list(self.root_identity)}


class ReceiptStore:
    def __init__(self, state_dir: Path):
        self.directory = state_dir
        self.path = state_dir / _RECEIPT_FILE
        self.key_path = state_dir / _RECEIPT_KEY

    def _key(self, *, create: bool = False) -> bytes | None:
        identity = _dir_identity(self.directory)
        if not _entry_exists(self.key_path):
            if not create:
                return None
            flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
            try:
                with os.fdopen(os.open(self.key_path, flags, 0o600), "wb") as handle:
                    handle.write(secrets.token_bytes(32))
                    handle.flush()
            except FileExistsError:
                pass
        _, _, key = _read_checked(self.key_path, lambda: False, max_bytes=32)
        if _dir_identity(self.directory) != identity or key is None or len(key) != 32:
            raise MediaOutputError("核验记录密钥不可确认，拒绝旧成品自动复用。")
        return key

    @staticmethod
    def _proof(key: bytes, value: dict[str, Any]) -> str:
        body = json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()
        return hmac.new(key, b"Galaxy-native-media-receipt-v1\0" + body, hashlib.sha256).hexdigest()

    def _parse(self, key: bytes) -> list[LocalReceipt]:
        _, _, raw = _read_checked(self.path, lambda: False, max_bytes=_MAX_STORE_BYTES)
        data = json.loads(raw or b"")
        if not isinstance(data, dict) or data.get("version") != 1 or not isinstance(data.get("records"), list):
            raise MediaOutputError("已有核验记录格式不明，保留原文件。")
        records: list[LocalReceipt] = []
        for value in data["records"][:_MAX_RECORDS]:
            if not isinstance(value, dict):
                raise MediaOutputError("已有核验记录内容不明，保留原文件。")
            body = {name: value.get(name) for name in ("key", "stage", "target", "sha256", "root")}
            proof = value.get("proof")
            if (not isinstance(proof, str) or len(proof) != 64
                    or any(c not in "0123456789abcdef" for c in proof)
                    or not hmac.compare_digest(proof, self._proof(key, body))):
                raise MediaOutputError("旧核验记录无法验证，拒绝自动复用并保留原文件。")
            fingerprint, digest, root = body["key"], body["sha256"], body["root"]
            if not all(isinstance(x, str) and len(x) == 64 and all(c in "0123456789abcdef" for c in x) for x in (fingerprint, digest)):
                raise MediaOutputError("核验记录标识无效。")
            if not isinstance(root, list) or len(root) != 2 or any(type(v) is not int or v < 0 for v in root) or not root[1]:
                raise MediaOutputError("核验记录目录身份无效。")
            stage = _relative_stage_record(body["stage"])
            target = _relative_record(body["target"])
            if tuple(stage.parts[4:]) != target.parts:
                raise MediaOutputError("核验记录路径不一致。")
            records.append(LocalReceipt(fingerprint, stage, target, digest, (root[0], root[1])))
        return records

    def load(self) -> list[LocalReceipt]:
        try:
            key = self._key()
            return self._parse(key) if key is not None else []
        except (OSError, ValueError, RuntimeError):
            return []

    def save(self, new: list[LocalReceipt]) -> None:
        if not new:
            return
        # A local app-only secret authenticates receipts against accidental/
        # unrelated state files. It is not a defense against an attacker with
        # full access to this user's private files. Lost updates between
        # processes only lose reuse receipts, never authorize overwrite.
        with _STORE_LOCK:
            identity = _dir_identity(self.directory)
            key = self._key(create=True)
            if key is None:
                raise MediaOutputError("核验记录密钥不可用。")
            existing = self._parse(key) if _entry_exists(self.path) else []
            prior = {(entry.key, entry.stage_relative): entry for entry in reversed(existing)}
            for entry in new:
                prior[(entry.key, entry.stage_relative)] = entry
            records = list(reversed(prior.values()))[:_MAX_RECORDS]
            values = []
            for record in records:
                value = record.as_dict()
                values.append({**value, "proof": self._proof(key, value)})
            fd, name = tempfile.mkstemp(prefix=".native-media-receipts-", dir=self.directory)
            temp = Path(name)
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as handle:
                    json.dump({"version": 1, "records": values}, handle,
                              ensure_ascii=False, separators=(",", ":"))
                if temp.stat().st_size > _MAX_STORE_BYTES or _dir_identity(self.directory) != identity:
                    raise MediaOutputError("核验记录无法安全保存。")
                if _entry_exists(self.path):
                    _file_stamp(self.path)
                os.replace(temp, self.path)
            finally:
                try:
                    if _dir_identity(self.directory) == identity and _entry_exists(temp):
                        _file_stamp(temp)
                        temp.unlink()
                except (OSError, MediaOutputError):
                    pass


@dataclass
class Attempt:
    directory: Path
    identity: tuple[int, int]
    key: str
    relative_template: Path
    preseeded: dict[Path, LocalReceipt] = field(default_factory=dict)
    archive_original: Path | None = None
    archive_snapshot: set[str] = field(default_factory=set)
    archive_identity: tuple[int, int] | None = None
    archive_parent_identity: tuple[int, int] | None = None
    archive_private: Path | None = None


class MediaOutputSession:
    def __init__(self, root: Path, state_dir: Path, job_payload: dict[str, Any],
                 version: str, cancelled: Callable[[], bool]):
        root = root.absolute()
        _dir_identity(root)
        self.root = root.resolve(strict=True)
        self.identity = _dir_identity(self.root)
        self.store = ReceiptStore(state_dir)
        # Exact source and request settings are hashed, not persisted. The
        # same media item can be reused across a selection of the same list.
        ignored = {"collectionMode", "collectionItems", "selectedItems", "collection_mode", "collection_items", "playlist",
                   "batchId", "batchIndex", "batchSize", "batch_id", "batch_index", "batch_size",
                   "displayTitle", "display_title", "jobId", "job_id", "priority"}
        payload = {key: value for key, value in job_payload.items() if key not in ignored}
        self.fingerprint = hashlib.sha256(json.dumps(
            {"version": version, "job": payload}, sort_keys=True, ensure_ascii=False,
            separators=(",", ":"), default=str).encode()).hexdigest()
        self.can_reuse = _public_reuse_scope(job_payload)
        self.collection_mode = str(job_payload.get("collection_mode") or job_payload.get("collectionMode") or "single")
        self.selected_items = set(job_payload.get("collection_items") or job_payload.get("collectionItems") or ())
        self.allow_chapters = bool(job_payload.get("splitChapters") or job_payload.get("split_chapters"))
        self.static_profile_directory = bool(job_payload.get("profile_directory"))
        self.cancelled = cancelled
        # A sibling on the same volume remains addressable if the download
        # directory itself is renamed/replaced while network I/O is active.
        # Do not fall back to a stage inside the replaceable destination.
        self.stage_parent = self.root.parent
        self.stage_parent_identity = _dir_identity(self.stage_parent)
        if self.stage_parent_identity[0] != self.identity[0]:
            raise MediaOutputError("下载根的父目录不在同一磁盘；无法创建安全同卷暂存。")
        self.stage = _private_directory(self.stage_parent, self.stage_parent_identity, ".galaxy-media-")
        self.stage_identity = _dir_identity(self.stage)
        self.attempts: list[Attempt] = []
        self.current: Attempt | None = None
        self.conflicts: list[str] = []
        self.warnings: list[str] = []
        self.reused_count = 0
        self._new_records: list[LocalReceipt] = []
        self._published_stamps: dict[Path, tuple[int, ...]] = {}
        # Explicit primary publication events survive cancellation unwinding
        # without inferring receipts from the final or recovery directory.
        self._published_primary: list[dict[str, Any]] = []
        self._attempted_sources: set[Path] = set()
        self._explicit_auxiliary: set[Path] = set()
        self.published_auxiliary_formats: set[str] = set()
        self.auxiliary_conflict = False

    def validate(self) -> None:
        if _dir_identity(self.root) != self.identity or not self.recovery_directory():
            raise MediaOutputError("下载目录或暂存目录已移动/更换；不会写入替代目录。")

    def recovery_directory(self) -> Path | None:
        try:
            if _dir_identity(self.stage_parent) == self.stage_parent_identity and _dir_identity(self.stage) == self.stage_identity:
                return self.stage
        except (OSError, MediaOutputError):
            pass
        return None

    def _relative_template(self, template: str) -> Path:
        path = Path(template)
        try:
            relative = path.absolute().relative_to(self.root)
        except ValueError as exc:
            raise MediaOutputError("输出模板不在原下载目录内。") from exc
        if not relative.parts or any(part in {"", ".", ".."} for part in relative.parts):
            raise MediaOutputError("输出模板路径无效。")
        # The remaining segments are yt-dlp templates, not yet file names.
        return relative

    @staticmethod
    def _literal(path: Path) -> str:
        return str(path).replace("%", "%%")

    def _item_template(self, attempt: Attempt, relative: Path) -> str:
        # Unique item staging prevents title-only collection entries from
        # becoming accidental reuse of the preceding equally named item.
        prefix = self._literal(attempt.directory / "items")
        identity = "%(extractor_key)s/%(id)s/%(playlist_index|single)s"
        directories = []
        for part in relative.parts[:-1]:
            # Download Profile directories are literal. Workspace's one
            # documented extractor directory is the only dynamic component.
            directories.append(part if part == "%(extractor_key)s" and not self.static_profile_directory
                               else part.replace("%", "%%"))
        return os.path.join(prefix, identity, *directories, relative.name)

    def begin_attempt(self, template: str, backend: str) -> Attempt:
        self.validate()
        _check_cancel(self.cancelled)
        relative = self._relative_template(template)
        directory = _private_directory(self.stage, self.stage_identity, "attempt-")
        key = hashlib.sha256(f"{self.fingerprint}\0{backend}\0{relative.as_posix()}".encode()).hexdigest()
        attempt = Attempt(directory, _dir_identity(directory), key, relative)
        self.attempts.append(attempt)
        self.current = attempt
        if self.can_reuse:
            self._preseed(attempt)
        return attempt

    def _preseed(self, attempt: Attempt) -> None:
        remaining = min(_MAX_PRESEED_BYTES, shutil.disk_usage(self.root).free // 2)
        copied = 0
        for record in self.store.load():
            if record.key != attempt.key or record.root_identity != self.identity:
                continue
            index_text = record.stage_relative.parts[3]
            index = int(index_text) if index_text.isdecimal() and len(index_text) <= 12 else None
            if self.collection_mode == "selected" and index not in self.selected_items:
                continue
            if self.collection_mode == "single" and index not in (None, 1):
                continue
            if copied >= _MAX_PRESEED_FILES or remaining <= 0:
                break
            self.validate()
            _check_cancel(self.cancelled)
            source, target = self.root / record.target_relative, attempt.directory / record.stage_relative
            copy_created = False
            try:
                source_chain = _identity_chain(self.root, source.parent, expected=self.identity)
                target_chain = _identity_chain(attempt.directory, target.parent, create=True, expected=attempt.identity)
                if source_chain[0][1] != self.identity or target_chain[0][1] != attempt.identity:
                    continue
                if _entry_exists(target):
                    continue
                size = _file_stamp(source)[3]
                if size > remaining or size <= 0:
                    continue
                # Failed/mismatched attempts also count against the copying
                # budget; never repeatedly duplicate a huge modified file.
                remaining -= size
                copied += 1
                copy_created = True
                digest, _, _ = _read_checked(source, self.cancelled, target=target)
                _assert_chain(source_chain)
                _assert_chain(target_chain)
                if digest != record.sha:
                    raise MediaOutputError("先前成品内容已改变。")
                attempt.preseeded[target] = record
            except (OSError, MediaOutputError, Aria2TransferError):
                if copy_created:
                    try:
                        self.validate()
                        if _dir_identity(attempt.directory) == attempt.identity and _entry_exists(target):
                            _identity_chain(attempt.directory, target.parent)
                            _file_stamp(target)
                            target.unlink()
                    except (OSError, MediaOutputError):
                        pass
                _check_cancel(self.cancelled)

    def _archive_copy(self, path: Path, attempt: Attempt) -> Path:
        parent_identity = _dir_identity(path.parent)
        original_identity = None
        raw = b""
        if _entry_exists(path):
            _, stamp, raw = _read_checked(path, self.cancelled, max_bytes=_MAX_ARCHIVE_BYTES)
            original_identity = (stamp[0], stamp[1])
        private = attempt.directory / ".archive.txt"
        with private.open("xb") as handle:
            handle.write(raw or b"")
        attempt.archive_original = path
        attempt.archive_snapshot = set((raw or b"").decode("utf-8", "strict").splitlines())
        attempt.archive_identity = original_identity
        attempt.archive_parent_identity = parent_identity
        attempt.archive_private = private
        return private

    def embedded_options(self, options: dict[str, Any]) -> dict[str, Any]:
        self.can_reuse = self.can_reuse and not _credentialed_options(options)
        value = options.get("outtmpl")
        templates = dict(value) if isinstance(value, dict) else {"default": str(value or "")}
        attempt = self.begin_attempt(str(templates["default"]), "embedded")
        templates["default"] = self._item_template(attempt, attempt.relative_template)
        for key in list(templates):
            if key == "default":
                continue
            if key == "infojson" and trusted_nfo_template(str(templates[key])):
                continue
            templates[key] = self._item_template(attempt, self._relative_template(str(templates[key])))
        # yt-dlp's implicit chapter template is otherwise relative to CWD.
        if "chapter" not in templates:
            templates["chapter"] = self._item_template(
                attempt, attempt.relative_template.parent / "%(title)s - %(section_number)03d %(section_title)s.%(ext)s")
        options["outtmpl"] = templates
        options["paths"] = {"home": str(attempt.directory / "unplaced"), "temp": str(attempt.directory / "unplaced")}
        if options.get("download_archive"):
            options["download_archive"] = str(self._archive_copy(Path(options["download_archive"]), attempt))
        return options

    def external_command(self, command: list[str]) -> list[str]:
        command = list(command)
        self.can_reuse = self.can_reuse and not _credentialed_command(command)
        boundary = command.index("--") if "--" in command else len(command)
        default_index = None
        typed: list[tuple[int, str, str]] = []
        archive_index = None
        for index, value in enumerate(command[:boundary]):
            if value in {"-P", "--paths"}:
                raise MediaOutputError("当前下载路径选项不支持安全暂存。")
            if value in {"-o", "--output"} and index + 1 < boundary:
                template = command[index + 1]
                prefix, sep, rest = template.partition(":")
                if sep and prefix in {"default", "infojson", "thumbnail", "subtitle", "chapter", "description", "pl_thumbnail", "pl_infojson", "pl_description", "link", "url", "shortcut", "playlist"}:
                    if prefix == "default":
                        default_index = index + 1
                    else:
                        typed.append((index + 1, prefix, rest))
                else:
                    default_index = index + 1
            if value == "--download-archive" and index + 1 < boundary:
                archive_index = index + 1
        if default_index is None:
            raise MediaOutputError("未找到可安全重定向的最终输出模板。")
        default = command[default_index]
        if default.startswith("default:"):
            default = default[len("default:"):]
        attempt = self.begin_attempt(default, "external")
        command[default_index] = self._item_template(attempt, attempt.relative_template)
        for index, key, template in typed:
            if key == "infojson" and trusted_nfo_template(template):
                continue
            command[index] = key + ":" + self._item_template(attempt, self._relative_template(template))
        if archive_index is not None:
            command[archive_index] = str(self._archive_copy(Path(command[archive_index]), attempt))
        command[boundary:boundary] = [
            "--paths", f"home:{attempt.directory / 'unplaced'}",
            "--paths", f"temp:{attempt.directory / 'unplaced'}",
        ]
        if not any(key == "chapter" for _, key, _ in typed):
            boundary = command.index("--") if "--" in command else len(command)
            chapter = self._item_template(
                attempt, attempt.relative_template.parent / "%(title)s - %(section_number)03d %(section_title)s.%(ext)s")
            command[boundary:boundary] = ["-o", "chapter:" + chapter]
        return command

    def wechat_directory(self) -> Path:
        attempt = self.begin_attempt(str(self.root / "%(title)s.%(ext)s"), "wechat")
        path = attempt.directory / "wechat"
        _identity_chain(attempt.directory, path, create=True, expected=attempt.identity)
        return path

    def auxiliary_template(self, original: str) -> str:
        self.validate()
        if self.current is None:
            raise MediaOutputError("辅助下载没有所属媒体暂存任务。")
        relative = self._relative_template(original)
        path = self.current.directory / "auxiliary"
        _identity_chain(self.current.directory, path, create=True, expected=self.current.identity)
        return str(path / relative)

    def register_auxiliary(self, path: Path) -> None:
        # In particular danmaku JSON is user-requested, unlike extractor
        # info JSON which can contain private credentials. Admit only an
        # actual path returned by the dedicated auxiliary converter.
        path = path.absolute()
        _, relative, _ = self._attempt_for(path)
        if relative.parts[0] != "auxiliary" or path.name.casefold().endswith(".info.json"):
            raise MediaOutputError("辅助文件路径不属于本任务专用暂存目录。")
        _file_stamp(path)
        self._explicit_auxiliary.add(path)

    def _attempt_for(self, path: Path) -> tuple[Attempt, Path, Path]:
        self.validate()
        for attempt in self.attempts:
            try:
                relative = path.absolute().relative_to(attempt.directory)
            except ValueError:
                continue
            if _dir_identity(attempt.directory) != attempt.identity:
                raise MediaOutputError("实际下载尝试目录已被更换。")
            parts = _components(relative)
            if parts[0] == "items" and len(parts) >= 5:
                target = _relative_record(PurePosixPath(*parts[4:]).as_posix())
            elif parts[0] in {"wechat", "auxiliary"} and len(parts) >= 2:
                target = _relative_record(PurePosixPath(*parts[1:]).as_posix())
            else:
                raise MediaOutputError("输出不是本任务已确认的媒体项目。")
            chain = _identity_chain(attempt.directory, path.parent)
            if chain[0][1] != attempt.identity:
                raise MediaOutputError("下载尝试目录已更换。")
            return attempt, relative, target
        raise MediaOutputError("输出路径不属于本任务暂存目录。")

    def _reuse(self, source: Path, target: Path, attempt: Attempt, digest: str) -> bool:
        record = attempt.preseeded.get(source)
        if record is None or record.sha != digest:
            return False
        chain = _identity_chain(self.root, target.parent)
        if chain[0][1] != self.identity:
            return False
        current, _, _ = _read_checked(target, self.cancelled)
        _assert_chain(chain)
        return current == digest

    def _publish_one(self, source: Path, *, primary: bool) -> tuple[Path, bool]:
        attempt, relative, target_relative = self._attempt_for(source)
        target = self.root / target_relative
        digest, stamp, _ = _read_checked(source, self.cancelled)
        if stamp[3] <= 0:
            raise MediaOutputError("暂存成品为空。")
        self.validate()
        _check_cancel(self.cancelled)
        reused = False
        if _entry_exists(target):
            if not self._reuse(source, target, attempt, digest):
                raise MediaOutputError("目标同名文件已存在或旧成品内容已变化，不会覆盖；保留暂存成品。")
            # Only remove the private, unchanged copy. The existing user's
            # file has never been handed to yt-dlp or FFmpeg.
            if _file_stamp(source) == stamp:
                source.unlink()
            reused = True
        else:
            _publish_no_replace(source, target, attempt.directory, self.root,
                                attempt.identity, self.identity, self.cancelled, stamp)
        self.validate()
        self._published_stamps[target] = _file_stamp(target)
        if primary and reused:
            self.reused_count += 1
        if primary and relative.parts[0] == "items":
            self._new_records.append(LocalReceipt(attempt.key, relative, target_relative, digest, self.identity))
        return target, reused

    def _walk_item(self, directory: Path, attempt: Attempt):
        # No symlinks, special files or unverified recursive delete. Only
        # ordinary files under a verified post-move item may be auxiliaries.
        count = 0
        for parent, subdirs, names in os.walk(directory, followlinks=False):
            parent_path = Path(parent)
            _identity_chain(attempt.directory, parent_path, expected=attempt.identity)
            for subdir in list(subdirs):
                _dir_identity(parent_path / subdir)
            for name in names:
                count += 1
                if count > _MAX_STAGE_FILES:
                    raise MediaOutputError("暂存辅助文件数量超出安全上限。")
                path = parent_path / name
                _file_stamp(path)
                lower = name.casefold()
                if lower.endswith((".part", ".ytdl", ".aria2", ".tmp", ".info.json")) or ".part-frag" in lower:
                    continue
                # Only recognized auxiliary formats are publishable without
                # a primary receipt. Unknown files never leave the staging
                # area; metadata JSON can contain private source credentials.
                if path.suffix.casefold() in {".srt", ".vtt", ".ass", ".ssa", ".lrc", ".xml", ".jpg",
                                              ".jpeg", ".png", ".webp", ".avif", ".bmp", ".nfo"}:
                    yield path
                elif path in self._explicit_auxiliary and path.suffix.casefold() == ".json":
                    yield path
                elif self.allow_chapters and path.suffix.casefold() in {".mp4", ".mkv", ".webm", ".m4a", ".mp3", ".opus", ".flac", ".wav"}:
                    import re
                    if re.search(r" - [0-9]{3,} ", name):
                        yield path

    def publish_receipts(self, receipts: list[dict[str, Any]]) -> list[dict[str, Any]]:
        try:
            return self._publish_receipts(receipts)
        finally:
            # Cancellation can interrupt the list between two atomic final
            # publications. Retain the verified prefix's reuse identities
            # without swallowing the cancellation or publishing further
            # files. A receipt for a still-private item is never created.
            self._save_verified_receipts()

    def _save_verified_receipts(self) -> None:
        if not self.can_reuse or not self._new_records:
            return
        records = []
        skipped = False
        for record in self._new_records:
            try:
                # The digest came from the actual checked source descriptor
                # and no-replace publication. Recheck path/root/file identity
                # without another potentially long content read on cancel.
                # Future preseed still hashes the full local file.
                self.verify_published(self.root / record.target_relative)
                records.append(record)
            except (OSError, RuntimeError, ValueError):
                skipped = True
        if skipped:
            self.warnings.append("已发布成品身份发生变化，未保存该文件的跨进程复用记录。")
        try:
            self.store.save(records)
        except (OSError, RuntimeError, ValueError) as exc:
            self.warnings.append("本次成品已保留，跨进程复用记录未保存：" + str(exc)[:180])

    def _publish_receipts(self, receipts: list[dict[str, Any]]) -> list[dict[str, Any]]:
        published = []
        successful_items: dict[tuple[Path, Path], Attempt] = {}
        original_paths = set()
        archive_ids: dict[Path, set[str]] = {}
        for receipt in receipts:
            _check_cancel(self.cancelled)
            source = Path(receipt["filepath"]).absolute()
            if source in original_paths:
                continue
            original_paths.add(source)
            self._attempted_sources.add(source)
            try:
                attempt, relative, _ = self._attempt_for(source)
                target, reused = self._publish_one(source, primary=True)
                confirmed = {**receipt, "filepath": target, "reused": reused}
                published.append(confirmed)
                self._published_primary.append(dict(confirmed))
                if relative.parts[0] == "items":
                    item_dir = attempt.directory.joinpath(*relative.parts[:4])
                    successful_items[(attempt.directory, item_dir)] = attempt
                extractor, identifier = receipt.get("extractor_key"), receipt.get("id")
                if isinstance(extractor, str) and extractor and isinstance(identifier, str) and identifier and "\n" not in identifier and "\r" not in identifier:
                    archive_ids.setdefault(attempt.directory, set()).add(extractor.lower() + " " + identifier)
            except (OSError, RuntimeError, ValueError) as exc:
                self.conflicts.append(str(exc)[:240])
        # Only files in an item with a safely published primary receipt are
        # eligible. Unknown items, failed attempts and control files stay in
        # private staging, never become user-visible 'completed' artifacts.
        for (attempt_directory, item_directory), attempt in successful_items.items():
            try:
                for path in self._walk_item(item_directory, attempt):
                    if path in original_paths or path in attempt.preseeded:
                        continue
                    self._publish_one(path, primary=False)
            except (OSError, RuntimeError, ValueError) as exc:
                self.conflicts.append("辅助文件未发布：" + str(exc)[:180])
        if published and not self.conflicts and self.current is not None:
            aux = self.current.directory / "auxiliary"
            if aux.is_dir():
                try:
                    for path in self._walk_item(aux, self.current):
                        self._publish_one(path, primary=False)
                        self.published_auxiliary_formats.add(path.suffix.casefold().lstrip("."))
                except (OSError, RuntimeError, ValueError) as exc:
                    self.auxiliary_conflict = True
                    self.conflicts.append("辅助文件未发布：" + str(exc)[:180])
        for attempt in self.attempts:
            try:
                self._commit_archive(attempt, archive_ids.get(attempt.directory, set()))
            except (OSError, RuntimeError, ValueError) as exc:
                self.warnings.append("已保留成品，归档未更新：" + str(exc)[:180])
        return published

    def published_primary_receipts(self) -> list[dict[str, Any]]:
        """Only actual successful primary publication events, never a scan."""
        return [dict(receipt) for receipt in self._published_primary]

    def verify_published(self, path: Path) -> None:
        self.verified_folder_receipt(path)

    def verified_folder_receipt(self, path: Path) -> PublishedFolderReceipt:
        self.validate()
        chain = _identity_chain(self.root, path.parent, expected=self.identity)
        stamp = self._published_stamps.get(path)
        if stamp is None or _file_stamp(path) != stamp:
            raise MediaOutputError("已发布成品在最终核验前发生变化。")
        _assert_chain(chain)
        # Save exact identity evidence already checked by the publisher, not
        # a later path-derived guess. The stage is not part of this receipt.
        return PublishedFolderReceipt(path, ((self.stage_parent, self.stage_parent_identity),) + chain, stamp)

    def cancelled_folder_navigation(self, final: PublishedFolderReceipt | None = None) -> CancelledFolderNavigation:
        parent = (self.stage_parent, self.stage_parent_identity)
        return CancelledFolderNavigation(
            (parent, (self.root, self.identity)),
            (parent, (self.stage, self.stage_identity)),
            final)

    def _commit_archive(self, attempt: Attempt, allowed: set[str]) -> None:
        if not allowed or attempt.archive_private is None or attempt.archive_original is None:
            return
        self.validate()
        _, _, raw = _read_checked(attempt.archive_private, self.cancelled, max_bytes=_MAX_ARCHIVE_BYTES)
        added = sorted((set((raw or b"").decode("utf-8", "strict").splitlines()) - attempt.archive_snapshot) & allowed)
        if not added:
            return
        path = attempt.archive_original
        with _ARCHIVE_LOCK:
            if _dir_identity(path.parent) != attempt.archive_parent_identity:
                raise MediaOutputError("归档目录已更换。")
            _check_cancel(self.cancelled)
            exists = _entry_exists(path)
            if exists:
                stamp = _file_stamp(path)
                if attempt.archive_identity != stamp[:2]:
                    raise MediaOutputError("归档文件已更换。")
                flags = os.O_RDWR | os.O_APPEND | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
            else:
                if attempt.archive_identity is not None:
                    raise MediaOutputError("归档文件已移动。")
                flags = os.O_RDWR | os.O_APPEND | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
            with os.fdopen(os.open(path, flags, 0o600), "a+b") as handle:
                info = os.fstat(handle.fileno())
                if _file_stamp(path)[:2] != (info.st_dev, info.st_ino) or attempt.archive_identity and attempt.archive_identity != (info.st_dev, info.st_ino):
                    raise MediaOutputError("归档文件打开时已更换。")
                handle.seek(0)
                existing = handle.read(_MAX_ARCHIVE_BYTES + 1)
                if len(existing) > _MAX_ARCHIVE_BYTES:
                    raise MediaOutputError("归档文件超出安全核验范围。")
                entries = set(existing.decode("utf-8", "strict").splitlines())
                missing = [line for line in added if line not in entries]
                if missing:
                    self.validate()
                    _check_cancel(self.cancelled)
                    if _dir_identity(path.parent) != attempt.archive_parent_identity or _file_stamp(path)[:2] != (info.st_dev, info.st_ino):
                        raise MediaOutputError("归档文件写入前已更换。")
                    prefix = b"\n" if existing and not existing.endswith(b"\n") else b""
                    handle.write(prefix + ("\n".join(missing) + "\n").encode("utf-8"))
                    handle.flush()

    def finish(self) -> Path | None:
        # Remove only known temporary archive copies and empty owned
        # directories. Never recursively delete unknown or partial content.
        try:
            self.validate()
            if self.cancelled():
                return self.stage
            for attempt in self.attempts:
                if _dir_identity(attempt.directory) != attempt.identity:
                    continue
                private = attempt.archive_private
                if private is not None and _entry_exists(private):
                    _file_stamp(private)
                    private.unlink()
                # Unused preseeded copies belong to this attempt and may be
                # removed after bytes/identity are still verified.
                for path, record in attempt.preseeded.items():
                    if path in self._attempted_sources or not _entry_exists(path):
                        continue
                    try:
                        digest, stamp, _ = _read_checked(path, lambda: False)
                        if digest == record.sha and _file_stamp(path) == stamp:
                            path.unlink()
                    except (OSError, MediaOutputError):
                        pass
                for parent, dirs, _files in os.walk(attempt.directory, topdown=False, followlinks=False):
                    directory = Path(parent)
                    try:
                        _identity_chain(attempt.directory, directory)
                        directory.rmdir()
                    except (OSError, MediaOutputError, Aria2TransferError):
                        pass
            self.stage.rmdir()
            return None
        except (OSError, MediaOutputError, Aria2TransferError):
            # A moved/replaced final root must not make the independent
            # sibling workspace disappear from the user's recovery action.
            return self.recovery_directory()
