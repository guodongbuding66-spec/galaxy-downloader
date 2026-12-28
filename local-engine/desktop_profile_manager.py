from __future__ import annotations

import tkinter as tk
import tkinter.font as tkfont
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from typing import Any, Mapping

import desktop_ui as ui
from desktop_hooks import register_after_build_ui_hook
from download_profiles import (
    MAX_IMPORT_BYTES,
    DownloadProfileError,
    create_profile,
    delete_profile,
    duplicate_profile,
    export_profiles,
    import_profiles,
    list_profiles,
    resolve_profile,
    update_profile,
)

_AUTO_PROFILE_LABEL = "自动匹配"
_CONTAINER_VALUES = ("", "mp4", "mkv", "webm")
_BROWSER_VALUES = ("none", "edge", "chrome", "firefox", "brave")
_POST_PROCESS_VALUES = ("", "none", "remux", "convert")


def _window_exists(window: tk.Misc | None) -> bool:
    if window is None:
        return False
    try:
        return bool(window.winfo_exists())
    except tk.TclError:
        return False


def _split_patterns(value: object) -> list[str]:
    text = str(value or "")
    return [line.strip() for line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n") if line.strip()]


def _settings_summary(settings: Mapping[str, Any] | None) -> str:
    value = dict(settings or {})
    parts = [str(value.get("video") or "best")]
    container = str(value.get("container") or "").strip()
    if container:
        parts.append(container.upper())
    browser = str(value.get("browser") or "none").strip()
    if browser and browser != "none":
        parts.append(browser.title())
    directory = str(value.get("directory") or "").strip()
    if directory:
        parts.append(directory)
    return " · ".join(parts)


def _merge_editable_settings(
    base_settings: Mapping[str, Any] | None,
    *,
    video: object,
    audio: object,
    container: object,
    subtitle: object,
    archive: bool,
    browser: object,
    directory: object,
    filename: object,
    rate_limit_mib: object,
    chapters: bool,
    sponsor_block: bool,
    post_process: object,
) -> dict[str, Any]:
    base = dict(base_settings or {})
    script = dict(base.get("script") or {})
    rate_text = str(rate_limit_mib or "").strip()
    return {
        "video": str(video or "").strip(),
        "audio": str(audio or "").strip(),
        "container": str(container or "").strip(),
        "subtitle": str(subtitle or "").strip(),
        "archive": bool(archive),
        "browser": str(browser or "").strip(),
        "directory": str(directory or "").strip(),
        "filename": str(filename or "").strip(),
        "rateLimitMiB": None if not rate_text else rate_text,
        "chapters": bool(chapters),
        "sponsorBlock": bool(sponsor_block),
        "postProcess": str(post_process or "").strip(),
        # Scripts are intentionally not editable or executable in this phase.
        # Preserve imported/core state exactly while the UI manages safe fields.
        "script": script,
    }


def preview_profile_match(engine_module, url: object, *, manual_profile_id: object | None = None) -> dict[str, Any]:
    manual = manual_profile_id not in {None, ""}
    profile = resolve_profile(engine_module, url, manual_profile_id=manual_profile_id if manual else None)
    if profile is None:
        return {"matched": False, "mode": "manual" if manual else "auto", "profileId": "", "profileName": ""}
    return {
        "matched": True,
        "mode": "manual" if manual else "auto",
        "profileId": str(profile.get("id") or ""),
        "profileName": str(profile.get("name") or ""),
        "settings": dict(profile.get("settings") or {}),
        "patterns": list(profile.get("patterns") or []),
    }


def _show_profile_workspace(window, engine_module) -> None:
    existing = getattr(window, "_download_profile_window", None)
    if _window_exists(existing):
        existing.deiconify()
        existing.lift()
        return

    dialog = tk.Toplevel(window)
    window._download_profile_window = dialog
    dialog.title("Download Profiles · Galaxy Local Engine")
    screen_width, screen_height = dialog.winfo_screenwidth(), dialog.winfo_screenheight()
    dialog.geometry(f"{min(1180, max(320, screen_width-24))}x{min(780, max(320, screen_height-48))}")
    dialog.minsize(min(640, max(320, screen_width-24)), min(520, max(320, screen_height-48)))
    dialog.configure(bg=ui.BG)
    dialog.transient(window)

    shell = tk.Frame(dialog, bg=ui.BG, padx=16, pady=12)
    shell.pack(fill="both", expand=True)
    ui._label(shell, "Download Profiles", size="title", weight="bold", bg=ui.BG).pack(anchor="w")
    intro = ui._label(
        shell,
        "下载预设与 URL Pattern · 手动方案优先 · 不执行脚本。",
        size="body_sm", color=ui.MUTED, bg=ui.BG,
        justify="left", anchor="w",
    )
    intro.pack(fill="x", pady=(3, 4))

    status_var = tk.StringVar(value="正在读取 Profiles…")
    status_label = ui._label(shell, variable=status_var, size="body_sm", color=ui.MUTED, bg=ui.BG,
                             justify="left", anchor="w")
    status_label.pack(fill="x", pady=(0, 8))

    body = tk.Frame(shell, bg=ui.BG)
    body.grid_rowconfigure(0, weight=1)
    body.grid_columnconfigure(0, weight=2, uniform="profiles")
    body.grid_columnconfigure(1, weight=3, uniform="profiles")
    list_card = tk.Frame(body, bg=ui.PANEL, padx=10, pady=10, highlightthickness=1, highlightbackground=ui.BORDER)
    list_card.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
    # The existing production scrolling surface already handles local wheel,
    # keyboard focus reveal and safe teardown. Only the editor scrolls;
    # selection and the main action bar stay reachable.
    from desktop_native_v17 import _scroll_surface
    editor_outer, editor = _scroll_surface(body, bg=ui.PANEL, padding=12)
    editor_outer.configure(highlightthickness=1, highlightbackground=ui.BORDER)
    editor_outer.grid(row=0, column=1, sticky="nsew")

    list_head = tk.Frame(list_card, bg=ui.PANEL)
    list_head.pack(fill="x")
    count_var = tk.StringVar(value="尚未读取")
    list_title = ui._label(list_head, "Profiles", size="title_sm", weight="bold")
    list_count = ui._label(list_head, variable=count_var, size="body_sm", color=ui.MUTED)
    list_title.pack(side="left")
    list_count.pack(side="left", padx=(8, 0))

    style = ttk.Style(dialog)
    tree_style = "Galaxy.DownloadProfiles.Treeview"
    row_font = tkfont.Font(master=dialog, font=ui.font("body"))
    heading_font = tkfont.Font(master=dialog, font=ui.font("body_sm", bold=True))
    style.configure(tree_style, font=ui.font("body"),
                    background=ui.PANEL_3, fieldbackground=ui.PANEL_3, foreground=ui.TEXT,
                    rowheight=max(31, row_font.metrics("linespace")+8), bordercolor=ui.BORDER)
    style.configure(tree_style+".Heading", background=ui.PANEL_2, foreground=ui.TEXT,
                    relief="flat", padding=(5, 4), font=ui.font("body_sm", bold=True))
    selection_fill, selection_text = ui.COLOR["selection_fill"], ui.COLOR["selection_text"]
    if selection_fill == ui.PANEL_3:
        selection_fill, selection_text = ui.ACCENT, ui.BG
    style.map(tree_style, background=[("selected", selection_fill)], foreground=[("selected", selection_text)])
    style.map(tree_style+".Heading", background=[("active",ui.PANEL_3)], foreground=[("active",ui.TEXT)])
    horizontal_style = "Galaxy.DownloadProfiles.Horizontal.TScrollbar"
    style.configure(horizontal_style, troughcolor=ui.PANEL, background=ui.COLOR["scroll_thumb"],
                    arrowcolor=ui.TEXT, bordercolor=ui.BORDER, arrowsize=12)

    table = tk.Frame(list_card, bg=ui.PANEL)
    table.pack(fill="both", expand=True, pady=(6,0))
    table.grid_columnconfigure(0,weight=1)
    table.grid_rowconfigure(0,weight=1)
    tree = ttk.Treeview(table, columns=("name", "patterns", "settings"), show="headings",
                        selectmode="browse",style=tree_style)
    headings = (("name","Profile",max(155,row_font.measure("Download profile")+20),True),
                ("patterns","Patterns",max(80,heading_font.measure("Patterns")+16),False),
                ("settings","Settings",max(190,heading_font.measure("Settings")+16),True))
    for key,label,width,stretch in headings:
        tree.heading(key,text=label,anchor="w" if key!="patterns" else "center")
        tree.column(key,width=width,minwidth=width,stretch=stretch,
                    anchor="center" if key=="patterns" else "w")
    tree_scroll = ttk.Scrollbar(table,orient="vertical",command=tree.yview,style="Galaxy.Vertical.TScrollbar")
    tree_horizontal = ttk.Scrollbar(table,orient="horizontal",command=tree.xview,style=horizontal_style)
    def tree_xview(first,last):
        tree_horizontal.set(first,last)
        if float(first)>0 or float(last)<1:
            tree_horizontal.grid(row=1,column=0,sticky="ew")
        elif tree_horizontal.winfo_manager():
            tree_horizontal.grid_remove()
    tree.configure(yscrollcommand=tree_scroll.set,xscrollcommand=tree_xview)
    tree.grid(row=0,column=0,sticky="nsew")
    tree_scroll.grid(row=0,column=1,sticky="ns")
    tree_horizontal.grid(row=1,column=0,sticky="ew")

    rows: dict[str, dict[str, Any]] = {}
    editing = {"id": ""}

    editor_heading = ui._label(editor, "Profile Editor", size="title_sm", weight="bold")
    editor_heading.grid(row=0,column=0,columnspan=2,sticky="w")

    name_var = tk.StringVar()
    video_var = tk.StringVar(value="best")
    audio_var = tk.StringVar(value="best")
    container_var = tk.StringVar()
    subtitle_var = tk.StringVar()
    browser_var = tk.StringVar(value="none")
    directory_var = tk.StringVar()
    filename_var = tk.StringVar()
    rate_var = tk.StringVar()
    post_process_var = tk.StringVar()
    archive_var = tk.BooleanVar(value=False)
    chapters_var = tk.BooleanVar(value=False)
    sponsor_var = tk.BooleanVar(value=False)

    fields: list[tuple[tk.Label,tk.Widget]] = []
    def add_field(row_index: int, column: int, label: str, widget: tk.Widget) -> None:
        caption=ui._label(editor,label,size="body_sm",color=ui.MUTED,anchor="w",justify="left")
        fields.append((caption,widget))
        # Width is governed by the real viewport, not an oversized character
        # request that prevents the other field or the action bar from fitting.
        widget.configure(width=1)
        caption.grid(row=row_index,column=column,sticky="ew",pady=(8,0),padx=(12 if column else 0,0))
        widget.grid(row=row_index+1,column=column,sticky="ew",pady=(3,0),padx=(12 if column else 0,0))

    name_entry = ui._entry(editor, name_var, 28)
    add_field(1, 0, "Name", name_entry)
    video_entry = ui._entry(editor, video_var, 22)
    add_field(1, 1, "Video", video_entry)
    audio_entry = ui._entry(editor, audio_var, 22)
    add_field(3, 0, "Audio", audio_entry)
    container_box = ttk.Combobox(editor, textvariable=container_var, values=_CONTAINER_VALUES, state="readonly", style="Galaxy.TCombobox")
    add_field(3, 1, "Container", container_box)
    subtitle_entry = ui._entry(editor, subtitle_var, 22)
    add_field(5, 0, "Subtitle", subtitle_entry)
    browser_box = ttk.Combobox(editor, textvariable=browser_var, values=_BROWSER_VALUES, state="readonly", style="Galaxy.TCombobox")
    add_field(5, 1, "Browser", browser_box)
    directory_entry = ui._entry(editor, directory_var, 22)
    add_field(7, 0, "Relative directory", directory_entry)
    filename_entry = ui._entry(editor, filename_var, 22)
    add_field(7, 1, "Filename template", filename_entry)
    rate_entry = ui._entry(editor, rate_var, 22)
    add_field(9, 0, "Rate limit (MiB/s)", rate_entry)
    post_box = ttk.Combobox(editor, textvariable=post_process_var, values=_POST_PROCESS_VALUES, state="readonly", style="Galaxy.TCombobox")
    add_field(9, 1, "Post process", post_box)

    flags = tk.Frame(editor, bg=ui.PANEL)
    flag_widgets = tuple(ui._check(flags, text, var) for text,var in
                         (("Archive",archive_var),("Chapters",chapters_var),("SponsorBlock",sponsor_var)))

    patterns_label = ui._label(editor, "URL Patterns · one pattern per line", size="body_sm",
                               color=ui.MUTED,justify="left",anchor="w")
    patterns_frame = tk.Frame(editor,bg=ui.PANEL)
    patterns_frame.grid_columnconfigure(0,weight=1)
    patterns_frame.grid_rowconfigure(0,weight=1)
    patterns_text = tk.Text(
        patterns_frame, width=1, height=4, wrap="none", bg=ui.PANEL_2, fg=ui.TEXT,
        insertbackground=ui.TEXT, selectbackground=selection_fill, selectforeground=selection_text,
        relief="flat", borderwidth=0, highlightthickness=ui.FOCUS_RING_WIDTH,
        highlightbackground=ui.BORDER, highlightcolor=ui.FOCUS, padx=9,pady=7,
        font=(ui.FONT_FAMILY,ui.TYPE["body_sm"]), takefocus=True,
    )
    patterns_y=ttk.Scrollbar(patterns_frame,orient="vertical",command=patterns_text.yview,
                            style="Galaxy.Vertical.TScrollbar")
    patterns_x=ttk.Scrollbar(patterns_frame,orient="horizontal",command=patterns_text.xview,style=horizontal_style)
    patterns_text.configure(yscrollcommand=patterns_y.set,xscrollcommand=patterns_x.set)
    patterns_text.grid(row=0,column=0,sticky="nsew")
    patterns_y.grid(row=0,column=1,sticky="ns")
    patterns_x.grid(row=1,column=0,sticky="ew")

    script_label=ui._label(editor,
        "Script 配置仅由 core 保存并原样保留；本窗口不编辑、不运行 pre/post scripts。",
        size="caption",color=ui.SUBTLE,justify="left",anchor="w")
    preview = tk.Frame(editor, bg=ui.PANEL_2, padx=9, pady=9)
    preview_heading=ui._label(preview,"URL Match Preview",size="body_sm",weight="bold",bg=ui.PANEL_2)
    preview_url_var = tk.StringVar()
    manual_var = tk.StringVar(value=_AUTO_PROFILE_LABEL)
    preview_result_var = tk.StringVar(value="输入 URL 后可预览自动/手动 Profile 解析结果。")
    preview_entry = ui._entry(preview,preview_url_var,1)
    manual_box = ttk.Combobox(preview,textvariable=manual_var,state="readonly",width=1,style="Galaxy.TCombobox")
    preview_result=ui._label(preview,variable=preview_result_var,size="caption",color=ui.MUTED,
                             bg=ui.PANEL_2,justify="left",anchor="w")
    preview_button=ui.ActionButton(preview,text="Preview",command=lambda:run_preview(),kind="secondary",compact=True)

    footer = tk.Frame(shell,bg=ui.BG)
    refresh_button=ui.ActionButton(footer,text="Refresh",command=lambda:refresh(),kind="ghost",compact=True)
    new_button=ui.ActionButton(footer,text="New Profile",command=lambda:new_profile(),kind="ghost",compact=True)
    duplicate_button=ui.ActionButton(footer,text="Duplicate",command=lambda:duplicate_selected(),kind="ghost",compact=True)
    import_button=ui.ActionButton(footer,text="Import JSON",command=lambda:import_json(),kind="ghost",compact=True)
    export_button=ui.ActionButton(footer,text="Export JSON",command=lambda:export_json(),kind="ghost",compact=True)
    delete_button=ui.ActionButton(footer,text="Delete",command=lambda:delete_selected(),kind="ghost",compact=True)
    save_button=ui.ActionButton(footer,text="Save Profile",command=lambda:save_profile(),kind="primary",compact=True)
    footer_buttons=(refresh_button,new_button,duplicate_button,import_button,export_button,delete_button,save_button)
    # Reserve all real actions before the expanding work area.
    footer.pack(side="bottom",fill="x",pady=(8,0))
    body.pack(fill="both",expand=True)

    def layout_editor(width: int) -> None:
        available=max(1,width-24)
        # Two fields per line only when their complete labels and meaningful
        # input surfaces really fit. No font reduction at high DPI.
        field_width=max(max(row_font.measure(str(label.cget("text"))) for label,_ in fields),
                        row_font.measure("MMMMMMMM"))+8
        columns=2 if available>=field_width*2+12 else 1
        for column in range(2):
            editor.grid_columnconfigure(column,weight=1 if column<columns else 0,uniform="profilefield" if column<columns else "")
        editor_heading.grid_configure(columnspan=columns)
        for index,(label,widget) in enumerate(fields):
            row=1+2*(index//columns);column=index%columns
            padx=(12 if column else 0,0)
            label.configure(wraplength=max(1,(available-(12 if columns==2 else 0))//columns))
            label.grid_configure(row=row,column=column,columnspan=1,sticky="ew",padx=padx)
            widget.grid_configure(row=row+1,column=column,columnspan=1,sticky="ew",padx=padx)
        row=1+2*((len(fields)+columns-1)//columns)
        flags.grid(row=row,column=0,columnspan=columns,sticky="ew",pady=(10,0))
        flag_columns=max(1,min(len(flag_widgets),available//(max(w.winfo_reqwidth() for w in flag_widgets)+8)))
        for w in flag_widgets:w.grid_forget()
        for index,w in enumerate(flag_widgets):
            w.grid(row=index//flag_columns,column=index%flag_columns,sticky="w",padx=(8 if index%flag_columns else 0,0),pady=(3,0))
        patterns_label.configure(wraplength=available)
        patterns_label.grid(row=row+1,column=0,columnspan=columns,sticky="ew",pady=(10,0))
        patterns_frame.grid(row=row+2,column=0,columnspan=columns,sticky="ew",pady=(4,0))
        script_label.configure(wraplength=available)
        script_label.grid(row=row+3,column=0,columnspan=columns,sticky="ew",pady=(8,0))
        preview.grid(row=row+4,column=0,columnspan=columns,sticky="ew",pady=(10,0))
        preview_result.configure(wraplength=max(1,available-18))
        # Manual selector and URL retain enough width to be useful; stack
        # the URL above them when the complete controls cannot fit together.
        wide=available>=row_font.measure("MMMMMMMMMMMM")*2+preview_button.winfo_reqwidth()+42
        for child in (preview_heading,preview_entry,manual_box,preview_button,preview_result):
            child.grid_forget()
        for col in range(3):
            preview.grid_columnconfigure(col,weight=0)
        if wide:
            preview.grid_columnconfigure(0,weight=2)
            preview.grid_columnconfigure(1,weight=1)
            preview_heading.grid(row=0,column=0,columnspan=3,sticky="w")
            preview_entry.grid(row=1,column=0,sticky="ew",pady=(7,0))
            manual_box.grid(row=1,column=1,sticky="ew",padx=(8,0),pady=(7,0))
            preview_button.grid(row=1,column=2,padx=(8,0),pady=(7,0))
            preview_result.grid(row=2,column=0,columnspan=3,sticky="ew",pady=(7,0))
        else:
            preview.grid_columnconfigure(0,weight=1)
            preview_heading.grid(row=0,column=0,columnspan=2,sticky="w")
            preview_entry.grid(row=1,column=0,columnspan=2,sticky="ew",pady=(7,0))
            manual_box.grid(row=2,column=0,columnspan=2,sticky="ew",pady=(7,0))
            preview_button.grid(row=3,column=0,columnspan=2,sticky="e",pady=(7,0))
            preview_result.grid(row=4,column=0,columnspan=2,sticky="ew",pady=(7,0))

    last_layout: tuple[int,int,int,int] | None = None
    pending_layout: str | None = None
    layout_closed=False
    def fit() -> None:
        nonlocal pending_layout,last_layout
        pending_layout=None
        if layout_closed:return
        width=max(1,shell.winfo_width()-32)
        viewport=max(1,editor.winfo_width())
        list_width=max(1,list_head.winfo_width())
        signature=(width,viewport,list_width,list_count.winfo_reqwidth())
        if signature==last_layout:return
        last_layout=signature
        intro.configure(wraplength=width)
        status_label.configure(wraplength=width)
        cols=max(1,min(len(footer_buttons),width//(max(b.winfo_reqwidth() for b in footer_buttons)+6)))
        for index in range(len(footer_buttons)):
            footer.grid_columnconfigure(index,weight=1 if index<cols else 0,uniform="profileaction" if index<cols else "")
        for index,button in enumerate(footer_buttons):
            row=index//cols
            last_count=len(footer_buttons)%cols
            shift=cols-last_count if last_count and row==len(footer_buttons)//cols else 0
            column=index%cols+shift
            button.grid(row=row,column=column,sticky="ew",padx=(0 if not column else 6,0),pady=(4 if row else 0,0))
        inline=list_title.winfo_reqwidth()+list_count.winfo_reqwidth()+8<=list_width
        list_title.pack_forget();list_count.pack_forget()
        list_title.pack(side="left" if inline else "top",anchor="w")
        list_count.pack(side="left" if inline else "top",anchor="w",padx=(8 if inline else 0,0))
        layout_editor(viewport)

    def queue_fit(_event=None) -> None:
        nonlocal pending_layout
        if not layout_closed and pending_layout is None:
            pending_layout=dialog.after_idle(fit)
    # Initial grids must exist even before scale/geometry notifications.
    layout_editor(780)
    for button in footer_buttons:button.grid(row=0,column=footer_buttons.index(button),sticky="ew")
    for widget in (shell,editor,list_head):
        widget.bind("<Configure>",queue_fit,add="+")
    queue_fit()

    manual_ids: dict[str, str] = {_AUTO_PROFILE_LABEL: ""}
    last_preview_request: tuple[str,str] | None = None

    def selected() -> dict[str, Any] | None:
        selection = tree.selection()
        return rows.get(selection[0]) if selection else None

    def set_patterns(patterns: list[str]) -> None:
        patterns_text.delete("1.0", "end")
        if patterns:
            patterns_text.insert("1.0", "\n".join(patterns))

    def load_editor(row: dict[str, Any] | None) -> None:
        value = row or {}
        settings = dict(value.get("settings") or {})
        editing["id"] = str(value.get("id") or "")
        name_var.set(str(value.get("name") or ""))
        video_var.set(str(settings.get("video") or "best"))
        audio_var.set(str(settings.get("audio") or "best"))
        container_var.set(str(settings.get("container") or ""))
        subtitle_var.set(str(settings.get("subtitle") or ""))
        browser_var.set(str(settings.get("browser") or "none"))
        directory_var.set(str(settings.get("directory") or ""))
        filename_var.set(str(settings.get("filename") or ""))
        rate = settings.get("rateLimitMiB")
        rate_var.set("" if rate is None else str(rate))
        post_process_var.set(str(settings.get("postProcess") or ""))
        archive_var.set(bool(settings.get("archive", False)))
        chapters_var.set(bool(settings.get("chapters", False)))
        sponsor_var.set(bool(settings.get("sponsorBlock", False)))
        set_patterns(list(value.get("patterns") or []))
        if row is None:
            name_entry.focus_set()

    def sync_actions() -> None:
        has_selection = selected() is not None
        duplicate_button.state(["!disabled"] if has_selection else ["disabled"])
        delete_button.state(["!disabled"] if has_selection else ["disabled"])

    def refresh(select_id: str = "") -> bool:
        nonlocal last_preview_request
        current = select_id or str((selected() or {}).get("id") or "")
        manual_id = manual_ids.get(manual_var.get(), "")
        try:
            profile_rows = list_profiles(engine_module)
        except DownloadProfileError as exc:
            # A store error is not an empty database. Keep the actual
            # selection, identity, unsaved editor and manual preview intact.
            status_var.set(f"读取失败：{exc}")
            sync_actions()
            return False
        for iid in tree.get_children():
            tree.delete(iid)
        rows.clear()
        manual_ids.clear()
        manual_ids[_AUTO_PROFILE_LABEL] = ""
        manual_labels = [_AUTO_PROFILE_LABEL]
        for row in profile_rows:
            profile_id = str(row.get("id") or "")
            if not profile_id:
                continue
            rows[profile_id] = row
            patterns = list(row.get("patterns") or [])
            tree.insert("", "end", iid=profile_id, values=(row.get("name") or profile_id, len(patterns), _settings_summary(row.get("settings"))))
            label = f"{row.get('name') or profile_id} · {profile_id[:8]}"
            manual_ids[label] = profile_id
            manual_labels.append(label)
        # Keep names at their measured width (legal longer names remain
        # available through the real horizontal scrollbar and Name field).
        name_width=max(headings[0][2],min(720,max((row_font.measure(str(row.get("name") or row.get("id")))+18
                          for row in profile_rows),default=headings[0][2])))
        tree.column("name",width=name_width,minwidth=name_width)
        manual_box.configure(values=tuple(manual_labels))
        manual_var.set(next((label for label,profile_id in manual_ids.items()
                             if profile_id==manual_id),_AUTO_PROFILE_LABEL))
        if current and current in rows:
            tree.selection_set(current)
            tree.focus(current)
            tree.see(current)
            load_editor(rows[current])
        elif tree.get_children():
            first = tree.get_children()[0]
            tree.selection_set(first)
            tree.focus(first)
            load_editor(rows[first])
        else:
            load_editor(None)
        count_var.set(f"{len(profile_rows)} profiles")
        queue_fit()
        if profile_rows:
            status_var.set(f"{len(profile_rows)} 个 Profile · URL Pattern 自动匹配已启用")
        else:
            status_var.set("暂无 Profile；可新建或导入 JSON。")
        sync_actions()
        # A genuine successful refresh can update a previously requested
        # local preview (e.g. the same selected ID was renamed). A failed
        # refresh returned before touching either the request or its result.
        if last_preview_request is not None:
            current_preview=(preview_url_var.get(),manual_ids.get(manual_var.get(),""))
            if current_preview==last_preview_request:
                run_preview()
            else:
                last_preview_request=None
                preview_result_var.set("URL 或方案已变化，请重新预览。")
        return True

    def on_selection(_event=None) -> None:
        row = selected()
        if row is not None:
            load_editor(row)
        sync_actions()

    def new_profile() -> None:
        tree.selection_remove(*tree.selection())
        load_editor(None)
        status_var.set("新建 Profile；保存前不会修改现有下载设置。")
        sync_actions()

    def editor_settings() -> dict[str, Any]:
        current = rows.get(editing["id"], {})
        return _merge_editable_settings(
            current.get("settings"),
            video=video_var.get(),
            audio=audio_var.get(),
            container=container_var.get(),
            subtitle=subtitle_var.get(),
            archive=archive_var.get(),
            browser=browser_var.get(),
            directory=directory_var.get(),
            filename=filename_var.get(),
            rate_limit_mib=rate_var.get(),
            chapters=chapters_var.get(),
            sponsor_block=sponsor_var.get(),
            post_process=post_process_var.get(),
        )

    def save_profile() -> None:
        try:
            patterns = _split_patterns(patterns_text.get("1.0", "end-1c"))
            settings = editor_settings()
            if editing["id"]:
                saved = update_profile(engine_module, editing["id"], name=name_var.get(), settings=settings, patterns=patterns)
            else:
                saved = create_profile(engine_module, name_var.get(), settings=settings, patterns=patterns)
        except DownloadProfileError as exc:
            status_var.set(f"保存失败：{exc}")
            return
        message=f"已保存 {saved.get('name') or 'Profile'}"
        if refresh(str(saved.get("id") or "")):
            status_var.set(message)
        else:
            # The write succeeded but the subsequent list read failed.
            # Preserve the true saved identity and the explicit read error;
            # a retry must not create another copy of the just-created profile.
            editing["id"]=str(saved.get("id") or "")
            rows[editing["id"]]=saved
            status_var.set(f"{message}；{status_var.get()}")

    def duplicate_selected() -> None:
        row = selected()
        if row is None:
            return
        try:
            copied = duplicate_profile(engine_module, row["id"])
        except DownloadProfileError as exc:
            status_var.set(f"复制失败：{exc}")
            return
        message=f"已复制为 {copied.get('name')}"
        if refresh(str(copied.get("id") or "")):
            status_var.set(message)
        else:
            status_var.set(f"{message}；{status_var.get()}")

    def delete_selected() -> None:
        row = selected()
        if row is None:
            return
        if not messagebox.askyesno(engine_module.APP_NAME, f"删除 Profile “{row.get('name') or row.get('id')}”？", parent=dialog):
            return
        try:
            delete_profile(engine_module, row["id"])
        except DownloadProfileError as exc:
            status_var.set(f"删除失败：{exc}")
            return
        if refresh():
            status_var.set("Profile 已删除")
        else:
            status_var.set(f"Profile 已删除；{status_var.get()}")

    def export_json() -> None:
        path = filedialog.asksaveasfilename(
            parent=dialog,
            title="Export Download Profiles",
            defaultextension=".json",
            filetypes=(("JSON", "*.json"), ("All files", "*.*")),
        )
        if not path:
            return
        try:
            content = export_profiles(engine_module)
            Path(path).write_text(content, encoding="utf-8")
        except (DownloadProfileError, OSError) as exc:
            status_var.set(f"导出失败：{exc}")
            return
        status_var.set(f"已导出到 {Path(path).name}")

    def import_json() -> None:
        path = filedialog.askopenfilename(
            parent=dialog,
            title="Import Download Profiles",
            filetypes=(("JSON", "*.json"), ("All files", "*.*")),
        )
        if not path:
            return
        replace = messagebox.askyesno(
            engine_module.APP_NAME,
            "是否用导入文件替换全部现有 Profiles？\n选择“否”将合并导入并自动处理 ID 冲突。",
            parent=dialog,
        )
        try:
            source_path = Path(path)
            with source_path.open("rb") as handle:
                content = handle.read(MAX_IMPORT_BYTES + 1)
            if len(content) > MAX_IMPORT_BYTES:
                raise DownloadProfileError("profile import payload size is invalid")
            imported = import_profiles(engine_module, content, replace=replace)
        except (DownloadProfileError, OSError) as exc:
            status_var.set(f"导入失败：{exc}")
            return
        message=f"导入完成 · 当前 {len(imported)} 个 Profile"
        if refresh():
            status_var.set(message)
        else:
            status_var.set(f"{message}；{status_var.get()}")

    def run_preview() -> None:
        nonlocal last_preview_request
        manual_id = manual_ids.get(manual_var.get(), "")
        last_preview_request=(preview_url_var.get(),manual_id)
        try:
            result = preview_profile_match(engine_module, preview_url_var.get(), manual_profile_id=manual_id or None)
        except DownloadProfileError as exc:
            preview_result_var.set(f"匹配失败：{exc}")
            return
        if not result["matched"]:
            preview_result_var.set("自动匹配 · 未匹配任何方案")
            return
        mode = "手动指定" if result["mode"] == "manual" else "自动匹配"
        preview_result_var.set(f"{mode} · {result['profileName']} · {_settings_summary(result.get('settings'))}")

    tree.bind("<<TreeviewSelect>>", on_selection)

    def dispose(event=None) -> None:
        nonlocal layout_closed,pending_layout
        if event is not None and event.widget is not dialog:return
        if layout_closed:return
        layout_closed=True
        if pending_layout is not None:
            try:dialog.after_cancel(pending_layout)
            except tk.TclError:pass
            pending_layout=None

    def close() -> None:
        dispose()
        window._download_profile_window = None
        dialog.destroy()

    dialog.bind("<Destroy>",dispose,add="+")
    dialog.protocol("WM_DELETE_WINDOW", close)
    refresh()


def _add_profile_entry(window, engine_module) -> None:
    panel = getattr(window, "_advanced_panel", None)
    if panel is None or getattr(window, "_galaxy_download_profile_entry_built", False):
        return
    card = tk.Frame(panel, bg=ui.PANEL_2)
    card.pack(fill="x", pady=(10, 0))
    ui._divider(card, bg=ui.PANEL_2).pack(fill="x", pady=(0, 9))
    text = tk.Frame(card, bg=ui.PANEL_2)
    text.pack(side="left", fill="x", expand=True)
    ui._label(text, "Download Profiles", size="body_sm", weight="bold", bg=ui.PANEL_2).pack(anchor="w")
    ui._label(
        text,
        "预设、URL Pattern、手动覆盖、导入/导出与匹配预览。",
        size="caption",
        color=ui.SUBTLE,
        bg=ui.PANEL_2,
    ).pack(anchor="w", pady=(2, 0))
    ui.ActionButton(
        card,
        text="管理 Profiles",
        command=lambda: _show_profile_workspace(window, engine_module),
        kind="secondary",
        compact=True,
    ).pack(side="right")
    window._galaxy_download_profile_entry_built = True


def install_desktop_profile_manager(engine_module):
    window_cls = engine_module.EngineWindow
    if getattr(window_cls, "_galaxy_desktop_profile_manager_installed", False):
        return window_cls
    register_after_build_ui_hook(
        window_cls,
        "desktop-profile-manager",
        lambda window: _add_profile_entry(window, engine_module),
        order=58,
    )
    window_cls._galaxy_desktop_profile_manager_installed = True
    return window_cls


def run_desktop_profile_manager_self_test() -> None:
    assert _split_patterns("youtube.com/*\n\n*.youtube.com/*") == ["youtube.com/*", "*.youtube.com/*"]
    assert _settings_summary({"video": "2160p", "container": "mkv", "browser": "chrome"}) == "2160p · MKV · Chrome"
    merged = _merge_editable_settings(
        {"script": {"enabled": False, "postDownload": "echo preserved"}},
        video="best",
        audio="best",
        container="mp4",
        subtitle="",
        archive=True,
        browser="none",
        directory="Video",
        filename="",
        rate_limit_mib="12.5",
        chapters=True,
        sponsor_block=False,
        post_process="remux",
    )
    assert merged["script"]["postDownload"] == "echo preserved"
    assert merged["rateLimitMiB"] == "12.5"
