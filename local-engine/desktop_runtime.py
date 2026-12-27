from __future__ import annotations

import tkinter as tk
from tkinter import font as tkfont, messagebox, ttk
from typing import Any

import desktop_extras as extras
import desktop_manager as manager
import desktop_ui as ui
from desktop_hooks import (
    register_after_build_ui_hook,
    register_desktop_presenter,
    register_job_lines_hook,
    register_queue_tick_hook,
    show_desktop_presenter,
)
from runtime_health import (
    clear_diagnostic_log,
    diagnostic_log_path,
    disk_health,
    load_diagnostic_log,
)
from workspace_policy import (
    DEFAULT_WORKSPACE_PREFERENCES,
    load_workspace_preferences,
    output_template,
    retry_profile_settings,
    save_workspace_preferences,
)

RETRY_LABELS = {
    "standard": "标准（10 次重试）",
    "resilient": "弱网增强（20 次重试）",
    "fast-fail": "快速失败（5 次重试）",
}
RETRY_KEYS = {label: key for key, label in RETRY_LABELS.items()}
RATE_LABELS = {
    0: "不限速",
    1: "1 Mbps",
    2: "2 Mbps",
    5: "5 Mbps",
    10: "10 Mbps",
    20: "20 Mbps",
    50: "50 Mbps",
    100: "100 Mbps",
}
RATE_KEYS = {label: value for value, label in RATE_LABELS.items()}


def _window_exists(window: tk.Misc | None) -> bool:
    if window is None:
        return False
    try:
        return bool(window.winfo_exists())
    except tk.TclError:
        return False


def _human_gb(value: object) -> str:
    try:
        size = float(value)
    except (TypeError, ValueError):
        return "—"
    if size <= 0:
        return "—"
    return f"{size / (1024 ** 3):.1f} GB"


def _checkbutton(master, text: str, variable: tk.BooleanVar) -> tk.Checkbutton:
    from desktop_design_tokens import target_padding

    body = ui.font("body_sm")
    line_height = tkfont.Font(master=master, font=body).metrics("linespace")
    button = tk.Checkbutton(
        master, text=text, variable=variable, font=body,
        bg=ui.PANEL, fg=ui.TEXT, activebackground=ui.PANEL, activeforeground=ui.TEXT,
        selectcolor=ui.BG, bd=0, highlightthickness=2,
        highlightbackground=ui.PANEL, highlightcolor=ui.FOCUS, takefocus=True,
        anchor="w", justify="left", padx=2, pady=target_padding(line_height, compact=True),
    )
    # The label is part of the input. Reserve its native indicator and let
    # long translated copy wrap rather than silently cut the user's choice.
    def wrap(event):
        if event.width <= 1:
            return
        width = max(60, event.width - line_height - 18)
        if int(button.cget("wraplength")) != width:
            button.configure(wraplength=width)
    button.bind("<Configure>", wrap, add="+")
    return button


def _settings_columns(parent, groups, *, gap=12, align_top=False):
    """Use actual requested sizes at this DPI; fall back to a single column."""
    parent.update_idletasks()
    requested = sum(group.winfo_reqwidth() for group in groups) + gap * (len(groups)-1)
    arranged = None
    def fit(event=None):
        nonlocal arranged
        width = event.width if event is not None else parent.winfo_width()
        wide = width >= requested
        if wide == arranged:
            return
        arranged = wide
        for index in range(len(groups)):
            parent.grid_columnconfigure(index, weight=0, minsize=0)
        if wide:
            for index, group in enumerate(groups):
                parent.grid_columnconfigure(index, weight=1)
                group.grid(row=0, column=index, sticky="new" if align_top else "ew",
                           padx=(0, gap if index < len(groups)-1 else 0), pady=0)
        else:
            parent.grid_columnconfigure(0, weight=1)
            for index, group in enumerate(groups):
                group.grid(row=index, column=0, sticky="ew", padx=0, pady=(0, gap if index < len(groups)-1 else 0))
    parent.bind("<Configure>", fit, add="+")
    fit()



