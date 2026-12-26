from __future__ import annotations

import tkinter as tk
import tkinter.font as tkfont
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from tkinter.scrolledtext import ScrolledText
from typing import Any

import desktop_ui as ui
from desktop_cbz_reader import DesktopCbzReaderError, show_cbz_reader
from desktop_epub_reader import DesktopEpubReaderError, show_epub_reader
from desktop_pdf_reader import DesktopPdfReaderError, show_pdf_reader
from desktop_hooks import register_after_build_ui_hook
from reader_workspace import (
    ReaderWorkspaceError,
    add_annotation,
    add_bookmark,
    delete_annotation,
    get_book,
    import_book,
    list_annotations,
    list_bookmarks,
    list_books,
    search_reader,
    update_reader_settings,
    update_reading_position,
)


_READER_THEMES = ("system", "light", "dark", "sepia")
_READING_MODES = ("auto", "vertical", "single", "double", "fit-width")
_MANGA_DIRECTIONS = ("ltr", "rtl")
_ANNOTATION_KINDS = ("highlight", "note")


def _normalize_settings(book: dict[str, Any] | None) -> dict[str, Any]:
    raw = book.get("settings") if isinstance(book, dict) else None
    settings = raw if isinstance(raw, dict) else {}
    format_id = str((book or {}).get("format") or "").strip().lower()
    return {
        "fontSize": max(10, min(int(settings.get("fontSize") or 18), 72)),
        "contentWidth": max(320, min(int(settings.get("contentWidth") or 820), 1800)),
        "theme": str(settings.get("theme") or "system") if str(settings.get("theme") or "system") in _READER_THEMES else "system",
        "focusMode": bool(settings.get("focusMode", False)),
        "readingMode": str(settings.get("readingMode") or ("vertical" if format_id == "cbz" else "auto"))
        if str(settings.get("readingMode") or ("vertical" if format_id == "cbz" else "auto")) in _READING_MODES
        else ("vertical" if format_id == "cbz" else "auto"),
        "mangaDirection": str(settings.get("mangaDirection") or "ltr")
        if str(settings.get("mangaDirection") or "ltr") in _MANGA_DIRECTIONS
        else "ltr",
    }


def _settings_capabilities(format_id: object) -> dict[str, bool]:
    clean = str(format_id or "").strip().lower()
    text_layout = clean in {"epub", "txt", "html", "htm"}
    cbz_layout = clean == "cbz"
    return {
        "font": text_layout,
        "width": text_layout,
        "theme": text_layout,
        "focus": True,
        "readingMode": cbz_layout,
        "mangaDirection": cbz_layout,
    }


def _settings_payload(
    *,
    font_size: object,
    content_width: object,
    theme: object,
    focus_mode: object,
    reading_mode: object,
    manga_direction: object,
) -> dict[str, Any]:
    try:
        font = int(font_size)
    except (TypeError, ValueError):
        font = 18
    try:
        width = int(content_width)
    except (TypeError, ValueError):
        width = 820
    clean_theme = str(theme or "system")
    clean_mode = str(reading_mode or "auto")
    clean_direction = str(manga_direction or "ltr")
    return {
        "fontSize": max(10, min(font, 72)),
        "contentWidth": max(320, min(width, 1800)),
        "theme": clean_theme if clean_theme in _READER_THEMES else "system",
        "focusMode": bool(focus_mode),
        "readingMode": clean_mode if clean_mode in _READING_MODES else "auto",
        "mangaDirection": clean_direction if clean_direction in _MANGA_DIRECTIONS else "ltr",
    }


def _annotation_summary(row: dict[str, Any]) -> str:
    kind = str(row.get("kind") or "note").strip().lower()
    locator = str(row.get("locator") or "start").strip() or "start"
    selected = " ".join(str(row.get("selectedText") or "").split()).strip()
    note = " ".join(str(row.get("note") or "").split()).strip()
    preview = selected or note or "(empty)"
    if len(preview) > 90:
        preview = preview[:87] + "…"
    return f"{kind} · {locator} · {preview}"


