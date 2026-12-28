from __future__ import annotations

import copy
from collections import Counter
from dataclasses import dataclass
from functools import lru_cache
import re
import time
import tkinter as tk
import tkinter.font as tkfont
from pathlib import Path
from tkinter import messagebox, ttk
from typing import Any
from urllib.parse import urlparse

import desktop_extras as extras
import desktop_manager as manager
import desktop_ui as ui
from desktop_hooks import register_after_build_ui_hook, register_desktop_presenter, register_history_button_hook
from failure_policy import smart_retry_payload
from desktop_task_identity import task_ui_metrics_ready, task_ui_run, task_ui_run_still_owned, task_ui_terminal
from job_history import _redacted_source_url, history_generation, load_history, retry_source_advice, RETRY_SOURCE_SAFE
from job_scheduler import media_worker_slot_busy
from local_task_provider import perform_local_task_action

FILTERS = {
    "全部": "",
    "当前": "active",
    "等待": "queued",
    "暂停": "paused",
    "中断": "interrupted",
    "完成": "completed",
    "失败": "failed",
    "取消": "cancelled",
}
# Display order is explicit and the values remain the existing internal
# enums (including the empty-string sentinel for all tasks). A localized
# selector may change labels later without changing the selected state.
_FILTER_IDS = tuple(FILTERS.values())
_FILTER_INDEX_BY_ID = {state: index for index, state in enumerate(_FILTER_IDS)}
_FILTER_LABEL_BY_ID = {state: label for label, state in FILTERS.items()}

STATE_LABELS = {
    "active": "进行中",
    "queued": "等待",
    "paused": "暂停",
    "interrupted": "中断",
    "completed": "完成",
    "failed": "失败",
    "cancelled": "取消",
}


def _initial_filter_id(value: str | None) -> str | None:
    """Resolve a canonical ID or the legacy Chinese label without guessing."""
    if value is None:
        return None
    if value in _FILTER_INDEX_BY_ID:
        return value
    if value in FILTERS:
        return FILTERS[value]
    raise ValueError(f"Unknown task center filter: {value!r}")


def _window_exists(window: tk.Misc | None) -> bool:
    if window is None:
        return False
    try:
        return bool(window.winfo_exists())
    except tk.TclError:
        return False


_HISTORY_TIMESTAMP = re.compile(
    r"([0-9]{4}-[0-9]{2}-[0-9]{2})[T ]([0-9]{2}:[0-9]{2})(:[0-9]{2}(?:[.,][0-9]+)?)?"
    r"(Z|[+-][0-9]{2}:?[0-9]{2})?\Z"
)


def _history_time_labels(value: object) -> tuple[str, str, str]:
    """Table, narrow table and full detail; no inference or conversion of zones."""
    text = str(value or "").strip()
    if not text:
        return "—", "—", "—"
    match = _HISTORY_TIMESTAMP.fullmatch(text)
    if not match:
        if re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", text):
            return text, text, text
        # Unrecognised values are still exact in detail. Don't turn them
        # into fake clocks or let clipped fragments resemble UTC offsets.
        return "…", "…", text
    date, hm, seconds, zone = match.groups()
    zone_label = " UTC" if zone == "Z" else (" " + zone if zone else "")
    clock = hm + zone_label
    return date[5:] + " " + clock, clock, date + " " + hm + (seconds or "") + zone_label


def _safe_host(source_url: object) -> str:
    try:
        return (urlparse(str(source_url or "")).hostname or "").lower()[:160]
    except ValueError:
        return ""


def _pending_snapshot(window) -> list[Any]:
    lock = getattr(window, "_queue_lock", None)
    if lock is None:
        return list(getattr(window, "pending_jobs", []))
    with lock:
        return list(getattr(window, "pending_jobs", []))


def _active_row(window) -> dict[str, Any] | None:
    job = getattr(window, "job", None)
    if job is None or not bool(getattr(window, "running", False)):
        return None
    source = str(getattr(job, "source_url", "") or "")
    display_source, source_host = _redacted_source_url(source)
    detail = ""
    try:
        detail = str(window.detail_var.get() or "")
    except Exception:
        pass
    label = source_host or "当前下载"
    if detail and not detail.startswith("http"):
        label = detail[:180]
    progress = 0.0
    try:
        progress = float(window.percent_var.get() or 0)
    except Exception:
        pass
    when = f"{max(0.0, min(progress, 100.0)):.1f}%"
    transfer_metrics = ("—", "—", "—")
    ui_run = task_ui_run(window, job)
    lock = getattr(window, "_state_lock", None)
    if lock is not None:
        with lock:
            snapshot = dict(getattr(window, "_bridge_snapshot", {}))
        state = snapshot.get("state")
        if (state == "downloading" and bool(snapshot.get("busy")) and ui_run is not None
                and task_ui_metrics_ready(window, ui_run)
                and task_ui_run(window, job) is ui_run):
            def metric(key: str) -> str:
                raw = snapshot.get(key)
                value = str(raw).strip() if raw is not None else ""
                return value if value.casefold() not in {"", "—", "-", "n/a", "na", "unknown", "none"} else "—"
            transfer_metrics = tuple(metric(key) for key in ("speed", "eta", "downloaded"))
        if state == "processing":
            when = "处理中"
        elif state in {"pausing", "cancelling"}:
            when = "正在停止"
        elif state == "downloading" and snapshot.get("progressScope") == "file":
            when = f"轨道 {max(0.0, min(float(snapshot.get('progress', 0)), 99.0)):.1f}%" if snapshot.get("progressDeterminate") else "总量未知"
        elif not snapshot.get("progressDeterminate", True):
            when = "准备中"
    return {
        "key": "active",
        "kind": "active",
        "state": "active",
        "sourceHost": source_host,
        "sourceUrl": display_source,
        "videoQuality": str(getattr(job, "video_quality", "best") or "best"),
        "when": when,
        "label": label,
        "detail": detail,
        "transferMetrics": transfer_metrics,
        "uiRunToken": ui_run.token if ui_run is not None else None,
        "uiQueuedJobId": ui_run.queued_job_id if ui_run is not None else None,
        "advice": "当前任务正在运行。任务中心只查看状态；队列操作不会改变这一项。",
        "job": job,
    }


def _queued_rows(window) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for position, queued in enumerate(_pending_snapshot(window), start=1):
        job_id = str(getattr(queued, "job_id", "") or "")
        job = getattr(queued, "job", None)
        source = str(getattr(job, "source_url", "") or "") if job is not None else ""
        display_source, _host = _redacted_source_url(source)
        rows.append(
            {
                "key": f"q:{getattr(queued, 'job_id', position)}",
                "kind": "queued",
                "state": "queued",
                "jobId": job_id,
                "queueDisplayCode": getattr(window,"_galaxy_queue_active_codes",{}).get(job_id,""),
                "queueSearchCode": getattr(window,"_galaxy_queue_seen_codes",{}).get(job_id,""),
                "sourceHost": str(getattr(queued, "source_host", "") or _safe_host(source)),
                "sourceUrl": display_source,
                "videoQuality": str(getattr(job, "video_quality", "best") or "best") if job is not None else "—",
                "when": f"#{position}",
                "label": str(getattr(queued, "label", "") or "等待任务")[:180],
                "detail": "等待当前任务完成后自动开始。" if not bool(getattr(window, "queue_paused", False)) else "等待队列已暂停。",
                "advice": "可在任务中心调整优先级、批量移到顶部/底部或移除等待任务。",
                "queued": queued,
            }
        )
    return rows


def _resume_rows(window, engine_module=None) -> list[dict[str, Any]]:
    getter = getattr(window, "get_resume_jobs", None)
    if not callable(getter):
        return []
    try:
        snapshot = getattr(window, "get_resume_state_snapshot", None)
        if callable(snapshot):
            records, read_blocked = snapshot()
        else:
            records, read_blocked = list(getter()), False
        # Every row carries this exact read's capability; a later status
        # poll cannot re-enable a stale partial record selection.
        window._task_center_resume_read_error = bool(read_blocked)
    except Exception:
        return []
    rows: list[dict[str, Any]] = []
    for record in records:
        if not isinstance(record, dict):
            continue
        state = str(record.get("state") or "").lower()
        if state not in {"paused", "interrupted"}:
            continue
        try:
            progress = max(0.0, min(100.0, float(record.get("progress") or 0.0)))
        except (TypeError, ValueError):
            progress = 0.0
        resume_mode = str(record.get("resumeMode") or "continue").lower()
        # Old persisted records may predate the current guarded media
        # backend. It starts a clean attempt even for a legacy "continue".
        continue_mode = resume_mode == "continue" and not bool(getattr(engine_module, "_galaxy_native_media_output_guard", False))
        downloaded = str(record.get("downloaded") or "").strip()
        rows.append(
            {
                "key": f"r:{record.get('id')}",
                "kind": "resume",
                "state": state,
                "jobId": str(record.get("id") or ""),
                "recoveryReadBlocked": bool(read_blocked),
                "sourceHost": str(record.get("sourceHost") or ""),
                "sourceUrl": "",
                "videoQuality": str(record.get("videoQuality") or "—"),
                "when": f"{progress:.1f}%",
                "label": str(record.get("label") or record.get("sourceHost") or "未完成任务")[:220],
                "detail": (f"已保留本机进度 {progress:.1f}%" + (f" · {downloaded}" if downloaded else "")
                           + (f"\n{record['recoveryStorageWarning']}" if record.get("recoveryStorageWarning") else "")),
                "advice": (
                    "继续时尝试复用 yt-dlp 的 .part/fragment；取决于源站允许的检查点，不保证精确字节续传。"
                    if continue_mode
                    else "当前来源或安全策略要求重新开始；不会自动拼接旧暂存，也不会伪装成精确断点。"
                ),
                "failureLabel": "尝试续传" if continue_mode else "重新开始",
                "recoveryLabel": "尝试续传" if continue_mode else "重新开始",
                "resume": record,
            }
        )
    return rows


def _history_rows(engine_module) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for item in load_history(engine_module):
        state = str(item.get("state") or "")
        when, when_short, when_detail = _history_time_labels(item.get("finishedAt"))
        rows.append(
            {
                "key": f"h:{item.get('id')}",
                "kind": "history",
                "state": state,
                "sourceHost": str(item.get("sourceHost") or ""),
                "sourceUrl": str(item.get("sourceUrl") or ""),
                "videoQuality": str(item.get("videoQuality") or "—"),
                "when": when,
                "whenShort": when_short,
                "whenDetail": when_detail,
                "label": str(item.get("fileName") or item.get("label") or "历史任务")[:220],
                "labelDetail": str(item.get("fileName") or item.get("label") or "历史任务"),
                "detail": str(item.get("detail") or ""),
                "advice": str(item.get("failureAdvice") or ""),
                "failureLabel": str(item.get("failureLabel") or ""),
                "item": item,
            }
        )
    return rows


def _task_rows(window, engine_module) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    active = _active_row(window)
    if active is not None:
        rows.append(active)
    rows.extend(_queued_rows(window))
    rows.extend(_resume_rows(window, engine_module))
    rows.extend(_history_rows(engine_module))
    return rows


def _row_search_text(row: dict[str, Any]) -> str:
    state = str(row.get("state") or "")
    fields = [
        str(row.get(key) or "")
        for key in (
            "state",
            "sourceHost",
            "sourceUrl",
            "videoQuality",
            "label",
            "labelDetail",
            "detail",
            "advice",
            "failureLabel",
            "recoveryLabel",
        )
    ]
    # Search both the machine state and the labels this view actually shows.
    # This is a presentation alias only; it never changes any task's state.
    if state:
        fields.extend((STATE_LABELS.get(state, ""), _FILTER_LABEL_BY_ID.get(state, "")))
    return " ".join(fields).lower()


SUMMARY_STATES = (
    ("active", "当前"), ("queued", "等待"), ("paused", "暂停"),
    ("interrupted", "中断"), ("completed", "完成"), ("failed", "失败"),
    ("cancelled", "取消"),
)


def _summary_text(rows: list[dict[str, Any]]) -> str:
    # These are disjoint lifecycle states, not a promise that a paused or
    # interrupted task has a usable byte checkpoint.
    counts = {state: 0 for state, _ in SUMMARY_STATES}
    for row in rows:
        state = str(row.get("state") or "")
        if state in counts:
            counts[state] += 1
    return " · ".join(f"{label} {counts[state]}" for state, label in SUMMARY_STATES)


def _row_identity(row: dict[str, Any]) -> tuple[str, ...]:
    kind = str(row.get("kind") or "")
    key = str(row.get("key") or "")
    if kind == "active":
        # The single active slot may be replaced by another job between ticks.
        # The previous row holds its object alive, so its identity cannot be
        # recycled while comparing the old and new selection.
        run_token = row.get("uiRunToken")
        return (kind, key, str(id(row.get("job"))), str(id(run_token)) if run_token is not None else "")
    if kind == "provider":
        return (kind, key, str(row.get("providerName") or ""), str(row.get("providerTaskId") or ""))
    if kind in {"queued", "resume"}:
        return (kind, key, str(row.get("jobId") or ""))
    if kind == "history":
        return (kind, key, str((row.get("item") or {}).get("id") or ""))
    return (kind, key)


def _waiting_to_current_identity(previous: dict[str, Any], old_rows: list[dict[str, Any]],
                                current_rows: list[dict[str, Any]]) -> tuple[str, ...] | None:
    if previous.get("kind") != "queued":
        return None
    job_id = str(previous.get("jobId") or "")
    job = getattr(previous.get("queued"), "job", None)
    if not job_id or job is None:
        return None
    # The active run must carry the exact ID of the dequeued QueuedMediaJob,
    # captured during its synchronous dispatch. Object identity by itself
    # cannot prove that a removed job was not started directly afterwards.
    old_waiting = [row for row in old_rows if row.get("kind") == "queued"]
    if sum(str(row.get("jobId") or "") == job_id for row in old_waiting) != 1:
        return None
    if sum(getattr(row.get("queued"), "job", None) is job for row in old_waiting) != 1:
        return None
    for row in current_rows:
        if row.get("kind") == "queued" and (str(row.get("jobId") or "") == job_id or getattr(row.get("queued"), "job", None) is job):
            return None
    matches = [row for row in current_rows if row.get("kind") == "active" and row.get("job") is job
               and row.get("uiRunToken") is not None and row.get("uiQueuedJobId") == job_id]
    if len(matches) != 1:
        return None
    return _row_identity(matches[0])


@dataclass(frozen=True)
class _TerminalOrigin:
    token: object
    generation: int
    previous_ids: frozenset[str]


def _history_ids(rows) -> frozenset[str]:
    return frozenset(str((row.get("item") or {}).get("id") or "") for row in rows
                     if row.get("kind") == "history")


def _terminal_history_match(rows, receipt) -> list[dict[str, Any]]:
    return [row for row in rows if row.get("kind") == "history"
            and (row.get("item") or {}).get("id") == receipt.history_id]


def _tree_values(row: dict[str, Any], *, short_time: bool = False) -> tuple[str, ...]:
    state = str(row.get("state") or "—")
    title = str(row.get("label") or "—")
    if row.get("kind") == "queued" and row.get("queueDisplayCode"):
        title = str(row["queueDisplayCode"]) + " · " + title
    return (
        STATE_LABELS.get(state, state),
        str(row.get("sourceHost") or "—"),
        str(row.get("videoQuality") or "—"),
        str((row.get("whenShort") if short_time else None) or row.get("when") or "—"),
        title,
        str(row.get("recoveryLabel") or row.get("failureLabel") or "—"),
    )


