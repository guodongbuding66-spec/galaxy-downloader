from __future__ import annotations

from runtime_storage import state_dir as runtime_state_dir

import hashlib
import ipaddress
import json
import re
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from batch_identity import batch_identity_from_payload
from job_scheduler import media_worker_running, media_worker_slot_busy

RESUME_STATE_FILENAME = "resume-jobs.json"
RESUME_SCHEMA_VERSION = 1
MAX_RESUME_JOBS = 25
PERSIST_PROGRESS_INTERVAL_SECONDS = 2.0
_RESUME_LOCK = threading.RLock()
_RECOVERABLE_STATES = {"running", "pausing", "paused", "interrupted"}
_ACTIONABLE_RECOVERY_STATES = {"paused", "interrupted"}
_TERMINAL_TITLES = {"Completed", "Cancelled", "Download failed", "Partial output",
                    "Archive skipped", "No output produced", "Paused"}
PAUSE_STORAGE_ERROR = "无法保存暂停恢复记录；当前下载仍在继续，请检查本机存储后重试。"
RECOVERY_STORAGE_WARNING = "最终恢复状态未能保存；已保留原恢复记录，可重新开始，请检查本机存储。"
RECOVERY_UNCONFIRMED_WARNING = "下载已停止，但无法确认恢复记录；请检查本机存储，不能保证继续该任务。"
RECOVERY_READ_WARNING = "本机恢复记录暂不可读或不完整；原记录未被覆盖。"


def _record_version(record: dict[str, Any]) -> tuple[str, str]:
    # Full cleaned-record version, not merely second-granularity timestamps.
    # This private in-memory proof is never persisted or exposed by status.
    digest = hashlib.sha256(json.dumps(record, ensure_ascii=True, sort_keys=True,
                                      separators=(",", ":")).encode("utf-8")).hexdigest()
    return str(record.get("id") or ""), digest


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _safe_host(source_url: object) -> str:
    try:
        return (urlparse(str(source_url or "")).hostname or "").lower()[:160]
    except ValueError:
        return ""


def _valid_dormant_source(value: object) -> bool:
    """Local URL structure only; never grant permission to resolve or connect."""
    if not isinstance(value, str) or not value.strip():
        return False
    if any(ord(char) < 32 or ord(char) == 127 for char in value):
        return False
    try:
        parsed = urlparse(value.strip())
        host = (parsed.hostname or "").lower()
        _ = parsed.port  # Reject malformed/out-of-range ports.
        if (
            parsed.scheme.lower() not in {"http", "https"}
            or not host
            or parsed.username is not None
            or parsed.password is not None
            or "%" in host
            or "\\" in parsed.netloc
            or any(char.isspace() for char in host)
        ):
            return False
        host = host.removesuffix(".")
        try:
            return bool(ipaddress.ip_address(host).is_global)
        except ValueError:
            pass
        # Check Unicode domains without resolution. Known local names and
        # noncanonical numeric addresses must not be mistaken for domains.
        host = host.encode("idna").decode("ascii").lower().removesuffix(".")
        if host == "localhost" or host.endswith((".localhost", ".local")):
            return False
        try:
            return bool(ipaddress.ip_address(host).is_global)
        except ValueError:
            pass
        if re.fullmatch(r"(?:0x[0-9a-f]+|[0-9]+)(?:\.(?:0x[0-9a-f]+|[0-9]+))*", host):
            return False
        # Retain unusual but syntactically usable DNS labels as dormant
        # records, including underscore labels already admitted in the past.
        # Current DNS/public-address checks still decide execution.
        return len(host) <= 253 and all(
            re.fullmatch(r"[a-z0-9_-]{1,63}", label) for label in host.split(".")
        )
    except (ValueError, UnicodeError):
        return False


def _bounded_text(value: object, limit: int) -> str:
    return " ".join(str(value or "").split()).strip()[:limit]


def _bounded_progress(value: object) -> float:
    try:
        return max(0.0, min(100.0, float(value or 0.0)))
    except (TypeError, ValueError):
        return 0.0


