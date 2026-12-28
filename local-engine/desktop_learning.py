from __future__ import annotations

import threading
import tkinter as tk
import tkinter.font as tkfont
from tkinter import ttk
from typing import Any

import desktop_ui as ui
from desktop_course_download import DesktopCourseDownloadService
from desktop_hooks import (
    install_before_close_support,
    register_after_build_ui_hook,
    register_before_close_hook,
)
from desktop_learning_attachments import build_attachment_tab, close_attachment_download_service
from headless_learning_api import HeadlessLearningApi
from headless_learning_structure import install_headless_learning_structure

_PROVIDER_VALUES = ("udemy", "auto")
_BROWSER_VALUES = ("none", "edge", "chrome", "firefox", "brave")
_TERMINAL_JOB_STATES = {"failed", "cancelled"}
_TERMINAL_SYNC_STATES = {"synced", "failed"}
_UNSECTIONED_KEY = "section:unsectioned"


def _api(engine_module) -> HeadlessLearningApi:
    install_headless_learning_structure()
    return HeadlessLearningApi(engine_module.default_download_dir())


def _position(value: object, fallback: int) -> tuple[int, int]:
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return (1, fallback)
    return (0, parsed)


def build_course_tree_rows(sections: list[dict], items: list[dict]) -> list[dict[str, Any]]:
    """Return stable Section -> Lecture rows without requiring a Tk display."""
    indexed_items = list(enumerate(dict(item) for item in items))
    ordinals = [item.get("courseItemIndex") for _, item in indexed_items]
    # Only a complete, unique, positive public API order authorizes a
    # change to legacy provider ordering. The bound agrees with the web
    # consumer's safe integers; bool and numeric strings are not ordinals.
    authoritative_order = bool(ordinals) and all(
        type(value) is int and 0 < value <= 2**53 - 1 for value in ordinals
    ) and len(set(ordinals)) == len(ordinals)
    ordered_sections = [dict(section) for section in sections]
    if not authoritative_order:
        ordered_sections.sort(key=lambda row: (
            _position(row.get("position"), 10**9),
            str(row.get("title") or ""),
            str(row.get("id") or ""),
        ))
    # With complete ordinals, sections already arrive in the actual API
    # order used to build that same navigation chain (including ties).
    def lecture_order_key(pair):
        if authoritative_order:
            return (pair[1]["courseItemIndex"], pair[0])
        return (_position(pair[1].get("providerPosition"), pair[0]), pair[0])

    item_groups: dict[str, list[tuple[int, dict]]] = {}
    for index, item in indexed_items:
        section_id = str(item.get("sectionId") or "").strip()
        item_groups.setdefault(section_id, []).append((index, item))

    rows: list[dict[str, Any]] = []
    for index, section in enumerate(ordered_sections):
        section_id = str(section.get("id") or "").strip()
        if not section_id:
            section_id = f"missing-{index}"
        key = f"section:{section_id}"
        rows.append(
            {
                "kind": "section",
                "key": key,
                "parent": "",
                "title": str(section.get("title") or f"章节 {index + 1}"),
                "sectionId": section_id,
            }
        )
        lectures = sorted(
            item_groups.pop(section_id, []),
            key=lecture_order_key,
        )
        for fallback_index, item in lectures:
            item_id = str(item.get("id") or "").strip()
            if not item_id:
                continue
            rows.append(
                {
                    "kind": "item",
                    "key": f"item:{item_id}",
                    "parent": key,
                    "title": str(item.get("title") or item.get("mediaId") or "未命名课时"),
                    "itemId": item_id,
                    "item": item,
                    "fallbackPosition": fallback_index,
                }
            )

    unsectioned = list(item_groups.pop("", []))
    for _unknown_section, unknown_items in sorted(item_groups.items()):
        unsectioned.extend(unknown_items)
    if unsectioned:
        rows.append(
            {
                "kind": "section",
                "key": _UNSECTIONED_KEY,
                "parent": "",
                "title": "未分组课时",
                "sectionId": "",
            }
        )
        for fallback_index, item in sorted(
            unsectioned,
            key=lecture_order_key,
        ):
            item_id = str(item.get("id") or "").strip()
            if not item_id:
                continue
            rows.append(
                {
                    "kind": "item",
                    "key": f"item:{item_id}",
                    "parent": _UNSECTIONED_KEY,
                    "title": str(item.get("title") or item.get("mediaId") or "未命名课时"),
                    "itemId": item_id,
                    "item": item,
                    "fallbackPosition": fallback_index,
                }
            )
    return rows


