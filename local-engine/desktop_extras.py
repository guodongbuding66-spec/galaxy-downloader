from __future__ import annotations

import os
import subprocess
import sys
import time
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, ttk
from typing import Any

import desktop_ui as ui
from desktop_hooks import (
    register_after_build_ui_hook,
    register_desktop_presenter,
    register_queue_row_hook,
    register_queue_tick_hook,
    run_history_button_hooks,
    run_job_lines_hooks,
    show_desktop_presenter,
)
from job_history import clear_history, load_history


STATE_LABELS = {
    "completed": "完成",
    "failed": "失败",
    "cancelled": "取消",
}



def _open_path(path: Path, *, select_file: bool = False) -> subprocess.Popen | None:
    """Issue the same OS handoff; expose its existing launcher when available."""
    target = path
    if select_file and path.exists() and path.is_file():
        if sys.platform == "win32":
            return subprocess.Popen(["explorer", "/select,", str(path)])
        target = path.parent
    if sys.platform == "win32":
        os.startfile(str(target))  # type: ignore[attr-defined]
        return None
    if sys.platform == "darwin":
        return subprocess.Popen(["open", str(target)])
    return subprocess.Popen(["xdg-open", str(target)])


def _file_for_receipt(snapshot: dict[str, Any], value: object) -> Path | None:
    if snapshot.get("state") != "completed" and not (
        snapshot.get("state") == "failed" and snapshot.get("outputOutcome") == "partial"
    ):
        return None
    if not value:
        return None
    try:
        path = Path(value)
        return path if path.is_file() else None
    except (OSError, TypeError, ValueError):
        return None


def _current_file(window) -> Path | None:
    if getattr(window, "running", False):
        return None
    # Actual open actions always recheck the current file and receipt.
    with window._state_lock:
        snapshot = dict(window._bridge_snapshot)
    return _file_for_receipt(snapshot, getattr(window, "last_path", None))


def _sync_open_file_state(window, *, force: bool = True) -> None:
    button = getattr(window, "_open_file_button", None)
    if button is not None:
        # Both the queue and transfer ticks use this single native paint and
        # cache. Eligibility and emphasis describe one captured receipt.
        # The queue tick still checks the file on disk even if nothing in the
        # receipt changed; the transfer tick checks only changed inputs.
        with window._state_lock:
            snapshot = dict(window._bridge_snapshot)
        actions = getattr(window, "_galaxy_current_actions", None)
        count = snapshot.get("verifiedOutputCount")
        running = bool(getattr(window, "running", False))
        value = getattr(window, "last_path", None)
        key = (snapshot.get("state"), snapshot.get("outputOutcome"), type(count), count,
               running, str(value or ""), actions is not None)
        if not force and key == getattr(window, "_galaxy_open_file_presentation_key", None):
            return
        enabled = not running and _file_for_receipt(snapshot, value) is not None
        button.state(["!disabled" if enabled else "disabled"])
        if actions is not None:
            actions.update(snapshot)
        window._galaxy_open_file_presentation_key = key


def _open_current_file(window, engine_module) -> None:
    path = _current_file(window)
    if path is None:
        messagebox.showinfo(engine_module.APP_NAME, "当前没有可打开的已完成文件。", parent=window)
        return
    try:
        _open_path(path)
    except Exception as exc:  # noqa: BLE001
        messagebox.showerror(engine_module.APP_NAME, f"无法打开文件：\n{exc}", parent=window)


def _format_time(value: object) -> str:
    text = str(value or "").strip()
    if not text:
        return "—"
    return text.replace("T", " ").replace("Z", " UTC")[:22]