class ResumeStateStore:
    """Atomic local persistence for resumable media jobs.

    The full source URL is intentionally kept only inside this local state file:
    signed URLs and stable identity query parameters may be required to resume a
    job after restart. `public_records()` never returns the payload or source URL,
    so Bridge status and diagnostics do not accidentally expose those values.
    """

    def __init__(self, engine_module) -> None:
        self.engine_module = engine_module
        state_dir = runtime_state_dir(engine_module)
        state_dir.mkdir(parents=True, exist_ok=True)
        self.path = state_dir / RESUME_STATE_FILENAME
        # Only the startup recovery pass may establish this fallback for
        # stale running/pausing records. No opportunistic conversion of
        # non-active records during an ordinary live session.
        self._startup_interrupted: dict[str, tuple[str, str]] = {}
        self.read_error = False

    def _clean_record(self, value: object, *, reading: bool = False) -> dict[str, Any] | None:
        if not isinstance(value, dict):
            return None
        job_id = _bounded_text(value.get("id"), 64)
        state = str(value.get("state") or "").strip().lower()
        payload = value.get("payload")
        if not job_id or state not in _RECOVERABLE_STATES or not isinstance(payload, dict):
            return None
        # The on-disk object is a dormant recovery record, not an admitted
        # Job. A status/list refresh or progress save must not resolve every
        # recorded domain under the persistence lock, or depend on today's
        # network/profile settings. Preserve the complete wrapper payload.
        # The explicit resume action below parses the *selected* original
        # payload with the installed engine and its full public-URL policy.
        if not _valid_dormant_source(payload.get("sourceUrl")):
            return None

        source_url = str(payload.get("sourceUrl") or "")
        try:
            batch_id, batch_index, batch_size = batch_identity_from_payload(payload)
        except OverflowError:
            # A manually damaged non-finite batch index must not break all
            # other recovery records or make a status refresh fail.
            return None
        # An old record without timestamps has a stable missing-time
        # meaning when read. Do not fabricate a new version each second;
        # real new/upserted records still receive actual timestamps.
        created_at = _bounded_text(value.get("createdAt"), 40) or ("" if reading else _utc_now())
        updated_at = _bounded_text(value.get("updatedAt"), 40) or created_at
        resume_mode = str(value.get("resumeMode") or "continue").strip().lower()
        if resume_mode not in {"continue", "restart"}:
            resume_mode = "continue"
        return {
            "id": job_id,
            "state": state,
            "createdAt": created_at,
            "updatedAt": updated_at,
            "payload": dict(payload),
            "sourceHost": _safe_host(source_url),
            "label": _bounded_text(value.get("label"), 180) or _safe_host(source_url) or "Download",
            "videoQuality": _bounded_text(value.get("videoQuality"), 40),
            "batchId": batch_id,
            "batchIndex": batch_index,
            "batchSize": batch_size,
            "progress": _bounded_progress(value.get("progress")),
            "downloaded": _bounded_text(value.get("downloaded"), 80),
            "resumeMode": resume_mode,
            "queueWasPaused": bool(value.get("queueWasPaused", False)),
        }

    def _read_unlocked(self, *, strict: bool = False) -> list[dict[str, Any]]:
        self.read_error = False
        def unavailable():
            self.read_error = True
            if strict:
                # Mutations must not overwrite an unreadable/invalid file
                # with an invented empty list. No path or payload in the
                # exception returned to a caller.
                raise OSError("Recovery state unavailable") from None
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return []
        except (OSError, ValueError, TypeError):
            unavailable()
            return []
        values = raw.get("jobs") if isinstance(raw, dict) else raw
        if not isinstance(values, list):
            unavailable()
            return []
        records: list[dict[str, Any]] = []
        seen = set()
        ambiguous = set()
        for value in values[:MAX_RESUME_JOBS]:
            cleaned = self._clean_record(value, reading=True)
            if cleaned is not None:
                job_id = cleaned["id"]
                if job_id in seen:
                    unavailable()
                    ambiguous.add(job_id)
                    continue
                seen.add(job_id)
                records.append(cleaned)
            else:
                unavailable()
        return [r for r in records if r["id"] not in ambiguous]

    def _write_unlocked(self, records: list[dict[str, Any]]) -> None:
        payload = {
            "schemaVersion": RESUME_SCHEMA_VERSION,
            "updatedAt": _utc_now(),
            "jobs": records[:MAX_RESUME_JOBS],
        }
        temporary = self.path.with_suffix(".tmp")
        temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        temporary.replace(self.path)

    def recover_after_restart(self) -> list[dict[str, Any]]:
        """Turn stale active records into user-resumable interrupted records."""
        with _RESUME_LOCK:
            self._startup_interrupted.clear()
            try:
                old = self._read_unlocked(strict=True)
            except OSError:
                # A corrupt/unreadable existing state is not an empty state
                # and must never be rewritten by startup conversion.
                return []
            records = [dict(record) for record in old]
            changed = {}
            now = _utc_now()
            for record in records:
                if record["state"] in {"running", "pausing"}:
                    changed[record["id"]] = _record_version(record)
                    record["state"] = "interrupted"
                    record["updatedAt"] = now
            self._startup_interrupted.clear()
            if changed:
                try:
                    self._write_unlocked(records)
                except OSError:
                    # Startup must not fail merely because the *status*
                    # rewrite is unavailable. Keep the actual old content;
                    # public projection can offer only these exact records
                    # with an explicit storage warning, not fake a commit.
                    self._startup_interrupted.update(changed)
                    return [dict(record) for record in old]
            return [dict(record) for record in records]

    def records(self) -> list[dict[str, Any]]:
        with _RESUME_LOCK:
            return [dict(record) for record in self._read_unlocked()]

    def get(self, job_id: str) -> dict[str, Any] | None:
        wanted = str(job_id or "")
        with _RESUME_LOCK:
            return next((dict(record) for record in self._read_unlocked() if record["id"] == wanted), None)

    def upsert(self, record: dict[str, Any]) -> dict[str, Any] | None:
        cleaned = self._clean_record(record)
        if cleaned is None:
            return None
        cleaned["updatedAt"] = _utc_now()
        with _RESUME_LOCK:
            records = self._read_unlocked(strict=True)
            previous = next((item for item in records if item["id"] == cleaned["id"]), None)
            if previous and not cleaned.get("createdAt"):
                cleaned["createdAt"] = previous.get("createdAt") or _utc_now()
            records = [item for item in records if item["id"] != cleaned["id"]]
            records.insert(0, cleaned)
            self._write_unlocked(records)
            self._startup_interrupted.pop(cleaned["id"], None)
        return dict(cleaned)

    def remove(self, job_id: str) -> bool:
        wanted = str(job_id or "")
        if not wanted:
            return False
        with _RESUME_LOCK:
            records = self._read_unlocked(strict=True)
            remaining = [record for record in records if record["id"] != wanted]
            if len(remaining) == len(records):
                return False
            self._write_unlocked(remaining)
            self._startup_interrupted.pop(wanted, None)
            return True

    def _recovery_projection(self, record, *, interrupted_receipts=None, active_id="", excluded_ids=()):
        job_id = record["id"]
        if job_id in excluded_ids:
            return None, False
        startup = self._startup_interrupted.get(job_id)
        paused = (interrupted_receipts or {}).get(job_id) if record["state"] in {"pausing", "running"} else None
        interrupted = False
        if job_id != active_id and (startup or paused):
            version = _record_version(record)
            interrupted = version == startup or version == paused
        return ("interrupted" if interrupted else record["state"]), interrupted

    def public_records(self, *, interrupted_receipts=None, active_id: str = "", excluded_ids=()) -> list[dict[str, Any]]:
        result: list[dict[str, Any]] = []
        excluded = set(excluded_ids)
        for record in self.records():
            job_id = record["id"]
            state, interrupted = self._recovery_projection(record, interrupted_receipts=interrupted_receipts,
                                                           active_id=active_id, excluded_ids=excluded)
            if state is None:
                continue
            result.append(
                {
                    "id": job_id,
                    "state": state,
                    **({"recoveryStorageWarning": RECOVERY_STORAGE_WARNING} if interrupted else {}),
                    "createdAt": record["createdAt"],
                    "updatedAt": record["updatedAt"],
                    "sourceHost": record["sourceHost"],
                    "label": record["label"],
                    "videoQuality": record["videoQuality"],
                    "batchId": record.get("batchId"),
                    "batchIndex": int(record.get("batchIndex") or 0),
                    "batchSize": int(record.get("batchSize") or 0),
                    "progress": record["progress"],
                    "downloaded": record["downloaded"],
                    # The on-disk mode records the policy at capture time.
                    # Current guarded media jobs never reuse unverified partials.
                    # Project the current conservative capability without
                    # mutating the stored recovery record or its source payload.
                    "resumeMode": (
                        "restart"
                        if getattr(self.engine_module, "_galaxy_native_media_output_guard", False)
                        else record["resumeMode"]
                    ),
                }
            )
        return result


