from __future__ import annotations

import tkinter as tk
import webbrowser
from tkinter import ttk
import tkinter.font as tkfont

from desktop_design_tokens import LAYOUT, TYPE, font, target_padding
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


def _scroll_ancestors(widget):
    """Return workbench scroll surfaces in innermost-to-outermost order."""
    parent = getattr(widget, "master", None)
    while parent is not None:
        if isinstance(parent, tk.Canvas) and hasattr(parent, "_galaxy_scroll_window"):
            yield parent
        parent = getattr(parent, "master", None)


def _scroll_focus_bounds(canvas, widget):
    """Calculate focused widget bounds in canvas logical coordinates."""
    inner, item = canvas._galaxy_scroll_window
    y = float(canvas.coords(item)[1])
    child = widget
    # Root coordinates may be stale while a canvas child is clipped. Compute
    # the logical position through the geometry-manager hierarchy instead.
    while child is not inner:
        parent = getattr(child, "master", None)
        if parent is None or parent is canvas:
            return
        if isinstance(parent, tk.Canvas) and hasattr(parent, "_galaxy_scroll_window"):
            nested_inner, nested_item = parent._galaxy_scroll_window
            if child is nested_inner:
                y += parent.coords(nested_item)[1] - parent.canvasy(0)
            else:
                y += child.winfo_y()
        else:
            y += child.winfo_y()
        child = parent
    return y, y + max(1, widget.winfo_height())


def _reveal_scroll_focus(canvas, widget):
    """Minimally scroll a canvas to expose the current keyboard focus."""
    region = canvas.bbox("all")
    bounds = _scroll_focus_bounds(canvas, widget)
    if region is None or bounds is None:
        return
    y, end = bounds
    height = end - y
    viewport_height = canvas.winfo_height()
    top = canvas.canvasy(0)
    bottom = top + viewport_height
    if viewport_height <= 1 or region[3] - region[1] <= viewport_height:
        return
    if height > viewport_height or y < top:
        target = y
    elif end > bottom:
        target = end - viewport_height
    else:
        return
    span = region[3] - region[1]
    fraction = (target - region[1]) / span
    canvas.yview_moveto(max(0.0, min(1.0, fraction)))


def _install_scroll_keyboard_policy(toplevel):
    """One focus listener per workbench, including nested scroll regions."""
    if hasattr(toplevel, "_galaxy_scroll_keyboard_policy"):
        return toplevel._galaxy_scroll_keyboard_policy
    pending = None
    active_focus = None
    manual_away = set()

    def current_focus():
        nonlocal active_focus
        try:
            focused = toplevel.focus_get()
            if focused is not None and focused.winfo_toplevel() is not toplevel:
                focused = None
        except (tk.TclError, KeyError):
            # Native Tk message boxes may register a Tcl window that has no
            # corresponding Python widget. Treat their focus as external.
            focused = None
        if focused is not active_focus:
            # Real keyboard/pointer focus changes resume automatic reveal.
            # Repeated FocusIn or periodic geometry events on the same
            # control must not erase an intentional scroll-away.
            active_focus = focused
            manual_away.clear()
        return focused

    def note_manual_scroll(canvas):
        try:
            focused = current_focus()
            if focused is None or canvas not in _scroll_ancestors(focused):
                return
            bounds = _scroll_focus_bounds(canvas, focused)
            if bounds is None:
                return
            top = canvas.canvasy(0)
            bottom = top + canvas.winfo_height()
            if bounds[0] >= top and bounds[1] <= bottom:
                # Manual scrolling has returned to the selected control.
                manual_away.discard(canvas)
            else:
                # The user deliberately moved away from this focus. Keep
                # their viewport until they change focus or scroll it back.
                manual_away.add(canvas)
        except tk.TclError:
            pass

    def reveal():
        nonlocal pending
        pending = None
        try:
            focused = current_focus()
            if focused is None:
                return
            # The inner viewport moves first; ancestors then reveal its
            # focused child, without changing focus or traversing again.
            for canvas in _scroll_ancestors(focused):
                if canvas in manual_away:
                    continue
                _reveal_scroll_focus(canvas, focused)
                canvas.update_idletasks()
        except tk.TclError:
            pass

    def schedule(_event=None, *, surface=None):
        nonlocal pending
        # Only geometry changes on a focused control's actual scroll chain
        # can require reveal. A queue/status pane's periodic reflow must not
        # yank another independent workbench viewport away from its user.
        if surface is not None:
            focused = current_focus()
            if focused is None or surface not in _scroll_ancestors(focused):
                return
        if pending is None:
            try:
                pending = toplevel.after_idle(reveal)
            except tk.TclError:
                pass

    def page(event):
        # Editable/text and list controls keep their own navigation keys.
        widget = event.widget
        if isinstance(widget, (tk.Text, tk.Listbox, tk.Entry, ttk.Entry, ttk.Combobox, ttk.Treeview, tk.Scale, ttk.Scale)):
            return
        if isinstance(widget, tk.Canvas) and hasattr(widget, "_galaxy_scroll_window"):
            canvas = widget
        else:
            canvas = next(_scroll_ancestors(widget), None)
        if canvas is not None:
            canvas.yview_scroll(-1 if event.keysym == "Prior" else 1, "pages")
            note_manual_scroll(canvas)
            return "break"

    toplevel.bind("<FocusIn>", schedule, add="+")
    toplevel.bind("<FocusOut>", schedule, add="+")
    toplevel.bind("<Prior>", page, add="+")
    toplevel.bind("<Next>", page, add="+")
    toplevel._galaxy_scroll_keyboard_policy = (schedule, note_manual_scroll)
    return schedule, note_manual_scroll