def _show_history(window, engine_module) -> None:
    existing = getattr(window, "_history_window", None)
    if existing is not None:
        try:
            existing.deiconify()
            existing.lift()
            existing.focus_force()
            return
        except tk.TclError:
            pass

    dialog = tk.Toplevel(window)
    window._history_window = dialog
    dialog.title("下载历史 · Galaxy Local Engine")
    dialog.geometry("900x540")
    dialog.minsize(760, 430)
    dialog.configure(bg=ui.BG)
    dialog.transient(window)

    shell = tk.Frame(dialog, bg=ui.BG, padx=20, pady=18)
    shell.pack(fill="both", expand=True)
    ui._label(shell, "下载历史", size=16, weight="bold", bg=ui.BG).pack(anchor="w")
    ui._label(
        shell,
        "仅保存在本机 state/download-history.json；来源链接自动移除查询参数、片段和凭据。",
        size=8,
        color=ui.MUTED,
        bg=ui.BG,
    ).pack(anchor="w", pady=(4, 12))

    card = tk.Frame(shell, bg=ui.PANEL, padx=12, pady=12, highlightthickness=1, highlightbackground=ui.BORDER)
    card.pack(fill="both", expand=True)

    style = ttk.Style(dialog)
    style.configure(
        "Galaxy.Treeview",
        background=ui.PANEL,
        fieldbackground=ui.PANEL,
        foreground=ui.TEXT,
        rowheight=28,
        borderwidth=0,
    )
    style.configure(
        "Galaxy.Treeview.Heading",
        background=ui.PANEL_2,
        foreground=ui.MUTED,
        relief="flat",
        font=("Segoe UI", 8, "bold"),
    )
    style.map("Galaxy.Treeview", background=[("selected", ui.COLOR["selection_fill"])], foreground=[("selected", ui.COLOR["selection_text"])])

    columns = ("time", "state", "source", "quality", "file")
    tree = ttk.Treeview(card, columns=columns, show="headings", style="Galaxy.Treeview", selectmode="browse")
    headings = {
        "time": ("完成时间", 145),
        "state": ("状态", 65),
        "source": ("来源", 135),
        "quality": ("画质", 70),
        "file": ("文件", 380),
    }
    for key, (title, width) in headings.items():
        tree.heading(key, text=title)
        tree.column(key, width=width, minwidth=55, stretch=key == "file")
    scrollbar = ttk.Scrollbar(card, orient="vertical", command=tree.yview)
    tree.configure(yscrollcommand=scrollbar.set)
    scrollbar.pack(side="right", fill="y")
    tree.pack(side="left", fill="both", expand=True)

    item_by_iid: dict[str, dict[str, Any]] = {}

    def refresh() -> None:
        for iid in tree.get_children():
            tree.delete(iid)
        item_by_iid.clear()
        history = load_history(engine_module)
        for index, item in enumerate(history):
            iid = str(index)
            item_by_iid[iid] = item
            tree.insert(
                "",
                "end",
                iid=iid,
                values=(
                    _format_time(item.get("finishedAt")),
                    STATE_LABELS.get(str(item.get("state")), str(item.get("state") or "—")),
                    item.get("sourceHost") or "—",
                    item.get("videoQuality") or "—",
                    item.get("fileName") or item.get("label") or "—",
                ),
            )
        if history:
            tree.selection_set("0")
        window._history_next_refresh = 0.0
        _sync_history_button(window, engine_module, force=True)

    def selected_item() -> dict[str, Any] | None:
        selection = tree.selection()
        return item_by_iid.get(selection[0]) if selection else None

    def open_selected_file() -> None:
        item = selected_item()
        path = Path(str(item.get("filePath"))) if item and item.get("filePath") else None
        if path is None or not path.exists():
            messagebox.showinfo(engine_module.APP_NAME, "这个历史任务没有可用的本地文件。", parent=dialog)
            return
        try:
            _open_path(path)
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror(engine_module.APP_NAME, f"无法打开文件：\n{exc}", parent=dialog)

    def reveal_selected() -> None:
        item = selected_item()
        path = Path(str(item.get("filePath"))) if item and item.get("filePath") else None
        if path is None or not path.exists():
            messagebox.showinfo(engine_module.APP_NAME, "这个历史任务没有可定位的本地文件。", parent=dialog)
            return
        try:
            _open_path(path, select_file=True)
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror(engine_module.APP_NAME, f"无法定位文件：\n{exc}", parent=dialog)

    def copy_source() -> None:
        item = selected_item()
        value = str(item.get("sourceUrl") or "") if item else ""
        if not value:
            return
        dialog.clipboard_clear()
        dialog.clipboard_append(value)
        dialog.update_idletasks()

    def clear_all() -> None:
        if not tree.get_children():
            return
        if not messagebox.askyesno(
            engine_module.APP_NAME,
            "清空本机下载历史？\n\n不会删除任何已经下载的媒体文件。",
            parent=dialog,
        ):
            return
        clear_history(engine_module)
        refresh()

    footer = tk.Frame(shell, bg=ui.BG)
    footer.pack(fill="x", pady=(12, 0))
    ui.ActionButton(footer, text="清空历史", command=clear_all, kind="ghost", compact=True).pack(side="left")
    ui.ActionButton(footer, text="复制来源", command=copy_source, kind="ghost", compact=True).pack(side="right")
    ui.ActionButton(footer, text="定位文件", command=reveal_selected, kind="ghost", compact=True).pack(side="right", padx=(0, 7))
    ui.ActionButton(footer, text="打开文件", command=open_selected_file, kind="secondary", compact=True).pack(side="right", padx=(0, 7))
    tree.bind("<Double-1>", lambda _event: open_selected_file())

    def close() -> None:
        window._history_window = None
        dialog.destroy()

    dialog.protocol("WM_DELETE_WINDOW", close)
    refresh()


