from __future__ import annotations

import threading
import tkinter as tk
import tkinter.font as tkfont
from tkinter import messagebox, ttk
from typing import Any

import desktop_ui as ui
from desktop_hooks import register_after_build_ui_hook, register_desktop_presenter, show_desktop_presenter
from desktop_design_tokens import LAYOUT, font, target_padding
from subscription_scheduler import due_subscription_ids, run_auto_check
from subscriptions import ALLOWED_INTERVALS, add_subscription, check_subscription, delete_subscription, load_subscriptions, update_subscription

BROWSER_LABELS = {
    "不使用浏览器登录": "none",
    "Microsoft Edge": "edge",
    "Google Chrome": "chrome",
    "Firefox": "firefox",
    "Brave": "brave",
}
BROWSER_KEYS = {value: label for label, value in BROWSER_LABELS.items()}
INTERVAL_LABELS = {15: "15 分钟", 30: "30 分钟", 60: "1 小时", 180: "3 小时", 360: "6 小时", 720: "12 小时", 1440: "24 小时"}
INTERVAL_KEYS = {label: value for value, label in INTERVAL_LABELS.items()}


def _window_exists(window: tk.Misc | None) -> bool:
    if window is None:
        return False
    try:
        return bool(window.winfo_exists())
    except tk.TclError:
        return False


def _format_time(value: object) -> str:
    text = str(value or "").strip()
    return text.replace("T", " ").replace("Z", " UTC")[:23] if text else "未检查"


def _selected(tree: ttk.Treeview, items: dict[str, dict[str, Any]]) -> dict[str, Any] | None:
    selection = tree.selection()
    return items.get(selection[0]) if selection else None


