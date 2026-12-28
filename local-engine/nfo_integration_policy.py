from __future__ import annotations

import os
import stat
import tempfile
import uuid
import threading
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

import external_ytdlp
from nfo_sidecar import NfoSidecarError, MAX_INFO_JSON_BYTES, nfo_output_path, parse_info_json, render_nfo
from native_media_output import _stamp

MAX_NFO_SIDECARS_PER_JOB = 500
MAX_WARNING_CHARS = 500
_NFO_CONTEXT = threading.local()


@dataclass(frozen=True)
class NfoPromotionResult:
    saved: tuple[Path, ...]
    failures: tuple[str, ...]
    truncated: bool = False


def _directory_identity(path: Path) -> tuple[int, int]:
    info = path.lstat()
    reparse = bool(getattr(info, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400))
    if not stat.S_ISDIR(info.st_mode) or reparse or not info.st_ino:
        raise NfoSidecarError("NFO directory is not an identifiable ordinary directory")
    return info.st_dev, info.st_ino


def _ordinary_stamp(info: os.stat_result) -> tuple[int, ...]:
    reparse = bool(getattr(info, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400))
    if not stat.S_ISREG(info.st_mode) or reparse or not info.st_ino or info.st_nlink != 1:
        raise NfoSidecarError("NFO temporary entry is not an independent ordinary file")
    return _stamp(info)


def _file_stamp(path: Path) -> tuple[int, ...]:
    return _ordinary_stamp(path.lstat())


@dataclass
class _OwnedNfoWorkspace:
    output_dir: Path
    temp_dir: Path
    output_identity: tuple[int, int]
    temp_identity: tuple[int, int]
    temp_parent_identity: tuple[int, int]
    recorded: dict[Path, tuple[int, ...]] = field(default_factory=dict)

    def validate(self) -> None:
        if (_directory_identity(self.output_dir) != self.output_identity or
                _directory_identity(self.temp_dir.parent) != self.temp_parent_identity or
                _directory_identity(self.temp_dir) != self.temp_identity):
            raise NfoSidecarError("NFO download or temporary directory has changed; no sidecar was published")

    def record(self, path: Path) -> tuple[int, ...]:
        self.validate()
        if path.parent != self.temp_dir:
            raise NfoSidecarError("NFO entry is outside its owned temporary directory")
        stamp = _file_stamp(path)
        self.recorded[path] = stamp
        return stamp

    def discard(self, *, remove_directory: bool = False) -> None:
        # Do not recursively remove unknown files, nor follow a replacement
        # directory if the user moved the original downloads folder.
        for path, expected in list(self.recorded.items()):
            try:
                self.validate()
                if os.name == "nt":
                    if _file_stamp(path) == expected:
                        path.unlink()
                else:
                    flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0)
                    fd = os.open(self.temp_dir, flags)
                    try:
                        info = os.fstat(fd)
                        if (info.st_dev, info.st_ino) == self.temp_identity:
                            current = os.stat(path.name, dir_fd=fd, follow_symlinks=False)
                            if _stamp(current) == expected:
                                os.unlink(path.name, dir_fd=fd)
                    finally:
                        os.close(fd)
            except (OSError, NfoSidecarError):
                pass
        self.recorded.clear()
        if remove_directory:
            try:
                self.validate()
                if os.name == "nt":
                    self.temp_dir.rmdir()
                else:
                    flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0)
                    fd = os.open(self.temp_dir.parent, flags)
                    try:
                        info = os.fstat(fd)
                        entry = os.stat(self.temp_dir.name, dir_fd=fd, follow_symlinks=False)
                        if ((info.st_dev, info.st_ino) == self.temp_parent_identity and
                                (entry.st_dev, entry.st_ino) == self.temp_identity and stat.S_ISDIR(entry.st_mode)):
                            os.rmdir(self.temp_dir.name, dir_fd=fd)
                    finally:
                        os.close(fd)
            except (OSError, NfoSidecarError):
                pass