def _resume_mode(engine_module, job: Any) -> str:
    try:
        if engine_module.is_wechat_channels_url(str(getattr(job, "source_url", "") or "")):
            # The custom WeChat downloader does not yet expose byte-range resume.
            return "restart"
    except Exception:
        pass
    # The guarded native media backend deliberately starts a new isolated
    # attempt rather than importing an unverified old partial file.
    if getattr(engine_module, "_galaxy_native_media_output_guard", False):
        return "restart"
    return "continue"


def _record_for_window(window, engine_module, state: str) -> dict[str, Any] | None:
    job = getattr(window, "job", None)
    job_id = str(getattr(window, "_active_resume_job_id", "") or "")
    if job is None or not job_id:
        return None
    try:
        payload = dict(engine_module.job_to_payload(job))
    except Exception:
        return None
    progress = 0.0
    downloaded = ""
    try:
        progress = float(window.percent_var.get() or 0.0)
    except Exception:
        pass
    try:
        downloaded = str(window.size_var.get() or "")
    except Exception:
        pass
    source_host = _safe_host(payload.get("sourceUrl"))
    return {
        "id": job_id,
        "state": state,
        "createdAt": str(getattr(window, "_active_resume_created_at", "") or _utc_now()),
        "updatedAt": _utc_now(),
        "payload": payload,
        "sourceHost": source_host,
        "label": source_host or "Download",
        "videoQuality": str(getattr(job, "video_quality", "") or ""),
        "progress": progress,
        "downloaded": downloaded,
        "resumeMode": _resume_mode(engine_module, job),
        "queueWasPaused": bool(getattr(window, "_resume_queue_was_paused", False)),
    }


