from __future__ import annotations

from runtime_storage import state_dir as runtime_state_dir
from local_download_paths import inspect_download_path, stored_download_path

import json
import re
import os
import tempfile
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from batch_identity import batch_identity_from_payload
from desktop_task_identity import record_task_ui_terminal, task_ui_run
from failure_policy import classify_failure, sanitize_failure_detail
from workspace_policy import load_workspace_preferences

HISTORY_FILENAME = "download-history.json"
DEFAULT_MAX_HISTORY_ITEMS = 80
_HISTORY_LOCK = threading.Lock()
_HISTORY_GENERATION = 0
_HISTORY_CLEAR_HOOKS: list[Callable[[Any, int], None]] = []
_ARIA2_TASK_ID = re.compile(r"aria2-[a-f0-9]{16}")
_ARIA2_TYPES = frozenset({"HTTP", "HTTPS", "Magnet", "Torrent", "aria2"})
_TERMINAL_STATES = {"completed", "failed", "cancelled"}
_SAFE_YOUTUBE_QUERY_KEYS = {"v", "list", "index"}
_YOUTUBE_TRACKING_QUERY_KEYS = {"si", "feature"}
RETRY_SOURCE_SAFE = "safe-source"
RETRY_SOURCE_REQUIRES_ORIGINAL = "requires-original-link"
RETRY_SOURCE_UNVERIFIED = "unverified-address"
RETRY_SOURCE_ORIGINAL_LINK_ADVICE = "为保护隐私，历史记录未保留原链接的全部参数。请重新输入原始链接后重试。"
RETRY_SOURCE_LEGACY_ADVICE = "历史地址已脱敏，无法核实与原始链接一致；重试前请重新输入或确认保存的地址。"
_RETRY_PAYLOAD_KEYS = {
    "sourceUrl",
    "videoQuality",
    "audioQuality",
    "includeAudio",
    "includeSubtitle",
    "subtitleLanguage",
    "includeCover",
    "skipPreviouslyDownloaded",
    "browser",
    "collectionMode",
    "selectedItems",
    "playlist",
    "segmentStart",
    "segmentEnd",
    "splitChapters",
    "subtitleMode",
    "subtitleLanguages",
    "audioLanguages",
    "sponsorBlockCategories",
    "useAria2c",
    # v0.14 smart recovery fields are per-job and contain no credentials.
    "networkRetryProfile",
    "rateLimitMbps",
    "concurrentFragments",
    "batchId",
    "batchIndex",
    "batchSize",
}


def _history_path(engine_module) -> Path:
    state_dir = runtime_state_dir(engine_module)
    state_dir.mkdir(parents=True, exist_ok=True)
    return state_dir / HISTORY_FILENAME


def _history_limit(engine_module) -> int:
    try:
        return int(load_workspace_preferences(engine_module).get("historyLimit") or DEFAULT_MAX_HISTORY_ITEMS)
    except Exception:
        return DEFAULT_MAX_HISTORY_ITEMS


def _safe_text(value: object, limit: int = 240) -> str:
    return " ".join(str(value or "").split()).strip()[:limit]


def _safe_url_parts(value: object) -> tuple[object | None, str, str]:
    raw = str(value or "").strip()
    if not raw:
        return None, "", ""
    try:
        parsed = urlsplit(raw)
        hostname = (parsed.hostname or "").lower()
        if parsed.scheme not in {"http", "https"} or not hostname:
            return None, "", ""
        host = hostname
        try:
            if parsed.port:
                host = f"{host}:{parsed.port}"
        except ValueError:
            pass
        return parsed, host, hostname
    except ValueError:
        return None, "", ""


def _redacted_source_url(value: object) -> tuple[str, str]:
    parsed, host, hostname = _safe_url_parts(value)
    if parsed is None:
        return "", ""
    display = urlunsplit((parsed.scheme, host, parsed.path or "/", "", ""))
    return display[:600], hostname[:160]


