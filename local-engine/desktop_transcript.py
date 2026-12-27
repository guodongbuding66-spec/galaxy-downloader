from __future__ import annotations

import math
import re
import threading
import tkinter as tk
import tkinter.font as tkfont
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from typing import Any

import desktop_extras as extras
import desktop_ui as ui
from desktop_design_tokens import COLOR
from ai_workspace import transcript_path
from desktop_hooks import register_after_build_ui_hook, register_desktop_presenter, show_desktop_presenter
from media_library import list_media_items, sync_media_library
from transcript_export import EXPORT_FORMATS, export_transcript_to_path
from transcript_workspace import TranscriptWorkspaceError, index_transcript, search_transcript

FORMAT_LABELS = {
    "txt": "TXT",
    "md": "Markdown",
    "srt": "SRT",
    "vtt": "VTT",
    "json": "JSON",
    "csv": "CSV",
}
FORMAT_BY_LABEL = {label: name for name, label in FORMAT_LABELS.items()}
MEDIA_LABELS = {"video": "视频", "audio": "音频"}
_SAFE_FILE_CHARS_RE = re.compile(r'[\\/:*?"<>|\x00-\x1f]+')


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
    amount = float(size)
    for unit in ("B", "KB", "MB", "GB"):
        if amount < 1024 or unit == "GB":
            return f"{amount:.1f} {unit}" if unit != "B" else f"{size} B"
        amount /= 1024
    return "—"


def _display_title(item: dict[str, Any]) -> str:
    return str(item.get("title") or item.get("fileName") or item.get("id") or "未命名媒体").strip()


def _suggest_export_name(item: dict[str, Any], format_name: object) -> str:
    selected = str(format_name or "txt").strip().lower()
    if selected not in EXPORT_FORMATS:
        selected = "txt"
    raw = _display_title(item)
    file_name = str(item.get("fileName") or "").strip()
    if file_name:
        raw = Path(file_name).stem or raw
    clean = _SAFE_FILE_CHARS_RE.sub("-", raw).strip(" .-")[:80] or "transcript"
    return f"{clean}.{selected}"


def _has_transcript(engine_module, media_id: object) -> bool:
    clean = str(media_id or "").strip().lower()
    if not clean:
        return False
    try:
        source = transcript_path(engine_module, clean)
        return source.is_file() and not source.is_symlink() and source.stat().st_size > 0
    except (OSError, RuntimeError, ValueError):
        return False



def _format_timestamp(value: object) -> str:
    try:
        seconds = max(0.0, float(value or 0.0))
    except (TypeError, ValueError):
        seconds = 0.0
    total_ms = int(round(seconds * 1000.0))
    hours, remainder = divmod(total_ms, 3_600_000)
    minutes, remainder = divmod(remainder, 60_000)
    whole_seconds, milliseconds = divmod(remainder, 1000)
    if hours:
        return f"{hours:02}:{minutes:02}:{whole_seconds:02}.{milliseconds:03}"
    return f"{minutes:02}:{whole_seconds:02}.{milliseconds:03}"


def _parse_filter_seconds(value: object) -> float | None:
    text = str(value or "").strip()
    if not text:
        return None
    parts = text.split(":")
    try:
        if len(parts) == 1:
            seconds = float(parts[0])
        elif len(parts) == 2:
            minutes = int(parts[0])
            tail = float(parts[1])
            if minutes < 0 or not 0 <= tail < 60:
                raise ValueError
            seconds = minutes * 60 + tail
        elif len(parts) == 3:
            hours = int(parts[0])
            minutes = int(parts[1])
            tail = float(parts[2])
            if hours < 0 or not 0 <= minutes < 60 or not 0 <= tail < 60:
                raise ValueError
            seconds = hours * 3600 + minutes * 60 + tail
        else:
            raise ValueError
    except (TypeError, ValueError) as exc:
        raise ValueError("时间请输入秒数、MM:SS 或 HH:MM:SS") from exc
    if not math.isfinite(seconds):
        raise ValueError("时间必须是有限数字")
    if seconds < 0:
        raise ValueError("时间不能为负数")
    return seconds


