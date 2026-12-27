"""Ephemeral task-center presentation linkage; never persisted or used for actions."""
from __future__ import annotations

import weakref
from contextlib import nullcontext
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class TaskUiRun:
    owner: weakref.ReferenceType
    token: object
    queued_job_id: str | None = None


@dataclass(frozen=True)
class TaskUiDispatch:
    owner: weakref.ReferenceType
    job_id: str


_ATTR = "_galaxy_task_ui_run"
_METRICS_ATTR = "_galaxy_task_ui_metrics_token"
_DISPATCH_ATTR = "_galaxy_task_ui_dispatch"


def _guard(window):
    lock = getattr(window, "_state_lock", None)
    return lock if lock is not None else nullcontext()


def begin_task_ui_dispatch(window, job: Any, job_id: object) -> TaskUiDispatch | None:
    """Short-lived UI evidence of the already-dequeued exact job and its ID."""
    try:
        dispatch = TaskUiDispatch(weakref.ref(job), job_id) if isinstance(job_id, str) and job_id.strip() else None
    except TypeError:
        dispatch = None
    try:
        with _guard(window):
            setattr(window, _DISPATCH_ATTR, dispatch)
    except Exception:
        try:
            setattr(window, _DISPATCH_ATTR, None)
        except Exception:
            pass
        return None
    return dispatch


def end_task_ui_dispatch(window, dispatch: TaskUiDispatch | None) -> None:
    try:
        with _guard(window):
            if getattr(window, _DISPATCH_ATTR, None) is dispatch:
                setattr(window, _DISPATCH_ATTR, None)
    except Exception:
        pass


def begin_task_ui_run(window, job: Any) -> TaskUiRun | None:
    """Start a fresh display-only run token at the already-admitted UI start."""
    try:
        owner = weakref.ref(job)
    except TypeError:
        owner = None
    try:
        with _guard(window):
            dispatch = getattr(window, _DISPATCH_ATTR, None)
            queue_id = dispatch.job_id if isinstance(dispatch, TaskUiDispatch) and dispatch.owner() is job else None
            # Consume exactly once, so a removed task later launched directly
            # (even with the same Job object) cannot inherit a queue ID.
            setattr(window, _DISPATCH_ATTR, None)
            run = TaskUiRun(owner, object(), queue_id) if owner is not None else None
            setattr(window, _METRICS_ATTR, None)
            setattr(window, _ATTR, run)
    except Exception:
        # Metadata must not prevent an otherwise admitted task from starting.
        # Prefer no link to an older link if the UI marker cannot be stored.
        try:
            setattr(window, _ATTR, None)
            setattr(window, _METRICS_ATTR, None)
            setattr(window, _DISPATCH_ATTR, None)
        except Exception:
            pass
        return None
    return run


def task_ui_run(window, job: Any) -> TaskUiRun | None:
    run = getattr(window, _ATTR, None)
    return run if isinstance(run, TaskUiRun) and job is not None and run.owner() is job else None


def mark_task_ui_metrics_ready(window, run: TaskUiRun | None) -> None:
    # Only the existing UI reset for this admitted run may release its metrics.
    if run is None:
        return
    try:
        with _guard(window):
            if getattr(window, _ATTR, None) is run:
                setattr(window, _METRICS_ATTR, run.token)
    except Exception:
        pass


def task_ui_metrics_ready(window, run: TaskUiRun | None) -> bool:
    return run is not None and getattr(window, _METRICS_ATTR, None) is run.token


def invalidate_task_ui_run(window, run: TaskUiRun | None) -> None:
    try:
        with _guard(window):
            if getattr(window, _ATTR, None) is run:
                setattr(window, _ATTR, None)
                setattr(window, _METRICS_ATTR, None)
    except Exception:
        # Start failures must keep their original error/cleanup path.
        pass