def _workspace_for_paths(temp_dir: Path, output_dir: Path) -> _OwnedNfoWorkspace:
    temp_dir, output_dir = temp_dir.absolute(), output_dir.absolute()
    output_identity = _directory_identity(output_dir)
    temp_identity = _directory_identity(temp_dir)
    parent_identity = _directory_identity(temp_dir.parent)
    if output_identity[0] != temp_identity[0] or temp_identity[0] != parent_identity[0]:
        raise NfoSidecarError("NFO workspace must be on the same volume as the output directory")
    return _OwnedNfoWorkspace(output_dir, temp_dir, output_identity, temp_identity, parent_identity)


def current_owned_info_template() -> str | None:
    """Return the typed info-JSON template only for the verified job workspace."""
    workspace = getattr(_NFO_CONTEXT, "workspace", None)
    template = getattr(_NFO_CONTEXT, "info_template", None)
    if workspace is None or not template:
        return None
    workspace.validate()
    if str(template) != _job_info_template(workspace.temp_dir):
        raise NfoSidecarError("NFO template no longer matches its owned workspace")
    return str(template)


def _record_metadata(workspace: _OwnedNfoWorkspace) -> tuple[tuple[Path, ...], bool]:
    workspace.validate()
    candidates, truncated = _discover_info_json_files(workspace.temp_dir)
    result = []
    for path in candidates:
        try:
            workspace.record(path)
            result.append(path)
        except (OSError, NfoSidecarError):
            continue
    return tuple(result), truncated


def _open_owned_file(workspace: _OwnedNfoWorkspace, path: Path, flags: int) -> int:
    workspace.validate()
    if path.parent != workspace.temp_dir:
        raise NfoSidecarError("NFO temporary path is outside the job workspace")
    if os.name == "nt":
        return os.open(path, flags, 0o600)
    directory_flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(workspace.temp_dir, directory_flags)
    try:
        identity = os.fstat(fd)
        if (identity.st_dev, identity.st_ino) != workspace.temp_identity:
            raise NfoSidecarError("NFO temporary directory has changed")
        return os.open(path.name, flags, 0o600, dir_fd=fd)
    finally:
        os.close(fd)


def _read_owned_file(workspace: _OwnedNfoWorkspace, path: Path,
                     expected: tuple[int, ...], limit: int) -> bytes:
    if expected[3] > limit:
        raise NfoSidecarError("NFO temporary file exceeds safety limit")
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
    with os.fdopen(_open_owned_file(workspace, path, flags), "rb") as handle:
        opened = os.fstat(handle.fileno())
        if _ordinary_stamp(opened) != expected:
            raise NfoSidecarError("NFO temporary file has changed at open")
        raw = handle.read(limit + 1)
        after = os.fstat(handle.fileno())
        if (len(raw) > limit or len(raw) != expected[3] or
                _ordinary_stamp(after) != expected or opened.st_ctime_ns != after.st_ctime_ns):
            raise NfoSidecarError("NFO temporary file changed during read or exceeds safety limit")
    workspace.validate()
    if _file_stamp(path) != expected:
        raise NfoSidecarError("NFO temporary file has changed after read")
    return raw


def _same_created_output(created: tuple[int, ...], later: tuple[int, ...]) -> bool:
    # The write modifies timestamps and size by design. Retain exactly the
    # independently created ordinary file identity and link count. Windows's
    # normalized creation time is stable even when the write time is deferred.
    return (created[:3] == later[:3] and created[6] == later[6]
            and (os.name != "nt" or created[5] == later[5]))


