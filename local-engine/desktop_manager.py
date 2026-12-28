from __future__ import annotations

import hashlib
import json
import threading
import time
import tkinter as tk
import tkinter.font as tkfont
from concurrent.futures import Future
from pathlib import Path
from tkinter import messagebox, ttk
from typing import Any

import desktop_extras as extras
import desktop_ui as ui
from desktop_hooks import (
    register_after_build_ui_hook,
    register_desktop_presenter,
    register_job_lines_hook,
    show_desktop_presenter,
)
from job_history import (clear_history, load_history, retry_source_advice, RETRY_SOURCE_SAFE,
                         RETRY_SOURCE_REQUIRES_ORIGINAL, RETRY_SOURCE_ORIGINAL_LINK_ADVICE, RETRY_SOURCE_LEGACY_ADVICE)
from bridge_submission_policy import JobSubmissionResult
from workspace_policy import (
    DEFAULT_WORKSPACE_PREFERENCES,
    load_workspace_preferences,
    output_template,
    save_workspace_preferences,
)

STYLE_LABELS = {
    "title-id": "标题 [ID]（默认）",
    "title": "仅标题",
    "id-title": "ID - 标题",
}
STYLE_KEYS = {label: key for key, label in STYLE_LABELS.items()}
STATUS_FILTERS = {"全部": "", "完成": "completed", "失败": "failed", "取消": "cancelled"}
STATE_LABELS = {"completed": "完成", "failed": "失败", "cancelled": "取消"}


def _window_exists(window: tk.Misc | None) -> bool:
    if window is None:
        return False
    try:
        return bool(window.winfo_exists())
    except tk.TclError:
        return False


def _format_time(value: object) -> str:
    text = str(value or "").strip()
    if not text:
        return "—"
    return text.replace("T", " ").replace("Z", " UTC")


def _selected_history_item(tree: ttk.Treeview, items: dict[str, dict[str, Any]]) -> dict[str, Any] | None:
    selection = tree.selection()
    return items.get(selection[0]) if selection else None


_HISTORY_RETRY_LOCK = threading.Lock()
_HISTORY_RETRY_PENDING_TEXT = "重试提交中，等待确认"
_HISTORY_RETRY_PENDING_BUTTON = "提交确认中"
_HISTORY_RETRY_STALE_TEXT = "历史记录已更新，未提交重试"
_HISTORY_RETRY_FEEDBACK_LIMIT = 32


def _history_retry_id(item: dict[str, Any] | None) -> str:
    return str(item.get("id") or "") if item else ""


def _history_retry_revision(item: dict[str, Any] | None) -> str:
    if not item:
        return ""
    try:
        canonical = json.dumps(item, sort_keys=True, ensure_ascii=True, separators=(",", ":"))
    except (TypeError, ValueError):
        return ""
    # Keep only a private, non-persistent revision digest. In particular, a
    # later record reusing an ID cannot inherit an old success/reject notice.
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _history_retry_status(window, item: dict[str, Any] | None) -> tuple[bool, str]:
    ident = _history_retry_id(item)
    if not ident:
        return False, ""
    revision = _history_retry_revision(item)
    with _HISTORY_RETRY_LOCK:
        if ident in getattr(window, "_history_retry_pending", {}):
            return True, _HISTORY_RETRY_PENDING_TEXT
        previous_revision, message = getattr(window, "_history_retry_feedback", {}).get(ident, ("", ""))
        return False, message if revision and revision == previous_revision else ""


def _retry_feedback(window, ident: str, revision: str, message: str) -> None:
    """Caller holds the retry lock. Keep only bounded, safe display receipts."""
    feedback = getattr(window, "_history_retry_feedback", None)
    if feedback is None:
        feedback = window._history_retry_feedback = {}
    feedback.pop(ident, None)
    feedback[ident] = (revision, message)
    while len(feedback) > _HISTORY_RETRY_FEEDBACK_LIMIT:
        feedback.pop(next(iter(feedback)))


def _register_history_retry_listener(window, name: str, callback) -> None:
    # UI thread only. Dialog recreation replaces, rather than multiplies,
    # listeners; the application-owned pending map is deliberately separate.
    listeners = getattr(window, "_history_retry_listeners", None)
    if listeners is None:
        listeners = window._history_retry_listeners = {}
    listeners[name] = callback


def _unregister_history_retry_listener(window, name: str, callback) -> None:
    listeners = getattr(window, "_history_retry_listeners", {})
    if listeners.get(name) is callback:
        listeners.pop(name, None)


def _refresh_history_retry_listeners(window) -> None:
    for callback in tuple(getattr(window, "_history_retry_listeners", {}).values()):
        try:
            callback()
        except tk.TclError:
            # A dialog can be destroyed between receipt delivery and refresh.
            pass


def _begin_history_retry(window, engine_module, item: dict[str, Any]):
    ident = _history_retry_id(item)
    revision = _history_retry_revision(item)
    if not ident or not revision:
        return None
    with _HISTORY_RETRY_LOCK:
        if ident in getattr(window, "_history_retry_pending", {}):
            return None
    # The legacy manager's displayed row can outlive a clear or replacement.
    # Revalidate one exact current record, never infer identity from its URL.
    matches = [record for record in load_history(engine_module) if _history_retry_id(record) == ident]
    with _HISTORY_RETRY_LOCK:
        pending = getattr(window, "_history_retry_pending", None)
        if pending is None:
            pending = window._history_retry_pending = {}
        if ident in pending:
            return None
        if len(matches) != 1 or matches[0] != item:
            _retry_feedback(window, ident, revision, _HISTORY_RETRY_STALE_TEXT)
            return None
        token = object()
        pending[ident] = token
        getattr(window, "_history_retry_feedback", {}).pop(ident, None)
        return token


def _retry_receipt_text(result: JobSubmissionResult) -> str:
    if result.accepted:
        return "重试已加入等待队列" if result.code == "QUEUED" else "重试已提交"
    # Local feedback must not expose a URL, validation exception or token.
    return {
        "QUEUE_FULL": "队列已满，重试未提交",
        "ENGINE_SHUTTING_DOWN": "正在关闭，重试未提交",
        "BAD_REQUEST": "任务参数无效，重试未提交",
        "ENGINE_HANDOFF_TIMEOUT": "提交未执行，可再次重试",
    }.get(result.code, "重试未提交，请稍后再试")