def _show_reader(window, engine_module) -> None:
    existing = getattr(window, "_reader_workspace_window", None)
    if existing is not None:
        try:
            existing.deiconify()
            existing.lift()
            return
        except tk.TclError:
            pass

    dialog = tk.Toplevel(window)
    window._reader_workspace_window = dialog
    dialog.title("Reader · Galaxy Local Engine")
    dialog.geometry(f"{min(1120, dialog.winfo_screenwidth() - 30)}x{min(760, dialog.winfo_screenheight() - 80)}")
    dialog.minsize(min(900, dialog.winfo_screenwidth() - 30), min(620, dialog.winfo_screenheight() - 80))
    dialog.configure(bg=ui.BG)
    dialog.transient(window)

    from desktop_design_tokens import LAYOUT, font, target_padding
    from desktop_native_v17 import _scroll_surface

    shell = tk.Frame(dialog, bg=ui.BG, padx=LAYOUT["section"], pady=LAYOUT["content"])
    shell.pack(fill="both", expand=True)
    ui._label(shell, "Reader · 本地阅读库", size="title_sm", weight="bold", bg=ui.BG).pack(anchor="w")
    introduction = ui._label(
        shell, "PDF / EPUB / CBZ / TXT / HTML · 搜索、进度、书签、阅读设置与标注",
        size="caption", color=ui.MUTED, bg=ui.BG, anchor="w", justify="left")
    introduction.pack(fill="x", pady=(LAYOUT["micro"], LAYOUT["inline"]))

    def wrap_intro(event):
        width = max(1, event.width - 2 * LAYOUT["section"] - LAYOUT["micro"])
        if int(introduction.cget("wraplength")) != width:
            introduction.configure(wraplength=width)
    shell.bind("<Configure>", wrap_intro, add="+")

    toolbar = tk.Frame(shell, bg=ui.BG)
    toolbar.pack(fill="x", pady=(0, LAYOUT["inline"]))
    toolbar.grid_columnconfigure(0, weight=1)
    query_var = tk.StringVar()
    progress_var = tk.StringVar(value="0")
    locator_var = tk.StringVar(value="start")
    status_var = tk.StringVar(value="就绪")
    count_var = tk.StringVar(value="0 本")
    query_entry = ui._entry(toolbar, query_var, 1)
    query_entry.configure(bg=ui.PANEL, selectbackground=ui.COLOR["button_primary"],
                          selectforeground=ui.COLOR["button_primary_text"])
    query_entry.grid(row=0, column=0, sticky="ew", ipady=LAYOUT["inline"])

    # Keep the book count apart from operation feedback. Import/save/error
    # messages must not vanish when refreshing the list. Both areas are
    # allocated before the flexible reader body.
    footer = tk.Frame(shell, bg=ui.BG)
    footer.pack(side="bottom", fill="x", pady=(LAYOUT["inline"], 0))
    ui._label(footer, variable=count_var, size="body_sm", weight="bold",
              color=ui.CYAN, bg=ui.BG).pack(side="left", padx=(0, LAYOUT["content"]))
    status_panel = tk.Frame(footer, bg=ui.BG)
    status_panel.pack(side="left", fill="x", expand=True)
    status_text = tk.Text(status_panel, height=1, width=1, wrap="word", font=font("caption"),
                          bg=ui.BG, fg=ui.MUTED, relief="flat", bd=0, highlightthickness=1,
                          highlightbackground=ui.BG, highlightcolor=ui.FOCUS,
                          selectbackground=ui.COLOR["selection_fill"], selectforeground=ui.COLOR["selection_text"],
                          padx=LAYOUT["micro"], pady=LAYOUT["micro"], state="disabled", takefocus=True)
    def text_scroll(container, widget):
        bar = ttk.Scrollbar(container, orient="vertical", style="Galaxy.Vertical.TScrollbar", command=widget.yview)
        container.grid_columnconfigure(0, weight=1)
        # Reserve the small gutter to avoid wrap/visibility oscillation, but
        # show a scrollbar only when there is actually more text to read.
        container.grid_columnconfigure(1, minsize=bar.winfo_reqwidth())
        def update_bar(first, last):
            bar.set(first, last)
            required = float(first) > 0 or float(last) < 1
            if required and bar.winfo_manager() != "grid":
                bar.grid()
            elif not required and bar.winfo_manager() == "grid":
                bar.grid_remove()
        widget.configure(yscrollcommand=update_bar)
        widget.grid(row=0, column=0, sticky="ew")
        bar.grid(row=0, column=1, sticky="ns")
    text_scroll(status_panel, status_text)
    def render_status(*_args):
        value = status_var.get()
        status_text.configure(state="normal", fg=ui.DANGER if "失败" in value else ui.MUTED)
        status_text.delete("1.0", "end")
        status_text.insert("end", value)
        status_text.configure(state="disabled")
        status_text.yview_moveto(0)
    status_var.trace_add("write", render_status)
    render_status()

    body = tk.Frame(shell, bg=ui.BG)
    body.pack(fill="both", expand=True)
    body.grid_rowconfigure(0, weight=1)
    body.grid_columnconfigure(1, weight=1)
    library = tk.Frame(body, bg=ui.PANEL, highlightthickness=1, highlightbackground=ui.BORDER_SOFT)
    library.grid(row=0, column=0, sticky="nsew", padx=(0, LAYOUT["inline"]))
    library.grid_rowconfigure(0, weight=1)
    library.grid_columnconfigure(0, weight=1)
    books_list = tk.Listbox(
        library, width=1, font=font("body_sm"), bg=ui.PANEL, fg=ui.TEXT,
        selectbackground=ui.COLOR["selection_fill"], selectforeground=ui.COLOR["selection_text"],
        relief="flat", highlightthickness=1, highlightbackground=ui.PANEL, highlightcolor=ui.FOCUS,
        activestyle="none", exportselection=False, takefocus=True,
    )
    books_list.grid(row=0, column=0, sticky="nsew")

    style = ttk.Style(dialog)
    horizontal_style = "Galaxy.Reader.Horizontal.TScrollbar"
    style.configure(horizontal_style, troughcolor=ui.PANEL, background=ui.COLOR["scroll_thumb"],
                    bordercolor=ui.PANEL, lightcolor=ui.COLOR["scroll_thumb"], darkcolor=ui.COLOR["scroll_thumb"],
                    arrowcolor=ui.MUTED)
    style.map(horizontal_style, background=[("pressed", ui.COLOR["scroll_thumb_hover"]),
                                           ("active", ui.COLOR["scroll_thumb_hover"])])

    def list_scrollbars(container, widget):
        vertical = ttk.Scrollbar(container, orient="vertical", command=widget.yview, style="Galaxy.Vertical.TScrollbar")
        horizontal = ttk.Scrollbar(container, orient="horizontal", command=widget.xview, style=horizontal_style)
        container.grid_columnconfigure(1, minsize=vertical.winfo_reqwidth())
        vertical.grid(row=0, column=1, sticky="ns")
        horizontal.grid(row=1, column=0, sticky="ew")
        def show_vertical(first, last):
            vertical.set(first, last)
            required = float(first) > 0 or float(last) < 1
            if required and vertical.winfo_manager() != "grid":
                vertical.grid()
            elif not required and vertical.winfo_manager() == "grid":
                vertical.grid_remove()
        def show_horizontal(first, last):
            horizontal.set(first, last)
            required = float(first) > 0 or float(last) < 1
            if required and horizontal.winfo_manager() != "grid":
                horizontal.grid()
            elif not required and horizontal.winfo_manager() == "grid":
                horizontal.grid_remove()
        widget.configure(xscrollcommand=show_horizontal, yscrollcommand=show_vertical)
    list_scrollbars(library, books_list)

    detail = tk.Frame(body, bg=ui.PANEL, padx=LAYOUT["inline"], pady=LAYOUT["inline"],
                      highlightthickness=1, highlightbackground=ui.BORDER_SOFT)
    detail.grid(row=0, column=1, sticky="nsew")
    def fit_panes(event):
        width = min(310, max(190, round(event.width * .26)))
        if int(body.grid_columnconfigure(0, "minsize")) != width:
            body.grid_columnconfigure(0, minsize=width)
    body.bind("<Configure>", fit_panes, add="+")

    title_var = tk.StringVar(value="未选择书籍")
    meta_var = tk.StringVar(value="")
    # An imported title may contain 240 characters. Keep its full text
    # available without letting a long title eliminate the tab viewport.
    book_header = tk.Frame(detail, bg=ui.PANEL)
    book_header.pack(fill="x", pady=(0, LAYOUT["inline"]))
    book_summary = tk.Text(book_header, height=2, width=1, wrap="word", font=font("body_sm"),
                           bg=ui.PANEL, fg=ui.TEXT, relief="flat", bd=0, highlightthickness=1,
                           highlightbackground=ui.PANEL, highlightcolor=ui.FOCUS,
                           selectbackground=ui.COLOR["selection_fill"], selectforeground=ui.COLOR["selection_text"],
                           padx=LAYOUT["micro"], pady=LAYOUT["micro"], state="disabled", takefocus=True)
    book_summary.tag_configure("title", font=font("body_sm", bold=True))
    book_summary.tag_configure("meta", foreground=ui.MUTED)
    text_scroll(book_header, book_summary)
    summary_signature = None
    def render_summary(*_args):
        nonlocal summary_signature
        signature = (title_var.get(), meta_var.get())
        if signature == summary_signature:
            return
        summary_signature = signature
        book_summary.configure(state="normal")
        book_summary.delete("1.0", "end")
        book_summary.insert("end", signature[0], "title")
        if signature[1]:
            book_summary.insert("end", "\n" + signature[1], "meta")
        book_summary.configure(state="disabled")
        book_summary.yview_moveto(0)
    title_var.trace_add("write", render_summary)
    meta_var.trace_add("write", render_summary)
    render_summary()

    style.configure("Galaxy.Reader.TNotebook", background=ui.PANEL)
    style.configure("Galaxy.Reader.TNotebook.Tab", font=font("body_sm"), background=ui.PANEL_2,
                    foreground=ui.TEXT, padding=(LAYOUT["inline"], LAYOUT["micro"]))
    style.map("Galaxy.Reader.TNotebook.Tab", background=[("selected", ui.COLOR["selection_fill"]), ("active", ui.PANEL_3)],
              foreground=[("selected", ui.COLOR["selection_text"]), ("active", ui.TEXT)])
    notebook = ttk.Notebook(detail, style="Galaxy.Reader.TNotebook")
    notebook.pack(fill="both", expand=True)
    notebook.enable_traversal()

    def scroll_page(label):
        page = tk.Frame(notebook, bg=ui.PANEL)
        notebook.add(page, text=label)
        viewport, content = _scroll_surface(page, bg=ui.PANEL, padding=LAYOUT["inline"])
        viewport.pack(fill="both", expand=True)
        return content

    progress_tab = scroll_page("进度与书签")
    settings_tab = scroll_page("阅读设置")
    annotations_tab = scroll_page("标注与笔记")

    def enter(parent, variable):
        widget = ui._entry(parent, variable, 1)
        widget.configure(bg=ui.BG, selectbackground=ui.COLOR["button_primary"],
                         selectforeground=ui.COLOR["button_primary_text"])
        return widget

    def wrap_page_label(label, parent):
        def resize(event):
            width = max(1, event.width - 2 * LAYOUT["inline"] - LAYOUT["micro"])
            if int(label.cget("wraplength")) != width:
                label.configure(wraplength=width)
        parent.bind("<Configure>", resize, add="+")

    # Progress / bookmark surface.
    progress_fields = tk.Frame(progress_tab, bg=ui.PANEL)
    progress_fields.pack(fill="x", pady=(0, LAYOUT["inline"]))
    progress_fields.grid_columnconfigure(0, weight=1, minsize=120)
    progress_fields.grid_columnconfigure(1, weight=3, minsize=180)
    ui._label(progress_fields, "阅读进度 %", size="caption", color=ui.SUBTLE).grid(row=0, column=0, sticky="w")
    ui._label(progress_fields, "Locator / 位置", size="caption", color=ui.SUBTLE).grid(
        row=0, column=1, sticky="w", padx=(LAYOUT["inline"], 0))
    progress_entry = enter(progress_fields, progress_var)
    progress_entry.grid(row=1, column=0, sticky="ew", pady=(LAYOUT["micro"], 0), ipady=LAYOUT["micro"])
    locator_entry = enter(progress_fields, locator_var)
    locator_entry.grid(row=1, column=1, sticky="ew", padx=(LAYOUT["inline"], 0),
                       pady=(LAYOUT["micro"], 0), ipady=LAYOUT["micro"])

    progress_actions = tk.Frame(progress_tab, bg=ui.PANEL)
    progress_actions.pack(fill="x")
    bookmarks_var = tk.StringVar(value="暂无书签")
    ui._label(progress_tab, "书签", size=7, color=ui.SUBTLE).pack(anchor="w", pady=(14, 0))
    marks_label = ui._label(progress_tab, variable=bookmarks_var, size="body_sm", color=ui.MUTED,
                            wraplength=360, justify="left", anchor="w")
    marks_label.pack(fill="x", pady=(LAYOUT["micro"], 0))
    wrap_page_label(marks_label, progress_tab)

    # Settings surface.
    font_size_var = tk.StringVar(value="18")
    content_width_var = tk.StringVar(value="820")
    theme_var = tk.StringVar(value="system")
    focus_mode_var = tk.BooleanVar(value=False)
    reading_mode_var = tk.StringVar(value="auto")
    manga_direction_var = tk.StringVar(value="ltr")
    settings_hint_var = tk.StringVar(value="选择一本书后可编辑阅读偏好。")

    settings_grid = tk.Frame(settings_tab, bg=ui.PANEL)
    settings_grid.pack(fill="x")

    def setting_row(parent, row: int, label: str, variable: tk.Variable, values: tuple[str, ...] | None = None):
        ui._label(parent, label, size=7, color=ui.SUBTLE).grid(row=row, column=0, sticky="w", padx=(0, 10), pady=6)
        if values is None:
            widget = enter(parent, variable)
        else:
            widget = ttk.Combobox(parent, textvariable=variable, values=values, state="readonly",
                                  width=8, style="Galaxy.TCombobox")
        widget.grid(row=row, column=1, sticky="ew", pady=6, ipady=3 if values is None else 0)
        return widget

    settings_grid.columnconfigure(1, weight=1)
    font_size_entry = setting_row(settings_grid, 0, "字体大小", font_size_var)
    content_width_entry = setting_row(settings_grid, 1, "内容宽度", content_width_var)
    theme_combo = setting_row(settings_grid, 2, "主题", theme_var, _READER_THEMES)
    reading_mode_combo = setting_row(settings_grid, 3, "阅读模式", reading_mode_var, _READING_MODES)
    manga_direction_combo = setting_row(settings_grid, 4, "漫画方向", manga_direction_var, _MANGA_DIRECTIONS)

    focus_row = tk.Frame(settings_tab, bg=ui.PANEL)
    focus_row.pack(fill="x", pady=(8, 0))
    focus_check = tk.Checkbutton(
        focus_row,
        text="Focus Mode · 专注模式",
        variable=focus_mode_var,
        bg=ui.PANEL,
        fg=ui.TEXT,
        selectcolor=ui.BG,
        activebackground=ui.PANEL,
        activeforeground=ui.TEXT,
        font=font("body_sm"),
        pady=target_padding(tkfont.Font(master=dialog, font=font("body_sm")).metrics("linespace"), compact=True),
        highlightbackground=ui.PANEL, highlightcolor=ui.FOCUS, highlightthickness=2,
        anchor="w", takefocus=True,
    )
    focus_check.pack(anchor="w")
    settings_hint = ui._label(settings_tab, variable=settings_hint_var, size="caption", color=ui.MUTED,
                              wraplength=360, justify="left", anchor="w")
    settings_hint.pack(fill="x", pady=(LAYOUT["inline"], 0))
    wrap_page_label(settings_hint, settings_tab)

    # Annotation surface.
    annotation_rows: list[dict[str, Any]] = []
    annotation_results = tk.Frame(annotations_tab, bg=ui.PANEL)
    annotation_results.pack(fill="x")
    annotation_results.grid_columnconfigure(0, weight=1)
    annotation_list = tk.Listbox(
        annotation_results,
        height=4, width=1, font=font("body_sm"),
        bg=ui.BG,
        fg=ui.TEXT,
        selectbackground=ui.COLOR["selection_fill"],
        selectforeground=ui.COLOR["selection_text"],
        relief="flat",
        highlightthickness=1,
        highlightbackground=ui.BORDER,
        activestyle="none",
        exportselection=False,
    )
    annotation_list.grid(row=0, column=0, sticky="ew")
    list_scrollbars(annotation_results, annotation_list)

    annotation_form = tk.Frame(annotations_tab, bg=ui.PANEL)
    annotation_form.pack(fill="x", pady=(LAYOUT["inline"], 0))
    annotation_form.columnconfigure(1, weight=1)
    annotation_kind_var = tk.StringVar(value="highlight")
    annotation_locator_var = tk.StringVar(value="start")

    ui._label(annotation_form, "类型", size=7, color=ui.SUBTLE).grid(row=0, column=0, sticky="w", padx=(0, 10), pady=4)
    annotation_kind_combo = ttk.Combobox(
        annotation_form,
        textvariable=annotation_kind_var,
        values=_ANNOTATION_KINDS,
        state="readonly",
        width=8,
        style="Galaxy.TCombobox",
    )
    annotation_kind_combo.grid(row=0, column=1, sticky="ew", pady=4)

    ui._label(annotation_form, "Locator / 位置", size=7, color=ui.SUBTLE).grid(row=1, column=0, sticky="w", padx=(0, 10), pady=4)
    annotation_locator_entry = enter(annotation_form, annotation_locator_var)
    annotation_locator_entry.grid(row=1, column=1, sticky="ew", pady=4, ipady=3)

    ui._label(annotation_form, "选中文本", size=7, color=ui.SUBTLE).grid(row=2, column=0, sticky="nw", padx=(0, 10), pady=4)
    selected_text_box = ScrolledText(
        annotation_form,
        height=3, width=1, font=font("body_sm"),
        wrap="word",
        selectbackground=ui.COLOR["selection_fill"], selectforeground=ui.COLOR["selection_text"],
        bg=ui.BG,
        fg=ui.TEXT,
        insertbackground=ui.TEXT,
        relief="flat",
        highlightthickness=1,
        highlightbackground=ui.BORDER,
        padx=6,
        pady=6,
    )
    selected_text_box.grid(row=2, column=1, sticky="nsew", pady=4)

    ui._label(annotation_form, "笔记", size=7, color=ui.SUBTLE).grid(row=3, column=0, sticky="nw", padx=(0, 10), pady=4)
    note_box = ScrolledText(
        annotation_form,
        height=3, width=1, font=font("body_sm"),
        wrap="word",
        selectbackground=ui.COLOR["selection_fill"], selectforeground=ui.COLOR["selection_text"],
        bg=ui.BG,
        fg=ui.TEXT,
        insertbackground=ui.TEXT,
        relief="flat",
        highlightthickness=1,
        highlightbackground=ui.BORDER,
        padx=6,
        pady=6,
    )
    note_box.grid(row=3, column=1, sticky="nsew", pady=4)
    def next_control(event):
        event.widget.tk_focusNext().focus_set()
        return "break"
    def previous_control(event):
        event.widget.tk_focusPrev().focus_set()
        return "break"
    for text_control in (selected_text_box, note_box, book_summary, status_text):
        text_control.bind("<Tab>", next_control)
        text_control.bind("<Shift-Tab>", previous_control)
        text_control.bind("<ISO_Left_Tab>", previous_control)

    annotation_actions = tk.Frame(annotations_tab, bg=ui.PANEL)
    annotation_actions.pack(fill="x", pady=(10, 0))

    rows: list[dict[str, Any]] = []
    # Selection and drafts belong to a stable book ID, never a visible row
    # number. Drafts are in-dialog only; changing books writes no annotation.
    context_id: str | None = None
    remembered_id: str | None = None
    drafts: dict[str, tuple[str, str, str, str]] = {}
    annotation_baseline = ("highlight", "start", "", "")
    position_baseline: tuple[str, str] | None = None
    settings_baseline: tuple[Any, ...] | None = None

    def selected() -> dict[str, Any] | None:
        selection = books_list.curselection()
        return rows[selection[0]] if selection and selection[0] < len(rows) else None

    def selected_annotation() -> dict[str, Any] | None:
        selection = annotation_list.curselection()
        return annotation_rows[selection[0]] if selection and selection[0] < len(annotation_rows) else None

    def set_widget_enabled(widget, enabled: bool) -> None:
        state = "normal" if enabled else "disabled"
        if isinstance(widget, ui.ActionButton):
            widget.state(["!disabled"] if enabled else ["disabled"])
        elif isinstance(widget, ttk.Combobox):
            widget.configure(state="readonly" if enabled else "disabled")
        else:
            widget.configure(state=state)
        widget.configure(takefocus=enabled)

    def annotation_values():
        return (annotation_kind_var.get(), annotation_locator_var.get(),
                selected_text_box.get("1.0", "end-1c"), note_box.get("1.0", "end-1c"))

    def write_annotation_values(values, *, baseline=True):
        nonlocal annotation_baseline
        annotation_kind_var.set(values[0])
        annotation_locator_var.set(values[1])
        for editor, value in zip((selected_text_box, note_box), values[2:]):
            previous = str(editor.cget("state"))
            editor.configure(state="normal")
            editor.delete("1.0", "end")
            editor.insert("1.0", value)
            editor.configure(state=previous)
        if baseline:
            annotation_baseline = values

    def remember_draft():
        if context_id is None:
            return
        values = annotation_values()
        if values != annotation_baseline and (values[2].strip() or values[3].strip()):
            drafts[context_id] = values
        else:
            drafts.pop(context_id, None)

    def apply_format_controls(book: dict[str, Any] | None) -> None:
        format_id = str((book or {}).get("format") or "").strip().lower()
        caps = _settings_capabilities(format_id)
        set_widget_enabled(font_size_entry, caps["font"])
        set_widget_enabled(content_width_entry, caps["width"])
        set_widget_enabled(theme_combo, caps["theme"])
        set_widget_enabled(focus_check, bool(book) and caps["focus"])
        set_widget_enabled(reading_mode_combo, caps["readingMode"])
        set_widget_enabled(manga_direction_combo, caps["mangaDirection"])
        pdf_enabled = bool(book) and format_id == "pdf"
        epub_enabled = bool(book) and format_id == "epub"
        cbz_enabled = bool(book) and format_id == "cbz"
        set_widget_enabled(open_pdf_button, pdf_enabled)
        set_widget_enabled(open_epub_button, epub_enabled)
        set_widget_enabled(open_cbz_button, cbz_enabled)
        open_pdf_button.configure(cursor="hand2" if pdf_enabled else "arrow")
        open_epub_button.configure(cursor="hand2" if epub_enabled else "arrow")
        open_cbz_button.configure(cursor="hand2" if cbz_enabled else "arrow")
        if not book:
            settings_hint_var.set("选择一本书后可编辑阅读偏好。")
        elif format_id == "cbz":
            settings_hint_var.set("CBZ：阅读模式、漫画方向和 Focus Mode 会保存到书籍偏好，并直接应用到视觉阅读器。")
        elif format_id == "epub":
            settings_hint_var.set("EPUB：字体、内容宽度、主题和 Focus Mode 会保存到书籍偏好，并直接应用到视觉阅读器。")
        elif format_id in {"txt", "html", "htm"}:
            settings_hint_var.set("文本阅读：字体、内容宽度、主题和 Focus Mode 会保存到书籍偏好。")
        elif format_id == "pdf":
            settings_hint_var.set("PDF：Zoom、页码、全文搜索、书签、高亮、笔记和 Focus Mode 已接入视觉阅读器。")
        else:
            settings_hint_var.set("当前格式仅保存通用阅读偏好。")

    def update_context_controls(book):
        enabled = book is not None
        for widget in (progress_entry, locator_entry, annotation_locator_entry, annotation_kind_combo,
                       selected_text_box, note_box, save_progress_button, bookmark_button,
                       save_settings_button, add_annotation_button):
            set_widget_enabled(widget, enabled)
        set_widget_enabled(remove_annotation_button, enabled and selected_annotation() is not None)
        apply_format_controls(book)

    def refresh_annotations(book, *, keep_selection=True):
        selected_item = selected_annotation() if keep_selection else None
        identity = str(selected_item["id"]) if selected_item else None
        annotation_rows.clear()
        annotation_list.delete(0, "end")
        if book:
            try:
                annotation_rows.extend(list_annotations(engine_module, book["id"], limit=2000))
            except Exception as exc:
                status_var.set(f"标注加载失败：{exc}")
            for index, item in enumerate(annotation_rows):
                annotation_list.insert("end", _annotation_summary(item))
                if str(item["id"]) == identity:
                    annotation_list.selection_set(index)
                    annotation_list.activate(index)
        set_widget_enabled(remove_annotation_button, bool(book) and selected_annotation() is not None)

    def settings_values():
        return (font_size_var.get(), content_width_var.get(), theme_var.get(), focus_mode_var.get(),
                reading_mode_var.get(), manga_direction_var.get())

    def load_settings(book, *, force=True):
        nonlocal settings_baseline
        settings = _normalize_settings(book)
        values = (str(settings["fontSize"]), str(settings["contentWidth"]), str(settings["theme"]),
                  bool(settings["focusMode"]), str(settings["readingMode"]), str(settings["mangaDirection"]))
        if force or settings_values() == settings_baseline:
            for variable, value in zip((font_size_var, content_width_var, theme_var, focus_mode_var,
                                        reading_mode_var, manga_direction_var), values):
                variable.set(value)
        settings_baseline = values
        apply_format_controls(book)

    def refresh_detail(*_args, force_position=False):
        nonlocal context_id, remembered_id, position_baseline
        book = selected()
        book_id = str(book["id"]) if book else None
        changed = book_id != context_id
        locator = str((book or {}).get("locator") or "start")
        if changed:
            remember_draft()
            context_id = book_id
            if book_id:
                remembered_id = book_id
            # Clear all inspected data before exposing any different book.
            # Restore only an unsaved local draft keyed to this exact ID.
            write_annotation_values(("highlight", locator, "", ""))
            if book_id in drafts:
                write_annotation_values(drafts[book_id], baseline=False)
        if not book:
            title_var.set("未选择书籍")
            meta_var.set("")
            bookmarks_var.set("")
            progress_var.set("0")
            locator_var.set("start")
            position_baseline = ("0", "start")
            refresh_annotations(None, keep_selection=False)
            load_settings(None)
            update_context_controls(None)
            return
        # Viewer callbacks may arrive while a user edits this same book.
        # Adopt new persisted position only if our local fields are pristine.
        values = (str(book.get("progressPercent") or 0), locator)
        if changed or force_position or (progress_var.get(), locator_var.get()) == position_baseline:
            progress_var.set(values[0])
            locator_var.set(values[1])
        position_baseline = values
        # A clean, empty annotation form follows the current persisted
        # position; inspected records or unsaved drafts retain their locator.
        if (not changed and annotation_baseline[1] != locator and annotation_values() == annotation_baseline
                and not any(annotation_baseline[2:])):
            write_annotation_values((annotation_baseline[0], locator, "", ""))
        title_var.set(str(book.get("title") or book.get("sourceName") or "Book"))
        meta_var.set(
            f"{str(book.get('format') or '').upper()} · {int(book.get('sizeBytes') or 0):,} bytes · "
            f"{float(book.get('progressPercent') or 0):.1f}%"
        )
        marks = list_bookmarks(engine_module, book["id"], limit=20)
        bookmarks_var.set("\n".join(f"• {item.get('label') or item.get('locator')}" for item in marks) or "暂无书签")
        load_settings(book, force=changed)
        refresh_annotations(book, keep_selection=not changed)
        update_context_controls(book)

    books_list.bind("<<ListboxSelect>>", refresh_detail)

    def row_label(book):
        return f"{book.get('title')} · {book.get('format')} · {float(book.get('progressPercent') or 0):.1f}%"

    def refresh(announce: bool = False, *, preferred_id=None) -> None:
        text = query_var.get().strip()
        wanted = preferred_id or str((selected() or {}).get("id") or remembered_id or "")
        try:
            if text:
                matches = search_reader(engine_module, text, limit=200)
                ids = {str(item.get("bookId") or item.get("id") or "") for item in matches}
                source = list_books(engine_module, limit=500)
                rows[:] = [item for item in source if str(item.get("id") or "") in ids]
            else:
                rows[:] = list_books(engine_module, limit=500)
            books_list.delete(0, "end")
            match = None
            for index, book in enumerate(rows):
                books_list.insert("end", row_label(book))
                if str(book["id"]) == wanted:
                    match = index
            if rows:
                index = match if match is not None else 0
                books_list.selection_set(index)
                books_list.activate(index)
                books_list.see(index)
            refresh_detail()
            count_var.set(f"{len(rows)} 本")
            if announce:
                status_var.set("书籍列表已刷新")
        except Exception as exc:
            status_var.set(f"失败：{exc}")

    def sync_book(book_id, *, force_position=False):
        # Each visual reader reports its own stable ID. A callback from a
        # different open book can update its row, but cannot change the form.
        try:
            if not dialog.winfo_exists():
                return
            fresh = get_book(engine_module, book_id)
            if fresh is None:
                if any(str(item["id"]) == str(book_id) for item in rows):
                    refresh()
                return
            current = selected()
            current_id = str(current["id"]) if current else None
            for index, item in enumerate(rows):
                if str(item["id"]) != str(book_id):
                    continue
                label = row_label(fresh)
                rows[index] = fresh
                if books_list.get(index) != label:
                    selection = books_list.curselection()
                    first = books_list.yview()[0]
                    books_list.delete(index)
                    books_list.insert(index, label)
                    books_list.selection_clear(0, "end")
                    if selection:
                        books_list.selection_set(selection[0])
                        books_list.activate(selection[0])
                    books_list.yview_moveto(first)
                break
            if current_id == str(book_id):
                refresh_detail(force_position=force_position)
        except ReaderWorkspaceError as exc:
            try:
                if dialog.winfo_exists():
                    status_var.set(f"同步失败：{exc}")
            except tk.TclError:
                pass
        except tk.TclError:
            # A callback from a closing reader must not revive its workspace.
            return

    def active_book_for_write():
        book = selected()
        if book is None:
            status_var.set("请先选择书籍")
            return None
        if str(book["id"]) != context_id:
            # Tk selection notifications may be queued behind a quick click.
            # Never use stale editors for a new ID, even for direct commands.
            refresh_detail()
            status_var.set("书籍已切换，请确认当前内容后再保存")
            return None
        return book

    def import_file() -> None:
        value = filedialog.askopenfilename(
            parent=dialog,
            title="导入 Reader",
            filetypes=(("Reader", "*.pdf *.epub *.cbz *.txt *.html *.htm"), ("All", "*.*")),
        )
        if not value:
            return
        try:
            imported = import_book(engine_module, Path(value))
            # The user explicitly opened this local file. Clear an old
            # filter so its newly imported identity is visible, not replaced
            # by an unrelated first match.
            query_var.set("")
            status_var.set("已导入")
            refresh(preferred_id=imported["id"])
        except ReaderWorkspaceError as exc:
            messagebox.showerror(engine_module.APP_NAME, str(exc), parent=dialog)

    def save_progress() -> None:
        book = active_book_for_write()
        if not book:
            return
        try:
            progress = float(progress_var.get() or 0)
            locator = locator_var.get()
            update_reading_position(engine_module, book["id"], progress, locator)
            sync_book(book["id"], force_position=True)
            status_var.set("进度已保存")
        except Exception as exc:
            status_var.set(f"失败：{exc}")

    def bookmark() -> None:
        book = active_book_for_write()
        if not book:
            return
        try:
            add_bookmark(
                engine_module,
                book["id"],
                locator_var.get(),
                label=f"{float(progress_var.get() or 0):.1f}%",
            )
            status_var.set("书签已添加")
            refresh_detail()
        except Exception as exc:
            status_var.set(f"失败：{exc}")

    def open_pdf_reader() -> None:
        book = selected()
        if not book or str(book.get("format") or "").strip().lower() != "pdf":
            status_var.set("请先选择 PDF 书籍")
            return
        try:
            show_pdf_reader(engine_module, book, parent=dialog, on_change=lambda identity=book["id"]: sync_book(identity))
            status_var.set("PDF 阅读器已打开")
        except (DesktopPdfReaderError, ReaderWorkspaceError) as exc:
            status_var.set(f"PDF 打开失败：{exc}")

    def open_epub_reader() -> None:
        book = selected()
        if not book or str(book.get("format") or "").strip().lower() != "epub":
            status_var.set("请先选择 EPUB 书籍")
            return
        try:
            show_epub_reader(engine_module, book, parent=dialog, on_change=lambda identity=book["id"]: sync_book(identity))
            status_var.set("EPUB 阅读器已打开")
        except (DesktopEpubReaderError, ReaderWorkspaceError) as exc:
            status_var.set(f"EPUB 打开失败：{exc}")

    def open_cbz_reader() -> None:
        book = selected()
        if not book or str(book.get("format") or "").strip().lower() != "cbz":
            status_var.set("请先选择 CBZ 书籍")
            return
        try:
            show_cbz_reader(dialog, engine_module, book, on_change=lambda identity=book["id"]: sync_book(identity))
            status_var.set("CBZ 阅读器已打开")
        except (DesktopCbzReaderError, ReaderWorkspaceError) as exc:
            status_var.set(f"CBZ 打开失败：{exc}")

    def open_selected_visual_reader() -> None:
        book = selected()
        format_id = str((book or {}).get("format") or "").strip().lower()
        if format_id == "pdf":
            open_pdf_reader()
        elif format_id == "epub":
            open_epub_reader()
        elif format_id == "cbz":
            open_cbz_reader()

    def save_settings() -> None:
        book = active_book_for_write()
        if not book:
            return
        try:
            payload = _settings_payload(
                font_size=font_size_var.get(),
                content_width=content_width_var.get(),
                theme=theme_var.get(),
                focus_mode=focus_mode_var.get(),
                reading_mode=reading_mode_var.get(),
                manga_direction=manga_direction_var.get(),
            )
            caps = _settings_capabilities(book.get("format"))
            bounded: dict[str, Any] = {"focusMode": payload["focusMode"]}
            if caps["font"]:
                bounded.update(
                    {
                        "fontSize": payload["fontSize"],
                        "contentWidth": payload["contentWidth"],
                        "theme": payload["theme"],
                    }
                )
            if caps["readingMode"]:
                bounded.update(
                    {
                        "readingMode": payload["readingMode"],
                        "mangaDirection": payload["mangaDirection"],
                    }
                )
            saved = update_reader_settings(engine_module, book["id"], bounded)
            book["settings"] = saved
            load_settings(book)
            status_var.set("阅读设置已保存")
        except Exception as exc:
            status_var.set(f"失败：{exc}")

    def add_reader_annotation() -> None:
        book = active_book_for_write()
        if not book:
            return
        selected_text = selected_text_box.get("1.0", "end-1c").strip()
        note = note_box.get("1.0", "end-1c").strip()
        try:
            added = add_annotation(
                engine_module,
                book["id"],
                annotation_locator_var.get(),
                kind=annotation_kind_var.get(),
                selected_text=selected_text,
                note=note,
            )
            drafts.pop(str(book["id"]), None)
            write_annotation_values((annotation_kind_var.get(), annotation_locator_var.get(), "", ""))
            refresh_annotations(book, keep_selection=False)
            for index, record in enumerate(annotation_rows):
                if record["id"] == added["id"]:
                    annotation_list.selection_set(index)
                    annotation_list.activate(index)
                    annotation_list.see(index)
                    break
            set_widget_enabled(remove_annotation_button, selected_annotation() is not None)
            status_var.set("标注已添加")
        except Exception as exc:
            status_var.set(f"失败：{exc}")

    def remove_reader_annotation() -> None:
        book = active_book_for_write()
        if not book:
            return
        item = selected_annotation()
        if not item:
            status_var.set("请先选择标注")
            return
        try:
            if not delete_annotation(engine_module, item["id"]):
                raise ReaderWorkspaceError("Annotation 不存在")
            drafts.pop(str(book["id"]), None)
            write_annotation_values(("highlight", str(book.get("locator") or "start"), "", ""))
            refresh_annotations(book, keep_selection=False)
            status_var.set("标注已删除")
        except Exception as exc:
            status_var.set(f"失败：{exc}")

    def inspect_annotation(*_args) -> None:
        item = selected_annotation()
        set_widget_enabled(remove_annotation_button, selected() is not None and item is not None)
        if not item:
            return
        write_annotation_values((str(item.get("kind") or "highlight"), str(item.get("locator") or "start"),
                                 str(item.get("selectedText") or ""), str(item.get("note") or "")))

    annotation_list.bind("<<ListboxSelect>>", inspect_annotation)

    save_progress_button = ui.ActionButton(progress_actions, text="保存进度", command=save_progress, kind="secondary", compact=True)
    bookmark_button = ui.ActionButton(progress_actions, text="添加书签", command=bookmark, kind="ghost", compact=True)
    open_pdf_button = ui.ActionButton(progress_actions, text="打开 PDF 阅读器", command=open_pdf_reader, kind="ghost", compact=True)
    open_epub_button = ui.ActionButton(progress_actions, text="打开 EPUB 阅读器", command=open_epub_reader, kind="ghost", compact=True)
    open_cbz_button = ui.ActionButton(progress_actions, text="打开 CBZ 阅读器", command=open_cbz_reader, kind="ghost", compact=True)
    for visual in (open_pdf_button, open_epub_button, open_cbz_button):
        set_widget_enabled(visual, False)

    def responsive_actions(parent, buttons):
        size_signature = None
        def place_actions(event=None):
            nonlocal size_signature
            width = event.width if event is not None else parent.winfo_width()
            if width < 10:
                return
            sizes = tuple((button.winfo_reqwidth(), button.winfo_reqheight()) for button in buttons)
            signature = (width, sizes)
            if signature == size_signature:
                return
            size_signature = signature
            height = max(item[1] for item in sizes)
            gap = LAYOUT["micro"]
            x = y = 0
            for button, (required, _) in zip(buttons, sizes):
                if x and x + required > width:
                    x, y = 0, y + height + gap
                button.place(x=x, y=y, width=required, height=height)
                x += required + gap
            parent.configure(height=y + height)
        parent.bind("<Configure>", place_actions, add="+")
        place_actions()

    responsive_actions(progress_actions, (save_progress_button, bookmark_button, open_pdf_button, open_epub_button, open_cbz_button))
    save_settings_button = ui.ActionButton(settings_tab, text="保存阅读设置", command=save_settings, kind="secondary", compact=True)
    save_settings_button.pack(anchor="w", pady=(LAYOUT["content"], 0))
    add_annotation_button = ui.ActionButton(annotation_actions, text="添加标注", command=add_reader_annotation, kind="secondary", compact=True)
    remove_annotation_button = ui.ActionButton(annotation_actions, text="删除所选", command=remove_reader_annotation, kind="ghost", compact=True)
    responsive_actions(annotation_actions, (add_annotation_button, remove_annotation_button))

    ui.ActionButton(toolbar, text="搜索/刷新", command=lambda: refresh(True), kind="secondary", compact=True).grid(
        row=0, column=1, padx=(LAYOUT["inline"], 0))
    ui.ActionButton(toolbar, text="导入", command=import_file, kind="primary", compact=True).grid(
        row=0, column=2, padx=(LAYOUT["micro"], 0))

    query_entry.bind("<Return>", lambda _event: refresh(True))
    books_list.bind("<Double-Button-1>", lambda _event: open_selected_visual_reader())
    dialog.bind("<Control-s>", lambda _event: save_settings() if notebook.index(notebook.select()) == 1 else save_progress())

    def close() -> None:
        window._reader_workspace_window = None
        dialog.destroy()

    dialog.protocol("WM_DELETE_WINDOW", close)
    refresh()