def _retry_source_policy(value: object) -> tuple[str, str, str | None]:
    """Return a privacy-safe retry URL only when identity survives redaction.

    Unknown query fields may select a different resource, not just contain
    tracking data. Preserve the display address separately; never submit a
    generic URL with the query stripped. The explicit YouTube identity keys
    and known non-identity tracking keys are the bounded exception.
    """
    parsed, _display_host, hostname = _safe_url_parts(value)
    if parsed is None:
        return "", "", None
    # Preserve the retry authority independently of the intentionally
    # redacted display formatter. Invalid/ambiguous authority is not a
    # license to silently substitute the default port or omit IPv6 brackets.
    authority = parsed.netloc.rsplit("@", 1)[-1]
    try:
        port = parsed.port
    except ValueError:
        return "", hostname[:160], RETRY_SOURCE_REQUIRES_ORIGINAL
    if port == 0 or authority.endswith(":"):
        return "", hostname[:160], RETRY_SOURCE_REQUIRES_ORIGINAL
    if authority.startswith("["):
        if ":" not in hostname or "%" in hostname:
            # IPvFuture/scoped IPv6 may have address semantics the generic
            # formatter cannot certify. Never guess their identity.
            return "", hostname[:160], RETRY_SOURCE_REQUIRES_ORIGINAL
        host = f"[{hostname}]"
    else:
        if ":" in hostname:
            return "", hostname[:160], RETRY_SOURCE_REQUIRES_ORIGINAL
        host = hostname
    if port is not None:
        host = f"{host}:{port}"
    # Query separators may be meaningful even without any query field. In
    # particular a real HTTP origin can distinguish /file from /file?.
    if not parsed.query and str(value or "").strip().split("#", 1)[0].endswith("?"):
        return "", hostname[:160], RETRY_SOURCE_REQUIRES_ORIGINAL
    query = ""
    if parsed.query:
        if hostname not in {"youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com"}:
            return "", hostname[:160], RETRY_SOURCE_REQUIRES_ORIGINAL
        pairs = parse_qsl(parsed.query, keep_blank_values=True)
        if not pairs or any(key not in _SAFE_YOUTUBE_QUERY_KEYS | _YOUTUBE_TRACKING_QUERY_KEYS for key, _ in pairs):
            return "", hostname[:160], RETRY_SOURCE_REQUIRES_ORIGINAL
        safe_pairs = [(key, raw) for key, raw in pairs if key in _SAFE_YOUTUBE_QUERY_KEYS]
        stable_path = re.fullmatch(r"/(?:shorts|live|embed)/[A-Za-z0-9_-]+/?", parsed.path or "")
        identity_keys = [key for key, _ in safe_pairs]
        if (len(identity_keys) != len(set(identity_keys))
                or any(not raw or len(raw) > 200
                       or (key in {"v", "list"} and not re.fullmatch(r"[A-Za-z0-9_-]+", raw))
                       or (key == "index" and not re.fullmatch(r"[0-9]+", raw))
                       for key, raw in safe_pairs)
                or (not stable_path and not any(key in {"v", "list"} for key, _ in safe_pairs))):
            return "", hostname[:160], RETRY_SOURCE_REQUIRES_ORIGINAL
        query = urlencode(safe_pairs)
    retry = urlunsplit((parsed.scheme, host, parsed.path or "/", query, ""))
    # Truncating an original identifier is not a safe retry either.
    if len(retry) > 700:
        return "", hostname[:160], RETRY_SOURCE_REQUIRES_ORIGINAL
    # Preserve prior sanitization of user info and fragments, but never claim
    # that an address with those removed has exact original-source provenance.
    status = RETRY_SOURCE_UNVERIFIED if parsed.username is not None or parsed.password is not None or parsed.fragment else RETRY_SOURCE_SAFE
    return retry, hostname[:160], status


def _retry_source_url(value: object) -> tuple[str, str]:
    retry, host, _status = _retry_source_policy(value)
    return retry, host


def retry_source_advice(item: dict[str, Any] | None) -> str:
    if not item:
        return ""
    if item.get("retrySourceStatus") == RETRY_SOURCE_REQUIRES_ORIGINAL:
        return RETRY_SOURCE_ORIGINAL_LINK_ADVICE
    if item.get("retryable") and item.get("retrySourceStatus") != RETRY_SOURCE_SAFE:
        # A legacy sanitized path is useful only with informed user intent;
        # its discarded original parameters cannot be inferred or restored.
        return RETRY_SOURCE_LEGACY_ADVICE
    return ""