def _job_lines(window) -> list[tuple[str, str]]:
    job = getattr(window, "job", None)
    if job is None:
        return run_job_lines_hooks(window, [("状态", "当前没有任务")])

    start = getattr(job, "segment_start", None)
    end = getattr(job, "segment_end", None)
    segment = "完整视频" if start is None or end is None else f"{start:g}s → {end:g}s"
    sponsors = ", ".join(getattr(job, "sponsorblock_categories", ()) or ()) or "关闭"
    subtitle_languages = ", ".join(getattr(job, "subtitle_languages", ()) or ()) or "自动"
    audio_languages = ", ".join(getattr(job, "audio_languages", ()) or ()) or "自动"
    source = str(getattr(job, "source_url", "") or "")
    try:
        from job_history import _redacted_source_url

        source = _redacted_source_url(source)[0] or source
    except Exception:
        pass
    lines = [
        ("来源", source),
        ("视频画质", str(getattr(job, "video_quality", "best") or "best")),
        ("音频质量", str(getattr(job, "audio_quality", "best") or "best")),
        ("包含音频", "是" if bool(getattr(job, "include_audio", True)) else "否"),
        ("字幕", "是" if bool(getattr(job, "include_subtitle", False)) else "否"),
        ("字幕来源", str(getattr(job, "subtitle_mode", "both") or "both")),
        ("字幕语言", subtitle_languages),
        ("音轨语言", audio_languages),
        ("片段", segment),
        ("章节拆分", "开启" if bool(getattr(job, "split_chapters", False)) else "关闭"),
        ("SponsorBlock", sponsors),
        ("aria2c", "开启" if bool(getattr(job, "use_aria2c", False)) else "关闭"),
        ("集合模式", str(getattr(job, "collection_mode", "single") or "single")),
    ]
    return run_job_lines_hooks(window, lines)