def _convert_owned_metadata(workspace: _OwnedNfoWorkspace, info_path: Path) -> Path:
    # Stable descriptor read; only create our own new NFO entry in the
    # private temporary directory. Never use replace, including in staging.
    expected = workspace.recorded[info_path]
    raw = _read_owned_file(workspace, info_path, expected, MAX_INFO_JSON_BYTES)
    content = render_nfo(parse_info_json(raw)).encode("utf-8")
    temporary_nfo = nfo_output_path(info_path)
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
    with os.fdopen(_open_owned_file(workspace, temporary_nfo, flags), "wb") as handle:
        created = _ordinary_stamp(os.fstat(handle.fileno()))
        if created[3] != 0:
            raise NfoSidecarError("temporary NFO entry was not newly created")
        handle.write(content)
        handle.flush()
        written = _ordinary_stamp(os.fstat(handle.fileno()))
        if not _same_created_output(created, written) or written[3] != len(content):
            raise NfoSidecarError("temporary NFO write identity or size changed")
    # Windows may not finalize the last-write time until the write handle
    # closes. Take the final path stamp only after close, and verify every
    # byte against our generated XML before recording it as a publishable
    # or cleanup-owned entry. Do not trust a same-name or same-size file.
    workspace.validate()
    final = _file_stamp(temporary_nfo)
    if not _same_created_output(created, final) or final[3] != len(content):
        raise NfoSidecarError("temporary NFO output identity or size changed")
    if _read_owned_file(workspace, temporary_nfo, final, len(content)) != content:
        raise NfoSidecarError("temporary NFO output bytes changed")
    workspace.recorded[temporary_nfo] = final
    return temporary_nfo


def _nfo_requested(job: Any) -> bool:
    return bool(job is not None and getattr(job, "include_nfo", False))


def _context_template() -> str | None:
    workspace = getattr(_NFO_CONTEXT, "workspace", None)
    if workspace is not None:
        workspace.validate()
        if getattr(_NFO_CONTEXT, "attempt_started", False):
            # Each actual backend option/command construction gets a fresh
            # metadata workspace. Failed CLI attempts cannot leave a stale
            # info JSON that a later CLI/browser/embedded fallback publishes.
            try:
                _record_metadata(workspace)
                workspace.discard(remove_directory=True)
            except (OSError, NfoSidecarError):
                pass
            workspace = _create_workspace(workspace.output_dir, workspace.output_identity)
            _NFO_CONTEXT.workspace = workspace
            _NFO_CONTEXT.temp_dir = workspace.temp_dir
            _NFO_CONTEXT.info_template = _job_info_template(workspace.temp_dir)
            _NFO_CONTEXT.workspaces.append(workspace)
        _NFO_CONTEXT.attempt_started = True
        return current_owned_info_template()
    value = getattr(_NFO_CONTEXT, "info_template", None)
    return str(value) if value else None


def _insert_before_source(command: list[str], values: list[str]) -> None:
    try:
        index = command.index("--")
    except ValueError:
        index = len(command)
    command[index:index] = values


def _apply_external_nfo_command(job: Any, command: list[str]) -> list[str]:
    template = _context_template()
    if not _nfo_requested(job) or not template:
        return command
    command = [
        value
        for value in command
        if value not in {"--write-info-json", "--no-write-info-json"}
    ]
    _insert_before_source(command, ["--write-info-json", "-o", f"infojson:{template}"])
    return command


def _apply_embedded_nfo_options(job: Any, options: dict[str, Any]) -> dict[str, Any]:
    template = _context_template()
    if not _nfo_requested(job) or not template:
        return options
    current = options.get("outtmpl")
    if isinstance(current, dict):
        outtmpl = dict(current)
    else:
        outtmpl = {"default": str(current or "%(title)s [%(id)s].%(ext)s")}
    outtmpl["infojson"] = template
    options["outtmpl"] = outtmpl
    options["writeinfojson"] = True
    return options


def _discover_info_json_files(directory: Path) -> tuple[tuple[Path, ...], bool]:
    try:
        candidates = sorted(directory.glob("*.info.json"), key=lambda path: path.name.casefold())
    except OSError:
        return (), False

    result: list[Path] = []
    truncated = False
    for path in candidates:
        if len(result) >= MAX_NFO_SIDECARS_PER_JOB:
            truncated = True
            break
        try:
            if path.is_symlink() or not path.is_file():
                continue
        except OSError:
            continue
        result.append(path)
    return tuple(result), truncated


def _safe_failure_text(path: Path, exc: Exception) -> str:
    detail = str(exc).strip().replace("\n", " ")[:240] or exc.__class__.__name__
    return f"{path.name[:180]}: {detail}"