def _safe_retry_payload(value: object) -> dict[str, Any]:
    if not isinstance(value, dict):
        return {}
    result: dict[str, Any] = {}
    for key in _RETRY_PAYLOAD_KEYS:
        if key not in value:
            continue
        raw = value.get(key)
        if key == "sourceUrl":
            source, _host = _retry_source_url(raw)
            if source:
                result[key] = source
            continue
        if key == "selectedItems":
            items: list[int] = []
            for candidate in raw if isinstance(raw, (list, tuple)) else []:
                try:
                    number = int(candidate)
                except (TypeError, ValueError):
                    continue
                if number > 0 and number not in items:
                    items.append(number)
                if len(items) >= 500:
                    break
            result[key] = items
            continue
        if key in {"subtitleLanguages", "audioLanguages", "sponsorBlockCategories"}:
            values: list[str] = []
            for candidate in raw if isinstance(raw, (list, tuple)) else []:
                text = _safe_text(candidate, 40)
                if text and text not in values:
                    values.append(text)
                if len(values) >= 16:
                    break
            result[key] = values
            continue
        if key in {
            "includeAudio",
            "includeSubtitle",
            "includeCover",
            "skipPreviouslyDownloaded",
            "playlist",
            "splitChapters",
            "useAria2c",
        }:
            result[key] = bool(raw)
            continue
        if key in {"rateLimitMbps", "concurrentFragments"}:
            try:
                result[key] = int(raw)
            except (TypeError, ValueError):
                continue
            continue
        result[key] = None if raw is None else _safe_text(raw, 120)
    # Only the native Quick intent has the stronger format/login contract.
    # Preserve its opaque validated IDs on an original-parameters retry,
    # not URLs, selector expressions, or any extra authentication data.
    # An incomplete/corrupt Quick record cannot silently become a generic
    # retry that lets a profile choose a browser or an unrelated format.
    if value.get("quickFormatIntent") is True:
        from media_format_catalog import MediaFormatError, validate_format_id
        try:
            selected = {}
            for key in ("videoFormatId", "audioFormatId"):
                raw = value.get(key)
                if raw is not None and not isinstance(raw, str):
                    return {}
                selected[key] = validate_format_id(raw) if raw is not None else None
        except MediaFormatError:
            return {}
        video, audio = selected["videoFormatId"], selected["audioFormatId"]
        muxed, include_audio = value.get("selectedVideoHasAudio"), value.get("includeAudio")
        browser, profile_id = value.get("browser"), value.get("downloadProfileId", "")
        if (not (video or audio) or type(muxed) is not bool or type(include_audio) is not bool
                or (muxed and (not video or audio)) or include_audio != bool(audio or muxed)
                or not isinstance(browser, str) or browser not in {"none", "edge", "chrome", "firefox", "brave"}
                or not isinstance(profile_id, str) or (profile_id and not re.fullmatch(r"[a-f0-9]{32}", profile_id))):
            return {}
        result.update(selected, quickFormatIntent=True, selectedVideoHasAudio=muxed,
                      downloadProfileId=profile_id)
        # A format ID of up to 128 characters can be the exact display
        # quality fallback when the extractor supplied no height/bitrate.
        for key in ("videoQuality", "audioQuality"):
            if key in value:
                result[key] = _safe_text(value[key], 128)
    batch_id, batch_index, batch_size = batch_identity_from_payload(result)
    result.pop("batchId", None)
    result.pop("batchIndex", None)
    result.pop("batchSize", None)
    if batch_id is not None:
        result["batchId"] = batch_id
        result["batchIndex"] = batch_index
        result["batchSize"] = batch_size
    if not result.get("sourceUrl"):
        return {}
    return result


def _safe_download_path(engine_module, value: object, *, preserve_existing: bool = False) -> str:
    if preserve_existing:
        return str(stored_download_path(engine_module, value) or "")
    checked = inspect_download_path(engine_module, value)
    return str(checked.path) if checked is not None else ""


def _failure_fields(detail: str, state: str) -> dict[str, Any]:
    classified = classify_failure(detail, state)
    return {
        "failureCategory": str(classified.get("category") or ""),
        "failureLabel": str(classified.get("label") or "")[:80],
        "failureAdvice": str(classified.get("advice") or "")[:360],
        "smartRetryable": bool(classified.get("smartRetryable", False)),
    }