def _add_reader_entry(window, engine_module) -> None:
    panel = getattr(window, "_advanced_panel", None)
    if panel is None or getattr(window, "_galaxy_reader_entry_built", False):
        return
    card = tk.Frame(panel, bg=ui.PANEL_2)
    card.pack(fill="x", pady=(10, 0))
    ui._divider(card, bg=ui.PANEL_2).pack(fill="x", pady=(0, 9))
    text = tk.Frame(card, bg=ui.PANEL_2)
    text.pack(side="left", fill="x", expand=True)
    title = ui._label(text, "Reader", size="body_sm", weight="bold", bg=ui.PANEL_2,
                      anchor="w", justify="left")
    title.pack(fill="x")
    description = ui._label(
        text, "PDF / EPUB / CBZ / TXT / HTML · 搜索 · 进度 · 书签 · 设置 · 标注",
        size="caption", color=ui.SUBTLE, bg=ui.PANEL_2, anchor="w", justify="left",
        wraplength=300,
    )
    description.pack(fill="x", pady=(2, 0))
    button = ui.ActionButton(card, text="打开 Reader", command=lambda: _show_reader(window, engine_module),
                             kind="secondary", compact=True)
    # Reserve the real entry action before the flexible heading/description.
    # At high DPI the original long label consumed the whole horizontal row.
    button.pack(before=text, side="right", padx=(8, 0))
    def wrap_entry(event):
        width = max(1, event.width - 4)
        if int(description.cget("wraplength")) != width:
            description.configure(wraplength=width)
            title.configure(wraplength=width)
    text.bind("<Configure>", wrap_entry, add="+")
    window._galaxy_reader_entry_built = True