def _edit_subscription_dialog(parent, engine_module, existing: dict[str, Any] | None = None) -> dict[str, Any] | None:
    dialog = tk.Toplevel(parent)
    dialog.title(("编辑" if existing else "新增") + "订阅 · Galaxy Local Engine")
    dialog.geometry(f"{min(650, dialog.winfo_screenwidth() - 30)}x{min(560, dialog.winfo_screenheight() - 80)}")
    dialog.minsize(min(600, dialog.winfo_screenwidth() - 30), min(520, dialog.winfo_screenheight() - 80))
    dialog.configure(bg=ui.BG)
    dialog.transient(parent)
    dialog.grab_set()

    from desktop_native_v17 import _scroll_surface

    shell = tk.Frame(dialog, bg=ui.BG, padx=LAYOUT["section"], pady=LAYOUT["content"])
    shell.pack(fill="both", expand=True)
    ui._label(shell, "编辑订阅" if existing else "新增订阅",
              size="title_sm", weight="bold", bg=ui.BG).pack(anchor="w")
    # Reserve the action row before the flexible form. A single vertical
    # viewport lets every field be reached even when DPI doubles.
    footer = tk.Frame(shell, bg=ui.BG)
    footer.pack(side="bottom", fill="x", pady=(LAYOUT["inline"], 0))
    viewport, card = _scroll_surface(shell, bg=ui.PANEL, padding=LAYOUT["content"])
    viewport.pack(fill="both", expand=True, pady=(LAYOUT["inline"], 0))
    introduction = ui._label(
        card,
        "支持 yt-dlp 可识别的频道、播放列表和用户主页。新增时不会联网；首次检查只建立当前内容基线，不会批量下载旧内容。",
        size="caption", color=ui.MUTED, anchor="w", justify="left",
    )
    introduction.pack(fill="x", pady=(0, LAYOUT["inline"]))

    source_var = tk.StringVar(value=str((existing or {}).get("sourceUrl") or ""))
    title_var = tk.StringVar(value=str((existing or {}).get("title") or ""))
    browser_key = str((existing or {}).get("browser") or "none")
    browser_var = tk.StringVar(value=BROWSER_KEYS.get(browser_key, BROWSER_KEYS["none"]))
    enabled_var = tk.BooleanVar(value=bool((existing or {}).get("enabled", True)))
    auto_var = tk.BooleanVar(value=bool((existing or {}).get("autoDownload", False)))
    interval = int((existing or {}).get("intervalMinutes") or 60)
    interval_var = tk.StringVar(value=INTERVAL_LABELS.get(interval, INTERVAL_LABELS[60]))
    video_var = tk.StringVar(value=str((existing or {}).get("videoQuality") or "best"))
    audio_var = tk.StringVar(value=str((existing or {}).get("audioQuality") or "best"))
    include_audio_var = tk.BooleanVar(value=bool((existing or {}).get("includeAudio", True)))

    def label(text: str) -> None:
        ui._label(card, text, size="body_sm", weight="bold", color=ui.MUTED,
                  anchor="w", justify="left").pack(fill="x", pady=(LAYOUT["inline"], LAYOUT["micro"]))

    def entry(variable: tk.StringVar) -> tk.Entry:
        widget = ui._entry(card, variable, 1)
        widget.configure(bg=ui.BG, selectbackground=ui.COLOR["selection_fill"],
                         selectforeground=ui.COLOR["selection_text"])
        widget.pack(fill="x", ipady=LAYOUT["inline"])
        return widget

    label("频道 / 播放列表 URL")
    source_entry = entry(source_var)
    label("显示名称（可留空，首次检查后自动读取）")
    entry(title_var)

    label("浏览器登录态")
    ttk.Combobox(card, textvariable=browser_var, values=tuple(BROWSER_LABELS),
                 state="readonly", width=1, style="Galaxy.TCombobox").pack(fill="x")
    row = tk.Frame(card, bg=ui.PANEL)
    row.pack(fill="x", pady=(LAYOUT["inline"], 0))
    for column, (name, variable, values, state) in enumerate((
        ("自动检查间隔", interval_var, tuple(INTERVAL_KEYS), "readonly"),
        ("视频画质", video_var, ("best", "2160", "1440", "1080", "720", "480"), "normal"),
        ("音频质量", audio_var, ("best", "320", "256", "192", "160", "128"), "normal"),
    )):
        row.grid_columnconfigure(column, weight=1, uniform="subscription-options")
        group = tk.Frame(row, bg=ui.PANEL)
        group.grid(row=0, column=column, sticky="nsew", padx=(LAYOUT["inline"] if column else 0, 0))
        ui._label(group, name, size="body_sm", weight="bold", color=ui.MUTED,
                  anchor="w").pack(fill="x")
        ttk.Combobox(group, textvariable=variable, values=values, state=state,
                     width=1, style="Galaxy.TCombobox").pack(fill="x", pady=(LAYOUT["micro"], 0))

    options = tk.Frame(card, bg=ui.PANEL)
    options.pack(fill="x", pady=(LAYOUT["inline"], 0))
    check_metrics = tkfont.Font(master=dialog, font=font("body_sm"))
    for text, variable in (("启用这个订阅", enabled_var), ("发现新内容后自动加入下载队列", auto_var), ("下载视频时包含音频", include_audio_var)):
        tk.Checkbutton(options, text=text, variable=variable, font=font("body_sm"), bg=ui.PANEL,
                       fg=ui.TEXT, activebackground=ui.PANEL, activeforeground=ui.TEXT,
                       selectcolor=ui.BG, bd=0, highlightthickness=1, highlightbackground=ui.PANEL,
                       highlightcolor=ui.FOCUS, cursor="hand2", justify="left", anchor="w",
                       pady=target_padding(check_metrics.metrics("linespace"), compact=True)).pack(fill="x")

    note = ui._label(card, "自动下载只有在你明确勾选后才会产生后台网络检查；Galaxy 关闭时不会继续轮询。",
                     size="caption", color=ui.SUBTLE, anchor="w", justify="left")
    note.pack(fill="x", pady=(LAYOUT["inline"], 0))

    def wrap_form(event):
        width = max(1, event.width - 2 * LAYOUT["content"] - LAYOUT["micro"])
        for widget in (child for child in card.winfo_children() if isinstance(child, tk.Label)):
            if int(widget.cget("wraplength")) != width:
                widget.configure(wraplength=width)
        for child in options.winfo_children():
            child.configure(wraplength=max(1, width - LAYOUT["page"]))
    card.bind("<Configure>", wrap_form, add="+")
    result: dict[str, Any] | None = None

    def save() -> None:
        nonlocal result
        source = source_var.get().strip()
        if not source:
            messagebox.showwarning(engine_module.APP_NAME, "请输入订阅 URL。", parent=dialog)
            return
        result = {
            "sourceUrl": source,
            "title": title_var.get().strip(),
            "browser": BROWSER_LABELS.get(browser_var.get(), "none"),
            "enabled": bool(enabled_var.get()),
            "autoDownload": bool(auto_var.get()),
            "intervalMinutes": int(INTERVAL_KEYS.get(interval_var.get(), 60)),
            "videoQuality": video_var.get().strip() or "best",
            "audioQuality": audio_var.get().strip() or "best",
            "includeAudio": bool(include_audio_var.get()),
        }
        dialog.destroy()

    ui.ActionButton(footer, text="取消", command=dialog.destroy, kind="ghost", compact=True).pack(side="right")
    ui.ActionButton(footer, text="保存订阅", command=save, kind="primary", compact=True).pack(side="right", padx=(0, LAYOUT["inline"]))
    source_entry.focus_set()
    parent.wait_window(dialog)
    return result