def _aria2_completed_file(engine_module, value: object, *, preserve_existing: bool = False) -> str:
    """Only a confirmed local output, never a filename derived from a URL."""
    if not value:
        return ""
    try:
        candidate = Path(str(value)).expanduser()
        # Avoid URL-like/query-like filenames in this privacy-sensitive
        # provider, and never treat a symlink as the completed output.
        if not re.fullmatch(r"[\w .()\-]{1,180}", candidate.name, flags=re.UNICODE):
            return ""
        if preserve_existing:
            return str(stored_download_path(engine_module, candidate) or "")
        checked = inspect_download_path(engine_module, candidate)
        return str(checked.path) if checked is not None and checked.available else ""
    except (OSError, RuntimeError, ValueError):
        return ""


def _clean_aria2_item(engine_module, value: dict[str, Any], state: str, *, preserve_existing: bool = False) -> dict[str, Any] | None:
    task_id = str(value.get("id") or "")
    if not _ARIA2_TASK_ID.fullmatch(task_id):
        return None
    task_type = str(value.get("videoQuality") or "")
    if task_type not in _ARIA2_TYPES:
        task_type = "aria2"
    file_path = _aria2_completed_file(engine_module, value.get("filePath"), preserve_existing=preserve_existing) if state == "completed" and task_type in {"HTTP", "HTTPS"} else ""
    file_name = Path(file_path).name if file_path else ""
    try:
        timestamp = datetime.fromisoformat(str(value.get("finishedAt") or "").replace("Z", "+00:00"))
        finished_at = timestamp.astimezone(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z") if timestamp.tzinfo is not None else ""
    except (TypeError, ValueError, OverflowError):
        finished_at = ""
    # Explicit whitelist: no raw source/path-to-source, URL, magnet, title,
    # stderr, cookies, headers or retry payload from the session are admitted.
    # Reopening historical aria2 tasks cannot launch a new download.
    detail = {"completed": "aria2 传输已完成。", "failed": "aria2 传输未完成。", "cancelled": "aria2 传输已取消。"}[state]
    return {
        "id": task_id, "providerId": "aria2", "finishedAt": finished_at,
        "state": state, "label": file_name or f"{task_type} 下载",
        "sourceHost": "aria2", "sourceUrl": "", "detail": detail,
        "fileName": file_name, "filePath": file_path, "videoQuality": task_type,
        "audioQuality": "", "collectionMode": "", "batchId": None,
        "batchIndex": None, "batchSize": None, "durationSeconds": 0.0,
        "retryPayload": {}, "retryable": False, "smartRetryable": False,
        "failureCategory": "", "failureLabel": "",
        "failureAdvice": "历史记录不保留原始链接。重启后如需下载，请重新选择来源。" if state != "completed" else "",
    }


def _clean_item(engine_module, value: object, *, preserve_existing: bool = False, new_record: bool = False) -> dict[str, Any] | None:
    if not isinstance(value, dict):
        return None
    state = str(value.get("state") or "").strip().lower()
    if state not in _TERMINAL_STATES:
        return None
    if value.get("providerId") == "aria2":
        return _clean_aria2_item(engine_module, value, state, preserve_existing=preserve_existing)
    source_url, source_host = _redacted_source_url(value.get("sourceUrl"))
    file_path = _safe_download_path(engine_module, value.get("filePath"), preserve_existing=preserve_existing)
    file_name = _safe_text(value.get("fileName"), 220)
    if file_path and not file_name:
        file_name = Path(file_path).name[:220]
    try:
        duration = max(0.0, min(float(value.get("durationSeconds") or 0), 14 * 24 * 3600))
    except (TypeError, ValueError):
        duration = 0.0
    raw_retry = value.get("retryPayload")
    raw_retry_source = raw_retry.get("sourceUrl") if isinstance(raw_retry, dict) else None
    _checked_retry_url, _checked_retry_host, checked_status = _retry_source_policy(raw_retry_source)
    stored_status = value.get("retrySourceStatus")
    requires_original = (stored_status == RETRY_SOURCE_REQUIRES_ORIGINAL
                         or checked_status == RETRY_SOURCE_REQUIRES_ORIGINAL)
    retry_payload = {} if requires_original else _safe_retry_payload(raw_retry)
    # Batch identity is harmless history metadata even when no retry URL can
    # safely be retained. Preserve it without retaining the unsafe payload.
    batch_source = raw_retry if requires_original and isinstance(raw_retry, dict) and raw_retry else value if requires_original else retry_payload
    batch_id, batch_index, batch_size = batch_identity_from_payload(batch_source)
    detail = sanitize_failure_detail(value.get("detail"), 360)
    result = {
        "id": _safe_text(value.get("id"), 64) or uuid.uuid4().hex,
        "finishedAt": _safe_text(value.get("finishedAt"), 40),
        "state": state,
        "label": _safe_text(value.get("label"), 220) or file_name or source_host or "Download",
        "sourceHost": source_host,
        "sourceUrl": source_url,
        "detail": detail,
        "fileName": file_name,
        "filePath": file_path,
        "videoQuality": _safe_text(value.get("videoQuality"), 40),
        "audioQuality": _safe_text(value.get("audioQuality"), 40),
        "collectionMode": _safe_text(value.get("collectionMode"), 24),
        "batchId": batch_id,
        "batchIndex": batch_index,
        "batchSize": batch_size,
        "durationSeconds": round(duration, 1),
        "retryPayload": retry_payload,
        "retryable": bool(retry_payload.get("sourceUrl")),
    }
    result.update(_failure_fields(detail, state))
    if requires_original:
        result["retrySourceStatus"] = RETRY_SOURCE_REQUIRES_ORIGINAL
        result["smartRetryable"] = False
        result["failureAdvice"] = RETRY_SOURCE_ORIGINAL_LINK_ADVICE
    elif result["retryable"] and (stored_status == RETRY_SOURCE_UNVERIFIED or checked_status == RETRY_SOURCE_UNVERIFIED):
        result["retrySourceStatus"] = RETRY_SOURCE_UNVERIFIED
    elif (result["retryable"] and checked_status == RETRY_SOURCE_SAFE
          and (stored_status == RETRY_SOURCE_SAFE or new_record)):
        # Only explicit newly supplied retry-source data or a previously
        # recorded proof can establish provenance. Never infer it from the
        # displayed redacted address or an unmarked legacy stored record.
        result["retrySourceStatus"] = RETRY_SOURCE_SAFE
    return result


def _read_history(engine_module, *, preserve_existing: bool = False) -> list[dict[str, Any]]:
    path = _history_path(engine_module)
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return []
    values = raw if isinstance(raw, list) else []
    limit = _history_limit(engine_module)
    result: list[dict[str, Any]] = []
    for value in values[:limit]:
        cleaned = _clean_item(engine_module, value, preserve_existing=preserve_existing)
        if cleaned is not None:
            result.append(cleaned)
    return result


def load_history(engine_module) -> list[dict[str, Any]]:
    # Public history feeds existing file actions, so unsafe paths are hidden.
    return _read_history(engine_module)


def _write_history(engine_module, items: list[dict[str, Any]]) -> None:
    limit = _history_limit(engine_module)
    path = _history_path(engine_module)
    temporary: Path | None = None
    try:
        # Unique adjacent temp avoids a partially written history replacing
        # the old file, and prevents overlapping processes sharing .tmp.
        # Cross-process read/modify/write coordination remains separate.
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                                         prefix=".download-history-", suffix=".tmp", delete=False) as stream:
            temporary = Path(stream.name)
            json.dump(items[:limit], stream, ensure_ascii=False, indent=2)
            stream.flush()
            os.fsync(stream.fileno())
        temporary.replace(path)
    finally:
        if temporary is not None:
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                pass


