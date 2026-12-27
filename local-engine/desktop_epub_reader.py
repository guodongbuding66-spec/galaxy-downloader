from __future__ import annotations

import re
import tkinter as tk
import tkinter.font as tkfont
from dataclasses import dataclass
from tkinter import messagebox, simpledialog, ttk
from typing import Any, Callable

from desktop_design_tokens import COLOR, THEME_MODE, font, target_padding
from desktop_dpi import _work_area

from reader_epub import EpubDocumentError, epub_chapter, epub_document
from reader_epub_search import EpubSearchError, epub_search
from reader_workspace import (
    ReaderWorkspaceError,
    add_annotation,
    add_bookmark,
    delete_annotation,
    delete_bookmark,
    list_annotations,
    list_bookmarks,
    update_reader_settings,
    update_reading_position,
)

_POSITION_RE = re.compile(r"^(epub-chapter:\d{1,5})@char:(\d{1,8})$")
_RANGE_RE = re.compile(r"^(epub-chapter:\d{1,5})@chars:(\d{1,8})-(\d{1,8})$")
_THEMES = ("system", "light", "dark", "sepia")
_MAX_BOOKMARKS = 10_000
_MAX_ANNOTATIONS = 20_000


class DesktopEpubReaderError(RuntimeError):
    pass


@dataclass(frozen=True)
class EpubPosition:
    chapter_id: str
    offset: int


@dataclass(frozen=True)
class EpubRange:
    chapter_id: str
    start: int
    end: int


def _bounded_int(value: object, default: int, low: int, high: int) -> int:
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        parsed = default
    return max(low, min(parsed, high))


def _normalize_settings(book: dict[str, Any]) -> dict[str, Any]:
    settings = dict(book.get("settings") or {})
    theme = str(settings.get("theme") or "system").strip().lower()
    if theme not in _THEMES:
        theme = "system"
    return {
        "fontSize": _bounded_int(settings.get("fontSize"), 18, 10, 72),
        "contentWidth": _bounded_int(settings.get("contentWidth"), 820, 320, 1800),
        "theme": theme,
        "focusMode": bool(settings.get("focusMode", False)),
    }


def _position_locator(chapter_id: str, offset: int) -> str:
    return f"{chapter_id}@char:{max(0, int(offset))}"


def _range_locator(chapter_id: str, start: int, end: int) -> str:
    low = max(0, int(start))
    high = max(low, int(end))
    return f"{chapter_id}@chars:{low}-{high}"


def _parse_position_locator(value: object, chapter_ids: set[str]) -> EpubPosition | None:
    match = _POSITION_RE.fullmatch(str(value or "").strip())
    if match is None or match.group(1) not in chapter_ids:
        return None
    return EpubPosition(match.group(1), max(0, int(match.group(2))))


def _parse_range_locator(value: object, chapter_ids: set[str], text_length: int | None = None) -> EpubRange | None:
    match = _RANGE_RE.fullmatch(str(value or "").strip())
    if match is None or match.group(1) not in chapter_ids:
        return None
    start = max(0, int(match.group(2)))
    end = max(start, int(match.group(3)))
    if text_length is not None:
        if start > text_length:
            return None
        end = min(end, text_length)
    if end <= start:
        return None
    return EpubRange(match.group(1), start, end)


def _progress_percent(chapter_index: int, chapter_count: int, offset: int, text_length: int) -> float:
    total = max(1, int(chapter_count))
    index = max(0, min(int(chapter_index), total - 1))
    fraction = 0.0 if text_length <= 0 else max(0.0, min(float(offset) / float(text_length), 1.0))
    return round(((index + fraction) / total) * 100.0, 4)


def _initial_chapter(book: dict[str, Any], chapter_ids: list[str]) -> EpubPosition:
    if not chapter_ids:
        raise DesktopEpubReaderError("EPUB 没有可阅读章节")
    parsed = _parse_position_locator(book.get("locator"), set(chapter_ids))
    if parsed is not None:
        return parsed
    try:
        progress = float(book.get("progressPercent") or 0.0)
    except (TypeError, ValueError):
        progress = 0.0
    progress = max(0.0, min(progress, 100.0))
    index = min(len(chapter_ids) - 1, int((progress / 100.0) * len(chapter_ids)))
    return EpubPosition(chapter_ids[index], 0)


def _text_columns(content_width: int, font_size: int) -> int:
    estimated = int(content_width / max(6.0, font_size * 0.58))
    return max(32, min(180, estimated))


def _theme_palette(theme: str, system_bg: str = "#ffffff", system_fg: str = "#202124") -> tuple[str, str, str, str]:
    clean = theme if theme in _THEMES else "system"
    if clean == "dark":
        return "#202124", "#f1f3f4", "#5f531f", "#3a4b62"
    if clean == "sepia":
        return "#f4ecd8", "#3b2f2f", "#ead58b", "#d8e0c2"
    if clean == "light":
        return "#ffffff", "#202124", "#fff1a8", "#dbeafe"
    return system_bg, system_fg, "#fff1a8", "#dbeafe"


def run_desktop_epub_reader_self_test() -> None:
    ids = {"epub-chapter:1", "epub-chapter:2"}
    assert _position_locator("epub-chapter:1", 12) == "epub-chapter:1@char:12"
    assert _range_locator("epub-chapter:2", 10, 20) == "epub-chapter:2@chars:10-20"
    assert _parse_position_locator("epub-chapter:1@char:99", ids) == EpubPosition("epub-chapter:1", 99)
    assert _parse_position_locator("epub-chapter:9@char:1", ids) is None
    assert _parse_range_locator("epub-chapter:2@chars:3-9", ids, 20) == EpubRange("epub-chapter:2", 3, 9)
    assert _parse_range_locator("epub-chapter:2@chars:9-9", ids, 20) is None
    assert _progress_percent(0, 2, 50, 100) == 25.0
    assert _progress_percent(1, 2, 100, 100) == 100.0
    assert _text_columns(820, 18) >= 32
    assert _normalize_settings({"settings": {"fontSize": 500, "contentWidth": 1, "theme": "bad"}}) == {
        "fontSize": 72,
        "contentWidth": 320,
        "theme": "system",
        "focusMode": False,
    }


