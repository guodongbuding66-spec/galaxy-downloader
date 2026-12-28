"""Session-owned aria2 staging and no-replace direct-file publication.

A directory entry in the user's download folder is never a resumable prefix.
The only checkpoint eligible for resume is one created in this session's
exclusive staging directory and observed after its previous child exited.
"""
from __future__ import annotations

import os
from pathlib import Path
import re
import shutil
import stat
import tempfile
import threading
import unicodedata
import weakref


class Aria2TransferError(RuntimeError):
    pass


_INVALID_WINDOWS_CHARS = re.compile(r'[<>:"|?*\x00-\x1f]')
_RESERVED_WINDOWS_NAMES = {"CON", "PRN", "AUX", "NUL", "CONIN$", "CONOUT$"} | {
    f"{prefix}{number}" for prefix in ("COM", "LPT") for number in (*range(1, 10), "¹", "²", "³")
}
# Do not silently accumulate dozens of abandoned partial downloads when a
# caller repeatedly pauses or the remote source repeatedly disconnects.
MAX_RETAINED_DIRECT_STAGES = 3
_TARGET_LOCK = threading.RLock()
_TARGET_OWNERS: weakref.WeakValueDictionary = weakref.WeakValueDictionary()


def safe_output_basename(name: str) -> str:
    """Restrict final output to a portable single file name, not a control."""
    if (not name or name in {".", ".."} or len(name) > 240 or
            name != name.strip(" .") or "/" in name or "\\" in name or
            _INVALID_WINDOWS_CHARS.search(name) or name.lower().endswith(".aria2") or
            name.split(".", 1)[0].rstrip(" ").upper() in _RESERVED_WINDOWS_NAMES):
        raise Aria2TransferError("输出文件名无效或与断点控制文件冲突，请选择其他名称。")
    return name


def _reparse(info: os.stat_result) -> bool:
    return bool(getattr(info, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400))


def directory_identity(path: Path) -> tuple[int, int] | None:
    try:
        info = path.lstat()
    except OSError as exc:
        raise Aria2TransferError("下载目录不可用。请恢复原下载目录并确认写入权限，再重试。") from exc
    if not stat.S_ISDIR(info.st_mode) or _reparse(info):
        raise Aria2TransferError("下载目录不可用。请恢复原目录（不能使用符号链接或重解析点）后重试。")
    return (info.st_dev, info.st_ino) if info.st_ino else None


def _entry_exists(path: Path) -> bool:
    # Path.exists() alone misses a dangling symlink. Never mistake an
    # unreadable directory entry for a free name either.
    try:
        path.lstat()
        return True
    except FileNotFoundError:
        return False
    except OSError as exc:
        raise Aria2TransferError("无法安全检查目标文件，请确认目录权限后重试。") from exc


def assert_target_available(destination: Path, name: str) -> None:
    safe_output_basename(name)
    for target in (destination / name, destination / f"{name}.aria2"):
        if _entry_exists(target):
            raise Aria2TransferError("目标文件或同名断点已存在。不会覆盖或自动导入旧断点，请选择其他名称或处理冲突后重试。")