def history_generation() -> int:
    # A lock-free snapshot of the monotonic Clear generation. UI compares
    # before and after its existing history read; it must not wait on fsync.
    return _HISTORY_GENERATION


def append_history(engine_module, item: dict[str, Any], *,
                   ui_commit: list[tuple[str, str, int]] | None = None) -> dict[str, Any] | None:
    cleaned = _clean_item(engine_module, item, new_record=True)
    if cleaned is None:
        return None
    with _HISTORY_LOCK:
        # Preserve existing raw names on unrelated writes, even while an
        # old file is temporarily replaced by an unsafe alias.
        history = _read_history(engine_module, preserve_existing=True)
        unique_ui_id = (ui_commit is not None and cleaned.get("providerId") != "aria2"
                        and all(record.get("id") != cleaned["id"] for record in history))
        if cleaned.get("providerId") == "aria2":
            history = [record for record in history if not (
                record.get("providerId") == "aria2" and record.get("id") == cleaned["id"]
            )]
        history.insert(0, cleaned)
        _write_history(engine_module, history)
        if unique_ui_id:
            # The caller publishes this minimal receipt after the lock is
            # released and append returns successfully. No schema changes.
            ui_commit.append((cleaned["id"], cleaned["state"], _HISTORY_GENERATION))
    return cleaned


