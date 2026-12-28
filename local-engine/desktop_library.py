from __future__ import annotations

import tkinter as tk
import tkinter.font as tkfont
import unicodedata
from time import monotonic
from tkinter import messagebox, ttk
from typing import Any

import desktop_extras as extras
import desktop_ui as ui
from desktop_hooks import register_after_build_ui_hook, register_desktop_presenter, show_desktop_presenter
from media_library import (
    list_media_items,
    media_library_summary,
    resolve_media_item_path,
    search_media_items,
    set_media_item_tags,
    sync_media_library,
)

MEDIA_LABELS = {"video": "视频", "audio": "音频", "image": "图片", "other": "其他"}
_MEDIA_TYPE_IDS = (None, "video", "audio", "image", "other")
_MEDIA_TYPE_LABELS = {None: "全部", **MEDIA_LABELS}
# Keep the existing public Chinese label mapping for compatibility. The UI
# keeps the selected canonical ID separately, never using a missing label as all.
MEDIA_FILTERS = {_MEDIA_TYPE_LABELS[key]: key for key in _MEDIA_TYPE_IDS}
_AVAILABILITY_IDS = ("all", "available", "missing")
_AVAILABILITY_LABELS = {"all": "全部文件", "available": "本地可用", "missing": "文件缺失"}


def _query_library_items(engine_module, query: str, media_type: str | None, availability: str):
    # Keep the canonical filter IDs from the actual readonly controls.
    # The library must filter before its 200/500 result window so an older
    # matching file is not silently hidden behind unrelated newer files.
    available = {"all": None, "available": True, "missing": False}[availability]
    if query:
        return search_media_items(engine_module, query, limit=500, media_type=media_type, available=available)
    return list_media_items(engine_module, limit=500, media_type=media_type, available=available)


class _LibraryFilterChoice:
    """Keep a stable filter ID; the readonly combobox projects labels by index."""

    def __init__(self, variable: tk.StringVar, selector: ttk.Combobox, ids: tuple):
        self.variable = variable
        self.selector = selector
        self.ids = ids
        self.id = ids[0]
        self._labels = self._option_labels()
        self._updating = False

    def _option_labels(self) -> tuple[str, ...]:
        return tuple(str(value) for value in self.selector.cget("values"))

    def bind(self, on_change) -> None:
        def display_changed(*_args) -> None:
            if self._updating:
                return
            labels = self._option_labels()
            valid_projection = len(labels) == len(self.ids) and len(set(labels)) == len(labels)
            if valid_projection:
                self._labels = labels
            # Tk may still report the old current() index during a variable
            # trace. Match the written display value to the actual projection.
            value = self.variable.get()
            if not valid_projection or value not in labels:
                self._updating = True
                try:
                    if not valid_projection:
                        self.selector.configure(values=self._labels)
                    self.variable.set(self._labels[self.ids.index(self.id)])
                finally:
                    self._updating = False
                return
            self.id = self.ids[labels.index(value)]
            on_change()

        self.variable.trace_add("write", display_changed)


def _window_exists(window: tk.Misc | None) -> bool:
    if window is None:
        return False
    try:
        return bool(window.winfo_exists())
    except tk.TclError:
        return False


def _format_bytes(value: object) -> str:
    try:
        size = max(0, int(value or 0))
    except (TypeError, ValueError):
        return "—"
    if size <= 0:
        return "—"
    amount = float(size)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if amount < 1024 or unit == "TB":
            return f"{amount:.1f} {unit}" if unit != "B" else f"{size} B"
        amount /= 1024
    return "—"


def _format_duration(value: object) -> str:
    try:
        seconds = max(0, int(round(float(value or 0))))
    except (TypeError, ValueError):
        return "—"
    if not seconds:
        return "—"
    hours, remainder = divmod(seconds, 3600)
    minutes, seconds = divmod(remainder, 60)
    return f"{hours:d}:{minutes:02d}:{seconds:02d}" if hours else f"{minutes:d}:{seconds:02d}"


def _format_time(value: object) -> str:
    text = str(value or "").strip()
    return text.replace("T", " ").replace("Z", " UTC")[:22] if text else "—"