def managed_download_status_text(payload: dict[str, Any]) -> str:
    job = payload.get("job") if isinstance(payload.get("job"), dict) else {}
    session = payload.get("session") if isinstance(payload.get("session"), dict) else {}
    state = str(job.get("state") or "unknown").lower()
    labels = {
        "queued": "已加入队列",
        "running": "正在下载",
        "completed": "下载完成",
        "failed": "下载失败",
        "cancelled": "已取消",
    }
    try:
        progress = max(0.0, min(float(job.get("progress") or 0.0), 100.0))
    except (TypeError, ValueError):
        progress = 0.0
    sync_state = str(session.get("syncState") or "").lower()
    sync_labels = {
        "pending": "等待课程同步",
        "syncing": "正在同步课程",
        "synced": "课程已同步",
        "failed": "课程同步失败",
    }
    parts = [labels.get(state, state or "状态未知"), f"{progress:.0f}%"]
    if sync_state:
        parts.append(sync_labels.get(sync_state, sync_state))
    return " · ".join(parts)


def managed_download_finished(payload: dict[str, Any]) -> bool:
    job = payload.get("job") if isinstance(payload.get("job"), dict) else {}
    session = payload.get("session") if isinstance(payload.get("session"), dict) else {}
    state = str(job.get("state") or "").lower()
    if state in _TERMINAL_JOB_STATES:
        return True
    if state != "completed":
        return False
    sync_state = str(session.get("syncState") or "").lower()
    return not sync_state or sync_state in _TERMINAL_SYNC_STATES


def _course_service(window, engine_module) -> DesktopCourseDownloadService:
    service = getattr(window, "_learning_course_download_service", None)
    if service is None:
        service = DesktopCourseDownloadService(engine_module.default_download_dir())
        window._learning_course_download_service = service
    return service


def _close_learning_service(window) -> None:
    close_attachment_download_service(window)
    service = getattr(window, "_learning_course_download_service", None)
    window._learning_course_download_service = None
    if service is not None:
        service.close()