def _promote_nfo_sidecars(temp_dir: Path, output_dir: Path, *,
                          workspace: _OwnedNfoWorkspace | None = None,
                          cancelled=lambda: False) -> NfoPromotionResult:
    from native_media_output import publish_sidecar_no_replace
    workspace = workspace or _workspace_for_paths(temp_dir, output_dir)
    saved: list[Path] = []
    failures: list[str] = []
    try:
        info_paths, truncated = _record_metadata(workspace)
    except (OSError, RuntimeError) as exc:
        return NfoPromotionResult((), (str(exc)[:MAX_WARNING_CHARS],))
    for info_path in info_paths:
        try:
            workspace.validate()
            if cancelled():
                raise NfoSidecarError("NFO sidecar publication was cancelled")
            temporary_nfo = _convert_owned_metadata(workspace, info_path)
            target = workspace.output_dir / temporary_nfo.name
            if cancelled():
                raise NfoSidecarError("NFO sidecar publication was cancelled")
            publish_sidecar_no_replace(temporary_nfo, target,
                                       source_identity=workspace.temp_identity,
                                       target_identity=workspace.output_identity,
                                       cancelled=cancelled)
            saved.append(target)
        except (OSError, RuntimeError, ValueError) as exc:
            failures.append(_safe_failure_text(info_path, exc))
    workspace.discard()
    return NfoPromotionResult(tuple(saved), tuple(failures), truncated)


def _warning_from_result(result: NfoPromotionResult) -> str | None:
    parts: list[str] = []
    if result.failures:
        parts.append("; ".join(result.failures[:3]))
    if result.truncated:
        parts.append(f"NFO output was capped at {MAX_NFO_SIDECARS_PER_JOB} items for this job")
    text = "; ".join(part for part in parts if part).strip()
    return text[:MAX_WARNING_CHARS] or None


def _record_result(window: Any, result: NfoPromotionResult) -> None:
    warning = _warning_from_result(result)
    if result.saved and warning:
        status = "partial"
    elif result.saved:
        status = "saved"
    else:
        status = "failed"
        warning = warning or "yt-dlp completed but no NFO metadata sidecar could be produced"
    window._update_bridge(
        nfoSidecarStatus=status,
        nfoSidecarWarning=warning,
        nfoSidecarSavedCount=len(result.saved),
    )


def _create_workspace(output_dir: Path, identity: tuple[int, int]) -> _OwnedNfoWorkspace:
    if _directory_identity(output_dir) != identity:
        raise NfoSidecarError("NFO output directory has changed")
    # Keep the extractor's actual working path outside the replaceable
    # downloads folder. A rename/replacement of downloads during a transfer
    # cannot make yt-dlp create its typed info JSON in the replacement root.
    parent = output_dir.parent
    parent_identity = _directory_identity(parent)
    if parent == output_dir or parent_identity[0] != identity[0]:
        raise NfoSidecarError("NFO requires a writable same-volume parent for its temporary workspace")
    if os.name == "nt":
        temp_dir = Path(tempfile.mkdtemp(prefix=".galaxy-nfo-", dir=parent))
    else:
        flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0)
        fd = os.open(parent, flags)
        try:
            info = os.fstat(fd)
            if (info.st_dev, info.st_ino) != parent_identity:
                raise NfoSidecarError("NFO workspace parent changed before workspace creation")
            entry = os.stat(output_dir.name, dir_fd=fd, follow_symlinks=False)
            if (entry.st_dev, entry.st_ino) != identity or not stat.S_ISDIR(entry.st_mode):
                raise NfoSidecarError("NFO output directory changed before workspace creation")
            name = ".galaxy-nfo-" + uuid.uuid4().hex
            os.mkdir(name, mode=0o700, dir_fd=fd)
            temp_dir = parent / name
        finally:
            os.close(fd)
    workspace = _workspace_for_paths(temp_dir, output_dir)
    if workspace.output_identity != identity or workspace.temp_parent_identity != parent_identity:
        raise NfoSidecarError("NFO output or workspace parent changed during workspace creation")
    return workspace