def register_history_clear_hook(callback: Callable[[Any, int], None]) -> None:
    if callback not in _HISTORY_CLEAR_HOOKS:
        _HISTORY_CLEAR_HOOKS.append(callback)


def record_aria2_terminal_history(engine_module, task_id: str, task_type: str, state: str,
                                 *, completed_file: Path | None = None) -> tuple[int, str]:
    """Upsert one terminal session. The generation orders it against Clear.

    The receipt is (generation, saved/disabled/failed). A failed storage
    operation cannot change the actual transfer's terminal status.
    """
    with _HISTORY_LOCK:
        generation = _HISTORY_GENERATION
        try:
            if not bool(load_workspace_preferences(engine_module).get("historyEnabled", True)):
                return generation, "disabled"
            item = _clean_item(engine_module, {
                "providerId": "aria2", "id": task_id, "state": state,
                "videoQuality": task_type, "filePath": str(completed_file or ""),
                "finishedAt": datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z"),
            })
            if item is None:
                return generation, "failed"
            history = [record for record in _read_history(engine_module, preserve_existing=True) if not (
                record.get("providerId") == "aria2" and record.get("id") == task_id
            )]
            history.insert(0, item)
            _write_history(engine_module, history)
            return generation, "saved"
        except Exception:
            return generation, "failed"


def clear_history(engine_module) -> int:
    global _HISTORY_GENERATION
    with _HISTORY_LOCK:
        history = load_history(engine_module)
        path = _history_path(engine_module)
        try:
            path.unlink()
        except FileNotFoundError:
            pass
        except OSError:
            _write_history(engine_module, [])
        _HISTORY_GENERATION += 1
        generation = _HISTORY_GENERATION
    # Never take provider/session locks while holding the history lock.
    for hook in tuple(_HISTORY_CLEAR_HOOKS):
        try:
            hook(engine_module, generation)
        except Exception:
            pass
    return len(history)


def _history_record(engine_module, job: Any, snapshot: dict[str, Any], last_path: object, duration: float) -> dict[str, Any]:
    source_url, source_host = _redacted_source_url(getattr(job, "source_url", ""))
    retry_source, _retry_host, retry_source_status = _retry_source_policy(getattr(job, "source_url", ""))
    file_path = _safe_download_path(engine_module, last_path)
    file_name = Path(file_path).name if file_path else ""
    state = str(snapshot.get("state") or "failed").lower()
    if state not in _TERMINAL_STATES:
        state = "failed"
    detail = sanitize_failure_detail(snapshot.get("detail"), 360)
    label = file_name or source_host or "Download"
    try:
        retry_payload = dict(engine_module.job_to_payload(job))
    except Exception:
        retry_payload = {}
    retry_payload["sourceUrl"] = retry_source
    result = {
        "id": uuid.uuid4().hex,
        "finishedAt": datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z"),
        "state": state,
        "label": label,
        "sourceHost": source_host,
        "sourceUrl": source_url,
        "detail": detail,
        "fileName": file_name,
        "filePath": file_path,
        "videoQuality": str(getattr(job, "video_quality", "") or ""),
        "audioQuality": str(getattr(job, "audio_quality", "") or ""),
        "collectionMode": str(getattr(job, "collection_mode", "single") or "single"),
        "durationSeconds": round(max(0.0, duration), 1),
        "retryPayload": retry_payload,
    }
    if retry_source_status:
        result["retrySourceStatus"] = retry_source_status
    result.update(_failure_fields(detail, state))
    return result