def _highlight_chunks(text: object, ranges: object) -> list[tuple[str, bool]]:
    value = str(text or "")
    clean_ranges: list[tuple[int, int]] = []
    for raw in ranges if isinstance(ranges, list) else []:
        if not isinstance(raw, dict):
            continue
        try:
            start = max(0, int(raw.get("start", 0)))
            end = min(len(value), int(raw.get("end", 0)))
        except (TypeError, ValueError):
            continue
        if end <= start:
            continue
        if clean_ranges and start < clean_ranges[-1][1]:
            start = clean_ranges[-1][1]
        if end > start:
            clean_ranges.append((start, end))

    chunks: list[tuple[str, bool]] = []
    cursor = 0
    for start, end in clean_ranges:
        if start > cursor:
            chunks.append((value[cursor:start], False))
        chunks.append((value[start:end], True))
        cursor = end
    if cursor < len(value):
        chunks.append((value[cursor:], False))
    if not chunks and value:
        chunks.append((value, False))
    return chunks

def _show_transcript_workspace(window, engine_module) -> None:
    existing = getattr(window, "_transcript_workspace_window", None)
    if _window_exists(existing):
        existing.deiconify()
        existing.lift()
        return

    dialog = tk.Toplevel(window)
    window._transcript_workspace_window = dialog
    dialog.title("字幕工作台 · Galaxy Local Engine")
    width = min(1040, max(1, dialog.winfo_screenwidth() - 32))
    height = min(790, max(1, dialog.winfo_screenheight() - 48))
    dialog.geometry(f"{width}x{height}+{(dialog.winfo_screenwidth() - width) // 2}"
                    f"+{(dialog.winfo_screenheight() - height) // 2}")
    dialog.minsize(min(900, width), min(650, height))
    dialog.configure(bg=ui.BG)
    dialog.transient(window)

    # The original expanding media tree consumed the whole window before
    # search/export controls were packed. Keep their natural size in an
    # independently scrollable work area, with the final actions fixed.
    from desktop_native_v17 import _scroll_surface
    # Reuse the shared R31 scrollbar style when registered. Older shells
    # have no such named style, so use the same palette as a narrow fallback
    # rather than overriding an existing desktop theme or switching themes.
    style = ttk.Style(dialog)
    scroll_style = "Galaxy.Vertical.TScrollbar"
    if not style.configure(scroll_style):
        thumb = COLOR.get("scroll_thumb", "#64758A")
        hover = COLOR.get("scroll_thumb_hover", "#8699AF")
        style.configure(scroll_style, troughcolor=ui.PANEL, background=thumb,
                        bordercolor=ui.PANEL, arrowcolor=ui.MUTED, lightcolor=thumb,
                        darkcolor=thumb, arrowsize=12, width=14)
        style.map(scroll_style, background=[("pressed", hover), ("active", hover)],
                  lightcolor=[("active", hover)], darkcolor=[("active", hover)])
    surface, shell = _scroll_surface(dialog, bg=ui.BG, padding=18)
    for child in surface.winfo_children():
        if isinstance(child, ttk.Scrollbar):
            child.configure(style="Galaxy.Vertical.TScrollbar")
    shell.configure(padx=20, pady=18)
    ui._label(shell, "字幕工作台", size="title", weight="bold", bg=ui.BG).pack(anchor="w")
    ui._label(
        shell,
        "选择已经生成字幕的本地媒体，按全文、说话人和时间范围搜索当前字幕，并可导出 TXT、Markdown、SRT、VTT、JSON 或 CSV。",
        size="body_sm",
        color=ui.MUTED,
        bg=ui.BG,
        wraplength=820,
        justify="left",
    ).pack(anchor="w", pady=(4, 12))

    status_var = tk.StringVar(value="正在读取媒体库…")
    ui._label(shell, variable=status_var, size="body_sm", color=ui.MUTED, bg=ui.BG).pack(anchor="w", pady=(0, 10))

    card = tk.Frame(shell, bg=ui.PANEL, padx=12, pady=12, highlightthickness=1, highlightbackground=ui.BORDER)
    card.pack(fill="both", expand=True)
    table_font = (ui.FONT_FAMILY, ui.TYPE["body_sm"])
    table_metrics = tkfont.Font(root=dialog, font=table_font)
    heading_metrics = tkfont.Font(root=dialog, font=(*table_font, "bold"))
    style.configure(
        "Galaxy.Transcript.Treeview",
        background=ui.PANEL,
        fieldbackground=ui.PANEL,
        foreground=ui.TEXT,
        font=table_font,
        rowheight=max(30, table_metrics.metrics("linespace") + 8),
        borderwidth=0,
    )
    style.configure(
        "Galaxy.Transcript.Treeview.Heading",
        background=ui.PANEL_2,
        foreground=ui.MUTED,
        relief="flat",
        font=(ui.FONT_FAMILY, ui.TYPE["body_sm"], "bold"),
    )
    style.map(
        "Galaxy.Transcript.Treeview",
        background=[("selected", ui.COLOR["selection_fill"])],
        foreground=[("selected", ui.COLOR["selection_text"])],
    )

    columns = ("type", "transcript", "title")
    tree = ttk.Treeview(
        card,
        columns=columns,
        show="headings",
        style="Galaxy.Transcript.Treeview",
        selectmode="browse",
        height=5,
    )
    tree.heading("type", text="类型")
    tree.heading("transcript", text="字幕状态")
    tree.heading("title", text="标题 / 文件名")
    type_width = max(72, heading_metrics.measure("类型") + 16)
    status_width = max(110, heading_metrics.measure("字幕状态") + 16)
    tree.column("type", width=type_width, minwidth=type_width, stretch=False)
    tree.column("transcript", width=status_width, minwidth=status_width, stretch=False)
    tree.column("title", width=650, minwidth=260, stretch=True)
    scrollbar = ttk.Scrollbar(card, orient="vertical", command=tree.yview, style="Galaxy.Vertical.TScrollbar")
    tree.configure(yscrollcommand=scrollbar.set)
    scrollbar.pack(side="right", fill="y")
    tree.pack(side="left", fill="both", expand=True)

    search_card = tk.Frame(
        shell,
        bg=ui.PANEL,
        padx=12,
        pady=12,
        highlightthickness=1,
        highlightbackground=ui.BORDER,
    )
    search_card.pack(fill="x", pady=(10, 0))
    ui._label(search_card, "字幕搜索", size="title_sm", weight="bold").pack(anchor="w")
    ui._label(
        search_card,
        "搜索范围始终是当前选中的媒体；搜索前会刷新当前字幕的本地索引。",
        size="body_sm",
        color=ui.MUTED,
    ).pack(anchor="w", pady=(2, 8))

    search_query_var = tk.StringVar()
    speaker_var = tk.StringVar()
    start_var = tk.StringVar()
    end_var = tk.StringVar()
    search_status_var = tk.StringVar(value="选择带字幕的媒体后即可搜索。")

    query_row = tk.Frame(search_card, bg=ui.PANEL)
    query_row.pack(fill="x")
    ui._label(query_row, "全文", size="body_sm", color=ui.MUTED).grid(row=0, column=0, sticky="w")
    query_entry = ui._entry(query_row, search_query_var, 48)
    query_entry.grid(row=0, column=1, sticky="ew", padx=(8, 8))
    query_row.grid_columnconfigure(1, weight=1)

    filter_row = tk.Frame(search_card, bg=ui.PANEL)
    filter_row.pack(fill="x", pady=(8, 0))
    filter_groups: list[tk.Frame] = []
    def filter_field(label: str, variable: tk.StringVar, width: int) -> tk.Entry:
        group = tk.Frame(filter_row, bg=ui.PANEL)
        ui._label(group, label, size="body_sm", color=ui.MUTED).pack(side="left")
        entry = ui._entry(group, variable, width)
        entry.pack(side="left", fill="x", expand=True, padx=(6, 0))
        filter_groups.append(group)
        return entry
    speaker_entry = filter_field("说话人", speaker_var, 14)
    start_entry = filter_field("开始", start_var, 10)
    end_entry = filter_field("结束", end_var, 10)
    filter_columns = 0
    def reflow_filters(event=None) -> None:
        nonlocal filter_columns
        available = event.width if event is not None else 100000
        req = [group.winfo_reqwidth() + 8 for group in filter_groups]
        columns = 3 if available >= sum(req) else 2 if available >= max(req[0], req[2]) + req[1] else 1
        if columns == filter_columns:
            return
        filter_columns = columns
        for column in range(3):
            filter_row.grid_columnconfigure(column, weight=1 if column < columns else 0)
        for index, group in enumerate(filter_groups):
            row, column = divmod(index, columns)
            group.grid(row=row, column=column, sticky="ew", padx=(0, 8 if column < columns - 1 else 0),
                       pady=(6 if row else 0, 0))
    reflow_filters()
    filter_row.bind("<Configure>", reflow_filters, add="+")
    ui._label(
        search_card,
        "支持秒数 / MM:SS / HH:MM:SS",
        size="caption",
        color=ui.SUBTLE,
    ).pack(anchor="w", pady=(4, 0))

    result_frame = tk.Frame(search_card, bg=ui.PANEL)
    result_frame.pack(fill="x", pady=(8, 0))
    search_result = tk.Text(
        result_frame,
        height=3,
        wrap="word",
        bg=ui.PANEL_2,
        fg=ui.TEXT,
        insertbackground=ui.TEXT,
        relief="flat",
        borderwidth=0,
        highlightthickness=ui.FOCUS_RING_WIDTH,
        highlightbackground=ui.BORDER,
        highlightcolor=ui.FOCUS,
        padx=10,
        pady=8,
        font=(ui.FONT_FAMILY, ui.TYPE["body_sm"]),
        takefocus=True,
        state="disabled",
    )
    search_scroll = ttk.Scrollbar(result_frame, orient="vertical", command=search_result.yview, style="Galaxy.Vertical.TScrollbar")
    search_result.configure(yscrollcommand=search_scroll.set)
    search_scroll.pack(side="right", fill="y")
    search_result.pack(side="left", fill="x", expand=True)
    search_result.tag_configure("meta", foreground=ui.MUTED)
    search_result.tag_configure("match", foreground=ui.ACCENT, background=ui.PANEL_3)

    search_footer = tk.Frame(search_card, bg=ui.PANEL)
    search_footer.pack(fill="x", pady=(8, 0))
    search_status = ui._label(
        search_footer,
        variable=search_status_var,
        size="body_sm",
        color=ui.MUTED,
        justify="left",
    )
    search_status.grid(row=0, column=0, sticky="ew")
    search_footer.grid_columnconfigure(0, weight=1)
    search_button = ui.ActionButton(
        query_row,
        text="搜索",
        command=lambda: run_search(),
        kind="primary",
        compact=True,
    )
    search_button.grid(row=0, column=2, sticky="e")
    search_button.state(["disabled"])
    clear_button = ui.ActionButton(
        search_footer,
        text="清除筛选",
        command=lambda: clear_search(),
        kind="ghost",
        compact=True,
    )
    clear_button.grid(row=0, column=1, sticky="e", padx=(8, 0))
    def wrap_search_status(event) -> None:
        wrap = max(120, event.width - clear_button.winfo_reqwidth() - 8)
        if int(search_status.cget("wraplength")) != wrap:
            search_status.configure(wraplength=wrap)
    search_footer.bind("<Configure>", wrap_search_status, add="+")

    controls = tk.Frame(
        shell,
        bg=ui.PANEL,
        padx=12,
        pady=12,
        highlightthickness=1,
        highlightbackground=ui.BORDER,
    )
    controls.pack(fill="x", pady=(10, 0))
    format_var = tk.StringVar(value=FORMAT_LABELS["txt"])
    name_var = tk.StringVar(value="transcript.txt")
    include_speaker_var = tk.BooleanVar(value=True)

    ui._label(controls, "格式", size="body_sm", color=ui.MUTED).grid(row=0, column=0, sticky="w")
    format_box = ttk.Combobox(
        controls,
        textvariable=format_var,
        values=tuple(FORMAT_LABELS.values()),
        state="readonly",
        width=12,
        style="Galaxy.TCombobox",
    )
    format_box.grid(row=1, column=0, sticky="w", pady=(4, 0))

    ui._label(controls, "文件名", size="body_sm", color=ui.MUTED).grid(
        row=0,
        column=1,
        sticky="w",
        padx=(12, 0),
    )
    name_entry = ui._entry(controls, name_var, 42)
    name_entry.grid(row=1, column=1, sticky="ew", padx=(12, 0), pady=(4, 0))
    controls.grid_columnconfigure(1, weight=1)

    include_check = ui._check(controls, "包含说话人标签", include_speaker_var)
    include_check.grid(row=1, column=2, sticky="w", padx=(12, 0), pady=(4, 0))
    export_fields_stacked = False
    def reflow_export_fields(event) -> None:
        nonlocal export_fields_stacked
        scale = float(dialog.tk.call("tk", "scaling")) / 1.333
        required = format_box.winfo_reqwidth() + include_check.winfo_reqwidth() + int(180 * scale) + 24
        stacked = event.width < required
        if stacked == export_fields_stacked:
            return
        export_fields_stacked = stacked
        include_check.grid(row=2 if stacked else 1, column=0 if stacked else 2,
                           columnspan=2 if stacked else 1, sticky="w",
                           padx=(0 if stacked else 12, 0), pady=(8 if stacked else 4, 0))
    controls.bind("<Configure>", reflow_export_fields, add="+")

    item_by_iid: dict[str, dict[str, Any]] = {}
    last_export: dict[str, Path | None] = {"path": None}
    export_button: ui.ActionButton | None = None
    open_button: ui.ActionButton | None = None
    search_generation = {"value": 0}
    lifecycle = {"closed": False, "search_busy": False}

    def export_busy() -> bool:
        # An explicitly requested local export may finish after this window
        # closes. Keep one admission slot on the owning workbench so
        # reopening cannot create a conflicting second export.
        return getattr(window, "_transcript_export_token", None) is not None

    def post_ui(callback) -> None:
        if lifecycle["closed"]:
            return
        def finish_if_open() -> None:
            if not lifecycle["closed"] and _window_exists(dialog):
                callback()
        try:
            window.after(0, finish_if_open)
        except (RuntimeError, tk.TclError):
            pass

    def selected() -> dict[str, Any] | None:
        selection = tree.selection()
        return item_by_iid.get(selection[0]) if selection else None

    def selected_format() -> str:
        return FORMAT_BY_LABEL.get(format_var.get(), "txt")

    def sync_controls() -> None:
        item = selected()
        ready = bool(item and item.get("transcriptAvailable"))
        search_button.state(["!disabled"] if ready and not lifecycle["search_busy"] else ["disabled"])
        if export_button is not None:
            export_button.state(["!disabled"] if ready and not export_busy() else ["disabled"])

    def idle_search_status() -> str:
        item = selected()
        if lifecycle["search_busy"]:
            return "正在结束此前搜索，完成后可再次搜索。"
        return "可搜索当前字幕。" if item and item.get("transcriptAvailable") else "选择带字幕的媒体后即可搜索。"

    def selection_changed(_event=None) -> None:
        item = selected()
        search_generation["value"] += 1
        render_search_results([])
        sync_controls()
        if item is None:
            search_status_var.set(idle_search_status())
            return
        ready = bool(item.get("transcriptAvailable"))
        name_var.set(_suggest_export_name(item, selected_format()))
        search_status_var.set(
            idle_search_status() if lifecycle["search_busy"] or ready
            else "当前媒体尚未生成字幕。"
        )
        if not export_busy():
            status_var.set(
                "可导出字幕。" if ready
                else "所选媒体尚未生成字幕；请先在语音识别或 AI 工作台生成字幕。"
            )

    def render_search_results(rows: list[dict[str, Any]]) -> None:
        # Keep a compact empty/single result, grow only for real content;
        # long or multiple segments remain independently scrollable.
        search_result.configure(state="normal", height=max(3, min(7, len(rows) * 3)))
        search_result.delete("1.0", "end")
        for row in rows:
            timestamp = _format_timestamp(row.get("startSeconds"))
            speaker = str(row.get("speaker") or "").strip()
            meta = f"{timestamp}"
            if speaker:
                meta += f" · {speaker}"
            search_result.insert("end", meta + "\n", "meta")
            for chunk, matched in _highlight_chunks(row.get("text"), row.get("highlights")):
                search_result.insert("end", chunk, "match" if matched else ())
            search_result.insert("end", "\n\n")
        search_result.configure(state="disabled")

    def clear_search() -> None:
        search_generation["value"] += 1
        search_query_var.set("")
        speaker_var.set("")
        start_var.set("")
        end_var.set("")
        render_search_results([])
        sync_controls()
        search_status_var.set(idle_search_status())

    def run_search() -> None:
        # Return bindings also enter this function; disabling the button
        # alone cannot prevent duplicate searches from the keyboard.
        if lifecycle["closed"] or lifecycle["search_busy"]:
            return
        item = selected()
        if not item or not item.get("transcriptAvailable"):
            search_status_var.set("请先选择一个已经生成字幕的媒体。")
            return
        try:
            start_seconds = _parse_filter_seconds(start_var.get())
            end_seconds = _parse_filter_seconds(end_var.get())
        except ValueError as exc:
            search_status_var.set(str(exc))
            return
        if start_seconds is not None and end_seconds is not None and end_seconds < start_seconds:
            search_status_var.set("结束时间不能早于开始时间。")
            return

        media_id = str(item.get("id") or "")
        query = search_query_var.get()
        speaker = speaker_var.get()
        search_generation["value"] += 1
        generation = search_generation["value"]
        lifecycle["search_busy"] = True
        sync_controls()
        search_status_var.set("正在刷新索引并搜索…")

        def finish(rows: list[dict[str, Any]] | None, error: str = "") -> None:
            # Always release the worker slot, including invalidated searches
            # after Clear/selection changes. Only matching results may render.
            lifecycle["search_busy"] = False
            sync_controls()
            current = selected()
            if generation != search_generation["value"] or not current or str(current.get("id") or "") != media_id:
                search_status_var.set(idle_search_status())
                return
            if error:
                render_search_results([])
                search_status_var.set(error)
                return
            result_rows = rows or []
            render_search_results(result_rows)
            if result_rows:
                search_status_var.set(f"找到 {len(result_rows)} 个匹配片段；匹配文本已高亮。")
            else:
                search_status_var.set("当前字幕中没有匹配片段。")

        def worker() -> None:
            try:
                count = index_transcript(engine_module, media_id)
                if count <= 0:
                    raise TranscriptWorkspaceError("字幕尚未建立可搜索的索引")
                rows = search_transcript(
                    engine_module,
                    query,
                    media_id=media_id,
                    speaker=speaker,
                    start_seconds=start_seconds,
                    end_seconds=end_seconds,
                    limit=100,
                )
                post_ui(lambda: finish(rows))
            except Exception as exc:  # noqa: BLE001 - resolve the busy slot for all worker failures
                post_ui(lambda exc=exc: finish(None, f"字幕搜索失败：{exc}"))

        threading.Thread(target=worker, daemon=True).start()

    def format_changed(_event=None) -> None:
        item = selected()
        if item:
            name_var.set(_suggest_export_name(item, selected_format()))

    def refresh(*_args, sync: bool = False) -> None:
        current = selected()
        selected_id = str(current.get("id") or "") if current else ""
        if sync:
            try:
                sync_media_library(engine_module)
            except Exception as exc:  # noqa: BLE001
                status_var.set(f"媒体库同步失败：{exc}")
        try:
            rows = [
                item
                for item in list_media_items(engine_module, limit=500)
                if item.get("available") and item.get("mediaType") in {"video", "audio"}
            ]
        except Exception as exc:  # noqa: BLE001
            rows = []
            status_var.set(f"媒体库不可用：{exc}")

        for iid in tree.get_children():
            tree.delete(iid)
        item_by_iid.clear()
        transcript_count = 0
        for index, item in enumerate(rows):
            media_id = str(item.get("id") or "")
            transcript_ready = _has_transcript(engine_module, media_id)
            transcript_count += int(transcript_ready)
            enriched = {**item, "transcriptAvailable": transcript_ready}
            iid = str(index)
            item_by_iid[iid] = enriched
            tree.insert(
                "",
                "end",
                iid=iid,
                values=(
                    MEDIA_LABELS.get(str(item.get("mediaType") or ""), "其他"),
                    "可导出" if transcript_ready else "未生成",
                    _display_title(item),
                ),
            )

        tree.configure(height=max(3, min(6, len(rows))))
        if selected_id:
            for iid, item in item_by_iid.items():
                if str(item.get("id") or "") == selected_id:
                    tree.selection_set(iid)
                    break
        if not tree.selection() and tree.get_children():
            tree.selection_set(tree.get_children()[0])
        if not rows:
            status_var.set("媒体库中没有可用的视频或音频。")
        else:
            status_var.set(f"共 {len(rows)} 个本地媒体 · {transcript_count} 个字幕可导出")
        selection_changed()

    def finish_export(result_path: Path | None, message: str, *, error: bool = False) -> None:
        if lifecycle["closed"] or not _window_exists(dialog):
            return
        status_var.set(message)
        sync_controls()
        if result_path is not None:
            last_export["path"] = result_path
            if open_button is not None:
                open_button.state(["!disabled"])
        if error:
            messagebox.showerror(engine_module.APP_NAME, message, parent=dialog)

    def release_export(token) -> None:
        if getattr(window, "_transcript_export_token", None) is token:
            window._transcript_export_token = None

    def complete_export(token, result_path: Path | None, message: str, *, error: bool = False) -> None:
        # The write has finished; release admission even if the originating
        # dialog was closed. Notify only the currently live controls.
        def notify() -> None:
            release_export(token)
            refresh_controls = getattr(window, "_transcript_sync_controls", None)
            if callable(refresh_controls):
                refresh_controls()
            if not lifecycle["closed"]:
                finish_export(result_path, message, error=error)
        try:
            window.after(0, notify)
        except (RuntimeError, tk.TclError):
            release_export(token)

    def export_selected() -> None:
        if lifecycle["closed"] or export_busy():
            return
        item = selected()
        if not item or not item.get("transcriptAvailable"):
            messagebox.showinfo(
                engine_module.APP_NAME,
                "请选择一个已经生成字幕的媒体。",
                parent=dialog,
            )
            return
        format_name = selected_format()
        requested_name = name_var.get().strip() or _suggest_export_name(item, format_name)
        if not requested_name.lower().endswith(f".{format_name}"):
            requested_name = f"{Path(requested_name).stem}.{format_name}"
        token = object()
        window._transcript_export_token = token
        sync_controls()
        try:
            target = filedialog.asksaveasfilename(
                parent=dialog,
                title="导出字幕",
                initialdir=str(engine_module.default_download_dir()),
                initialfile=requested_name,
                defaultextension=f".{format_name}",
                filetypes=[
                    (f"{FORMAT_LABELS[format_name]} 文件", f"*.{format_name}"),
                    ("所有文件", "*.*"),
                ],
            )
        except (OSError, tk.TclError, RuntimeError) as exc:
            release_export(token)
            finish_export(None, f"字幕导出失败：{exc}", error=True)
            return
        if not target or lifecycle["closed"]:
            release_export(token)
            if not lifecycle["closed"]:
                sync_controls()
            return
        status_var.set("正在建立索引并导出…")
        media_id = str(item.get("id") or "")
        include_speaker = bool(include_speaker_var.get())

        def worker() -> None:
            try:
                count = index_transcript(engine_module, media_id)
                if count <= 0:
                    raise TranscriptWorkspaceError("字幕尚未建立可导出的索引")
                result = export_transcript_to_path(
                    engine_module,
                    media_id,
                    Path(target),
                    format=format_name,
                    include_speaker=include_speaker,
                )
                path = Path(result.path)
                message = (
                    f"已导出 {result.segment_count} 段 · "
                    f"{_format_bytes(result.size_bytes)} · {path.name}"
                )
                complete_export(token, path, message)
            except Exception as exc:  # noqa: BLE001 - release admission even on unexpected IO errors
                complete_export(token, None, f"字幕导出失败：{exc}", error=True)

        threading.Thread(target=worker, daemon=True).start()

    def open_last_export() -> None:
        path = last_export["path"]
        if path is None or not path.is_file():
            status_var.set("上一次导出文件已不可用。")
            if open_button is not None:
                open_button.state(["disabled"])
            return
        try:
            extras._open_path(path)
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror(
                engine_module.APP_NAME,
                f"无法打开导出文件：\n{exc}",
                parent=dialog,
            )

    footer = tk.Frame(dialog, bg=ui.BG, padx=20, pady=8)
    footer.pack(side="bottom", fill="x")
    surface.pack(side="top", fill="both", expand=True)
    ui.ActionButton(
        footer,
        text="刷新",
        command=lambda: refresh(sync=True),
        kind="ghost",
        compact=True,
    ).pack(side="left")
    open_button = ui.ActionButton(
        footer,
        text="打开上次导出",
        command=open_last_export,
        kind="secondary",
        compact=True,
    )
    open_button.pack(side="right")
    open_button.state(["disabled"])
    export_button = ui.ActionButton(
        footer,
        text="导出为…",
        command=export_selected,
        kind="primary",
        compact=True,
    )
    export_button.pack(side="right", padx=(0, 8))
    export_button.state(["disabled"])

    tree.bind("<<TreeviewSelect>>", selection_changed)
    format_box.bind("<<ComboboxSelected>>", format_changed)
    query_entry.bind("<Return>", lambda _event: run_search())
    speaker_entry.bind("<Return>", lambda _event: run_search())
    start_entry.bind("<Return>", lambda _event: run_search())
    end_entry.bind("<Return>", lambda _event: run_search())

    def close() -> None:
        lifecycle["closed"] = True
        search_generation["value"] += 1
        if getattr(window, "_transcript_sync_controls", None) is sync_controls:
            window._transcript_sync_controls = None
        window._transcript_workspace_window = None
        dialog.destroy()

    dialog.bind("<Escape>", lambda _event: close())
    dialog.protocol("WM_DELETE_WINDOW", close)
    window._transcript_sync_controls = sync_controls
    refresh(sync=True)
    tree.focus_set()