def _epub_chrome(window: tk.Misc) -> None:
    """Scoped native styles: explicit book theme still controls the page."""
    style = ttk.Style(window)
    bg, surface, text = COLOR["bg"], COLOR["surface"], COLOR["text_primary"]
    raised, border, focus = COLOR["surface_raised"], COLOR["border"], COLOR["focus"]
    window.configure(bg=bg)
    lineheight=tkfont.Font(master=window,font=font("body")).metrics("linespace")
    ypad=target_padding(lineheight,compact=True)
    style.configure("Epub.TFrame", background=bg)
    style.configure("Epub.TPanedwindow", background=bg)
    style.configure("Epub.TLabel", background=bg, foreground=text, font=font("body"))
    style.configure("Epub.Heading.TLabel", background=bg, foreground=text, font=font("title_sm", bold=True))
    style.configure("Epub.TButton", font=font("body"), background=raised, foreground=text,
                    bordercolor=border, lightcolor=raised, darkcolor=raised, padding=(12, ypad))
    style.map("Epub.TButton",
              background=[("disabled", surface), ("pressed", COLOR["surface_elevated"]), ("active", COLOR["secondary_hover"])],
              foreground=[("disabled", COLOR["text_subtle"])], bordercolor=[("focus", focus)])
    for kind in ("TEntry", "TSpinbox", "TCombobox"):
        name = f"Epub.{kind}"
        style.configure(name, font=font("body"), background=raised, fieldbackground=surface,
                        foreground=text, bordercolor=border, arrowcolor=text,
                        lightcolor=raised, darkcolor=raised, padding=(8, ypad),
                        insertcolor=text, selectbackground=COLOR["selection_fill"], selectforeground=COLOR["selection_text"])
        style.map(name, foreground=[("disabled", COLOR["text_subtle"])],
                  fieldbackground=[("disabled", raised), ("readonly", surface)], bordercolor=[("focus", focus)])
    style.configure("Epub.TCheckbutton", font=font("body"), background=bg, foreground=text,
                    indicatorbackground=surface, indicatorforeground=text, upperbordercolor=border,
                    lowerbordercolor=border, bordercolor=border, focuscolor=focus, padding=(4,ypad))
    style.map("Epub.TCheckbutton", background=[("active", raised)], foreground=[("disabled", COLOR["text_subtle"])],
              indicatorbackground=[("selected", COLOR["accent"]), ("!selected", surface)],
              indicatorforeground=[("selected", COLOR["on_accent"]), ("disabled", COLOR["text_subtle"])],
              bordercolor=[("focus", focus)])
    style.configure("Epub.TNotebook", background=bg, bordercolor=border)
    style.configure("Epub.TNotebook.Tab", font=font("body"), background=raised, foreground=text, padding=(12, 8),
                    bordercolor=border, lightcolor=raised, darkcolor=raised)
    style.map("Epub.TNotebook.Tab", background=[("selected", surface), ("active", COLOR["secondary_hover"])],
              foreground=[("selected", text)], bordercolor=[("focus", focus)])


