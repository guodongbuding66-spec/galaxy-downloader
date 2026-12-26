from __future__ import annotations

import tkinter as tk
import tkinter.font as tkfont
import webbrowser
from tkinter import ttk

from desktop_design_tokens import COLOR, LAYOUT, TYPE, font, target_padding
from desktop_hooks import run_after_build_ui_hooks
from media_policy import aria2c_available

NATIVE_UI_REVISION = "1.8.0"
ui = None


def _label(master, text=None, *, variable=None, size="body", weight="normal", color=None, bg=None, **kwargs):
    return ui._label(
        master,
        text,
        variable=variable,
        size=size,
        weight=weight,
        color=color or ui.TEXT,
        bg=bg or ui.PANEL,
        **kwargs,
    )


def _hairline(master, *, bg=None):
    return tk.Frame(master, height=1, bg=bg or ui.BORDER_SOFT)


def _brand_mark(canvas: tk.Canvas) -> None:
    canvas.delete("all")
    canvas.create_arc(6, 6, 42, 42, start=42, extent=278, style="arc", outline=ui.TEXT, width=4)
    canvas.create_line(28, 24, 42, 24, fill=ui.TEXT, width=4, capstyle="round")
    canvas.create_line(33, 12, 33, 31, fill=ui.ACCENT, width=4, capstyle="round")
    canvas.create_line(27, 25, 33, 31, 39, 25, fill=ui.ACCENT, width=4, joinstyle="round", capstyle="round")
    canvas.create_line(26, 37, 41, 37, fill=ui.ACCENT, width=3, capstyle="round")