def _cell_display(value: str, width: int, measure, *, middle: bool, code: str = "", unreliable=None, fit_count=None, clusters_for=None) -> str:
    """Only the visible Treeview cell changes; every cut is at a cluster boundary."""
    from desktop_native_v17 import _status_clusters, _status_fit_count, _status_fallback_candidate

    fit_count = fit_count or _status_fit_count
    clusters_for = clusters_for or _status_clusters
    has_fallback = unreliable is not None and _status_fallback_candidate(value)
    clusters = clusters_for(value) if has_fallback else None
    unsafe = [i for i, part in enumerate(clusters or ())
              if _status_fallback_candidate(part) and unreliable(part)]
    if not unsafe and measure(value) <= width:
        return value
    mark = "…"
    if measure(mark) > width:
        return ""
    clusters = clusters if clusters is not None else clusters_for(value)
    if not clusters:
        return value
    mandatory = 0
    if code and value.startswith(code + " · "):
        if measure(code + mark) <= width:
            mandatory = len(clusters_for(code))
            # A full issued code is more useful than fragments of both ends.
            middle = False
        else:
            # Keep the clipping marker honest. If the code and marker do
            # not both fit, show only an actual title tail, never a partial
            # code. The original exact identifier remains in detail/search.
            tail = clusters[len(clusters_for(code + " · ")):]
            if unsafe:
                tail = clusters[max(len(clusters)-len(tail), unsafe[-1]+1):]
            n = fit_count(tail, width - measure(mark), measure, suffix=True)
            while n and measure(mark + "".join(tail[-n:])) > width:
                n -= 1
            return mark + ("".join(tail[-n:]) if n else "")

    allowance = width - measure(mark)
    head = clusters[:unsafe[0]] if unsafe else clusters
    rest = clusters[unsafe[-1]+1:] if unsafe else clusters
    trailing = (min(len(rest) if unsafe else len(rest)-1,
                    fit_count(rest, allowance // 2, measure, suffix=True)) if middle else 0)
    # A narrow CJK/transport column may fit a complete distinguishing last
    # glyph plus the marker, yet neither half fits that glyph by itself.
    # Prefer its truthful tail instead of displaying identical prefixes.
    if middle and not trailing and rest and (unsafe or len(rest) > 1) and measure(mark + rest[-1]) <= width:
        trailing = 1
    tail = rest[-trailing:] if trailing else []
    if not unsafe and trailing:
        head = head[:-trailing]
    leading = max(mandatory, min(len(head) if unsafe else max(0, len(head) - 1),
                  fit_count(head, max(0, allowance - measure("".join(tail))), measure)))
    result = "".join(head[:leading]) + mark + "".join(tail)
    # Actual shaped width is authoritative: kerning/combining glyphs
    # do not necessarily have additive advances.
    while measure(result) > width and (leading > mandatory or tail):
        if leading > mandatory:
            leading -= 1
        else:
            tail = tail[1:]
        result = "".join(head[:leading]) + mark + "".join(tail)
    return result


def _queue_code_match_count(rows, query: str, retired=()) -> int:
    if not re.fullmatch(r"q-[0-9a-f]{8,64}",query):
        return 0
    if query.upper() in retired:
        return 2  # Known retired identity: fail closed, never a new task.
    return sum(row.get("kind") == "queued" and str(row.get("queueSearchCode") or "").lower()==query
               for row in rows)


def _matches_filter(row: dict[str, Any], filter_key: str, query: str, *, exact_queue_code=False) -> bool:
    if filter_key and str(row.get("state") or "") != filter_key:
        return False
    if exact_queue_code:
        return row.get("kind") == "queued" and str(row.get("queueSearchCode") or "").lower()==query
    return not query or query in _row_search_text(row)


def _standard_retry(window, engine_module, item: dict[str, Any], parent: tk.Misc) -> None:
    manager._retry_history_item(window, engine_module, item, parent)


def _smart_retry(window, engine_module, item: dict[str, Any], parent: tk.Misc) -> None:
    payload = smart_retry_payload(item)
    if payload is None:
        advice = str(item.get("failureAdvice") or "当前失败类型不适合自动改变参数后重试。")
        messagebox.showinfo(
            engine_module.APP_NAME,
            f"这个失败需要先处理原因，再重新下载。\n\n{advice}",
            parent=parent,
        )
        return
    if not manager._confirm_historical_retry_source(engine_module, item, parent):
        return
    manager._submit_history_retry(window, engine_module, item, payload)


def _show_task_center(window, engine_module, initial_filter: str | None = None) -> None:
    requested_filter_id = _initial_filter_id(initial_filter)
    existing = getattr(window, "_task_center_window", None)
    if _window_exists(existing):
        if requested_filter_id is not None:
            existing._task_center_set_filter_id(requested_filter_id)
        existing.deiconify()
        existing.lift()
        try:
            existing.focus_force()
        except tk.TclError:
            pass
        return

    dialog = tk.Toplevel(window)
    window._task_center_window = dialog
    dialog.title("任务中心 · Galaxy Local Engine")
    dialog.geometry(f"{min(1120, dialog.winfo_screenwidth() - 30)}x{min(720, dialog.winfo_screenheight() - 80)}")
    # The compact surface is usable down to this physically tested size,
    # including when the user shrinks a window on a larger monitor.
    dialog.minsize(min(770, dialog.winfo_screenwidth() - 30), min(520, dialog.winfo_screenheight() - 80))
    dialog.configure(bg=ui.BG)
    dialog.transient(window)

    from desktop_design_tokens import LAYOUT, font
    shell = tk.Frame(dialog, bg=ui.BG, padx=LAYOUT["section"], pady=LAYOUT["content"])
    shell.pack(fill="both", expand=True)

    heading = tk.Frame(shell, bg=ui.BG)
    heading.pack(fill="x")
    heading.grid_columnconfigure(1, weight=1)
    title = ui._label(heading, "任务中心", size="title", weight="bold", bg=ui.BG)
    title.grid(row=0, column=0, sticky="nw")
    summary_var = tk.StringVar(value=_summary_text([]))
    summary = ui._label(heading, variable=summary_var, size="body_sm", weight="bold",
                        color=ui.MUTED, bg=ui.BG, anchor="e", justify="right")
    summary.grid(row=0, column=1, sticky="ne", padx=(LAYOUT["content"], 0))
    full_introduction = "统一管理下载、等待队列、暂停/中断与历史；继续前请核对恢复判断。"
    compact_introduction = "继续前请核对恢复判断。"
    retry_feedback_text = ""
    history_retry_pending = False
    dense_layout = False
    introduction = ui._label(heading, full_introduction,
                             size="caption", color=ui.MUTED, bg=ui.BG, anchor="w", justify="left")
    introduction.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(LAYOUT["micro"], 0))

    def wrap_heading(event=None):
        width = max(1, (event.width if event is not None else heading.winfo_width()) - LAYOUT["micro"])
        alongside_title = max(1, width - title.winfo_reqwidth() - LAYOUT["content"])
        summary_width = width if dense_layout else alongside_title
        intro_width = alongside_title if dense_layout else width
        if int(summary.cget("wraplength")) != summary_width:
            summary.configure(wraplength=summary_width)
        if int(introduction.cget("wraplength")) != intro_width:
            introduction.configure(wraplength=intro_width)

    heading.bind("<Configure>", wrap_heading, add="+")

    filters = tk.Frame(shell, bg=ui.BG)
    filters.pack(fill="x", pady=(LAYOUT["inline"], LAYOUT["inline"]))
    filters.grid_columnconfigure(1, weight=1)
    query_var = tk.StringVar()
    active_filter_id = requested_filter_id if requested_filter_id is not None else ""
    filter_var = tk.StringVar(value=_FILTER_LABEL_BY_ID[active_filter_id])
    # The legacy display variable remains available for existing callers.
    # The controller below keeps the chosen ID independent of that label.
    dialog._task_center_filter_var = filter_var
    ui._label(filters, "搜索", size="body_sm", color=ui.MUTED, bg=ui.BG).grid(row=0, column=0)
    search = ui._entry(filters, query_var, 1)
    search.configure(bg=ui.PANEL, selectbackground=ui.COLOR["button_primary"],
                     selectforeground=ui.COLOR["button_primary_text"])
    search.grid(row=0, column=1, sticky="ew", padx=(LAYOUT["inline"], LAYOUT["content"]), ipady=LAYOUT["inline"])
    ui._label(filters, "范围", size="body_sm", color=ui.MUTED, bg=ui.BG).grid(row=0, column=2)
    filter_selector = ttk.Combobox(filters, textvariable=filter_var,
                                   values=tuple(_FILTER_LABEL_BY_ID[key] for key in _FILTER_IDS),
                                   width=8, state="readonly", style="Galaxy.TCombobox")
    filter_selector.grid(row=0, column=3, padx=(LAYOUT["inline"], LAYOUT["content"]))
    count_var = tk.StringVar(value="0 项")
    ui._label(filters, variable=count_var, size="body_sm", weight="bold", color=ui.CYAN, bg=ui.BG).grid(row=0, column=4)

    style = ttk.Style(dialog)
    cell_font = font("body_sm")
    header_font = font("body_sm", bold=True)
    cell_metrics = tkfont.Font(master=dialog, font=cell_font)
    header_metrics = tkfont.Font(master=dialog, font=header_font)
    style.configure(
        "Galaxy.TaskCenter.Treeview",
        background=ui.PANEL,
        fieldbackground=ui.PANEL,
        foreground=ui.TEXT,
        font=cell_font,
        rowheight=max(30, cell_metrics.metrics("linespace") + 8),
        borderwidth=0,
    )
    style.configure(
        "Galaxy.TaskCenter.Treeview.Heading",
        background=ui.PANEL_2,
        foreground=ui.MUTED,
        relief="flat",
        font=header_font,
    )
    style.map(
        "Galaxy.TaskCenter.Treeview",
        background=[("selected", ui.COLOR["selection_fill"])],
        foreground=[("selected", ui.COLOR["selection_text"])],
    )
    horizontal_style = "Galaxy.TaskCenter.Horizontal.TScrollbar"
    style.configure(horizontal_style, troughcolor=ui.PANEL, background=ui.COLOR["scroll_thumb"],
                    bordercolor=ui.PANEL, lightcolor=ui.COLOR["scroll_thumb"], darkcolor=ui.COLOR["scroll_thumb"],
                    arrowcolor=ui.MUTED)
    style.map(horizontal_style, background=[("pressed", ui.COLOR["scroll_thumb_hover"]),
                                           ("active", ui.COLOR["scroll_thumb_hover"])])

    card = tk.Frame(shell, bg=ui.PANEL, padx=LAYOUT["inline"], pady=LAYOUT["inline"],
                    highlightthickness=1, highlightbackground=ui.BORDER_SOFT)
    card.pack(fill="both", expand=True)
    card.grid_rowconfigure(0, weight=1)
    card.grid_columnconfigure(0, weight=1)
    columns = ("state", "source", "quality", "when", "task", "recovery")
    tree = ttk.Treeview(card, columns=columns, show="headings", selectmode="extended",
                        style="Galaxy.TaskCenter.Treeview")
    tree.tag_configure("row-even", background=ui.PANEL)
    tree.tag_configure("row-odd", background=ui.PANEL_2)
    headings = {
        "state": ("状态", 72),
        "source": ("来源", 135),
        "quality": ("类型 / 画质", 88),
        "when": ("进度 / 时间", 145),
        "task": ("任务 / 文件", 414),
        "recovery": ("恢复判断", 150),
    }
    preferred_widths = {}
    for key, (column_title, width) in headings.items():
        minimum = max(60, header_metrics.measure(column_title) + 16)
        if key == "state":
            minimum = max(minimum, max(cell_metrics.measure(value) for value in STATE_LABELS.values()) + 16)
        elif key == "quality":
            minimum = max(minimum, max(cell_metrics.measure(value) for value in ("HTTP", "HTTPS", "Magnet", "Torrent", "1080p")) + 16)
        elif key == "when":
            minimum = max(minimum, cell_metrics.measure("00:00 +00:00") + 16)
            width = max(width, cell_metrics.measure("00-00 00:00 +00:00") + 16)
        elif key == "recovery":
            minimum = max(minimum, max(cell_metrics.measure(value) for value in (
                "从头下载", "从头重试", "核验后续传", "核验后继续", "核验后重试",
                "待核验发布", "从零开始", "继续任务", "重试任务", "不提供恢复", "重新开始", "尝试续传",
            )) + 16)
        tree.heading(key, text=column_title, anchor="w")
        preferred_widths[key] = max(width, minimum)
        tree.column(key, width=preferred_widths[key], minwidth=minimum, stretch=False, anchor="w")
    cell_projection_scrolled = None

    def scroll_tree_vertical(*args):
        tree.yview(*args)
        if cell_projection_scrolled is not None:
            cell_projection_scrolled()

    vertical = ttk.Scrollbar(card, orient="vertical", command=scroll_tree_vertical, style="Galaxy.Vertical.TScrollbar")
    horizontal = ttk.Scrollbar(card, orient="horizontal", command=tree.xview, style=horizontal_style)
    detail_budget_changed = None
    density_budget_changed = None
    cell_hover_cancel = None
    cell_projection_changed = None
    cell_projection_x_changed = None
    scroll_fractions = {"x": None, "y": None}

    def remember_scroll(axis, first, last):
        view = (float(first), float(last))
        if view != scroll_fractions[axis]:
            scroll_fractions[axis] = view
            if cell_hover_cancel is not None:
                cell_hover_cancel()
            if axis == "y" and cell_projection_scrolled is not None:
                cell_projection_scrolled()
            elif axis == "x" and cell_projection_x_changed is not None:
                # A native column-width change can update xview without
                # resizing the Treeview itself (or a mouse release).
                # Coalesce the check; pure scrolling keeps the same geometry.
                cell_projection_x_changed()

    def update_vertical(first, last):
        vertical.set(first, last)
        remember_scroll("y", first, last)

    def update_horizontal(first, last):
        horizontal.set(first, last)
        remember_scroll("x", first, last)
        needed = float(first) > 0 or float(last) < 1
        shown = horizontal.winfo_manager() == "grid"
        if needed != shown:
            if needed:
                horizontal.grid()
            else:
                horizontal.grid_remove()
            # The scrollbar changes vertical capacity only when actually
            # required by the columns. Width (not detail height) decides
            # whether it is needed, so this cannot feed a height loop.
            if detail_budget_changed is not None:
                detail_budget_changed()
            if density_budget_changed is not None:
                density_budget_changed()

    tree.configure(yscrollcommand=update_vertical, xscrollcommand=update_horizontal)
    tree.grid(row=0, column=0, sticky="nsew")
    vertical.grid(row=0, column=1, sticky="ns")
    horizontal.grid(row=1, column=0, sticky="ew")
    empty_table_hint: tk.Label | None = None
    last_tree_width = None
    automatic_widths = {}
    manual_widths = {}

    short_time = False
    full_time_width = cell_metrics.measure("00-00 00:00 +00:00") + 16

    def sync_time_density(_event=None):
        nonlocal short_time
        narrow = int(tree.column("when", "width")) < full_time_width
        if narrow != short_time:
            short_time = narrow
            refresh()

    def fit_tree_columns(event):
        nonlocal last_tree_width
        if event.width == last_tree_width:
            return
        last_tree_width = event.width
        minimums = {key: int(tree.column(key, "minwidth")) for key in columns}
        # The filename is the elastic column. Keep explicit user adjustments
        # to the other columns, but let their *automatic* preferred widths
        # give up spare pixels when a different DPI/font raises a heading's
        # measured minimum. Never squeeze text below that minimum.
        for key, prior in automatic_widths.items():
            current = int(tree.column(key, "width"))
            if key != "task" and current != prior:
                manual_widths[key] = current

        def allocate(available):
            widths = {
                key: max(minimums[key], manual_widths.get(key, preferred_widths[key]))
                for key in columns if key != "task"
            }
            reserved = sum(max(minimums[key], manual_widths.get(key, minimums[key]))
                           for key in columns if key != "task")
            # A wider window must actually reveal more of the task name.
            # After column minima and deliberate user widths, reserve half
            # of spare automatic space for the elastic filename; otherwise
            # the optional date prefix and source width can consume every
            # added pixel while the filename stays clipped to its minimum.
            spare = max(0, available - reserved - minimums["task"])
            task_target = minimums["task"] + spare // 2
            excess = max(0, sum(widths.values()) + task_target - available)
            for key in ("source", "when", "recovery", "quality", "state"):
                if key not in manual_widths:
                    reduction = min(excess, widths[key] - minimums[key])
                    widths[key] -= reduction
                    excess -= reduction
            widths["task"] = max(minimums["task"], available - sum(widths.values()))
            for key, width in widths.items():
                if int(tree.column(key, "width")) != width:
                    tree.column(key, width=width)
            automatic_widths.update(widths)

        # The widget's outer width includes theme-dependent border/padding.
        # A provisional layout yields the actual interior width through Tk's
        # own xview fractions; unlike a fixed border allowance this holds for
        # different Tk themes and native scaling. This runs only on resize,
        # so manually widening a heading still gives real horizontal scroll.
        available = max(0, event.width)
        allocate(available)
        first, last = tree.xview()
        if last - first < 1.0:
            total = sum(int(tree.column(key, "width")) for key in columns)
            visible = max(0, round(total * (last - first)))
            if visible < available:
                allocate(visible)
        sync_time_density()
        if cell_projection_changed is not None:
            cell_projection_changed()

    tree.bind("<ButtonRelease-1>", sync_time_density, add="+")
    tree.bind("<Configure>", fit_tree_columns, add="+")

    # Preserve the full details and advice rather than an unbounded label
    # eating the table/actions in high-DPI or long-source situations.
    detail_card = tk.Frame(shell, bg=ui.PANEL, padx=LAYOUT["inline"], pady=LAYOUT["micro"],
                           highlightthickness=1, highlightbackground=ui.BORDER_SOFT)
    detail_card.pack(before=card, side="bottom", fill="x", pady=(LAYOUT["inline"], 0))
    detail_var = tk.StringVar(value="选择一个任务查看详情。")
    advice_var = tk.StringVar(value="")
    integrity_first = False
    advice_first = False
    safety_notice = ""
    footer = None
    detail_metrics = tkfont.Font(master=dialog, font=font("caption"))
    detail_text = tk.Text(detail_card, height=2, wrap="word", font=font("caption"), bg=ui.PANEL, fg=ui.TEXT,
                          selectbackground=ui.COLOR["selection_fill"], selectforeground=ui.COLOR["selection_text"],
                          relief="flat", bd=0, highlightthickness=1, highlightbackground=ui.PANEL, highlightcolor=ui.FOCUS,
                          takefocus=True, padx=LAYOUT["micro"], pady=LAYOUT["micro"], width=1, state="disabled")
    detail_scroll = ttk.Scrollbar(detail_card, orient="vertical", command=detail_text.yview, style="Galaxy.Vertical.TScrollbar")
    detail_text.configure(yscrollcommand=detail_scroll.set)
    detail_scroll.pack(side="right", fill="y")
    detail_text.pack(side="left", fill="both", expand=True)
    detail_text.tag_configure("advice", foreground=ui.CYAN)
    # Break long CJK recovery sentences without altering the original
    # text or the word wrapping of technical metadata.
    detail_text.tag_configure("priority", wrap="char")
    detail_text.tag_configure("title", font=font("caption", bold=True), foreground=ui.TEXT)
    detail_signature = None
    detail_scope: tuple[tuple[str, ...], ...] = ()
    previous_detail_scope: tuple[tuple[str, ...], ...] | None = None
    compact_layout = None
    roomy_layout = False

    dense_anchor_after = None
    dense_anchor_pending = None

    def capture_dense_anchor(*, detail_resize=False, require_tree_focus=False):
        # Only a *previously fully visible*, focused, single selection may be
        # kept in view when the detail/compact toolbar takes more space.
        # Never reveal an intentionally offscreen selection or change focus.
        if not dense_layout and not detail_resize:
            return None
        if require_tree_focus and dialog.focus_displayof() is not tree:
            return None
        iid = tree.focus()
        if not iid or tree.selection() != (iid,):
            return None
        bounds = tree.bbox(iid)
        height = tree.winfo_height()
        if not bounds or bounds[1] < 0 or bounds[1] + bounds[3] > height:
            return None
        if require_tree_focus:
            x = max(1, min(12, tree.winfo_width() - 2))
            y = bounds[1] + bounds[3] // 2
            if (tree.identify_row(y) != iid or
                    dialog.winfo_containing(tree.winfo_rootx() + x, tree.winfo_rooty() + y) is not tree):
                return None
        row = row_by_iid.get(iid)
        if row is None:
            return None
        return iid, _row_identity(row), height, tree.yview()[0], detail_resize, require_tree_focus

    def cancel_dense_anchor(_event=None):
        nonlocal dense_anchor_after, dense_anchor_pending
        dense_anchor_pending = None
        if dense_anchor_after is not None:
            try:
                dialog.after_cancel(dense_anchor_after)
            except tk.TclError:
                pass
            dense_anchor_after = None

    def restore_dense_anchor(anchor):
        nonlocal dense_anchor_after, dense_anchor_pending
        if anchor is None:
            return
        cancel_dense_anchor()
        dense_anchor_pending = anchor
        # Observe the actual tree Configure instead of guessing when nested
        # pack/grid layout will settle. Expire a no-op resize intent quickly.
        dense_anchor_after = dialog.after(180, cancel_dense_anchor)

    def after_dense_tree_resize(event):
        if dense_anchor_pending is None:
            return
        iid, identity, old_height, first, detail_resize, require_tree_focus = dense_anchor_pending
        if event.height >= old_height:
            return
        row = row_by_iid.get(iid)
        if ((not dense_layout and not detail_resize) or row is None or _row_identity(row) != identity
                or tree.focus() != iid or tree.selection() != (iid,)
                or (require_tree_focus and dialog.focus_displayof() is not tree)
                or abs(tree.yview()[0] - first) > 1e-6):
            cancel_dense_anchor()
            return
        bounds = tree.bbox(iid)
        clipped = not bounds or bounds[1] < 0 or bounds[1] + bounds[3] > tree.winfo_height()
        first_visible, last_visible = tree.yview()
        if require_tree_focus and (not clipped or last_visible <= first_visible):
            # A density switch can produce several real Configure events:
            # an early smaller tree may still show the row completely, or
            # momentarily have *no* complete body row (equal yview bounds).
            # Scrolling during that zero-capacity frame can skip the target
            # when the final viewport opens. Keep this original, expiring
            # intent without scrolling; user input/focus, changed identity
            # or the existing short expiry still cancel it.
            return
        cancel_dense_anchor()
        if clipped:
            tree.see(iid)
            # Some Tk themes regard a row clipped by one pixel as already
            # seen. In that case move only one row, not a whole viewport.
            bounds = tree.bbox(iid)
            if bounds and bounds[1] + bounds[3] > tree.winfo_height():
                tree.yview_scroll(1, "units")
            elif bounds and bounds[1] < 0:
                tree.yview_scroll(-1, "units")

    tree.bind("<Configure>", after_dense_tree_resize, add="+")
    for sequence in ("<ButtonPress-1>", "<Button-4>", "<Button-5>", "<MouseWheel>", "<KeyPress>"):
        tree.bind(sequence, cancel_dense_anchor, add="+")
    for bar in (vertical, horizontal):
        bar.bind("<ButtonPress-1>", cancel_dense_anchor, add="+")
        bar.bind("<B1-Motion>", cancel_dense_anchor, add="+")
    dialog.bind("<Destroy>", lambda event: cancel_dense_anchor() if event.widget is dialog else None, add="+")

    def detail_line_budget(min_rows):
        # Derive spare height from the actual window and Tk's native
        # requested chrome/row sizes. Reserve the horizontal scrollbar
        # only while the real column layout requires it.
        # This budget is independent of selected text and scroll position.
        if footer is None or dialog.winfo_height() < 10 or footer.winfo_width() < 10:
            return None

        def inset(widget):
            return 2 * sum(widget.winfo_pixels(widget.cget(key))
                           for key in ("pady", "borderwidth", "highlightthickness"))

        space = LAYOUT["micro"] if dense_layout else LAYOUT["inline"]
        row_height = int(style.lookup("Galaxy.TaskCenter.Treeview", "rowheight"))
        table_chrome = max(0, tree.winfo_reqheight() - row_height * int(tree.cget("height")))
        scroll_height = horizontal.winfo_reqheight() if horizontal.winfo_manager() == "grid" else 0
        fixed = (inset(shell) + heading.winfo_reqheight() + filters.winfo_reqheight()
                 + 4 * space + footer.winfo_reqheight() + inset(card)
                 + scroll_height + table_chrome + min_rows * row_height
                 + inset(detail_card) + inset(detail_text))
        return max(0, (dialog.winfo_height() - fixed) // detail_metrics.metrics("linespace"))

    def fit_detail(_event=None):
        has_priority_advice = advice_first and bool(advice_var.get())
        has_integrity_advice = integrity_first and has_priority_advice
        current_metrics = dense_layout and len(detail_scope) == 1 and detail_scope[0][0] == "active"
        compact_details = compact_layout or dense_layout
        if roomy_layout:
            available = detail_line_budget(6)
            height = min(5, max(3, available)) if available is not None else 3
        elif has_integrity_advice or current_metrics or not compact_details:
            # Preserve the established integrity and active-metric viewport.
            height = 2
        elif has_priority_advice:
            available = detail_line_budget(2)
            height = 2 if available is not None and available >= 2 else 1
        else:
            height = 1
        wrap = "char" if has_integrity_advice else "word"
        resized = int(detail_text.cget("height")) != height
        anchor = capture_dense_anchor(detail_resize=True) if resized else None
        if resized or detail_text.cget("wrap") != wrap:
            detail_text.configure(wrap=wrap, height=height)
        restore_dense_anchor(anchor)

    detail_budget_changed = fit_detail

    def render_details():
        nonlocal detail_signature, previous_detail_scope
        signature = (detail_var.get(), advice_var.get(), integrity_first, advice_first, safety_notice)
        same_selection = detail_scope == previous_detail_scope
        if signature == detail_signature and same_selection:
            return
        # A task can refresh every 750 ms. Preserve the user's reading
        # position. Only a newly actionable selection or changed real
        # safety notice takes priority over the old reading position.
        keep_position = same_selection and detail_signature is not None and not (
            (signature[3] and not detail_signature[3])
            or (signature[4] and signature[4] != detail_signature[4])
        )
        first, last = detail_text.yview()
        top_index = detail_text.index("@0,0")
        detail_signature = signature
        previous_detail_scope = detail_scope
        fit_detail()
        detail_text.configure(state="normal")
        detail_text.delete("1.0", "end")

        def insert_summary():
            title_line, split, rest = signature[0].partition("\n")
            detail_text.insert("end", title_line, "title")
            if split:
                detail_text.insert("end", split + rest)

        if signature[3] and signature[1]:
            detail_text.insert("end", signature[1] + "\n", ("advice", "priority"))
            insert_summary()
        else:
            insert_summary()
            if signature[1]:
                detail_text.insert("end", "\n" + signature[1], "advice")
        detail_text.configure(state="disabled")
        if keep_position and first > 0:
            if last >= 1:
                # Immediately after replacing wrapped text Tk's total pixel
                # height is still estimated. A fraction-based scroll can
                # stop above the end; target the exact native final index.
                detail_text.see("end-1c")
            else:
                detail_text.yview(top_index)
        else:
            detail_text.yview_moveto(0)

    render_details()

    normal_footer_counterfactual = None
    density_action_texts = ()
    density_recheck_after = None
    last_density_context = None

    def normal_minimum_height(width, compact, roomy):
        """Native normal-layout budget, independent of the current density.

        The ordinary surface must have room for two complete list rows and
        two detail lines (the existing roomy target is six rows/three
        detail lines). Keep the decision based on its proposed geometry,
        never on the shorter actual dense heading/footer that results.
        """
        if normal_footer_counterfactual is None:
            return None

        def inset(widget, axis, padding=None):
            if padding is None:
                padding = widget.winfo_pixels(widget.cget("pad" + axis))
            return 2 * (padding + widget.winfo_pixels(widget.cget("borderwidth"))
                        + widget.winfo_pixels(widget.cget("highlightthickness")))

        def wrapped_label_height(widget, text, wrap, metrics):
            # Same normal Label font and intended wrap allocation. Count
            # complete rendered lines without changing a live Label.
            lines = 0
            for physical in text.split("\n"):
                rest = physical
                while metrics.measure(rest) > wrap and len(rest) > 1:
                    lo, hi = 1, len(rest)
                    while lo < hi:
                        mid = (lo + hi + 1) // 2
                        if metrics.measure(rest[:mid]) <= wrap:
                            lo = mid
                        else:
                            hi = mid - 1
                    cut = rest[:lo].rfind(" ")
                    rest = rest[cut if cut > 0 else lo:].lstrip()
                    lines += 1
                lines += 1
            return lines * metrics.metrics("linespace") + inset(widget, "y")

        # The normal heading uses a title/counts row and its original
        # introductory row, not the currently mapped dense arrangement.
        heading_width = max(1, width - inset(shell, "x") - LAYOUT["micro"])
        title_font = tkfont.Font(master=dialog, font=font("title_sm" if compact else "title", bold=True))
        summary_font = tkfont.Font(master=dialog, font=summary.cget("font"))
        intro_font = tkfont.Font(master=dialog, font=introduction.cget("font"))
        title_width = title_font.measure(str(title.cget("text"))) + inset(title, "x")
        summary_width = max(1, heading_width - title_width - LAYOUT["content"])
        heading_height = (
            max(title_font.metrics("linespace") + inset(title, "y"),
                wrapped_label_height(summary, summary_var.get(), summary_width, summary_font))
            + LAYOUT["micro"]
            + wrapped_label_height(introduction, retry_feedback_text or full_introduction, heading_width, intro_font)
        )
        normal_footer_height = normal_footer_counterfactual(max(1, width - inset(shell, "x")))
        if normal_footer_height is None:
            return None
        row_height = int(style.lookup("Galaxy.TaskCenter.Treeview", "rowheight"))
        table_chrome = max(0, tree.winfo_reqheight() - row_height * int(tree.cget("height")))
        # Reserve naturally necessary horizontal chrome at this width; a
        # user widening a column is still handled by the real detail budget
        # without changing the window's density or overriding manual widths.
        table_width = width - inset(shell, "x") - inset(card, "x") - vertical.winfo_reqwidth()
        minimum_columns = sum(int(tree.column(key, "minwidth")) for key in columns)
        # Width is the same in either density. When that actual native
        # width has settled, manual column expansion may also require a
        # real horizontal bar. Do not use the old width's bar during resize
        # or reset a user's manual column widths.
        settled_width = abs(tree.winfo_width() - table_width) <= 2
        actual_scroll = settled_width and horizontal.winfo_manager() == "grid"
        scroll_height = horizontal.winfo_reqheight() if minimum_columns > table_width or actual_scroll else 0
        # Mirror detail_line_budget, but substitute the proposed NORMAL
        # chrome/spacing, independently of dense's currently live padding.
        rows, lines = (6, 3) if roomy else (2, 2)
        return (inset(shell, "y", LAYOUT["content"]) + heading_height + filters.winfo_reqheight()
                + 4 * LAYOUT["inline"] + normal_footer_height + inset(card, "y", LAYOUT["inline"])
                + scroll_height + table_chrome + rows * row_height
                + inset(detail_card, "y", LAYOUT["micro"]) + inset(detail_text, "y")
                + lines * detail_metrics.metrics("linespace"))

    def compact_vertical(event=None):
        nonlocal compact_layout, roomy_layout, dense_layout, last_density_context
        if event is not None and event.widget is not dialog:
            return
        width = event.width if event is not None else dialog.winfo_width()
        height = event.height if event is not None else dialog.winfo_height()
        scaling = float(dialog.tk.call("tk", "scaling"))
        compact = height < 650 and scaling > 1.8
        roomy = height >= max(700, 300 + 180 * scaling)
        # This stamp covers only actual changes to the proposed NORMAL
        # layout, not its current dense result (no height feedback loop).
        context = (width, height, scaling, summary_var.get(), retry_feedback_text,
                   density_action_texts, filters.winfo_reqheight(), tree.winfo_width(),
                   horizontal.winfo_manager() == "grid", normal_footer_counterfactual is not None)
        if context == last_density_context:
            fit_detail()
            return
        last_density_context = context
        # Below the existing 900px compact profile, three rows of disabled
        # controls used to consume almost the entire 520px-high viewport.
        # Very small physical windows also need the applicable-action surface
        # at 100/125% DPI. Keep their existing body font/44px controls; size,
        # not display scaling alone, determines whether the table can breathe.
        ultra_small = width < 700 and height < 460
        # Choose the ordinary surface whenever its predicted native
        # chrome can preserve two complete table rows plus two detail
        # lines. In high DPI both narrow AND wide-short windows can need
        # dense controls; neither a fixed height nor a width alone is a
        # reliable criterion. Never measure the currently dense result.
        required = normal_minimum_height(width, compact, roomy) if scaling > 1.8 else None
        needs_dense = (height < required if required is not None
                       else compact and width < 875 and height < 570)
        dense = (scaling > 1.8 and needs_dense) or ultra_small
        if compact == compact_layout and roomy == roomy_layout and dense == dense_layout:
            fit_detail()
            return
        changed_density = dense != dense_layout
        density_anchor = (capture_dense_anchor(detail_resize=True, require_tree_focus=True)
                          if changed_density else None)
        compact_layout, roomy_layout, dense_layout = compact, roomy, dense
        title.configure(font=font("title_sm" if compact else "title", bold=True))
        if changed_density:
            if dense:
                # Keep the important restoration warning beside the title;
                # the full task counts have their own uninterrupted row.
                introduction.configure(text=retry_feedback_text or compact_introduction, anchor="e", justify="right")
                introduction.grid_configure(row=0, column=1, columnspan=1, sticky="ne", padx=(LAYOUT["content"], 0), pady=0)
                summary.configure(anchor="w", justify="left")
                summary.grid_configure(row=1, column=0, columnspan=2, sticky="ew", padx=0, pady=(LAYOUT["micro"], 0))
            else:
                introduction.configure(text=retry_feedback_text or full_introduction, anchor="w", justify="left")
                introduction.grid_configure(row=1, column=0, columnspan=2, sticky="ew", padx=0, pady=(LAYOUT["micro"], 0))
                summary.configure(anchor="e", justify="right")
                summary.grid_configure(row=0, column=1, columnspan=1, sticky="ne", padx=(LAYOUT["content"], 0), pady=0)
            space = LAYOUT["micro"] if dense else LAYOUT["inline"]
            shell.configure(pady=LAYOUT["inline"] if dense else LAYOUT["content"])
            filters.pack_configure(pady=(space, space))
            card.configure(pady=LAYOUT["micro"] if dense else LAYOUT["inline"])
            detail_card.configure(pady=max(1, LAYOUT["micro"] // 2) if dense else LAYOUT["micro"])
            detail_card.pack_configure(pady=(space, 0))
            footer.pack_configure(pady=(space, 0))
            layout_actions()
        # The title changes size on crossing the compact height boundary.
        # A same-width heading may not emit Configure, so its normal count
        # allocation must be rewrapped explicitly even without density change.
        wrap_heading()
        fit_detail()
        # Expanding the ordinary footer can shrink the table even when the
        # window grew. Keep only a previously fully visible actual tree
        # selection, never a deliberately scrolled-off row.
        if density_anchor is not None:
            restore_dense_anchor(density_anchor)

    def recheck_density():
        nonlocal density_recheck_after
        density_recheck_after = None
        if _window_exists(dialog):
            compact_vertical()

    def schedule_density_recheck(_event=None):
        nonlocal density_recheck_after
        if (density_recheck_after is None and _window_exists(dialog)
                and float(dialog.tk.call("tk", "scaling")) > 1.8):
            density_recheck_after = dialog.after_idle(recheck_density)

    density_budget_changed = schedule_density_recheck
    dialog.bind("<Configure>", compact_vertical, add="+")

    row_by_iid: dict[str, dict[str, Any]] = {}
    painted_by_iid: dict[str, tuple[str, ...]] = {}
    painted_geometry_by_iid = {}
    projected_columns = (("source", 1), ("task", 4), ("recovery", 5))
    projection_geometry = None
    projection_font = None
    projection_after = None
    projection_batch_after = None
    projection_epoch = 0
    projection_rows = ()
    projection_cursor = 0
    syncing_projection = False
    hover_key = None
    hover_after = None
    hover_tip = None
    glyph_reliability = {}
    def native_measure(value, _wrap=0):
        # The bounded caches avoid native probing for ordinary cells. A
        # fallback probe is synchronous and transient, never a hidden,
        # persistent Label in the Task Center layout.
        probe = tk.Label(dialog, font=cell_font, text=value, padx=0, pady=0, bd=0,
                         highlightthickness=0, wraplength=0, takefocus=False)
        try:
            return probe.winfo_reqwidth(), probe.winfo_reqheight()
        finally:
            probe.destroy()

    @lru_cache(maxsize=8192)
    def safe_measure(value):
        width = cell_metrics.measure(value)
        # Some Tk/X11 color-font fallback runs return negative or corrupted
        # advances. Such a value is never evidence that text fits.
        line_height = projection_font[1] if projection_font is not None else cell_metrics.metrics("linespace")
        return float("inf") if value and (width <= 0 or width > max(64, len(value) * line_height * 4)) else width

    @lru_cache(maxsize=4096)
    def clusters_for(value):
        from desktop_native_v17 import _status_clusters
        return tuple(_status_clusters(value))

    def fit_cell_count(clusters, width, measure, *, suffix=False):
        # Estimate candidate boundaries from cached standalone native
        # cluster advances rather than repeated Tcl substring measurement.
        # _cell_display verifies the actual shaped final text and shortens
        # it at whole-cluster boundaries if kerning increases its width.
        total = 0
        count = 0
        for cluster in reversed(clusters) if suffix else clusters:
            advance = measure(cluster)
            if total + advance > width:
                break
            total += advance
            count += 1
        return count

    def unreliable_glyph(cluster):
        from desktop_native_v17 import _status_native_glyph_unreliable
        if cluster not in glyph_reliability:
            if len(glyph_reliability) >= 128:
                return True
            try:
                height = projection_font[1]
                glyph_reliability[cluster] = _status_native_glyph_unreliable(
                    cluster, cell_metrics, height, 0, native_measure, cell_metrics.measure("M"))
            except (tk.TclError, ValueError):
                glyph_reliability[cluster] = True
        return glyph_reliability[cluster]

    @lru_cache(maxsize=4096)
    def measured_cell(value, budget, middle, code):
        from desktop_native_v17 import _status_fallback_candidate
        result = _cell_display(value, budget, safe_measure, middle=middle, code=code, unreliable=unreliable_glyph,
                               fit_count=fit_cell_count, clusters_for=clusters_for)
        if _status_fallback_candidate(result):
            width, height = native_measure(result)
            nominal = safe_measure(result)
            if width <= 0 or width > budget or abs(width - nominal) > 2 or height > projection_font[1] + 8:
                result = _cell_display(value, budget, safe_measure, middle=middle, code=code, unreliable=lambda _: True,
                                       fit_count=fit_cell_count, clusters_for=clusters_for)
        return result

    def column_geometry():
        nonlocal projection_font
        signature = (tuple(sorted(cell_metrics.actual().items())), cell_metrics.metrics("linespace"),
                     float(dialog.tk.call("tk", "scaling")))
        if signature != projection_font:
            measured_cell.cache_clear()
            safe_measure.cache_clear()
            clusters_for.cache_clear()
            glyph_reliability.clear()
            projection_font = signature
        # Actual column allocation minus the same 16px breathing room
        # already used by the existing heading/recovery minima.
        return signature, tuple(max(0, int(tree.column(key, "width")) - 16) for key, _ in projected_columns)

    def visual_values(raw, row, geometry, *, previous=None, displayed=None, prior_geometry=None):
        values = list(raw)
        code = str(row.get("queueDisplayCode") or "") if row.get("kind") == "queued" else ""
        for position, ((key, index), width) in enumerate(zip(projected_columns, geometry[1])):
            # A progress-only update or an unaffected column width must
            # not reread an unchanged font even after a cache eviction.
            unchanged_geometry = (prior_geometry is not None and prior_geometry[0] == geometry[0]
                                  and prior_geometry[1][position] == width)
            if (unchanged_geometry and previous is not None and displayed is not None
                    and previous[index] == raw[index]):
                values[index] = displayed[index]
            else:
                values[index] = measured_cell(raw[index], width, key != "recovery", code if key == "task" else "")
        return tuple(values)

    def raw_values(iid):
        row = row_by_iid.get(iid)
        return _tree_values(row, short_time=short_time) if row is not None else None

    # Presentation-neutral snapshot for local full-field disclosure. Only
    # the six existing public table values, never the original job payload.
    dialog._task_center_row_values = raw_values

    def full_cell(iid, column):
        raw = raw_values(iid)
        if raw is None:
            return None
        row = row_by_iid[iid]
        index = dict(projected_columns)[column]
        value = raw[index]
        shown = str(tree.set(iid, column))
        if shown == value:
            return None
        full = str(row.get("labelDetail") or value) if column == "task" and row.get("kind") != "queued" else value
        return iid, _row_identity(row), column, full, value, shown, int(tree.column(column, "width"))

    def hide_cell_hover(_event=None):
        nonlocal hover_key, hover_after, hover_tip
        hover_key = None
        if hover_after is not None:
            try:
                dialog.after_cancel(hover_after)
            except tk.TclError:
                pass
            hover_after = None
        if hover_tip is not None:
            try:
                hover_tip.destroy()
            except tk.TclError:
                pass
            hover_tip = None

    cell_hover_cancel = hide_cell_hover

    def hover_hit(x, y):
        if tree.identify_region(x, y) != "cell":
            return None
        column_id = tree.identify_column(x)
        if not column_id.startswith("#"):
            return None
        index = int(column_id[1:]) - 1
        if not 0 <= index < len(columns) or columns[index] not in dict(projected_columns):
            return None
        iid = tree.identify_row(y)
        if not iid:
            return None
        bounds = tree.bbox(iid, columns[index])
        if not bounds or bounds[1] < 0 or bounds[1] + bounds[3] > tree.winfo_height():
            return None
        return full_cell(iid, columns[index])

    def show_cell_hover(wanted):
        nonlocal hover_after, hover_tip
        hover_after = None
        if hover_key != wanted or not _window_exists(dialog) or not tree.winfo_viewable():
            return
        px, py = tree.winfo_pointerxy()
        x, y = px - tree.winfo_rootx(), py - tree.winfo_rooty()
        if dialog.winfo_containing(px, py) is not tree or hover_hit(x, y) != wanted:
            hide_cell_hover()
            return
        iid, _identity, column, value, _raw, _shown, _width = wanted
        bounds = tree.bbox(iid, column)
        if not bounds:
            hide_cell_hover()
            return
        # One restrained, non-grabbing tip positioned away from the cell,
        # inside the physical screen and above the action footer.
        tip = tk.Toplevel(dialog, takefocus=False, bg=ui.BORDER_SOFT)
        tip.withdraw()
        tip.overrideredirect(True)
        padding = LAYOUT["inline"]
        max_width = max(1, min(int(dialog.winfo_width() * .80), dialog.winfo_screenwidth() - 2 * padding))
        body = tk.Label(tip, text=value, font=font("caption"), bg=ui.PANEL, fg=ui.TEXT,
                        justify="left", anchor="w", padx=padding, pady=padding,
                        wraplength=max(1, max_width - 2 * padding - 2), takefocus=False)
        body.pack(fill="both", expand=True, padx=1, pady=1)
        hint = tk.Label(tip, text="F2 查看选中任务完整信息", font=font("caption"), bg=ui.PANEL,
                        fg=ui.MUTED, anchor="w", padx=padding, pady=LAYOUT["micro"], takefocus=False)
        hint.pack(fill="x", padx=1, pady=(0, 1))

        def size_and_position():
            width = max(body.winfo_reqwidth(), hint.winfo_reqwidth()) + 2
            height = body.winfo_reqheight() + hint.winfo_reqheight() + 3
            left = max(0, dialog.winfo_rootx() + padding)
            right = min(dialog.winfo_screenwidth(), dialog.winfo_rootx() + dialog.winfo_width() - padding)
            top = max(0, dialog.winfo_rooty() + padding)
            bottom = min(dialog.winfo_screenheight(), footer.winfo_rooty() - padding)
            cell_top = tree.winfo_rooty() + bounds[1]
            below = cell_top + bounds[3] + LAYOUT["micro"]
            above = cell_top - height - LAYOUT["micro"]
            top_y = below if below + height <= bottom else above if above >= top else None
            if top_y is None or width > right - left:
                return None
            return width, height, max(left, min(px, right - width)), top_y

        position = size_and_position()
        if position is None:
            # An arbitrary unbounded field cannot always fit in a transient
            # screen tip. Be explicit rather than clipping the full preview.
            body.configure(text="字段较长，选中任务后按 F2 查看全部内容")
            position = size_and_position()
        if position is None:
            tip.destroy()
            hide_cell_hover()
            return
        width, height, root_x, root_y = position
        tip.geometry(f"{width}x{height}+{root_x}+{root_y}")
        hover_tip = tip
        tip.deiconify()

    def cell_motion(event):
        nonlocal hover_key, hover_after
        wanted = hover_hit(event.x, event.y)
        if wanted == hover_key:
            return
        hide_cell_hover()
        if wanted is not None:
            hover_key = wanted
            hover_after = dialog.after(450, lambda: show_cell_hover(wanted))

    def paint_for_geometry(iid):
        row = row_by_iid.get(iid)
        prior_geometry = painted_geometry_by_iid.get(iid)
        if row is None or projection_geometry is None or prior_geometry == projection_geometry:
            return
        raw = _tree_values(row, short_time=short_time)
        prior = painted_by_iid.get(iid)
        values = visual_values(raw, row, projection_geometry, previous=raw, displayed=prior,
                               prior_geometry=prior_geometry)
        if prior != values:
            tree.item(iid, values=values)
            painted_by_iid[iid] = values
        painted_geometry_by_iid[iid] = projection_geometry

    def sync_visible_cells(_event=None):
        nonlocal syncing_projection
        if syncing_projection or projection_batch_after is None and not projection_rows:
            return
        count = len(row_by_iid)
        if not count:
            return
        syncing_projection = True
        try:
            # Native Treeview fractions describe the current flat row range.
            # Include a small boundary on both sides for partial/theme rows
            # and for an immediately arriving next scroll step.
            first, last = tree.yview()
            lower = max(0, int(count * first) - 2)
            upper = min(count, int(count * last) + 3)
            for index in range(lower, upper):
                paint_for_geometry(str(index))
        finally:
            syncing_projection = False

    cell_projection_scrolled = sync_visible_cells

    def cancel_projection_batch():
        nonlocal projection_batch_after, projection_epoch, projection_rows, projection_cursor
        projection_epoch += 1
        projection_rows = ()
        projection_cursor = 0
        if projection_batch_after is not None:
            try:
                dialog.after_cancel(projection_batch_after)
            except tk.TclError:
                pass
            projection_batch_after = None

    def project_offscreen(epoch):
        nonlocal projection_batch_after, projection_cursor, projection_rows
        if epoch != projection_epoch or not _window_exists(dialog):
            return
        projection_batch_after = None
        # A visible row is painted synchronously by the real scroll path.
        # Yield between bounded batches of the remaining native cell updates.
        deadline = time.perf_counter() + .008
        steps = 0
        while projection_cursor < len(projection_rows) and steps < 64:
            if steps and time.perf_counter() >= deadline:
                break
            paint_for_geometry(projection_rows[projection_cursor])
            projection_cursor += 1
            steps += 1
        if projection_cursor < len(projection_rows):
            projection_batch_after = dialog.after(8, lambda: project_offscreen(epoch))
        else:
            projection_rows = ()

    def begin_projection_batch():
        nonlocal projection_rows, projection_batch_after
        cancel_projection_batch()
        # Assign the current model order before syncing so it also works
        # in the resize callback itself, before the idle draw.
        projection_rows = tuple(row_by_iid)
        sync_visible_cells()
        projection_rows = tuple(iid for iid in projection_rows
                                if painted_geometry_by_iid.get(iid) != projection_geometry)
        if projection_rows:
            epoch = projection_epoch
            projection_batch_after = dialog.after(8, lambda: project_offscreen(epoch))

    def update_cell_projections():
        nonlocal projection_geometry, projection_after
        projection_after = None
        if not _window_exists(dialog):
            return
        geometry = column_geometry()
        if geometry != projection_geometry:
            projection_geometry = geometry
            hide_cell_hover()
            begin_projection_batch()

    def schedule_cell_projections(_event=None):
        nonlocal projection_after
        if projection_after is None:
            projection_after = dialog.after_idle(update_cell_projections)

    def immediate_geometry_change():
        nonlocal projection_after
        # The layout function has committed the real column widths.
        # Paint current rows before Tk's next native draw.
        if projection_after is not None:
            try:
                dialog.after_cancel(projection_after)
            except tk.TclError:
                pass
            projection_after = None
        update_cell_projections()

    cell_projection_changed = immediate_geometry_change
    cell_projection_x_changed = schedule_cell_projections
    tree.bind("<ButtonRelease-1>", schedule_cell_projections, add="+")
    tree.bind("<Motion>", cell_motion, add="+")
    tree.bind("<Leave>", hide_cell_hover, add="+")
    tree.bind("<Configure>", hide_cell_hover, add="+")
    dialog.bind("<Configure>", lambda event: hide_cell_hover() if event.widget is dialog else None, add="+")

    last_signature: tuple[tuple[tuple[str, ...], tuple[str, ...]], ...] = ()
    last_total_count = -1
    last_filter_scope: tuple[str, str] | None = None
    last_history_generation: int | None = None
    terminal_origin: _TerminalOrigin | None = None
    terminal_follow: tuple[_TerminalOrigin, float] | None = None
    terminal_blocked_token: object | None = None
    terminal_arm_after = None
    terminal_click_token: object | None = None

    def cancel_terminal_follow(_event=None):
        nonlocal terminal_follow
        terminal_follow = None

    def terminal_selected_token():
        try:
            iid = tree.focus()
            row = row_by_iid.get(iid)
            return (row.get("uiRunToken") if row and row.get("kind") == "active"
                    and tree.selection() == (iid,) else None)
        except tk.TclError:
            return None

    def terminal_actual_focus():
        try:
            return dialog.focus_get()
        except (KeyError, tk.TclError):
            return None

    def arm_terminal_origin():
        nonlocal terminal_origin, terminal_blocked_token, terminal_arm_after
        terminal_arm_after = None
        token = terminal_selected_token()
        if (token is not None and terminal_actual_focus() is tree
                and last_filter_scope == ("", "") and last_history_generation is not None
                and last_history_generation == history_generation()):
            # A real deliberate row/navigation gesture may re-arm the same
            # run, even if Tk leaves its logical selection unchanged.
            terminal_blocked_token = None
            terminal_origin = _TerminalOrigin(token, last_history_generation, _history_ids(row_by_iid.values()))

    def invalidate_terminal_intent(event=None):
        nonlocal terminal_origin, terminal_blocked_token, terminal_arm_after, terminal_click_token
        hide_cell_hover()
        had_pending = terminal_follow is not None
        if event is None or event.type != tk.EventType.FocusOut:
            terminal_click_token = None
        cancel_terminal_follow()
        if terminal_arm_after is not None:
            try:
                dialog.after_cancel(terminal_arm_after)
            except tk.TclError:
                pass
            terminal_arm_after = None
        token = terminal_selected_token()
        # A stale action press aimed at the already-finished selected run
        # is still intent about that run, not a new task choice. Preserve
        # the exact-history handoff while refresh_selection rejects the
        # original action. Never exempt another control or a pending frame.
        if (not had_pending and event is not None and token is not None
                and terminal_origin is not None and terminal_origin.token is token
                and not task_ui_run_still_owned(window, token)
                and task_ui_terminal(window, token) is not None
                and (event.widget in (details_button, active_pause_button, copy_button)
                     or (event.type == tk.EventType.FocusOut
                         and terminal_actual_focus() in (details_button, active_pause_button, copy_button)))):
            return
        if terminal_origin is not None:
            terminal_blocked_token = terminal_origin.token
        elif token is not None:
            terminal_blocked_token = token
        terminal_origin = None
        if (event is not None and event.widget is tree and event.type == tk.EventType.KeyPress
                and event.keysym in {"Up", "Down", "Home", "End"}):
            # Run after actual native/explicit selection keys only. Prior
            # and Next scroll the viewport without choosing the old row.
            # Another user gesture cancels this idle intent beforehand.
            terminal_arm_after = dialog.after_idle(arm_terminal_origin)

    footer = tk.Frame(shell, bg=ui.BG)
    # Tk pack allocates this fixed operation area before the flexible table.
    # Every actual label keeps its measured target width, even when wrapping.
    footer.pack(before=detail_card, side="bottom", fill="x", pady=(LAYOUT["inline"], 0))
    action_widgets = []
    action_signature = None
    action_hint = None

    normal_action_font = tkfont.Font(master=dialog, font=font("body_sm", bold=True))
    compact_action_font = tkfont.Font(master=dialog, font=font("caption", bold=True))

    def measure_normal_footer(width):
        if not action_widgets:
            return None
        # All fourteen ordinary controls, regardless of current selection
        # or dense's mapped subset. Derive their native residual border/
        # internal spacing from actual widget requests, and substitute the
        # exact ordinary font/padding plan used by layout_actions below.
        current_fonts = {}
        native = []
        for button in action_widgets:
            descriptor = str(button.cget("font"))
            if descriptor not in current_fonts:
                current_fonts[descriptor] = tkfont.Font(master=dialog, font=button.cget("font"))
            metric = current_fonts[descriptor]
            text = str(button.cget("text"))
            px = button.winfo_pixels(button.cget("padx"))
            py = button.winfo_pixels(button.cget("pady"))
            border = 2 * (button.winfo_pixels(button.cget("bd"))
                          + button.winfo_pixels(button.cget("highlightthickness")))
            native.append((text, border,
                           max(0, button.winfo_reqwidth() - metric.measure(text) - 2 * px),
                           max(0, button.winfo_reqheight() - metric.metrics("linespace") - 2 * py)))

        def measure(metrics, small=False):
            widths, heights = [], []
            for text, border, extra_x, extra_y in native:
                linespace = metrics.metrics("linespace")
                py = max(4, (44 - linespace - border + 1) // 2)
                px = LAYOUT["micro"] + 1 if small else 11
                widths.append(metrics.measure(text) + 2 * px + extra_x)
                heights.append(linespace + 2 * py + extra_y)
            gap = LAYOUT["micro"]
            rows = 1
            used = 0
            for size in widths:
                if used and used + gap + size > width:
                    rows += 1
                    used = 0
                used += size + (gap if used else 0)
            return rows, rows * max(heights) + (rows - 1) * gap

        rows, height = measure(normal_action_font)
        if rows > 2:
            _, height = measure(compact_action_font, small=True)
        return height

    normal_footer_counterfactual = measure_normal_footer

    def layout_actions(_event=None):
        nonlocal action_signature, action_hint, density_action_texts
        width = footer.winfo_width()
        if width < 10 or not action_widgets:
            return
        texts = tuple(str(button.cget("text")) for button in action_widgets)
        if texts != density_action_texts:
            density_action_texts = texts
            schedule_density_recheck()
        enabled = tuple(str(button.cget("state")) != "disabled" for button in action_widgets)
        has_selection = bool(tree.selection()) if dense_layout else False
        signature = (width, texts, dense_layout, enabled if dense_layout else (), has_selection, history_retry_pending)
        if signature == action_signature:
            return
        action_signature = signature
        anchor = capture_dense_anchor()
        # In an ultra-compact viewport show every currently usable action,
        # rather than reserving rows for disabled controls. Commands, state
        # eligibility and creation/tab order remain exactly the same.
        shown = [button for button, usable in zip(action_widgets, enabled)
                 if usable or not dense_layout or (history_retry_pending and button is retry_button)]
        for button in action_widgets:
            if button not in shown and button.winfo_manager():
                button.place_forget()
        if action_hint is not None:
            action_hint.destroy()
            action_hint = None
        if not shown:
            footer.configure(height=1)
            restore_dense_anchor(anchor)
            return
        gap = max(2, LAYOUT["micro"] - 1) if dense_layout else LAYOUT["micro"]
        # Measure Tk's actual requested control sizes, not a text-width
        # estimate. Border/padding and state-dependent labels can make an
        # estimated two-row fit unexpectedly wrap to three.
        def measure_actions(compact):
            metrics = compact_action_font if compact else normal_action_font
            type_token = "caption" if compact else "body_sm"
            for button in shown:
                border = 2 * (int(button.cget("bd")) + int(button.cget("highlightthickness")))
                padding = max(4, (44 - metrics.metrics("linespace") - border + 1) // 2)
                small_pad = LAYOUT["micro"] if dense_layout else LAYOUT["micro"] + 1
                button.configure(font=font(type_token, bold=True), padx=small_pad if compact else 11, pady=padding)
            sizes = tuple((button.winfo_reqwidth(), button.winfo_reqheight()) for button in shown)
            return list(zip(shown, (value[0] for value in sizes))), max(value[1] for value in sizes)

        def row_width(row):
            return sum(required for _, required in row) + gap * max(0, len(row) - 1)

        def wrap(entries):
            rows = [[]]
            for entry in entries:
                if rows[-1] and row_width(rows[-1] + [entry]) > width:
                    rows.append([])
                rows[-1].append(entry)
            return rows

        entries, height = measure_actions(False)
        rows = wrap(entries)
        if dense_layout and len(rows) > 1 and float(dialog.tk.call("tk", "scaling")) > 1.8:
            # The existing compact button type size (never smaller) can make
            # a whole applicable action group fit one row on a short screen.
            small_entries, small_height = measure_actions(True)
            small_rows = wrap(small_entries)
            if len(small_rows) < len(rows):
                entries, height, rows = small_entries, small_height, small_rows
            else:
                entries, height = measure_actions(False)
                rows = wrap(entries)
        elif len(rows) > 2 and not dense_layout:
            entries, height = measure_actions(True)
            rows = wrap(entries)
        # Keep a readable visual rhythm when two rows are needed. A greedy
        # 13+1 wrap leaves an isolated action; balance the same controls in
        # their existing order, without making more rows or changing targets.
        if len(rows) == 2:
            splits = [(abs(row_width(entries[:i]) - row_width(entries[i:])), i)
                      for i in range(1, len(entries))
                      if row_width(entries[:i]) <= width and row_width(entries[i:]) <= width]
            if splits:
                split = 6 if width >= 1000 and any(index == 6 for _, index in splits) else min(splits)[1]
                rows = [entries[:split], entries[split:]]
        for row_index, row in enumerate(rows):
            x = 0
            # Give the wide toolbar a measured rhythm; tight windows keep
            # the actual minimum targets and the existing adaptive wrap.
            extra = min(36, max(0, (width - row_width(row)) // max(1, len(row)))) if width >= 1000 else 0
            for button, required in row:
                actual = required + extra
                button.place(x=x, y=row_index * (height + gap), width=actual, height=height)
                x += actual + gap
        footer.configure(height=len(rows) * height + (len(rows) - 1) * gap)
        if dense_layout and len(shown) == 1:
            message = "当前选择暂无其他可用操作" if has_selection else "选择任务后显示可用操作"
            action_hint = ui._label(footer, message, size="caption", color=ui.MUTED, bg=ui.BG)
            hint_width = action_hint.winfo_reqwidth()
            hint_x = row_width(rows[0]) + LAYOUT["inline"]
            if hint_x + hint_width <= width:
                action_hint.place(x=hint_x, y=max(0, (height - action_hint.winfo_reqheight()) // 2), width=hint_width)
            else:
                action_hint.destroy()
                action_hint = None
        restore_dense_anchor(anchor)

    footer.bind("<Configure>", layout_actions, add="+")
    # These fixed-chrome changes settle independently of the flexible table
    # and detail. Recompute the budget only from them or a window resize;
    # binding the detail/table itself would feed layout back into the budget.
    for fixed_widget in (heading, filters, footer):
        fixed_widget.bind("<Configure>", fit_detail, add="+")
        fixed_widget.bind("<Configure>", schedule_density_recheck, add="+")

    active_pause_button: ui.ActionButton | None = None
    resume_button: ui.ActionButton | None = None
    discard_resume_button: ui.ActionButton | None = None
    pause_button: ui.ActionButton | None = None
    top_button: ui.ActionButton | None = None
    up_button: ui.ActionButton | None = None
    down_button: ui.ActionButton | None = None
    remove_button: ui.ActionButton | None = None
    details_button: ui.ActionButton | None = None
    copy_button: ui.ActionButton | None = None
    open_button: ui.ActionButton | None = None
    reveal_button: ui.ActionButton | None = None
    retry_button: ui.ActionButton | None = None
    smart_button: ui.ActionButton | None = None
    presented_open_path: Path | None = None
    presented_reveal_path: Path | None = None

    def selected_rows() -> list[dict[str, Any]]:
        return [row_by_iid[iid] for iid in tree.selection() if iid in row_by_iid]

    def selected_history() -> dict[str, Any] | None:
        rows = selected_rows()
        if len(rows) != 1 or rows[0].get("kind") != "history":
            return None
        return rows[0].get("item")

    def selected_resume() -> dict[str, Any] | None:
        rows = selected_rows()
        if len(rows) != 1 or rows[0].get("kind") != "resume":
            return None
        return rows[0]

    def selected_provider() -> dict[str, Any] | None:
        rows = selected_rows()
        if len(rows) != 1 or rows[0].get("kind") != "provider":
            return None
        return rows[0]

    def selected_aria2_location() -> Path | None:
        row = selected_provider()
        if row is None or row.get("providerName") != "aria2":
            return None
        from aria2_task_provider import aria2_task_location
        return aria2_task_location(str(row.get("providerTaskId") or ""))

    def selected_aria2_restart() -> bool:
        row = selected_provider()
        if row is None or row.get("providerName") != "aria2":
            return False
        from aria2_task_provider import aria2_task_requires_restart
        return aria2_task_requires_restart(str(row.get("providerTaskId") or ""))

    def selected_queue_ids() -> list[str]:
        rows = selected_rows()
        if not rows or any(row.get("kind") != "queued" for row in rows):
            return []
        return [str(row.get("jobId") or "") for row in rows if row.get("jobId")]

    def update_actions(_event=None) -> None:
        nonlocal integrity_first, advice_first, safety_notice, presented_open_path, presented_reveal_path, detail_scope, terminal_origin
        nonlocal history_retry_pending, retry_feedback_text
        rows = selected_rows()
        one = rows[0] if len(rows) == 1 else None
        token = one.get("uiRunToken") if one and one.get("kind") == "active" else None
        # Remember only the first view of the selected run. An atomic append
        # can happen between reading the active row and reading history, so
        # the new receipt may already appear in a later table snapshot.
        if (token is not None and last_filter_scope == ("", "") and last_history_generation is not None
                and tree.selection() == (tree.focus(),)):
            # Passive refresh may preserve but never re-arm an explicitly
            # cancelled token. Only an actual focused new choice or the
            # explicit same-row gesture below can establish new intent.
            if (terminal_origin is None or terminal_origin.token is not token):
                terminal_origin = None
                if terminal_blocked_token is not token and terminal_actual_focus() is tree:
                    terminal_origin = _TerminalOrigin(token, last_history_generation, _history_ids(row_by_iid.values()))
        else:
            terminal_origin = None
        if rows:
            cancel_terminal_follow()
        item = selected_history()
        history_retry_pending, retry_feedback_text = manager._history_retry_status(window, item)
        introduction_text = retry_feedback_text or retry_source_advice(item) or (compact_introduction if dense_layout else full_introduction)
        if str(introduction.cget("text")) != introduction_text:
            introduction.configure(text=introduction_text)
            schedule_density_recheck()
        resume = selected_resume()
        provider = selected_provider()
        provider_actions = tuple(provider.get("providerActions") or ()) if provider else ()
        queue_ids = selected_queue_ids()

        if top_button is not None:
            top_button.state(["!disabled"] if queue_ids else ["disabled"])
        if remove_button is not None:
            if queue_ids:
                remove_button.configure(text="移除等待")
                remove_button.state(["!disabled"])
            elif provider and "cancel" in provider_actions:
                remove_button.configure(text="取消任务")
                remove_button.state(["!disabled"])
            else:
                remove_button.configure(text="移除等待")
                remove_button.state(["disabled"])
        for button in (up_button, down_button):
            if button is not None:
                button.state(["!disabled"] if len(queue_ids) == 1 else ["disabled"])
        if active_pause_button is not None:
            provider_can_pause = bool(provider and "pause" in provider_actions)
            pause_event = getattr(window, "pause_event", None)
            can_pause = provider_can_pause or bool(one and one.get("kind") == "active" and getattr(window, "running", False))
            if not provider_can_pause:
                close_state = getattr(window, "close_pause_state", None)
                if (pause_event is not None and pause_event.is_set()) or (callable(close_state) and close_state() != "active"):
                    can_pause = False
            active_pause_button.configure(text="暂停任务" if provider_can_pause else "暂停当前")
            active_pause_button.state(["!disabled"] if can_pause else ["disabled"])
        recovery_storage_ready = not bool(resume and resume.get("recoveryReadBlocked"))
        if resume_button is not None:
            provider_can_resume = bool(provider and "resume" in provider_actions)
            can_resume = provider_can_resume or bool(resume and recovery_storage_ready and not media_worker_slot_busy(window))
            resume_button.configure(text="从头下载" if selected_aria2_restart()
                                    else "重新开始" if resume and resume.get("recoveryLabel") == "重新开始"
                                    else "继续任务")
            resume_button.state(["!disabled"] if can_resume else ["disabled"])
        if discard_resume_button is not None:
            discard_resume_button.state(["!disabled"] if resume and recovery_storage_ready and not media_worker_slot_busy(window) else ["disabled"])
        if details_button is not None:
            details_button.state(["!disabled"] if one and one.get("kind") == "active" else ["disabled"])
        if copy_button is not None:
            copy_button.state(["!disabled"] if one and one.get("sourceUrl") else ["disabled"])
        presented_open_path = None
        presented_reveal_path = None
        if open_button is not None or reveal_button is not None:
            path = Path(str(item.get("filePath"))) if item and item.get("filePath") else None
            enabled = bool(path and path.exists())
            if open_button is not None:
                presented_open_path = path if enabled else None
                open_button.state(["!disabled"] if enabled else ["disabled"])
            if reveal_button is not None:
                location = selected_aria2_location()
                presented_reveal_path = path if enabled else location
                if location and location.is_dir():
                    reveal_button.configure(text="任务目录" if provider and provider.get("state") == "completed" else "暂存目录")
                else:
                    reveal_button.configure(text="定位文件")
                reveal_button.state(["!disabled"] if enabled or location else ["disabled"])
        if retry_button is not None:
            if provider and "retry" in provider_actions:
                retry_button.configure(text="从头重试" if selected_aria2_restart() else "重试任务")
                retry_button.state(["!disabled"])
            else:
                legacy = bool(item and item.get("retryable") and item.get("retrySourceStatus") != RETRY_SOURCE_SAFE)
                retry_button.configure(text=manager._HISTORY_RETRY_PENDING_BUTTON if history_retry_pending else "旧地址重试" if legacy else "原参数重试")
                retry_button.state(["!disabled"] if item and item.get("retryable") and not history_retry_pending else ["disabled"])
        if smart_button is not None:
            smart_button.state(["!disabled"] if item and item.get("smartRetryable") and not history_retry_pending else ["disabled"])

        # Derived state is consistent with keyboard navigation. A disabled
        # action must not retain a second blue focus ring while another row
        # selection is active.
        try:
            focused = dialog.focus_get()
        except KeyError:
            # Tk's combobox popdown is a Tcl-created window, not a Python
            # child. Its focus is not an action button and must not abort
            # a refresh or steal the dropdown's native focus.
            focused = None
        for button in action_widgets:
            enabled = str(button.cget("state")) != "disabled"
            button.configure(takefocus=enabled, highlightcolor=ui.FOCUS if enabled else ui.COLOR["button_disabled"])
            if not enabled:
                button.configure(highlightbackground=ui.COLOR["button_disabled"])
                if focused is button:
                    tree.focus_set()
        layout_actions()
        detail_scope = tuple(_row_identity(row) for row in rows)
        integrity_first = bool(one and one.get("providerName") == "aria2")
        advice_first = False
        safety_notice = ""
        if one is None:
            if rows:
                message = f"已选择 {len(rows)} 项。多选时只开放批量队列操作。"
            elif not row_by_iid:
                message = ("当前筛选无结果。清除搜索或切换范围。" if query_var.get().strip() or active_filter_id
                           else "暂无任务。提交任务后可在此查看进度和历史。")
            else:
                message = "选择任务查看完整名称、时间和可用操作。"
            detail_var.set(message)
            from pause_resume_policy import RECOVERY_READ_WARNING
            safety_notice = RECOVERY_READ_WARNING if getattr(window, "_task_center_resume_read_error", False) else ""
            advice_first = bool(safety_notice)
            advice_var.set(safety_notice)
            render_details()
            return
        detail = str(one.get("detail") or "").strip()
        recovery_warnings = []
        if one.get("kind") == "resume":
            if not recovery_storage_ready:
                from pause_resume_policy import RECOVERY_READ_WARNING
                recovery_warnings.append(RECOVERY_READ_WARNING)
            record = one.get("resume")
            storage_warning = str(record.get("recoveryStorageWarning") or "").strip() if isinstance(record, dict) else ""
            if storage_warning:
                # The row/record remain untouched. Move only the original
                # separately supplied warning out of its technical suffix,
                # so the existing exact safety notice appears just once.
                suffix = "\n" + storage_warning
                if detail.endswith(suffix):
                    detail = detail[:-len(suffix)]
                elif detail == storage_warning:
                    detail = ""
                recovery_warnings.append(storage_warning)
        source = str(one.get("sourceUrl") or one.get("sourceHost") or "—")
        title_text = str(one.get("labelDetail") or one.get("label") or "—")
        if one.get("kind") == "queued":
            code = str(one.get("queueDisplayCode") or "")
            seen = str(one.get("queueSearchCode") or "")
            # Previously issued codes can still be looked up for an extant
            # task after its visual collision clears, without decorating
            # ordinary rows in that case.
            if not code and seen.lower()==query_var.get().strip().lower():
                code = seen
            if code:
                title_text = code + " · " + title_text
        state_label = STATE_LABELS.get(str(one.get("state")), str(one.get("state")))
        metadata = [str(one.get("videoQuality") or "—"), str(one.get("whenDetail") or one.get("when") or "—"), source]
        metrics_line = ""
        if one.get("kind") == "active":
            speed, eta, downloaded = one.get("transferMetrics") or ("—", "—", "—")
            metrics_line = f"\n速度 {speed} · 剩余时间 {eta} · 当前文件已下载 {downloaded}"
        metadata_text = " · ".join(metadata)
        if dense_layout and metrics_line:
            # Put all current transfer metrics in the two visible detail
            # lines. Full name/source/quality remain below, scrollable.
            detail_var.set(f"{state_label} · 速度 {speed} · 剩余时间 {eta}\n当前文件已下载 {downloaded}\n"
                           + title_text + "\n" + metadata_text + (f"\n{detail}" if detail else ""))
        else:
            detail_var.set(f"{state_label} · {title_text}\n" + metadata_text + metrics_line + (f"\n{detail}" if detail else ""))
        advice = str(one.get("advice") or "").strip()
        failure = str(one.get("failureLabel") or "").strip()
        if one.get("kind") == "resume":
            failure = str(one.get("recoveryLabel") or failure).strip()
        message = (f"{failure}：" if failure else "") + advice if advice else ""
        if recovery_warnings:
            safety_notice = "\n".join(recovery_warnings)
            message = safety_notice + ("\n" + message if message else "")
        elif integrity_first:
            safety_notice = message
        advice_first = bool(message and (
            integrity_first or recovery_warnings or one.get("kind") == "resume"
            or (one.get("kind") == "history" and one.get("state") in ("failed", "cancelled"))
        ))
        # Only add a public table field if the exact value is absent
        # from existing advice/metadata (some provider labels differ).
        summary = detail_var.get()
        public = _tree_values(one, short_time=short_time)
        for label, value in (("来源", public[1]), ("恢复判断", public[5])):
            if value != "—" and value not in summary and value not in message:
                summary += f"\n{label}：{value}"
        if summary != detail_var.get():
            detail_var.set(summary)
        advice_var.set(message)
        render_details()

    def refresh(force: bool = False) -> None:
        nonlocal last_signature, last_total_count, last_filter_scope, empty_table_hint
        nonlocal last_history_generation, terminal_follow, projection_geometry
        direct_terminal_action = False
        probe = terminal_follow[0] if terminal_follow is not None else terminal_origin
        receipt_before = task_ui_terminal(window, probe.token) if probe is not None else None
        generation_before = history_generation()
        rows = _task_rows(window, engine_module)
        generation_after = history_generation()
        summary_text = _summary_text(rows)
        if summary_var.get() != summary_text:
            summary_var.set(summary_text)
            schedule_density_recheck()
        if pause_button is not None:
            pause_button.configure(text="继续队列" if bool(getattr(window, "queue_paused", False)) else "完成后暂停")

        query = query_var.get().strip().lower()
        filter_key = active_filter_id
        filter_scope = (filter_key, query)
        if filter_scope != last_filter_scope:
            hide_cell_hover()
        if terminal_follow is not None:
            intent, deadline = terminal_follow
            if (filter_scope != ("", "") or last_filter_scope != filter_scope
                    or generation_before != generation_after or intent.generation != generation_after
                    or tree.selection() or tree.focus() or terminal_actual_focus() is not tree
                    or time.monotonic() >= deadline):
                cancel_terminal_follow()
        # Reserve exact code mode only for genuinely issued, extant codes.
        # An ordinary filename such as Q-DEADBEEF.mp4 remains searchable as
        # before; an issued code cannot match another row's longer prefix.
        code_matches = _queue_code_match_count(rows,query,getattr(window,"_galaxy_queue_retired_codes",()))
        visible = ([row for row in rows if _matches_filter(row,filter_key,query,exact_queue_code=code_matches==1)]
                   if code_matches<=1 else [])
        # A zero-result view must communicate the empty state in the results
        # area itself. It has no focus target and never covers a real row.
        if not visible:
            hint = "没有匹配的任务" if query or filter_key else "暂无任务"
            if empty_table_hint is None:
                empty_table_hint = ui._label(card, hint, size="body_sm", color=ui.MUTED, bg=ui.PANEL, anchor="w")
                empty_table_hint.place(in_=tree, x=LAYOUT["content"], y=header_metrics.metrics("linespace") + 22)
            elif empty_table_hint.cget("text") != hint:
                empty_table_hint.configure(text=hint)
        elif empty_table_hint is not None:
            empty_table_hint.destroy()
            empty_table_hint = None
        signature = tuple((_row_identity(row), _tree_values(row, short_time=short_time)) for row in visible)
        geometry = column_geometry()
        previous_geometry = projection_geometry
        projection_changed = geometry != projection_geometry
        if projection_changed:
            projection_geometry = geometry
            hide_cell_hover()
        changed = signature != last_signature or len(rows) != last_total_count
        previous_keys = tuple(item[0] for item in last_signature)
        current_keys = tuple(item[0] for item in signature)
        if previous_keys == current_keys:
            # Details, retry eligibility, source URLs and provider actions
            # can change without changing a single visible table cell. Keep
            # the selected key's complete current snapshot; update changed
            # table cells in place so progress does not reset scrolling.
            for index, (row, entry) in enumerate(zip(visible, signature)):
                iid = str(index)
                row_by_iid[iid] = row
                if entry != last_signature[index]:
                    displayed = painted_by_iid.get(iid)
                    # Retain already-measured offscreen geometry during a
                    # width-only reflow. Actual data changes still update
                    # that row immediately; visible rows use new widths.
                    prior_geometry = painted_geometry_by_iid.get(iid)
                    row_geometry = prior_geometry or geometry
                    values = visual_values(entry[1], row, row_geometry,
                                           previous=last_signature[index][1],
                                           displayed=displayed, prior_geometry=prior_geometry)
                    if displayed != values:
                        tree.item(iid, values=values)
                        painted_by_iid[iid] = values
                    painted_geometry_by_iid[iid] = row_geometry
            if projection_changed:
                begin_projection_batch()
            else:
                sync_visible_cells()
        else:
            cancel_projection_batch()
            hide_cell_hover()
            previous_selection = tree.selection()
            selected_keys = {_row_identity(row_by_iid[iid]) for iid in previous_selection if iid in row_by_iid}
            # A filter or provider refresh may move a surviving row to a
            # different numeric iid. Preserve the keyboard cursor separately
            # from selection, using its logical task identity, never its slot.
            previous_focus_iid = tree.focus()
            previous_focus = row_by_iid.get(previous_focus_iid)
            focused_key = _row_identity(previous_focus) if previous_focus is not None else None
            # Only a uniquely identified task may be restored after rebuilding
            # numeric rows. Never expand a selection through a duplicate ID.
            old_counts, new_counts = Counter(previous_keys), Counter(current_keys)
            selected_keys = {key for key in selected_keys if old_counts[key] == 1 and new_counts[key] == 1}
            if focused_key is not None and (old_counts[focused_key] != 1 or new_counts[focused_key] != 1):
                focused_key = None
            # Follow only an intentionally selected, focused single task in the
            # unchanged unfiltered view. A filter/search, multi-selection or
            # a missing/ambiguous linkage must not secretly select another row.
            if (previous_focus is not None and previous_selection == (previous_focus_iid,)
                    and filter_scope == ("", "") and last_filter_scope == filter_scope
                    and _row_identity(previous_focus) not in current_keys):
                old_rows = list(row_by_iid.values())
                successor = _waiting_to_current_identity(previous_focus, old_rows, visible)
                if successor is not None and new_counts[successor] == 1:
                    selected_keys = {successor}
                    focused_key = successor
                elif (terminal_origin is not None and previous_focus.get("kind") == "active"
                        and previous_focus.get("uiRunToken") is terminal_origin.token
                        and old_counts[_row_identity(previous_focus)] == 1
                        and terminal_origin.generation == generation_before == generation_after
                        and (task_ui_terminal(window, terminal_origin.token) is not None
                             or task_ui_run_still_owned(window, terminal_origin.token))):
                    # If the old row was intentionally offscreen, don't
                    # surprise the user with an automatic history selection.
                    bounds = tree.bbox(previous_focus_iid)
                    focus_owner = terminal_actual_focus()
                    # A control for the previous run can be clicked just
                    # before its stale-action synchronous refresh. The
                    # exact committed handoff may happen in that call, but
                    # an asynchronous pending intent always requires actual
                    # tree focus, not merely its retained logical cursor.
                    direct_terminal_action = (focus_owner in (details_button, active_pause_button, copy_button)
                                              and task_ui_terminal(window, terminal_origin.token) is not None
                                              and not task_ui_run_still_owned(window, terminal_origin.token))
                    if (bounds and bounds[1] >= 0 and bounds[1] + bounds[3] <= tree.winfo_height()
                            and (focus_owner is tree or direct_terminal_action)):
                        terminal_follow = (terminal_origin, time.monotonic() + 5.0)
            # Preserve an already visible selected cursor, not just its ID.
            # An intentionally offscreen selection or a different selected
            # row must never become an automatic viewport anchor.
            reveal_focus = previous_focus_iid in previous_selection and bool(tree.bbox(previous_focus_iid))
            reveal_iid = None
            children = tree.get_children()
            if children:
                tree.delete(*children)
            row_by_iid.clear()
            painted_by_iid.clear()
            painted_geometry_by_iid.clear()
            restored_selection = []
            for index, (row, entry) in enumerate(zip(visible, signature)):
                iid = str(index)
                row_by_iid[iid] = row
                values = visual_values(entry[1], row, geometry)
                tree.insert("", "end", iid=iid, values=values, tags=("row-even" if index % 2 == 0 else "row-odd",))
                painted_by_iid[iid] = values
                painted_geometry_by_iid[iid] = geometry
                if entry[0] in selected_keys:
                    restored_selection.append(iid)
                if entry[0] == focused_key:
                    tree.focus(iid)
                    if reveal_focus:
                        reveal_iid = iid
            # Restore the exact same uniquely identified rows in one native
            # selection transaction. One selection_add per row queues hundreds
            # of redundant TreeviewSelect callbacks, each rereading the whole
            # selection; batching preserves identities/focus and avoids that
            # quadratic event storm after filtering or a live history rebuild.
            if restored_selection:
                tree.selection_set(restored_selection)
            if reveal_iid is not None:
                # Native See minimally scrolls the surviving row into view
                # after all insertions. It does not move a visible row.
                tree.see(reveal_iid)
        if hover_key is not None and full_cell(hover_key[0], hover_key[2]) != hover_key:
            hide_cell_hover()
        # The active row can disappear before the history append completes.
        # Keep only a short-lived *intent*, not an active/operable phantom row.
        # This also runs when row keys haven't changed since the previous read
        # (a commit receipt can arrive just after that read).
        if terminal_follow is not None:
            intent, deadline = terminal_follow
            receipt = task_ui_terminal(window, intent.token)
            if (intent.generation != history_generation() or time.monotonic() >= deadline
                    or tree.selection() or filter_scope != ("", "")
                    or (terminal_actual_focus() is not tree and not direct_terminal_action)):
                cancel_terminal_follow()
            elif receipt is None:
                if not task_ui_run_still_owned(window, intent.token):
                    cancel_terminal_follow()
            else:
                matches = _terminal_history_match(visible, receipt)
                if (receipt.generation != intent.generation or receipt.history_id in intent.previous_ids
                        or len(matches) > 1):
                    cancel_terminal_follow()
                elif len(matches) == 1:
                    match = matches[0]
                    item = match.get("item") or {}
                    key = _row_identity(match)
                    targets = [iid for iid, row in row_by_iid.items() if _row_identity(row) == key]
                    cancel_terminal_follow()
                    if (not item.get("providerId") and match.get("state") == receipt.state
                            and len(targets) == 1 and intent.generation == history_generation()):
                        tree.selection_set(targets[0])
                        tree.focus(targets[0])
                        tree.see(targets[0])
                elif receipt_before is receipt:
                    # Receipt existed before this read but its row is absent:
                    # removed, cleared, truncated or unreadable. Never guess.
                    cancel_terminal_follow()
        sync_visible_cells()
        count_var.set(f"{len(visible)} / {len(rows)} 项")
        last_signature = signature
        last_total_count = len(rows)
        last_filter_scope = filter_scope
        last_history_generation = generation_after
        update_actions()
        if changed or force:
            try:
                extras._sync_history_button(window, engine_module, force=True)
            except Exception:
                pass

    def selection_identities() -> frozenset[tuple[str, ...]]:
        return frozenset(_row_identity(row) for row in selected_rows())

    def refresh_selection(expected: frozenset[tuple[str, ...]] | None = None) -> bool:
        # A click can land between timer ticks. Refresh synchronously and
        # require the original selected IDs, not whichever rows now occupy
        # the old tree indices. Callbacks then check current eligibility.
        wanted = selection_identities() if expected is None else expected
        refresh()
        return bool(wanted) and selection_identities() == wanted

    def is_enabled(button: ui.ActionButton | None) -> bool:
        return button is not None and str(button.cget("state")) != "disabled"

    def toggle_pause() -> None:
        label = str(pause_button.cget("text")) if pause_button else ""
        refresh()
        toggle = getattr(window, "toggle_queue_paused", None)
        if callable(toggle) and pause_button and label == str(pause_button.cget("text")):
            toggle()
            refresh(force=True)

    def pause_active_selected() -> None:
        provider = selected_provider()
        if provider is not None and "pause" in tuple(provider.get("providerActions") or ()):
            run_provider_action("pause")
            return
        if provider is not None:
            return
        if not refresh_selection() or not is_enabled(active_pause_button):
            return
        rows = selected_rows()
        pause = getattr(window, "pause_active_job", None)
        if len(rows) == 1 and rows[0].get("kind") == "active" and callable(pause):
            accepted = pause()
            if not accepted:
                error = getattr(window, "pause_storage_error", lambda: "")()
                if error:
                    messagebox.showwarning(engine_module.APP_NAME, error, parent=dialog)
            # Pause policy is the sole publisher of the real action/terminal
            # state. A second Pausing write here could overwrite completion.
            refresh(force=True)

    def resume_selected() -> None:
        provider = selected_provider()
        if provider is not None and "resume" in tuple(provider.get("providerActions") or ()):
            run_provider_action("resume")
            return
        if provider is not None:
            return
        before = selected_resume()
        before_record = copy.deepcopy(before.get("resume")) if before else None
        if not before or not refresh_selection() or not is_enabled(resume_button):
            return
        row = selected_resume()
        resume = getattr(window, "resume_job", None)
        # A changed recovery policy/record requires review before continuing.
        if row and row.get("resume") == before_record and row.get("recoveryLabel") == before.get("recoveryLabel") and callable(resume):
            job_id = str(row.get("jobId") or "")
            if job_id and resume(job_id):
                refresh(force=True)
            elif job_id:
                messagebox.showwarning(engine_module.APP_NAME, "当前无法继续这个任务。请检查本机存储、网络、来源地址或其他正在运行的下载；恢复记录会保留，可稍后重试。", parent=dialog)

    def discard_resume_selected() -> None:
        if not refresh_selection() or not is_enabled(discard_resume_button):
            return
        row = selected_resume()
        discard = getattr(window, "discard_resume_job", None)
        if not row or not callable(discard):
            return
        wanted = selection_identities()
        job_id = str(row.get("jobId") or "")
        if not job_id:
            return
        if not messagebox.askyesno(
            engine_module.APP_NAME,
            "放弃这个可恢复任务？\n\n下载临时文件不会在这里主动删除，但任务中心将不再提供继续入口。",
            parent=dialog,
        ):
            return
        # A modal confirmation can leave the timer running. Never discard
        # a different selection or a currently unavailable record.
        if not refresh_selection(wanted) or not is_enabled(discard_resume_button):
            return
        row = selected_resume()
        if row and str(row.get("jobId") or "") == job_id:
            if discard(job_id):
                refresh(force=True)
            else:
                messagebox.showwarning(engine_module.APP_NAME,
                                       "未能删除恢复记录；原记录仍保留，请稍后重试。",
                                       parent=dialog)

    def move_queue(edge: str) -> None:
        if not refresh_selection():
            return
        ids = selected_queue_ids()
        mover = getattr(window, "move_queued_jobs", None)
        if callable(mover) and ids:
            mover(ids, edge)
            refresh(force=True)

    def nudge_queue(direction: int) -> None:
        if not refresh_selection():
            return
        ids = selected_queue_ids()
        mover = getattr(window, "move_queued_job", None)
        if callable(mover) and len(ids) == 1:
            mover(ids[0], direction)
            refresh(force=True)

    def run_provider_action(action: str) -> None:
        before = selected_provider()
        if before is None or action not in tuple(before.get("providerActions") or ()):
            return
        before_mode = str(before.get("recoveryLabel") or "")
        button = resume_button if action == "resume" else retry_button if action == "retry" else None
        before_label = str(button.cget("text")) if button else ""
        if not refresh_selection():
            return
        row = selected_provider()
        if row is None or action not in tuple(row.get("providerActions") or ()):
            return
        if button is not None and (not is_enabled(button) or
                before_label != str(button.cget("text")) or
                before_mode != str(row.get("recoveryLabel") or "")):
            # In particular, do not turn a stale Continue click into a
            # restart-from-zero request after the recovery policy changes.
            return
        provider_name = str(row.get("providerName") or "")
        task_id = str(row.get("providerTaskId") or "")
        if not provider_name or not task_id:
            return
        result = perform_local_task_action(provider_name, task_id, action)
        if result.ok:
            setter = getattr(window, "set_status", None)
            if callable(setter):
                setter(window.status_var.get(), result.message)
        else:
            messagebox.showwarning(engine_module.APP_NAME, result.message or "本机任务操作失败。", parent=dialog)
        refresh(force=True)

    def remove_or_cancel() -> None:
        provider = selected_provider()
        if provider is not None:
            if "cancel" in tuple(provider.get("providerActions") or ()):
                run_provider_action("cancel")
            return
        if not refresh_selection():
            return
        ids = selected_queue_ids()
        remover = getattr(window, "remove_queued_jobs", None)
        if callable(remover) and ids:
            removed = int(remover(ids))
            if removed:
                window.set_status(window.status_var.get(), f"已从等待队列移除 {removed} 个任务。")
            refresh(force=True)

    def show_details(*, opener=None) -> None:
        if not refresh_selection() or not is_enabled(details_button):
            return
        rows = selected_rows()
        if len(rows) == 1 and rows[0].get("kind") == "active":
            # Closing returns to the actual initiating control. A row double
            # click should not redirect keyboard navigation to the footer.
            extras._show_job_details(window, engine_module, opener=details_button if opener is None else opener)

    def copy_source() -> None:
        rows = selected_rows()
        if len(rows) != 1:
            return
        value = str(rows[0].get("sourceUrl") or "")
        if not value or not refresh_selection() or not is_enabled(copy_button):
            return
        rows = selected_rows()
        # Do not silently copy a different link than the one the user saw.
        if len(rows) != 1 or str(rows[0].get("sourceUrl") or "") != value:
            return
        dialog.clipboard_clear()
        dialog.clipboard_append(value)
        dialog.update_idletasks()

    def open_file(select_file: bool = False) -> None:
        wanted = presented_reveal_path if select_file else presented_open_path
        if wanted is None or not refresh_selection():
            return
        path = presented_reveal_path if select_file else presented_open_path
        if path != wanted or not path.exists():
            return
        try:
            extras._open_path(path, select_file=select_file and path.is_file())
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror(engine_module.APP_NAME, f"无法打开文件：\n{exc}", parent=dialog)

    def retry_selected(smart: bool = False) -> None:
        provider = selected_provider()
        if provider is not None:
            if not smart and "retry" in tuple(provider.get("providerActions") or ()):
                run_provider_action("retry")
            return
        before = copy.deepcopy(selected_history())
        if not before or not refresh_selection():
            return
        item = selected_history()
        allowed = "smartRetryable" if smart else "retryable"
        if not item or not item.get(allowed) or item != before or manager._history_retry_status(window, item)[0]:
            return
        if smart:
            _smart_retry(window, engine_module, item, dialog)
        else:
            _standard_retry(window, engine_module, item, dialog)

    active_pause_button = ui.ActionButton(footer, text="暂停当前", command=pause_active_selected, kind="secondary", compact=True)
    pause_button = ui.ActionButton(footer, text="完成后暂停", command=toggle_pause, kind="ghost", compact=True)
    top_button = ui.ActionButton(footer, text="移到顶部", command=lambda: move_queue("top"), kind="ghost", compact=True)
    up_button = ui.ActionButton(footer, text="上移", command=lambda: nudge_queue(-1), kind="ghost", compact=True)
    down_button = ui.ActionButton(footer, text="下移", command=lambda: nudge_queue(1), kind="ghost", compact=True)
    remove_button = ui.ActionButton(footer, text="移除等待", command=remove_or_cancel, kind="danger", compact=True)
    resume_button = ui.ActionButton(footer, text="继续任务", command=resume_selected, kind="primary", compact=True)
    discard_resume_button = ui.ActionButton(footer, text="放弃恢复", command=discard_resume_selected, kind="danger", compact=True)
    retry_button = ui.ActionButton(footer, text="原参数重试", command=lambda: retry_selected(False), kind="secondary", compact=True)
    smart_button = ui.ActionButton(footer, text="智能重试", command=lambda: retry_selected(True), kind="primary", compact=True)
    details_button = ui.ActionButton(footer, text="任务详情", command=show_details, kind="ghost", compact=True)
    copy_button = ui.ActionButton(footer, text="复制来源", command=copy_source, kind="ghost", compact=True)
    open_button = ui.ActionButton(footer, text="打开文件", command=lambda: open_file(False), kind="ghost", compact=True)
    reveal_button = ui.ActionButton(footer, text="定位文件", command=lambda: open_file(True), kind="ghost", compact=True)
    action_widgets.extend((active_pause_button, pause_button, top_button, up_button, down_button, remove_button,
                           resume_button, discard_resume_button, retry_button, smart_button, details_button,
                           copy_button, open_button, reveal_button))
    def disabled_outline(event):
        if str(event.widget.cget("state")) == "disabled":
            event.widget.configure(highlightbackground=ui.COLOR["button_disabled"])
    for action in action_widgets:
        action.bind("<FocusOut>", disabled_outline, add="+")

    for button in (active_pause_button, resume_button, discard_resume_button, top_button, up_button, down_button, remove_button, details_button, copy_button, open_button, reveal_button, retry_button, smart_button):
        button.state(["disabled"])

    # A dedicated pre-widget tag means even more-specific native bindings
    # (e.g. Shift+Down or Home) cannot consume the generic key event before
    # delayed selection intent is cancelled. Do not swallow any user input.
    terminal_intent_tag = f"GalaxyTerminalIntent:{dialog}"
    terminal_intent_sequences = ("<ButtonPress-1>", "<ButtonPress-2>", "<ButtonPress-3>",
                                 "<Button-4>", "<Button-5>", "<MouseWheel>",
                                 "<KeyPress>", "<B1-Motion>", "<FocusOut>")
    for target in (tree, vertical, horizontal, detail_text, detail_scroll,
                   search, filter_selector, *action_widgets):
        target.bindtags((terminal_intent_tag, *target.bindtags()))
    def terminal_background_input(event):
        # Tagged controls have already handled this exact input before their
        # widget binding. Only untagged backgrounds need the toplevel path.
        try:
            if terminal_intent_tag in event.widget.bindtags():
                return
        except (AttributeError, tk.TclError):
            pass
        invalidate_terminal_intent(event)

    for sequence in terminal_intent_sequences:
        dialog.bind_class(terminal_intent_tag, sequence, invalidate_terminal_intent)
        if sequence != "<FocusOut>":
            dialog.bind(sequence, terminal_background_input, add="+")
    tree.bind("<<TreeviewSelect>>", update_actions)
    tree.bind("<<TreeviewSelect>>", hide_cell_hover, add="+")
    tree.bind("<<TreeviewSelect>>", sync_visible_cells, add="+")

    # The native class handles ordinary wheel/Page/arrow navigation. The
    # post-class tag synchronizes the new visible range in that same event,
    # supplementing the direct scrollbar and native yscrollcommand paths.
    projection_post_tag = f"GalaxyCellPresentation:{dialog}"
    tags = list(tree.bindtags())
    tags.insert(tags.index(tree.winfo_class()) + 1, projection_post_tag)
    tree.bindtags(tuple(tags))
    projection_post_sequences = ("<Button-4>", "<Button-5>", "<MouseWheel>", "<KeyPress>",
                                 "<B1-Motion>", "<ButtonRelease-1>")
    for sequence in projection_post_sequences[:4]:
        dialog.bind_class(projection_post_tag, sequence, sync_visible_cells)
    for sequence in projection_post_sequences[4:]:
        dialog.bind_class(projection_post_tag, sequence, lambda _event: immediate_geometry_change())

    def focus_complete_detail(_event=None):
        # Explicit keyboard access to the genuinely selected row in the
        # existing read-only/copyable native detail.
        iid = tree.focus()
        if dialog.focus_displayof() is tree and iid and tree.selection() == (iid,) and iid in row_by_iid:
            hide_cell_hover()
            detail_text.focus_set()
            detail_text.yview_moveto(0)
            return "break"

    tree.bind("<F2>", focus_complete_detail)

    first_press_identity: tuple | None = None

    def row_under_pointer(event):
        if tree.identify_region(event.x, event.y) not in {"cell", "tree"}:
            return None
        iid = tree.identify_row(event.y)
        row = row_by_iid.get(iid)
        return (iid, row) if row is not None else None

    def activation_identity(row: dict[str, Any]) -> tuple:
        item = row.get("item") or {}
        return (
            _row_identity(row), row.get("state"), row.get("recoveryLabel"),
            tuple(row.get("providerActions") or ()), row.get("sourceUrl"), item.get("filePath"),
        )

    def remember_pointer_press(event) -> None:
        nonlocal first_press_identity, terminal_click_token
        hit = row_under_pointer(event)
        first_press_identity = activation_identity(hit[1]) if hit else None
        terminal_click_token = hit[1].get("uiRunToken") if hit and hit[1].get("kind") == "active" else None

    def rearm_terminal_pointer(event) -> None:
        nonlocal terminal_click_token
        token = terminal_click_token
        terminal_click_token = None
        hit = row_under_pointer(event)
        if (token is not None and hit is not None and hit[1].get("uiRunToken") is token
                and terminal_selected_token() is token):
            arm_terminal_origin()

    def activate_selected(event=None):
        nonlocal first_press_identity
        if event is None:
            return "break"
        hit = row_under_pointer(event)
        first = first_press_identity
        first_press_identity = None
        if hit is None:
            return "break"
        iid, row = hit
        # Tk recognises a double-click by screen coordinates/time, not by
        # task ID. Scrolling/reordering between the two clicks can put a
        # different row under the same pixel. Never operate on the prior
        # selection; treat an unmatched second press as a row selection.
        if first != activation_identity(row) or tree.selection() != (iid,):
            if not (event.state & (0x0001 | 0x0004)):  # Shift / Control
                tree.selection_set(iid)
                tree.focus(iid)
                update_actions()
            return "break"
        rows = selected_rows()
        if len(rows) != 1 or _row_identity(rows[0]) != _row_identity(row):
            return "break"
        if rows[0].get("kind") == "provider" and "resume" in tuple(rows[0].get("providerActions") or ()):
            # Starting from zero requires the explicitly labelled action.
            if row.get("recoveryLabel") not in {"从头下载", "从零开始"} and not selected_aria2_restart():
                resume_selected()
        elif row.get("kind") == "resume":
            if row.get("recoveryLabel") != "重新开始":
                resume_selected()
        elif row.get("kind") == "history":
            open_file(False)
        elif row.get("kind") == "active":
            show_details(opener=tree)
        return "break"

    tree.bind("<Button-1>", remember_pointer_press, add="+")
    tree.bind("<ButtonRelease-1>", rearm_terminal_pointer, add="+")
    tree.bind("<Double-1>", activate_selected)

    # Tk's extended mode supports mouse ranges, but its flat Treeview class
    # does not extend ranges with Shift+Up/Down or select the Home/End rows.
    # Preserve native Up/Down, page scrolling and all action revalidation.
    keyboard_range = None

    def reset_keyboard_range(_event=None):
        nonlocal keyboard_range
        # Releasing/repressing Shift between consecutive range shortcuts
        # does not move the cursor or end the range. Actual non-modifier
        # keys, mouse gestures and focus changes still reset its anchor.
        if getattr(_event, "keysym", "") in {
                "Shift_L", "Shift_R", "Control_L", "Control_R", "Alt_L", "Alt_R",
                "Meta_L", "Meta_R", "Super_L", "Super_R", "Caps_Lock", "Num_Lock"}:
            return
        keyboard_range = None

    def keyboard_rows():
        try:
            if dialog.focus_displayof() is not tree:
                return (), ()
            children = tuple(tree.get_children())
            if any(iid not in row_by_iid for iid in children):
                return (), ()
            return children, tuple(_row_identity(row_by_iid[iid]) for iid in children)
        except (KeyError, tk.TclError):
            return (), ()

    def select_by_key(direction, extend=False):
        nonlocal keyboard_range
        children, order = keyboard_rows()
        if not children:
            reset_keyboard_range()
            return "break"
        cancel_dense_anchor()
        current = tree.focus()
        cursor = children.index(current) if current in children else None
        if direction == "home":
            target = 0
        elif direction == "end":
            target = len(children) - 1
        elif cursor is None:
            target = 0 if direction == "down" else len(children) - 1
        else:
            target = max(0, min(len(children) - 1, cursor + (1 if direction == "down" else -1)))
        if extend:
            # Maintain the first range anchor over successive Shift motions,
            # including reversal. Reuse it only for the identical ordered
            # logical rows, cursor and selection; a filter/rebuild or mouse
            # gesture cannot reuse an old numeric tree slot or duplicate ID.
            selected = tuple(tree.selection())
            anchor = cursor if cursor is not None else target
            if keyboard_range is not None:
                old_order, old_anchor, old_cursor, old_selected = keyboard_range
                if (old_order == order and old_cursor == current and old_selected == selected
                        and order.count(order[old_anchor]) == 1
                        and cursor is not None and order.count(order[cursor]) == 1):
                    anchor = old_anchor
            if direction in {"up", "down"} and cursor is not None and target == cursor:
                return "break"
            first, last = sorted((anchor, target))
            tree.focus(children[target])
            tree.selection_set(children[first:last + 1])
            keyboard_range = (order, anchor, children[target], tuple(tree.selection()))
        else:
            reset_keyboard_range()
            tree.focus(children[target])
            tree.selection_set(children[target])
        tree.see(children[target])
        sync_visible_cells()
        update_actions()
        return "break"

    def select_visible_by_key(_event=None):
        children, _order = keyboard_rows()
        if not children:
            reset_keyboard_range()
            return "break"
        reset_keyboard_range()
        cancel_dense_anchor()
        # Select exactly the current filtered table, never hidden tasks.
        # Keep the viewport/cursor instead of jumping to the final row.
        if tree.focus() not in children:
            first_visible = next((iid for iid in children if tree.bbox(iid)), "")
            tree.focus(first_visible)
        tree.selection_set(children)
        update_actions()
        return "break"

    tree.bind("<ButtonPress-1>", reset_keyboard_range, add="+")
    tree.bind("<KeyPress>", reset_keyboard_range, add="+")
    tree.bind("<FocusOut>", reset_keyboard_range, add="+")
    for sequence, direction, extended in (
            ("<Home>", "home", False), ("<End>", "end", False),
            ("<Shift-Up>", "up", True), ("<Shift-Down>", "down", True),
            ("<Shift-Home>", "home", True), ("<Shift-End>", "end", True)):
        tree.bind(sequence, lambda _event, d=direction, e=extended: select_by_key(d, e), add="+")
    tree.bind("<Control-a>", select_visible_by_key, add="+")
    tree.bind("<Control-A>", select_visible_by_key, add="+")
    if dialog.tk.call("tk", "windowingsystem") == "aqua":
        tree.bind("<Command-a>", select_visible_by_key, add="+")

    def query_changed(*_args):
        invalidate_terminal_intent()
        refresh(force=True)
    query_var.trace_add("write", query_changed)

    updating_filter = False

    def set_filter_id(filter_id: str) -> bool:
        nonlocal active_filter_id, updating_filter
        invalidate_terminal_intent()
        index = _FILTER_INDEX_BY_ID.get(filter_id)
        if index is None:
            return False
        updating_filter = True
        try:
            filter_selector.current(index)
        finally:
            updating_filter = False
        active_filter_id = filter_id
        refresh(force=True)
        return True

    def filter_display_changed(*_args) -> None:
        nonlocal active_filter_id, updating_filter
        if updating_filter:
            return
        invalidate_terminal_intent()
        # During a Tcl variable trace, Combobox.current() can still refer
        # to the previous value. Resolve the written text to the widget's
        # actual option index (not to a translated business-state string).
        labels = tuple(str(value) for value in filter_selector.cget("values"))
        try:
            index = labels.index(filter_var.get())
        except ValueError:
            index = -1
        if not 0 <= index < len(_FILTER_IDS):
            # A legacy writer can still set the display variable directly.
            # Restore the last valid option; invalid text never widens the
            # result to all tasks.
            updating_filter = True
            try:
                filter_var.set(labels[_FILTER_INDEX_BY_ID[active_filter_id]])
            finally:
                updating_filter = False
            return
        active_filter_id = _FILTER_IDS[index]
        refresh(force=True)

    dialog._task_center_set_filter_id = set_filter_id
    dialog._task_center_get_filter_id = lambda: active_filter_id
    filter_var.trace_add("write", filter_display_changed)

    pending_tick = None
    disposed = False

    def refresh_history_retry_actions() -> None:
        # An unrelated receipt must not revisit active-run selection intent
        # or viewport layout. Only the displayed historical item uses it.
        if selected_history() is not None:
            update_actions()

    def tick() -> None:
        nonlocal pending_tick
        pending_tick = None
        if disposed or not _window_exists(dialog):
            return
        refresh()
        if not disposed and _window_exists(dialog):
            pending_tick = dialog.after(750, tick)

    def dispose(event=None) -> None:
        nonlocal pending_tick, disposed, projection_after, density_recheck_after
        if disposed or (event is not None and event.widget is not dialog):
            return
        disposed = True
        if density_recheck_after is not None:
            try:
                dialog.after_cancel(density_recheck_after)
            except tk.TclError:
                pass
            density_recheck_after = None
        hide_cell_hover()
        cancel_projection_batch()
        for sequence in projection_post_sequences:
            try:
                dialog.unbind_class(projection_post_tag, sequence)
            except tk.TclError:
                pass
        if projection_after is not None:
            try:
                dialog.after_cancel(projection_after)
            except tk.TclError:
                pass
            projection_after = None
        measured_cell.cache_clear()
        safe_measure.cache_clear()
        clusters_for.cache_clear()
        glyph_reliability.clear()
        manager._unregister_history_retry_listener(window, "task-center", refresh_history_retry_actions)
        invalidate_terminal_intent()
        for sequence in terminal_intent_sequences:
            try:
                dialog.unbind_class(terminal_intent_tag, sequence)
            except tk.TclError:
                pass
        callback, pending_tick = pending_tick, None
        if callback is not None:
            dialog.after_cancel(callback)
        if getattr(window, "_task_center_window", None) is dialog:
            window._task_center_window = None

    def close() -> None:
        dispose()
        dialog.destroy()

    dialog.bind("<Destroy>", dispose, add="+")
    dialog.protocol("WM_DELETE_WINDOW", close)
    manager._register_history_retry_listener(window, "task-center", refresh_history_retry_actions)
    refresh(force=True)
    pending_tick = dialog.after(750, tick)


def install_task_center(engine_module):
    """Replace split history/queue dialogs with one IDM-style local task center."""
    window_cls = engine_module.EngineWindow
    if getattr(window_cls, "_galaxy_task_center_installed", False):
        return window_cls

    register_desktop_presenter(
        window_cls, "history", "task-center", lambda window: _show_task_center(window, engine_module), order=150
    )
    register_desktop_presenter(
        window_cls, "queue", "task-center", lambda window: _show_task_center(window, engine_module, "queued"), order=150
    )

    def history_button_hook(window, _module, history_count: int, _text: str) -> str:
        try:
            total = history_count + len(_pending_snapshot(window)) + len(_resume_rows(window)) + (1 if bool(getattr(window, "running", False)) else 0)
        except Exception:
            total = history_count
        return f"任务 {total}"

    register_history_button_hook(window_cls, "task-center", history_button_hook, order=150)

    def after_build_ui(window) -> None:
        queue_button = getattr(window, "_queue_manager_button", None)
        if queue_button is not None:
            queue_button.configure(text="队列")
        extras._sync_history_button(window, engine_module, force=True)

    register_after_build_ui_hook(window_cls, "task-center", after_build_ui, order=150)
    window_cls._galaxy_task_center_installed = True
    engine_module._galaxy_task_center_installed = True
    return window_cls


def run_task_center_self_test() -> None:
    for original, table, compact, detail in (
        ("2026-12-27T07:20:00.123456789Z", "12-27 07:20 UTC", "07:20 UTC", "2026-12-27 07:20:00.123456789 UTC"),
        ("2026-12-27T15:20:00+08:00", "12-27 15:20 +08:00", "15:20 +08:00", "2026-12-27 15:20:00 +08:00"),
        ("2026-12-27T07:20:00-00:00", "12-27 07:20 -00:00", "07:20 -00:00", "2026-12-27 07:20:00 -00:00"),
        ("2026-12-27T07:20:00", "12-27 07:20", "07:20", "2026-12-27 07:20:00"),
        ("TZ TEST BUZZ", "…", "…", "TZ TEST BUZZ"),
        ("", "—", "—", "—"),
    ):
        assert _history_time_labels(original) == (table, compact, detail)
    row = {
        "state": "failed",
        "sourceHost": "example.com",
        "label": "Demo task",
        "failureLabel": "网络连接异常",
        "detail": "HTTP Error 503",
    }
    assert _matches_filter(row, "failed", "") is True
    assert _matches_filter(row, "completed", "") is False
    assert _matches_filter(row, "failed", "network") is False
    assert _matches_filter(row, "failed", "503") is True
    assert _matches_filter(row, "failed", "失败") is True
    assert _matches_filter(row, "failed", "failed") is True
    assert _initial_filter_id("等待") == _initial_filter_id("queued") == "queued"
    assert _initial_filter_id("全部") == _initial_filter_id("") == ""
    try:
        _initial_filter_id("unknown-filter")
    except ValueError:
        pass
    else:
        raise AssertionError("unknown task center filter accepted")
    assert "example.com" in _row_search_text(row)
    resume = {"state": "paused", "sourceHost": "video.example", "failureLabel": "断点续传"}
    assert _matches_filter(resume, "paused", "") is True
    assert "断点续传" in _row_search_text(resume)
    provider = {
        "kind": "provider",
        "state": "paused",
        "sourceHost": "aria2",
        "label": "Magnet 下载",
        "providerActions": ("resume", "cancel"),
    }
    assert _matches_filter(provider, "paused", "aria2") is True
    assert "resume" in provider["providerActions"]