def _show_job_details(window, engine_module, *, opener=None, include_current_status=False) -> None:
    from desktop_design_tokens import LAYOUT, font
    from desktop_dpi import _work_area
    from desktop_native_v17 import _scroll_surface
    from tkinter import font as tkfont

    # This remains a read-only snapshot of the exact existing job lines.
    # The footer is not allocated after an unbounded frame of parameter rows.
    job_at_open = getattr(window, "job", None)
    lines = _job_lines(window)
    # Only the main "Task Details" action may disclose the clipped current
    # presentation. Other windows keep their existing job/selection scope.
    # This is the same text already available on the main workbench, not a
    # new log record or a changed bulk task-information copy.
    full_status = None
    status_transition = False
    if include_current_status:
        presentation = getattr(window, "_galaxy_transfer_presentation", None)
        if presentation is not None and presentation.detail_truncated:
            full_status = presentation.full_status_for_details(job_at_open)
            status_transition = full_status is None
        previous = getattr(window, "_galaxy_main_details_window", None)
        if previous is not None and previous.winfo_exists():
            previous.destroy()  # explicitly reopen a single main snapshot
    explicit_opener = opener is not None
    if opener is None:
        opener = getattr(window, "_job_detail_button", None)
    dialog = tk.Toplevel(window)
    if include_current_status:
        window._galaxy_main_details_window = dialog
        def clear_main_details(event):
            if event.widget is dialog and getattr(window, "_galaxy_main_details_window", None) is dialog:
                window._galaxy_main_details_window = None
        dialog.bind("<Destroy>", clear_main_details, add="+")
    dialog.title("任务详情 · Galaxy Local Engine")
    dialog.configure(bg=ui.BG)
    dialog.transient(window)
    left, top, area_w, area_h, chrome_w, chrome_h = _work_area(window)
    available_w = max(1, area_w-chrome_w-24)
    available_h = max(1, area_h-chrome_h-48)
    ratio = max(1.0, float(dialog.tk.call("tk", "scaling")) / (96.0/72.0))
    width = min(round(720*ratio), available_w)
    height = min(round(620*ratio), available_h)
    dialog.minsize(min(500,width), min(350,height))
    x = left + max(0,(area_w-width-chrome_w)//2)
    y = top + max(0,(area_h-height-chrome_h)//2)
    dialog.geometry(f"{width}x{height}{x:+d}{y:+d}")

    shell = tk.Frame(dialog, bg=ui.BG, padx=LAYOUT["content"], pady=LAYOUT["content"])
    shell.pack(fill="both", expand=True)
    shell.grid_columnconfigure(0, weight=1)
    shell.grid_rowconfigure(1, weight=1)
    header = tk.Frame(shell, bg=ui.BG)
    header.grid(row=0, column=0, sticky="ew", pady=(0, LAYOUT["inline"]))
    tk.Label(header, text="当前任务详情", font=font("title_sm", bold=True),
             bg=ui.BG, fg=ui.TEXT, anchor="w").pack(anchor="w")
    description = ("展示当前界面所见状态快照与任务参数。" if full_status is not None
                   else "当前状态正在更新，请稍后重新打开详情；任务参数仍可查看。" if status_transition
                   else "展示最终交给本机下载器的关键参数。")
    subtitle = tk.Label(header, text=description,
                        font=font("body_sm"), fg=ui.MUTED, bg=ui.BG,
                        justify="left", anchor="w")
    subtitle.pack(fill="x", pady=(LAYOUT["micro"],0))
    header.bind("<Configure>", lambda event: subtitle.configure(wraplength=max(1,event.width-2)), add="+")

    outer, card = _scroll_surface(shell, bg=ui.PANEL, padding=LAYOUT["inline"])
    outer.configure(highlightthickness=2, highlightbackground=ui.BORDER_SOFT)
    outer.grid(row=1, column=0, sticky="nsew")
    canvas = next(child for child in outer.winfo_children() if isinstance(child, tk.Canvas))
    # Existing native surface already handles wheel, Page Up and Page Down.
    # A visible focus border and Home/End make reading keyboard-discoverable.
    canvas.bind("<FocusIn>", lambda _event: outer.configure(highlightbackground=ui.FOCUS), add="+")
    canvas.bind("<FocusOut>", lambda _event: outer.configure(highlightbackground=ui.BORDER_SOFT), add="+")
    canvas.bind("<Home>", lambda _event: (canvas.yview_moveto(0.0), "break")[1], add="+")
    canvas.bind("<End>", lambda _event: (canvas.yview_moveto(1.0), "break")[1], add="+")
    key_font = tkfont.Font(master=dialog, font=font("body", bold=True))
    value_font = tkfont.Font(master=dialog, font=font("body"))
    label_max = max((key_font.measure(str(name)) for name, _value in lines),default=1)
    rows = []
    status_copy_prompt = None
    display_lines = lines
    if full_status is not None:
        # A separate explicit copy action retains the bulk parameter copy's
        # existing fields and redaction scope. Use the same scroll card.
        ui.ActionButton(card, text="复制完整状态", command=lambda: copy_status(),
                        kind="secondary", compact=True).pack(anchor="w", pady=(0, LAYOUT["inline"]))
        status_copy_prompt = tk.Label(card, text="完整状态可能含原始链接，请谨慎分享。",
                                      font=font("body_sm"), bg=ui.PANEL, fg=ui.MUTED,
                                      justify="left", anchor="w", wraplength=400)
        status_copy_prompt.pack(fill="x")
        display_lines = [("打开时的完整状态", full_status), *lines]
    for index, (name, value) in enumerate(display_lines):
        row = tk.Frame(card, bg=ui.PANEL, pady=LAYOUT["micro"])
        row.pack(fill="x")
        key = tk.Label(row, text=name, font=font("body", bold=True),
                       bg=ui.PANEL, fg=ui.MUTED, justify="left", anchor="nw")
        text = tk.Label(row, text=value or "—", font=font("body"),
                        bg=ui.PANEL, fg=ui.TEXT, justify="left", anchor="nw")
        rows.append((row,key,text,str(value or "—"), full_status is not None and index == 0))
        if index < len(display_lines) - 1:
            ui._divider(card).pack(fill="x")
    last_width = None

    def fit_rows(event=None):
        nonlocal last_width
        width = (event.width if event is not None else card.winfo_width()) - 2*LAYOUT["inline"]
        if width <= 1 or width == last_width:
            return
        last_width = width
        if status_copy_prompt is not None:
            status_copy_prompt.configure(wraplength=max(1, width-4))
        gap = LAYOUT["content"]
        label_width = min(label_max+8, max(1, round(width*.38)))
        value_width = max(1,width-label_width-gap)
        for row,key,text,raw,is_current_status in rows:
            # Keep ordinary parameters aligned; long values get the full
            # available line rather than an arbitrarily squeezed right column.
            stacked = (is_current_status or width < label_max+8+gap+value_font.measure("https://")+12
                       or "\n" in raw or value_font.measure(raw)>2*value_width)
            row.grid_columnconfigure(0, weight=1 if stacked else 0, minsize=0 if stacked else label_width)
            row.grid_columnconfigure(1, weight=0 if stacked else 1, minsize=0)
            key.configure(wraplength=max(1,(width if stacked else label_width)-4))
            text.configure(wraplength=max(1,(width if stacked else value_width)-4))
            if stacked:
                key.grid(row=0,column=0,columnspan=2,sticky="nw",padx=0,pady=0)
                text.grid(row=1,column=0,columnspan=2,sticky="ew",padx=0,pady=(LAYOUT["micro"],0))
            else:
                key.grid(row=0,column=0,columnspan=1,sticky="nw",padx=0,pady=0)
                text.grid(row=0,column=1,columnspan=1,sticky="ew",padx=(gap,0),pady=0)

    card.bind("<Configure>", fit_rows, add="+")
    footer = tk.Frame(shell, bg=ui.BG)
    footer.grid(row=2, column=0, sticky="ew", pady=(LAYOUT["inline"],0))
    footer.grid_columnconfigure(0,weight=1)
    message = tk.StringVar(value=f"{len(lines)} 项参数")
    feedback = tk.Label(footer,textvariable=message,font=font("body_sm"),
                        bg=ui.BG,fg=ui.MUTED,justify="left",anchor="w")
    feedback.grid(row=0,column=0,sticky="ew",padx=(0,LAYOUT["inline"]))

    def copy_details() -> None:
        text = "\n".join(f"{name}: {value}" for name, value in lines)
        try:
            dialog.clipboard_clear()
            dialog.clipboard_append(text)
            dialog.update_idletasks()
        except tk.TclError:
            message.set("复制失败，请重试")
        else:
            message.set(f"已复制 {len(lines)} 项参数")

    def copy_status() -> None:
        if full_status is None:
            return
        try:
            dialog.clipboard_clear()
            dialog.clipboard_append(full_status)
            dialog.update_idletasks()
        except tk.TclError:
            message.set("复制失败，请重试")
        else:
            message.set("已复制完整状态")

    def focusable(target):
        try:
            if target is None or not target.winfo_exists() or not target.winfo_viewable():
                return False
            if "state" in target.keys() and str(target.cget("state")) == "disabled":
                return False
            # A scrolled-out button can remain mapped; do not send focus
            # to an action clipped outside its own top-level or viewport.
            x, y = target.winfo_rootx(), target.winfo_rooty()
            r, b = x + target.winfo_width(), y + target.winfo_height()
            owner = target.winfo_toplevel()
            left, top, area_w, area_h, _, _ = _work_area(owner)
            if not (left <= x < r <= left + area_w and top <= y < b <= top + area_h):
                return False
            parent = target.master
            while parent is not None:
                px, py = parent.winfo_rootx(), parent.winfo_rooty()
                if not (px <= x < r <= px + parent.winfo_width()
                        and py <= y < b <= py + parent.winfo_height()):
                    return False
                if parent is owner:
                    break
                parent = parent.master
            return True
        except (KeyError, tk.TclError):
            return False

    def close(_event=None):
        try:
            focused = dialog.focus_displayof()
            owned = focused is not None and focused.winfo_toplevel() is dialog
        except (KeyError, tk.TclError):
            owned = False
        dialog.destroy()
        if owned and window.winfo_exists():
            if focusable(opener):
                opener.focus_force()
            elif not explicit_opener:
                # Retain the main workbench's compact-navigation fallback.
                # A caller from another window must never use that fallback
                # when its own action is no longer available.
                target = getattr(window,"_compact_workbench_switch",None)
                if focusable(target):
                    target.focus_force()
        return "break"

    copy_button = ui.ActionButton(footer,text="复制任务信息",command=copy_details,kind="primary",compact=True)
    copy_button.grid(row=0,column=1,sticky="e",padx=(0,LAYOUT["inline"]))
    close_button = ui.ActionButton(footer,text="关闭",command=close,kind="secondary",compact=True)
    close_button.grid(row=0,column=2,sticky="e")
    footer.bind("<Configure>",lambda event: feedback.configure(
        wraplength=max(1,event.width-copy_button.winfo_reqwidth()-close_button.winfo_reqwidth()-3*LAYOUT["inline"])),add="+")
    dialog.protocol("WM_DELETE_WINDOW",close)
    dialog.bind("<Escape>",close)
    # An explicit Open Details command owns this activation. Keep focus on
    # its scroll region, even with a modeless parent on a wide workstation.
    dialog.update_idletasks()
    fit_rows()
    dialog.lift()
    canvas.focus_force()


def _toggle_queue_pause(window) -> None:
    toggle = getattr(window, "toggle_queue_paused", None)
    if callable(toggle):
        toggle()
        _sync_pause_state(window)


def _sync_pause_state(window) -> None:
    presentation = getattr(window, "_galaxy_transfer_presentation", None)
    if presentation is not None:
        presentation.sync_queue_status()
        return
    paused = bool(getattr(window, "queue_paused", False))
    button = getattr(window, "_queue_pause_button", None)
    if button is not None:
        if paused:
            button.configure(text="继续队列")
        elif bool(getattr(window, "running", False)):
            button.configure(text="完成后暂停")
        else:
            button.configure(text="暂停队列")
    if paused:
        try:
            waiting = len(getattr(window, "pending_jobs", []))
            active = 1 if bool(getattr(window, "running", False)) else 0
            window._queue_count_var.set(f"当前 {active} · 等待 {waiting} · 已暂停")
            window._queue_summary_var.set(f"等待 {waiting} 项 · 暂停")
        except Exception:
            pass


def _sync_history_button(window, engine_module, *, force: bool = False,
                         waiting_count: int | None = None) -> None:
    button = getattr(window, "_history_button", None)
    if button is None:
        return
    now = time.monotonic()
    due = now >= float(getattr(window, "_history_next_refresh", 0.0) or 0.0)
    from desktop_task_identity import task_ui_run

    job = getattr(window, "job", None)
    if bool(getattr(window, "running", False)) and job is not None:
        # A different admitted run may replace the current slot between
        # two ticks without changing the running count (and add history
        # or remove recovery in the process). The volatile run token
        # detects that transition without retaining any Job or source.
        run = task_ui_run(window, job)
        active_identity = run.token if run is not None else id(job)
    else:
        active_identity = None
    # The base downloader clears running before the outer history/resume
    # wrappers finish saving. The worker slot remains owned until those
    # wrappers return. Its release must trigger another authoritative read,
    # even if neither the waiting count nor the active row has changed.
    worker_owned = bool(getattr(window, "_galaxy_worker_in_flight", False))
    if waiting_count is not None:
        # The native summary and its rows have already captured this queue
        # count. Refresh the total in the same paint when those local task
        # counts change, not on every 180 ms presentation tick.
        key = (waiting_count, active_identity, worker_owned)
        force = force or key != getattr(window, "_history_badge_lifecycle_key", None)
        if not force and not due:
            return
    else:
        if not force and not due:
            return
        lock = getattr(window, "_queue_lock", None)
        if lock is None:
            waiting_count = len(getattr(window, "pending_jobs", ()))
        else:
            with lock:
                waiting_count = len(getattr(window, "pending_jobs", ()))
        key = (waiting_count, active_identity, worker_owned)
    # Record the attempted key before invoking extension hooks. A malformed
    # hook or transient refresh failure must not force a retry storm on
    # every unchanged 180 ms tick. A different lifecycle or the normal
    # five-second refresh can retry; an unsuccessful hook keeps old text.
    window._history_badge_lifecycle_key = key
    window._history_next_refresh = now + 5.0
    # Retain the authoritative hooks (including history/resume and provider
    # identity deduplication). The independent five-second polling also
    # remains necessary for non-queue changes.
    try:
        count = len(load_history(engine_module))
    except Exception:
        count = 0
    text = run_history_button_hooks(window, engine_module, count, f"历史 {count}")
    if str(button.cget("text")) != text:
        button.configure(text=text)


def install_desktop_extras(engine_module):
    """Layer v0.11 workbench controls on top of the v0.10 desktop UI."""
    window_cls = engine_module.EngineWindow
    if getattr(window_cls, "_galaxy_desktop_extras_installed", False):
        return window_cls

    def queue_row_hook(window, row, queued, index: int, pending: list[Any]) -> None:
        if len(pending) < 2:
            return
        job_id = str(getattr(queued, "job_id", "") or "")
        if not job_id:
            return
        actions = getattr(row, "_galaxy_queue_action_area", row)
        up = ui._queue_row_action(
            actions, text="↑ 上移",
            command=lambda value=job_id: getattr(window, "move_queued_job")(value, -1),
            disabled=index == 0,
        )
        down = ui._queue_row_action(
            actions, text="↓ 下移",
            command=lambda value=job_id: getattr(window, "move_queued_job")(value, 1),
            disabled=index >= len(pending) - 1,
        )
        buttons = getattr(row, "_galaxy_queue_action_buttons", None)
        if buttons is None:
            # Preserve the older hook's fallback contract where the caller
            # supplies a plain row instead of an adaptive action area.
            down.pack(side="right", padx=(1, 0))
            up.pack(side="right", padx=(5, 0))
        else:
            buttons.update(up=up, down=down)

    register_queue_row_hook(window_cls, "desktop-extras", queue_row_hook, order=110)
    register_desktop_presenter(
        window_cls,
        "history",
        "desktop-extras",
        lambda window: _show_history(window, engine_module),
        order=110,
    )

    def after_build_ui(window) -> None:
        queue_head = window._queue_clear_button.master
        window._history_button = ui.ActionButton(
            queue_head,
            text="历史 0",
            command=lambda: show_desktop_presenter(window, "history"),
            kind="ghost",
            compact=True,
        )
        window._history_button.pack(side="right", anchor="n", padx=(0, 5))
        window._queue_pause_button = ui.ActionButton(
            queue_head,
            text="完成后暂停" if bool(getattr(window, "running", False)) else "暂停队列",
            command=lambda: _toggle_queue_pause(window),
            kind="ghost",
            compact=True,
        )
        window._queue_pause_button.pack(side="right", anchor="n", padx=(0, 5))

        actions = window.cancel_button.master
        window._job_detail_button = ui.ActionButton(
            actions,
            text="任务详情",
            command=lambda: _show_job_details(window, engine_module, include_current_status=True),
            kind="ghost",
            compact=True,
        )
        window._job_detail_button.pack(side="right", padx=(0, 7))
        window._open_file_button = ui.ActionButton(
            actions,
            text="打开文件",
            command=lambda: _open_current_file(window, engine_module),
            kind="secondary",
            compact=True,
        )
        window._open_file_button.pack(side="right", padx=(0, 7))
        window._history_next_refresh = 0.0
        _sync_pause_state(window)
        _sync_open_file_state(window)
        _sync_history_button(window, engine_module, force=True)

    def queue_tick_hook(window) -> None:
        _sync_pause_state(window)
        _sync_open_file_state(window)
        _sync_history_button(window, engine_module)

    register_after_build_ui_hook(window_cls, "desktop-extras", after_build_ui, order=110)
    register_queue_tick_hook(window_cls, "desktop-extras", queue_tick_hook, order=110)
    window_cls._galaxy_desktop_extras_installed = True
    return window_cls