def _scroll_surface(parent, *, bg, padding=12):
    """Independently scrollable content; never clip expanded settings."""
    outer = tk.Frame(parent, bg=bg)
    outer.grid_columnconfigure(0, weight=1)
    outer.grid_rowconfigure(0, weight=1)
    canvas = tk.Canvas(outer, bg=bg, bd=0, highlightthickness=0, takefocus=True, width=1, height=1)
    bar = ttk.Scrollbar(outer, orient="vertical")
    canvas.configure(yscrollcommand=bar.set)
    canvas.grid(row=0, column=0, sticky="nsew")
    bar.grid(row=0, column=1, sticky="ns")
    inner = tk.Frame(canvas, bg=bg, padx=padding, pady=padding)
    item = canvas.create_window(0, 0, anchor="nw", window=inner)
    canvas._galaxy_scroll_window = (inner, item)
    schedule_focus, note_manual_scroll = _install_scroll_keyboard_policy(parent.winfo_toplevel())
    inner_size = None

    def scrollbar_command(*args):
        result = canvas.yview(*args)
        if args:
            note_manual_scroll(canvas)
        return result

    def wheel_scroll(delta):
        canvas.yview_scroll(delta, "units")
        note_manual_scroll(canvas)

    bar.configure(command=scrollbar_command)

    def fit(event=None):
        nonlocal inner_size
        canvas.configure(scrollregion=canvas.bbox("all"))
        if event is not None:
            size = (event.width, event.height)
            if size != inner_size:
                inner_size = size
                # Geometry reflow may push the selected control offscreen;
                # pure scroll-position changes must not snap back to it.
                schedule_focus(surface=canvas)

    def resize(event):
        canvas.itemconfigure(item, width=event.width)
        schedule_focus(surface=canvas)

    inner.bind("<Configure>", fit, add="+")
    canvas.bind("<Configure>", resize, add="+")
    canvas.bind("<MouseWheel>", lambda event: wheel_scroll(-1 if event.delta > 0 else 1), add="+")
    def wheel(event):
        widget = event.widget
        if isinstance(widget, (tk.Text, tk.Listbox, ttk.Combobox, ttk.Treeview)):
            return
        while widget is not None:
            if widget is inner:
                delta = -1 if getattr(event, "num", None) == 4 or getattr(event, "delta", 0) > 0 else 1
                if canvas.yview() != (0.0, 1.0):
                    wheel_scroll(delta)
                    return "break"
                return
            widget = getattr(widget, "master", None)
    for event_name in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
        parent.winfo_toplevel().bind(event_name, wheel, add="+")
    return outer, inner


