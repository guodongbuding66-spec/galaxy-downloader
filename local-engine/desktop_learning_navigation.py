from __future__ import annotations

import re
import tkinter as tk
import tkinter.font as tkfont
from tkinter import ttk
from typing import Any

import desktop_ui as ui
from desktop_course_resume import launch_desktop_course_resume

_SUBTITLE_KIND_LABELS = {"manual": "人工", "automatic": "自动"}
_SUBTITLE_LANGUAGE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,31}$")
_ITEM_ID_RE = re.compile(r"^[a-f0-9]{32}$")


def _safe_index(value: object, fallback: int = 10**9) -> int:
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return fallback
    return parsed if parsed >= 0 else fallback


def _safe_progress(value: object) -> float:
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return 0.0
    return max(0.0, parsed)


def subtitle_tracks_text(item: dict[str, Any]) -> str:
    """Render only bounded public subtitle language/kind metadata."""
    tracks = item.get("subtitleTracks")
    if not isinstance(tracks, list):
        return "—"
    labels: list[str] = []
    seen: set[tuple[str, str]] = set()
    for track in tracks[:64]:
        if not isinstance(track, dict):
            continue
        language = str(track.get("language") or "").strip()
        kind = str(track.get("kind") or "").strip().lower()
        if not _SUBTITLE_LANGUAGE_RE.fullmatch(language) or kind not in _SUBTITLE_KIND_LABELS:
            continue
        key = (language, kind)
        if key in seen:
            continue
        seen.add(key)
        labels.append(f"{language} {_SUBTITLE_KIND_LABELS[kind]}")
    return " · ".join(labels) if labels else "—"


def section_display_text(section: dict[str, Any], fallback_index: int) -> str:
    title = str(section.get("title") or f"章节 {fallback_index + 1}")
    total = _safe_index(section.get("itemCount"), 0)
    completed = min(_safe_index(section.get("completedCount"), 0), total)
    return f"{title} · {completed}/{total}" if total else title


def navigation_target(item: dict[str, Any], direction: str) -> str:
    field = {"previous": "previousItemId", "next": "nextItemId"}.get(direction)
    if field is None:
        return ""
    target = str(item.get(field) or "").strip().lower()
    return target if _ITEM_ID_RE.fullmatch(target) else ""


def _item_sort_key(item: dict[str, Any]) -> tuple[int, str]:
    return (_safe_index(item.get("courseItemIndex")), str(item.get("id") or ""))


def resume_action_text(result: dict[str, Any]) -> str:
    """Render a path-safe Desktop status from the shared Resume contract."""
    resume = result.get("resume") if isinstance(result.get("resume"), dict) else {}
    state = str(resume.get("state") or "empty")
    item = resume.get("item") if isinstance(resume.get("item"), dict) else {}
    # The indexed library and structured course permit canonical titles
    # up to 300 characters. Bound only the visual projection, not the
    # legal terminal part exposed by the complete-feedback dialog.
    title = str(item.get("title") or "课时").strip()[:300] or "课时"
    if result.get("opened"):
        # A browser launcher receipt confirms the request, not decoding or
        # playback. The generated course page starts paused at this position.
        seconds = _safe_progress(resume.get("progressSeconds")) if state == "resume" else 0.0
        return f"已请求打开课程播放器（从 {seconds:.0f} 秒位置，待手动播放）：{title}"
    if state == "completed":
        return "课程已完成"
    if state == "empty":
        return "没有可播放的本地课时"
    return "未能打开课程播放器"