def _fit_epub_window(window: tk.Misc, *, target=(1240, 820), minimum=(760, 520)) -> None:
    # The physical screen is a hard upper bound; intentional later user
    # resizing remains possible on larger monitors. Preserve normal desktop
    # margins for the window manager's native chrome.
    left, top, sw, sh, chrome_w, chrome_h = _work_area(window)
    client_w, client_h = max(1,sw-chrome_w), max(1,sh-chrome_h)
    width, height = min(target[0],max(1,client_w-32)), min(target[1],max(1,client_h-48))
    window.minsize(min(minimum[0],width),min(minimum[1],height))
    x,y=left+max(0,(sw-width-chrome_w)//2),top+max(0,(sh-height-chrome_h)//2)
    window.geometry(f"{width}x{height}+{x}+{y}")


def show_epub_reader(
    engine_module,
    book: dict[str, Any],
    *,
    parent: tk.Misc | None = None,
    on_change: Callable[[], None] | None = None,
) -> tk.Toplevel:
    if str(book.get("format") or "").strip().lower() != "epub":
        raise DesktopEpubReaderError("当前书籍不是 EPUB")
    book_id = str(book.get("id") or "").strip()
    if not book_id:
        raise DesktopEpubReaderError("EPUB Book ID 无效")

    try:
        document = epub_document(engine_module, book_id)
    except (EpubDocumentError, ReaderWorkspaceError) as exc:
        raise DesktopEpubReaderError(str(exc)) from exc
    chapters = list(document.get("chapters") or [])
    if not chapters:
        raise DesktopEpubReaderError("EPUB 没有可阅读章节")
    chapter_ids = [str(row.get("id") or "") for row in chapters]
    chapter_id_set = set(chapter_ids)
    chapter_index = {chapter_id: index for index, chapter_id in enumerate(chapter_ids)}
    toc_rows = list(document.get("toc") or [])
    settings = _normalize_settings(book)
    # Actual rendering follows the last applied valid values while a user is
    # editing a spinbox. The persisted settings schema and bounds are intact.
    applied_settings = dict(settings)
    persisting_settings = False

    opener = parent.focus_displayof() if parent is not None else None
    if opener is not None and opener.winfo_toplevel() != parent.winfo_toplevel():
        opener = None
    window = tk.Toplevel(parent) if parent is not None else tk.Toplevel()
    full_book_title = str(book.get("title") or "Untitled")
    window.title(f"EPUB 阅读器 · {full_book_title}")
    _fit_epub_window(window)
    _epub_chrome(window)
    if parent is not None:
        window.transient(parent)

    state: dict[str, Any] = {
        "chapterId": "",
        "chapterIndex": 0,
        "text": "",
        "bookmarks": [],
        "annotations": [],
        "searchResults": [],
        "sidebarVisible": True,
        "compactView": "reader",
        "resumeView": "reader",
        "readerTop": "1.0",
        "closing": False,
    }

    font_var = tk.IntVar(value=settings["fontSize"])
    width_var = tk.IntVar(value=settings["contentWidth"])
    theme_var = tk.StringVar(value=settings["theme"])
    focus_var = tk.BooleanVar(value=settings["focusMode"])
    chapter_var = tk.StringVar(value="")
    status_var = tk.StringVar(value="")
    search_var = tk.StringVar(value="")

    def frame(master, **options):
        return ttk.Frame(master, style="Epub.TFrame", **options)

    def label(master, **options):
        return ttk.Label(master, style="Epub.TLabel", **options)

    def button(master, **options):
        # Natural label width, rather than the legacy nine-character button
        # floor that made two CJK navigation controls consume half a screen.
        return ttk.Button(master, style="Epub.TButton", width=0, **options)

    outer = frame(window, padding=12)
    outer.grid(row=0, column=0, sticky="nsew")
    window.rowconfigure(0, weight=1)
    window.columnconfigure(0, weight=1)
    outer.rowconfigure(1, weight=1)
    outer.columnconfigure(0, weight=1)

    header = frame(outer)
    header.grid(row=0, column=0, sticky="ew", pady=(0, 8))
    header.columnconfigure(0, weight=1)

    heading = frame(header)
    heading.grid(row=0, column=0, sticky="ew", pady=(0, 8))
    heading.columnconfigure(0, weight=1)
    displayed_title = tk.StringVar(value="")
    chapter_label = ttk.Label(heading, textvariable=displayed_title, width=1, style="Epub.Heading.TLabel")
    chapter_label.grid(row=0, column=0, sticky="ew")
    title_button = button(heading, text="完整标题")
    title_button.grid(row=0, column=1, sticky="e", padx=(8, 0))
    title_font = tkfont.Font(master=window, font=font("title_sm", bold=True))
    page_var = tk.StringVar(value="")
    title_dialog = None
    title_detail_text = None

    def fit_title(_event=None):
        raw = " ".join(chapter_var.get().splitlines())
        budget = max(1, heading.winfo_width()-title_button.winfo_reqwidth()-12)
        if title_font.measure(raw) <= budget:
            shown = raw
        else:
            low, high = 0, len(raw)
            while low < high:
                mid = (low+high+1)//2
                if title_font.measure(raw[:mid]+"…") <= budget:
                    low = mid
                else:
                    high = mid-1
            shown = raw[:low]+"…"
        if displayed_title.get() != shown:
            displayed_title.set(shown)

    def show_title():
        nonlocal title_dialog, title_detail_text
        content = f"书名：{full_book_title}\n\n章节：{chapter_var.get()}"
        if title_dialog is not None and title_dialog.winfo_exists():
            title_detail_text.configure(state="normal")
            title_detail_text.delete("1.0", "end")
            title_detail_text.insert("1.0", content)
            title_detail_text.configure(state="disabled")
            title_dialog.lift()
            title_detail_text.focus_set()
            return
        detail = tk.Toplevel(window)
        title_dialog = detail
        detail.title("完整标题 · EPUB 阅读器")
        detail.transient(window)
        _fit_epub_window(detail, target=(700, 350), minimum=(420, 240))
        _epub_chrome(detail)
        panel = frame(detail, padding=12)
        panel.pack(fill="both", expand=True)
        label(panel, text="完整书名与章节").pack(anchor="w", pady=(0, 8))
        text_row = frame(panel)
        text_row.pack(fill="both", expand=True)
        display = tk.Text(text_row, wrap="word", width=1, height=1, takefocus=True,
                          font=font("body"), bg=COLOR["surface"], fg=COLOR["text_primary"],
                          selectbackground=COLOR["selection_fill"], selectforeground=COLOR["selection_text"],
                          relief="flat", highlightthickness=2, highlightbackground=COLOR["border"], highlightcolor=COLOR["focus"],
                          padx=12, pady=12)
        title_detail_text = display
        scroll = ttk.Scrollbar(text_row, orient="vertical", command=display.yview, style="Galaxy.Vertical.TScrollbar")
        scroll.pack(side="right", fill="y")
        display.pack(fill="both", expand=True)
        display.configure(yscrollcommand=scroll.set)
        display.insert("1.0", content)
        display.configure(state="disabled")
        display.bind("<Tab>", lambda event: (event.widget.tk_focusNext().focus_set(), "break")[1])
        for event in ("<Shift-Tab>", "<ISO_Left_Tab>"):
            display.bind(event, lambda ev: (ev.widget.tk_focusPrev().focus_set(), "break")[1])

        def close_detail(_event=None):
            nonlocal title_dialog, title_detail_text
            focused = detail.focus_displayof()
            owned = focused is not None and focused.winfo_toplevel() is detail
            title_dialog = title_detail_text = None
            detail.destroy()
            if owned and window.winfo_exists():
                title_button.focus_force()
            return "break"

        button(panel, text="关闭", command=close_detail).pack(anchor="e", pady=(8, 0))
        detail.protocol("WM_DELETE_WINDOW", close_detail)
        detail.bind("<Escape>", close_detail)
        display.focus_set()

    title_button.configure(command=show_title)
    heading.bind("<Configure>", fit_title, add="+")

    nav_frame = frame(header)
    nav_frame.grid(row=1, column=0, sticky="ew", pady=(0, 6))
    nav_group = frame(nav_frame)
    previous_button = button(nav_group, text="上一章")
    previous_button.pack(side="left", padx=(0, 6))
    next_button = button(nav_group, text="下一章")
    next_button.pack(side="left", padx=(0, 8))
    label(nav_group, textvariable=page_var).pack(side="left")
    panel_toggle = button(nav_frame, text="目录 · 工具")
    focus_check = ttk.Checkbutton(nav_frame, text="Focus", variable=focus_var, style="Epub.TCheckbutton", takefocus=True)

    settings_frame = frame(header)
    settings_frame.grid(row=2, column=0, sticky="ew")
    font_group = frame(settings_frame)
    label(font_group, text="字号").pack(side="left", padx=(0, 4))
    font_spin = ttk.Spinbox(font_group, from_=10, to=72, width=4, textvariable=font_var, style="Epub.TSpinbox")
    font_spin.pack(side="left")
    width_group = frame(settings_frame)
    label(width_group, text="宽度").pack(side="left", padx=(0, 4))
    width_spin = ttk.Spinbox(width_group, from_=320, to=1800, increment=20, width=6, textvariable=width_var, style="Epub.TSpinbox")
    width_spin.pack(side="left")
    theme_group = frame(settings_frame)
    label(theme_group, text="主题").pack(side="left", padx=(0, 4))
    theme_combo = ttk.Combobox(theme_group, values=_THEMES, state="readonly", width=8, textvariable=theme_var, style="Epub.TCombobox")
    theme_combo.pack(side="left")
    def style_theme_popup():
        try:
            popup=window.tk.call("ttk::combobox::PopdownWindow",str(theme_combo))
            window.tk.call(popup+".f.l","configure","-background",COLOR["surface"],"-foreground",COLOR["text_primary"],
                           "-selectbackground",COLOR["selection_fill"],"-selectforeground",COLOR["selection_text"],
                           "-font",font("body"))
        except tk.TclError:
            # A platform-specific popup implementation may not expose the
            # X11 list widget. Native selection still works normally.
            pass
    theme_combo.configure(postcommand=style_theme_popup)

    # Layout stable groups into measured rows; reposition rather than recreate
    # a live spinbox or button, so focus, selection and values survive reflow.
    def place_rows(host, groups, gap=8):
        width = host.winfo_width()
        if width <= 1:
            return
        rows, row, used = [], [], 0
        for group in groups:
            gw, gh = group.winfo_reqwidth(), group.winfo_reqheight()
            needed = gw + (gap if row else 0)
            if row and used+needed > width:
                rows.append(row)
                row, used, needed = [], 0, gw
            row.append((group, min(gw,width), gh))
            used += needed
        if row:
            rows.append(row)
        y = 0
        for items in rows:
            h = max(item[2] for item in items)
            x = 0
            for group, gw, gh in items:
                group.place(x=x, y=y+(h-gh)//2, width=gw, height=gh)
                x += gw+gap
            y += h+gap
        needed_h = max(1,y-gap)
        if int(host.cget("height")) != needed_h:
            host.configure(height=needed_h)

    body = ttk.Panedwindow(outer, orient="horizontal", style="Epub.TPanedwindow")
    body.grid(row=1, column=0, sticky="nsew")
    sidebar = frame(body, padding=(0, 0, 8, 0), width=330)
    reader_panel = frame(body)
    body.add(sidebar, weight=0)
    body.add(reader_panel, weight=1)
    sidebar.rowconfigure(0, weight=1)
    sidebar.columnconfigure(0, weight=1)
    reader_panel.rowconfigure(0, weight=1)
    reader_panel.columnconfigure(0, weight=1)

    sidebar_tabs = ttk.Notebook(sidebar, style="Epub.TNotebook")
    sidebar_tabs.grid(row=0, column=0, sticky="nsew")
    sidebar_tabs.enable_traversal()
    toc_tab = frame(sidebar_tabs, padding=8)
    search_tab = frame(sidebar_tabs, padding=8)
    bookmark_tab = frame(sidebar_tabs, padding=8)
    annotation_tab = frame(sidebar_tabs, padding=8)
    sidebar_tabs.add(toc_tab, text="目录")
    sidebar_tabs.add(search_tab, text="搜索")
    sidebar_tabs.add(bookmark_tab, text="书签")
    sidebar_tabs.add(annotation_tab, text="标注")

    def result_list(master):
        return tk.Listbox(master, width=12, height=4, exportselection=False, activestyle="dotbox",
                          font=font("body"), bg=COLOR["surface"], fg=COLOR["text_primary"],
                          selectbackground=COLOR["selection_fill"], selectforeground=COLOR["selection_text"],
                          relief="flat", highlightthickness=2, highlightbackground=COLOR["border"], highlightcolor=COLOR["focus"])

    def horizontal_bar(master, target, row, columnspan=1):
        bar = ttk.Scrollbar(master, orient="horizontal", command=target.xview)
        bar.grid(row=row, column=0, columnspan=columnspan, sticky="ew")
        target.configure(xscrollcommand=bar.set)
        return bar

    toc_tab.rowconfigure(0, weight=1)
    toc_tab.columnconfigure(0, weight=1)
    toc_list = result_list(toc_tab)
    toc_list.grid(row=0, column=0, sticky="nsew")
    toc_scroll = ttk.Scrollbar(toc_tab, orient="vertical", command=toc_list.yview)
    toc_scroll.grid(row=0, column=1, sticky="ns")
    toc_list.configure(yscrollcommand=toc_scroll.set)
    horizontal_bar(toc_tab,toc_list,1)
    toc_targets: list[str] = []
    for row in toc_rows:
        target = str(row.get("chapterId") or "")
        if target not in chapter_id_set:
            continue
        depth = _bounded_int(row.get("depth"), 0, 0, 32)
        title = str(row.get("title") or target).strip()[:240]
        toc_list.insert("end", ("  " * depth) + title)
        toc_targets.append(target)

    search_tab.rowconfigure(1, weight=1)
    search_tab.columnconfigure(0, weight=1)
    search_bar = frame(search_tab)
    search_bar.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 8))
    search_bar.columnconfigure(0, weight=1)
    search_entry = ttk.Entry(search_bar, textvariable=search_var, style="Epub.TEntry", width=1)
    search_entry.grid(row=0, column=0, sticky="ew", padx=(0, 6), ipady=6)
    search_button = button(search_bar, text="搜索")
    search_button.grid(row=0, column=1, ipady=6)
    search_list = result_list(search_tab)
    search_list.grid(row=1, column=0, sticky="nsew")
    search_scroll = ttk.Scrollbar(search_tab, orient="vertical", command=search_list.yview)
    search_scroll.grid(row=1, column=1, sticky="ns")
    search_list.configure(yscrollcommand=search_scroll.set)
    horizontal_bar(search_tab,search_list,2)

    bookmark_tab.rowconfigure(0, weight=1)
    bookmark_tab.columnconfigure(0, weight=1)
    bookmark_list = result_list(bookmark_tab)
    bookmark_list.grid(row=0, column=0, columnspan=2, sticky="nsew")
    bookmark_scroll = ttk.Scrollbar(bookmark_tab, orient="vertical", command=bookmark_list.yview)
    bookmark_scroll.grid(row=0, column=2, sticky="ns")
    bookmark_list.configure(yscrollcommand=bookmark_scroll.set)
    horizontal_bar(bookmark_tab,bookmark_list,1,2)
    add_bookmark_button = button(bookmark_tab, text="添加当前书签")
    add_bookmark_button.grid(row=2, column=0, sticky="ew", pady=(8, 0), padx=(0, 4), ipady=7)
    delete_bookmark_button = button(bookmark_tab, text="删除")
    delete_bookmark_button.grid(row=2, column=1, sticky="ew", pady=(8, 0), ipady=7)

    annotation_tab.rowconfigure(0, weight=1)
    annotation_tab.columnconfigure(0, weight=1)
    annotation_list = result_list(annotation_tab)
    annotation_list.grid(row=0, column=0, columnspan=3, sticky="nsew")
    annotation_scroll = ttk.Scrollbar(annotation_tab, orient="vertical", command=annotation_list.yview)
    annotation_scroll.grid(row=0, column=3, sticky="ns")
    annotation_list.configure(yscrollcommand=annotation_scroll.set)
    horizontal_bar(annotation_tab,annotation_list,1,3)
    highlight_button = button(annotation_tab, text="高亮选中")
    highlight_button.grid(row=2, column=0, sticky="ew", pady=(8, 0), padx=(0, 4), ipady=7)
    note_button = button(annotation_tab, text="添加笔记")
    note_button.grid(row=2, column=1, sticky="ew", pady=(8, 0), padx=(0, 4), ipady=7)
    delete_annotation_button = button(annotation_tab, text="删除")
    delete_annotation_button.grid(row=2, column=2, sticky="ew", pady=(8, 0), ipady=7)

    text_host = frame(reader_panel)
    text_host.grid(row=0, column=0, sticky="nsew")
    text_host.rowconfigure(0, weight=1)
    text_host.columnconfigure(0, weight=1)
    reader_text = tk.Text(
        text_host,
        wrap="word",
        undo=False,
        exportselection=True,
        width=1, height=1, takefocus=True,
        padx=16,
        pady=12,
        highlightthickness=2,
        highlightbackground=COLOR["border"],
        highlightcolor=COLOR["focus"],
        relief="flat",
        borderwidth=0,
        cursor="arrow",
    )
    reader_text.grid(row=0, column=0, sticky="nsew")
    text_scroll = ttk.Scrollbar(text_host, orient="vertical", command=reader_text.yview, style="Galaxy.Vertical.TScrollbar")
    text_scroll.grid(row=0, column=1, sticky="ns")
    reader_text.configure(yscrollcommand=text_scroll.set)

    footer = frame(outer)
    footer.grid(row=2, column=0, sticky="ew", pady=(8, 0))
    footer.columnconfigure(0, weight=1)
    status_label = label(footer, textvariable=status_var, justify="left")
    help_text = "Ctrl+F 搜索 · Ctrl+B 书签 · Ctrl+H 高亮 · Ctrl+N 笔记 · Esc 返回/关闭"
    help_label = label(footer, text=help_text, justify="left")
    status_label.grid(row=0, column=0, sticky="w")
    help_label.grid(row=1, column=0, sticky="w")
    footer_font = tkfont.Font(master=window, font=font("body"))
    help_dialog = None

    def show_help():
        nonlocal help_dialog
        if help_dialog is not None and help_dialog.winfo_exists():
            help_dialog.lift()
            return
        detail=tk.Toplevel(window)
        help_dialog=detail
        detail.transient(window)
        detail.title("键盘快捷键 · EPUB 阅读器")
        _fit_epub_window(detail,target=(640,360),minimum=(380,260))
        _epub_chrome(detail)
        panel=frame(detail,padding=12)
        panel.pack(fill="both",expand=True)
        hint=label(panel,text="Ctrl+F  搜索\nCtrl+B  添加当前书签\nCtrl+H  高亮选中\nCtrl+N  添加笔记\nPgUp/PgDn  上一章/下一章\nEsc  返回/关闭",justify="left")
        hint.pack(fill="both",expand=True,anchor="w")
        hint.bind("<Configure>",lambda ev:hint.configure(wraplength=max(1,ev.width-4)),add="+")
        def close_help(_event=None):
            nonlocal help_dialog
            owner=detail.focus_displayof()
            owned=owner is not None and owner.winfo_toplevel() is detail
            help_dialog=None
            detail.destroy()
            if owned and window.winfo_exists():
                (help_button if help_button.winfo_viewable() else reader_text).focus_force()
            return "break"
        close=button(panel,text="关闭",command=close_help)
        close.pack(anchor="e",pady=(8,0))
        detail.protocol("WM_DELETE_WINDOW",close_help)
        detail.bind("<Escape>",close_help)
        close.focus_set()

    help_button=button(footer,text="快捷键",command=show_help)

    def fit_footer(_event=None):
        width = footer.winfo_width()
        if width <= 1:
            return
        # Preserve the page at a short, high-DPI viewport. The full keyboard
        # legend remains reachable with one real button; no shortcut changes.
        if window.winfo_height()<620 and float(window.tk.call("tk","scaling"))>1.8:
            help_label.grid_remove()
            help_button.grid(row=0,column=1,sticky="e",padx=(8,0))
            status_label.grid(row=0,column=0,columnspan=1,sticky="w")
            limit=max(1,width-help_button.winfo_reqwidth()-12)
            if int(status_label.cget("wraplength") or 0)!=limit:
                status_label.configure(wraplength=limit)
            return
        if help_button.winfo_manager():
            if str(window.tk.call("focus"))==str(help_button):
                reader_text.focus_set()
            help_button.grid_remove()
        needed = footer_font.measure(status_var.get())+footer_font.measure(help_label.cget("text"))+16
        if needed <= width:
            footer.columnconfigure(1,weight=0)
            status_label.grid(row=0,column=0,columnspan=1,sticky="w")
            help_label.grid(row=0,column=1,columnspan=1,sticky="e",padx=(8,0))
            limit_status,limit_help = max(1,width-footer_font.measure(help_label.cget("text"))-12),0
        else:
            footer.columnconfigure(1,weight=0)
            status_label.grid(row=0,column=0,columnspan=2,sticky="w")
            help_label.grid(row=1,column=0,columnspan=2,sticky="w",padx=0)
            limit_status=limit_help=max(1,width-4)
        for widget,limit in ((status_label,limit_status),(help_label,limit_help)):
            if int(widget.cget("wraplength") or 0) != limit:
                widget.configure(wraplength=limit)

    # Only the native reading geometry is adaptive; stored content width and
    # font settings are unchanged. Center the actual text area rather than
    # merely requesting a character width that grid would stretch again.
    def fit_page(_event=None):
        if not reader_text.winfo_ismapped() or reader_text.winfo_width() <= 1:
            return
        ratio = max(1.0,float(window.tk.call("tk","scaling"))/(96.0/72.0))
        width = applied_settings["contentWidth"]
        available = max(1,reader_text.winfo_width()-4)
        margin = max(12,(available-round(width*ratio))//2)
        if int(reader_text.cget("padx")) != margin:
            reader_text.configure(padx=margin)

    # Native Tab exits the read-only Text instead of leaving a dead end.
    reader_text.bind("<Tab>",lambda event:(event.widget.tk_focusNext().focus_set(),"break")[1])
    for seq in ("<Shift-Tab>","<ISO_Left_Tab>"):
        reader_text.bind(seq,lambda event:(event.widget.tk_focusPrev().focus_set(),"break")[1])

    active_layout = None
    layout_after = None
    restore_after = None
    sash_after = None

    def contains(path, pane):
        return path == str(pane) or path.startswith(str(pane)+".")

    def restore_reader_top(chapter, index):
        nonlocal restore_after
        restore_after = None
        if reader_text.winfo_ismapped() and state["chapterId"] == chapter:
            reader_text.yview(index)

    def update_surfaces():
        nonlocal active_layout,restore_after,sash_after
        width=outer.winfo_width()
        if width <= 1:
            return
        ratio=max(1.0,float(window.tk.call("tk","scaling"))/(96.0/72.0))
        compact=width < round(780*ratio)
        focused=str(window.tk.call("focus"))
        if compact and active_layout is not None and not active_layout[0] and not focus_var.get():
            if contains(focused,sidebar):
                state["compactView"]="sidebar"
            elif contains(focused,reader_panel):
                state["compactView"]="reader"
        view="reader" if focus_var.get() else state["compactView"]
        layout=(compact,view if compact else "both",bool(focus_var.get()))
        if layout != active_layout:
            old=active_layout
            active_layout=layout
            if reader_text.winfo_ismapped():
                state["readerTop"]=reader_text.index("@0,0")
            wants_sidebar=not focus_var.get() and (not compact or view=="sidebar")
            wants_reader=focus_var.get() or not compact or view=="reader"
            # Move focus before forgetting a containing pane. The toggle and
            # Focus checkbox remain available regardless of compact view.
            if (not wants_sidebar and contains(focused,sidebar)) or (not wants_reader and contains(focused,reader_panel)):
                target=reader_text if wants_reader else panel_toggle
                target.focus_set()
            for pane,wanted in ((sidebar,wants_sidebar),(reader_panel,wants_reader)):
                present=str(pane) in body.panes()
                if present and not wanted:
                    body.forget(pane)
                elif wanted and not present:
                    if pane is sidebar and str(reader_panel) in body.panes():
                        body.insert(0,sidebar,weight=0)
                    else:
                        body.add(pane,weight=0 if pane is sidebar else 1)
            state["sidebarVisible"]=wants_sidebar
            if wants_reader:
                # Restore the UI position only during a pane/geometry change.
                # Navigation/search then sets its own intended target.
                if restore_after is not None:
                    window.after_cancel(restore_after)
                restore_after=window.after_idle(lambda ch=state["chapterId"],idx=state["readerTop"]:restore_reader_top(ch,idx))
            if wants_sidebar and wants_reader and (old is None or old[0] or old[2]):
                if sash_after is not None:
                    window.after_cancel(sash_after)
                def place_sash():
                    nonlocal sash_after
                    sash_after=None
                    if body.winfo_exists() and len(body.panes())==2:
                        body.sashpos(0,round(310*ratio))
                sash_after=window.after_idle(place_sash)
        panel_toggle.configure(text="返回正文" if view=="sidebar" and not focus_var.get() else "目录 · 工具")
        if compact:
            place_rows(nav_frame,(nav_group,panel_toggle,focus_check))
        else:
            if panel_toggle.winfo_manager():
                if focused==str(panel_toggle):
                    reader_text.focus_set()
                panel_toggle.place_forget()
            place_rows(nav_frame,(nav_group,focus_check))
        # On a narrow display the explicit tools view owns the viewport.
        # Reading-only controls otherwise consume an entire list row (or
        # more) before the search, bookmarks and annotation results.
        hide_settings = focus_var.get() or (compact and view == "sidebar")
        if hide_settings:
            if settings_frame.winfo_manager() and contains(focused,settings_frame):
                target=reader_text if focus_var.get() else sidebar_tabs
                target.focus_set()
            settings_frame.grid_remove()
        else:
            settings_frame.grid()
            place_rows(settings_frame,(font_group,width_group,theme_group))
        fit_title()
        fit_footer()
        fit_page()

    def schedule_layout(_event=None):
        nonlocal layout_after
        if layout_after is not None:
            return
        def run():
            nonlocal layout_after
            layout_after=None
            if window.winfo_exists():
                update_surfaces()
        layout_after=window.after_idle(run)

    def cancel_layout(event):
        nonlocal layout_after,restore_after,sash_after
        if event.widget is not window:
            return
        for pending in (layout_after,restore_after,sash_after):
            if pending is not None:
                try:window.after_cancel(pending)
                except tk.TclError:pass
        layout_after=restore_after=sash_after=None

    def show_reading_view(*, focus_reader=True):
        if state["compactView"]!="reader":
            state["compactView"]="reader"
            update_surfaces()
            window.update_idletasks()
        if focus_reader:
            reader_text.focus_set()

    def toggle_panel():
        if focus_var.get():
            set_focus_mode(False)
            state["compactView"]="sidebar"
        else:
            state["compactView"]="reader" if state["compactView"]=="sidebar" else "sidebar"
        update_surfaces()
        window.update_idletasks()
        if state["compactView"]=="reader":
            reader_text.focus_set()
        else:
            sidebar_tabs.focus_set()

    panel_toggle.configure(command=toggle_panel)
    for widget in (outer,nav_frame,settings_frame,footer):
        widget.bind("<Configure>",schedule_layout,add="+")
    reader_text.bind("<Configure>",fit_page,add="+")
    for variable in (chapter_var,page_var,status_var):
        variable.trace_add("write",lambda *_:schedule_layout())
    window.bind("<Destroy>",cancel_layout,add="+")

    def notify_change() -> None:
        if callable(on_change):
            try:
                on_change()
            except Exception:
                pass

    def current_offset() -> int:
        try:
            visible_top = reader_text.index("@0,0") if reader_text.winfo_ismapped() else state["readerTop"]
            return max(0, int(reader_text.count("1.0", visible_top, "chars")[0]))
        except Exception:
            return 0

    def select_range(start: int, end: int, tag: str = "search_hit") -> None:
        length = len(state["text"])
        low = max(0, min(int(start), length))
        high = max(low, min(int(end), length))
        reader_text.tag_remove("search_hit", "1.0", "end")
        if high > low:
            start_index = f"1.0+{low}c"
            end_index = f"1.0+{high}c"
            reader_text.tag_add(tag, start_index, end_index)
            reader_text.mark_set("insert", start_index)
            reader_text.see(start_index)
            reader_text.focus_set()

    def apply_theme_and_width(*_args) -> None:
        font_size = applied_settings["fontSize"]
        theme = applied_settings["theme"]
        system_bg = COLOR["surface"]
        system_fg = COLOR["text_primary"]
        bg, fg, highlight_bg, search_bg = _theme_palette(theme, system_bg, system_fg)
        if theme == "system" and THEME_MODE == "dark":
            _, _, highlight_bg, search_bg = _theme_palette("dark")
        reader_text.configure(
            font=("TkDefaultFont", font_size),
            background=bg,
            foreground=fg,
            insertbackground=fg,
            selectbackground=search_bg, selectforeground=fg,
        )
        reader_text.tag_configure("saved_highlight", background=highlight_bg)
        reader_text.tag_configure("saved_note", underline=True)
        reader_text.tag_configure("search_hit", background=search_bg, underline=True)
        fit_page()

    def refresh_bookmarks() -> None:
        try:
            rows = list_bookmarks(engine_module, book_id, limit=_MAX_BOOKMARKS)
        except ReaderWorkspaceError:
            rows = []
        state["bookmarks"] = rows
        bookmark_list.delete(0, "end")
        for item in rows:
            label = str(item.get("label") or item.get("locator") or "书签").strip()[:240]
            bookmark_list.insert("end", label)

    def refresh_annotations() -> None:
        try:
            rows = list_annotations(engine_module, book_id, limit=_MAX_ANNOTATIONS)
        except ReaderWorkspaceError:
            rows = []
        state["annotations"] = rows
        annotation_list.delete(0, "end")
        for item in rows:
            kind = "高亮" if item.get("kind") == "highlight" else "笔记"
            preview = str(item.get("selectedText") or item.get("note") or item.get("locator") or "").replace("\n", " ").strip()
            annotation_list.insert("end", f"{kind} · {preview[:100]}")
        render_saved_annotations()

    def render_saved_annotations() -> None:
        reader_text.tag_remove("saved_highlight", "1.0", "end")
        reader_text.tag_remove("saved_note", "1.0", "end")
        chapter_id = state["chapterId"]
        if not chapter_id:
            return
        for item in state.get("annotations", []):
            parsed = _parse_range_locator(item.get("locator"), chapter_id_set, len(state["text"]))
            if parsed is None or parsed.chapter_id != chapter_id:
                continue
            tag = "saved_highlight" if item.get("kind") == "highlight" else "saved_note"
            reader_text.tag_add(tag, f"1.0+{parsed.start}c", f"1.0+{parsed.end}c")

    def persist_position() -> None:
        chapter_id = state["chapterId"]
        if not chapter_id:
            return
        offset = current_offset()
        index = chapter_index.get(chapter_id, 0)
        progress = _progress_percent(index, len(chapters), offset, len(state["text"]))
        try:
            update_reading_position(engine_module, book_id, progress, _position_locator(chapter_id, offset))
        except ReaderWorkspaceError:
            return
        status_var.set(f"进度 {progress:.1f}% · 第 {index + 1}/{len(chapters)} 章")
        notify_change()

    def persist_settings() -> None:
        nonlocal persisting_settings
        if persisting_settings:
            return
        persisting_settings = True
        try:
            # .get() on the widget is a string, unlike IntVar.get(), which
            # raises TclError for an incomplete/nonnumeric edit. Restore the
            # last legal value or clamp a number with the original bounds.
            values = {
                "fontSize": _bounded_int(font_spin.get(), applied_settings["fontSize"], 10, 72),
                "contentWidth": _bounded_int(width_spin.get(), applied_settings["contentWidth"], 320, 1800),
                "theme": theme_var.get() if theme_var.get() in _THEMES else "system",
                "focusMode": bool(focus_var.get()),
            }
            changed = values != applied_settings
            page_changed = any(values[k] != applied_settings[k] for k in ("fontSize","contentWidth","theme"))
            if changed:
                try:
                    update_reader_settings(engine_module, book_id, values)
                except ReaderWorkspaceError as exc:
                    messagebox.showerror("EPUB 阅读器", str(exc), parent=window)
                    values = dict(applied_settings)
                    changed = False
                    page_changed = False
                else:
                    applied_settings.update(values)
            # Even if the normalized value was unchanged, restore the actual
            # visible input to the legal applied value instead of displaying a
            # number that does not match the page or stored preference.
            for widget, variable, name in ((font_spin,font_var,"fontSize"),(width_spin,width_var,"contentWidth")):
                if widget.get() != str(values[name]):
                    variable.set(values[name])
            if theme_var.get()!=values["theme"]:
                theme_var.set(values["theme"])
            if bool(focus_var.get())!=values["focusMode"]:
                focus_var.set(values["focusMode"])
                update_surfaces()
            if page_changed:
                apply_theme_and_width()
            if changed:
                notify_change()
        finally:
            persisting_settings = False

    def set_focus_mode(enabled: bool, *, persist: bool = True) -> None:
        was_enabled=bool(active_layout[2]) if active_layout is not None else False
        if enabled and not was_enabled:
            state["resumeView"]=state["compactView"]
        elif not enabled and was_enabled:
            state["compactView"]=state["resumeView"]
        focus_var.set(bool(enabled))
        update_surfaces()
        if enabled and not focus_check.winfo_viewable():
            reader_text.focus_set()
        if persist:
            persist_settings()

    def load_chapter(chapter_id: str, offset: int = 0, selection: tuple[int, int] | None = None) -> None:
        if chapter_id not in chapter_id_set:
            return
        if state["chapterId"] and state["chapterId"] != chapter_id:
            persist_position()
        try:
            payload = epub_chapter(engine_module, book_id, chapter_id)
        except (EpubDocumentError, ReaderWorkspaceError) as exc:
            messagebox.showerror("EPUB 阅读器", str(exc), parent=window)
            return
        text = str(payload.get("text") or "")
        state["chapterId"] = chapter_id
        state["chapterIndex"] = int(payload.get("index") or chapter_index[chapter_id])
        state["text"] = text
        reader_text.configure(state="normal")
        reader_text.delete("1.0", "end")
        reader_text.insert("1.0", text)
        reader_text.configure(state="disabled")
        chapter_var.set(str(payload.get("title") or chapter_id))
        page_var.set(f"{state['chapterIndex'] + 1}/{len(chapters)}")
        previous_button.configure(state="normal" if payload.get("previousChapterId") else "disabled")
        next_button.configure(state="normal" if payload.get("nextChapterId") else "disabled")
        apply_theme_and_width()
        render_saved_annotations()
        safe_offset = max(0, min(int(offset), len(text)))
        target_index=f"1.0+{safe_offset}c"
        reader_text.mark_set("insert", target_index)
        if selection is None:
            # A saved locator is the previously visible top of the reader.
            # Restore it as that top rather than merely making it visible.
            reader_text.yview(target_index)
        else:
            select_range(selection[0], selection[1])
        state["readerTop"]=reader_text.index("@0,0") if reader_text.winfo_ismapped() else target_index
        progress = _progress_percent(state["chapterIndex"], len(chapters), safe_offset, len(text))
        status_var.set(f"进度 {progress:.1f}% · 第 {state['chapterIndex'] + 1}/{len(chapters)} 章")

    def move_chapter(delta: int) -> None:
        index = chapter_index.get(state["chapterId"], 0) + int(delta)
        if 0 <= index < len(chapter_ids):
            show_reading_view(focus_reader=False)
            load_chapter(chapter_ids[index], 0)
            focused=window.focus_get()
            if focused in (previous_button,next_button) and str(focused.cget("state"))=="disabled":
                reader_text.focus_set()

    def run_search() -> None:
        query = search_var.get().strip()
        if not query:
            search_entry.focus_set()
            return
        try:
            result = epub_search(engine_module, book_id, query, limit=500)
        except (EpubSearchError, ReaderWorkspaceError) as exc:
            messagebox.showerror("EPUB 搜索", str(exc), parent=window)
            return
        rows = list(result.get("results") or [])
        state["searchResults"] = rows
        search_list.delete(0, "end")
        for row in rows:
            preview = str(row.get("snippet") or "").replace("\n", " ").strip()
            title = str(row.get("chapterTitle") or row.get("chapterId") or "")
            search_list.insert("end", f"{title} · {preview[:180]}")
        status_var.set(f"搜索“{result.get('query')}”：{len(rows)} 个结果" + ("（已截断）" if result.get("truncated") else ""))
        if rows:
            search_list.selection_clear(0, "end")
            search_list.selection_set(0)
            search_list.see(0)

    def open_selected_search(_event=None) -> None:  # noqa: ANN001
        selection = search_list.curselection()
        if not selection:
            return
        row = state["searchResults"][int(selection[0])]
        start = _bounded_int(row.get("offset"), 0, 0, 100_000_000)
        length = _bounded_int(row.get("length"), 1, 1, 100_000)
        show_reading_view()
        load_chapter(str(row.get("chapterId") or ""), start, (start, start + length))

    def selected_text_range() -> tuple[int, int, str] | None:
        try:
            start_index = reader_text.index("sel.first")
            end_index = reader_text.index("sel.last")
        except tk.TclError:
            return None
        # Tk returns None for a zero-length count at identical indices.
        # A genuine selection beginning at 1.0 has a valid offset of zero.
        start = 0 if start_index == "1.0" else int(reader_text.count("1.0", start_index, "chars")[0])
        end = 0 if end_index == "1.0" else int(reader_text.count("1.0", end_index, "chars")[0])
        if end <= start:
            return None
        return start, end, state["text"][start:end]

    def add_current_bookmark() -> None:
        chapter_id = state["chapterId"]
        if not chapter_id:
            return
        offset = current_offset()
        title = chapters[chapter_index[chapter_id]].get("title") or chapter_id
        progress = _progress_percent(chapter_index[chapter_id], len(chapters), offset, len(state["text"]))
        try:
            add_bookmark(
                engine_module,
                book_id,
                _position_locator(chapter_id, offset),
                label=f"{title} · {progress:.1f}%",
            )
        except ReaderWorkspaceError as exc:
            messagebox.showerror("EPUB 书签", str(exc), parent=window)
            return
        refresh_bookmarks()
        notify_change()

    def open_selected_bookmark(_event=None) -> None:  # noqa: ANN001
        selection = bookmark_list.curselection()
        if not selection:
            return
        item = state["bookmarks"][int(selection[0])]
        parsed = _parse_position_locator(item.get("locator"), chapter_id_set)
        if parsed is not None:
            show_reading_view()
            load_chapter(parsed.chapter_id, parsed.offset)

    def delete_selected_bookmark() -> None:
        selection = bookmark_list.curselection()
        if not selection:
            return
        item = state["bookmarks"][int(selection[0])]
        try:
            delete_bookmark(engine_module, item["id"])
        except ReaderWorkspaceError as exc:
            messagebox.showerror("EPUB 书签", str(exc), parent=window)
            return
        refresh_bookmarks()
        notify_change()

    def add_highlight() -> None:
        selected = selected_text_range()
        if selected is None:
            messagebox.showinfo("EPUB 高亮", "请先在正文中选择要高亮的文字。", parent=window)
            return
        start, end, text = selected
        try:
            add_annotation(
                engine_module,
                book_id,
                _range_locator(state["chapterId"], start, end),
                kind="highlight",
                selected_text=text,
            )
        except ReaderWorkspaceError as exc:
            messagebox.showerror("EPUB 高亮", str(exc), parent=window)
            return
        refresh_annotations()
        notify_change()

    def add_note() -> None:
        selected = selected_text_range()
        if selected is None:
            start = current_offset()
            end = min(len(state["text"]), start + 1)
            selected_text = ""
        else:
            start, end, selected_text = selected
        if end <= start:
            messagebox.showinfo("EPUB 笔记", "当前章节没有可标注内容。", parent=window)
            return
        note = simpledialog.askstring("EPUB 笔记", "输入笔记内容：", parent=window)
        if note is None or not note.strip():
            return
        try:
            add_annotation(
                engine_module,
                book_id,
                _range_locator(state["chapterId"], start, end),
                kind="note",
                selected_text=selected_text,
                note=note.strip(),
            )
        except ReaderWorkspaceError as exc:
            messagebox.showerror("EPUB 笔记", str(exc), parent=window)
            return
        refresh_annotations()
        notify_change()

    def open_selected_annotation(_event=None) -> None:  # noqa: ANN001
        selection = annotation_list.curselection()
        if not selection:
            return
        item = state["annotations"][int(selection[0])]
        parsed = _parse_range_locator(item.get("locator"), chapter_id_set)
        if parsed is not None:
            show_reading_view()
            load_chapter(parsed.chapter_id, parsed.start, (parsed.start, parsed.end))

    def delete_selected_annotation() -> None:
        selection = annotation_list.curselection()
        if not selection:
            return
        item = state["annotations"][int(selection[0])]
        try:
            delete_annotation(engine_module, item["id"])
        except ReaderWorkspaceError as exc:
            messagebox.showerror("EPUB 标注", str(exc), parent=window)
            return
        refresh_annotations()
        notify_change()

    def open_selected_toc(_event=None) -> None:  # noqa: ANN001
        selection = toc_list.curselection()
        if not selection:
            return
        index = int(selection[0])
        if 0 <= index < len(toc_targets):
            show_reading_view()
            load_chapter(toc_targets[index], 0)

    def focus_search(_event=None):  # noqa: ANN001
        if focus_var.get():
            set_focus_mode(False, persist=False)
        state["compactView"]="sidebar"
        update_surfaces()
        window.update_idletasks()
        sidebar_tabs.select(search_tab)
        search_entry.focus_set()
        search_entry.selection_range(0, "end")
        return "break"

    def close_reader() -> None:
        if state["closing"]:
            return
        state["closing"] = True
        persist_position()
        persist_settings()
        focused=window.focus_displayof()
        owned=focused is not None and focused.winfo_toplevel() is window
        window.destroy()
        if owned and opener is not None and opener.winfo_exists() and opener.winfo_viewable():
            opener.focus_force()

    previous_button.configure(command=lambda: move_chapter(-1))
    next_button.configure(command=lambda: move_chapter(1))
    search_button.configure(command=run_search)
    add_bookmark_button.configure(command=add_current_bookmark)
    delete_bookmark_button.configure(command=delete_selected_bookmark)
    highlight_button.configure(command=add_highlight)
    note_button.configure(command=add_note)
    delete_annotation_button.configure(command=delete_selected_annotation)
    focus_check.configure(command=lambda: set_focus_mode(bool(focus_var.get())))

    toc_list.bind("<Double-Button-1>", open_selected_toc)
    toc_list.bind("<Return>", open_selected_toc)
    search_list.bind("<Double-Button-1>", open_selected_search)
    search_list.bind("<Return>", open_selected_search)
    bookmark_list.bind("<Double-Button-1>", open_selected_bookmark)
    bookmark_list.bind("<Return>", open_selected_bookmark)
    annotation_list.bind("<Double-Button-1>", open_selected_annotation)
    annotation_list.bind("<Return>", open_selected_annotation)
    search_entry.bind("<Return>", lambda _event: run_search())
    for spin in (font_spin,width_spin):
        spin.configure(command=persist_settings)
        spin.bind("<Return>",lambda _event:(persist_settings(),"break")[1])
        spin.bind("<FocusOut>",lambda _event:None if state["closing"] else persist_settings(),add="+")
    theme_combo.bind("<<ComboboxSelected>>", lambda _event: persist_settings())
    window.bind("<Control-f>", focus_search)
    window.bind("<Control-F>", focus_search)
    window.bind("<Control-b>", lambda _event: (add_current_bookmark(), "break")[1])
    window.bind("<Control-B>", lambda _event: (add_current_bookmark(), "break")[1])
    window.bind("<Control-h>", lambda _event: (add_highlight(), "break")[1])
    window.bind("<Control-H>", lambda _event: (add_highlight(), "break")[1])
    window.bind("<Control-n>", lambda _event: (add_note(), "break")[1])
    window.bind("<Control-N>", lambda _event: (add_note(), "break")[1])
    window.bind("<Prior>", lambda _event: (move_chapter(-1), "break")[1])
    window.bind("<Next>", lambda _event: (move_chapter(1), "break")[1])
    window.bind("<Escape>", lambda _event: (set_focus_mode(False) if focus_var.get() else close_reader(), "break")[1])
    window.protocol("WM_DELETE_WINDOW", close_reader)

    refresh_bookmarks()
    refresh_annotations()
    initial = _initial_chapter(book, chapter_ids)
    load_chapter(initial.chapter_id, initial.offset)
    apply_theme_and_width()
    window.update_idletasks()
    update_surfaces()
    if focus_var.get():
        set_focus_mode(True, persist=False)
    # The initial map/reflow may have changed line wrapping. Restore the
    # actual saved locator once the real viewport has its final allocation.
    window.update_idletasks()
    if initial.offset:
        reader_text.yview(f"1.0+{max(0,min(initial.offset,len(state['text'])))}c")
        state["readerTop"]=reader_text.index("@0,0")
    reader_text.focus_set()
    schedule_layout()
    return window