def _entry_stamp(info: os.stat_result) -> tuple[int, int, int, int, int, int]:
    return (info.st_dev, info.st_ino, info.st_mode, info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def _stage_manifest(stage: Path, *, direct: bool) -> tuple[tuple[str, tuple[int, ...]], ...]:
    entries: list[tuple[str, tuple[int, ...]]] = []

    def visit(folder: Path):
        for name in sorted(os.listdir(folder)):
            path = folder / name
            info = path.lstat()
            if not info.st_ino or _reparse(info) or stat.S_ISLNK(info.st_mode):
                raise Aria2TransferError("本任务暂存目录存在无法验证的文件或链接，停止传输以保护已有文件。")
            if stat.S_ISDIR(info.st_mode):
                if direct:
                    raise Aria2TransferError("直接文件任务的暂存目录包含子目录，停止传输。")
                entries.append((str(path.relative_to(stage)), _entry_stamp(info)))
                visit(path)
            elif stat.S_ISREG(info.st_mode) and info.st_nlink <= 1:
                entries.append((str(path.relative_to(stage)), _entry_stamp(info)))
            else:
                raise Aria2TransferError("本任务暂存目录存在非普通文件或硬链接，停止传输。")
            if len(entries) > (20 if direct else 100_000):
                raise Aria2TransferError("本任务暂存目录内容超出安全核验范围。")
    try:
        visit(stage)
    except OSError as exc:
        raise Aria2TransferError("无法读取本任务暂存目录，已停止传输。") from exc
    return tuple(entries)


class Aria2OutputGuard:
    """One actual child/session owns one new same-volume staging directory.

    The name reservation avoids duplicate *in-process* dispatches when a
    final name is known. Atomic no-replace publication is the independent
    collision gate, including other processes and late external creations.
    """

    def __init__(self, destination: Path, identity: tuple[int, int] | None,
                 file_name: str, *, direct: bool):
        self.destination = destination
        self.identity = identity
        self.explicit_name = file_name
        self.direct = direct
        self.stage: Path | None = None
        self.stage_identity: tuple[int, int] | None = None
        self.manifest: tuple[tuple[str, tuple[int, ...]], ...] = ()
        self.ready = False
        self.integrity_failed = False
        self.published: Path | None = None
        self.published_stamp: tuple[int, ...] | None = None
        self._retained_stages: list[tuple[Path, tuple[int, int]]] = []
        self.restarts_without_sha = 0
        self._reserved_key = None

    def validate_destination(self) -> None:
        current = directory_identity(self.destination)
        if self.identity is None or current != self.identity:
            raise Aria2TransferError("下载目录身份无法验证或已更换。请恢复原目录后重试；不会写入替代目录。")

    def _reserve(self, name: str) -> None:
        # Conservatively fold case/Unicode even on case-sensitive filesystems.
        key = (self.identity, unicodedata.normalize("NFC", name).casefold())
        with _TARGET_LOCK:
            current = _TARGET_OWNERS.get(key)
            if current is not None and current is not self:
                raise Aria2TransferError("另一个本机传输正在使用这个目标名称，请等待或选择其他名称。")
            if self._reserved_key is not None and self._reserved_key != key:
                self.release()
            _TARGET_OWNERS[key] = self
            self._reserved_key = key
        assert_target_available(self.destination, name)

    def release(self) -> None:
        with _TARGET_LOCK:
            if self._reserved_key is not None and _TARGET_OWNERS.get(self._reserved_key) is self:
                _TARGET_OWNERS.pop(self._reserved_key, None)
            self._reserved_key = None

    def _validate_stage_directory(self) -> Path:
        stage = self.stage
        try:
            if stage is None or self.stage_identity is None or directory_identity(stage) != self.stage_identity:
                raise Aria2TransferError("stage identity changed")
            return stage
        except Aria2TransferError as exc:
            raise Aria2TransferError("本任务暂存目录已被移动、替换或无法验证，请恢复原目录后重试。") from exc

    def _validate_stage(self) -> Path:
        self.validate_destination()
        stage = self._validate_stage_directory()
        if self.integrity_failed or _stage_manifest(stage, direct=self.direct) != self.manifest:
            raise Aria2TransferError("本任务暂存文件已变化或断点无法验证。保留现有文件，请新建任务而不是自动继续。")
        return stage

    def _direct_checkpoint_name(self) -> str:
        names = [name for name,_stamp in self.manifest]
        data = [name for name in names if not name.lower().endswith(".aria2")]
        if len(data) != 1 or sorted(names) != sorted((data[0], data[0]+".aria2")):
            raise Aria2TransferError("缺少本任务可验证的续传控制文件。已保留暂存数据；请新建任务而不是猜测断点。")
        name = safe_output_basename(data[0])
        if dict(self.manifest)[name+".aria2"][3] <= 0:
            raise Aria2TransferError("本任务续传控制文件为空，已保留暂存内容，请新建任务。")
        if self.explicit_name and name != self.explicit_name:
            raise Aria2TransferError("暂存文件名与本任务不一致，停止续传。")
        return name

    def _create_stage(self) -> tuple[Path, tuple[int, int]]:
        try:
            # Torrent/Magnet has no single trustworthy final basename;
            # keep each task in a visible exclusive result directory.
            prefix = ".galaxy-aria2-" if self.direct else "galaxy-torrent-"
            stage = Path(tempfile.mkdtemp(prefix=prefix, dir=self.destination))
            identity = directory_identity(stage)
            if identity is None:
                raise Aria2TransferError("无法验证新暂存目录身份。")
            return stage, identity
        except OSError as exc:
            raise Aria2TransferError("无法为本任务创建独立暂存目录。") from exc

    def retained_checkpoint_directories(self) -> tuple[Path, ...]:
        if not self._retained_stages:
            return ()
        try:
            self.validate_destination()
        except Aria2TransferError:
            return ()
        directories = []
        for path, identity in self._retained_stages:
            try:
                if directory_identity(path) == identity:
                    directories.append(path)
            except Aria2TransferError:
                pass  # Removed or replaced; never adopt whatever is there now.
        return tuple(directories)

    def _restart_without_sha(self, stage: Path) -> Path:
        retained = set(self.retained_checkpoint_directories())
        self._retained_stages = [(path,identity) for path,identity in self._retained_stages if path in retained]
        if len(retained) >= MAX_RETAINED_DIRECT_STAGES:
            raise Aria2TransferError(f"已保留 {MAX_RETAINED_DIRECT_STAGES} 份旧暂存，未删除任何文件。请先自行清理不需要的旧暂存目录再重试。")
        # Conservative preliminary space gate: another version needs at
        # least the previous partial's size; the full file may need more.
        # No partial is automatically removed to free space.
        partial_size = sum(stamp[3] for _name, stamp in self.manifest if stat.S_ISREG(stamp[2]))
        try:
            if shutil.disk_usage(self.destination).free < partial_size:
                raise Aria2TransferError("可用磁盘空间不足以保留旧暂存并重新下载。请检查空间后再重试；旧文件未删除。")
        except OSError as exc:
            raise Aria2TransferError("无法检查重新下载所需的磁盘空间。旧暂存已保留。") from exc
        if self.stage_identity is None:
            raise Aria2TransferError("无法验证旧暂存目录身份。")
        new_stage, identity = self._create_stage()
        # Preserve the entire former directory; change ownership only after
        # creating a genuinely fresh independent stage. No data is copied.
        self._retained_stages.append((stage, self.stage_identity))
        self.stage, self.stage_identity = new_stage, identity
        self.manifest = ()
        self.restarts_without_sha += 1
        return self._validate_stage()

    def prepare(self, *, allow_direct_resume: bool = True,
                native_checkpoint_name: str | None = None) -> tuple[Path, str, bool]:
        self.validate_destination()
        if self.direct and self.explicit_name:
            self._reserve(self.explicit_name)
        if self.stage is None:
            self.stage, self.stage_identity = self._create_stage()
        stage = self._validate_stage()
        name = self.explicit_name
        if self.ready:
            # The previous child actually finished. A failed publication can
            # be retried without re-downloading or importing any foreign file.
            return stage, name, False
        continuing = bool(self.manifest)
        if native_checkpoint_name is not None and (not self.direct or not continuing):
            raise Aria2TransferError("缺少本任务已核验暂存文件，停止续传。")
        if self.direct and continuing:
            if native_checkpoint_name is not None:
                # The native strong-validator transport separately rehashes
                # all committed spans before issuing any further requests.
                name = safe_output_basename(native_checkpoint_name)
                if (not allow_direct_resume or len(self.manifest)!=1 or self.manifest[0][0]!=name or
                        (self.explicit_name and name!=self.explicit_name)):
                    raise Aria2TransferError("本地核验区间暂存与任务不一致，停止续传。")
            elif allow_direct_resume:
                name = self._direct_checkpoint_name()
            else:
                # A valid local checkpoint proves ownership, not that the
                # remote entity remained identical. Without a trusted digest,
                # restart in a new stage rather than mix two representations.
                stage = self._restart_without_sha(stage)
                continuing = False
        return stage, name, continuing

    def child_exited(self, code: int, *, verified_single_file: tuple[str, tuple[int, ...]] | None = None) -> None:
        self.ready = False
        try:
            self.validate_destination()
            stage = self._validate_stage_directory()
            self.manifest = _stage_manifest(stage, direct=self.direct)
        except Aria2TransferError:
            self.integrity_failed = True
            raise
        if verified_single_file is not None and (not self.direct or code != 0 or self.manifest != (verified_single_file,)):
            raise Aria2TransferError("已核验单流文件在发布前变化，停止发布。")
        self.ready = code == 0

    def publish(self) -> None:
        stage = self._validate_stage()
        if not self.ready:
            raise Aria2TransferError("尚未确认本任务成品，不能标记为完成。")
        if not self.direct:
            if any(stat.S_ISREG(stamp[2]) and name.lower().endswith(".aria2")
                   for name, stamp in self.manifest):
                raise Aria2TransferError("任务目录仍包含断点控制文件，不能确认全部成品已完成。已保留任务目录。")
            if not any(stat.S_ISREG(stamp[2]) and not name.lower().endswith(".aria2")
                       for name, stamp in self.manifest):
                raise Aria2TransferError("本任务没有可确认的输出文件。")
            # The exclusive torrent result directory itself is the output.
            # Never merge guessed multi-file paths into a shared directory.
            return
        entries = list(self.manifest)
        if len(entries) != 1:
            raise Aria2TransferError("直接文件任务未得到唯一普通成品，保留暂存内容并停止发布。")
        name, stamp = entries[0]
        safe_output_basename(name)
        if self.explicit_name and name != self.explicit_name:
            raise Aria2TransferError("成品名称与本任务不一致，停止发布。")
        source = stage / name
        final = self.destination / name
        self._reserve(name)
        try:
            if _entry_stamp(source.lstat()) != stamp:
                raise Aria2TransferError("本任务成品在发布前已变化，停止发布。")
            # Windows rename is no-replace (FileExistsError if occupied).
            # On POSIX rename would overwrite, so use an atomic hard link on
            # the same destination volume instead. Neither permits replacement.
            if os.name == "nt":
                os.rename(source, final)
            else:
                os.link(source, final, follow_symlinks=False)
        except FileExistsError as exc:
            raise Aria2TransferError("目标文件在发布时已出现。保留已下载成品，不会覆盖；处理冲突后可重试发布。") from exc
        except (OSError, NotImplementedError) as exc:
            raise Aria2TransferError("目标文件系统无法安全无覆盖发布。成品保留在独立暂存目录；不会回退到覆盖式复制。") from exc
        try:
            published = final.lstat()
            if (not stat.S_ISREG(published.st_mode) or _reparse(published) or
                    (published.st_dev, published.st_ino, published.st_size, published.st_mtime_ns) !=
                    (stamp[0], stamp[1], stamp[3], stamp[4])):
                raise OSError("new final entry no longer matches the staged file")
            self.validate_destination()
            self.published_stamp = _entry_stamp(published)
        except (OSError, Aria2TransferError) as exc:
            raise Aria2TransferError("成品发布后无法再确认最终文件，停止标记完成。") from exc
        self.published = final
        # Do not remove anything except the hardlink just published and the
        # empty session-owned directory. If either step fails the final file
        # is still good; never recursively delete the staging directory.
        try:
            if os.name != "nt":
                info = source.lstat()
                if (info.st_dev, info.st_ino) == self.published_stamp[:2]:
                    source.unlink()
            stage.rmdir()
        except OSError:
            pass

    def recovery_directory(self) -> Path | None:
        try:
            self.validate_destination()
            return self._validate_stage_directory()
        except Aria2TransferError:
            return None

    def confirmed_output_path(self) -> Path | None:
        path = self.published
        if path is None or self.published_stamp is None:
            return None
        try:
            self.validate_destination()
            info = path.lstat()
            if (not stat.S_ISREG(info.st_mode) or _reparse(info)
                    or (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns) != (
                        self.published_stamp[0], self.published_stamp[1], self.published_stamp[3],
                        self.published_stamp[4])):
                return None
            return path
        except (Aria2TransferError, OSError):
            return None