def _show_diagnostic_log(window, engine_module) -> None:
    existing = getattr(window, "_diagnostic_log_window", None)
    if _window_exists(existing):
        existing.deiconify()
        existing.lift()
        return

    dialog = tk.Toplevel(window)
    window._diagnostic_log_window = dialog
    dialog.title("诊断日志 · Galaxy Local Engine")
    dialog.geometry("920x590")
    dialog.minsize(720, 460)
    dialog.configure(bg=ui.BG)
    dialog.transient(window)

    shell = tk.Frame(dialog, bg=ui.BG, padx=20, pady=18)
    shell.pack(fill="both", expand=True)
    # Only the log viewport absorbs vertical resizing. Its default Text
    # request must never starve the footer's four real actions.
    shell.grid_columnconfigure(0, weight=1)
    shell.grid_rowconfigure(3, weight=1)
    ui._label(shell, "诊断日志", size=16, weight="bold", bg=ui.BG).grid(row=0, column=0, sticky="w")
    description = ui._label(
        shell,
        "仅在设置中主动开启后记录。URL 会移除凭据、query 和 fragment，常见 token / cookie 字段会再次脱敏。",
        size=8,
        color=ui.MUTED,
        bg=ui.BG,
        wraplength=840,
        justify="left",
        anchor="w",
    )
    description.grid(row=1, column=0, sticky="ew", pady=(4, 10))

    def wrap_description(event) -> None:
        width = max(120, int(event.width) - 40)
        if int(description.cget("wraplength")) != width:
            description.configure(wraplength=width)

    shell.bind("<Configure>", wrap_description, add="+")

    toolbar = tk.Frame(shell, bg=ui.BG)
    toolbar.grid(row=2, column=0, sticky="ew", pady=(0, 9))
    toolbar.grid_columnconfigure(1, weight=1)
    query_var = tk.StringVar()
    ui._label(toolbar, "筛选", size=8, color=ui.MUTED, bg=ui.BG).grid(row=0, column=0, sticky="w")
    entry = tk.Entry(
        toolbar,
        textvariable=query_var,
        width=1,
        font=ui.font("body_sm"),
        bg=ui.PANEL,
        fg=ui.TEXT,
        insertbackground=ui.TEXT,
        relief="flat",
        bd=0,
        highlightthickness=1,
        highlightbackground=ui.BORDER,
        highlightcolor=ui.ACCENT,
    )
    entry.grid(row=0, column=1, sticky="ew", padx=(7, 10), ipady=5)
    count_var = tk.StringVar(value="0 行")
    ui._label(toolbar, variable=count_var, size=8, color=ui.SUBTLE, bg=ui.BG).grid(row=0, column=2, sticky="e")

    card = tk.Frame(shell, bg=ui.PANEL, padx=10, pady=10, highlightthickness=1, highlightbackground=ui.BORDER)
    card.grid(row=3, column=0, sticky="nsew")
    card.grid_rowconfigure(0, weight=1)
    card.grid_columnconfigure(0, weight=1)
    # Use an installed monospace font instead of silently resolving an
    # unavailable Windows font to a proportional face on Linux/macOS.
    families = {str(name).casefold(): name for name in tkfont.families(dialog)}
    log_family = next((families[name.casefold()] for name in
                       ("Cascadia Mono", "Consolas", "Menlo", "DejaVu Sans Mono")
                       if name.casefold() in families),
                      tkfont.nametofont("TkFixedFont", root=dialog).actual("family"))
    text = tk.Text(
        card,
        wrap="none",
        # A small intrinsic request lets the grid size the viewport rather
        # than scaling a default 24-line Text request at high DPI.
        width=1,
        height=1,
        font=(log_family, 10),
        bg=ui.PANEL,
        fg=ui.SUBTLE,
        insertbackground=ui.TEXT,
        selectbackground=ui.COLOR["selection_fill"],
        selectforeground=ui.COLOR["selection_text"],
        relief="flat",
        bd=0,
        highlightthickness=0,
    )
    # Scope these two styles to the diagnostic dialog. Plain ttk scrollbars
    # otherwise use the light OS palette in dark mode; do not alter other
    # third-party or system controls here.
    style = ttk.Style(dialog)

    def log_scroll_style(orientation: str) -> str:
        name = f"Galaxy.Diagnostic.{orientation}.TScrollbar"
        style.configure(
            name, troughcolor=ui.PANEL, background=ui.COLOR["scroll_thumb"],
            bordercolor=ui.PANEL, arrowcolor=ui.MUTED,
            lightcolor=ui.COLOR["scroll_thumb"], darkcolor=ui.COLOR["scroll_thumb"],
            arrowsize=12, width=14,
        )
        style.map(name, background=[("pressed", ui.COLOR["scroll_thumb_hover"]), ("active", ui.COLOR["scroll_thumb_hover"])],
                  lightcolor=[("active", ui.COLOR["scroll_thumb_hover"])],
                  darkcolor=[("active", ui.COLOR["scroll_thumb_hover"])])
        return name

    yscroll = ttk.Scrollbar(card, orient="vertical", style=log_scroll_style("Vertical"), command=text.yview)
    xscroll = ttk.Scrollbar(card, orient="horizontal", style=log_scroll_style("Horizontal"), command=text.xview)
    text.configure(yscrollcommand=yscroll.set, xscrollcommand=xscroll.set)
    yscroll.grid(row=0, column=1, sticky="ns")
    xscroll.grid(row=1, column=0, sticky="ew")
    text.grid(row=0, column=0, sticky="nsew")

    def refresh(*_args) -> None:
        lines = load_diagnostic_log(engine_module, max_lines=1200)
        query = query_var.get().strip().lower()
        shown = [line for line in lines if not query or query in line.lower()]
        text.configure(state="normal")
        text.delete("1.0", "end")
        if shown:
            text.insert("1.0", "\n".join(shown) + "\n")
        text.configure(state="disabled")
        count_var.set(f"{len(shown)} / {len(lines)} 行")
        text.see("end")

    def copy_all() -> None:
        value = text.get("1.0", "end-1c")
        if not value:
            return
        dialog.clipboard_clear()
        dialog.clipboard_append(value)
        dialog.update_idletasks()

    def clear_all() -> None:
        if not messagebox.askyesno(
            engine_module.APP_NAME,
            "清空本机诊断日志？\n\n不会删除下载文件、下载历史或任何设置。",
            parent=dialog,
        ):
            return
        clear_diagnostic_log(engine_module)
        refresh()

    def open_location() -> None:
        try:
            extras._open_path(diagnostic_log_path(engine_module).parent)
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror(engine_module.APP_NAME, f"无法打开日志目录：\n{exc}", parent=dialog)

    footer = tk.Frame(shell, bg=ui.BG)
    footer.grid(row=4, column=0, sticky="ew", pady=(10, 0))
    clear_button = ui.ActionButton(footer, text="清空日志", command=clear_all, kind="ghost", compact=True)
    folder_button = ui.ActionButton(footer, text="打开日志目录", command=open_location, kind="ghost", compact=True)
    refresh_button = ui.ActionButton(footer, text="刷新", command=refresh, kind="ghost", compact=True)
    copy_button = ui.ActionButton(footer, text="复制当前视图", command=copy_all, kind="secondary", compact=True)
    actions = (clear_button, folder_button, refresh_button, copy_button)
    compact_footer = None

    def layout_footer(width: int) -> None:
        nonlocal compact_footer
        needed = sum(w.winfo_reqwidth() for w in actions) + 3 * 7
        narrow = width < needed
        if narrow == compact_footer:
            return
        compact_footer = narrow
        # Reconfigure the existing grid-managed controls in place. An
        # explicit grid_forget unmaps the focused button on each resize.
        # Both branches set the full padding/placement to avoid carrying
        # compact-only spacing into the wide arrangement.
        for col in range(5):
            footer.grid_columnconfigure(col, weight=0, minsize=0)
        if narrow:
            # Preserve the same four widget instances/focus targets in a
            # compact two-by-two arrangement if their actual DPI widths no
            # longer fit the normal single row.
            footer.grid_columnconfigure(0, weight=1)
            footer.grid_columnconfigure(1, weight=1)
            for index, w in enumerate(actions):
                w.grid(row=index // 2, column=index % 2, sticky="ew",
                       padx=(0, 7) if index % 2 == 0 else 0, pady=(0, 5) if index < 2 else 0)
        else:
            footer.grid_columnconfigure(2, weight=1)
            clear_button.grid(row=0, column=0, sticky="w", padx=0, pady=0)
            folder_button.grid(row=0, column=1, sticky="w", padx=(7, 0), pady=0)
            refresh_button.grid(row=0, column=3, sticky="e", padx=(0, 7), pady=0)
            copy_button.grid(row=0, column=4, sticky="e", padx=0, pady=0)

    footer.bind("<Configure>", lambda event: layout_footer(int(event.width)), add="+")
    layout_footer(880)
    query_var.trace_add("write", lambda *_args: refresh())

    def close() -> None:
        window._diagnostic_log_window = None
        dialog.destroy()

    dialog.protocol("WM_DELETE_WINDOW", close)
    refresh()