def install_history_policy(engine_module):
    """Record terminal media jobs in a local, privacy-safe history file."""
    window_cls = engine_module.EngineWindow
    if getattr(window_cls, "_galaxy_history_installed", False):
        return window_cls

    original_run_job = window_cls._run_job

    def run_job_with_history(window) -> None:
        job = getattr(window, "job", None)
        try:
            ui_run = task_ui_run(window, job)
        except Exception:
            ui_run = None
        started = time.monotonic()
        original_run_job(window)
        if job is None:
            return
        try:
            if not bool(load_workspace_preferences(engine_module).get("historyEnabled", True)):
                return
            snapshot = window.bridge_status()
            state = str(snapshot.get("state") or "").lower()
            if state not in _TERMINAL_STATES:
                return
            last_path = getattr(window, "last_path", None) if state == "completed" or snapshot.get("outputOutcome") == "partial" else None
            item = _history_record(engine_module, job, snapshot, last_path, time.monotonic() - started)
            if ui_run is None:
                append_history(engine_module, item)
                return
            commits: list[tuple[str, str, int]] = []
            saved = append_history(engine_module, item, ui_commit=commits)
            if saved is not None and len(commits) == 1:
                history_id, committed_state, generation = commits[0]
                if saved.get("id") == history_id and saved.get("state") == committed_state:
                    record_task_ui_terminal(window, ui_run, history_id, committed_state, generation)
        except Exception:
            # History must never change the success/failure semantics of a download.
            return

    window_cls._run_job = run_job_with_history
    window_cls._galaxy_history_installed = True
    return window_cls


def run_history_self_test() -> None:
    import tempfile

    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        downloads = root / "downloads"
        downloads.mkdir()

        class FakeEngine:
            @staticmethod
            def app_dir() -> Path:
                return root

            @staticmethod
            def default_download_dir() -> Path:
                return downloads

        media = downloads / "demo.mp4"
        media.write_bytes(b"demo")
        item = append_history(
            FakeEngine,
            {
                "state": "completed",
                "sourceUrl": "https://user:secret@example.com/watch/123?token=hidden#fragment",
                "filePath": str(media),
                "fileName": media.name,
                "videoQuality": "1080",
                "audioQuality": "best",
                "collectionMode": "single",
                "retryPayload": {
                    "sourceUrl": "https://www.youtube.com/watch?v=abc123&si=tracking-secret",
                    "videoQuality": "1080",
                    "includeAudio": True,
                },
            },
        )
        assert item is not None
        assert item["sourceUrl"] == "https://example.com/watch/123"
        assert item["retryPayload"]["sourceUrl"] == "https://www.youtube.com/watch?v=abc123"
        assert item["retryable"] is True
        rendered = json.dumps(item)
        assert "hidden" not in rendered
        assert "tracking-secret" not in rendered
        assert "user:secret" not in rendered
        assert load_history(FakeEngine)[0]["fileName"] == "demo.mp4"

        failed = append_history(
            FakeEngine,
            {
                "state": "failed",
                "sourceUrl": "https://example.com/watch/456?session=secret",
                "detail": "HTTP Error 503 https://example.com/watch/456?token=very-secret authorization=raw-secret",
                "retryPayload": {
                    "sourceUrl": "https://example.com/watch/456?token=very-secret",
                    "networkRetryProfile": "standard",
                    "rateLimitMbps": 0,
                    "concurrentFragments": 4,
                },
            },
        )
        assert failed is not None
        assert failed["failureCategory"] == "network"
        # A removed unknown query can select different bytes. The network
        # diagnosis remains, but neither original nor smart retry may infer
        # the stripped address is the same resource.
        assert failed["retryable"] is False
        assert failed["smartRetryable"] is False
        assert failed["retrySourceStatus"] == RETRY_SOURCE_REQUIRES_ORIGINAL
        failed_json = json.dumps(failed)
        assert "very-secret" not in failed_json
        assert "raw-secret" not in failed_json
        assert failed["retryPayload"] == {}
        assert RETRY_SOURCE_ORIGINAL_LINK_ADVICE == failed["failureAdvice"]
        assert clear_history(FakeEngine) == 2
        assert load_history(FakeEngine) == []