def bounded_resume_feedback(value: str, width: int, measure) -> tuple[str,bool]:
    """Keep a receipt readable within two lines, with explicit disclosure."""
    from desktop_native_v17 import _status_clusters, _status_fit_count, _status_fits_two_lines
    if _status_fits_two_lines(value,width,measure):
        return value,False
    marker="… 查看完整反馈"
    if measure(marker)>width:
        marker="查看全文" if measure("查看全文")<=width else "…"
    clusters=_status_clusters(" ".join(value.split()))
    first_count=min(_status_fit_count(clusters,width,measure),max(0,len(clusters)-1))
    first="".join(clusters[:first_count]).rstrip()
    remainder=clusters[first_count:]
    tail_count=_status_fit_count(remainder,max(0,width-measure(marker)),measure)
    tail="".join(remainder[:tail_count]).rstrip()
    while tail and measure(tail+marker)>width:
        tail_count-=1
        tail="".join(remainder[:tail_count]).rstrip()
    second=tail+marker
    return (first+"\n"+second if first else second),True


def build_navigation_tab(notebook, api) -> None:
    tab = tk.Frame(notebook, bg=ui.PANEL, padx=14, pady=14)
    notebook.add(tab, text="导航 / 字幕")

    header = tk.Frame(tab, bg=ui.PANEL)
    header.pack(fill="x")
    navigation_title=ui._label(header, "章节导航与字幕", size=10, weight="bold")
    navigation_title.pack(anchor="w")
    intro_full = "快速跳转章节和课时；仅展示字幕语言与人工/自动类型，不保存或显示签名字幕 URL。"
    intro_compact = "章节课时跳转 · 字幕语言/人工自动类型 · 不保存或显示签名 URL"
    intro = ui._label(header, intro_full, size=7, color=ui.MUTED, anchor="w",
                      justify="left", wraplength=800)
    intro.pack(fill="x", pady=(2, 0))
    intro_metrics = tkfont.Font(master=tab, font=intro.cget("font"))

    def fit_intro(event):
        width=max(1,event.width-4)
        wanted=intro_full if intro_metrics.measure(intro_full)<=width else intro_compact
        if intro.cget("text")!=wanted:
            intro.configure(text=wanted)
        if intro.winfo_pixels(intro.cget("wraplength"))!=width:
            intro.configure(wraplength=width)

    intro.bind("<Configure>",fit_intro,add="+")

    # Local styles: the rest of the application keeps its existing theme.
    style=ttk.Style(tab)
    combo_style="Galaxy.LearningNav.TCombobox"
    style.configure(combo_style,font=ui.font("body"),fieldbackground=ui.PANEL_3,background=ui.PANEL_2,
                    foreground=ui.TEXT,arrowcolor=ui.MUTED,bordercolor=ui.BORDER,padding=(8,4))
    style.map(combo_style,fieldbackground=[("readonly",ui.PANEL_3),("disabled",ui.PANEL_2)],
              foreground=[("readonly",ui.TEXT),("disabled",ui.SUBTLE)],
              selectbackground=[("readonly",ui.PANEL_3)],selectforeground=[("readonly",ui.TEXT)],
              bordercolor=[("focus",ui.FOCUS)])
    filters=tk.Frame(tab,bg=ui.PANEL)
    filters.pack(fill="x",pady=(12,0))
    filters.grid_columnconfigure(1,weight=1,uniform="learning-filter")
    filters.grid_columnconfigure(3,weight=1,uniform="learning-filter")
    ui._label(filters,"课程",size=7,color=ui.MUTED).grid(row=0,column=0)
    course_var=tk.StringVar()
    course_combo=ttk.Combobox(filters,textvariable=course_var,state="readonly",width=1,style=combo_style)
    course_combo.grid(row=0,column=1,sticky="ew",padx=(6,14))
    ui._label(filters,"章节",size=7,color=ui.MUTED).grid(row=0,column=2)
    section_var=tk.StringVar()
    section_combo=ttk.Combobox(filters,textvariable=section_var,state="readonly",width=1,style=combo_style)
    section_combo.grid(row=0,column=3,sticky="ew",padx=(6,0))

    def style_popup(combo):
        # Tk's actual dropdown is a Tcl-owned listbox. Theme only this
        # control's popup where available, not other dropdowns in the app.
        try:
            popup=combo.tk.call("ttk::combobox::PopdownWindow",str(combo))
            def children(path):
                for child in combo.tk.splitlist(combo.tk.call("winfo","children",path)):
                    yield child
                    yield from children(child)
            for child in children(popup):
                if combo.tk.call("winfo","class",child)=="Listbox":
                    combo.tk.call(child,"configure","-background",ui.PANEL_3,"-foreground",ui.TEXT,
                                  "-selectbackground",ui.COLOR["selection_fill"],
                                  "-selectforeground",ui.COLOR["selection_text"])
        except tk.TclError:
            pass

    course_combo.configure(postcommand=lambda:style_popup(course_combo))
    section_combo.configure(postcommand=lambda:style_popup(section_combo))

    tree_style="Galaxy.LearningNav.Treeview"
    row_metrics=tkfont.Font(master=tab,font=ui.font("body"))
    style.configure(tree_style,font=ui.font("body"),rowheight=max(30,row_metrics.metrics("linespace")+8),
                    background=ui.PANEL_3,fieldbackground=ui.PANEL_3,foreground=ui.TEXT,bordercolor=ui.BORDER)
    # The neutral dark selection token can equal this tree's elevated
    # surface. Use the existing accent/dark-text contrast pair locally in
    # that case; preserve light's established selection colors. Selection
    # remains legible when another control has keyboard focus.
    selection_fill=ui.COLOR["selection_fill"]
    selection_text=ui.COLOR["selection_text"]
    if selection_fill==ui.PANEL_3:
        selection_fill,selection_text=ui.ACCENT,ui.BG
    style.map(tree_style,background=[("selected",selection_fill)],
              foreground=[("selected",selection_text)])
    style.configure(tree_style+".Heading",font=ui.font("body_sm",bold=True),background=ui.PANEL_2,
                    foreground=ui.TEXT,bordercolor=ui.BORDER,padding=(6,4))
    style.map(tree_style+".Heading",background=[("active",ui.PANEL_3)],foreground=[("active",ui.TEXT)])
    table=tk.Frame(tab,bg=ui.PANEL)
    table.grid_rowconfigure(0,weight=1)
    table.grid_columnconfigure(0,weight=1)
    tree=ttk.Treeview(table,columns=("progress","subtitles"),show="tree headings",selectmode="browse",style=tree_style)
    tree.heading("#0",text="章节 / 课时",anchor="w")
    tree.heading("progress",text="进度")
    tree.heading("subtitles",text="字幕",anchor="w")
    tree.column("#0",width=430,minwidth=220,stretch=True)
    progress_width=max(100,row_metrics.measure("✓ 已完成")+20)
    tree.column("progress",width=progress_width,minwidth=progress_width,anchor="center",stretch=False)
    tree.column("subtitles",width=260,minwidth=160,stretch=True)
    vertical=ttk.Scrollbar(table,orient="vertical",command=tree.yview,style="Galaxy.Vertical.TScrollbar")
    scroll_style="Galaxy.LearningNav.Horizontal.TScrollbar"
    style.configure(scroll_style,troughcolor=ui.PANEL,background=ui.COLOR["scroll_thumb"],
                    arrowcolor=ui.TEXT,bordercolor=ui.BORDER,arrowsize=12)
    horizontal=ttk.Scrollbar(table,orient="horizontal",command=tree.xview,style=scroll_style)

    def horizontal_changed(first,last):
        horizontal.set(first,last)
        needed=float(first)>0 or float(last)<1
        if needed and not horizontal.winfo_manager():
            horizontal.grid(row=1,column=0,sticky="ew")
        elif not needed and horizontal.winfo_manager():
            horizontal.grid_remove()

    tree.configure(yscrollcommand=vertical.set,xscrollcommand=horizontal_changed)
    tree.grid(row=0,column=0,sticky="nsew")
    vertical.grid(row=0,column=1,sticky="ns")

    status = tk.StringVar(value="选择课程查看章节")
    courses: list[dict[str, Any]] = []
    course_labels: dict[str, str] = {}
    sections_by_label: dict[str, str] = {}
    section_label_by_key: dict[str, str] = {}
    item_by_tree_id: dict[str, dict[str, Any]] = {}
    tree_id_by_item_id: dict[str, str] = {}

    def selected_course() -> dict[str, Any] | None:
        course_id = course_labels.get(course_var.get(), "")
        return next((course for course in courses if str(course.get("id") or "") == course_id), None)

    def selected_item() -> dict[str, Any] | None:
        selection = tree.selection()
        return item_by_tree_id.get(selection[0]) if selection else None

    def select_item_id(item_id: str) -> None:
        iid = tree_id_by_item_id.get(item_id, "")
        if iid:
            tree.selection_set(iid)
            tree.focus(iid)
            tree.see(iid)

    def update_controls(*_args) -> None:
        item = selected_item()
        previous_button.state(["!disabled"] if item and navigation_target(item, "previous") else ["disabled"])
        next_button.state(["!disabled"] if item and navigation_target(item, "next") else ["disabled"])
        resume_button.state(["!disabled"] if selected_course() else ["disabled"])
        selection = tree.selection()
        if selection:
            selected_key=selection[0]
            section_key=selected_key if selected_key in section_label_by_key else tree.parent(selected_key)
            label=section_label_by_key.get(section_key,"")
            if label:
                section_var.set(label)

    def insert_item(parent: str, item: dict[str, Any]) -> None:
        item_id = str(item.get("id") or "").strip().lower()
        if not _ITEM_ID_RE.fullmatch(item_id):
            return
        iid = f"item:{item_id}"
        progress = "✓ 已完成" if item.get("completed") else f"{_safe_progress(item.get('progressSeconds')):.0f}s"
        tree.insert(
            parent,
            "end",
            iid=iid,
            text=str(item.get("title") or item.get("fileName") or "未命名课时"),
            values=(progress, subtitle_tracks_text(item)),
        )
        item_by_tree_id[iid] = item
        tree_id_by_item_id[item_id] = iid

    def clear_navigation() -> None:
        # A failed course read is not a successful render of an empty course,
        # and must not retain navigable rows from any earlier read.
        children = tree.get_children()
        if children:
            tree.delete(*children)
        tree.focus("")
        item_by_tree_id.clear()
        tree_id_by_item_id.clear()
        sections_by_label.clear()
        section_label_by_key.clear()
        section_combo["values"] = ()
        section_var.set("")
        section_combo.state(["disabled"])

    def render_course(payload: dict[str, Any], *, retained_item_id="", retained_cursor_id="",
                      retained_section_key="",retained_cursor_section="") -> None:
        clear_navigation()
        sections = payload.get("sections") if isinstance(payload.get("sections"), list) else []
        items = payload.get("items") if isinstance(payload.get("items"), list) else []
        items_by_section: dict[str, list[dict[str, Any]]] = {}
        for item in items:
            if isinstance(item, dict):
                items_by_section.setdefault(str(item.get("sectionId") or ""), []).append(item)

        section_labels: list[str] = []
        valid_section_count = 0
        for index, section in enumerate(sections):
            if not isinstance(section, dict):
                continue
            valid_section_count += 1
            section_id = str(section.get("id") or "")
            key = f"section:{section_id or index}"
            label = section_display_text(section, index)
            choice = f"{len(section_labels) + 1}. {label}"
            sections_by_label[choice] = key
            section_label_by_key[key] = choice
            section_labels.append(choice)
            tree.insert("", "end", iid=key, text=label, values=("", ""), open=True)
            for item in sorted(items_by_section.pop(section_id, []), key=_item_sort_key):
                insert_item(key, item)

        remaining = sorted([item for rows in items_by_section.values() for item in rows], key=_item_sort_key)
        if remaining:
            key = "section:unsectioned"
            choice = f"{len(section_labels) + 1}. 未分组课时"
            sections_by_label[choice] = key
            section_label_by_key[key] = choice
            section_labels.append(choice)
            tree.insert("", "end", iid=key, text="未分组课时", values=("", ""), open=True)
            for item in remaining:
                insert_item(key, item)

        section_combo["values"] = section_labels
        section_var.set(section_labels[0] if section_labels else "")
        if section_labels:
            section_combo.state(["!disabled", "readonly"])
        first = next(iter(item_by_tree_id), "")
        # Only an explicit same-course resume refresh supplies these IDs.
        # Restore logical identity before the first selection is applied,
        # never reselect a different row merely because its slot was reused.
        def retained_row(item_id,section_key):
            return tree_id_by_item_id.get(item_id) or (section_key if section_key in section_label_by_key else None)
        retained = retained_row(retained_item_id,retained_section_key)
        selected = retained or first
        if selected:
            tree.selection_set(selected)
            cursor = retained_row(retained_cursor_id,retained_cursor_section) if retained else None
            tree.focus(cursor or selected)
            tree.see(selected)
        status.set(f"{valid_section_count} 个章节 · {len(item_by_tree_id)} 个课时")
        update_controls()

    def refresh_course(*_args, retained_course_id="", retained_item_id="", retained_cursor_id="",
                       retained_section_key="",retained_cursor_section="") -> bool:
        course = selected_course()
        if course is None:
            render_course({"sections": [], "items": []})
            return True
        try:
            payload = api.items(course["id"], limit=5000)
        except Exception:  # noqa: BLE001
            clear_navigation()
            update_controls()
            status.set("课程导航读取失败")
            return False
        if str(course.get("id") or "") == retained_course_id:
            render_course(payload, retained_item_id=retained_item_id, retained_cursor_id=retained_cursor_id,
                          retained_section_key=retained_section_key,retained_cursor_section=retained_cursor_section)
        else:
            render_course(payload)
        return True

    def refresh_courses() -> None:
        previous_id = str((selected_course() or {}).get("id") or "")
        try:
            courses[:] = api.courses(limit=500).get("courses", [])
        except Exception:  # noqa: BLE001
            status.set("课程读取失败")
            return
        course_labels.clear()
        values: list[str] = []
        selected_label = ""
        for index, course in enumerate(courses):
            label = f"{index + 1}. {str(course.get('name') or '未命名课程')}"
            course_labels[label] = str(course.get("id") or "")
            values.append(label)
            if previous_id and course_labels[label] == previous_id:
                selected_label = label
        course_combo["values"] = values
        course_var.set(selected_label or values[0] if values else "")
        refresh_course()

    def jump_section(*_args) -> None:
        key = sections_by_label.get(section_var.get(), "")
        if not key:
            return
        children = tree.get_children(key)
        target = children[0] if children else key
        tree.selection_set(target)
        tree.focus(target)
        tree.see(target)
        update_controls()

    def move(direction: str) -> None:
        item = selected_item()
        target = navigation_target(item, direction) if item else ""
        if target:
            select_item_id(target)
            update_controls()

    def resume_course() -> None:
        course = selected_course()
        if course is None:
            status.set("请选择课程")
            return
        current_item = selected_item()
        cursor_key = tree.focus()
        current_cursor = item_by_tree_id.get(cursor_key)
        selection = tree.selection()
        selected_key = selection[0] if selection else ""
        retained_item_id = str((current_item or {}).get("id") or "")
        retained_cursor_id = str((current_cursor or {}).get("id") or "")
        retained_section_key = selected_key if selected_key in section_label_by_key else ""
        retained_cursor_section = cursor_key if cursor_key in section_label_by_key else ""
        retained_course_id = str(course.get("id") or "")
        try:
            result = launch_desktop_course_resume(api, course["id"])
        except Exception:  # noqa: BLE001
            status.set("续播失败")
            return
        # Refreshing the navigation also writes the row-count status.
        # Present the launcher receipt afterwards, not a transient message
        # that the same synchronous click immediately overwrites.
        feedback = resume_action_text(result)
        refreshed = refresh_course(retained_course_id=retained_course_id, retained_item_id=retained_item_id,
                                   retained_cursor_id=retained_cursor_id,retained_section_key=retained_section_key,
                                   retained_cursor_section=retained_cursor_section)
        # On a failed refresh, the visible message must begin with the
        # navigation failure even when a long launcher receipt is projected.
        status.set(feedback if refreshed else "课程导航刷新失败 · " + feedback)

    # Reserve the footer before packing the expanding table. A high-DPI
    # short dialog must never give the table all available height and unmap
    # the only playback/navigation controls.
    actions=tk.Frame(tab,bg=ui.PANEL)
    actions.pack(side="bottom",fill="x",pady=(10,0))
    actions.grid_columnconfigure(0,weight=1)
    feedback_view=tk.StringVar(value=status.get())
    feedback_label=ui._label(actions,variable=feedback_view,size=8,color=ui.MUTED,
                             anchor="w",justify="left",wraplength=320,takefocus=False,
                             highlightthickness=1,highlightbackground=ui.PANEL,highlightcolor=ui.FOCUS)
    resume_button=ui.ActionButton(actions,text="继续学习",command=resume_course,kind="secondary",compact=True)
    next_button=ui.ActionButton(actions,text="下一课 →",command=lambda:move("next"),kind="ghost",compact=True)
    previous_button=ui.ActionButton(actions,text="← 上一课",command=lambda:move("previous"),kind="ghost",compact=True)
    refresh_button=ui.ActionButton(actions,text="刷新",command=refresh_courses,kind="ghost",compact=True)
    buttons=(refresh_button,previous_button,next_button,resume_button)
    for index,button in enumerate(buttons,1):
        button.grid(row=0,column=index,padx=(6,0),sticky="e")
    feedback_label.grid(row=0,column=0,sticky="ew")
    table.pack(fill="both",expand=True,pady=(12,0))
    feedback_metrics=tkfont.Font(master=tab,font=feedback_label.cget("font"))
    split_footer=None
    feedback_truncated=False
    detail_window=None
    detail_text=None

    def measure_feedback(value):
        measured=feedback_metrics.measure(value)
        return measured if not value or 0<measured<=max(64,len(value)*feedback_metrics.metrics("linespace")*4) else float("inf")

    def update_feedback():
        nonlocal feedback_truncated
        width=feedback_label.winfo_width()
        if width<=1:
            width=320
        inset=2*sum(feedback_label.winfo_pixels(feedback_label.cget(option))
                    for option in ("padx","bd","highlightthickness"))+4
        available=max(1,width-inset)
        shown,truncated=bounded_resume_feedback(status.get(),available,measure_feedback)
        if feedback_label.winfo_pixels(feedback_label.cget("wraplength"))!=available:
            feedback_label.configure(wraplength=available)
        if feedback_view.get()!=shown:
            feedback_view.set(shown)
        if truncated!=feedback_truncated:
            feedback_truncated=truncated
            feedback_label.configure(takefocus=truncated,cursor="hand2" if truncated else "",
                                     fg=ui.CYAN if truncated else ui.MUTED)

    def layout_feedback(event=None):
        nonlocal split_footer
        width=actions.winfo_width()
        if width<=1:
            return
        remaining=width-sum(button.winfo_reqwidth()+6 for button in buttons)-6
        # Use a second, full-width feedback row only when sharing the
        # button row cannot contain the current receipt in two lines.
        split=remaining<measure_feedback("查看完整反馈")+16 or bounded_resume_feedback(
            status.get(),max(1,remaining),measure_feedback)[1]
        if split!=split_footer:
            split_footer=split
            feedback_label.grid_configure(row=1 if split else 0,column=0,
                                          columnspan=5 if split else 1,sticky="ew",
                                          pady=(4,0) if split else 0)
        update_feedback()

    def show_complete_feedback(_event=None):
        nonlocal detail_window,detail_text
        if not feedback_truncated:
            return
        wanted=status.get()
        if detail_window is not None and detail_window.winfo_exists():
            detail_window.deiconify()
            detail_window.lift()
        else:
            owner=tab.winfo_toplevel()
            detail_window=tk.Toplevel(owner)
            detail_window.title("完整课程播放反馈")
            detail_window.transient(owner)
            detail_window.configure(bg=ui.BG)
            w=min(640,owner.winfo_screenwidth()-30)
            h=min(340,owner.winfo_screenheight()-60)
            x=max(0,min(owner.winfo_rootx()+20,owner.winfo_screenwidth()-w))
            y=max(0,min(owner.winfo_rooty()+20,owner.winfo_screenheight()-h))
            detail_window.geometry(f"{w}x{h}+{x}+{y}")
            content=tk.Frame(detail_window,bg=ui.BG,padx=14,pady=14)
            content.pack(fill="both",expand=True)
            ui._label(content,"完整课程播放反馈",size=10,weight="bold",bg=ui.BG).pack(anchor="w")
            def close_detail(_event=None):
                nonlocal detail_window,detail_text
                window=detail_window
                if window is not None and window.winfo_exists():
                    focus=str(window.tk.call("focus"))
                    path=str(window)
                    had_focus=focus==path or focus.startswith(path+".")
                    window.destroy()
                    if had_focus and feedback_label.winfo_exists() and feedback_truncated:
                        feedback_label.focus_set()
                detail_window=detail_text=None
                return "break"
            ui.ActionButton(content,text="关闭",command=close_detail,kind="secondary",compact=True).pack(
                side="bottom",anchor="e",pady=(8,0))
            pane=tk.Frame(content,bg=ui.PANEL)
            pane.pack(fill="both",expand=True,pady=(8,0))
            scroll=ttk.Scrollbar(pane,orient="vertical",style="Galaxy.Vertical.TScrollbar")
            detail_text=tk.Text(pane,wrap="word",font=ui.font("body"),bg=ui.PANEL,fg=ui.TEXT,
                                selectbackground=ui.COLOR["selection_fill"],selectforeground=ui.COLOR["selection_text"],
                                padx=10,pady=10,yscrollcommand=scroll.set,takefocus=True)
            scroll.configure(command=detail_text.yview)
            scroll.pack(side="right",fill="y")
            detail_text.pack(side="left",fill="both",expand=True)
            detail_window.protocol("WM_DELETE_WINDOW",close_detail)
            detail_window.bind("<Escape>",close_detail)
        detail_text.configure(state="normal")
        detail_text.delete("1.0","end")
        detail_text.insert("1.0",wanted)
        detail_text.configure(state="disabled")
        detail_text.focus_set()
        return "break"

    feedback_label.bind("<Button-1>",show_complete_feedback)
    feedback_label.bind("<Return>",show_complete_feedback)
    feedback_label.bind("<space>",show_complete_feedback)
    feedback_label.bind("<Configure>",lambda _event:update_feedback(),add="+")
    actions.bind("<Configure>",layout_feedback,add="+")
    status.trace_add("write",lambda *_:layout_feedback())
    compact_tab=None

    def fit_tab(event):
        nonlocal compact_tab
        if event.widget is not tab:
            return
        # Base density on the enclosing window, not the tab's resulting
        # height: removing a redundant headline must not reinsert itself.
        compact=tab.winfo_toplevel().winfo_height()<700 and float(tab.tk.call("tk","scaling"))>1.8
        if compact==compact_tab:
            return
        compact_tab=compact
        tab.configure(padx=12 if compact else 14,pady=6 if compact else 14)
        if compact:
            navigation_title.pack_forget()
        elif not navigation_title.winfo_manager():
            navigation_title.pack(before=intro,anchor="w")
        intro.pack_configure(pady=(0,0) if compact else (2,0))
        space=4 if compact else 12
        filters.pack_configure(pady=(space,0))
        table.pack_configure(pady=(space,0))
        actions.pack_configure(pady=(4 if compact else 10,0))

    tab.bind("<Configure>",fit_tab,add="+")

    course_combo.bind("<<ComboboxSelected>>", refresh_course)
    section_combo.bind("<<ComboboxSelected>>", jump_section)
    tree.bind("<<TreeviewSelect>>", update_controls)
    refresh_courses()