def install_pause_resume_policy(engine_module):
    """Add persistent active-job pause/restart recovery without changing yt-dlp semantics.

    Pause is implemented as a resumable stop, not an OS process suspension. The
    downloader is asked to stop at its normal cancellation boundary, `.part` and
    fragment files are preserved, and the same Job is later rerun. yt-dlp already
    uses `--continue` / `continuedl=True`, so supported HTTP/HLS sources resume at
    their nearest available checkpoint instead of pretending a sleeping process
    can survive reboot.
    """
    window_cls = engine_module.EngineWindow
    if getattr(window_cls, "_galaxy_pause_resume_installed", False):
        return window_cls

    original_init = window_cls.__init__
    original_bridge_status = window_cls.bridge_status
    original_start_job = window_cls.start_job
    original_run_job = window_cls._run_job
    original_set_status = window_cls.set_status
    original_update_bridge = window_cls._update_bridge
    original_cancel = window_cls.cancel

    def init(window, job) -> None:
        window.pause_event = threading.Event()
        window._resume_store = ResumeStateStore(engine_module)
        window._resume_store.recover_after_restart()
        window._active_resume_job_id = ""
        window._active_resume_created_at = ""
        window._resume_queue_was_paused = False
        window._pause_queue_holder_id = ""
        window._resume_last_persist_at = 0.0
        window._resume_pause_commit = None
        window._resume_current_record_version = None
        window._resume_pause_error = None
        window._resume_interrupted_records = {}
        window._resume_terminal_pending = {}
        window._resume_worker_thread = None
        window._resume_terminal = None
        original_init(window, job)

        if job is None:
            recoverable = [r for r in window._resume_store.public_records()
                           if r["state"] in _ACTIONABLE_RECOVERY_STATES]
            if recoverable:
                count = len(recoverable)
                message = f"{count} 个未完成任务可以从任务中心继续。"
                if window._resume_store.read_error:
                    message += RECOVERY_READ_WARNING
                window.set_status("Paused", message)
            elif window._resume_store.read_error:
                window.set_status("Ready", RECOVERY_READ_WARNING)

    def pause_storage_error(window) -> str:
        error = getattr(window, "_resume_pause_error", None)
        if (error and error[0] == getattr(window, "_active_resume_job_id", "")
                and bool(getattr(window, "running", False))):
            return PAUSE_STORAGE_ERROR
        return ""

    def retry_terminal_resume_cleanup(window) -> None:
        # Best-effort cleanup on a later explicit start/exit, never on a
        # status poll. A known terminal ID whose removal failed must not
        # become a resumable job again in this live session.
        pending = window._resume_terminal_pending
        if not pending:
            return
        with _RESUME_LOCK:
            try:
                records = {r["id"]: r for r in window._resume_store._read_unlocked(strict=True)}
            except OSError:
                return
            for job_id, version in tuple(pending.items()):
                record = records.get(job_id)
                if record is None:
                    pending.pop(job_id, None)
                    continue
                if version is None or _record_version(record) != version:
                    # An unreadable or different durable revision is not
                    # ours to erase automatically, even under the same ID.
                    continue
                try:
                    if window._resume_store.remove(job_id):
                        pending.pop(job_id, None)
                except OSError:
                    pass

    def public_resume_snapshot(window) -> tuple[list[dict[str, Any]], bool]:
        # Read and its completeness belong to the same snapshot, not a
        # mutable flag from some later concurrent poll.
        with _RESUME_LOCK:
            active_id = str(getattr(window, "_active_resume_job_id", "") or "")
            # A finalizer can clear its ID before releasing its slot. Wait
            # for release, or an explicitly different subsequent run.
            available = not media_worker_slot_busy(window) or bool(active_id)
            records = window._resume_store.public_records(
                interrupted_receipts=dict(window._resume_interrupted_records) if available else {},
                active_id=active_id, excluded_ids=tuple(window._resume_terminal_pending))
            return records, window._resume_store.read_error

    def public_resume_jobs(window) -> list[dict[str, Any]]:
        return public_resume_snapshot(window)[0]

    def bridge_status(window) -> dict[str, Any]:
        payload = original_bridge_status(window)
        records, read_error = public_resume_snapshot(window)
        payload["activeJobId"] = str(getattr(window, "_active_resume_job_id", "") or "") or None
        payload["resumeJobCount"] = len(records)
        payload["resumeJobs"] = records
        payload["canPause"] = close_pause_state(window) == "active"
        payload["canResume"] = (not media_worker_slot_busy(window) and not read_error
                                and any(r["state"] in _ACTIONABLE_RECOVERY_STATES for r in records))
        payload["pauseStorageError"] = pause_storage_error(window)
        payload["resumeStorageWarning"] = RECOVERY_READ_WARNING if read_error else ""
        return payload

    def persist(window, state: str, *, force: bool = False) -> bool:
        job_id = str(getattr(window, "_active_resume_job_id", "") or "")
        job = getattr(window, "job", None)
        if not job_id or job is None:
            return False
        now = time.monotonic()
        if not force and state == "running" and now - float(getattr(window, "_resume_last_persist_at", 0.0)) < PERSIST_PROGRESS_INTERVAL_SECONDS:
            return False
        # Snapshot Tk variables outside the storage/intent lock, especially
        # when the progress hook runs in a worker thread. Recheck ownership
        # at the write boundary so an old progress snapshot cannot overwrite
        # a newly committed pause or a different job.
        record = _record_for_window(window, engine_module, state)
        if record is None:
            return False
        with _RESUME_LOCK:
            if (record["id"] != job_id or getattr(window, "_active_resume_job_id", "") != job_id
                    or getattr(window, "job", None) is not job
                    or (state == "running" and (window.pause_event.is_set()
                        or (window._resume_terminal and window._resume_terminal[0] == job_id)))):
                return False
            saved = window._resume_store.upsert(record)
            if not saved or saved.get("id") != job_id or saved.get("state") != state:
                return False
            window._resume_last_persist_at = now
            window._resume_current_record_version = _record_version(saved)
            return True

    def update_bridge(window, **changes: Any) -> None:
        original_update_bridge(window, **changes)
        if "progress" in changes and bool(getattr(window, "running", False)) and not window.pause_event.is_set():
            try:
                persist(window, "running")
            except Exception:
                # Resume state must never change download success/failure semantics.
                pass

    def set_status(window, title: str, detail: str | None = None) -> None:
        mapped_title = title
        mapped_detail = detail
        with _RESUME_LOCK:
            if window.pause_event.is_set():
                if title == "Cancelling":
                    mapped_title = "Pausing"
                    mapped_detail = detail or "Stopping at a resumable download checkpoint"
                elif title == "Cancelled":
                    mapped_title = "Paused"
                    mapped_detail = (
                        "下载已暂停；独立暂存已保留。继续时安全重新下载，不自动拼接旧分片。"
                        if getattr(engine_module, "_galaxy_native_media_output_guard", False)
                        else "下载已暂停；临时分片保留在本机，可稍后继续。"
                    )
            job_id = str(getattr(window, "_active_resume_job_id", "") or "")
            if (job_id and title in _TERMINAL_TITLES
                    and getattr(window, "_resume_worker_thread", None) == threading.get_ident()):
                # Linearize an actual worker's terminal choice with Pause
                # admission. A natural completion (including partial/archive
                # outcomes) must not be relabelled as an accepted pause.
                window._resume_terminal = (job_id, mapped_title)
        # Never hold the intent/storage lock while a worker calls Tk.
        original_set_status(window, mapped_title, mapped_detail)
        if mapped_title == "Pausing":
            original_update_bridge(window, state="pausing", busy=True)
        elif mapped_title == "Paused":
            original_update_bridge(window, state="paused", busy=False)

    def remember_failed_resume(window, job_id: str, proof) -> None:
        if not proof or proof[0] != job_id or media_worker_running(window):
            return
        with _RESUME_LOCK:
            durable = window._resume_store.get(job_id)
            if durable and durable.get("state") == "running" and _record_version(durable) == proof:
                # This is a known failed explicit resume, not a general
                # conversion of unrelated dormant running records.
                window._resume_interrupted_records[job_id] = _record_version(durable)

    def start_job(window) -> None:
        if not getattr(window, "job", None) or media_worker_running(window):
            return
        retry_terminal_resume_cleanup(window)
        new_record = not bool(getattr(window, "_active_resume_job_id", ""))
        if new_record:
            window._resume_current_record_version = None
            window._active_resume_job_id = uuid.uuid4().hex
            window._active_resume_created_at = _utc_now()
            window._resume_queue_was_paused = bool(getattr(window, "queue_paused", False))
        window.pause_event.clear()
        window._resume_pause_error = None
        window._resume_pause_commit = None
        try:
            persist(window, "running", force=True)
        except Exception:
            pass
        try:
            original_start_job(window)
        except Exception:
            # The base worker could not take ownership. Avoid a ghost running
            # record when the queue retains a not-yet-started item. For an
            # explicit resume, retain its checkpoint instead.
            if not media_worker_running(window):
                failed_id = str(getattr(window, "_active_resume_job_id", "") or "")
                if not new_record:
                    window._pause_queue_holder_id = failed_id
                    window.queue_paused = True
                proof = window._resume_current_record_version
                try:
                    if new_record:
                        window._resume_store.remove(failed_id)
                    elif not persist(window, "interrupted", force=True):
                        remember_failed_resume(window, failed_id, proof)
                except Exception:
                    if not new_record:
                        remember_failed_resume(window, failed_id, proof)
                window._resume_current_record_version = None
                window._active_resume_job_id = ""
                window._active_resume_created_at = ""
                window._resume_last_persist_at = 0.0
                if new_record:
                    original_update_bridge(window, busy=False, state="failed", status="Download failed")
                else:
                    original_update_bridge(window, busy=False, state="paused", status="Paused")
            raise

    def run_job(window) -> None:
        job_id = str(getattr(window, "_active_resume_job_id", "") or "")
        with _RESUME_LOCK:
            window._resume_worker_thread = threading.get_ident()
            window._resume_terminal = None
        try:
            original_run_job(window)
        finally:
            paused_record = None
            if window.pause_event.is_set():
                # This may read Tk variables; do so before taking the lock.
                try:
                    paused_record = _record_for_window(window, engine_module, "paused")
                except Exception:
                    pass
            warning = None
            with _RESUME_LOCK:
                try:
                    real_pause = bool(job_id and window.pause_event.is_set()
                                      and window._resume_terminal == (job_id, "Paused")
                                      and window._resume_pause_commit
                                      and window._resume_pause_commit[0] == job_id)
                    if real_pause:
                        try:
                            saved = window._resume_store.upsert(paused_record) if paused_record else None
                            if not saved or saved.get("id") != job_id or saved.get("state") != "paused":
                                raise OSError("Recovery state not committed")
                        except Exception:
                            durable = window._resume_store.get(job_id)
                            if (durable and durable.get("state") == "pausing"
                                    and _record_version(durable) == window._resume_pause_commit):
                                window._resume_interrupted_records[job_id] = _record_version(durable)
                                warning = ("Paused", "paused", RECOVERY_STORAGE_WARNING)
                            else:
                                # The worker has really stopped but no usable
                                # durable record can be confirmed.
                                # Retain the exact already-committed proof
                                # privately. A later successful read may
                                # establish that original record again; no
                                # recovery is promised while it cannot be
                                # confirmed, and no queue hold is retained.
                                window._resume_interrupted_records[job_id] = window._resume_pause_commit
                                warning = ("Cancelled", "cancelled", RECOVERY_UNCONFIRMED_WARNING)
                                restore_queue_after_pause(window, job_id, start_if_idle=False)
                        else:
                            window._resume_interrupted_records.pop(job_id, None)
                    elif job_id:
                        # Natural success/failure, or explicit Cancel racing
                        # with Pause: preserve the actual terminal outcome.
                        if window.pause_event.is_set():
                            restore_queue_after_pause(window, job_id, start_if_idle=False)
                        window._resume_interrupted_records.pop(job_id, None)
                        try:
                            window._resume_store.remove(job_id)
                        except Exception:
                            stale = window._resume_store.get(job_id)
                            window._resume_terminal_pending[job_id] = _record_version(stale) if stale else None
                except Exception:
                    pass
                window._active_resume_job_id = ""
                window._active_resume_created_at = ""
                window._resume_last_persist_at = 0.0
                window._resume_pause_commit = None
                window._resume_current_record_version = None
                window._resume_pause_error = None
                window._resume_worker_thread = None
                window._resume_terminal = None
                window.pause_event.clear()
            if warning:
                # The worker still owns its outer slot; use the normal
                # status path outside the lock, then the exact bridge state.
                title, state, detail = warning
                try:
                    original_set_status(window, title, detail)
                except Exception:
                    pass
                try:
                    original_update_bridge(window, state=state, status=title, detail=detail, busy=False)
                except Exception:
                    pass

    def restore_queue_after_pause(window, job_id: str, *, start_if_idle: bool) -> bool:
        """Release only the temporary queue hold created by this paused job."""
        holder = str(getattr(window, "_pause_queue_holder_id", "") or "")
        if not holder or holder != str(job_id or ""):
            return False
        window.queue_paused = bool(getattr(window, "_resume_queue_was_paused", False))
        window._pause_queue_holder_id = ""
        if start_if_idle and not window.queue_paused and not media_worker_slot_busy(window):
            starter = getattr(window, "_start_next_queued_job", None)
            if callable(starter):
                starter()
        return True


    def pause_active_job(window) -> bool:
        window._resume_pause_error = None
        if not bool(getattr(window, "running", False)) or window.pause_event.is_set():
            return False
        job_id = str(getattr(window, "_active_resume_job_id", "") or "")
        job = getattr(window, "job", None)
        was_paused = bool(getattr(window, "queue_paused", False))
        try:
            record = _record_for_window(window, engine_module, "pausing")
        except Exception:
            record = None
        if record is not None:
            record["queueWasPaused"] = was_paused
        with _RESUME_LOCK:
            def still_active():
                terminal = getattr(window, "_resume_terminal", None)
                return (bool(getattr(window, "running", False)) and not window.pause_event.is_set()
                        and getattr(window, "_active_resume_job_id", "") == job_id
                        and getattr(window, "job", None) is job
                        and not (terminal and terminal[0] == job_id))
            if not still_active():
                return False
            try:
                saved = window._resume_store.upsert(record) if record else None
                if not job_id or not saved or saved.get("id") != job_id or saved.get("state") != "pausing":
                    raise OSError("Pause state not committed")
            except Exception:
                # No pause/cancel event, queue preference or holder has been
                # touched. The actual transfer and any independent queue
                # pause keep running exactly as before.
                if still_active():
                    window._resume_pause_error = (job_id, PAUSE_STORAGE_ERROR)
                return False
            if not still_active():
                # The existing worker finalizer owns cleanup of this ID.
                return False
            window._resume_pause_commit = _record_version(saved)
            window._resume_current_record_version = window._resume_pause_commit
            window._resume_last_persist_at = time.monotonic()
            window._resume_queue_was_paused = was_paused
            window._pause_queue_holder_id = job_id
            window.queue_paused = True
            window.pause_event.set()
            window.cancel_event.set()
            # Publish the authoritative bridge transition in the same
            # intent boundary. A real worker terminal then wins normally.
            # Do not call any Tk variable/after while the lock is held.
            message = "正在保留临时文件并停止到可恢复检查点…"
            original_update_bridge(window, state="pausing", status="Pausing", detail=message,
                                   busy=True, progressScope="job", progressDeterminate=False)
        try:
            if (getattr(window, "_active_resume_job_id", "") == job_id and window.pause_event.is_set()
                    and not window._resume_terminal):
                # Admission runs on the Tk owner thread. A worker terminal
                # that wins this gap still owns the bridge and schedules
                # its own later Tk display; this never rewrites that state.
                window.status_var.set("Pausing")
                window.detail_var.set(message)
        except Exception:
            pass
        return True

    def pause_for_exit(window) -> bool:
        return pause_active_job(window)

    def close_pause_state(window) -> str:
        with _RESUME_LOCK:
            job_id = str(getattr(window, "_active_resume_job_id", "") or "")
            terminal = getattr(window, "_resume_terminal", None)
            committed = getattr(window, "_resume_pause_commit", None)
            if (job_id and ((terminal and terminal[0] == job_id)
                            or (window.pause_event.is_set() and committed and committed[0] == job_id))):
                return "settling"
            if not bool(getattr(window, "running", False)):
                return "settling" if media_worker_slot_busy(window) else "idle"
            return "active"

    def resume_job(window, job_id: str | None = None) -> bool:
        if media_worker_slot_busy(window):
            return False
        store = window._resume_store
        def eligible(record):
            state, _warning = store._recovery_projection(
                record, interrupted_receipts=window._resume_interrupted_records,
                active_id=getattr(window, "_active_resume_job_id", ""),
                excluded_ids=window._resume_terminal_pending)
            return state in _ACTIONABLE_RECOVERY_STATES
        with _RESUME_LOCK:
            records = [r for r in store.records() if eligible(r)]
            if store.read_error or not records:
                return False
        selected = None
        if job_id:
            selected = next((record for record in records if record["id"] == str(job_id)), None)
        else:
            selected = records[0]
        if selected is None:
            return False
        try:
            job = engine_module.job_from_payload(dict(selected["payload"]))
        except Exception:
            return False

        if media_worker_slot_busy(window):
            return False
        version = _record_version(selected)
        committed_version = None
        window._galaxy_dispatch_reserved = True
        try:
            # Recheck the exact full raw record after explicit admission.
            # Commit running first; an unavailable store or changed record
            # cannot consume the old hold, clear events or substitute a job.
            try:
                with _RESUME_LOCK:
                    current = next((r for r in store._read_unlocked(strict=True)
                                    if r["id"] == selected["id"]), None)
                    if current is None or _record_version(current) != version or not eligible(current):
                        return False
                    saved = store.upsert(dict(selected, state="running"))
                    if not saved or saved.get("id") != selected["id"] or saved.get("state") != "running":
                        return False
                    committed_version = _record_version(saved)
            except Exception:
                return False
            window._resume_current_record_version = committed_version
            window.job = job
            window._active_resume_job_id = str(selected["id"])
            window._active_resume_created_at = str(selected.get("createdAt") or _utc_now())
            window._resume_queue_was_paused = bool(selected.get("queueWasPaused", False))
            if not restore_queue_after_pause(window, str(selected["id"]), start_if_idle=False):
                # After an application restart there is no in-memory queue hold to
                # release, but preserve the recorded queue preference for the new run.
                window.queue_paused = window._resume_queue_was_paused
            window.cancel_event.clear()
            window.pause_event.clear()
            window.deiconify()
            window.lift()
            try:
                window.focus_force()
            except Exception:
                pass
            original_set_status(window, "Resuming", "正在从本机保留的下载检查点继续…")
            original_update_bridge(window, state="resuming", busy=True)
            start_job(window)
            window._resume_interrupted_records.pop(str(selected["id"]), None)
            return True
        except Exception:
            # Preparation may fail before start_job even runs (e.g. the
            # state write or window activation). Keep the original resume
            # identity and prevent other jobs from stealing the hold.
            if not media_worker_running(window):
                window.queue_paused = True
                window._pause_queue_holder_id = str(selected["id"])
                selected["state"] = "interrupted"
                proof = (window._resume_current_record_version
                         or window._resume_interrupted_records.get(str(selected["id"]))
                         or committed_version)
                try:
                    saved = window._resume_store.upsert(selected)
                    if not saved or saved.get("id") != selected["id"] or saved.get("state") != "interrupted":
                        raise OSError("Recovery state not committed")
                    window._resume_interrupted_records.pop(str(selected["id"]), None)
                except Exception:
                    remember_failed_resume(window, str(selected["id"]), proof)
                window._resume_current_record_version = None
                window._active_resume_job_id = ""
                window._active_resume_created_at = ""
                window._resume_last_persist_at = 0.0
                original_update_bridge(window, busy=False, state="paused", status="Paused")
            return False
        finally:
            window._galaxy_dispatch_reserved = False

    def discard_resume_job(window, job_id: str) -> bool:
        wanted = str(job_id or "")
        if wanted == str(getattr(window, "_active_resume_job_id", "") or "") and media_worker_slot_busy(window):
            return False
        try:
            removed = window._resume_store.remove(wanted)
        except OSError:
            return False
        if removed:
            window._resume_interrupted_records.pop(wanted, None)
            window._resume_terminal_pending.pop(wanted, None)
            restore_queue_after_pause(window, wanted, start_if_idle=True)
        return removed

    def cancel(window) -> None:
        # Explicit Cancel means "do not offer this job for restart recovery".
        with _RESUME_LOCK:
            if window.pause_event.is_set():
                restore_queue_after_pause(
                    window,
                    str(getattr(window, "_active_resume_job_id", "") or ""),
                    start_if_idle=False,
                )
            window.pause_event.clear()
        original_cancel(window)

    window_cls.__init__ = init
    window_cls.bridge_status = bridge_status
    window_cls._update_bridge = update_bridge
    window_cls.set_status = set_status
    window_cls.start_job = start_job
    window_cls._run_job = run_job
    window_cls.pause_active_job = pause_active_job
    window_cls.pause_storage_error = pause_storage_error
    window_cls.retry_terminal_resume_cleanup = retry_terminal_resume_cleanup
    window_cls.pause_for_exit = pause_for_exit
    window_cls.close_pause_state = close_pause_state
    window_cls.resume_job = resume_job
    window_cls.discard_resume_job = discard_resume_job
    window_cls.get_resume_jobs = public_resume_jobs
    window_cls.get_resume_state_snapshot = public_resume_snapshot
    window_cls.cancel = cancel
    window_cls._galaxy_pause_resume_installed = True
    engine_module._galaxy_pause_resume_installed = True
    return window_cls