def install_desktop_reader(engine_module):
    cls = engine_module.EngineWindow
    if getattr(cls, "_galaxy_desktop_reader_installed", False):
        return cls
    register_after_build_ui_hook(cls, "desktop-reader", lambda window: _add_reader_entry(window, engine_module), order=54)
    cls._galaxy_desktop_reader_installed = True
    return cls


def run_desktop_reader_self_test() -> None:
    assert callable(import_book) and callable(search_reader) and callable(update_reading_position)
    assert callable(update_reader_settings) and callable(add_annotation) and callable(delete_annotation)
    assert callable(show_pdf_reader) and callable(show_cbz_reader) and callable(show_epub_reader)
    epub_caps = _settings_capabilities("epub")
    assert epub_caps["font"] and epub_caps["width"] and epub_caps["theme"] and not epub_caps["readingMode"]
    cbz_caps = _settings_capabilities("cbz")
    assert cbz_caps["readingMode"] and cbz_caps["mangaDirection"] and not cbz_caps["font"]
    pdf_caps = _settings_capabilities("pdf")
    assert pdf_caps["focus"] and not pdf_caps["font"] and not pdf_caps["width"] and not pdf_caps["readingMode"]
    settings = _settings_payload(
        font_size=100,
        content_width=1,
        theme="invalid",
        focus_mode=True,
        reading_mode="double",
        manga_direction="rtl",
    )
    assert settings == {
        "fontSize": 72,
        "contentWidth": 320,
        "theme": "system",
        "focusMode": True,
        "readingMode": "double",
        "mangaDirection": "rtl",
    }
    assert _annotation_summary({"kind": "note", "locator": "page:3", "note": "Remember this"}) == "note · page:3 · Remember this"
