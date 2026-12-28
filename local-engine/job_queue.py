from __future__ import annotations

import threading
import uuid
from concurrent.futures import Future, wait
from dataclasses import dataclass
from typing import Any, Callable, Literal
from urllib.parse import urlparse

from batch_identity import batch_identity_from_job
from batch_input import BatchInputResult
from batch_submission import BatchSubmissionResult, submit_batch_input_result
from bridge_submission_policy import (
    JobSubmissionResult,
    QueueCancellationResult,
    StructuredLocalBridge,
)
from job_scheduler import JobScheduler, media_worker_running, media_worker_slot_busy
from desktop_task_identity import begin_task_ui_dispatch, end_task_ui_dispatch

MAX_QUEUED_MEDIA_JOBS = 25
MAX_QUEUE_LABEL_CHARS = 120
HANDOFF_TIMEOUT_SECONDS = 2.0


HandoffOutcome = Literal["done", "expired", "failed"]


def _tk_handoff(
    after: Callable[[int, Callable[[], None]], object], action: Callable[[], None],
    *, on_final: Callable[[HandoffOutcome], None] | None = None,
) -> HandoffOutcome:
    """Cancel an unclaimed timeout; a claimed callback has its own final receipt.

    The optional local-only observer sees actual Future completion, never the
    provisional bounded wait result of an already-running callback. It must
    not touch Tk (the Future may complete on either thread).
    """
    handoff: Future[bool] = Future()
    cancelled_outcome: HandoffOutcome = "expired"

    def completed(future: Future[bool]) -> None:
        if on_final is not None:
            on_final(cancelled_outcome if future.cancelled() else "done" if future.result() else "failed")

    if on_final is not None:
        handoff.add_done_callback(completed)

    def on_ui_thread() -> None:
        if not handoff.set_running_or_notify_cancel():
            return
        try:
            action()
        except Exception:
            handoff.set_result(False)
        else:
            handoff.set_result(True)

    try:
        after(0, on_ui_thread)
    except Exception:
        cancelled_outcome = "failed"
        handoff.cancel()
        return "failed"
    if wait([handoff], timeout=HANDOFF_TIMEOUT_SECONDS).done:
        return "done" if handoff.result() else "failed"
    # Claim and cancellation compete atomically. Never act on a timed-out
    # unclaimed request, even if the GUI later drains its callback queue.
    if handoff.cancel():
        return "expired"
    # An already-running callback cannot be rolled back. Preserve the bounded
    # wait contract. If it just finished, its result is now safe to publish.
    if not handoff.done():
        return "expired"
    return "done" if handoff.result() else "failed"


@dataclass(frozen=True)
class QueuedMediaJob:
    job_id: str
    job: Any
    label: str
    source_host: str


def _safe_queue_text(value: object, limit: int = MAX_QUEUE_LABEL_CHARS) -> str:
    text = " ".join(str(value or "").split()).strip()
    return text[:limit]


def _job_source_url(job: Any) -> str:
    source = getattr(job, "source_url", None)
    if source is None and isinstance(job, dict):
        source = job.get("sourceUrl") or job.get("source_url")
    return str(source or "").strip()


def _batch_queue_status_fields(job: Any) -> dict[str, Any]:
    batch_id, batch_index, batch_size = batch_identity_from_job(job)
    if batch_id is None:
        return {}
    return {
        "batchId": batch_id,
        "batchIndex": batch_index,
        "batchSize": batch_size,
    }


def _queued_media_job(payload: dict[str, Any], job: Any) -> QueuedMediaJob:
    source_url = _job_source_url(job)
    try:
        source_host = _safe_queue_text(urlparse(source_url).hostname or "")
    except ValueError:
        source_host = ""
    label = _safe_queue_text(payload.get("displayTitle")) or source_host or "Queued download"
    return QueuedMediaJob(
        job_id=uuid.uuid4().hex,
        job=job,
        label=label,
        source_host=source_host,
    )