def _display_title(value: str, width: int, measure) -> str:
    """Fit a one-line title without sacrificing its distinguishing suffix.

    This is only a Treeview display projection. The complete source string
    remains in the item's original metadata and its hidden raw-title cell.
    """
    text = str(value).replace("\r", " ").replace("\n", " ")
    if measure(text) <= width:
        return text
    mark = "…"
    budget = width - measure(mark)
    if budget <= 0:
        return mark if width >= measure(mark) else ""
    # Preserve combining marks and joined emoji with their preceding base
    # when distributing prefix/suffix space. Full original text is retained.
    clusters: list[str] = []
    for char in text:
        if clusters and (unicodedata.category(char).startswith("M") or char == "\u200d"
                         or clusters[-1].endswith("\u200d") or "\U0001f3fb" <= char <= "\U0001f3ff"):
            clusters[-1] += char
        else:
            clusters.append(char)

    def fit(sequence, allowance, *, suffix=False):
        low, high = 0, len(sequence)
        while low < high:
            middle = (low + high + 1) // 2
            part = sequence[-middle:] if suffix else sequence[:middle]
            if measure("".join(part)) <= allowance:
                low = middle
            else:
                high = middle - 1
        return low

    trailing = fit(clusters, budget // 2, suffix=True)
    end = "".join(clusters[-trailing:]) if trailing else ""
    remaining = clusters[:-trailing] if trailing else clusters
    leading = fit(remaining, budget - measure(end))
    result = "".join(remaining[:leading]) + mark + end
    # Kerning and complex-script measurement need not be strictly additive.
    while leading and measure(result) > width:
        leading -= 1
        result = "".join(remaining[:leading]) + mark + end
    return result


def _selected_item(tree: ttk.Treeview, items: dict[str, dict[str, Any]]) -> dict[str, Any] | None:
    selection = tree.selection()
    return items.get(selection[0]) if selection else None


def _show_media_library(window, engine_module) -> None:
    existing = getattr(window, "_media_library_window", None)
    if _window_exists(existing):
        existing.deiconify()
        existing.lift()
        return

    try:
        previous_owner_focus = window.focus_get()
    except (KeyError, tk.TclError):
        previous_owner_focus = None
    dialog = tk.Toplevel(window)
    window._media_library_window = dialog
    dialog.title("媒体库 · Galaxy Local Engine")
    dialog.geometry(f"{min(1120, dialog.winfo_screenwidth() - 30)}x{min(690, dialog.winfo_screenheight() - 80)}")
    dialog.minsize(min(880, dialog.winfo_screenwidth() - 30), min(520, dialog.winfo_screenheight() - 80))
    dialog.configure(bg=ui.BG)
    dialog.transient(window)

    from desktop_design_tokens import LAYOUT, font
    shell = tk.Frame(dialog, bg=ui.BG, padx=LAYOUT["section"], pady=LAYOUT["content"])
    shell.pack(fill="both", expand=True)
    header = tk.Frame(shell, bg=ui.BG)
    header.pack(fill="x")
    header.grid_columnconfigure(1, weight=1)
    title = ui._label(header, "媒体库", size="title", weight="bold", bg=ui.BG)
    title.grid(row=0, column=0, sticky="nw")
    summary_var = tk.StringVar(value="同步中…")
    summary_failed = False
    # The summary and any error remain readable without an unbounded label
    # expanding over the search filters or the fixed operation controls.
    summary_box = tk.Frame(header, bg=ui.BG)
    summary_box.grid(row=0, column=1, sticky="ew", padx=(LAYOUT["content"], 0))
    summary_box.grid_columnconfigure(0, weight=1)
    summary_text = tk.Text(summary_box, height=1, width=1, wrap="word", font=font("body_sm", bold=True),
                           bg=ui.BG, fg=ui.CYAN, relief="flat", bd=0, highlightthickness=1,
                           highlightbackground=ui.BG, highlightcolor=ui.FOCUS,
                           selectbackground=ui.COLOR["selection_fill"], selectforeground=ui.COLOR["selection_text"],
                           padx=LAYOUT["micro"], pady=LAYOUT["micro"], takefocus=True, state="disabled")
    summary_text.tag_configure("summary", justify="right")
    summary_scroll = ttk.Scrollbar(summary_box, orient="vertical", style="Galaxy.Vertical.TScrollbar", command=summary_text.yview)
    summary_box.grid_columnconfigure(1, minsize=summary_scroll.winfo_reqwidth())
    summary_text.grid(row=0, column=0, sticky="ew")
    summary_scroll.grid(row=0, column=1, sticky="ns")

    def show_summary_scroll(first, last):
        summary_scroll.set(first, last)
        needed = float(first) > 0 or float(last) < 1
        if needed and summary_scroll.winfo_manager() != "grid":
            summary_scroll.grid()
        elif not needed and summary_scroll.winfo_manager() == "grid":
            summary_scroll.grid_remove()

    summary_text.configure(yscrollcommand=show_summary_scroll)

    def render_summary(*_args):
        value = summary_var.get()
        summary_text.configure(state="normal", fg=ui.DANGER if summary_failed else ui.CYAN)
        summary_text.delete("1.0", "end")
        summary_text.insert("end", value, "summary")
        summary_text.configure(state="disabled")
        summary_text.yview_moveto(0)
    summary_var.trace_add("write", render_summary)
    render_summary()

    def set_summary(value: str, *, failed: bool = False) -> None:
        nonlocal summary_failed
        summary_failed = failed
        summary_var.set(value)

    def next_control(event):
        event.widget.tk_focusNext().focus_set()
        return "break"
    def previous_control(event):
        event.widget.tk_focusPrev().focus_set()
        return "break"
    summary_text.bind("<Tab>", next_control)
    summary_text.bind("<Shift-Tab>", previous_control)
    summary_text.bind("<ISO_Left_Tab>", previous_control)

    introduction = ui._label(header, "仅索引本机下载目录内的完成记录；文件缺失仍保留目录和状态。",
                             size="caption", color=ui.MUTED, bg=ui.BG, anchor="w", justify="left")
    introduction.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(LAYOUT["micro"], 0))

    def wrap_intro(event):
        width = max(1, event.width - LAYOUT["micro"])
        if int(introduction.cget("wraplength")) != width:
            introduction.configure(wraplength=width)
    header.bind("<Configure>", wrap_intro, add="+")

    filters = tk.Frame(shell, bg=ui.BG)
    filters.pack(fill="x", pady=(LAYOUT["inline"], LAYOUT["inline"]))
    filters.grid_columnconfigure(1, weight=1)
    search_var = tk.StringVar()
    type_var = tk.StringVar(value=_MEDIA_TYPE_LABELS[_MEDIA_TYPE_IDS[0]])
    availability_var = tk.StringVar(value=_AVAILABILITY_LABELS[_AVAILABILITY_IDS[0]])
    ui._label(filters, "搜索", size="body_sm", color=ui.MUTED, bg=ui.BG).grid(row=0, column=0)
    search_entry = ui._entry(filters, search_var, 1)
    search_entry.configure(bg=ui.PANEL, selectbackground=ui.COLOR["button_primary"],
                           selectforeground=ui.COLOR["button_primary_text"])
    search_entry.grid(row=0, column=1, sticky="ew", padx=(LAYOUT["inline"], LAYOUT["content"]), ipady=LAYOUT["inline"])
    ui._label(filters, "类型", size="body_sm", color=ui.MUTED, bg=ui.BG).grid(row=0, column=2)
    type_combo = ttk.Combobox(filters, textvariable=type_var, values=tuple(_MEDIA_TYPE_LABELS[key] for key in _MEDIA_TYPE_IDS),
                              width=6, state="readonly", style="Galaxy.TCombobox")
    type_combo.grid(row=0, column=3, padx=(LAYOUT["inline"], LAYOUT["inline"]))
    availability_combo = ttk.Combobox(filters, textvariable=availability_var, values=tuple(_AVAILABILITY_LABELS[key] for key in _AVAILABILITY_IDS),
                                      width=8, state="readonly", style="Galaxy.TCombobox")
    availability_combo.grid(row=0, column=4, padx=(0, LAYOUT["inline"]))
    type_choice = _LibraryFilterChoice(type_var, type_combo, _MEDIA_TYPE_IDS)
    availability_choice = _LibraryFilterChoice(availability_var, availability_combo, _AVAILABILITY_IDS)
    count_var = tk.StringVar(value="0 项")
    ui._label(filters, variable=count_var, size="body_sm", color=ui.SUBTLE, bg=ui.BG).grid(row=0, column=5)

    card = tk.Frame(shell, bg=ui.PANEL, padx=LAYOUT["inline"], pady=LAYOUT["inline"],
                    highlightthickness=1, highlightbackground=ui.BORDER_SOFT)
    card.pack(fill="both", expand=True)
    card.grid_rowconfigure(0, weight=1)
    card.grid_columnconfigure(0, weight=1)
    style = ttk.Style(dialog)
    cell_font = font("body_sm")
    heading_font = font("body_sm", bold=True)
    cell_metrics = tkfont.Font(master=dialog, font=cell_font)
    header_metrics = tkfont.Font(master=dialog, font=heading_font)
    style.configure("Galaxy.Library.Treeview", background=ui.PANEL, fieldbackground=ui.PANEL, foreground=ui.TEXT,
                    font=cell_font, rowheight=max(30, cell_metrics.metrics("linespace") + 8), borderwidth=0)
    style.configure("Galaxy.Library.Treeview.Heading", background=ui.PANEL_2, foreground=ui.MUTED,
                    relief="flat", font=heading_font)
    style.map("Galaxy.Library.Treeview", background=[("selected", ui.COLOR["selection_fill"])],
              foreground=[("selected", ui.COLOR["selection_text"])])

    # Keep the complete title as a hidden final value. Only the visible
    # title column uses a font-measured display projection.
    columns = ("time", "type", "source", "quality", "duration", "size", "state", "title", "raw_title")
    tree = ttk.Treeview(card, columns=columns, show="headings", style="Galaxy.Library.Treeview", selectmode="browse")
    # Keep the stored row schema intact. Give the actual identity and file
    # availability visual precedence over secondary technical metadata.
    tree.configure(displaycolumns=("title", "state", "type", "time", "source", "quality", "duration", "size"))
    headings = {
        "time": ("完成时间", 145), "type": ("类型", 58), "source": ("来源", 120), "quality": ("画质", 64),
        "duration": ("时长", 62), "size": ("大小", 72), "state": ("文件", 66), "title": ("标题 / 文件名", 430),
    }
    examples = {"time": "2026-12-26 12:34:56", "source": "example.com",
                "quality": "1080p", "duration": "12:34:56", "size": "999.9 MB"}
    for key, (label, width) in headings.items():
        minimum = max(52, header_metrics.measure(label) + 16)
        readable = cell_metrics.measure(examples[key])+16 if key in examples else minimum
        anchor = "w" if key in {"title","time","source"} else ("e" if key in {"size","duration"} else "center")
        tree.heading(key, text=label, anchor=anchor)
        tree.column(key, width=max(width, minimum, readable), minwidth=minimum, stretch=False, anchor=anchor)

    horizontal_style = "Galaxy.Library.Horizontal.TScrollbar"
    style.configure(horizontal_style, troughcolor=ui.PANEL, background=ui.COLOR["scroll_thumb"],
                    bordercolor=ui.PANEL, lightcolor=ui.COLOR["scroll_thumb"], darkcolor=ui.COLOR["scroll_thumb"],
                    arrowcolor=ui.MUTED)
    style.map(horizontal_style, background=[("pressed", ui.COLOR["scroll_thumb_hover"]),
                                           ("active", ui.COLOR["scroll_thumb_hover"])])
    vertical = ttk.Scrollbar(card, orient="vertical", command=tree.yview, style="Galaxy.Vertical.TScrollbar")
    horizontal = ttk.Scrollbar(card, orient="horizontal", command=tree.xview, style=horizontal_style)
    card.grid_columnconfigure(1, minsize=vertical.winfo_reqwidth())

    def update_scrollbar(bar, first, last):
        bar.set(first, last)
        required = bool(tree.get_children()) and (float(first) > 0 or float(last) < 1)
        if required and bar.winfo_manager() != "grid":
            bar.grid()
        elif not required and bar.winfo_manager() == "grid":
            bar.grid_remove()

    tree.configure(yscrollcommand=lambda first, last: update_scrollbar(vertical, first, last),
                   xscrollcommand=lambda first, last: update_scrollbar(horizontal, first, last))
    tree.grid(row=0, column=0, sticky="nsew")
    vertical.grid(row=0, column=1, sticky="ns")
    horizontal.grid(row=1, column=0, sticky="ew")
    last_tree_width = None
    last_projection_width = None
    projection_pending = None

    def projected_title(raw: str) -> str:
        width = max(1, int(tree.column("title", "width")) - 16)
        return _display_title(raw, width, cell_metrics.measure)

    def update_title_projections():
        nonlocal last_projection_width, projection_pending
        projection_pending = None
        if not tree.winfo_exists():
            return
        width = int(tree.column("title", "width"))
        if width == last_projection_width:
            return
        last_projection_width = width
        for iid in tree.get_children():
            raw = tree.set(iid, "raw_title")
            projected = projected_title(raw)
            if tree.set(iid, "title") != projected:
                tree.set(iid, "title", projected)

    def schedule_title_projections(_event=None):
        nonlocal projection_pending
        if projection_pending is None:
            projection_pending = dialog.after_idle(update_title_projections)

    def fit_tree(event):
        nonlocal last_tree_width
        if event.width == last_tree_width:
            return
        last_tree_width = event.width
        available = max(0, event.width - 4)
        other_width = sum(int(tree.column(key, "width")) for key in tree.cget("displaycolumns") if key != "title")
        minimum = int(tree.column("title", "minwidth"))
        state_type_width = sum(int(tree.column(key, "width")) for key in ("state", "type"))
        ratio = max(1.0, float(dialog.tk.call("tk", "scaling"))/(96.0/72.0))
        # At compact/high DPI, use horizontal scrolling for the remaining
        # columns rather than shrinking the main title to its header width.
        identity_budget = max(minimum, available-state_type_width-4)
        remaining = available-other_width
        # Keep every field in view when it really fits a practical title
        # width; otherwise show the complete identity/status trio rather
        # than a sliver of the following metadata column.
        preferred = remaining if remaining >= round(250*ratio) else identity_budget
        tree.column("title", width=max(minimum, preferred))
        schedule_title_projections()
    tree.bind("<Configure>", fit_tree, add="+")
    # Tk heading separator dragging changes column width (not the Treeview
    # widget width). Recalculate the projection after the native drag.
    tree.bind("<ButtonRelease-1>", schedule_title_projections, add="+")

    empty_label = ui._label(card, "", size="body_sm", color=ui.MUTED, bg=ui.PANEL,
                            anchor="center", justify="center", wraplength=620)
    def fit_empty(_event=None):
        if not empty_label.cget("text"):
            return
        width = max(30, tree.winfo_width()-24)
        # Stay in the actual table body, not over its headings or toolbar.
        rows_top = int(header_metrics.metrics("linespace"))+12
        y = tree.winfo_y()+rows_top+max(0, (tree.winfo_height()-rows_top)//2)
        empty_label.configure(wraplength=max(20, width-4))
        empty_label.place(x=tree.winfo_x()+tree.winfo_width()//2, y=y, anchor="center", width=width)
    tree.bind("<Configure>", fit_empty, add="+")

    def set_empty_state(message="", *, failed=False):
        empty_label.configure(text=message, fg=ui.DANGER if failed else ui.MUTED)
        if message:
            fit_empty()
        else:
            empty_label.place_forget()

    # Fixed controls are allocated before the expanding table. Keep the tag
    # action next to its editor; all four file/library operations stay visible.
    details = tk.Frame(shell, bg=ui.BG)
    details.pack(before=card, side="bottom", fill="x", pady=(LAYOUT["inline"], 0))
    details.grid_columnconfigure(1, weight=1)
    tags_var = tk.StringVar()
    ui._label(details, "标签", size="body_sm", color=ui.MUTED, bg=ui.BG).grid(row=0, column=0)
    tags_entry = ui._entry(details, tags_var, 1)
    tags_entry.configure(bg=ui.PANEL, selectbackground=ui.COLOR["button_primary"],
                         selectforeground=ui.COLOR["button_primary_text"], disabledbackground=ui.PANEL_2,
                         disabledforeground=ui.SUBTLE)
    tags_entry.grid(row=0, column=1, sticky="ew", padx=(LAYOUT["inline"], LAYOUT["inline"]), ipady=LAYOUT["micro"])
    ui._label(details, "逗号分隔 · 最多 20 个", size="caption", color=ui.SUBTLE, bg=ui.BG).grid(
        row=0, column=2, padx=(0, LAYOUT["inline"]))

    compact_layout = False
    library_has_rows = False
    empty_reason = "empty"

    def fit_vertical(event):
        nonlocal compact_layout
        if event.widget is not dialog:
            return
        compact = event.height < 620 and float(dialog.tk.call("tk", "scaling")) > 1.8
        if compact != compact_layout:
            compact_layout = compact
            title.configure(font=font("title_sm" if compact else "title", bold=True))
            apply_adaptive_layout()

    item_by_iid: dict[str, dict[str, Any]] = {}
    open_button: ui.ActionButton | None = None
    reveal_button: ui.ActionButton | None = None
    save_tags_button: ui.ActionButton | None = None
    copy_button: ui.ActionButton | None = None
    title_button: ui.ActionButton | None = None

    def selected() -> dict[str, Any] | None:
        return _selected_item(tree, item_by_iid)

    def selection_changed(_event=None) -> None:
        item = selected()
        usable = bool(item and item.get("available"))
        tags_var.set(", ".join(item.get("tags") or []) if item else "")
        enabled_actions = ((open_button, usable), (reveal_button, usable),
                           (save_tags_button, bool(item)), (copy_button, bool(item and item.get("sourceUrl"))),
                           (title_button, bool(item)))
        try:
            focused = dialog.focus_get()
        except (KeyError, tk.TclError):
            # ttk combobox popdowns are Tcl-owned windows and are not always
            # registered as Python widgets while the variable trace runs.
            focused = None
        for action, enabled in enabled_actions:
            if action is None:
                continue
            action.state(["!disabled"] if enabled else ["disabled"])
            action.configure(takefocus=enabled, highlightcolor=ui.FOCUS if enabled else ui.COLOR["button_disabled"])
            if not enabled:
                action.configure(highlightbackground=ui.COLOR["button_disabled"])
                if focused is action:
                    tree.focus_set()
        tags_entry.configure(state="normal" if item else "disabled", takefocus=bool(item))

    def refresh(*_args, sync: bool = False) -> None:
        nonlocal library_has_rows, empty_reason
        current = selected()
        selected_id = str(current.get("id") or "") if current else ""
        if sync:
            try:
                sync_media_library(engine_module)
            except Exception as exc:  # noqa: BLE001
                messagebox.showwarning(engine_module.APP_NAME, f"媒体库同步失败：\n{exc}", parent=dialog)
        query = search_var.get().strip()
        media_type = type_choice.id
        availability = availability_choice.id
        try:
            items = _query_library_items(engine_module, query, media_type, availability)
            summary = media_library_summary(engine_module)
        except Exception as exc:  # noqa: BLE001
            items = []
            summary = None
            # Keep the concise localized status readable. An explicit sync
            # still reports the original technical error in its warning.
            set_summary("媒体库不可用 · 无法读取本地记录", failed=True)
        for iid in tree.get_children():
            tree.delete(iid)
        item_by_iid.clear()
        for index, item in enumerate(items):
            iid = str(index)
            item_by_iid[iid] = item
            raw_title = str(item.get("title") or item.get("fileName") or "—")
            tree.insert("", "end", iid=iid, values=(
                _format_time(item.get("finishedAt")),
                MEDIA_LABELS.get(str(item.get("mediaType")), str(item.get("mediaType") or "—")),
                item.get("sourceHost") or "—",
                item.get("videoQuality") or item.get("audioQuality") or "—",
                _format_duration(item.get("durationSeconds")),
                _format_bytes(item.get("sizeBytes")),
                "可用" if item.get("available") else "缺失",
                projected_title(raw_title),
                raw_title,
            ))
        count_var.set(f"{len(items)} 项")
        if summary is not None:
            set_summary(f"共 {summary.total} · 可用 {summary.available} · 缺失 {summary.missing} · 视频 {summary.video} · 音频 {summary.audio}")
        library_has_rows = bool(items)
        empty_reason = "error" if summary is None else (
            "rows" if items else ("filter" if query or media_type or availability != "all" else "empty")
        )
        if summary is None:
            set_empty_state("媒体库暂时不可用。请重新同步。", failed=True)
        elif not items:
            if query or media_type or availability != "all":
                set_empty_state("没有符合当前筛选的媒体。请调整关键词或筛选条件。")
            else:
                set_empty_state("暂无媒体。下载完成后可在这里查看，也可重新同步。")
        else:
            set_empty_state()
        if selected_id:
            for iid, item in item_by_iid.items():
                if str(item.get("id") or "") == selected_id:
                    tree.selection_set(iid)
                    break
        if not tree.selection() and tree.get_children():
            tree.selection_set(tree.get_children()[0])
        if not items:
            tree.xview_moveto(0)
        update_scrollbar(horizontal, *tree.xview())
        update_scrollbar(vertical, *tree.yview())
        selected_rows = tree.selection()
        tree.focus(selected_rows[0] if selected_rows else "")
        if selected_rows:
            tree.see(selected_rows[0])
        selection_changed()
        apply_adaptive_layout()

    # Observe only this media library's explicit Open File requests.
    # An OS launcher receipt is not a player or a playback result. A quick
    # nonzero exit is a genuine handoff failure; zero or an ongoing process
    # must never be presented as evidence that media played successfully.
    handoff_after = None
    handoff_generation = 0
    handoff_prompt_active = False

    def cancel_handoff_observation() -> None:
        nonlocal handoff_after, handoff_generation
        handoff_generation += 1
        pending, handoff_after = handoff_after, None
        if pending is not None:
            try:
                dialog.after_cancel(pending)
            except tk.TclError:
                pass

    def show_handoff_failure(exit_code: int | None = None) -> None:
        nonlocal handoff_prompt_active
        if handoff_prompt_active or not _window_exists(dialog) or not dialog.winfo_viewable():
            return
        suffix = f"（退出码 {exit_code}）" if exit_code is not None else ""
        handoff_prompt_active = True
        try:
            # Do not expose the OS launcher's stderr, command, or local path.
            # Keep the existing explicit Locate File alternative available.
            messagebox.showerror(
                engine_module.APP_NAME,
                f"无法打开文件{suffix}。\n系统交接未完成，请检查默认应用，\n或点击“定位文件”手动打开。",
                parent=dialog,
            )
        finally:
            handoff_prompt_active = False

    def observe_handoff(launcher) -> None:
        nonlocal handoff_after
        poll = getattr(launcher, "poll", None)
        if not callable(poll):
            # For example, Windows os.startfile has no process receipt.
            return
        generation = handoff_generation
        deadline = monotonic() + 2.5

        def check_launch():
            nonlocal handoff_after
            handoff_after = None
            if generation != handoff_generation or not _window_exists(dialog) or monotonic() >= deadline:
                return
            try:
                result = poll()
            except Exception:
                # No trustworthy exit receipt is available. Do not invent an
                # error or attempt another external launch.
                return
            if result is None:
                handoff_after = dialog.after(80, check_launch)
            elif isinstance(result, int) and result != 0:
                show_handoff_failure(result)

        handoff_after = dialog.after(80, check_launch)

    def on_library_destroy(event):
        if event.widget is dialog:
            cancel_handoff_observation()

    dialog.bind("<Destroy>", on_library_destroy, add="+")

    def open_item(item) -> None:
        # A newer explicit click replaces the previous observation. It
        # never launches automatically, and a burst cannot stack old prompts.
        cancel_handoff_observation()
        path = resolve_media_item_path(engine_module, item.get("id")) if item else None
        if path is None:
            messagebox.showinfo(engine_module.APP_NAME, "这个媒体文件已不可用。点击“重新同步”可刷新状态。", parent=dialog)
            return
        try:
            launcher = extras._open_path(path)
        except Exception:  # noqa: BLE001
            show_handoff_failure()
        else:
            observe_handoff(launcher)

    def open_selected() -> None:
        open_item(selected())

    def activate_row(iid):
        item = item_by_iid.get(iid)
        if item is None:
            return
        tree.selection_set(iid)
        tree.focus(iid)
        open_item(item)

    def row_double_click(event):
        # Headings, column separators and blank table space are not file
        # activation. Capture the actual clicked row, rather than a stale
        # selection from the previous click/filter.
        if tree.identify_region(event.x,event.y) != "cell":
            return None
        iid = tree.identify_row(event.y)
        if iid in item_by_iid:
            activate_row(iid)
            return "break"
        return None

    def row_enter(_event):
        iid = tree.focus()
        if iid and iid in item_by_iid:
            activate_row(iid)
        return "break"

    def reveal_selected() -> None:
        item = selected()
        path = resolve_media_item_path(engine_module, item.get("id")) if item else None
        if path is None:
            messagebox.showinfo(engine_module.APP_NAME, "这个媒体文件已不可用。", parent=dialog)
            return
        try:
            extras._open_path(path, select_file=True)
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror(engine_module.APP_NAME, f"无法定位文件：\n{exc}", parent=dialog)

    def copy_source() -> None:
        item = selected()
        value = str(item.get("sourceUrl") or "") if item else ""
        if value:
            dialog.clipboard_clear()
            dialog.clipboard_append(value)
            dialog.update_idletasks()

    def show_title_details() -> None:
        item = selected()
        if item is None:
            return
        item_id = item.get("id")
        current = getattr(dialog, "_galaxy_title_details", None)
        if _window_exists(current):
            if getattr(current, "_galaxy_item_id", None) == item_id:
                current.deiconify()
                current.lift()
                text = getattr(current, "_galaxy_title_text", None)
                if _window_exists(text):
                    # Reopening is an explicit activation of this modeless
                    # child. Keep Escape and keyboard reading in the child.
                    text.focus_set()
                return
            current.destroy()
        detail = tk.Toplevel(dialog)
        dialog._galaxy_title_details = detail
        detail._galaxy_item_id = item_id
        detail.title("完整标题 · Galaxy Local Engine")
        detail.transient(dialog)
        detail.configure(bg=ui.BG)
        width = min(700, max(1, detail.winfo_screenwidth()-32))
        height = min(410, max(1, detail.winfo_screenheight()-48))
        detail.geometry(f"{width}x{height}+{max(0,(detail.winfo_screenwidth()-width)//2)}+{max(0,(detail.winfo_screenheight()-height)//2)}")
        detail.minsize(min(420,width),min(260,height))
        content = tk.Frame(detail, bg=ui.BG, padx=LAYOUT["section"], pady=LAYOUT["content"])
        content.pack(fill="both", expand=True)
        ui._label(content, "完整标题", size="title_sm", weight="bold", bg=ui.BG).pack(anchor="w", pady=(0, LAYOUT["inline"]))
        actions = tk.Frame(content, bg=ui.BG)
        actions.pack(side="bottom", fill="x", pady=(LAYOUT["inline"], 0))
        holder = tk.Frame(content, bg=ui.PANEL, highlightthickness=1, highlightbackground=ui.BORDER_SOFT)
        holder.pack(fill="both", expand=True)
        text = tk.Text(holder, height=1, width=1, wrap="word", font=font("body"),
                       bg=ui.PANEL, fg=ui.TEXT, relief="flat", bd=0, highlightthickness=1,
                       highlightbackground=ui.PANEL, highlightcolor=ui.FOCUS, selectbackground=ui.COLOR["selection_fill"],
                       selectforeground=ui.COLOR["selection_text"], padx=LAYOUT["inline"], pady=LAYOUT["inline"], takefocus=True)
        scrollbar = ttk.Scrollbar(holder, orient="vertical", style="Galaxy.Vertical.TScrollbar", command=text.yview)
        scrollbar.pack(side="right", fill="y")
        text.configure(yscrollcommand=scrollbar.set)
        text.pack(side="left", fill="both", expand=True)
        title_value = str(item.get("title") or item.get("fileName") or "—")
        filename = str(item.get("fileName") or "—")
        text.insert("1.0", f"{title_value}\n\n文件名：{filename}\n文件状态：{'可用' if item.get('available') else '缺失'}")
        text.configure(state="disabled")
        detail._galaxy_title_text = text
        text.bind("<Tab>", next_control)
        text.bind("<Shift-Tab>", previous_control)
        text.bind("<ISO_Left_Tab>", previous_control)

        def copy_title():
            detail.clipboard_clear()
            detail.clipboard_append(title_value)
            detail.update_idletasks()

        def close_title(_event=None):
            focused = detail.focus_displayof()
            owned_focus = focused is not None and focused.winfo_toplevel() is detail
            if getattr(dialog, "_galaxy_title_details", None) is detail:
                dialog._galaxy_title_details = None
            detail.destroy()
            if _window_exists(dialog) and tree.winfo_viewable():
                # Retain the user's original library view/selected record.
                target = title_button if title_button is not None and str(title_button.cget("state")) != "disabled" else tree
                # Closing a focused child returns keyboard control to its
                # owner. A background WM close must not steal another
                # application's keyboard focus.
                if owned_focus:
                    target.focus_force()
                else:
                    target.focus_set()
            return "break"
        ui.ActionButton(actions, text="复制标题", command=copy_title, kind="primary").pack(side="left")
        ui.ActionButton(actions, text="关闭", command=close_title, kind="ghost").pack(side="right")
        detail.protocol("WM_DELETE_WINDOW", close_title)
        detail.bind("<Escape>", close_title)
        text.focus_set()

    def save_tags() -> None:
        item = selected()
        if not item:
            return
        tags = [part.strip() for part in tags_var.get().replace("，", ",").split(",")]
        cleaned = set_media_item_tags(engine_module, item.get("id"), tags)
        tags_var.set(", ".join(cleaned))
        refresh()

    save_tags_button = ui.ActionButton(details, text="保存标签", command=save_tags, kind="secondary", compact=True)
    save_tags_button.grid(row=0, column=3)

    footer = tk.Frame(shell, bg=ui.BG)
    footer.pack(before=details, side="bottom", fill="x", pady=(LAYOUT["inline"], 0))
    sync_button = ui.ActionButton(footer, text="重新同步", command=lambda: refresh(sync=True), kind="ghost", compact=True)
    title_button = ui.ActionButton(footer, text="标题详情", command=show_title_details, kind="ghost", compact=True)
    copy_button = ui.ActionButton(footer, text="复制来源", command=copy_source, kind="ghost", compact=True)
    reveal_button = ui.ActionButton(footer, text="定位文件", command=reveal_selected, kind="ghost", compact=True)
    open_button = ui.ActionButton(footer, text="打开文件", command=open_selected, kind="primary", compact=True)
    actions = (sync_button, title_button, copy_button, reveal_button, open_button)
    action_signature = None

    def fit_footer(event=None):
        nonlocal action_signature
        width = event.width if event is not None else footer.winfo_width()
        if width < 10:
            return
        visible_actions = actions[:1] if compact_layout and not library_has_rows else actions
        sizes = tuple((button.winfo_reqwidth(), button.winfo_reqheight()) for button in visible_actions)
        signature = (width, tuple(str(button) for button in visible_actions), sizes)
        if signature == action_signature:
            return
        action_signature = signature
        for action in actions:
            if action not in visible_actions:
                action.place_forget()
        gap = LAYOUT["micro"]
        height = max(value[1] for value in sizes)
        if len(visible_actions) == 1:
            required = sizes[0][0]
            sync_button.place(x=max(0, width-required), y=0, width=required, height=height)
            footer.configure(height=height)
            return
        right_width = sum(value[0] for value in sizes[1:]) + (len(sizes)-2) * gap
        if sizes[0][0] + gap + right_width <= width:
            sync_button.place(x=0, y=0, width=sizes[0][0], height=height)
            x = width - right_width
            for action, (required, _) in zip(actions[1:], sizes[1:]):
                action.place(x=x, y=0, width=required, height=height)
                x += required + gap
            footer.configure(height=height)
        else:
            x = y = 0
            for action, (required, _) in zip(actions, sizes):
                if x and x + required > width:
                    x, y = 0, y + height + gap
                action.place(x=x, y=y, width=required, height=height)
                x += required + gap
            footer.configure(height=y+height)

    def apply_adaptive_layout():
        # On a small, high-DPI populated window give the list its space back.
        # The full indexing explanation remains visible in ordinary and empty
        # views; no functional control or font size is reduced.
        if compact_layout and library_has_rows:
            introduction.grid_remove()
        else:
            introduction.grid()
        if compact_layout and not library_has_rows:
            try:
                focused = dialog.focus_get()
            except (KeyError, tk.TclError):
                focused = None
            if focused is not None and (focused is details or str(focused).startswith(str(details) + ".")):
                search_entry.focus_set()
            details.pack_forget()
        elif details.winfo_manager() != "pack":
            details.pack(before=card, side="bottom", fill="x", pady=(LAYOUT["inline"], 0))
        # No record can yet be opened: make the real recovery command
        # primary, but don't pretend re-sync can clear an active filter.
        sync_button.set_kind("primary" if empty_reason in {"empty", "error"} else "ghost")
        fit_footer()

    def disabled_outline(event):
        if str(event.widget.cget("state")) == "disabled":
            event.widget.configure(highlightbackground=ui.COLOR["button_disabled"])
    for action in (*actions, save_tags_button):
        action.bind("<FocusOut>", disabled_outline, add="+")
    footer.bind("<Configure>", fit_footer, add="+")
    dialog.bind("<Configure>", fit_vertical, add="+")
    fit_footer()

    tree.bind("<<TreeviewSelect>>", selection_changed)
    tree.bind("<Double-1>", row_double_click)
    tree.bind("<Return>", row_enter)
    search_var.trace_add("write", lambda *_args: refresh())
    type_choice.bind(refresh)
    availability_choice.bind(refresh)

    def close() -> None:
        cancel_handoff_observation()
        try:
            focused = dialog.focus_displayof()
            owned_focus = focused is not None and focused.winfo_toplevel() is dialog
        except (KeyError, tk.TclError):
            owned_focus = False
        if projection_pending is not None:
            dialog.after_cancel(projection_pending)
        window._media_library_window = None
        dialog.destroy()
        if owned_focus:
            opener = getattr(window, "_media_library_button", None)
            target = opener if _window_exists(opener) and opener.winfo_viewable() else previous_owner_focus
            if _window_exists(target) and target.winfo_viewable():
                target.focus_set()

    dialog.protocol("WM_DELETE_WINDOW", close)
    refresh(sync=True)
    search_entry.focus_set()


def install_desktop_library(engine_module):
    window_cls = engine_module.EngineWindow
    if getattr(window_cls, "_galaxy_desktop_library_installed", False):
        return window_cls
    register_desktop_presenter(window_cls, "library", "desktop-library", lambda window: _show_media_library(window, engine_module), order=145)

    def after_build_ui(window) -> None:
        queue_head = window._queue_clear_button.master
        window._media_library_button = ui.ActionButton(
            queue_head,
            text="媒体库",
            command=lambda: show_desktop_presenter(window, "library"),
            kind="ghost",
            compact=True,
        )
        window._media_library_button.pack(side="right", anchor="n", padx=(0, 5))

    register_after_build_ui_hook(window_cls, "desktop-library", after_build_ui, order=145)
    window_cls._galaxy_desktop_library_installed = True
    engine_module._galaxy_desktop_library_installed = True
    return window_cls


def run_desktop_library_self_test() -> None:
    assert _format_bytes(1024) == "1.0 KB"
    assert _format_duration(125) == "2:05"
    assert MEDIA_FILTERS["视频"] == "video"