def run_pause_resume_self_test() -> None:
    """Exercise persistence plus the full pause -> resume -> cancel lifecycle.

    This intentionally uses a tiny fake EngineWindow so the same assertions run
    inside source and packaged ``--self-test`` without performing network I/O or
    creating a Tk window.
    """
    import tempfile
    from dataclasses import dataclass

    class Value:
        def __init__(self, value: object) -> None:
            self.value = value

        def get(self):
            return self.value

        def set(self, value: object) -> None:
            self.value = value

    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)

        @dataclass(frozen=True)
        class FakeJob:
            source_url: str
            video_quality: str = "best"

        class FakeWindow:
            def __init__(self, job: FakeJob | None) -> None:
                self.job = job
                self.cancel_event = threading.Event()
                self.running = False
                self.queue_paused = False
                self.percent_var = Value(0.0)
                self.size_var = Value("—")
                self.status_var = Value("Ready")
                self.detail_var = Value("Waiting")
                self._snapshot: dict[str, Any] = {
                    "state": "ready",
                    "status": "Ready",
                    "detail": "Waiting",
                    "busy": False,
                    "progress": 0.0,
                }
                self.deiconified = False
                self.started_next = 0

            def bridge_status(self) -> dict[str, Any]:
                return dict(self._snapshot)

            def _update_bridge(self, **changes: Any) -> None:
                self._snapshot.update(changes)

            def set_status(self, title: str, detail: str | None = None) -> None:
                self.status_var.set(title)
                if detail is not None:
                    self.detail_var.set(detail)
                state = {
                    "Ready": "ready",
                    "Starting": "starting",
                    "Completed": "completed",
                    "Cancelling": "cancelling",
                    "Cancelled": "cancelled",
                    "Download failed": "failed",
                }.get(title, "working" if self.running else "ready")
                self._update_bridge(
                    state=state,
                    status=title,
                    detail=self.detail_var.get(),
                    busy=self.running,
                )

            def start_job(self) -> None:
                if self.job is None or self.running:
                    return
                self.running = True
                self.cancel_event.clear()
                self.set_status("Starting", self.job.source_url)
                self._update_bridge(busy=True)

            def _run_job(self) -> None:
                if self.cancel_event.is_set():
                    self.set_status("Cancelled", "The local download was cancelled")
                else:
                    self.percent_var.set(100.0)
                    self._update_bridge(progress=100.0)
                    self.set_status("Completed", "Finished")
                self.running = False
                self._update_bridge(busy=False)

            def cancel(self) -> None:
                if not self.running:
                    return
                self.cancel_event.set()
                self.set_status("Cancelling", "Stopping")

            def deiconify(self) -> None:
                self.deiconified = True

            def lift(self) -> None:
                return

            def focus_force(self) -> None:
                return

            def _start_next_queued_job(self) -> None:
                if not self.running and not self.queue_paused:
                    self.started_next += 1

        class FakeEngine:
            EngineWindow = FakeWindow

            @staticmethod
            def app_dir() -> Path:
                return root

            @staticmethod
            def job_to_payload(job: FakeJob) -> dict[str, Any]:
                return {
                    "sourceUrl": job.source_url,
                    "videoQuality": job.video_quality,
                }

            @staticmethod
            def job_from_payload(payload: dict[str, Any]) -> FakeJob:
                source = str(payload.get("sourceUrl") or "")
                if not source.startswith(("http://", "https://")):
                    raise ValueError("bad source")
                return FakeJob(source, str(payload.get("videoQuality") or "best"))

            @staticmethod
            def is_wechat_channels_url(source_url: str) -> bool:
                return "channels.weixin.qq.com" in source_url or "weixin.qq.com/sph/" in source_url

        # First validate stale-record recovery and public privacy boundaries.
        store = ResumeStateStore(FakeEngine)
        record = store.upsert(
            {
                "id": "abc123",
                "state": "running",
                "payload": {
                    "sourceUrl": "https://example.com/watch/123?token=local-only",
                    "videoQuality": "1080",
                },
                "progress": 43.25,
                "downloaded": "430 MB / 1.0 GB",
                "resumeMode": "continue",
                "queueWasPaused": False,
            }
        )
        assert record is not None
        assert store.upsert({
            "id": "credential-source", "state": "paused",
            "payload": {"sourceUrl": "https://user:secret@example.com/asset"},
        }) is None
        recovered = store.recover_after_restart()
        assert recovered[0]["state"] == "interrupted"
        assert recovered[0]["progress"] == 43.25
        public = store.public_records()[0]
        rendered_public = json.dumps(public)
        assert "payload" not in public
        assert "token=local-only" not in rendered_public
        assert "user:secret" not in rendered_public
        assert public["sourceHost"] == "example.com"
        assert store.remove("abc123") is True
        assert store.records() == []

        # Install the policy on the fake window and exercise the actual wrappers.
        install_pause_resume_policy(FakeEngine)
        window = FakeEngine.EngineWindow(FakeJob("https://media.example.com/video/123", "1080"))
        window.start_job()
        active_id = window.bridge_status()["activeJobId"]
        assert active_id
        assert window.running is True

        window.percent_var.set(47.25)
        window.size_var.set("472 MB / 1.0 GB")
        window._update_bridge(progress=47.25, downloaded="472 MB / 1.0 GB")
        assert window.pause_active_job() is True
        assert window.queue_paused is True
        assert window.cancel_event.is_set() is True
        assert window.bridge_status()["state"] == "pausing"

        window._run_job()
        assert window.running is False
        paused = window.get_resume_jobs()
        assert len(paused) == 1
        assert paused[0]["id"] == active_id
        assert paused[0]["state"] == "paused"
        assert paused[0]["progress"] == 47.25
        assert paused[0]["downloaded"] == "472 MB / 1.0 GB"
        assert paused[0]["resumeMode"] == "continue"
        assert window.pause_event.is_set() is False

        assert window.resume_job(active_id) is True
        assert window.running is True
        assert window.deiconified is True
        assert window.bridge_status()["activeJobId"] == active_id
        assert window.queue_paused is False
        running = window._resume_store.get(active_id)
        assert running is not None and running["state"] == "running"

        # Explicit Cancel is terminal and must not leave a resume offer behind.
        window.cancel()
        assert window.cancel_event.is_set() is True
        window._run_job()
        assert window.running is False
        assert window.status_var.get() == "Cancelled"
        assert window.get_resume_jobs() == []

        # Queue pause state must round-trip through a paused active task.
        queue_window = FakeEngine.EngineWindow(FakeJob("https://media.example.com/video/queue"))
        queue_window.queue_paused = True
        queue_window.start_job()
        queue_id = queue_window.bridge_status()["activeJobId"]
        assert queue_window.pause_active_job() is True
        queue_window._run_job()
        assert queue_window.resume_job(queue_id) is True
        assert queue_window.queue_paused is True
        queue_window.cancel()
        queue_window._run_job()

        # Custom WeChat downloads must advertise restart, never fake byte resume.
        wechat = FakeEngine.EngineWindow(
            FakeJob("https://channels.weixin.qq.com/finder-preview/pages/sph?id=abc123")
        )
        wechat.start_job()
        wechat.percent_var.set(63.0)
        assert wechat.pause_active_job() is True
        wechat._run_job()
        wechat_records = wechat.get_resume_jobs()
        assert wechat_records[0]["resumeMode"] == "restart"
        assert wechat_records[0]["progress"] == 63.0


        # Discarding a paused task must release only the queue hold that task made.
        discard_window = FakeEngine.EngineWindow(FakeJob("https://media.example.com/video/discard"))
        discard_window.start_job()
        discard_id = discard_window.bridge_status()["activeJobId"]
        assert discard_window.pause_active_job() is True
        discard_window._run_job()
        assert discard_window.queue_paused is True
        assert discard_window.discard_resume_job(discard_id) is True
        assert discard_window.queue_paused is False
        assert discard_window.started_next == 1

        # If Cancel is pressed while Pausing, it becomes a true terminal cancel
        # and the temporary queue hold is released before the worker exits.
        cancel_window = FakeEngine.EngineWindow(FakeJob("https://media.example.com/video/cancel-during-pause"))
        cancel_window.start_job()
        cancel_id = cancel_window.bridge_status()["activeJobId"]
        assert cancel_window.pause_active_job() is True
        assert cancel_window.queue_paused is True
        cancel_window.cancel()
        assert cancel_window.pause_event.is_set() is False
        assert cancel_window.queue_paused is False
        cancel_window._run_job()
        assert cancel_window._resume_store.get(cancel_id) is None