def _show_subscriptions(window, engine_module) -> None:
    existing = getattr(window, "_subscriptions_window", None)
    if _window_exists(existing):
        existing.deiconify()
        existing.lift()
        return
    dialog = tk.Toplevel(window)
    window._subscriptions_window = dialog
    dialog.title("订阅与自动下载 · Galaxy Local Engine")
    dialog.geometry(f"{min(1020, dialog.winfo_screenwidth() - 30)}x{min(620, dialog.winfo_screenheight() - 80)}")
    dialog.minsize(min(820, dialog.winfo_screenwidth() - 30), min(480, dialog.winfo_screenheight() - 80))
    dialog.configure(bg=ui.BG)
    dialog.transient(window)
    shell = tk.Frame(dialog, bg=ui.BG, padx=LAYOUT["section"], pady=LAYOUT["content"])
    shell.pack(fill="both", expand=True)
    header = tk.Frame(shell, bg=ui.BG)
    header.pack(fill="x")
    header.grid_columnconfigure(1, weight=1)
    ui._label(header, "订阅与自动下载", size="title_sm", weight="bold", bg=ui.BG).grid(row=0, column=0, sticky="w")
    count_var = tk.StringVar(value="")
    ui._label(header, variable=count_var, size="body_sm", weight="bold", color=ui.CYAN,
              bg=ui.BG).grid(row=0, column=1, sticky="e", padx=(LAYOUT["inline"], 0))
    introduction = ui._label(header, "订阅保存在本机。首次检查仅建立基线；之后仅处理新条目。自动下载关闭时不会自动联网检查。",
                            size="caption", color=ui.MUTED, bg=ui.BG, anchor="w", justify="left")
    introduction.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(LAYOUT["micro"], LAYOUT["inline"]))

    def wrap_intro(event):
        width = max(1, event.width - LAYOUT["micro"])
        if int(introduction.cget("wraplength")) != width:
            introduction.configure(wraplength=width)
    header.bind("<Configure>", wrap_intro, add="+")

    # Fixed footer and bounded feedback precede the expanding list. Long
    # errors may be read/selected/scrolled without displacing any action.
    footer = tk.Frame(shell, bg=ui.BG)
    footer.pack(side="bottom", fill="x", pady=(LAYOUT["inline"], 0))
    feedback = tk.Frame(shell, bg=ui.BG)
    feedback.pack(side="bottom", fill="x", pady=(LAYOUT["micro"], 0))
    feedback.grid_columnconfigure(0, weight=1)
    status_var = tk.StringVar(value="就绪")
    status_text = tk.Text(feedback, height=2, width=1, wrap="word", font=font("body_sm"),
                          bg=ui.BG, fg=ui.MUTED, relief="flat", bd=0, highlightthickness=1,
                          highlightbackground=ui.BG, highlightcolor=ui.FOCUS,
                          selectbackground=ui.COLOR["selection_fill"], selectforeground=ui.COLOR["selection_text"],
                          padx=LAYOUT["micro"], pady=LAYOUT["micro"], takefocus=True, state="disabled")
    status_scroll = ttk.Scrollbar(feedback, orient="vertical", style="Galaxy.Vertical.TScrollbar", command=status_text.yview)
    feedback.grid_columnconfigure(1, minsize=status_scroll.winfo_reqwidth())
    status_text.grid(row=0, column=0, sticky="ew")
    status_scroll.grid(row=0, column=1, sticky="ns")

    def update_scrollbar(bar, first, last):
        bar.set(first, last)
        needed = float(first) > 0 or float(last) < 1
        if needed and bar.winfo_manager() != "grid":
            bar.grid()
        elif not needed and bar.winfo_manager() == "grid":
            bar.grid_remove()

    status_text.configure(yscrollcommand=lambda first, last: update_scrollbar(status_scroll, first, last))

    def render_status(*_args):
        value = status_var.get()
        status_text.configure(state="normal", fg=ui.DANGER if value.startswith("订阅检查失败") else ui.MUTED)
        status_text.delete("1.0", "end")
        status_text.insert("end", value)
        status_text.configure(state="disabled")
        status_text.yview_moveto(0)
    status_var.trace_add("write", render_status)
    render_status()

    def next_control(event):
        event.widget.tk_focusNext().focus_set()
        return "break"
    def previous_control(event):
        event.widget.tk_focusPrev().focus_set()
        return "break"
    status_text.bind("<Tab>", next_control)
    status_text.bind("<Shift-Tab>", previous_control)
    status_text.bind("<ISO_Left_Tab>", previous_control)

    def fit_feedback(event):
        if event.widget is dialog:
            lines = 1 if event.height < 550 else 2
            if int(status_text.cget("height")) != lines:
                status_text.configure(height=lines)
    dialog.bind("<Configure>", fit_feedback, add="+")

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
    style.configure("Galaxy.Subscriptions.Treeview", background=ui.PANEL, fieldbackground=ui.PANEL,
                    foreground=ui.TEXT, font=cell_font, rowheight=max(30, cell_metrics.metrics("linespace") + 8), borderwidth=0)
    style.configure("Galaxy.Subscriptions.Treeview.Heading", background=ui.PANEL_2, foreground=ui.MUTED,
                    relief="flat", font=heading_font)
    style.map("Galaxy.Subscriptions.Treeview", background=[("selected", ui.COLOR["selection_fill"])], foreground=[("selected", ui.COLOR["selection_text"])])
    columns = ("title", "source", "enabled", "auto", "interval", "last", "result")
    tree = ttk.Treeview(card, columns=columns, show="headings", style="Galaxy.Subscriptions.Treeview", selectmode="browse")
    headings = {"title": ("名称", 190), "source": ("来源", 150), "enabled": ("启用", 60), "auto": ("自动下载", 88),
                "interval": ("间隔", 90), "last": ("最近检查", 150), "result": ("状态", 230)}
    fixed_values = {"enabled": ("是", "否"), "auto": ("是", "否"),
                    "interval": tuple(INTERVAL_LABELS.values()),
                    "last": ("未检查", "2026-12-26 00:00:00 UTC"),
                    "result": ("正常", "等待首次检查")}
    for key, (label, width) in headings.items():
        minimum = max(52, header_metrics.measure(label) + 2 * LAYOUT["inline"],
                      max((cell_metrics.measure(value) + 2 * LAYOUT["inline"] for value in fixed_values.get(key, ())), default=0))
        tree.heading(key, text=label)
        tree.column(key, width=max(width, minimum), minwidth=minimum, stretch=False)
    horizontal_style = "Galaxy.Subscriptions.Horizontal.TScrollbar"
    style.configure(horizontal_style, troughcolor=ui.PANEL, background=ui.COLOR["scroll_thumb"],
                    bordercolor=ui.PANEL, lightcolor=ui.COLOR["scroll_thumb"], darkcolor=ui.COLOR["scroll_thumb"],
                    arrowcolor=ui.MUTED)
    style.map(horizontal_style, background=[("pressed", ui.COLOR["scroll_thumb_hover"]),
                                           ("active", ui.COLOR["scroll_thumb_hover"])])
    vertical = ttk.Scrollbar(card, orient="vertical", command=tree.yview, style="Galaxy.Vertical.TScrollbar")
    horizontal = ttk.Scrollbar(card, orient="horizontal", command=tree.xview, style=horizontal_style)
    card.grid_columnconfigure(1, minsize=vertical.winfo_reqwidth())
    tree.configure(yscrollcommand=lambda first, last: update_scrollbar(vertical, first, last),
                   xscrollcommand=lambda first, last: update_scrollbar(horizontal, first, last))
    tree.grid(row=0, column=0, sticky="nsew")
    vertical.grid(row=0, column=1, sticky="ns")
    horizontal.grid(row=1, column=0, sticky="ew")

    item_by_iid: dict[str, dict[str, Any]] = {}
    busy = False
    check_button: ui.ActionButton | None = None
    edit_button: ui.ActionButton | None = None
    delete_button: ui.ActionButton | None = None

    def selected() -> dict[str, Any] | None:
        return _selected(tree, item_by_iid)

    def selection_changed(_event=None) -> None:
        item = selected()
        state = ["!disabled"] if item and not busy else ["disabled"]
        try:
            focused = dialog.focus_get()
        except (KeyError, tk.TclError):
            focused = None  # Tcl-owned combobox popup or departing dialog.
        enabled = bool(item and not busy)
        for button in (check_button, edit_button, delete_button):
            if button is not None:
                button.state(state)
                button.configure(takefocus=enabled, highlightcolor=ui.FOCUS if enabled else ui.COLOR["button_disabled"])
                if not enabled:
                    button.configure(highlightbackground=ui.COLOR["button_disabled"])
                    if focused is button:
                        tree.focus_set()

    def refresh() -> None:
        current = selected()
        selected_id = str(current.get("id") or "") if current else ""
        items = load_subscriptions(engine_module)
        for iid in tree.get_children():
            tree.delete(iid)
        item_by_iid.clear()
        for index, item in enumerate(items):
            iid = str(index)
            item_by_iid[iid] = item
            host = str(item.get("sourceUrl") or "").split("//", 1)[-1].split("/", 1)[0]
            interval = int(item.get("intervalMinutes") or 60)
            error = str(item.get("lastError") or "")
            state_text = error[:80] if error else ("正常" if item.get("lastCheckedAt") else "等待首次检查")
            tree.insert("", "end", iid=iid, values=(item.get("title") or "未命名订阅", host or "—", "是" if item.get("enabled") else "否", "是" if item.get("autoDownload") else "否", INTERVAL_LABELS.get(interval, f"{interval} 分钟"), _format_time(item.get("lastCheckedAt")), state_text))
        if selected_id:
            for iid, item in item_by_iid.items():
                if str(item.get("id") or "") == selected_id:
                    tree.selection_set(iid)
                    break
        if not tree.selection() and tree.get_children():
            tree.selection_set(tree.get_children()[0])
        count_var.set(f"共 {len(items)} 个订阅 · 自动下载 {sum(1 for item in items if item.get('enabled') and item.get('autoDownload'))} 个")
        selection_changed()

    def add_new() -> None:
        values = _edit_subscription_dialog(dialog, engine_module)
        if values is None:
            return
        try:
            add_subscription(engine_module, values)
        except Exception as exc:
            messagebox.showwarning(engine_module.APP_NAME, f"无法保存订阅：\n{exc}", parent=dialog)
            return
        refresh()

    def edit_selected() -> None:
        item = selected()
        if not item or busy:
            return
        values = _edit_subscription_dialog(dialog, engine_module, item)
        if values is None:
            return
        try:
            update_subscription(engine_module, item["id"], values)
        except Exception as exc:
            messagebox.showwarning(engine_module.APP_NAME, f"无法更新订阅：\n{exc}", parent=dialog)
            return
        refresh()

    def delete_selected() -> None:
        item = selected()
        if not item:
            return
        if not messagebox.askyesno(engine_module.APP_NAME, f"删除订阅“{item.get('title') or '未命名订阅'}”？\n\n不会删除已经下载的文件。", parent=dialog):
            return
        delete_subscription(engine_module, item["id"])
        refresh()

    def check_selected() -> None:
        nonlocal busy
        item = selected()
        if not item or busy:
            return
        busy = True
        selection_changed()
        status_var.set("正在检查订阅源…")
        subscription_id = str(item["id"])
        auto_download = bool(item.get("autoDownload"))

        def worker() -> None:
            try:
                if auto_download:
                    result = run_auto_check(engine_module, subscription_id, window.submit_bridge_job)
                    if result.baseline:
                        message = "首次检查完成：已建立当前内容基线，不会批量下载旧内容。"
                    else:
                        message = f"检查完成：发现 {result.discovered} 项新内容，已加入队列 {result.submitted} 项。"
                        if result.failed:
                            message += f" {result.failed} 项因队列/提交失败保留到下次重试。"
                else:
                    result = check_subscription(engine_module, subscription_id, mark_seen=True, max_entries=30)
                    message = "首次检查完成：已建立当前内容基线。" if result.baseline else f"检查完成：发现 {len(result.new_entries)} 项新内容；自动下载未开启，因此仅标记为已查看。"
                error = ""
            except Exception as exc:
                message = ""
                error = str(exc)

            def finish() -> None:
                nonlocal busy
                busy = False
                if getattr(window, "_subscriptions_window", None) is not dialog or not _window_exists(dialog):
                    return  # The check may finish after this particular window closed.
                refresh()
                if error:
                    status_var.set(f"订阅检查失败：{error}")
                    messagebox.showwarning(engine_module.APP_NAME, f"订阅检查失败：\n{error}", parent=dialog)
                else:
                    status_var.set(message)
                selection_changed()
            try:
                window.after(0, finish)
            except tk.TclError:
                pass

        threading.Thread(target=worker, name="GalaxySubscriptionCheck", daemon=True).start()

    ui.ActionButton(footer, text="新增订阅", command=add_new, kind="primary", compact=True).pack(side="left")
    edit_button = ui.ActionButton(footer, text="编辑", command=edit_selected, kind="secondary", compact=True)
    edit_button.pack(side="left", padx=(LAYOUT["inline"], 0))
    delete_button = ui.ActionButton(footer, text="删除", command=delete_selected, kind="ghost", compact=True)
    delete_button.pack(side="left", padx=(LAYOUT["inline"], 0))
    check_button = ui.ActionButton(footer, text="立即检查", command=check_selected, kind="secondary", compact=True)
    check_button.pack(side="right")
    ui.ActionButton(footer, text="刷新", command=refresh, kind="ghost", compact=True).pack(side="right", padx=(0, LAYOUT["inline"]))
    tree.bind("<<TreeviewSelect>>", selection_changed)
    tree.bind("<Double-1>", lambda _event: edit_selected())

    def close() -> None:
        window._subscriptions_window = None
        dialog.destroy()
    dialog.protocol("WM_DELETE_WINDOW", close)
    refresh()