def _arrange_buttons(parent, *, columns=2, leading=None):
    """Reflow controls registered by legacy hooks without replacing commands."""
    widgets = [widget for widget in parent.winfo_children() if widget.winfo_manager() == "pack"]
    for widget in widgets:
        widget.pack_forget()
    for col in range(columns):
        parent.grid_columnconfigure(col, weight=1, uniform="action")
    row = 0
    if leading in widgets:
        leading.grid(row=0, column=0, columnspan=columns, sticky="ew", pady=(0, 8))
        widgets.remove(leading)
        row = 1
    for index, widget in enumerate(widgets):
        widget.grid(row=row + index // columns, column=index % columns, sticky="ew", padx=3, pady=3)


def _reserve_advanced_actions(panel) -> None:
    """Keep hook-provided entry buttons at their natural size, wrapping copy."""
    for card in panel.winfo_children():
        if not isinstance(card, tk.Frame):
            continue
        packed = [w for w in card.winfo_children() if w.winfo_manager() == "pack"]
        descriptions = [w for w in packed if isinstance(w, tk.Frame) and w.pack_info().get("side") == "left"]
        actions = [w for w in packed if isinstance(w, tk.Button) and w.pack_info().get("side") == "right"]
        if len(descriptions) != 1 or len(actions) != 1:
            continue
        description, action = descriptions[0], actions[0]
        # The packer allocates in order. Let the action reserve its natural
        # width before a long label can consume the entire row.
        action.pack_configure(before=description, padx=(8, 0))
        labels = [w for w in description.winfo_children() if isinstance(w, tk.Label)]
        def wrap_copy(event, labels=labels):
            for label in labels:
                label.configure(wraplength=max(1, event.width), justify="left")
        description.bind("<Configure>", wrap_copy, add="+")
        for label in labels:
            # Give the first geometry computation a bounded natural request.
            label.configure(wraplength=320, justify="left")


def _build_quick_panel_v17(window, engine_module) -> None:
    import desktop_quick_download as quick

    main = window.cancel_button.master.master
    first_child = main.winfo_children()[0] if main.winfo_children() else None
    panel = tk.Frame(
        main,
        bg=ui.PANEL_2,
        padx=18,
        pady=16,
        highlightthickness=1,
        highlightbackground=ui.BORDER,
    )
    if first_child is not None:
        panel.pack(fill="x", before=first_child, pady=(0, 18))
    else:
        panel.pack(fill="x", pady=(0, 18))
    window._quick_download_panel = panel

    head = tk.Frame(panel, bg=ui.PANEL_2)
    head.pack(fill="x")
    title_block = tk.Frame(head, bg=ui.PANEL_2)
    title_block.pack(side="left", fill="x", expand=True)
    _label(title_block, "快速下载", size="title_sm", weight="bold", bg=ui.PANEL_2).pack(anchor="w")
    description = _label(
        title_block,
        "粘贴网页链接，本机解析真实图片、视频和音频资源",
        size="body_sm",
        color=ui.MUTED,
        bg=ui.PANEL_2,
        wraplength=400,
        justify="left",
    )
    description.pack(anchor="w", pady=(3, 0))
    title_block.bind("<Configure>", lambda event: description.configure(wraplength=max(1, event.width)), add="+")
    badge = tk.Label(
        head,
        text="LOCAL",
        font=font("caption", bold=True),
        bg=ui.PANEL_3,
        fg=ui.ACCENT_HOVER,
        padx=9,
        pady=5,
    )
    # Reserve the full status chip before the descriptive copy expands.
    badge.pack(side="right", anchor="n", before=title_block, padx=(8, 0))
    window._quick_local_badge = badge

    url_row = tk.Frame(panel, bg=ui.PANEL_2)
    url_row.pack(fill="x", pady=(14, 0))
    url_row.grid_columnconfigure(0, weight=1)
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
    entry.grid(row=0, column=0, sticky="ew", ipady=11)
    window._quick_url_entry = entry
    ui.ActionButton(url_row, text="粘贴", command=lambda: quick._paste_quick_url(window), kind="secondary").grid(row=0, column=1, padx=(10, 0))
    window._quick_parse_button = ui.ActionButton(
        url_row,
        text="解析并预览",
        command=lambda: quick._parse_quick_url(window, engine_module),
        kind="primary",
    )
    window._quick_parse_button.grid(row=0, column=2, padx=(10, 0))
    entry.bind("<Return>", lambda _event: quick._parse_quick_url(window, engine_module))

    controls = tk.Frame(panel, bg=ui.PANEL_2)
    controls.pack(fill="x", pady=(12, 0))
    left = tk.Frame(controls, bg=ui.PANEL_2)
    left.pack(fill="x")
    left.grid_columnconfigure(1, weight=1)
    _label(left, "登录环境", size="caption", color=ui.SUBTLE, bg=ui.PANEL_2).grid(row=0, column=0, sticky="w", pady=3)
    window._quick_browser_var = tk.StringVar(value=quick._BROWSER_BY_KEY["none"])
    ttk.Combobox(
        left,
        textvariable=window._quick_browser_var,
        values=tuple(quick._BROWSER_LABELS),
        state="readonly",
        width=18,
        style="Galaxy.TCombobox",
    ).grid(row=0, column=1, columnspan=2, sticky="ew", padx=(8, 0), pady=3)
    _label(left, "下载方案", size="caption", color=ui.SUBTLE, bg=ui.PANEL_2).grid(row=1, column=0, sticky="w", pady=3)
    window._quick_profile_var = tk.StringVar(value=quick._AUTO_PROFILE_LABEL)
    window._quick_profile_ids = {quick._AUTO_PROFILE_LABEL: ""}
    window._quick_profile_combo = ttk.Combobox(
        left,
        textvariable=window._quick_profile_var,
        values=(quick._AUTO_PROFILE_LABEL,),
        state="readonly",
        width=19,
        style="Galaxy.TCombobox",
    )
    window._quick_profile_combo.grid(row=1, column=1, sticky="ew", padx=(8, 8), pady=3)
    ui.ActionButton(
        left,
        text="刷新",
        command=lambda: quick._refresh_quick_profiles(window, engine_module),
        kind="ghost",
        compact=True,
    ).grid(row=1, column=2, sticky="e", pady=3)

    window._quick_state_var = tk.StringVar(value="等待链接 · 不会在后台读取剪贴板或自动联网")
    _label(
        panel,
        variable=window._quick_state_var,
        size="body_sm",
        color=ui.CYAN,
        bg=ui.PANEL_2,
        wraplength=400,
        justify="left",
    ).pack(anchor="w", pady=(11, 0))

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

        header = tk.Frame(shell, bg=ui.BG, padx=18, pady=10)
        header.pack(fill="x")
        identity = tk.Frame(header, bg=ui.BG)
        identity.pack(side="left", fill="x", expand=True)
        mark = tk.Canvas(identity, width=48, height=48, bg=ui.BG, bd=0, highlightthickness=0)
        mark.pack(side="left", padx=(0, 14))
        _brand_mark(mark)
        copy = tk.Frame(identity, bg=ui.BG)
        copy.pack(side="left", anchor="w")
        _label(copy, "Galaxy Local Engine", size="brand", weight="bold", bg=ui.BG).pack(anchor="w")
        _label(
            copy,
            f"本机媒体工作台  ·  Engine {engine_module.VERSION}  ·  UI {NATIVE_UI_REVISION}",
            size="body_sm",
            color=ui.MUTED,
            bg=ui.BG,
        ).pack(anchor="w", pady=(3, 0))

        body = tk.Frame(shell, bg=ui.BG, padx=12, pady=8)
        body.pack(fill="both", expand=True)
        body.grid_columnconfigure(0, weight=0, minsize=166)
        body.grid_columnconfigure(1, weight=1, minsize=430)
        body.grid_columnconfigure(2, weight=0, minsize=280)
        body.grid_rowconfigure(0, weight=1)
        nav_outer, header_actions = _scroll_surface(body, bg=ui.BG, padding=6)
        nav_outer.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
        nav_title = _label(header_actions, "工作台 / 工具", size="caption", color=ui.SUBTLE, bg=ui.BG)
        nav_title.pack(fill="x", anchor="w", pady=(4, 8))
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
        nav_min_width = 166

        def reflow(event=None):
            nonlocal current_layout, nav_min_width
            width = body.winfo_width()
            if width <= 1 or nav_title.winfo_manager() != "grid":
                return
            # Canvas geometry intentionally does not propagate child widths.
            # Account for the actual Tk font and scrollbar so the navigation
            # labels are not clipped at high DPI (without shrinking text).
            nav_bar = next(w for w in nav_outer.winfo_children() if isinstance(w, ttk.Scrollbar))
            nav_controls = [w for w in header_actions.winfo_children() if w is not nav_title and w.winfo_manager() == "grid"]
            required_nav = max(166, max((w.winfo_reqwidth() for w in nav_controls + [nav_title]), default=0) + nav_bar.winfo_reqwidth() + 26)
            mode = (
                "narrow" if width < required_nav + 560 + 32
                else "compact" if width < 1140 + (required_nav - 166)
                else "wide"
            )
            if mode != "narrow" and required_nav != nav_min_width:
                body.grid_columnconfigure(0, minsize=required_nav)
            nav_min_width = required_nav
            if mode == current_layout:
                return
            current_layout = mode
            if mode == "narrow":
                # On physically small displays, two side-by-side content
                # columns would leave the URL entry and actions unusably thin.
                # Stack the three existing scroll regions without hiding them.
                nav_height = max(80, max((w.winfo_reqheight() for w in nav_controls), default=44) + 14)
                for col in range(3):
                    body.grid_columnconfigure(col, weight=1 if col == 0 else 0, minsize=0)
                body.grid_rowconfigure(0, weight=0, minsize=nav_height)
                body.grid_rowconfigure(1, weight=3, minsize=90)
                body.grid_rowconfigure(2, weight=1, minsize=90)
                nav_outer.grid_configure(row=0, column=0, rowspan=1, columnspan=1, padx=0, pady=0)
                main_outer.grid_configure(row=1, column=0, rowspan=1, columnspan=1, padx=0, pady=(8, 0))
                rail_outer.grid_configure(row=2, column=0, rowspan=1, columnspan=1, padx=0, pady=(8, 0))
                header_actions.grid_columnconfigure(0, weight=1, uniform="action")
                header_actions.grid_columnconfigure(1, weight=1, uniform="action")
                nav_title.grid_configure(row=0, column=0, columnspan=2)
                for index, widget in enumerate(nav_controls):
                    widget.grid_configure(row=1 + index // 2, column=index % 2, columnspan=1)
            else:
                compact = mode == "compact"
                body.grid_columnconfigure(0, weight=0, minsize=nav_min_width)
                body.grid_columnconfigure(1, weight=1, minsize=430)
                body.grid_columnconfigure(2, weight=0, minsize=0 if compact else 280)
                body.grid_rowconfigure(0, weight=3 if compact else 1, minsize=0)
                body.grid_rowconfigure(1, weight=1 if compact else 0, minsize=145 if compact else 0)
                body.grid_rowconfigure(2, weight=0, minsize=0)
                nav_outer.grid_configure(row=0, column=0, rowspan=2 if compact else 1, columnspan=1, padx=(0, 8), pady=0)
                main_outer.grid_configure(row=0, column=1, rowspan=1, columnspan=1, padx=(0, 10), pady=0)
                rail_outer.grid_configure(row=1 if compact else 0, column=1 if compact else 2, rowspan=1, columnspan=1, pady=(8, 0) if compact else 0, padx=(0, 10) if compact else 0)
                header_actions.grid_columnconfigure(0, weight=1, uniform="action")
                header_actions.grid_columnconfigure(1, weight=0, uniform="")
                nav_title.grid_configure(row=0, column=0, columnspan=1)
                for index, widget in enumerate(nav_controls):
                    widget.grid_configure(row=1 + index, column=0, columnspan=1)

        body.bind("<Configure>", reflow, add="+")

        section_head = tk.Frame(main, bg=ui.PANEL)
        section_head.pack(fill="x")
        _label(section_head, "下载工作区", size="title", weight="bold").pack(side="left")
        # The quick panel already explains the operation; avoid duplicating copy.

        current = tk.Frame(main, bg=ui.PANEL)
        current.pack(fill="x", pady=(18, 0))
        current_head = tk.Frame(current, bg=ui.PANEL)
        current_head.pack(fill="x")
        _label(current_head, "当前任务", size="title_sm", weight="bold").pack(side="left")
        window._queue_summary_var = tk.StringVar(value="等待 0 项")
        _label(current_head, variable=window._queue_summary_var, size="body_sm", color=ui.MUTED).pack(side="right")
        _label(current, variable=window.status_var, size="title", weight="bold").pack(anchor="w", pady=(12, 0))
        _label(
            current,
            variable=window.detail_var,
            size="body",
            color=ui.MUTED,
            justify="left",
            anchor="w",
            wraplength=820,
        ).pack(fill="x", pady=(4, 12))

        progress = tk.Frame(current, bg=ui.PANEL)
        progress.pack(fill="x")
        ttk.Progressbar(progress, variable=window.percent_var, maximum=100, style="Galaxy.Horizontal.TProgressbar").pack(fill="x")
        window._percent_text_var = tk.StringVar(value="0%")
        _label(progress, variable=window._percent_text_var, size="body_sm", weight="bold", color=ui.MUTED).pack(anchor="e", pady=(5, 0))

        metrics = tk.Frame(current, bg=ui.PANEL)
        metrics.pack(fill="x", pady=(12, 0))
        for index, (title, variable) in enumerate((("速度", window.speed_var), ("剩余时间", window.eta_var), ("已下载", window.size_var))):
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
        window._queue_panel.pack(fill="both", expand=True, pady=(14, 0))

        runtime_box = tk.Frame(rail, bg=ui.PANEL)
        runtime_box.pack(fill="x", side="bottom", pady=(18, 0))
        _hairline(runtime_box).pack(fill="x", pady=(0, 14))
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
        _arrange_buttons(header_actions, columns=1, leading=nav_title)
        _arrange_buttons(queue_head, columns=2, leading=queue_copy)
        _arrange_buttons(actions, columns=2)
        _reserve_advanced_actions(window._advanced_panel)
        window.after_idle(reflow)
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