def _create_job_temp_dir(engine_module) -> _OwnedNfoWorkspace:
    output_dir = Path(engine_module.default_download_dir()).absolute()
    output_dir.mkdir(parents=True, exist_ok=True)
    return _create_workspace(output_dir, _directory_identity(output_dir))


def _job_info_template(temp_dir: Path) -> str:
    return os.path.join(str(temp_dir).replace("%", "%%"), "%(title).180B [%(id)s].%(ext)s")


def install_nfo_sidecar_policy(engine_module):
    """Add opt-in NFO sidecars without changing default media output.

    Metadata JSON is written only into a per-job hidden temporary directory. The
    main yt-dlp request keeps the same URL, cookies, collection selection and
    retries as the media download. Only after the media path succeeds are those
    bounded JSON files converted and atomically promoted into the download
    directory. Failed/cancelled jobs remove the temporary directory and never
    replace an existing user metadata JSON file.
    """
    if getattr(engine_module, "_galaxy_nfo_sidecar_policy_installed", False):
        return engine_module.Job

    base_job = engine_module.Job

    @dataclass(frozen=True)
    class NfoJob(base_job):
        include_nfo: bool = False

    NfoJob.__name__ = "Job"
    NfoJob.__qualname__ = "Job"
    engine_module.Job = NfoJob

    original_parse_job = engine_module.parse_job
    original_job_from_payload = engine_module.job_from_payload
    original_job_to_payload = engine_module.job_to_payload

    def parse_job(raw: str):
        job = original_parse_job(raw)
        query = parse_qs(urlparse(raw).query)
        return replace(
            job,
            include_nfo=engine_module._bool(query.get("nfo", ["0"])[0]),
        )

    def job_from_payload(payload: dict[str, Any]):
        job = original_job_from_payload(payload)
        return replace(job, include_nfo=bool(payload.get("includeNfo", False)))

    def job_to_payload(job) -> dict[str, Any]:
        payload = original_job_to_payload(job)
        payload["includeNfo"] = bool(getattr(job, "include_nfo", False))
        return payload

    engine_module.parse_job = parse_job
    engine_module.job_from_payload = job_from_payload
    engine_module.job_to_payload = job_to_payload

    original_external_command = external_ytdlp.build_external_command

    def build_external_command(*args, **kwargs):
        command = original_external_command(*args, **kwargs)
        return _apply_external_nfo_command(getattr(_NFO_CONTEXT, "job", None), command)

    external_ytdlp.build_external_command = build_external_command

    original_build_options = engine_module.EngineWindow.build_options

    def build_options(window) -> dict[str, Any]:
        options = original_build_options(window)
        return _apply_embedded_nfo_options(window.job, options)

    engine_module.EngineWindow.build_options = build_options

    original_run_external_job = engine_module.EngineWindow._run_external_job

    def run_external_job(window, executable):
        completed = original_run_external_job(window, executable)
        if not _nfo_requested(window.job):
            return completed
        workspace = getattr(_NFO_CONTEXT, "workspace", None)
        if not completed:
            window._update_bridge(
                nfoSidecarStatus="deferred",
                nfoSidecarWarning=(
                    "Bundled yt-dlp did not finish the media job; NFO creation will follow the embedded fallback."
                ),
                nfoSidecarSavedCount=0,
            )
            if workspace is not None:
                try:
                    _record_metadata(workspace)
                    workspace.discard()
                except (OSError, NfoSidecarError):
                    pass
        # Extractor exit does not prove media publication. The outer
        # terminal wrapper promotes only after verified media completion.
        return completed

    engine_module.EngineWindow._run_external_job = run_external_job

    original_run_job = engine_module.EngineWindow._run_job

    def run_job(window) -> None:
        job = window.job
        if not _nfo_requested(job):
            original_run_job(window)
            return

        try:
            workspace = _create_job_temp_dir(engine_module)
        except (OSError, NfoSidecarError) as exc:
            window._update_bridge(nfoSidecarStatus="failed", nfoSidecarWarning=str(exc)[:MAX_WARNING_CHARS],
                                  nfoSidecarSavedCount=0)
            original_run_job(window)
            window._update_bridge(nfoSidecarStatus="failed", nfoSidecarWarning=str(exc)[:MAX_WARNING_CHARS],
                                  nfoSidecarSavedCount=0)
            return
        temp_dir = workspace.temp_dir
        _NFO_CONTEXT.job = job
        _NFO_CONTEXT.temp_dir = temp_dir
        _NFO_CONTEXT.workspace = workspace
        _NFO_CONTEXT.workspaces = [workspace]
        _NFO_CONTEXT.attempt_started = False
        _NFO_CONTEXT.info_template = _job_info_template(temp_dir)
        window._update_bridge(
            nfoSidecarStatus="preparing",
            nfoSidecarWarning=None,
            nfoSidecarSavedCount=0,
        )
        def cancelled():
            event = getattr(window, "cancel_event", None)
            return bool(event is not None and event.is_set())

        try:
            original_run_job(window)
            status = str(window.bridge_status().get("state") or "").lower()
            if status == "completed" and not cancelled():
                active = _NFO_CONTEXT.workspace
                result = _promote_nfo_sidecars(active.temp_dir, active.output_dir,
                                               workspace=active, cancelled=cancelled)
                _record_result(window, result)
            elif status in {"completed", "cancelled", "failed", "paused"}:
                window._update_bridge(
                    nfoSidecarStatus="cancelled" if cancelled() or status == "cancelled" else "failed",
                    nfoSidecarWarning=(
                        "Media did not complete or sidecar publication was cancelled; no NFO sidecar was promoted."
                    ),
                    nfoSidecarSavedCount=0,
                )
        except (OSError, NfoSidecarError) as exc:
            # Preserve the actual media result if only its optional sidecar
            # failed after the downloader returned.
            window._update_bridge(nfoSidecarStatus="failed", nfoSidecarWarning=str(exc)[:MAX_WARNING_CHARS],
                                  nfoSidecarSavedCount=0)
            if str(window.bridge_status().get("state") or "") not in {"completed", "failed", "cancelled", "paused"}:
                raise
        finally:
            owned_workspaces = _NFO_CONTEXT.workspaces
            _NFO_CONTEXT.job = None
            _NFO_CONTEXT.temp_dir = None
            _NFO_CONTEXT.workspace = None
            _NFO_CONTEXT.workspaces = []
            _NFO_CONTEXT.attempt_started = False
            _NFO_CONTEXT.info_template = None
            for owned in owned_workspaces:
                try:
                    _record_metadata(owned)
                except (OSError, NfoSidecarError):
                    pass
                owned.discard(remove_directory=True)

    engine_module.EngineWindow._run_job = run_job

    original_bridge_status = engine_module.EngineWindow.bridge_status

    def bridge_status(window) -> dict[str, Any]:
        payload = original_bridge_status(window)
        payload["nfoSidecar"] = True
        payload["nfoSidecarDefault"] = False
        return payload

    engine_module.EngineWindow.bridge_status = bridge_status
    engine_module._galaxy_nfo_sidecar_policy_installed = True
    return NfoJob


def run_nfo_integration_self_test() -> None:
    command = [
        "yt-dlp",
        "--no-write-info-json",
        "-o",
        "%(title)s.%(ext)s",
        "--",
        "https://example.com/video",
    ]
    _NFO_CONTEXT.info_template = ".galaxy-nfo/%(title)s.%(ext)s"
    try:
        updated = _apply_external_nfo_command(
            type("Job", (), {"include_nfo": True})(),
            command,
        )
    finally:
        _NFO_CONTEXT.info_template = None
    assert "--write-info-json" in updated
    assert "--no-write-info-json" not in updated
    info_index = updated.index("-o", updated.index("-o") + 1)
    assert updated[info_index + 1].startswith("infojson:")
    assert updated[-2:] == ["--", "https://example.com/video"]