def install_desktop_transcript(engine_module):
    window_cls = engine_module.EngineWindow
    if getattr(window_cls, "_galaxy_desktop_transcript_installed", False):
        return window_cls

    register_desktop_presenter(
        window_cls,
        "transcript",
        "desktop-transcript",
        lambda window: _show_transcript_workspace(window, engine_module),
        order=150,
    )

    def after_build_ui(window) -> None:
        queue_head = window._queue_clear_button.master
        window._transcript_button = ui.ActionButton(
            queue_head,
            text="字幕文稿",
            command=lambda: show_desktop_presenter(window, "transcript"),
            kind="ghost",
            compact=True,
        )
        window._transcript_button.pack(side="right", anchor="n", padx=(0, 5))

    register_after_build_ui_hook(
        window_cls,
        "desktop-transcript",
        after_build_ui,
        order=150,
    )
    window_cls._galaxy_desktop_transcript_installed = True
    engine_module._galaxy_desktop_transcript_installed = True
    return window_cls


def run_desktop_transcript_self_test() -> None:
    item = {"title": "Demo / Clip", "fileName": "Demo:Clip.mp4"}
    assert _suggest_export_name(item, "txt") == "Demo-Clip.txt"
    assert _suggest_export_name(item, "srt") == "Demo-Clip.srt"
    assert _format_bytes(1024) == "1.0 KB"
    assert FORMAT_BY_LABEL["Markdown"] == "md"
    assert set(FORMAT_LABELS) == set(EXPORT_FORMATS)


def run_desktop_transcript_search_self_test() -> None:
    assert _format_timestamp(65.25) == "01:05.250"
    assert _format_timestamp(3661.5) == "01:01:01.500"
    assert _parse_filter_seconds("90.5") == 90.5
    assert _parse_filter_seconds("01:30.5") == 90.5
    assert _parse_filter_seconds("1:02:03") == 3723.0
    assert _parse_filter_seconds("") is None
    for invalid in ("01:99", "nan", "inf", "-inf"):
        try:
            _parse_filter_seconds(invalid)
        except ValueError:
            pass
        else:
            raise AssertionError("invalid transcript time filter was accepted")
    assert _highlight_chunks("Hello world", [{"start": 6, "end": 11}]) == [
        ("Hello ", False),
        ("world", True),
    ]
    assert _highlight_chunks("abcdef", [{"start": 1, "end": 4}, {"start": 3, "end": 6}]) == [
        ("a", False),
        ("bcd", True),
        ("ef", True),
    ]