def _show_settings(window, engine_module) -> None:
    existing = getattr(window, "_settings_window", None)
    if _window_exists(existing):
        existing.deiconify()
        existing.lift()
        return

    preferences = load_workspace_preferences(engine_module)
    health = disk_health(engine_module)
    dialog = tk.Toplevel(window)
    window._settings_window = dialog
    dialog.title("工作台设置 · Galaxy Local Engine")
    scale = max(1.0, float(dialog.tk.call("tk", "scaling")) / (96.0 / 72.0))
    dialog.geometry(f"{min(round(760 * scale), dialog.winfo_screenwidth() - 40)}x{min(720, dialog.winfo_screenheight() - 90)}")
    dialog.minsize(min(680, dialog.winfo_screenwidth() - 40), 460)
    dialog.configure(bg=ui.BG)
    dialog.transient(window)

    shell = tk.Frame(dialog, bg=ui.BG, padx=20, pady=18)
    shell.pack(fill="both", expand=True)
    from desktop_appearance import show_appearance_dialog
    heading = tk.Frame(shell, bg=ui.BG)
    heading.pack(fill="x")
    ui._label(heading, "工作台设置", size="title_sm", weight="bold", bg=ui.BG).pack(side="left")
    appearance_button = ui.ActionButton(heading, text="外观", kind="secondary", compact=True,
                                        command=lambda: show_appearance_dialog(dialog, opener=appearance_button))
    appearance_button.pack(side="right")
    # Keep the primary header and footer fixed; explanatory copy belongs
    # inside the same single scroll surface as the controls.
    from desktop_native_v17 import _scroll_surface
    from desktop_design_tokens import LAYOUT
    viewport, content = _scroll_surface(shell, bg=ui.BG, padding=0)
    viewport.pack(fill="both", expand=True, pady=(LAYOUT["inline"], 0))
    introduction = ui._label(
        content, "下载规则从新任务生效；不改变解析、登录、画质或 FFmpeg。",
        size="caption", color=ui.MUTED, bg=ui.BG, anchor="w", justify="left", wraplength=620,
    )
    introduction.pack(fill="x", pady=(0, LAYOUT["inline"]))
    card = tk.Frame(content, bg=ui.PANEL, padx=16, pady=14, highlightthickness=1, highlightbackground=ui.BORDER)
    card.pack(fill="x")
    # Retain the existing Galaxy combobox colors, focused native popup and
    # arrow behavior; increase only this dialog's physical input padding.
    combo_style = "Settings.Galaxy.TCombobox"
    style = ttk.Style(dialog)
    from desktop_design_tokens import target_padding
    # Real font metrics vary between platform font fallbacks and Tk builds.
    # A fixed 10px pad measured only 42px on the hosted Linux desktop.
    combo_font = tkfont.Font(master=dialog, font=style.lookup(combo_style, "font") or "TkDefaultFont")
    combo_padding = max(12, target_padding(combo_font.metrics("linespace"), compact=True))
    style.configure(combo_style, padding=(10, combo_padding))

    def selector(parent, variable, values, width):
        return ttk.Combobox(parent, textvariable=variable, values=values, state="readonly", width=width, style=combo_style)

    def titled_selector(parent, label, variable, values, width):
        ui._label(parent, label, size="caption", color=ui.MUTED).pack(anchor="w")
        selector(parent, variable, values, width).pack(fill="x", pady=(LAYOUT["micro"], 0))

    def unit_selector(parent, label, variable, values, width, unit):
        caption = ui._label(parent, label, size="body_sm", color=ui.MUTED)
        control = selector(parent, variable, values, width)
        suffix = ui._label(parent, unit, size="caption", color=ui.MUTED)
        caption.grid(row=0, column=0, sticky="w", padx=(0, 6))
        control.grid(row=0, column=1, sticky="ew")
        suffix.grid(row=0, column=2, sticky="w", padx=(5, 0))
        return caption, control, suffix

    style_var = tk.StringVar(value=manager.STYLE_LABELS.get(str(preferences["outputNameStyle"]), manager.STYLE_LABELS["title-id"]))
    source_var = tk.BooleanVar(value=bool(preferences["organizeBySource"]))
    history_var = tk.BooleanVar(value=bool(preferences["historyEnabled"]))
    history_limit_var = tk.StringVar(value=str(preferences["historyLimit"]))
    retry_var = tk.StringVar(value=RETRY_LABELS.get(str(preferences["networkRetryProfile"]), RETRY_LABELS["standard"]))
    rate_var = tk.StringVar(value=RATE_LABELS.get(int(preferences["rateLimitMbps"]), "不限速"))
    fragments_var = tk.StringVar(value=str(preferences["concurrentFragments"]))
    completion_var = tk.BooleanVar(value=bool(preferences["completionAlert"]))
    log_var = tk.BooleanVar(value=bool(preferences["diagnosticLogEnabled"]))
    log_limit_var = tk.StringVar(value=str(preferences["diagnosticLogLimitKb"]))
    disk_warning_var = tk.StringVar(value=str(preferences["lowDiskWarningGb"]))

    file_row = tk.Frame(card, bg=ui.PANEL)
    file_row.pack(fill="x")
    left = tk.Frame(file_row, bg=ui.PANEL)
    right = tk.Frame(file_row, bg=ui.PANEL)
    ui._label(left, "文件命名", size="body", weight="bold").pack(anchor="w")
    selector(left, style_var, tuple(manager.STYLE_KEYS), 24).pack(fill="x", pady=(6, 0))
    ui._label(right, "下载历史", size="body", weight="bold").pack(anchor="w")
    history_line = tk.Frame(right, bg=ui.PANEL)
    history_line.pack(fill="x", pady=(6, 0))
    history_check = tk.Frame(history_line, bg=ui.PANEL)
    _checkbutton(history_check, "记录历史", history_var).pack(fill="x")
    history_value = tk.Frame(history_line, bg=ui.PANEL)
    unit_selector(history_value, "保留", history_limit_var, ("20", "50", "80", "150", "300"), 5, "条")
    _settings_columns(history_line, (history_check, history_value), gap=8)
    _settings_columns(file_row, (left, right), gap=16, align_top=True)
    _checkbutton(card, "按来源解析器建立子目录（例如 YouTube、Bilibili）", source_var).pack(fill="x", pady=(8, 0))
    ui._label(card, "关闭历史只会停止新增记录，不会删除现有历史或文件。", size="caption", color=ui.SUBTLE,
              wraplength=620, justify="left", anchor="w").pack(fill="x", pady=(4, 0))

    ui._divider(card).pack(fill="x", pady=(13, 11))
    ui._label(card, "网络与重试", size="body", weight="bold").pack(anchor="w")
    network = tk.Frame(card, bg=ui.PANEL)
    network.pack(fill="x", pady=(7, 0))
    retry_cell = tk.Frame(network, bg=ui.PANEL)
    fragments_cell = tk.Frame(network, bg=ui.PANEL)
    rate_cell = tk.Frame(network, bg=ui.PANEL)
    titled_selector(retry_cell, "重试策略", retry_var, tuple(RETRY_KEYS), 19)
    titled_selector(fragments_cell, "并发分片", fragments_var, ("1", "2", "4", "8", "16"), 8)
    titled_selector(rate_cell, "速度上限", rate_var, tuple(RATE_KEYS), 12)
    _settings_columns(network, (retry_cell, fragments_cell, rate_cell))
    ui._label(card, "默认：标准重试 / 4 分片 / 不限速。弱网增强只在你选择后生效。", size="caption", color=ui.SUBTLE,
              wraplength=620, justify="left", anchor="w").pack(fill="x", pady=(6, 0))

    ui._divider(card).pack(fill="x", pady=(13, 11))
    ui._label(card, "本机运行与诊断", size="body", weight="bold").pack(anchor="w")
    color = ui.DANGER if bool(health["warning"]) else ui.CYAN
    ui._label(card, f"downloads 可用空间 {_human_gb(health['freeBytes'])} · 总容量 {_human_gb(health['totalBytes'])}",
              size="body_sm", weight="bold", color=color, wraplength=620, justify="left", anchor="w").pack(fill="x", pady=(6, 0))
    runtime_options = tk.Frame(card, bg=ui.PANEL)
    runtime_options.pack(fill="x", pady=(8, 0))
    completion_cell = tk.Frame(runtime_options, bg=ui.PANEL)
    disk_cell = tk.Frame(runtime_options, bg=ui.PANEL)
    _checkbutton(completion_cell, "任务完成/失败时提示音 + 任务栏闪烁", completion_var).pack(fill="x")
    disk_fields = unit_selector(disk_cell, "低空间提醒", disk_warning_var, ("0", "1", "2", "5", "10", "20", "50"), 5, "GB")
    log_check = tk.Frame(runtime_options, bg=ui.PANEL)
    log_value = tk.Frame(runtime_options, bg=ui.PANEL)
    _checkbutton(log_check, "启用本机诊断日志（默认关闭）", log_var).pack(fill="x")
    log_fields = unit_selector(log_value, "上限", log_limit_var, ("128", "256", "512", "1024", "2048"), 7, "KB")
    runtime_options.update_idletasks()
    # The two numerical fields share real measured label/control columns.
    # Match edges and units at native DPI without hard-coded font widths.
    label_width = max(disk_fields[0].winfo_reqwidth(), log_fields[0].winfo_reqwidth()) + 6
    value_width = max(disk_fields[1].winfo_reqwidth(), log_fields[1].winfo_reqwidth())
    for group in (disk_cell, log_value):
        group.grid_columnconfigure(0, minsize=label_width)
        group.grid_columnconfigure(1, minsize=value_width)
    runtime_options.update_idletasks()
    option_groups = (completion_cell, disk_cell, log_check, log_value)
    option_gap = LAYOUT["content"]
    paired_request = (max(completion_cell.winfo_reqwidth(), log_check.winfo_reqwidth()) +
                      max(disk_cell.winfo_reqwidth(), log_value.winfo_reqwidth()) + option_gap)
    paired = None

    def fit_runtime_options(event=None):
        nonlocal paired
        width = event.width if event is not None else runtime_options.winfo_width()
        wide = width >= paired_request
        if wide == paired:
            return
        paired = wide
        runtime_options.grid_columnconfigure(0, weight=1)
        runtime_options.grid_columnconfigure(1, weight=1 if wide else 0)
        final_row = 1 if wide else len(option_groups) - 1
        for index, group in enumerate(option_groups):
            row, column = divmod(index, 2) if wide else (index, 0)
            # Keep the original creation/focus order and reconfigure in place.
            group.grid(row=row, column=column, sticky="ew",
                       padx=(0, option_gap) if wide and column == 0 else 0,
                       pady=(0, 7) if row < final_row else 0)

    runtime_options.bind("<Configure>", fit_runtime_options, add="+")
    fit_runtime_options()
    ui._label(card, "诊断日志会自动移除 URL 凭据、query、fragment 和常见 token/cookie 字段；关闭后不再新增日志。",
              size="caption", color=ui.SUBTLE, wraplength=620, justify="left", anchor="w").pack(fill="x", pady=(5, 0))

    ui._divider(card).pack(fill="x", pady=(13, 10))
    preview_var = tk.StringVar()
    ui._label(card, "输出预览", size=8, weight="bold", color=ui.MUTED).pack(anchor="w")
    ui._label(card, variable=preview_var, size="caption", color=ui.SUBTLE, wraplength=620, justify="left", anchor="w").pack(fill="x", pady=(5, 0))

    def update_preview(*_args) -> None:
        style_key = manager.STYLE_KEYS.get(style_var.get(), "title-id")
        filename = {
            "title": "示例标题.mp4",
            "id-title": "abc123 - 示例标题.mp4",
            "title-id": "示例标题 [abc123].mp4",
        }[style_key]
        path = f"downloads/YouTube/{filename}" if source_var.get() else f"downloads/{filename}"
        retry = RETRY_KEYS.get(retry_var.get(), "standard")
        retry_settings = retry_profile_settings(retry)
        preview_var.set(
            f"{path}   ·   {fragments_var.get()} 分片   ·   {rate_var.get()}   ·   "
            f"重试 {retry_settings['retries']} / 分片 {retry_settings['fragmentRetries']}"
        )

    for variable in (style_var, source_var, retry_var, rate_var, fragments_var):
        variable.trace_add("write", update_preview)
    update_preview()

    status_var = tk.StringVar(value="修改后点击保存")
    saved_preferences = dict(preferences)

    def current_preferences():
        return {
            "outputNameStyle": manager.STYLE_KEYS.get(style_var.get(), "title-id"),
            "organizeBySource": bool(source_var.get()),
            "historyEnabled": bool(history_var.get()),
            "historyLimit": int(history_limit_var.get() or 80),
            "networkRetryProfile": RETRY_KEYS.get(retry_var.get(), "standard"),
            "rateLimitMbps": int(RATE_KEYS.get(rate_var.get(), 0)),
            "concurrentFragments": int(fragments_var.get() or 4),
            "completionAlert": bool(completion_var.get()),
            "diagnosticLogEnabled": bool(log_var.get()),
            "diagnosticLogLimitKb": int(log_limit_var.get() or 512),
            "lowDiskWarningGb": int(disk_warning_var.get() or 0),
        }

    def pending_change(*_args):
        try:
            dirty = current_preferences() != saved_preferences
        except (TypeError, ValueError):
            dirty = True
        status_var.set("设置已修改 · 尚未保存" if dirty else "当前选项与已保存设置一致")
        status_label.configure(fg=ui.MUTED)

    def save() -> None:
        nonlocal saved_preferences
        try:
            cleaned = save_workspace_preferences(engine_module, current_preferences())
        except (OSError, ValueError, TypeError, RuntimeError):
            status_var.set("保存失败，请检查设置目录后重试")
            status_label.configure(fg=ui.DANGER)
            return
        saved_preferences = dict(cleaned)
        window.set_status(
            window.status_var.get(),
            "工作台设置已保存。网络、文件组织和提醒选项从下一项新任务开始生效。",
        )
        style_var.set(manager.STYLE_LABELS[str(cleaned["outputNameStyle"])])
        source_var.set(bool(cleaned["organizeBySource"]))
        history_var.set(bool(cleaned["historyEnabled"]))
        history_limit_var.set(str(cleaned["historyLimit"]))
        retry_var.set(RETRY_LABELS[str(cleaned["networkRetryProfile"])])
        rate_var.set(RATE_LABELS[int(cleaned["rateLimitMbps"])])
        fragments_var.set(str(cleaned["concurrentFragments"]))
        completion_var.set(bool(cleaned["completionAlert"]))
        log_var.set(bool(cleaned["diagnosticLogEnabled"]))
        log_limit_var.set(str(cleaned["diagnosticLogLimitKb"]))
        disk_warning_var.set(str(cleaned["lowDiskWarningGb"]))
        status_var.set("设置已保存 · 下载规则下项生效")
        status_label.configure(fg=ui.SUCCESS)

    def reset() -> None:
        defaults = DEFAULT_WORKSPACE_PREFERENCES
        style_var.set(manager.STYLE_LABELS[str(defaults["outputNameStyle"])])
        source_var.set(bool(defaults["organizeBySource"]))
        history_var.set(bool(defaults["historyEnabled"]))
        history_limit_var.set(str(defaults["historyLimit"]))
        retry_var.set(RETRY_LABELS[str(defaults["networkRetryProfile"])])
        rate_var.set(RATE_LABELS[int(defaults["rateLimitMbps"])])
        fragments_var.set(str(defaults["concurrentFragments"]))
        completion_var.set(bool(defaults["completionAlert"]))
        log_var.set(bool(defaults["diagnosticLogEnabled"]))
        log_limit_var.set(str(defaults["diagnosticLogLimitKb"]))
        disk_warning_var.set(str(defaults["lowDiskWarningGb"]))
        status_var.set("已恢复默认值 · 尚未保存")
        status_label.configure(fg=ui.MUTED)

    footer = tk.Frame(shell, bg=ui.BG)
    footer.pack(before=viewport, side="bottom", fill="x", pady=(8, 0))
    status_label = ui._label(footer, variable=status_var, size="caption", color=ui.MUTED,
                             bg=ui.BG, anchor="w", justify="left", wraplength=620)
    status_label.pack(fill="x", pady=(0, 4))
    for variable in (style_var, source_var, history_var, history_limit_var, retry_var, rate_var,
                     fragments_var, completion_var, log_var, log_limit_var, disk_warning_var):
        variable.trace_add("write", pending_change)
    footer_actions = tk.Frame(footer, bg=ui.BG)
    footer_actions.pack(fill="x")
    ui.ActionButton(footer_actions, text="恢复默认", command=reset, kind="ghost", compact=True).pack(side="left")
    ui.ActionButton(footer_actions, text="查看诊断日志", command=lambda: _show_diagnostic_log(window, engine_module), kind="ghost", compact=True).pack(side="left", padx=(7, 0))
    ui.ActionButton(footer_actions, text="保存设置", command=save, kind="primary", compact=True).pack(side="right")

    def wrap_settings(event):
        # Tk's requested label width includes its own padding and borders.
        # On a small high-DPI viewport, subtract both the card and label
        # insets rather than wrapping at the outer label width.
        def insets(widget):
            return 2 * sum(widget.winfo_pixels(widget.cget(option))
                           for option in ("padx", "bd", "highlightthickness"))
        width = max(1, event.width - insets(card))
        for label in card.winfo_children():
            if isinstance(label, tk.Label) and int(label.cget("wraplength") or 0) > 0:
                wrap = max(1, width - insets(label))
                if int(label.cget("wraplength")) != wrap:
                    label.configure(wraplength=wrap)

    def wrap_intro(event):
        width = max(120, event.width - 4)
        if int(introduction.cget("wraplength")) != width:
            introduction.configure(wraplength=width)

    def wrap_status(event):
        width = max(120, event.width - 4)
        if int(status_label.cget("wraplength")) != width:
            status_label.configure(wraplength=width)

    content.bind("<Configure>", wrap_intro, add="+")
    footer.bind("<Configure>", wrap_status, add="+")
    card.bind("<Configure>", wrap_settings, add="+")

    def close() -> None:
        window._settings_window = None
        dialog.destroy()

    dialog.protocol("WM_DELETE_WINDOW", close)