def _finish_history_retry(window, ident: str, revision: str, token, result: JobSubmissionResult) -> bool:
    with _HISTORY_RETRY_LOCK:
        pending = getattr(window, "_history_retry_pending", {})
        if pending.get(ident) is not token:
            return False
        pending.pop(ident)
        _retry_feedback(window, ident, revision, _retry_receipt_text(result))
        return True


def _submit_history_retry(window, engine_module, item: dict[str, Any], payload: dict[str, Any]) -> bool:
    # Both standard and smart paths may change options, but neither may
    # synthesize a different source or bypass a blocked history record.
    stored_source = str((item.get("retryPayload") or {}).get("sourceUrl") or "").strip()
    if (item.get("retrySourceStatus") == "requires-original-link" or not stored_source
            or str(payload.get("sourceUrl") or "").strip() != stored_source):
        return False
    ident = _history_retry_id(item)
    revision = _history_retry_revision(item)
    token = _begin_history_retry(window, engine_module, item)
    if token is None:
        _refresh_history_retry_listeners(window)
        return False

    def worker() -> None:
        receipt: Future[JobSubmissionResult] = Future()
        submit = getattr(window, "_submit_history_retry_job", None)
        if not callable(submit):
            receipt.set_result(JobSubmissionResult(False, "Local retry admission unavailable", 500, "INTERNAL_ERROR"))
        else:
            try:
                submit(payload, receipt)
            except Exception:
                # The native submission path publishes a definite validation
                # failure itself. Do not infer failure if an admission may
                # already be claimed; wait for its actual receipt.
                pass
        result = receipt.result()
        if not _finish_history_retry(window, ident, revision, token, result):
            return
        try:
            window.after(0, lambda: _refresh_history_retry_listeners(window))
        except (tk.TclError, RuntimeError):
            pass

    # The pending state is visible immediately, before starting this worker.
    # No lock is held while refreshing widgets or scheduling the thread.
    started = False
    try:
        _refresh_history_retry_listeners(window)
    finally:
        try:
            threading.Thread(target=worker, daemon=True).start()
            started = True
        except Exception:
            _finish_history_retry(window, ident, revision, token,
                                  JobSubmissionResult(False, "Local retry worker not started", 500, "INTERNAL_ERROR"))
            _refresh_history_retry_listeners(window)
    return started


def _confirm_historical_retry_source(engine_module, item: dict[str, Any], parent: tk.Misc) -> bool:
    if item.get("retrySourceStatus") == RETRY_SOURCE_SAFE:
        return True
    if item.get("retrySourceStatus") == RETRY_SOURCE_REQUIRES_ORIGINAL:
        messagebox.showinfo(engine_module.APP_NAME, RETRY_SOURCE_ORIGINAL_LINK_ADVICE, parent=parent)
        return False
    # Old records may have discarded an unknown resource selector. Keep an
    # explicit user choice to use the saved address, not a silent original-
    # parameters guarantee. Do not display or reconstruct removed fields.
    return bool(messagebox.askyesno(
        engine_module.APP_NAME,
        RETRY_SOURCE_LEGACY_ADVICE + "\n\n是否仍使用历史保存的地址提交重试？",
        parent=parent, default="no",
    ))


def _retry_history_item(window, engine_module, item: dict[str, Any], parent: tk.Misc) -> bool:
    payload = dict(item.get("retryPayload") or {})
    source_url = str(payload.get("sourceUrl") or "").strip()
    if not source_url:
        messagebox.showinfo(
            engine_module.APP_NAME,
            RETRY_SOURCE_ORIGINAL_LINK_ADVICE,
            parent=parent,
        )
        return False
    if not _confirm_historical_retry_source(engine_module, item, parent):
        return False

    # A deliberate retry must not be suppressed by the optional download archive.
    payload["skipPreviouslyDownloaded"] = False
    payload["displayTitle"] = str(item.get("fileName") or item.get("label") or item.get("sourceHost") or "历史任务重试")[:120]
    return _submit_history_retry(window, engine_module, item, payload)