def _make_titlebar_icon(master: tk.Misc, size: int = 32) -> tk.PhotoImage:
    image = tk.PhotoImage(master=master, width=size, height=size)
    image.put(ui.BG, to=(0, 0, size, size))
    white = ui.TEXT
    blue = ui.ACCENT
    import math

    cx = cy = size / 2
    outer = size * 0.39
    inner = size * 0.29
    for y in range(size):
        for x in range(size):
            dx, dy = x + 0.5 - cx, y + 0.5 - cy
            distance = (dx * dx + dy * dy) ** 0.5
            angle = math.degrees(math.atan2(dy, dx)) % 360
            if inner <= distance <= outer and not (315 <= angle or angle <= 38):
                image.put(white, (x, y))
    bar_y = int(size * 0.50)
    image.put(white, to=(int(size * 0.53), bar_y, int(size * 0.84), bar_y + max(2, size // 11)))
    shaft_x0, shaft_x1 = int(size * 0.64), int(size * 0.75)
    image.put(blue, to=(shaft_x0, int(size * 0.24), shaft_x1, int(size * 0.65)))
    mid = int(size * 0.695)
    for offset in range(max(2, int(size * 0.15))):
        y = int(size * 0.55) + offset
        image.put(blue, to=(mid - offset, y, mid + offset + 1, y + 1))
    image.put(blue, to=(int(size * 0.54), int(size * 0.78), int(size * 0.85), int(size * 0.86)))
    return image


def _configure_styles(window) -> None:
    style = ttk.Style(window)
    try:
        style.theme_use("clam")
    except tk.TclError:
        pass
    # Keep the native clam geometry, arrows, thumb behavior and focus
    # semantics; replace the default light desktop theme colors only.
    scroll = "Galaxy.Vertical.TScrollbar"
    style.configure(
        scroll, troughcolor=ui.PANEL, background=COLOR["scroll_thumb"],
        bordercolor=ui.PANEL, arrowcolor=ui.MUTED, lightcolor=COLOR["scroll_thumb"],
        darkcolor=COLOR["scroll_thumb"], arrowsize=12, width=14,
    )
    style.map(scroll, background=[("pressed", COLOR["scroll_thumb_hover"]), ("active", COLOR["scroll_thumb_hover"])],
              lightcolor=[("active", COLOR["scroll_thumb_hover"])],
              darkcolor=[("active", COLOR["scroll_thumb_hover"])])
    style.configure(
        "Galaxy.Horizontal.TProgressbar",
        troughcolor=ui.PANEL_3,
        background=ui.ACCENT,
        bordercolor=ui.PANEL_3,
        lightcolor=ui.ACCENT,
        darkcolor=ui.ACCENT,
        thickness=9,
    )
    style.configure(
        "Galaxy.TCombobox",
        fieldbackground=ui.PANEL_3,
        background=ui.PANEL_3,
        foreground=ui.TEXT,
        arrowcolor=ui.MUTED,
        bordercolor=ui.BORDER,
        lightcolor=ui.BORDER,
        darkcolor=ui.BORDER,
        padding=(10, 9),
        font=font("body_sm"),
    )
    style.map(
        "Galaxy.TCombobox",
        fieldbackground=[("readonly", ui.PANEL_3), ("disabled", ui.PANEL_2)],
        foreground=[("readonly", ui.TEXT), ("disabled", ui.SUBTLE)],
        selectbackground=[("readonly", ui.PANEL_3)],
        selectforeground=[("readonly", ui.TEXT)],
        bordercolor=[("focus", ui.FOCUS)],
    )


def _status_item(master, label: str, ready: bool, *, optional: bool = False) -> tk.Frame:
    row = tk.Frame(master, bg=ui.PANEL, pady=3)
    dot = tk.Canvas(row, width=12, height=12, bg=ui.PANEL, bd=0, highlightthickness=0)
    color = ui.SUCCESS if ready else (ui.SUBTLE if optional else ui.DANGER)
    dot.create_oval(2, 2, 10, 10, fill=color, outline="")
    dot.pack(side="left")
    _label(row, label, size="body_sm", color=ui.MUTED).pack(side="left", padx=(8, 0))
    return row


def _metric(master, title: str, variable: tk.Variable) -> tk.Frame:
    cell = tk.Frame(master, bg=ui.PANEL_2, padx=14, pady=10, highlightthickness=1, highlightbackground=ui.BORDER_SOFT)
    _label(cell, title, size="caption", color=ui.SUBTLE, bg=ui.PANEL_2).pack(anchor="w")
    _label(cell, variable=variable, size="title_sm", weight="bold", bg=ui.PANEL_2).pack(anchor="w", pady=(3, 0))
    return cell


def _scroll_surface(parent, *, bg, padding=12):
    """Independently scrollable content; never clip expanded settings."""
    outer = tk.Frame(parent, bg=bg)
    outer.grid_columnconfigure(0, weight=1)
    outer.grid_rowconfigure(0, weight=1)
    canvas = tk.Canvas(outer, bg=bg, bd=0, highlightthickness=0, takefocus=True, width=1, height=1)
    scroll_style = "Galaxy.Vertical.TScrollbar"
    bar = ttk.Scrollbar(outer, orient="vertical", command=canvas.yview, style=scroll_style)
    # Reserve the same gutter even when there is no scrolling. This avoids
    # width/height feedback loops caused by hiding/reappearing scrollbars.
    outer.grid_columnconfigure(1, minsize=bar.winfo_reqwidth())

    def update_bar(first, last):
        bar.set(first, last)
        needed = float(first) > 0 or float(last) < 1
        if needed and bar.winfo_manager() != "grid":
            bar.grid()
        elif not needed and bar.winfo_manager() == "grid":
            bar.grid_remove()

    canvas.configure(yscrollcommand=update_bar)
    canvas.grid(row=0, column=0, sticky="nsew")
    bar.grid(row=0, column=1, sticky="ns")
    inner = tk.Frame(canvas, bg=bg, padx=padding, pady=padding)
    item = canvas.create_window(0, 0, anchor="nw", window=inner)
    def fit(_event=None):
        canvas.configure(scrollregion=canvas.bbox("all"))
    inner.bind("<Configure>", fit, add="+")
    canvas.bind("<Configure>", lambda event: canvas.itemconfigure(item, width=event.width), add="+")
    canvas.bind("<Prior>", lambda _event: canvas.yview_scroll(-1, "pages"), add="+")
    canvas.bind("<Next>", lambda _event: canvas.yview_scroll(1, "pages"), add="+")
    canvas.bind("<MouseWheel>", lambda event: canvas.yview_scroll(-1 if event.delta > 0 else 1, "units"), add="+")
    top = parent.winfo_toplevel()
    root = parent._root()
    top_bindings: list[tuple[str, str]] = []
    pending_reveal: str | None = None
    disposed = False

    def cancel_reveal() -> None:
        nonlocal pending_reveal
        callback = pending_reveal
        pending_reveal = None
        if callback is not None:
            try:
                root.after_cancel(callback)
            except tk.TclError:
                pass

    def wheel(event):
        if disposed:
            return
        widget = event.widget
        if isinstance(widget, (tk.Text, tk.Listbox, ttk.Combobox, ttk.Treeview)):
            return
        while widget is not None:
            if widget is inner:
                delta = -1 if getattr(event, "num", None) == 4 or getattr(event, "delta", 0) > 0 else 1
                if canvas.yview() != (0.0, 1.0):
                    canvas.yview_scroll(delta, "units")
                    return "break"
                return
            widget = getattr(widget, "master", None)
    for event_name in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
        binding = top.bind(event_name, wheel, add="+")
        if binding:
            top_bindings.append((event_name, binding))

    def focus_in(event):
        nonlocal pending_reveal
        if disposed:
            return
        focused = event.widget
        ancestor = getattr(focused, "master", None)
        while ancestor is not None and ancestor is not inner:
            ancestor = getattr(ancestor, "master", None)
        if ancestor is not inner:
            return

        cancel_reveal()

        def reveal():
            nonlocal pending_reveal
            pending_reveal = None
            try:
                # A transient page may be replaced under the same Tk path.
                # Check actual object identity, not only a surviving path.
                if (disposed or not canvas.winfo_exists() or not focused.winfo_exists()
                        or root.nametowidget(str(canvas)) is not canvas
                        or root.nametowidget(str(focused)) is not focused
                        or not focused.winfo_ismapped() or focused.focus_get() is not focused):
                    return
                bounds = canvas.bbox("all")
                if bounds is None or bounds[3] <= bounds[1]:
                    return
                viewport = canvas.winfo_height()
                view_top = canvas.canvasy(0)
                top = canvas.canvasy(focused.winfo_rooty() - canvas.winfo_rooty())
                bottom = top + focused.winfo_height()
                # Tab/Shift-Tab can enter mapped widgets outside an embedded
                # canvas viewport. Reveal without changing the focus or
                # scrolling the other independent workbench surfaces.
                if top < view_top:
                    target = top
                elif bottom > view_top + viewport:
                    target = bottom - viewport
                else:
                    return
                if focused.winfo_height() > viewport:
                    target = top
                canvas.yview_moveto((target - bounds[1]) / (bounds[3] - bounds[1]))
            except (KeyError, tk.TclError):
                pass  # The page/window or a native popup may have changed.

        try:
            # Tk destroys command names registered on the departing canvas,
            # even if its after-idle event has not yet been delivered.
            pending_reveal = root.after_idle(reveal)
        except tk.TclError:
            pending_reveal = None

    focus_binding = top.bind("<FocusIn>", focus_in, add="+")
    if focus_binding:
        top_bindings.append(("<FocusIn>", focus_binding))

    def dispose(event) -> None:
        nonlocal disposed
        if event.widget is not canvas or disposed:
            return
        disposed = True
        cancel_reveal()
        # Only remove this particular surface's additive handlers. Other
        # independent panes in the same Toplevel must keep scrolling.
        for sequence, binding in top_bindings:
            try:
                top.unbind(sequence, binding)
            except tk.TclError:
                pass  # The containing Toplevel may also be disappearing.
        top_bindings.clear()

    canvas.bind("<Destroy>", dispose, add="+")
    return outer, inner


def _compact_shell_action(button):
    """Keep a real 44px target without doubling the focus/border allowance."""
    line = int(tkfont.Font(master=button, font=button.cget("font")).metrics("linespace"))
    border = 2 * (int(button.cget("bd")) + int(button.cget("highlightthickness")))
    padding = max(4, (44 - line - border + 1) // 2)
    button._normal_pady = padding
    button.configure(pady=padding)


def _nav_icon(window, key: str):
    # Small consistent linear icons rendered at the current native DPI.
    ratio = max(1.0, float(window.tk.call("tk", "scaling")) / (96.0 / 72.0))
    side = max(16, round(16 * ratio))
    gap = max(6, round(6 * ratio))
    stroke = max(1, round(1.35 * ratio))
    image = tk.PhotoImage(master=window, width=side + gap, height=side)

    def path(points):
        for (x0, y0), (x1, y1) in zip(points, points[1:]):
            for step in range(side + 1):
                t = step / side
                x = round((x0 + (x1 - x0) * t) * (side - stroke) / 16)
                y = round((y0 + (y1 - y0) * t) * (side - stroke) / 16)
                image.put(ui.MUTED, to=(x, y, min(side, x+stroke), min(side, y+stroke)))

    glyphs = {
        "在线": (((2, 5), (5, 2), (11, 2), (14, 5), (14, 11), (11, 14), (5, 14), (2, 11), (2, 5)),
                   ((2, 8), (14, 8)), ((8, 2), (5, 5), (5, 11), (8, 14), (11, 11), (11, 5), (8, 2))),
        "复制": (((6, 1), (14, 1), (14, 10)), ((2, 5), (10, 5), (10, 15), (2, 15), (2, 5))),
        "设置": (((2, 4), (14, 4)), ((2, 8), (14, 8)), ((2, 12), (14, 12)),
                   ((5, 2), (5, 6)), ((10, 6), (10, 10)), ((6, 10), (6, 14))),
        "日志": (((3, 1), (12, 1), (14, 3), (14, 15), (3, 15), (3, 1)),
                   ((6, 5), (11, 5)), ((6, 8), (11, 8)), ((6, 11), (11, 11))),
        "磁盘": (((2, 3), (14, 3), (14, 13), (2, 13), (2, 3)), ((2, 9), (14, 9)), ((5, 11), (6, 11))),
        "工具": (((2, 2), (6, 2), (6, 6), (2, 6), (2, 2)), ((10, 2), (14, 2), (14, 6), (10, 6), (10, 2)),
                   ((2, 10), (6, 10), (6, 14), (2, 14), (2, 10)), ((10, 10), (14, 10), (14, 14), (10, 14), (10, 10))),
        "去水印": (((2, 10), (8, 3), (14, 8), (8, 14), (5, 14), (2, 10)), ((6, 6), (11, 11)), ((8, 14), (15, 14))),
    }
    for line in glyphs.get(key, glyphs["工具"]):
        path(line)
    return image


def _flatten_navigation(window, parent):
    icons = []
    for button in parent.winfo_children():
        if not isinstance(button, ui.ActionButton):
            continue
        text = str(button.cget("text"))
        key = next((value for value in ("在线", "复制", "设置", "日志", "磁盘", "工具", "去水印") if text.startswith(value)), "工具")
        icon = _nav_icon(window, key)
        icons.append(icon)
        button._base = ui.BG
        button._hover = ui.PANEL_3
        button._outline = ui.BG
        button.configure(image=icon, compound="left", anchor="w", padx=7,
                         bg=ui.BG, fg=ui.MUTED, activebackground=ui.PANEL_3,
                         activeforeground=ui.TEXT, highlightbackground=ui.BG)
        _compact_shell_action(button)
    window._galaxy_nav_icons = icons


def _arrange_buttons(parent, *, columns=2, leading=None, compact=False):
    """Reflow controls registered by legacy hooks without replacing commands."""
    widgets = [widget for widget in parent.winfo_children() if widget.winfo_manager() == "pack"]
    for widget in widgets:
        widget.pack_forget()
    for col in range(columns):
        parent.grid_columnconfigure(col, weight=1, uniform="action")
    row = 0
    if leading in widgets:
        leading.grid(row=0, column=0, columnspan=columns, sticky="ew", pady=(0, 5 if compact else 8))
        widgets.remove(leading)
        row = 1
    for index, widget in enumerate(widgets):
        if compact and isinstance(widget, ui.ActionButton):
            _compact_shell_action(widget)
        widget.grid(row=row + index // columns, column=index % columns, sticky="ew",
                    padx=1 if compact else 3, pady=1 if compact else 3)


def _build_quick_panel_v17(window, engine_module) -> None:
    import desktop_quick_download as quick

    main = window.cancel_button.master.master
    header = getattr(window, "_galaxy_workbench_header", None)
    first_child = main.winfo_children()[0] if main.winfo_children() else None
    panel = tk.Frame(
        main,
        bg=ui.PANEL_2,
        padx=14,
        pady=12,
        highlightthickness=1,
        highlightbackground=ui.BORDER,
    )
    if header is not None and header.winfo_exists():
        panel.pack(fill="x", after=header, pady=(12, 0))
    elif first_child is not None:
        panel.pack(fill="x", before=first_child, pady=(0, 12))
    else:
        panel.pack(fill="x", pady=(0, 12))
    window._quick_download_panel = panel

    head = tk.Frame(panel, bg=ui.PANEL_2)
    head.pack(fill="x")
    title_block = tk.Frame(head, bg=ui.PANEL_2)
    title_block.pack(side="left", fill="x", expand=True)
    _label(title_block, "快速下载", size="title_sm", weight="bold", bg=ui.PANEL_2).pack(anchor="w")
    _label(
        title_block,
        "粘贴网页链接，本机解析真实图片、视频和音频资源",
        size="body_sm",
        color=ui.MUTED,
        bg=ui.PANEL_2,
    ).pack(anchor="w", pady=(3, 0))
    badge = tk.Label(
        head,
        text="LOCAL",
        font=font("caption", bold=True),
        bg=ui.PANEL_3,
        fg=ui.ACCENT_HOVER,
        padx=9,
        pady=5,
    )
    badge.pack(side="right", anchor="n")

    url_row = tk.Frame(panel, bg=ui.PANEL_2)
    url_row.pack(fill="x", pady=(8, 0))
    url_row.grid_columnconfigure(1, weight=1)
    _label(url_row, "链接", size="caption", color=ui.MUTED, bg=ui.PANEL_2).grid(row=0, column=0, sticky="w", padx=(0, 8))
    window._quick_url_var = tk.StringVar()
    entry = tk.Entry(
        url_row,
        textvariable=window._quick_url_var,
        font=font("body"),
        bg=ui.PANEL_3,
        fg=ui.TEXT,
        insertbackground=ui.TEXT,
        selectbackground=ui.ACCENT,
        selectforeground="#FFFFFF",
        relief="flat",
        bd=0,
        highlightthickness=2,
        highlightbackground=ui.BORDER,
        highlightcolor=ui.FOCUS,
    )
    entry.grid(row=0, column=1, sticky="ew", ipady=9)
    window._quick_url_entry = entry
    paste_button = ui.ActionButton(url_row, text="粘贴", command=lambda: quick._paste_quick_url(window), kind="secondary")
    _compact_shell_action(paste_button)
    paste_button.grid(row=0, column=2, padx=(8, 0))
    window._quick_parse_button = ui.ActionButton(
        url_row,
        text="解析并预览",
        command=lambda: quick._parse_quick_url(window, engine_module),
        kind="primary",
    )
    _compact_shell_action(window._quick_parse_button)
    window._quick_parse_button.grid(row=0, column=3, padx=(8, 0))
    entry.bind("<Return>", lambda _event: quick._parse_quick_url(window, engine_module))

    controls = tk.Frame(panel, bg=ui.PANEL_2)
    controls.pack(fill="x", pady=(8, 0))
    settings = tk.Frame(controls, bg=ui.PANEL_2)
    settings.pack(fill="x")
    login_label = _label(settings, "登录环境", size="caption", color=ui.MUTED, bg=ui.PANEL_2)
    window._quick_browser_var = tk.StringVar(value=quick._BROWSER_BY_KEY["none"])
    login_combo = ttk.Combobox(
        settings, textvariable=window._quick_browser_var, values=tuple(quick._BROWSER_LABELS),
        state="readonly", width=18, style="Galaxy.TCombobox",
    )
    profile_label = _label(settings, "下载方案", size="caption", color=ui.MUTED, bg=ui.PANEL_2)
    window._quick_profile_var = tk.StringVar(value=quick._AUTO_PROFILE_LABEL)
    window._quick_profile_ids = {quick._AUTO_PROFILE_LABEL: ""}
    window._quick_profile_combo = ttk.Combobox(
        settings, textvariable=window._quick_profile_var, values=(quick._AUTO_PROFILE_LABEL,),
        state="readonly", width=19, style="Galaxy.TCombobox",
    )
    refresh = ui.ActionButton(settings, text="刷新",
                              command=lambda: quick._refresh_quick_profiles(window, engine_module),
                              kind="ghost", compact=True)
    _compact_shell_action(refresh)
    settings_layout = None

    def reflow_settings(event=None):
        nonlocal settings_layout
        width = event.width if event is not None else settings.winfo_width()
        required = sum(w.winfo_reqwidth() for w in (login_label, login_combo, profile_label, window._quick_profile_combo, refresh)) + 42
        wide = width >= required
        if wide == settings_layout:
            return
        settings_layout = wide
        for col in range(5):
            settings.grid_columnconfigure(col, weight=0, minsize=0)
        settings.grid_columnconfigure(1, weight=1)
        login_label.grid(row=0, column=0, sticky="w", pady=2)
        if wide:
            settings.grid_columnconfigure(3, weight=1)
            login_combo.grid(row=0, column=1, columnspan=1, sticky="ew", padx=(8, 12), pady=2)
            profile_label.grid(row=0, column=2, sticky="w", pady=2)
            window._quick_profile_combo.grid(row=0, column=3, sticky="ew", padx=(8, 6), pady=2)
            refresh.grid(row=0, column=4, sticky="e", pady=2)
        else:
            login_combo.grid(row=0, column=1, columnspan=2, sticky="ew", padx=(8, 0), pady=2)
            profile_label.grid(row=1, column=0, sticky="w", pady=2)
            window._quick_profile_combo.grid(row=1, column=1, sticky="ew", padx=(8, 8), pady=2)
            refresh.grid(row=1, column=2, sticky="e", pady=2)

    settings.bind("<Configure>", reflow_settings, add="+")
    reflow_settings()
    window._galaxy_quick_settings = settings
    window._galaxy_login_combo = login_combo

    window._quick_state_var = tk.StringVar(value="等待链接 · 不会在后台读取剪贴板或自动联网")
    _label(
        panel,
        variable=window._quick_state_var,
        size="body_sm",
        color=ui.CYAN,
        bg=ui.PANEL_2,
        wraplength=400,
        justify="left",
    ).pack(anchor="w", pady=(8, 0))

    preview_panel = tk.Frame(panel, bg=ui.PANEL_3, padx=15, pady=13, highlightthickness=1, highlightbackground=ui.BORDER)
    window._quick_preview_panel = preview_panel
    window._quick_title_var = tk.StringVar()
    window._quick_meta_var = tk.StringVar()
    _label(preview_panel, variable=window._quick_title_var, size="title_sm", weight="bold", bg=ui.PANEL_3, wraplength=400, justify="left").pack(anchor="w")
    _label(preview_panel, variable=window._quick_meta_var, size="body_sm", color=ui.MUTED, bg=ui.PANEL_3).pack(anchor="w", pady=(4, 10))

    format_row = tk.Frame(preview_panel, bg=ui.PANEL_3)
    format_row.pack(fill="x")
    format_row.grid_columnconfigure(1, weight=1)
    format_row.grid_columnconfigure(3, weight=1)
    _label(format_row, "视频", size="caption", color=ui.SUBTLE, bg=ui.PANEL_3).grid(row=0, column=0, sticky="w")
    window._quick_video_var = tk.StringVar()
    window._quick_video_combo = ttk.Combobox(format_row, textvariable=window._quick_video_var, state="disabled", style="Galaxy.TCombobox")
    window._quick_video_combo.grid(row=0, column=1, sticky="ew", padx=(8, 16))
    _label(format_row, "音频", size="caption", color=ui.SUBTLE, bg=ui.PANEL_3).grid(row=0, column=2, sticky="w")
    window._quick_audio_var = tk.StringVar()
    window._quick_audio_combo = ttk.Combobox(format_row, textvariable=window._quick_audio_var, state="disabled", style="Galaxy.TCombobox")
    window._quick_audio_combo.grid(row=0, column=3, sticky="ew", padx=(8, 0))

    footer = tk.Frame(preview_panel, bg=ui.PANEL_3)
    footer.pack(fill="x", pady=(12, 0))
    _label(
        footer,
        "优先真实 format_id；商品图会尝试原尺寸 CDN 变体并自动回退。",
        size="caption",
        color=ui.SUBTLE,
        bg=ui.PANEL_3,
    ).pack(anchor="w", fill="x", pady=(0, 6))
    window._quick_download_button = ui.ActionButton(
        footer,
        text="下载所选内容",
        command=lambda: quick._submit_quick_download(window, engine_module),
        kind="primary",
    )
    window._quick_download_button.pack(side="right")
    window._quick_caption_button = ui.ActionButton(footer, text="作品文案", command=lambda: quick._show_quick_caption(window), kind="secondary", compact=True)
    window._quick_caption_button.pack(side="left")
    window._quick_caption_button.state(["disabled"])
    window._quick_download_button.state(["disabled"])

    window._quick_preview = None
    window._quick_video_display = {}
    window._quick_audio_display = {}
    quick._bind_quick_url_state(window)
    quick._refresh_quick_profiles(window, engine_module)


def install_native_desktop_v17(engine_module, ui_module):
    global ui
    ui = ui_module
    window_cls = engine_module.EngineWindow
    if getattr(window_cls, "_galaxy_native_v17_installed", False):
        return window_cls
    if not getattr(window_cls, "_galaxy_desktop_ui_installed", False):
        raise RuntimeError("install_native_desktop_v17 requires install_desktop_ui first")

    import desktop_quick_download as quick
    quick._build_quick_panel = _build_quick_panel_v17

    def build_ui(window) -> None:
        window.configure(bg=ui.BG)
        screen_w, screen_h = window.winfo_screenwidth(), window.winfo_screenheight()
        window.geometry(f"{min(1400, max(920, screen_w - 72))}x{min(900, max(560, screen_h - 120))}")
        window.minsize(920, 560)
        window.option_add("*Font", "{Segoe UI} 11")
        # Keep the platform's DPI-derived Tk scaling. V1.6 forced 1.0, which
        # made the native UI physically too small on common 125–200% displays.

        _configure_styles(window)
        icon = _make_titlebar_icon(window, 32)
        window._galaxy_icon = icon
        try:
            window.iconphoto(True, icon)
        except tk.TclError:
            pass

        shell = tk.Frame(window, bg=ui.BG)
        shell.pack(fill="both", expand=True)

        header = tk.Frame(shell, bg=ui.BG, padx=18, pady=6)
        header.pack(fill="x")
        identity = tk.Frame(header, bg=ui.BG)
        identity.pack(side="left", fill="x", expand=True)
        mark = tk.Canvas(identity, width=48, height=48, bg=ui.BG, bd=0, highlightthickness=0)
        mark.pack(side="left", padx=(0, 14))
        _brand_mark(mark)
        copy = tk.Frame(identity, bg=ui.BG)
        copy.pack(side="left", anchor="w")
        _label(copy, "Galaxy Local Engine", size="title", weight="bold", bg=ui.BG).pack(anchor="w")
        _label(
            copy,
            f"本机媒体工作台  ·  Engine {engine_module.VERSION}  ·  UI {NATIVE_UI_REVISION}",
            size="caption",
            color=ui.MUTED,
            bg=ui.BG,
        ).pack(anchor="w", pady=(2, 0))

        body = tk.Frame(shell, bg=ui.BG, padx=12, pady=8)
        body.pack(fill="both", expand=True)
        body.grid_columnconfigure(0, weight=0, minsize=166)
        body.grid_columnconfigure(1, weight=1, minsize=430)
        body.grid_columnconfigure(2, weight=0, minsize=280)
        body.grid_rowconfigure(0, weight=1)
        nav_outer, header_actions = _scroll_surface(body, bg=ui.BG, padding=6)
        nav_outer.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
        # A static active marker describes the actual window; the remaining
        # entries open tools/dialogs/sites and must not pretend to be tabs.
        nav_title = tk.Frame(header_actions, bg=ui.PANEL_3)
        nav_title.pack(fill="x", anchor="w")
        tk.Frame(nav_title, bg=ui.ACCENT, width=3).pack(side="left", fill="y")
        active_copy = tk.Frame(nav_title, bg=ui.PANEL_3, padx=8, pady=8)
        active_copy.pack(side="left", fill="x", expand=True)
        _label(active_copy, "本机工作台", size="body_sm", weight="bold", bg=ui.PANEL_3).pack(anchor="w")
        _label(active_copy, "当前", size="caption", color=ui.CYAN, bg=ui.PANEL_3).pack(anchor="w")
        window._galaxy_nav_current = nav_title
        ui.ActionButton(
            header_actions,
            text="在线工作台",
            command=lambda: webbrowser.open(ui.WEBSITE_URL),
            kind="secondary",
            compact=True,
        ).pack(side="left", padx=(0, 8))
        window._copy_diag_button = ui.ActionButton(
            header_actions,
            text="复制诊断",
            command=lambda: ui._copy_diagnostics(window, engine_module),
            kind="ghost",
            compact=True,
        )
        window._copy_diag_button.pack(side="left")

        main_outer, main = _scroll_surface(body, bg=ui.PANEL, padding=14)
        main_outer.grid(row=0, column=1, sticky="nsew", padx=(0, 10))
        rail_outer, rail = _scroll_surface(body, bg=ui.PANEL, padding=12)
        rail_outer.grid(row=0, column=2, sticky="nsew")
        current_layout = None

        def reflow(event=None):
            nonlocal current_layout
            width = body.winfo_width()
            if width <= 1:
                return
            # A physical 1366px display at 200% DPI has far less room for
            # three columns than a 1366px display at 100%; keep the rail
            # inline only when the scaled layout has enough actual pixels.
            ratio = max(1.0, float(window.tk.call("tk", "scaling")) / (96.0 / 72.0))
            compact = width < round(1140 * ratio)
            rail_width = 0 if compact else round(280 * ratio)
            layout_key = (compact, rail_width)
            if layout_key == current_layout:
                return
            current_layout = layout_key
            body.grid_columnconfigure(2, minsize=rail_width)
            body.grid_rowconfigure(0, weight=3 if compact else 1)
            body.grid_rowconfigure(1, weight=1 if compact else 0, minsize=145 if compact else 0)
            nav_outer.grid_configure(rowspan=2 if compact else 1)
            rail_outer.grid_configure(row=1 if compact else 0, column=1 if compact else 2, pady=(8, 0) if compact else 0, padx=(0, 10) if compact else 0)

        body.bind("<Configure>", reflow, add="+")

        section_head = tk.Frame(main, bg=ui.PANEL)
        section_head.pack(fill="x")
        window._galaxy_workbench_header = section_head
        _label(section_head, "下载工作区", size="title", weight="bold").pack(side="left")
        # The quick panel already explains the operation; avoid duplicating copy.

        current = tk.Frame(main, bg=ui.PANEL)
        current.pack(fill="x", pady=(12, 0))
        current_head = tk.Frame(current, bg=ui.PANEL)
        current_head.pack(fill="x")
        _label(current_head, "当前任务", size="title_sm", weight="bold").pack(side="left")
        window._queue_summary_var = tk.StringVar(value="等待 0 项")
        _label(current_head, variable=window._queue_summary_var, size="body_sm", color=ui.MUTED).pack(side="right")
        window._galaxy_status_display_var = tk.StringVar(value="就绪")
        window._galaxy_detail_display_var = tk.StringVar(value="等待下载任务")
        _label(current, variable=window._galaxy_status_display_var, size="title", weight="bold").pack(anchor="w", pady=(12, 0))
        _label(
            current,
            variable=window._galaxy_detail_display_var,
            size="body",
            color=ui.MUTED,
            justify="left",
            anchor="w",
            wraplength=820,
        ).pack(fill="x", pady=(4, 12))

        progress = tk.Frame(current, bg=ui.PANEL)
        progress.pack(fill="x")
        window._galaxy_progress_bar = ttk.Progressbar(progress, variable=window.percent_var, maximum=100, style="Galaxy.Horizontal.TProgressbar")
        window._galaxy_progress_bar.pack(fill="x")
        window._percent_text_var = tk.StringVar(value="0%")
        _label(progress, variable=window._percent_text_var, size="body_sm", weight="bold", color=ui.MUTED).pack(anchor="e", pady=(5, 0))

        metrics = tk.Frame(current, bg=ui.PANEL)
        metrics.pack(fill="x", pady=(12, 0))
        for index, (title, variable) in enumerate((("速度", window.speed_var), ("剩余时间", window.eta_var), ("当前文件已下载", window.size_var))):
            metrics.grid_columnconfigure(index, weight=1)
            _metric(metrics, title, variable).grid(row=0, column=index, sticky="nsew", padx=(0 if index == 0 else 8, 0))

        _hairline(main).pack(fill="x", pady=(18, 14))
        advanced = tk.Frame(main, bg=ui.PANEL)
        advanced.pack(fill="x")
        window._advanced_open = False
        toggle_row = tk.Frame(advanced, bg=ui.PANEL)
        toggle_row.pack(fill="x")
        window._advanced_toggle_var = tk.StringVar(value="高级下载设置  ›")
        toggle_font = font("body", bold=True)
        toggle_line_height = int(tkfont.Font(master=window, font=toggle_font).metrics("linespace"))
        toggle = tk.Button(
            toggle_row,
            textvariable=window._advanced_toggle_var,
            command=lambda: ui._toggle_advanced(window),
            font=toggle_font,
            bg=ui.PANEL,
            fg=ui.TEXT,
            activebackground=ui.PANEL,
            activeforeground=ui.ACCENT_HOVER,
            relief="flat",
            bd=0,
            highlightthickness=2,
            highlightbackground=ui.PANEL,
            highlightcolor=ui.FOCUS,
            cursor="hand2",
            padx=6,
            pady=target_padding(toggle_line_height),
            takefocus=True,
        )
        toggle.pack(side="left")
        window._advanced_summary_var = tk.StringVar(value="片段 · 章节 · 字幕/音轨 · SponsorBlock · aria2c")
        _label(advanced, variable=window._advanced_summary_var, size="caption", color=ui.SUBTLE, wraplength=400, justify="left").pack(anchor="w", pady=(0, 4))
        window._advanced_panel = tk.Frame(advanced, bg=ui.PANEL_2, padx=16, pady=16, highlightthickness=1, highlightbackground=ui.BORDER_SOFT)
        ui._build_advanced_panel(window, engine_module)

        actions = tk.Frame(main, bg=ui.PANEL)
        actions.pack(fill="x", side="bottom", pady=(18, 0))
        window.cancel_button = ui.ActionButton(actions, text="取消任务", command=window.cancel, kind="danger")
        window.cancel_button.pack(side="left")
        window.cancel_button.state(["disabled"])
        window.folder_button = ui.ActionButton(actions, text="打开目录", command=window.open_folder, kind="secondary")
        window.folder_button.pack(side="right")

        queue_head = tk.Frame(rail, bg=ui.PANEL)
        queue_head.pack(fill="x")
        queue_copy = tk.Frame(queue_head, bg=ui.PANEL)
        queue_copy.pack(side="left", fill="x", expand=True)
        _label(queue_copy, "下载队列", size="title_sm", weight="bold").pack(anchor="w")
        window._queue_count_var = tk.StringVar(value="当前 0 · 等待 0")
        _label(queue_copy, variable=window._queue_count_var, size="body_sm", color=ui.MUTED).pack(anchor="w", pady=(3, 0))
        window._queue_clear_button = ui.ActionButton(queue_head, text="清空", command=lambda: ui._clear_queue_from_ui(window), kind="ghost", compact=True)
        window._queue_clear_button.pack(side="right", anchor="n")
        window._queue_clear_button.state(["disabled"])
        window._queue_panel = tk.Frame(rail, bg=ui.PANEL)
        window._queue_panel.pack(fill="both", expand=True, pady=(8, 0))

        runtime_box = tk.Frame(rail, bg=ui.PANEL)
        runtime_box.pack(fill="x", side="bottom", pady=(10, 0))
        _hairline(runtime_box).pack(fill="x", pady=(0, 10))
        _label(runtime_box, "本机组件", size="title_sm", weight="bold").pack(anchor="w")
        component_rows = tk.Frame(runtime_box, bg=ui.PANEL)
        component_rows.pack(fill="x", pady=(8, 12))
        _status_item(component_rows, "FFmpeg", engine_module.ffmpeg_dir() is not None).pack(anchor="w")
        _status_item(component_rows, "yt-dlp", engine_module.external_ytdlp_path(engine_module.app_dir()) is not None).pack(anchor="w")
        _status_item(component_rows, "aria2（可选）", aria2c_available(engine_module), optional=True).pack(anchor="w")
        window._latest_var = tk.StringVar(value=f"Engine {engine_module.VERSION} · UI {NATIVE_UI_REVISION}")
        _label(runtime_box, variable=window._latest_var, size="caption", color=ui.SUBTLE).pack(anchor="w", pady=(0, 8))
        window._update_button = ui.ActionButton(runtime_box, text="检查稳定版更新", command=lambda: ui._check_update(window, engine_module), kind="ghost", compact=True)
        window._update_button.pack(fill="x")

        run_after_build_ui_hooks(window)
        _flatten_navigation(window, header_actions)
        _arrange_buttons(header_actions, columns=1, leading=nav_title, compact=True)
        # At large DPI the fixed 166px rail used to squeeze the native
        # labels beneath their measured text width. Derive its minimum
        # from real button requests, frame padding and the scrollbar.
        nav_bar = next(child for child in nav_outer.winfo_children() if isinstance(child, ttk.Scrollbar))
        nav_minimum = 166

        def fit_navigation(_event=None):
            nonlocal nav_minimum
            required = max(166, header_actions.winfo_reqwidth() + nav_bar.winfo_reqwidth() + 8)
            if required != nav_minimum:
                nav_minimum = required
                body.grid_columnconfigure(0, minsize=required)

        header_actions.bind("<Configure>", fit_navigation, add="+")
        window.after_idle(fit_navigation)
        _arrange_buttons(queue_head, columns=3, leading=queue_copy, compact=True)
        toolbar = getattr(window, "_queue_header_toolbar", None)
        if toolbar is not None:
            for widget in (getattr(window, "_queue_pause_button", None),
                           getattr(window, "_history_button", None),
                           getattr(window, "_transcript_button", None),
                           getattr(window, "_queue_clear_button", None)):
                if isinstance(widget, ui.ActionButton):
                    _compact_shell_action(widget)
        _arrange_buttons(actions, columns=2)
        window._galaxy_ui_tick()
        window._galaxy_queue_tick()

    window_cls._build_ui = build_ui
    window_cls._galaxy_native_v17_installed = True
    return window_cls


def run_native_desktop_v17_self_test() -> None:
    assert NATIVE_UI_REVISION == "1.8.0"
    assert TYPE["body"] >= 11
    assert TYPE["caption"] >= 9
    assert callable(install_native_desktop_v17)


if __name__ == "__main__":
    run_native_desktop_v17_self_test()
    print("Native desktop V1.7 self-test passed")