def _show_learning(window, engine_module) -> None:
    existing = getattr(window, "_learning_workspace_window", None)
    if existing is not None:
        try:
            existing.deiconify()
            existing.lift()
            return
        except tk.TclError:
            window._learning_workspace_window = None
    dialog = tk.Toplevel(window)
    window._learning_workspace_window = dialog
    dialog.title("学习中心 · Galaxy Local Engine")
    dialog.geometry("1100x740")
    dialog.minsize(900, 620)
    dialog.configure(bg=ui.BG)
    dialog.transient(window)

    shell = tk.Frame(dialog, bg=ui.BG, padx=18, pady=16)
    shell.pack(fill="both", expand=True)
    shell_title = ui._label(shell, "课程与复习", size=16, weight="bold", bg=ui.BG)
    shell_title.pack(anchor="w")
    full_intro = "授权课程下载 · 章节课时 · 时间戳笔记 · 进度 · Flashcards / Spaced Repetition"
    compact_intro = "授权课程下载 · 章节课时 · 时间戳笔记 · 进度 · 间隔复习"
    introduction = ui._label(shell, full_intro, size=8, color=ui.MUTED, bg=ui.BG,
                             anchor="w", justify="left", wraplength=800)
    introduction.pack(fill="x", pady=(3, 10))
    intro_metrics = tkfont.Font(master=dialog, font=introduction.cget("font"))

    def fit_learning_intro(event):
        width = max(1, event.width - 4)
        wanted = full_intro if intro_metrics.measure(full_intro) <= width else compact_intro
        if introduction.cget("text") != wanted:
            introduction.configure(text=wanted)
        if introduction.winfo_pixels(introduction.cget("wraplength")) != width:
            introduction.configure(wraplength=width)

    introduction.bind("<Configure>", fit_learning_intro, add="+")
    compact_shell = None
    notebook = None

    def fit_learning_shell(event):
        nonlocal compact_shell
        if event.widget not in (dialog, notebook):
            return
        height = event.height if event.widget is dialog else dialog.winfo_height()
        compact = height < 700 and float(dialog.tk.call("tk", "scaling")) > 1.8
        selected = notebook.select() if notebook is not None else ""
        compact_navigation = bool(compact and selected and notebook.tab(selected,"text") in ("导航 / 字幕","课程"))
        presentation = (compact,compact_navigation)
        if presentation != compact_shell:
            compact_shell = presentation
            shell.configure(pady=6 if compact_navigation else 8 if compact else 16)
            introduction.pack_configure(pady=(0,4) if compact_navigation else (2,6) if compact else (3,10))
            # The window title and selected navigation tab already identify
            # this workspace. Keep both explanations and every action, not
            # the duplicate display headline in the physically short view.
            if compact_navigation:
                shell_title.pack_forget()
            elif not shell_title.winfo_manager():
                shell_title.pack(before=introduction,anchor="w")

    dialog.bind("<Configure>", fit_learning_shell, add="+")

    api = _api(engine_module)
    style = ttk.Style(dialog)
    notebook_style = "Galaxy.Learning.TNotebook"
    style.configure(notebook_style, background=ui.BG, bordercolor=ui.BORDER, borderwidth=0)
    style.configure(notebook_style+".Tab", font=ui.font("body_sm"), background=ui.PANEL_2,
                    foreground=ui.MUTED, bordercolor=ui.BORDER, padding=(10, 5))
    style.map(notebook_style+".Tab", background=[("selected",ui.COLOR["selection_fill"]),("active",ui.PANEL_3)],
              foreground=[("selected",ui.COLOR["selection_text"]),("active",ui.TEXT)])
    notebook = ttk.Notebook(shell, style=notebook_style)
    notebook.pack(fill="both", expand=True)
    notebook.bind("<<NotebookTabChanged>>",fit_learning_shell,add="+")
    courses_tab = tk.Frame(notebook, bg=ui.PANEL, padx=14, pady=14)
    notebook.add(courses_tab, text="课程")
    cards_tab = tk.Frame(notebook, bg=ui.PANEL, padx=14, pady=14)
    notebook.add(cards_tab, text="复习卡")

    course_name = tk.StringVar()
    source_url = tk.StringVar()
    provider_var = tk.StringVar(value="udemy")
    browser_var = tk.StringVar(value="none")
    subtitles_var = tk.BooleanVar(value=True)
    status = tk.StringVar(value="就绪")
    build_attachment_tab(notebook, window, api, browser_var)

    # Keep every existing course control, but use the actual available
    # width for the URL and course/lesson panes instead of fixed character
    # widths that crowded siblings off the high-DPI Course page.
    course_combo_style="Galaxy.LearningCourse.TCombobox"
    style.configure(course_combo_style,font=ui.font("body"),fieldbackground=ui.PANEL_3,
                    foreground=ui.TEXT,background=ui.PANEL_2,arrowcolor=ui.MUTED,bordercolor=ui.BORDER,
                    padding=(6,4))
    style.map(course_combo_style,fieldbackground=[("readonly",ui.PANEL_3),("disabled",ui.PANEL_2)],
              foreground=[("readonly",ui.TEXT),("disabled",ui.SUBTLE)],
              selectbackground=[("readonly",ui.PANEL_3)],selectforeground=[("readonly",ui.TEXT)])
    course_check_style="Galaxy.LearningCourse.TCheckbutton"
    style.configure(course_check_style,font=ui.font("body"),background=ui.PANEL,foreground=ui.TEXT,
                    indicatorcolor=ui.PANEL_3)
    style.map(course_check_style,background=[("active",ui.PANEL_2)],
              indicatorcolor=[("selected",ui.ACCENT)])
    def course_entry(parent,variable,width=1):
        return tk.Entry(parent,textvariable=variable,width=width,bg=ui.BG,fg=ui.TEXT,
                        insertbackground=ui.TEXT,relief="flat",highlightthickness=1,
                        highlightbackground=ui.BORDER,highlightcolor=ui.FOCUS)

    source_row=tk.Frame(courses_tab,bg=ui.PANEL)
    source_row.pack(fill="x")
    source_row.grid_columnconfigure(1,weight=1)
    ui._label(source_row,"课程 URL",size=7,color=ui.MUTED).grid(row=0,column=0)
    course_entry(source_row,source_url).grid(row=0,column=1,padx=(6,10),sticky="ew",ipady=2)
    ui._label(source_row,"Provider",size=7,color=ui.MUTED).grid(row=0,column=2)
    ttk.Combobox(source_row,textvariable=provider_var,values=_PROVIDER_VALUES,state="readonly",width=6,
                 style=course_combo_style).grid(row=0,column=3,padx=(6,10),sticky="ew")
    ui._label(source_row,"浏览器登录",size=7,color=ui.MUTED).grid(row=0,column=4)
    ttk.Combobox(source_row,textvariable=browser_var,values=_BROWSER_VALUES,state="readonly",width=7,
                 style=course_combo_style).grid(row=0,column=5,padx=(6,0),sticky="ew")
    managed_row=tk.Frame(courses_tab,bg=ui.PANEL)
    managed_row.pack(fill="x",pady=(8,0))
    managed_row.grid_columnconfigure(1,weight=1)
    ui._label(managed_row,"课程名（可选）",size=7,color=ui.MUTED).grid(row=0,column=0)
    course_entry(managed_row,course_name).grid(row=0,column=1,padx=(6,12),sticky="ew",ipady=2)
    ttk.Checkbutton(managed_row,text="同时下载字幕",variable=subtitles_var,style=course_check_style).grid(row=0,column=2)

    columns=tk.Frame(courses_tab,bg=ui.PANEL)
    course_panel=tk.Frame(columns,bg=ui.PANEL,width=220)
    course_panel.pack(side="left",fill="y",padx=(0,8))
    course_panel.pack_propagate(False)
    selection_fill=ui.COLOR["selection_fill"]
    selection_text=ui.COLOR["selection_text"]
    if selection_fill==ui.PANEL_3:
        selection_fill,selection_text=ui.ACCENT,ui.BG
    # A course choice is an application identity, not an exported X11
    # PRIMARY text selection. Editing/selecting note or progress text must
    # never revoke the user's course selection and clear its lesson tree.
    course_list=tk.Listbox(course_panel,width=1,bg=ui.PANEL_3,fg=ui.TEXT,exportselection=False,
                          selectbackground=selection_fill,selectforeground=selection_text,relief="flat",
                          highlightthickness=1,highlightbackground=ui.BORDER)
    list_scroll=ttk.Scrollbar(course_panel,orient="vertical",command=course_list.yview,
                              style="Galaxy.Vertical.TScrollbar")
    course_horizontal_style="Galaxy.LearningCourse.Horizontal.TScrollbar"
    style.configure(course_horizontal_style,troughcolor=ui.PANEL,background=ui.COLOR["scroll_thumb"],
                    arrowcolor=ui.TEXT,bordercolor=ui.BORDER,arrowsize=12)
    list_horizontal=ttk.Scrollbar(course_panel,orient="horizontal",command=course_list.xview,style=course_horizontal_style)
    def course_xview(first,last):
        list_horizontal.set(first,last)
        needed=float(first)>0 or float(last)<1
        if needed and not list_horizontal.winfo_manager():
            list_horizontal.pack(side="bottom",fill="x",before=course_list)
        elif not needed and list_horizontal.winfo_manager():
            list_horizontal.pack_forget()
    course_list.configure(yscrollcommand=list_scroll.set,xscrollcommand=course_xview)
    list_scroll.pack(side="right",fill="y")
    course_list.pack(fill="both",expand=True)

    tree_panel=tk.Frame(columns,bg=ui.PANEL)
    tree_panel.pack(side="left",fill="both",expand=True)
    tree_panel.grid_rowconfigure(0,weight=1)
    tree_panel.grid_columnconfigure(0,weight=1)
    tree_style="Galaxy.LearningCourse.Treeview"
    row_metrics=tkfont.Font(master=dialog,font=ui.font("body"))
    style.configure(tree_style,font=ui.font("body"),rowheight=max(30,row_metrics.metrics("linespace")+8),
                    background=ui.PANEL_3,fieldbackground=ui.PANEL_3,foreground=ui.TEXT,bordercolor=ui.BORDER)
    style.map(tree_style,background=[("selected",selection_fill)],foreground=[("selected",selection_text)])
    style.configure(tree_style+".Heading",font=ui.font("body_sm",bold=True),background=ui.PANEL_2,
                    foreground=ui.TEXT,bordercolor=ui.BORDER,padding=(6,4))
    # The explicit master is essential: omitting it creates a real
    # Treeview in the default main root, outside the course dialog.
    item_tree=ttk.Treeview(tree_panel,columns=("progress",),show="tree headings",selectmode="browse",style=tree_style)
    item_tree.heading("#0",text="章节 / 课时",anchor="w")
    item_tree.heading("progress",text="进度")
    item_tree.column("#0",width=370,minwidth=220,stretch=True)
    progress_width=max(100,row_metrics.measure("✓ 已完成")+20)
    item_tree.column("progress",width=progress_width,minwidth=progress_width,anchor="center",stretch=False)
    tree_scroll=ttk.Scrollbar(tree_panel,orient="vertical",command=item_tree.yview,style="Galaxy.Vertical.TScrollbar")
    tree_horizontal=ttk.Scrollbar(tree_panel,orient="horizontal",command=item_tree.xview,style=course_horizontal_style)
    def tree_xview(first,last):
        tree_horizontal.set(first,last)
        needed=float(first)>0 or float(last)<1
        if needed and not tree_horizontal.winfo_manager():
            tree_horizontal.grid(row=1,column=0,sticky="ew")
        elif not needed and tree_horizontal.winfo_manager():
            tree_horizontal.grid_remove()
    item_tree.configure(yscrollcommand=tree_scroll.set,xscrollcommand=tree_xview)
    item_tree.grid(row=0,column=0,sticky="nsew")
    tree_scroll.grid(row=0,column=1,sticky="ns")
    def fit_course_columns(event):
        width=max(140,min(320,int(event.width*.30)))
        if course_panel.winfo_pixels(course_panel.cget("width"))!=width:
            course_panel.configure(width=width)
    columns.bind("<Configure>",fit_course_columns,add="+")

    courses: list[dict] = []
    item_by_tree_id: dict[str, dict] = {}
    progress_var=tk.StringVar(value="0")
    note_var=tk.StringVar()
    edit=tk.Frame(courses_tab,bg=ui.PANEL)
    edit.grid_columnconfigure(3,weight=1)
    ui._label(edit,"进度(s)",size=7,color=ui.MUTED).grid(row=0,column=0)
    course_entry(edit,progress_var,width=10).grid(row=0,column=1,padx=(6,10),ipady=2)
    ui._label(edit,"笔记",size=7,color=ui.MUTED).grid(row=0,column=2)
    course_entry(edit,note_var).grid(row=0,column=3,padx=(6,0),sticky="ew",ipady=2)

    def selected_course():
        selection = course_list.curselection()
        return courses[selection[0]] if selection else None

    def selected_item():
        selection = item_tree.selection()
        if not selection:
            return None
        return item_by_tree_id.get(selection[0])

    def refresh_items(*_args, retain_course_id="",retain_item_id="") -> None:
        item_by_tree_id.clear()
        for child in item_tree.get_children():
            item_tree.delete(child)
        course = selected_course()
        if not course:
            return
        data = api.items(course["id"], limit=5000)
        rows = build_course_tree_rows(data.get("sections", []), data.get("items", []))
        for row in rows:
            if row["kind"] == "section":
                item_tree.insert("", "end", iid=row["key"], text=row["title"], values=("",), open=True)
                continue
            item = row["item"]
            mark = "✓ 已完成" if item.get("completed") else f"{float(item.get('progressSeconds') or 0):.0f}s"
            item_tree.insert(row["parent"], "end", iid=row["key"], text=row["title"], values=(mark,))
            item_by_tree_id[row["key"]] = item
        first_item = next(iter(item_by_tree_id), None)
        retained_key=f"item:{retain_item_id}"
        retained=(str(course.get("id") or "")==retain_course_id and retained_key in item_by_tree_id)
        selected=retained_key if retained else first_item
        if selected:
            item_tree.selection_set(selected)
            if retained:
                item_tree.focus(selected)
                item_tree.see(selected)

    def on_item_selected(*_args) -> None:
        item = selected_item()
        if item is not None:
            progress_var.set(f"{float(item.get('progressSeconds') or 0):.0f}")

    item_tree.bind("<<TreeviewSelect>>", on_item_selected)
    course_list.bind("<<ListboxSelect>>", refresh_items)

    def refresh_courses(select_course_id: str | None = None) -> None:
        previous = select_course_id or str((selected_course() or {}).get("id") or "")
        courses[:] = api.courses(limit=500).get("courses", [])
        course_list.delete(0, "end")
        selected_index = 0
        for index, course in enumerate(courses):
            course_list.insert("end", f"{course.get('name')} · {course.get('itemCount', 0)} 项")
            if previous and str(course.get("id") or "") == previous:
                selected_index = index
        if courses:
            course_list.selection_set(selected_index)
            course_list.see(selected_index)
        refresh_items()

    def create() -> None:
        try:
            name = course_name.get().strip() or "新课程"
            manual_provider = provider_var.get()
            if manual_provider == "auto":
                manual_provider = "generic"
            api.create_course(
                {
                    "name": name,
                    "sourceUrl": source_url.get(),
                    "provider": manual_provider or "generic",
                }
            )
            status.set("空课程已创建")
            refresh_courses()
        except Exception as exc:  # noqa: BLE001
            status.set(f"失败：{exc}")

    def save_progress(completed: bool = False) -> None:
        item = selected_item()
        if not item:
            return
        course=selected_course()
        try:
            api.set_progress(
                item["id"],
                {"progressSeconds": float(progress_var.get() or 0), "completed": completed},
            )
            status.set("进度已保存")
            # A successful save must not silently redirect the next note
            # to the first lecture. Only restore identity for this course.
            refresh_items(retain_course_id=str((course or {}).get("id") or ""),retain_item_id=str(item["id"]))
        except Exception as exc:  # noqa: BLE001
            status.set(f"失败：{exc}")

    def add_note() -> None:
        item = selected_item()
        if not item:
            return
        try:
            api.create_note(
                item["id"],
                {"timestampSeconds": float(progress_var.get() or 0), "body": note_var.get()},
            )
            status.set("笔记已保存")
            note_var.set("")
        except Exception as exc:  # noqa: BLE001
            status.set(f"失败：{exc}")

    poll_after_id: str | None = None

    def set_download_controls(running: bool, *, sync_failed: bool = False) -> None:
        if running:
            download_button.state(["disabled"])
            cancel_button.state(["!disabled"])
        else:
            download_button.state(["!disabled"])
            cancel_button.state(["disabled"])
        if sync_failed:
            sync_button.state(["!disabled"])
        else:
            sync_button.state(["disabled"])

    def schedule_poll(delay: int = 750) -> None:
        nonlocal poll_after_id
        if not dialog.winfo_exists():
            return
        if poll_after_id is not None:
            try:
                dialog.after_cancel(poll_after_id)
            except tk.TclError:
                poll_after_id = None
        poll_after_id = dialog.after(delay, poll_download)

    def apply_download_status(payload: dict[str, Any]) -> None:
        job = payload.get("job") if isinstance(payload.get("job"), dict) else {}
        session = payload.get("session") if isinstance(payload.get("session"), dict) else {}
        state = str(job.get("state") or "").lower()
        sync_state = str(session.get("syncState") or "").lower()
        status.set(managed_download_status_text(payload))
        finished = managed_download_finished(payload)
        set_download_controls(
            not finished,
            sync_failed=state == "completed" and sync_state == "failed",
        )
        if finished:
            course_id = str(session.get("courseId") or getattr(window, "_learning_course_id", "") or "")
            if state == "completed" and sync_state == "synced":
                refresh_courses(course_id or None)
            return
        schedule_poll()

    def poll_download() -> None:
        nonlocal poll_after_id
        poll_after_id = None
        job_id = str(getattr(window, "_learning_course_job_id", "") or "")
        if not job_id:
            set_download_controls(False)
            return
        try:
            payload = _course_service(window, engine_module).status(job_id)
        except Exception as exc:  # noqa: BLE001
            status.set(f"状态读取失败：{exc}")
            set_download_controls(False)
            return
        apply_download_status(payload)

    def submit_managed() -> None:
        source = source_url.get().strip()
        if not source:
            status.set("请输入课程 URL")
            return
        try:
            service = _course_service(window, engine_module)
        except Exception as exc:  # noqa: BLE001
            status.set(f"课程下载服务启动失败：{exc}")
            set_download_controls(False)
            return
        set_download_controls(True)
        status.set("正在提交课程下载…")
        provider = provider_var.get()
        browser = browser_var.get()
        include_subtitles = subtitles_var.get()
        requested_name = course_name.get().strip()

        def worker() -> None:
            try:
                submitted = service.submit(
                    source,
                    provider=provider,
                    browser=browser,
                    include_subtitles=include_subtitles,
                    course_name=requested_name,
                )
            except Exception as exc:  # noqa: BLE001
                error_text = str(exc)

                def failed() -> None:
                    try:
                        exists = bool(dialog.winfo_exists())
                    except tk.TclError:
                        exists = False
                    if exists:
                        status.set(f"提交失败：{error_text}")
                        set_download_controls(False)

                try:
                    window.ui(failed)
                except tk.TclError:
                    return
                return

            def accepted() -> None:
                try:
                    exists = bool(dialog.winfo_exists())
                except tk.TclError:
                    exists = False
                if not exists:
                    return
                job = submitted.get("job") if isinstance(submitted.get("job"), dict) else {}
                course = submitted.get("course") if isinstance(submitted.get("course"), dict) else {}
                window._learning_course_job_id = str(job.get("id") or "")
                window._learning_course_id = str(course.get("id") or "")
                apply_download_status(submitted)
                refresh_courses(window._learning_course_id or None)

            try:
                window.ui(accepted)
            except tk.TclError:
                return

        threading.Thread(target=worker, daemon=True, name="galaxy-course-submit").start()

    def cancel_managed() -> None:
        job_id = str(getattr(window, "_learning_course_job_id", "") or "")
        if not job_id:
            return
        try:
            payload = _course_service(window, engine_module).cancel(job_id)
            apply_download_status(payload)
        except Exception as exc:  # noqa: BLE001
            status.set(f"取消失败：{exc}")

    def retry_sync() -> None:
        job_id = str(getattr(window, "_learning_course_job_id", "") or "")
        if not job_id:
            return
        try:
            payload = _course_service(window, engine_module).sync_now(job_id)
            apply_download_status(payload)
        except Exception as exc:  # noqa: BLE001
            status.set(f"同步失败：{exc}")

    # Allocate fixed edit/actions from the bottom before the expanding
    # lesson pane. Wrap the same native buttons at their measured sizes,
    # never shrink fonts or leave controls hidden in a too-short dialog.
    actions=tk.Frame(courses_tab,bg=ui.PANEL)
    actions.pack(side="bottom",fill="x",pady=(10,0))
    edit.pack(side="bottom",fill="x",pady=(10,0))
    columns.pack(fill="both",expand=True,pady=(12,0))
    status_label=ui._label(actions,variable=status,size=8,color=ui.MUTED,
                          anchor="w",justify="left",wraplength=250)
    status_metrics=tkfont.Font(master=dialog,font=status_label.cget("font"))
    download_button=ui.ActionButton(actions,text="下载课程",command=submit_managed,kind="secondary",compact=True)
    cancel_button=ui.ActionButton(actions,text="取消下载",command=cancel_managed,kind="ghost",compact=True)
    sync_button=ui.ActionButton(actions,text="重试同步",command=retry_sync,kind="ghost",compact=True)
    create_button=ui.ActionButton(actions,text="创建空课程",command=create,kind="ghost",compact=True)
    note_button=ui.ActionButton(actions,text="保存笔记",command=add_note,kind="ghost",compact=True)
    complete_button=ui.ActionButton(actions,text="标记完成",command=lambda:save_progress(True),kind="ghost",compact=True)
    progress_button=ui.ActionButton(actions,text="保存进度",command=lambda:save_progress(False),kind="ghost",compact=True)
    buttons=(download_button,cancel_button,sync_button,create_button,note_button,complete_button,progress_button)
    action_signature=None

    def fit_course_actions(_event=None):
        nonlocal action_signature
        width=actions.winfo_width()
        if width<=1:
            return
        sizes=tuple((button.winfo_reqwidth(),button.winfo_reqheight()) for button in buttons)
        signature=(width,sizes,status.get())
        if signature==action_signature:
            return
        action_signature=signature
        gap=6
        reserved=max(140,status_metrics.measure("进度已保存")+12)
        rows=[[]]
        used=0
        for button,(bw,bh) in zip(buttons,sizes):
            budget=width-reserved if len(rows)==1 else width
            if used+bw>budget and (rows[-1] or len(rows)==1):
                rows.append([])
                used=0
            rows[-1].append((button,bw,bh))
            used+=bw+gap
        status_width=max(1,width-sum(bw+gap for _,bw,_ in rows[0]))
        status_label.configure(wraplength=max(1,status_width-4))
        y=0
        for index,row in enumerate(rows):
            height=max([bh for _,_,bh in row]+([status_label.winfo_reqheight()] if index==0 else [1]))
            if index==0:
                status_label.place(x=0,y=y,width=status_width,height=height)
            x=width
            for button,bw,bh in row:
                x-=bw
                button.place(x=x,y=y+(height-bh)//2,width=bw,height=bh)
                x-=gap
            y+=height+gap
        actions.configure(height=max(1,y-gap))

    actions.bind("<Configure>",fit_course_actions,add="+")
    feedback_after=None
    def apply_course_feedback():
        nonlocal feedback_after
        feedback_after=None
        if actions.winfo_exists():
            fit_course_actions()
    def schedule_course_feedback(*_args):
        nonlocal feedback_after
        # Let Tk settle the label's new requested size, once per turn.
        if feedback_after is None and actions.winfo_exists():
            feedback_after=actions.after_idle(apply_course_feedback)
    def dispose_course_feedback(event):
        nonlocal feedback_after
        if event.widget is actions and feedback_after is not None:
            actions.after_cancel(feedback_after)
            feedback_after=None
    actions.bind("<Destroy>",dispose_course_feedback,add="+")
    status.trace_add("write",schedule_course_feedback)
    compact_course=None
    def fit_course_page(event):
        nonlocal compact_course
        if event.widget is not courses_tab:
            return
        compact=dialog.winfo_height()<700 and float(dialog.tk.call("tk","scaling"))>1.8
        if compact==compact_course:
            return
        compact_course=compact
        courses_tab.configure(padx=12 if compact else 14,pady=6 if compact else 14)
        gap=4 if compact else 10
        managed_row.pack_configure(pady=(4 if compact else 8,0))
        actions.pack_configure(pady=(gap,0))
        edit.pack_configure(pady=(gap,0))
        columns.pack_configure(pady=(4 if compact else 12,0))
    courses_tab.bind("<Configure>",fit_course_page,add="+")
    set_download_controls(False)

    front_var = tk.StringVar()
    back_var = tk.StringVar()
    rating_var = tk.StringVar(value="good")
    cards_status = tk.StringVar(value="就绪")
    card_list = tk.Listbox(
        cards_tab,
        bg=ui.BG,
        fg=ui.TEXT,
        selectbackground=ui.COLOR["selection_fill"],
        selectforeground=ui.COLOR["selection_text"],
        relief="flat",
        highlightthickness=1,
        highlightbackground=ui.BORDER,
    )
    card_list.pack(fill="both", expand=True)
    cards: list[dict] = []
    form = tk.Frame(cards_tab, bg=ui.PANEL)
    form.pack(fill="x", pady=(10, 0))
    for label, var in (("正面", front_var), ("背面", back_var)):
        ui._label(form, label, size=7, color=ui.MUTED).pack(side="left")
        tk.Entry(
            form,
            textvariable=var,
            bg=ui.BG,
            fg=ui.TEXT,
            insertbackground=ui.TEXT,
            relief="flat",
            highlightthickness=1,
            highlightbackground=ui.BORDER,
        ).pack(side="left", padx=(6, 10), fill="x", expand=True)
    ttk.Combobox(
        form,
        textvariable=rating_var,
        values=("again", "hard", "good", "easy"),
        state="readonly",
        width=8,
    ).pack(side="left")

    def selected_card():
        selection = card_list.curselection()
        return cards[selection[0]] if selection else None

    def refresh_cards() -> None:
        cards[:] = api.flashcards(due_only=False, limit=1000).get("flashcards", [])
        card_list.delete(0, "end")
        for card in cards:
            card_list.insert("end", f"{card.get('front')} → {card.get('back')} · due {card.get('dueAt', '')}")
        if cards:
            card_list.selection_set(0)

    def create_card() -> None:
        try:
            api.create_flashcard({"front": front_var.get(), "back": back_var.get()})
            cards_status.set("已创建")
            refresh_cards()
        except Exception as exc:  # noqa: BLE001
            cards_status.set(f"失败：{exc}")

    def review() -> None:
        card = selected_card()
        if not card:
            return
        try:
            api.review_flashcard(card["id"], {"rating": rating_var.get()})
            cards_status.set("复习结果已记录")
            refresh_cards()
        except Exception as exc:  # noqa: BLE001
            cards_status.set(f"失败：{exc}")

    card_actions = tk.Frame(cards_tab, bg=ui.PANEL)
    card_actions.pack(fill="x", pady=(10, 0))
    ui._label(card_actions, variable=cards_status, size=8, color=ui.MUTED).pack(side="left")
    ui.ActionButton(
        card_actions,
        text="创建卡片",
        command=create_card,
        kind="secondary",
        compact=True,
    ).pack(side="right")
    ui.ActionButton(
        card_actions,
        text="记录复习",
        command=review,
        kind="ghost",
        compact=True,
    ).pack(side="right", padx=(0, 6))

    def close() -> None:
        nonlocal poll_after_id
        if poll_after_id is not None:
            try:
                dialog.after_cancel(poll_after_id)
            except tk.TclError:
                poll_after_id = None
            poll_after_id = None
        window._learning_workspace_window = None
        dialog.destroy()

    dialog.protocol("WM_DELETE_WINDOW", close)
    refresh_courses()
    refresh_cards()
    if getattr(window, "_learning_course_job_id", None):
        schedule_poll(50)


def _add_learning_entry(window, engine_module) -> None:
    panel = getattr(window, "_advanced_panel", None)
    if panel is None or getattr(window, "_galaxy_learning_entry_built", False):
        return
    card = tk.Frame(panel, bg=ui.PANEL_2)
    card.pack(fill="x", pady=(10, 0))
    ui._divider(card, bg=ui.PANEL_2).pack(fill="x", pady=(0, 9))
    text = tk.Frame(card, bg=ui.PANEL_2)
    text.pack(side="left", fill="x", expand=True)
    ui._label(text, "课程 / 学习", size=8, weight="bold", bg=ui.PANEL_2).pack(anchor="w")
    ui._label(
        text,
        "授权课程下载 · 章节课时 · 时间戳笔记 · 进度 · Spaced Repetition",
        size=7,
        color=ui.SUBTLE,
        bg=ui.PANEL_2,
    ).pack(anchor="w", pady=(2, 0))
    ui.ActionButton(
        card,
        text="打开学习中心",
        command=lambda: _show_learning(window, engine_module),
        kind="secondary",
        compact=True,
    ).pack(side="right")
    window._galaxy_learning_entry_built = True


def install_desktop_learning(engine_module):
    cls = engine_module.EngineWindow
    if getattr(cls, "_galaxy_desktop_learning_installed", False):
        return cls
    install_before_close_support(cls)
    register_after_build_ui_hook(
        cls,
        "desktop-learning",
        lambda window: _add_learning_entry(window, engine_module),
        order=55,
    )
    register_before_close_hook(cls, "desktop-learning", _close_learning_service, order=55)
    cls._galaxy_desktop_learning_installed = True
    return cls


def run_desktop_learning_self_test() -> None:
    assert callable(HeadlessLearningApi)
    rows = build_course_tree_rows(
        [
            {"id": "s1", "title": "第二章", "position": 2},
            {"id": "s0", "title": "第一章", "position": 1},
        ],
        [
            {"id": "i2", "sectionId": "s1", "title": "2.1", "providerPosition": 1},
            {"id": "i1", "sectionId": "s0", "title": "1.1", "providerPosition": 1},
        ],
    )
    assert [row["title"] for row in rows] == ["第一章", "1.1", "第二章", "2.1"]
    assert managed_download_finished(
        {"job": {"state": "completed"}, "session": {"syncState": "synced"}}
    )