def _install_scheduler(window, engine_module) -> None:
    if getattr(window, "_subscription_scheduler_installed", False):
        return
    window._subscription_scheduler_installed = True
    window._subscription_scheduler_busy = False

    def tick() -> None:
        if not _window_exists(window):
            return
        if not bool(getattr(window, "_subscription_scheduler_busy", False)):
            due = due_subscription_ids(engine_module, limit=3)
            if due:
                window._subscription_scheduler_busy = True

                def worker() -> None:
                    total_submitted = 0
                    total_failed = 0
                    for subscription_id in due:
                        try:
                            result = run_auto_check(engine_module, subscription_id, window.submit_bridge_job)
                            total_submitted += result.submitted
                            total_failed += result.failed
                        except Exception:
                            total_failed += 1

                    def finish() -> None:
                        window._subscription_scheduler_busy = False
                        if total_submitted:
                            window.set_status(window.status_var.get(), f"订阅自动下载已加入队列 {total_submitted} 项。")
                        elif total_failed:
                            window.set_status(window.status_var.get(), "部分订阅检查失败；将在下一个检查周期重试。")
                    try:
                        window.after(0, finish)
                    except tk.TclError:
                        pass

                threading.Thread(target=worker, name="GalaxySubscriptionScheduler", daemon=True).start()
        try:
            window.after(60_000, tick)
        except tk.TclError:
            pass

    window.after(10_000, tick)


def install_desktop_subscriptions(engine_module):
    window_cls = engine_module.EngineWindow
    if getattr(window_cls, "_galaxy_desktop_subscriptions_installed", False):
        return window_cls
    register_desktop_presenter(window_cls, "subscriptions", "desktop-subscriptions", lambda window: _show_subscriptions(window, engine_module), order=150)

    def after_build_ui(window) -> None:
        queue_head = window._queue_clear_button.master
        window._subscriptions_button = ui.ActionButton(queue_head, text="订阅", command=lambda: show_desktop_presenter(window, "subscriptions"), kind="ghost", compact=True)
        window._subscriptions_button.pack(side="right", anchor="n", padx=(0, 5))
        _install_scheduler(window, engine_module)

    register_after_build_ui_hook(window_cls, "desktop-subscriptions", after_build_ui, order=150)
    window_cls._galaxy_desktop_subscriptions_installed = True
    engine_module._galaxy_desktop_subscriptions_installed = True
    return window_cls


def run_desktop_subscriptions_self_test() -> None:
    assert BROWSER_LABELS["Microsoft Edge"] == "edge"
    assert INTERVAL_KEYS["1 小时"] == 60
    assert 60 in ALLOWED_INTERVALS