def install_desktop_runtime(engine_module):
    """Layer v0.13 network controls, storage health and diagnostics on v0.12."""
    window_cls = engine_module.EngineWindow
    if getattr(window_cls, "_galaxy_desktop_runtime_installed", False):
        return window_cls

    register_desktop_presenter(
        window_cls, "settings", "desktop-runtime", lambda window: _show_settings(window, engine_module), order=130
    )

    def job_lines_hook(window, lines: list[tuple[str, str]]) -> list[tuple[str, str]]:
        if getattr(window, "job", None) is None:
            return lines
        preferences = load_workspace_preferences(engine_module)
        retry_key = str(preferences["networkRetryProfile"])
        rate = int(preferences["rateLimitMbps"])
        return [
            *lines,
            ("网络重试", RETRY_LABELS.get(retry_key, retry_key)),
            ("并发分片", str(preferences["concurrentFragments"])),
            ("速度上限", RATE_LABELS.get(rate, f"{rate} Mbps")),
        ]

    register_job_lines_hook(window_cls, "desktop-runtime", job_lines_hook, order=130)

    def sync_storage(window, force: bool = False) -> None:
        now = __import__("time").monotonic()
        if not force and now < float(getattr(window, "_storage_next_refresh", 0.0) or 0.0):
            return
        window._storage_next_refresh = now + 5.0
        health = disk_health(engine_module)
        button = getattr(window, "_storage_button", None)
        if button is None:
            return
        warning = bool(health["warning"])
        window._storage_warning = warning
        # A changing capacity or warning must not squeeze the navigation
        # rail or silently clip the existing value and unit.
        label = ("磁盘不足" if warning else "磁盘") + f"\n{_human_gb(health['freeBytes'])}"
        foreground = ui.WARNING if warning else ui.MUTED
        active_foreground = ui.WARNING if warning else ui.TEXT
        if (str(button.cget("text")) != label or str(button.cget("fg")) != foreground
                or str(button.cget("activeforeground")) != active_foreground):
            button.configure(text=label, fg=foreground, activeforeground=active_foreground)

    def after_build_ui(window) -> None:
        actions = window._copy_diag_button.master
        window._diagnostic_log_button = ui.ActionButton(
            actions,
            text="日志",
            command=lambda: _show_diagnostic_log(window, engine_module),
            kind="ghost",
            compact=True,
        )
        window._diagnostic_log_button.pack(side="left", padx=(8, 0))
        window._storage_button = ui.ActionButton(
            actions,
            text="磁盘 —",
            command=lambda: show_desktop_presenter(window, "settings"),
            kind="ghost",
            compact=True,
        )
        window._storage_button.pack(side="left", padx=(8, 0))
        window._storage_next_refresh = 0.0
        sync_storage(window, force=True)

    def queue_tick_hook(window) -> None:
        sync_storage(window)

    register_after_build_ui_hook(window_cls, "desktop-runtime", after_build_ui, order=130)
    register_queue_tick_hook(window_cls, "desktop-runtime", queue_tick_hook, order=130)
    window_cls._galaxy_desktop_runtime_installed = True
    return window_cls