def _legacy_history_geometry(area: tuple[int, int, int, int, int, int], high_dpi: bool) -> tuple[int, int, int, int, int, int]:
    """Prefer the familiar history size without inventing monitor pixels."""
    left, top, width, height, chrome_w, chrome_h = area
    client_w = max(1, width - chrome_w)
    client_h = max(1, height - chrome_h)
    target_w = min(980, max(1, client_w - 30))
    # Large native text needs the real vertical budget. The monitor work area
    # already excludes system UI/native chrome where the platform exposes it.
    target_h = min(600, max(1, client_h - (24 if high_dpi else 80)))
    # The compact layout keeps the action/query rows usable with the larger
    # native type. Never force even this minimum beyond the real work area.
    min_w = min(770, target_w)
    min_h = min(520 if high_dpi else 470, target_h)
    x = left + max(0, (width - target_w - chrome_w) // 2)
    y = top + max(0, (height - target_h - chrome_h) // 2)
    return target_w, target_h, min_w, min_h, x, y


def _show_history_manager(window, engine_module) -> None:
    existing = getattr(window, "_history_window", None)
    if _window_exists(existing):
        existing.deiconify()
        existing.lift()
        try:
            existing.focus_force()
        except tk.TclError:
            pass
        return

    dialog = tk.Toplevel(window)
    window._history_window = dialog
    dialog.title("下载历史 · Galaxy Local Engine")
    dialog.configure(bg=ui.BG)
    dialog.transient(window)
    from desktop_dpi import _work_area
    from desktop_design_tokens import LAYOUT, font

    high_dpi = float(dialog.tk.call("tk", "scaling")) > 1.8
    target_w, target_h, min_w, min_h, x, y = _legacy_history_geometry(_work_area(window), high_dpi)
    dialog.minsize(min_w, min_h)
    try:
        dialog.geometry(f"{target_w}x{target_h}+{x}+{y}")
    except tk.TclError:
        # Some window managers interpret negative multi-monitor offsets
        # differently. Keep the bounded client size and let the WM place it.
        dialog.geometry(f"{target_w}x{target_h}")

    # Only the table expands vertically. The old sequence of packed widgets
    # could consume the entire short viewport before mapping the footer.
    history_compact = high_dpi and (target_w < 875 or target_h < 570)
    shell_pad = LAYOUT["content"] if history_compact else LAYOUT["section"]
    gap = LAYOUT["micro"] if history_compact else LAYOUT["inline"]
    title_gap = LAYOUT["micro"]
    shell = tk.Frame(dialog, bg=ui.BG, padx=shell_pad,
                     pady=LAYOUT["inline"] if history_compact else LAYOUT["content"])
    shell.pack(fill="both", expand=True)
    shell.grid_columnconfigure(0, weight=1)
    shell.grid_rowconfigure(3, weight=1)
    title = ui._label(shell, "下载历史", size=16, weight="bold", bg=ui.BG)
    introduction_text = "支持搜索、状态筛选和安全重试。历史只保存在本机；未知 URL 查询参数不会持久化。"
    compact_introduction = "历史仅本机保存；未知 URL 查询参数不保存。"
    introduction = ui._label(shell, introduction_text, size=8, color=ui.MUTED, bg=ui.BG, anchor="w", justify="left")
    # Use a non-displayed native label for true Tk font/wrap measurement.
    # The longest explanation and every local receipt get the same reserved
    # height, avoiding a moving table or footer when the retry state changes.
    introduction_probe = ui._label(shell, size=8, color=ui.MUTED, bg=ui.BG, anchor="w", justify="left")
    receipt_variants = (
        _HISTORY_RETRY_PENDING_TEXT, _HISTORY_RETRY_STALE_TEXT,
        *(_retry_receipt_text(JobSubmissionResult(accepted, "", 0, code)) for accepted, code in (
            (True, "QUEUED"), (True, "ACCEPTED"), (False, "QUEUE_FULL"),
            (False, "ENGINE_SHUTTING_DOWN"), (False, "BAD_REQUEST"),
            (False, "ENGINE_HANDOFF_TIMEOUT"), (False, "INTERNAL_ERROR"),
        )),
    )

    filters = tk.Frame(shell, bg=ui.BG)
    filters.grid(row=2, column=0, columnspan=2, sticky="ew", pady=(0, gap))
    search_var = tk.StringVar()
    status_var = tk.StringVar(value="全部")
    search_label = ui._label(filters, "搜索", size=8, color=ui.MUTED, bg=ui.BG)
    search = ui._entry(filters, search_var, 1)
    search.configure(bg=ui.PANEL, fg=ui.TEXT, insertbackground=ui.TEXT,
                     selectbackground=ui.COLOR["button_primary"], selectforeground=ui.COLOR["button_primary_text"])
    status_label = ui._label(filters, "状态", size=8, color=ui.MUTED, bg=ui.BG)
    status_selector = ttk.Combobox(
        filters, textvariable=status_var, values=tuple(STATUS_FILTERS),
        width=8, state="readonly", style="Galaxy.TCombobox",
    )
    count_var = tk.StringVar(value="0 条")
    count_label = ui._label(filters, variable=count_var, size=8, color=ui.SUBTLE, bg=ui.BG)
    count_font = tkfont.Font(master=dialog, font=count_label.cget("font"))
    count_width = max(count_label.winfo_reqwidth(), count_font.measure("300 条") + 4)
    filter_signature = None
    header_signature = None

    def layout_header(width: int) -> None:
        nonlocal filter_signature, header_signature
        if width < 1:
            return
        signature = (width, history_compact)
        if signature != header_signature:
            header_signature = signature
            default_intro = compact_introduction if history_compact else introduction_text
            if str(introduction.cget("text")) in (introduction_text, compact_introduction):
                introduction.configure(text=default_intro)
            # In the short high-DPI window, keep the real large title and
            # privacy explanation side by side instead of consuming two
            # entire header rows. The search/filter controls still display
            # their actual names directly below.
            if history_compact:
                shell.grid_columnconfigure(0, weight=0)
                shell.grid_columnconfigure(1, weight=1)
                title.grid(row=0, column=0, columnspan=1, sticky="nw")
                introduction.grid(row=0, column=1, columnspan=1, sticky="ew", padx=(gap, 0), pady=0)
                wrap = max(1, width - title.winfo_reqwidth() - gap - title_gap)
                shell.grid_rowconfigure(1, minsize=0)
            else:
                shell.grid_columnconfigure(0, weight=1)
                shell.grid_columnconfigure(1, weight=0)
                title.grid(row=0, column=0, columnspan=2, sticky="w")
                introduction.grid(row=1, column=0, columnspan=2, sticky="new", padx=0, pady=(title_gap, gap))
                wrap = max(1, width - title_gap)
                shell.grid_rowconfigure(0, minsize=0)
            introduction.configure(wraplength=wrap)
            introduction_probe.configure(wraplength=wrap)
            intro_height = 0
            for message in (default_intro, *receipt_variants):
                introduction_probe.configure(text=message)
                intro_height = max(intro_height, introduction_probe.winfo_reqheight())
            if history_compact:
                shell.grid_rowconfigure(0, minsize=max(title.winfo_reqheight(), intro_height))
                filters.grid_configure(pady=(gap, gap))
            else:
                shell.grid_rowconfigure(1, minsize=intro_height + title_gap + gap)
                filters.grid_configure(pady=(0, gap))
        # Actual native widths include theme padding and the combo arrow.
        # Keep the input usable rather than fixing it to 34 wide characters.
        needed = (search_label.winfo_reqwidth() + 120 + status_label.winfo_reqwidth()
                  + status_selector.winfo_reqwidth() + count_width + 5 * gap)
        compact = width < needed
        signature = (compact, gap)
        if signature == filter_signature:
            return
        filter_signature = signature
        for col in range(5):
            filters.grid_columnconfigure(col, weight=0, minsize=0)
        filters.grid_columnconfigure(1, weight=1)
        filters.grid_columnconfigure(4, minsize=count_width)
        search_label.grid(row=0, column=0, sticky="w", padx=(0, gap))
        input_pad = 3 if history_compact else 5
        if compact:
            search.grid(row=0, column=1, columnspan=4, sticky="ew", ipady=input_pad, padx=0)
            status_label.grid(row=1, column=0, sticky="w", padx=(0, gap), pady=(gap, 0))
            status_selector.grid(row=1, column=1, columnspan=3, sticky="w", padx=0, pady=(gap, 0))
            count_label.grid(row=1, column=4, sticky="e", pady=(gap, 0))
        else:
            search.grid(row=0, column=1, columnspan=1, sticky="ew", ipady=input_pad, padx=(0, 2 * gap))
            status_label.grid(row=0, column=2, sticky="w", padx=(0, gap), pady=0)
            status_selector.grid(row=0, column=3, columnspan=1, sticky="w", padx=(0, gap), pady=0)
            count_label.grid(row=0, column=4, sticky="e", pady=0)

    initial_width = max(1, target_w - 2 * shell_pad)
    layout_header(initial_width)

    card = tk.Frame(shell, bg=ui.PANEL, padx=gap, pady=gap, highlightthickness=1, highlightbackground=ui.BORDER)
    card.grid(row=3, column=0, columnspan=2, sticky="nsew")
    card.grid_rowconfigure(0, weight=1)
    card.grid_columnconfigure(0, weight=1)

    style = ttk.Style(dialog)
    cell_font = font("body_sm")
    heading_font = font("body_sm", bold=True)
    cell_metrics = tkfont.Font(master=dialog, font=cell_font)
    header_metrics = tkfont.Font(master=dialog, font=heading_font)
    style.configure(
        "Galaxy.History.Treeview",
        background=ui.PANEL,
        fieldbackground=ui.PANEL,
        foreground=ui.TEXT,
        font=cell_font,
        rowheight=max(30, cell_metrics.metrics("linespace") + 8),
        borderwidth=0,
    )
    style.configure(
        "Galaxy.History.Treeview.Heading",
        background=ui.PANEL_2,
        foreground=ui.MUTED,
        relief="flat",
        font=heading_font,
    )
    style.map(
        "Galaxy.History.Treeview",
        background=[("selected", ui.COLOR["selection_fill"])],
        foreground=[("selected", ui.COLOR["selection_text"])],
    )
    horizontal_style = "Galaxy.History.Horizontal.TScrollbar"
    style.configure(horizontal_style, troughcolor=ui.PANEL, background=ui.COLOR["scroll_thumb"],
                    bordercolor=ui.PANEL, lightcolor=ui.COLOR["scroll_thumb"], darkcolor=ui.COLOR["scroll_thumb"],
                    arrowcolor=ui.MUTED)
    style.map(horizontal_style, background=[("pressed", ui.COLOR["scroll_thumb_hover"]),
                                           ("active", ui.COLOR["scroll_thumb_hover"])])

    columns = ("time", "state", "source", "quality", "duration", "file")
    tree = ttk.Treeview(
        card, columns=columns, show="headings", style="Galaxy.History.Treeview",
        selectmode="browse", height=2,
    )
    headings = {
        "time": ("完成时间", 145),
        "state": ("状态", 62),
        "source": ("来源", 130),
        "quality": ("画质", 65),
        "duration": ("耗时", 70),
        "file": ("文件 / 任务", 405),
    }
    examples = {"time": ("2026-12-27 00:00:00 UTC", "2026-12-27 00:00:00 +00:00"),
                "state": tuple(STATE_LABELS.values()), "quality": ("1080p", "best"),
                "duration": ("1209600.0s",)}
    if high_dpi:
        # With the larger real font and genuine horizontal scrolling already
        # available, a header-sized source column makes hosts unrecognizable.
        # Reserve a common hostname at actual font size, not a shrunken font.
        examples["source"] = ("example.invalid", "media.example.net")
    scrollbar = ttk.Scrollbar(card, orient="vertical", command=tree.yview)
    horizontal = ttk.Scrollbar(card, orient="horizontal", command=tree.xview, style=horizontal_style, takefocus=False)
    minimums, widths = {}, {}
    for key, (column_title, preferred) in headings.items():
        minimum = max(55, header_metrics.measure(column_title) + 16,
                      max((cell_metrics.measure(value) + 16 for value in examples.get(key, ())), default=0))
        minimums[key], widths[key] = minimum, max(preferred, minimum)
    # Keep preferred widths when there is room. On small screens use the
    # measured minima instead of clipping headers; remaining width is the
    # filename's flexible portion. This is only initialization, never a
    # resize-time reset of a user's manually adjusted columns.
    # The actual native Treeview viewport has a two-pixel inset on both
    # sides even with borderwidth=0. Using the widget's outer width creates
    # a fake four-pixel horizontal overflow on a fitting table.
    tree_inset = 4
    budget = max(1, initial_width - 2 * (gap + 1) - scrollbar.winfo_reqwidth() - tree_inset)
    for key in ("file", "source", "quality", "state", "duration", "time"):
        excess = max(0, sum(widths.values()) - budget)
        widths[key] -= min(excess, widths[key] - minimums[key])
    widths["file"] += max(0, budget - sum(widths.values()))
    for key, (column_title, _) in headings.items():
        tree.heading(key, text=column_title, anchor="w")
        tree.column(key, width=widths[key], minwidth=minimums[key], stretch=False, anchor="w")
    last_viewport = budget
    horizontal_visible = False

    def set_horizontal(first: str, last: str) -> None:
        nonlocal horizontal_visible
        horizontal.set(first, last)
        if tree.winfo_width() <= tree_inset:
            return
        overflow = float(first) > 0.0 or float(last) < 1.0
        if overflow == horizontal_visible:
            return
        horizontal_visible = overflow
        if overflow:
            horizontal.configure(takefocus=True)
            horizontal.grid(row=1, column=0, sticky="ew")
        else:
            # Remove the non-applicable keyboard stop too. If a resize hid
            # the exact focused scrollbar, leave focus in its own table.
            try:
                focused = dialog.focus_displayof()
            except (tk.TclError, KeyError):
                focused = None
            horizontal.configure(takefocus=False)
            horizontal.grid_remove()
            if focused is horizontal:
                tree.focus_set()

    def resize_columns(event) -> None:
        nonlocal last_viewport
        view = event.width - tree_inset
        if view < 1 or view == last_viewport:
            return
        total = sum(int(tree.column(key, "width")) for key in columns)
        current = int(tree.column("file", "width"))
        if total <= last_viewport or view > total:
            # Existing manual overflow is preserved until genuinely enough
            # width exists. Otherwise only the elastic filename takes up
            # the changed viewport; other column dividers stay as the user
            # left them. No column reset on selection/receipt/vertical resize.
            preferred = max(minimums["file"], current + view - total)
            if preferred != current:
                tree.column("file", width=preferred)
        last_viewport = view

    tree.configure(yscrollcommand=scrollbar.set, xscrollcommand=set_horizontal)
    tree.grid(row=0, column=0, sticky="nsew")
    scrollbar.grid(row=0, column=1, sticky="ns")
    tree.bind("<Configure>", resize_columns, add="+")

    def horizontal_key(delta: int) -> str:
        tree.xview_scroll(delta, "units")
        return "break"

    horizontal.bind("<Left>", lambda _event: horizontal_key(-1))
    horizontal.bind("<Right>", lambda _event: horizontal_key(1))
    tree.bind("<Shift-Left>", lambda _event: horizontal_key(-1), add="+")
    tree.bind("<Shift-Right>", lambda _event: horizontal_key(1), add="+")

    item_by_iid: dict[str, dict[str, Any]] = {}
    retry_button: ui.ActionButton | None = None

    def selection_changed(_event=None) -> None:
        if retry_button is None:
            return
        item = _selected_history_item(tree, item_by_iid)
        pending, feedback = _history_retry_status(window, item)
        legacy = bool(item and item.get("retryable") and item.get("retrySourceStatus") != RETRY_SOURCE_SAFE)
        retry_button.configure(text=_HISTORY_RETRY_PENDING_BUTTON if pending else "旧地址重试" if legacy else "重新下载")
        retry_button.state(["!disabled"] if item and item.get("retryable") and not pending else ["disabled"])
        introduction.configure(text=feedback or retry_source_advice(item) or (compact_introduction if history_compact else introduction_text))

    def refresh(*_args) -> None:
        selected_id = None
        current = _selected_history_item(tree, item_by_iid)
        if current:
            selected_id = str(current.get("id") or "")
        for iid in tree.get_children():
            tree.delete(iid)
        item_by_iid.clear()

        query = search_var.get().strip().lower()
        state_filter = STATUS_FILTERS.get(status_var.get(), "")
        shown = 0
        for index, item in enumerate(load_history(engine_module)):
            if state_filter and str(item.get("state")) != state_filter:
                continue
            haystack = " ".join(
                str(item.get(key) or "")
                for key in ("label", "fileName", "sourceHost", "sourceUrl", "detail", "videoQuality")
            ).lower()
            if query and query not in haystack:
                continue
            iid = str(index)
            item_by_iid[iid] = item
            duration = float(item.get("durationSeconds") or 0)
            tree.insert(
                "",
                "end",
                iid=iid,
                values=(
                    _format_time(item.get("finishedAt")),
                    STATE_LABELS.get(str(item.get("state")), str(item.get("state") or "—")),
                    item.get("sourceHost") or "—",
                    item.get("videoQuality") or "—",
                    f"{duration:.1f}s" if duration else "—",
                    item.get("fileName") or item.get("label") or "—",
                ),
            )
            shown += 1
        count_var.set(f"{shown} 条")
        if selected_id:
            for iid, item in item_by_iid.items():
                if str(item.get("id") or "") == selected_id:
                    tree.selection_set(iid)
                    break
        if not tree.selection() and tree.get_children():
            tree.selection_set(tree.get_children()[0])
        selection_changed()
        window._history_next_refresh = 0.0
        try:
            extras._sync_history_button(window, engine_module, force=True)
        except Exception:
            pass

    def open_selected_file() -> None:
        item = _selected_history_item(tree, item_by_iid)
        path = Path(str(item.get("filePath"))) if item and item.get("filePath") else None
        if path is None or not path.exists():
            messagebox.showinfo(engine_module.APP_NAME, "这个历史任务没有可用的本地文件。", parent=dialog)
            return
        try:
            extras._open_path(path)
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror(engine_module.APP_NAME, f"无法打开文件：\n{exc}", parent=dialog)

    def reveal_selected() -> None:
        item = _selected_history_item(tree, item_by_iid)
        path = Path(str(item.get("filePath"))) if item and item.get("filePath") else None
        if path is None or not path.exists():
            messagebox.showinfo(engine_module.APP_NAME, "这个历史任务没有可定位的本地文件。", parent=dialog)
            return
        try:
            extras._open_path(path, select_file=True)
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror(engine_module.APP_NAME, f"无法定位文件：\n{exc}", parent=dialog)

    def copy_source() -> None:
        item = _selected_history_item(tree, item_by_iid)
        value = str(item.get("sourceUrl") or "") if item else ""
        if not value:
            return
        dialog.clipboard_clear()
        dialog.clipboard_append(value)
        dialog.update_idletasks()

    def retry_selected() -> None:
        item = _selected_history_item(tree, item_by_iid)
        if item and not _retry_history_item(window, engine_module, item, dialog):
            _pending, feedback = _history_retry_status(window, item)
            if feedback == _HISTORY_RETRY_STALE_TEXT:
                # Remove/reload the stale visible row rather than leaving an
                # apparently actionable historical record that no longer exists.
                refresh()
                introduction.configure(text=_HISTORY_RETRY_STALE_TEXT)

    def clear_all() -> None:
        if not load_history(engine_module):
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
    footer.grid(row=4, column=0, columnspan=2, sticky="ew", pady=(gap, 0))
    # Physical order and widget creation order match. Only positions change
    # when the actual available width changes; no command or button instance
    # is recreated and a pending receipt cannot make its control disappear.
    clear_button = ui.ActionButton(footer, text="清空历史", command=clear_all, kind="ghost", compact=True)
    retry_button = ui.ActionButton(footer, text="重新下载", command=retry_selected, kind="primary", compact=True)
    open_button = ui.ActionButton(footer, text="打开文件", command=open_selected_file, kind="secondary", compact=True)
    reveal_button = ui.ActionButton(footer, text="定位文件", command=reveal_selected, kind="ghost", compact=True)
    copy_button = ui.ActionButton(footer, text="复制来源", command=copy_source, kind="ghost", compact=True)
    actions = (clear_button, retry_button, open_button, reveal_button, copy_button)
    retry_width = retry_button.winfo_reqwidth()
    retry_button.configure(text=_HISTORY_RETRY_PENDING_BUTTON)
    retry_width = max(retry_width, retry_button.winfo_reqwidth())
    retry_button.configure(text="重新下载")
    retry_button.state(["disabled"])
    footer_signature = None

    def layout_footer(width: int) -> None:
        nonlocal footer_signature
        if width < 1:
            return
        sizes = tuple(max(button.winfo_reqwidth(), retry_width if button is retry_button else 0)
                      for button in actions)
        height = max(44, *(button.winfo_reqheight() for button in actions))
        signature = (width, sizes, height, gap)
        if signature == footer_signature:
            return
        footer_signature = signature
        rows = [[]]
        for button, required in zip(actions, sizes):
            used = sum(size for _, size in rows[-1]) + gap * max(0, len(rows[-1]) - 1)
            if rows[-1] and used + gap + required > width:
                rows.append([])
            rows[-1].append((button, required))
        for index, row in enumerate(rows):
            y = index * (height + gap)
            remaining = row
            if row[0][0] is clear_button:
                clear_button.place(x=0, y=y, width=row[0][1], height=height)
                remaining = row[1:]
            # On a wide row keep destructive Clear at the left, the primary
            # retry and file actions at the right. The same visual order wraps
            # naturally on constrained widths, all remaining physical targets.
            used = sum(size for _, size in remaining) + gap * max(0, len(remaining) - 1)
            x = max(0, width - used)
            for button, required in remaining:
                button.place(x=x, y=y, width=required, height=height)
                x += required + gap
        footer.configure(height=len(rows) * height + (len(rows) - 1) * gap)

    layout_footer(initial_width)
    footer.bind("<Configure>", lambda event: layout_footer(event.width), add="+")

    def fit_layout(event) -> None:
        nonlocal history_compact, shell_pad, gap
        if event.widget is not dialog:
            return
        compact = high_dpi and (event.width < 875 or event.height < 570)
        if compact != history_compact:
            history_compact = compact
            shell_pad = LAYOUT["content"] if compact else LAYOUT["section"]
            gap = LAYOUT["micro"] if compact else LAYOUT["inline"]
            shell.configure(padx=shell_pad, pady=LAYOUT["inline"] if compact else LAYOUT["content"])
            card.configure(padx=gap, pady=gap)
            footer.grid_configure(pady=(gap, 0))
        width = max(1, event.width - 2 * shell_pad)
        layout_header(width)
        layout_footer(width)

    dialog.bind("<Configure>", fit_layout, add="+")

    tree.bind("<<TreeviewSelect>>", selection_changed)
    tree.bind("<Double-1>", lambda _event: open_selected_file())
    search_var.trace_add("write", lambda *_args: refresh())
    status_var.trace_add("write", lambda *_args: refresh())

    def dispose(event=None) -> None:
        if event is not None and event.widget is not dialog:
            return
        _unregister_history_retry_listener(window, "manager", selection_changed)
        if getattr(window, "_history_window", None) is dialog:
            window._history_window = None

    def close() -> None:
        dispose()
        dialog.destroy()

    dialog.bind("<Destroy>", dispose, add="+")
    dialog.protocol("WM_DELETE_WINDOW", close)
    _register_history_retry_listener(window, "manager", selection_changed)
    refresh()


def _pending_snapshot(window) -> list[Any]:
    lock = getattr(window, "_queue_lock", None)
    if lock is None:
        return list(getattr(window, "pending_jobs", []))
    with lock:
        return list(getattr(window, "pending_jobs", []))


def _show_queue_manager(window, engine_module) -> None:
    existing = getattr(window, "_queue_manager_window", None)
    if _window_exists(existing):
        existing.deiconify()
        existing.lift()
        return

    dialog = tk.Toplevel(window)
    window._queue_manager_window = dialog
    dialog.title("队列管理 · Galaxy Local Engine")
    dialog.geometry("760x520")
    dialog.minsize(650, 420)
    dialog.configure(bg=ui.BG)
    dialog.transient(window)

    shell = tk.Frame(dialog, bg=ui.BG, padx=20, pady=18)
    shell.pack(fill="both", expand=True)
    ui._label(shell, "等待队列管理", size=16, weight="bold", bg=ui.BG).pack(anchor="w")
    ui._label(
        shell,
        "可多选批量移除或整体调整优先级；这些操作不会中断当前正在下载的任务。",
        size=8,
        color=ui.MUTED,
        bg=ui.BG,
    ).pack(anchor="w", pady=(4, 12))

    status_var = tk.StringVar()
    ui._label(shell, variable=status_var, size=8, weight="bold", color=ui.CYAN, bg=ui.BG).pack(anchor="w", pady=(0, 8))

    card = tk.Frame(shell, bg=ui.PANEL, padx=10, pady=10, highlightthickness=1, highlightbackground=ui.BORDER)
    card.pack(fill="both", expand=True)
    columns = ("position", "title", "source")
    tree = ttk.Treeview(card, columns=columns, show="headings", selectmode="extended", style="Galaxy.History.Treeview")
    tree.heading("position", text="#")
    tree.heading("title", text="任务")
    tree.heading("source", text="来源")
    tree.column("position", width=45, stretch=False, anchor="center")
    tree.column("title", width=450, minwidth=250, stretch=True)
    tree.column("source", width=170, minwidth=120, stretch=False)
    scrollbar = ttk.Scrollbar(card, orient="vertical", command=tree.yview)
    tree.configure(yscrollcommand=scrollbar.set)
    scrollbar.pack(side="right", fill="y")
    tree.pack(side="left", fill="both", expand=True)
    id_by_iid: dict[str, str] = {}
    last_signature: tuple[str, ...] = ()

    def selected_ids() -> list[str]:
        return [id_by_iid[iid] for iid in tree.selection() if iid in id_by_iid]

    def refresh(force: bool = False) -> None:
        nonlocal last_signature
        pending = _pending_snapshot(window)
        signature = tuple(str(getattr(item, "job_id", "")) for item in pending)
        paused = bool(getattr(window, "queue_paused", False))
        active = 1 if bool(getattr(window, "running", False)) else 0
        status_var.set(f"当前 {active} · 等待 {len(pending)} · {'队列已暂停' if paused else '自动继续'}")
        if not force and signature == last_signature:
            return
        selected = set(selected_ids())
        for iid in tree.get_children():
            tree.delete(iid)
        id_by_iid.clear()
        for index, queued in enumerate(pending, start=1):
            job_id = str(getattr(queued, "job_id", "") or "")
            iid = str(index - 1)
            id_by_iid[iid] = job_id
            tree.insert(
                "",
                "end",
                iid=iid,
                values=(
                    index,
                    str(getattr(queued, "label", "Queued download") or "Queued download"),
                    str(getattr(queued, "source_host", "") or "—"),
                ),
            )
            if job_id in selected:
                tree.selection_add(iid)
        last_signature = signature

    def move_selected(edge: str) -> None:
        ids = selected_ids()
        mover = getattr(window, "move_queued_jobs", None)
        if callable(mover) and ids:
            mover(ids, edge)
            refresh(force=True)

    def nudge_selected(direction: int) -> None:
        ids = selected_ids()
        if not ids:
            return
        mover = getattr(window, "move_queued_job", None)
        if not callable(mover):
            return
        iterable = ids if direction < 0 else list(reversed(ids))
        for job_id in iterable:
            mover(job_id, direction)
        refresh(force=True)

    def remove_selected() -> None:
        ids = selected_ids()
        remover = getattr(window, "remove_queued_jobs", None)
        if callable(remover) and ids:
            removed = int(remover(ids))
            if removed:
                window.set_status(window.status_var.get(), f"已从等待队列移除 {removed} 个任务。")
            refresh(force=True)

    def clear_all() -> None:
        clear = getattr(window, "clear_queued_jobs", None)
        if callable(clear):
            removed = int(clear())
            if removed:
                window.set_status(window.status_var.get(), f"已清空 {removed} 个等待任务；当前任务不受影响。")
            refresh(force=True)

    def toggle_pause() -> None:
        toggle = getattr(window, "toggle_queue_paused", None)
        if callable(toggle):
            toggle()
            refresh(force=True)

    footer = tk.Frame(shell, bg=ui.BG)
    footer.pack(fill="x", pady=(12, 0))
    ui.ActionButton(footer, text="清空全部", command=clear_all, kind="ghost", compact=True).pack(side="left")
    ui.ActionButton(footer, text="移除所选", command=remove_selected, kind="danger", compact=True).pack(side="left", padx=(7, 0))
    ui.ActionButton(footer, text="移到底部", command=lambda: move_selected("bottom"), kind="ghost", compact=True).pack(side="right")
    ui.ActionButton(footer, text="移到顶部", command=lambda: move_selected("top"), kind="ghost", compact=True).pack(side="right", padx=(0, 7))
    ui.ActionButton(footer, text="下移", command=lambda: nudge_selected(1), kind="ghost", compact=True).pack(side="right", padx=(0, 7))
    ui.ActionButton(footer, text="上移", command=lambda: nudge_selected(-1), kind="ghost", compact=True).pack(side="right", padx=(0, 7))
    pause_button = ui.ActionButton(footer, text="暂停/继续", command=toggle_pause, kind="secondary", compact=True)
    pause_button.pack(side="right", padx=(0, 7))

    pending_tick = None
    disposed = False

    def tick() -> None:
        nonlocal pending_tick
        pending_tick = None
        if disposed or not _window_exists(dialog):
            return
        refresh()
        if not disposed and _window_exists(dialog):
            pending_tick = dialog.after(700, tick)

    def dispose(event=None) -> None:
        nonlocal pending_tick, disposed
        if disposed or (event is not None and event.widget is not dialog):
            return
        disposed = True
        callback, pending_tick = pending_tick, None
        if callback is not None:
            dialog.after_cancel(callback)
        if getattr(window, "_queue_manager_window", None) is dialog:
            window._queue_manager_window = None

    def close() -> None:
        dispose()
        dialog.destroy()

    dialog.bind("<Destroy>", dispose, add="+")
    dialog.protocol("WM_DELETE_WINDOW", close)
    refresh(force=True)
    pending_tick = dialog.after(700, tick)


def _show_settings(window, engine_module) -> None:
    existing = getattr(window, "_settings_window", None)
    if _window_exists(existing):
        existing.deiconify()
        existing.lift()
        return

    preferences = load_workspace_preferences(engine_module)
    dialog = tk.Toplevel(window)
    window._settings_window = dialog
    dialog.title("工作台设置 · Galaxy Local Engine")
    dialog.geometry("610x470")
    dialog.minsize(560, 430)
    dialog.configure(bg=ui.BG)
    dialog.transient(window)

    shell = tk.Frame(dialog, bg=ui.BG, padx=20, pady=18)
    shell.pack(fill="both", expand=True)
    ui._label(shell, "工作台设置", size=16, weight="bold", bg=ui.BG).pack(anchor="w")
    ui._label(
        shell,
        "这里只控制新任务的文件组织方式和本机历史，不改变解析、登录、画质选择或 FFmpeg 行为。",
        size=8,
        color=ui.MUTED,
        bg=ui.BG,
        wraplength=560,
        justify="left",
    ).pack(anchor="w", pady=(4, 12))

    card = tk.Frame(shell, bg=ui.PANEL, padx=16, pady=14, highlightthickness=1, highlightbackground=ui.BORDER)
    card.pack(fill="both", expand=True)

    style_var = tk.StringVar(value=STYLE_LABELS.get(str(preferences["outputNameStyle"]), STYLE_LABELS["title-id"]))
    source_var = tk.BooleanVar(value=bool(preferences["organizeBySource"]))
    history_var = tk.BooleanVar(value=bool(preferences["historyEnabled"]))
    history_limit_var = tk.StringVar(value=str(preferences["historyLimit"]))

    ui._label(card, "文件命名", size=9, weight="bold").pack(anchor="w")
    ttk.Combobox(
        card,
        textvariable=style_var,
        values=tuple(STYLE_KEYS),
        state="readonly",
        width=24,
        style="Galaxy.TCombobox",
    ).pack(anchor="w", pady=(7, 4))
    ui._label(card, "默认仍是“标题 [ID]”，因此升级不会改变现有文件名。", size=7, color=ui.SUBTLE).pack(anchor="w")

    ui._divider(card).pack(fill="x", pady=(13, 11))
    ui._label(card, "目录整理", size=9, weight="bold").pack(anchor="w")
    tk.Checkbutton(
        card,
        text="按来源解析器建立子目录（例如 YouTube、Bilibili）",
        variable=source_var,
        font=("Segoe UI", 8),
        bg=ui.PANEL,
        fg=ui.MUTED,
        activebackground=ui.PANEL,
        activeforeground=ui.TEXT,
        selectcolor=ui.BG,
        bd=0,
        highlightthickness=0,
    ).pack(anchor="w", pady=(6, 0))

    ui._divider(card).pack(fill="x", pady=(13, 11))
    ui._label(card, "下载历史", size=9, weight="bold").pack(anchor="w")
    history_row = tk.Frame(card, bg=ui.PANEL)
    history_row.pack(fill="x", pady=(6, 0))
    tk.Checkbutton(
        history_row,
        text="记录本机任务历史",
        variable=history_var,
        font=("Segoe UI", 8),
        bg=ui.PANEL,
        fg=ui.MUTED,
        activebackground=ui.PANEL,
        activeforeground=ui.TEXT,
        selectcolor=ui.BG,
        bd=0,
        highlightthickness=0,
    ).pack(side="left")
    ui._label(history_row, "最多保留", size=8, color=ui.MUTED).pack(side="left", padx=(22, 6))
    ttk.Combobox(
        history_row,
        textvariable=history_limit_var,
        values=("20", "50", "80", "150", "300"),
        state="readonly",
        width=5,
        style="Galaxy.TCombobox",
    ).pack(side="left")
    ui._label(history_row, "条", size=8, color=ui.MUTED).pack(side="left", padx=(5, 0))
    ui._label(
        card,
        "关闭历史只会停止新增记录，不会自动删除已有历史或下载文件。",
        size=7,
        color=ui.SUBTLE,
    ).pack(anchor="w", pady=(5, 0))

    preview_var = tk.StringVar()

    def update_preview(*_args) -> None:
        style_key = STYLE_KEYS.get(style_var.get(), "title-id")
        filename = {
            "title": "视频标题.mp4",
            "id-title": "abc123 - 视频标题.mp4",
            "title-id": "视频标题 [abc123].mp4",
        }[style_key]
        prefix = "downloads/YouTube/" if source_var.get() else "downloads/"
        preview_var.set(f"示例：{prefix}{filename}")

    ui._label(card, variable=preview_var, size=8, weight="bold", color=ui.CYAN).pack(anchor="w", pady=(14, 0))
    style_var.trace_add("write", update_preview)
    source_var.trace_add("write", update_preview)
    update_preview()

    def save() -> None:
        cleaned = save_workspace_preferences(
            engine_module,
            {
                "outputNameStyle": STYLE_KEYS.get(style_var.get(), "title-id"),
                "organizeBySource": bool(source_var.get()),
                "historyEnabled": bool(history_var.get()),
                "historyLimit": int(history_limit_var.get() or 80),
            },
        )
        window.set_status(
            window.status_var.get(),
            "工作台设置已保存。文件命名与目录整理从下一项新任务开始生效。",
        )
        try:
            extras._sync_history_button(window, engine_module, force=True)
        except Exception:
            pass
        style_var.set(STYLE_LABELS[str(cleaned["outputNameStyle"])])
        source_var.set(bool(cleaned["organizeBySource"]))
        history_var.set(bool(cleaned["historyEnabled"]))
        history_limit_var.set(str(cleaned["historyLimit"]))

    def reset() -> None:
        defaults = DEFAULT_WORKSPACE_PREFERENCES
        style_var.set(STYLE_LABELS[str(defaults["outputNameStyle"])])
        source_var.set(bool(defaults["organizeBySource"]))
        history_var.set(bool(defaults["historyEnabled"]))
        history_limit_var.set(str(defaults["historyLimit"]))

    footer = tk.Frame(shell, bg=ui.BG)
    footer.pack(fill="x", pady=(12, 0))
    ui.ActionButton(footer, text="恢复默认", command=reset, kind="ghost", compact=True).pack(side="left")
    ui.ActionButton(footer, text="保存设置", command=save, kind="primary", compact=True).pack(side="right")

    def close() -> None:
        window._settings_window = None
        dialog.destroy()

    dialog.protocol("WM_DELETE_WINDOW", close)


def install_desktop_manager(engine_module):
    """Layer v0.12 history retry, queue manager and settings over v0.11 UI."""
    window_cls = engine_module.EngineWindow
    if getattr(window_cls, "_galaxy_desktop_manager_installed", False):
        return window_cls

    register_desktop_presenter(
        window_cls, "history", "desktop-manager", lambda window: _show_history_manager(window, engine_module), order=120
    )
    register_desktop_presenter(
        window_cls, "queue", "desktop-manager", lambda window: _show_queue_manager(window, engine_module), order=120
    )
    register_desktop_presenter(
        window_cls, "settings", "desktop-manager", lambda window: _show_settings(window, engine_module), order=120
    )

    def job_lines_hook(window, lines: list[tuple[str, str]]) -> list[tuple[str, str]]:
        job = getattr(window, "job", None)
        if job is None:
            return lines
        preferences = load_workspace_preferences(engine_module)
        style_label = STYLE_LABELS.get(str(preferences["outputNameStyle"]), str(preferences["outputNameStyle"]))
        return [
            *lines,
            ("下载 Archive", "开启" if bool(getattr(job, "skip_previously_downloaded", False)) else "关闭"),
            ("文件命名", style_label),
            ("按来源整理", "开启" if bool(preferences["organizeBySource"]) else "关闭"),
            ("输出模板", output_template(engine_module, job)),
        ]

    register_job_lines_hook(window_cls, "desktop-manager", job_lines_hook, order=120)

    def after_build_ui(window) -> None:
        header_actions = window._copy_diag_button.master
        window._settings_button = ui.ActionButton(
            header_actions,
            text="设置",
            command=lambda: show_desktop_presenter(window, "settings"),
            kind="ghost",
            compact=True,
        )
        window._settings_button.pack(side="left", padx=(8, 0))

        queue_head = window._queue_clear_button.master
        window._queue_manager_button = ui.ActionButton(
            queue_head,
            text="管理",
            command=lambda: show_desktop_presenter(window, "queue"),
            kind="ghost",
            compact=True,
        )
        window._queue_manager_button.pack(side="right", anchor="n", padx=(0, 5))

    register_after_build_ui_hook(window_cls, "desktop-manager", after_build_ui, order=120)
    window_cls._galaxy_desktop_manager_installed = True
    return window_cls