def install_job_queue_policy(engine_module):
    """Install a bounded FIFO queue around EngineWindow media jobs.

    The original window deliberately accepts only one active job. Website and
    protocol requests can arrive while that job is running, though. Rejecting
    them made galaxy-downloader:// launch a second process, which then failed to
    bind the already-used loopback port. A queue keeps one resident engine and
    hands the next job to it after the current worker exits.

    Queue status deliberately exposes only a generated job id, a user-facing
    label and the source hostname. The full source URL may contain private query
    tokens and is never copied into the status endpoint.
    """
    base_window = engine_module.EngineWindow
    if getattr(base_window, "_galaxy_queue_enabled", False):
        return base_window

    # EngineWindow resolves this module global when an instance is created.
    # Replace it before any window exists so /download can expose precise
    # 400/409/503/504 semantics while keeping the stable parse bridge intact.
    engine_module.LocalBridge = StructuredLocalBridge

    class QueuedEngineWindow(base_window):
        _galaxy_queue_enabled = True
        _galaxy_batch_submission_enabled = True

        def __init__(self, job):
            self.scheduler = JobScheduler[QueuedMediaJob](
                max_waiting=MAX_QUEUED_MEDIA_JOBS,
                concurrency_limit=1,
            )
            # Compatibility alias: queue controls and desktop presenters still
            # operate on this exact list while lifecycle operations migrate to
            # JobScheduler. Keep the list identity stable.
            self.pending_jobs = self.scheduler.waiting
            self._queue_lock = threading.Lock()
            super().__init__(job)

        def bridge_status(self) -> dict[str, Any]:
            payload = super().bridge_status()
            with self._queue_lock:
                queued_jobs = [
                    {
                        "id": queued.job_id,
                        "position": position,
                        "label": queued.label,
                        "sourceHost": queued.source_host,
                        **_batch_queue_status_fields(queued.job),
                    }
                    for position, queued in enumerate(self.pending_jobs, start=1)
                ]
                paused = bool(getattr(self, "queue_paused", False))
                # Same lock as queue-pop/reservation. A non-paused eligible
                # waiting head owns pending dispatch, even as a previous
                # worker relinquishes its execution flag. Recheck the live
                # owner because super().bridge_status() was an earlier read.
                payload["busy"] = bool(payload.get("busy") or media_worker_slot_busy(self) or (queued_jobs and not paused))
                if "canResume" in payload:
                    payload["canResume"] = bool(payload["canResume"] and not payload["busy"])
                payload["queuePaused"] = paused
            payload["queueLength"] = len(queued_jobs)
            payload["queueCapacity"] = MAX_QUEUED_MEDIA_JOBS
            payload["queuedJobs"] = queued_jobs
            return payload

        def submit_bridge_job(self, payload: dict[str, Any]) -> JobSubmissionResult:
            return self._submit_media_job(payload)

        def _submit_history_retry_job(self, payload: dict[str, Any], receipt: Future[JobSubmissionResult]) -> JobSubmissionResult:
            # Internal native-history path only. No receipt or pending identity
            # is accepted from HTTP and its bounded response remains unchanged.
            # History only stores download payloads. Reject an unexpected
            # preview (rather than bypassing the separately installed preview
            # handoff wrapper or interpreting it as a download).
            if not isinstance(payload, dict) or bool(payload.get("previewOnly", False)):
                reply = JobSubmissionResult(False, "History retry requires a download job", 400, "BAD_REQUEST")
                receipt.set_result(reply)
                return reply
            return self._submit_media_job(payload, on_final=receipt.set_result)

        def _submit_media_job(self, payload: dict[str, Any], *,
                              on_final: Callable[[JobSubmissionResult], None] | None = None) -> JobSubmissionResult:
            try:
                job = engine_module.job_from_payload(payload)
            except ValueError as exc:
                reply = JobSubmissionResult(False, str(exc), 400, "BAD_REQUEST")
                if on_final is not None:
                    on_final(reply)
                return reply
            except Exception:
                # Validation hasn't scheduled any admission. Keep ordinary
                # exception behavior, but give the internal caller a definite
                # safe rejection instead of a pending receipt that never ends.
                if on_final is not None:
                    on_final(JobSubmissionResult(False, "Desktop job validation failed", 500, "INTERNAL_ERROR"))
                raise

            result: dict[str, Any] = {
                "accepted": False,
                "message": "Local engine did not accept the job",
                "status": 409,
                "code": "ENGINE_BUSY",
            }

            def accept() -> None:
                if getattr(self, "_galaxy_close_pending", False):
                    result.update(
                        accepted=False,
                        message="Galaxy Local Engine is shutting down",
                        status=503,
                        code="ENGINE_SHUTTING_DOWN",
                    )
                    return
                # Queue pause and earlier accepted tasks apply to new
                # admissions too, not only automatic dispatch after a job.
                with self._queue_lock:
                    must_wait = (
                        media_worker_slot_busy(self)
                        or bool(getattr(self, "queue_paused", False))
                        or bool(self.scheduler.waiting_count)
                    )
                    if must_wait:
                        queued = _queued_media_job(payload, job)
                        queue_position = self.scheduler.enqueue(queued)
                    else:
                        self._galaxy_dispatch_reserved = True
                if must_wait:
                    if queue_position is None:
                        result.update(
                            accepted=False,
                            message=f"Download queue is full ({MAX_QUEUED_MEDIA_JOBS} waiting jobs)",
                            status=409,
                            code="QUEUE_FULL",
                        )
                    else:
                        result.update(
                            accepted=True,
                            message=f"Download queued at position {queue_position}",
                            status=202,
                            code="QUEUED",
                        )
                    # If the earlier waiting list is idle and resumed, dispatch
                    # its head, never the newly submitted item out of order.
                    # The starter checks the slot and pause flag itself.
                    self._start_next_queued_job()
                else:
                    try:
                        self.job = job
                        self.deiconify()
                        self.lift()
                        try:
                            self.focus_force()
                        except Exception:
                            pass
                        self.start_job()
                        result.update(
                            accepted=True,
                            message="Download job accepted",
                            status=202,
                            code="ACCEPTED",
                        )
                    finally:
                        self._galaxy_dispatch_reserved = False

            def response(outcome: HandoffOutcome) -> JobSubmissionResult:
                if outcome == "failed":
                    return JobSubmissionResult(False, "Desktop job handoff failed", 500, "INTERNAL_ERROR")
                if outcome == "expired":
                    return JobSubmissionResult(
                        False,
                        "Timed out while handing the job to the desktop window",
                        504,
                        "ENGINE_HANDOFF_TIMEOUT",
                    )
                return JobSubmissionResult(
                    bool(result["accepted"]),
                    str(result["message"]),
                    int(result["status"]),
                    str(result["code"]),
                )

            def final(outcome: HandoffOutcome) -> None:
                if on_final is not None:
                    # Enqueue may already have admitted this exact job when
                    # the existing follow-up dispatcher raises. For the local
                    # retry UI, an actual QUEUED receipt is still accepted.
                    on_final(response("done" if result["accepted"] else outcome))

            # Preserve the ordinary HTTP handoff call and bounded responses.
            outcome = (_tk_handoff(self.after, accept) if on_final is None
                       else _tk_handoff(self.after, accept, on_final=final))
            return response(outcome)

        def submit_batch_jobs_from_bridge(
            self,
            batch: BatchInputResult,
            base_payload: dict[str, Any],
        ) -> BatchSubmissionResult:
            """Submit a reviewed batch from a bridge/background thread.

            The controller intentionally reuses ``submit_bridge_job`` for every
            row. That keeps final Job normalization, DNS-aware public URL checks,
            single-active execution and bounded scheduler FIFO semantics in one
            place. A future desktop workbench must call this from a worker thread,
            not directly inside the Tk event handler.
            """
            return submit_batch_input_result(batch, base_payload, self.submit_bridge_job)

        def _start_next_queued_job(self) -> None:
            if getattr(self, "_galaxy_close_pending", False):
                self.clear_queued_jobs()
                return
            if media_worker_slot_busy(self) or bool(getattr(self, "queue_paused", False)):
                return
            with self._queue_lock:
                # No observable free gap between removing a waiting head and
                # synchronously preparing/persisting its worker.
                queued = self.scheduler.pop_next()
                if queued is not None:
                    self._galaxy_dispatch_reserved = True
            if queued is None:
                return
            self.job = queued.job
            # Display-only evidence of the actual dequeued job. It exists
            # solely during this already-reserved synchronous start window.
            ui_dispatch = begin_task_ui_dispatch(self, queued.job, queued.job_id)
            try:
                self.start_job()
            except Exception:
                # start_job failed before a worker could take ownership.
                # Keep the accepted task, pause the queue, and let the user
                # correct the failure instead of silently losing or retrying it.
                if not media_worker_running(self):
                    with self._queue_lock:
                        self.scheduler.waiting.insert(0, queued)
                        self.queue_paused = True
                status = getattr(self, "set_status", None)
                if callable(status):
                    try:
                        status("Download failed", "Could not start a queued download; queue paused")
                    except Exception:
                        pass
            finally:
                end_task_ui_dispatch(self, ui_dispatch)
                self._galaxy_dispatch_reserved = False

        def _run_job(self) -> None:
            super()._run_job()
            # Real EngineWindow releases only after outer history, library and
            # runtime wrappers also return. Keep lightweight legacy/self-test
            # window compatibility when there is no owned worker.
            if getattr(self, "_galaxy_worker_in_flight", False):
                return
            try:
                self.ui(self._start_next_queued_job)
            except Exception:
                # Tk may already be tearing down after a system-level shutdown.
                self.clear_queued_jobs()

        def cancel_queued_job_from_bridge(self, job_id: str) -> QueueCancellationResult:
            result: dict[str, Any] = {
                "cancelled": False,
                "message": "Queued download not found",
                "status": 404,
                "code": "QUEUE_ITEM_NOT_FOUND",
            }

            def cancel_waiting_job() -> None:
                if getattr(self, "_galaxy_close_pending", False):
                    result.update(
                        cancelled=False,
                        message="Galaxy Local Engine is shutting down",
                        status=503,
                        code="ENGINE_SHUTTING_DOWN",
                    )
                    return

                with self._queue_lock:
                    removed = self.scheduler.remove_first(lambda queued: queued.job_id == job_id)
                if removed is not None:
                    result.update(
                        cancelled=True,
                        message="Queued download cancelled",
                        status=200,
                        code="QUEUE_ITEM_CANCELLED",
                    )

            outcome = _tk_handoff(self.after, cancel_waiting_job)
            if outcome == "failed":
                return QueueCancellationResult(False, "Desktop queue handoff failed", 500, "INTERNAL_ERROR")
            if outcome == "expired":
                return QueueCancellationResult(
                    False,
                    "Timed out while handing queue cancellation to the desktop window",
                    504,
                    "ENGINE_HANDOFF_TIMEOUT",
                )
            return QueueCancellationResult(
                bool(result["cancelled"]),
                str(result["message"]),
                int(result["status"]),
                str(result["code"]),
            )

        def clear_queued_jobs(self) -> int:
            with self._queue_lock:
                return self.scheduler.clear()

    QueuedEngineWindow.__name__ = "QueuedEngineWindow"
    QueuedEngineWindow.__qualname__ = "QueuedEngineWindow"
    engine_module.EngineWindow = QueuedEngineWindow
    return QueuedEngineWindow
