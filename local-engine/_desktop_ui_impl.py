from __future__ import annotations

import threading
import tkinter as tk
import webbrowser
from tkinter import messagebox, ttk, font as tkfont
from typing import Any, Callable

from desktop_design_tokens import COLOR
from desktop_design_tokens import LAYOUT
from desktop_hooks import run_after_build_ui_hooks, run_queue_row_hooks, run_queue_tick_hooks
from media_policy import aria2c_available, load_preferences, save_preferences
from update_check import check_latest_stable

# Populate defaults at import, including callers entering through this legacy
# implementation rather than the facade. Both use the same startup palette.
BG = COLOR["bg"]
PANEL = COLOR["surface"]
PANEL_2 = COLOR["surface_raised"]
PANEL_3 = COLOR["surface_elevated"]
BORDER = COLOR["border"]
BORDER_SOFT = COLOR["border_subtle"]
TEXT = COLOR["text_primary"]
MUTED = COLOR["text_secondary"]
SUBTLE = COLOR["text_subtle"]
ACCENT = COLOR["accent"]
ACCENT_HOVER = COLOR["accent_hover"]
CYAN = COLOR["info"]
SUCCESS = COLOR["success"]
DANGER = COLOR["danger"]
DANGER_HOVER = COLOR["danger_hover"]
WARNING = COLOR["warning"]
WEBSITE_URL = "https://galaxy-downloader.guodongbuding66.workers.dev/zh"

SPONSOR_LABELS: tuple[tuple[str, str], ...] = (
    ("sponsor", "赞助"),
    ("selfpromo", "自我推广"),
    ("interaction", "互动提醒"),
    ("intro", "片头"),
    ("outro", "片尾"),
    ("preview", "预告/回顾"),
    ("music_offtopic", "离题音乐"),
    ("filler", "填充片段"),
)


class ActionButton(tk.Button):
    """Flat button that preserves ttk-style state([...]) calls used by engine.py."""

    def __init__(
        self,
        master,
        *,
        text: str,
        command: Callable[[], None],
        kind: str = "secondary",
        width: int | None = None,
        compact: bool = False,
    ) -> None:
        palette = {
            "primary": (COLOR["button_primary"], COLOR["button_primary_text"], COLOR["button_primary_hover"]),
            "danger": (COLOR["button_danger"], COLOR["button_danger_text"], COLOR["button_danger_hover"]),
            "secondary": (PANEL_3, TEXT, COLOR["secondary_hover"]),
            "ghost": (PANEL, MUTED, PANEL_2),
        }
        self._base, foreground, self._hover = palette[kind]
        self._kind = kind
        kwargs: dict[str, Any] = {
            "text": text,
            "command": command,
            "font": ("Segoe UI", 8 if compact else 9, "bold"),
            "bg": self._base,
            "fg": foreground,
            "activebackground": self._hover,
            "activeforeground": foreground,
            "disabledforeground": SUBTLE,
            "relief": "flat",
            "bd": 0,
            "highlightthickness": 0,
            "padx": LAYOUT["inline"] if compact else LAYOUT["content"],
            "pady": LAYOUT["micro"] if compact else LAYOUT["inline"],
            "cursor": "hand2",
        }
        if width is not None:
            kwargs["width"] = width
        super().__init__(master, **kwargs)
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)

    def _on_enter(self, _event=None) -> None:
        if str(self["state"]) != "disabled":
            self.configure(bg=self._hover)

    def _on_leave(self, _event=None) -> None:
        self.configure(bg=COLOR["button_disabled"] if str(self["state"]) == "disabled" else self._base)

    def state(self, spec: list[str] | tuple[str, ...]) -> tuple[str, ...]:
        values = set(spec)
        disabled = str(self["state"]) == "disabled"
        if "disabled" in values and not disabled:
            self.configure(state="disabled", cursor="arrow", bg=COLOR["button_disabled"],
                           activebackground=COLOR["button_disabled"], relief="flat",
                           highlightbackground=COLOR["button_disabled"])
        if "!disabled" in values and disabled:
            outline = getattr(self, "_outline", self._base)
            self.configure(state="normal", cursor="hand2", bg=self._base,
                           activebackground=self._hover, highlightbackground=outline)
        return ("disabled",) if str(self["state"]) == "disabled" else ()


def _label(
    master,
    text: str | None = None,
    *,
    variable=None,
    size=9,
    weight="normal",
    color=TEXT,
    bg=PANEL,
    **kwargs,
):
    return tk.Label(
        master,
        text=text,
        textvariable=variable,
        font=("Segoe UI", size, weight),
        bg=bg,
        fg=color,
        **kwargs,
    )


def _divider(master, *, bg=PANEL) -> tk.Frame:
    return tk.Frame(master, bg=BORDER_SOFT, height=1)


def _section_title(master, title: str, subtitle: str | None = None, *, bg=PANEL):
    frame = tk.Frame(master, bg=bg)
    _label(frame, title, size=10, weight="bold", bg=bg).pack(anchor="w")
    if subtitle:
        _label(frame, subtitle, size=8, color=MUTED, bg=bg).pack(
            anchor="w", pady=(LAYOUT["micro"], LAYOUT["none"])
        )
    return frame


def _make_window_icon(master: tk.Misc, size: int = 32) -> tk.PhotoImage:
    image = tk.PhotoImage(master=master, width=size, height=size)
    image.put(BG, to=(0, 0, size, size))
    cx = cy = size / 2
    outer = size * 0.37
    inner = size * 0.30
    for y in range(size):
        for x in range(size):
            distance = ((x + 0.5 - cx) ** 2 + (y + 0.5 - cy) ** 2) ** 0.5
            if inner <= distance <= outer:
                image.put(ACCENT, (x, y))
    for y in range(int(size * 0.22), int(size * 0.56)):
        image.put(CYAN, to=(int(size * 0.45), y, int(size * 0.56), y + 1))
    mid = int(size * 0.5)
    for offset in range(max(1, int(size * 0.18))):
        y = int(size * 0.49) + offset
        image.put(CYAN, to=(mid - offset, y, mid + offset + 1, y + 1))
    return image


def _draw_brand_mark(canvas: tk.Canvas) -> None:
    canvas.delete("all")
    canvas.create_oval(8, 8, 52, 52, outline=ACCENT, width=4)
    canvas.create_arc(2, 16, 58, 46, start=198, extent=144, style="arc", outline="#B4A8FF", width=2)
    canvas.create_line(30, 14, 30, 34, fill=CYAN, width=5, capstyle="round")
    canvas.create_line(21, 29, 30, 39, 39, 29, fill=CYAN, width=5, joinstyle="round", capstyle="round")
    canvas.create_oval(46, 15, 51, 20, fill=CYAN, outline="")


def _status_chip(master, label: str, ready: bool, optional: bool = False) -> tk.Frame:
    frame = tk.Frame(
        master,
        bg=PANEL_2,
        padx=LAYOUT["inline"],
        pady=LAYOUT["micro"],
        highlightthickness=1,
        highlightbackground=BORDER_SOFT,
    )
    dot_color = SUCCESS if ready else (SUBTLE if optional else DANGER)
    dot = tk.Canvas(frame, width=8, height=8, bg=PANEL_2, bd=0, highlightthickness=0)
    dot.create_oval(1, 1, 7, 7, fill=dot_color, outline="")
    dot.pack(side="left", padx=(LAYOUT["none"], LAYOUT["micro"]))
    _label(frame, label, size=7, weight="bold", color=MUTED, bg=PANEL_2).pack(side="left")
    return frame


def _metric(master, title: str, variable: tk.Variable) -> tk.Frame:
    frame = tk.Frame(
        master,
        bg=PANEL_2,
        padx=LAYOUT["content"],
        pady=LAYOUT["inline"],
        highlightthickness=1,
        highlightbackground=BORDER_SOFT,
    )
    _label(frame, title, size=7, color=SUBTLE, bg=PANEL_2).pack(anchor="w")
    _label(frame, variable=variable, size=10, weight="bold", bg=PANEL_2).pack(
        anchor="w", pady=(LAYOUT["micro"], LAYOUT["none"])
    )
    return frame


def install_desktop_ui(engine_module):
    """Install the v0.10 desktop workbench without changing download semantics."""
    window_cls = engine_module.EngineWindow
    if getattr(window_cls, "_galaxy_desktop_ui_installed", False):
        return window_cls

    def build_ui(window) -> None:
        window.configure(bg=BG)
        window.geometry("1060x780")
        window.minsize(940, 700)
        # Tcl parses string font descriptors as lists; quote multi-word families.
        window.option_add("*Font", "{Segoe UI} 9")
        try:
            window.tk.call("tk", "scaling", 1.0)
        except tk.TclError:
            pass

        icon = _make_window_icon(window, 32)
        window._galaxy_icon = icon
        try:
            window.iconphoto(True, icon)
        except tk.TclError:
            pass

        style = ttk.Style(window)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        style.configure(
            "Galaxy.Horizontal.TProgressbar",
            troughcolor=PANEL_3,
            background=ACCENT,
            bordercolor=PANEL_3,
            lightcolor=ACCENT,
            darkcolor=ACCENT,
            thickness=9,
        )
        style.configure(
            "Galaxy.TCombobox",
            fieldbackground=BG,
            background=PANEL_3,
            foreground=TEXT,
            arrowcolor=MUTED,
            bordercolor=BORDER,
            lightcolor=BORDER,
            darkcolor=BORDER,
        )

        root = tk.Frame(window, bg=BG, padx=LAYOUT["page"], pady=LAYOUT["panel"])
        root.pack(fill="both", expand=True)

        header = tk.Frame(root, bg=BG)
        header.pack(fill="x")
        brand = tk.Frame(header, bg=BG)
        brand.pack(side="left", fill="x", expand=True)
        mark = tk.Canvas(brand, width=60, height=60, bg=BG, bd=0, highlightthickness=0)
        mark.pack(side="left", padx=(LAYOUT["none"], LAYOUT["content"]))
        _draw_brand_mark(mark)
        brand_text = tk.Frame(brand, bg=BG)
        brand_text.pack(side="left", pady=(LAYOUT["micro"], LAYOUT["none"]))
        _label(brand_text, "Galaxy Local Engine", size=17, weight="bold", bg=BG).pack(anchor="w")
        _label(
            brand_text,
            f"SparkDownloader 本机媒体工作台 · v{engine_module.VERSION}",
            size=8,
            color=MUTED,
            bg=BG,
        ).pack(anchor="w", pady=(LAYOUT["micro"], LAYOUT["none"]))

        header_actions = tk.Frame(header, bg=BG)
        header_actions.pack(side="right", anchor="n", pady=(LAYOUT["inline"], LAYOUT["none"]))
        ActionButton(
            header_actions,
            text="打开 SparkDownloader",
            command=lambda: webbrowser.open(WEBSITE_URL),
            kind="ghost",
            compact=True,
        ).pack(side="left", padx=(LAYOUT["none"], LAYOUT["inline"]))
        window._copy_diag_button = ActionButton(
            header_actions,
            text="复制诊断信息",
            command=lambda: _copy_diagnostics(window, engine_module),
            kind="ghost",
            compact=True,
        )
        window._copy_diag_button.pack(side="left")

        body = tk.Frame(root, bg=BG)
        body.pack(fill="both", expand=True, pady=(LAYOUT["section"], LAYOUT["none"]))
        body.grid_columnconfigure(0, weight=7, uniform="layout")
        body.grid_columnconfigure(1, weight=3, uniform="layout")
        body.grid_rowconfigure(0, weight=1)

        main = tk.Frame(
            body,
            bg=PANEL,
            padx=LAYOUT["panel"],
            pady=LAYOUT["panel"],
            highlightthickness=1,
            highlightbackground=BORDER,
        )
        main.grid(row=0, column=0, sticky="nsew", padx=(LAYOUT["none"], LAYOUT["inline"]))
        side = tk.Frame(
            body,
            bg=PANEL,
            padx=LAYOUT["section"],
            pady=LAYOUT["section"],
            highlightthickness=1,
            highlightbackground=BORDER,
        )
        side.grid(row=0, column=1, sticky="nsew", padx=(LAYOUT["inline"], LAYOUT["none"]))

        eyebrow = tk.Frame(main, bg=PANEL)
        eyebrow.pack(fill="x")
        _label(eyebrow, "CURRENT JOB", size=7, weight="bold", color=SUBTLE).pack(side="left")
        window._queue_summary_var = tk.StringVar(value="等待 0 项")
        queue_badge = tk.Frame(eyebrow, bg=PANEL_2, padx=LAYOUT["inline"], pady=LAYOUT["micro"])
        queue_badge.pack(side="right")
        _label(queue_badge, variable=window._queue_summary_var, size=7, weight="bold", color=CYAN, bg=PANEL_2).pack()

        window._galaxy_status_display_var = tk.StringVar(value="就绪")
        window._galaxy_detail_display_var = tk.StringVar(value="等待下载任务")
        _label(main, variable=window._galaxy_status_display_var, size=16, weight="bold").pack(
            anchor="w", pady=(LAYOUT["inline"], LAYOUT["none"])
        )
        detail = _label(
            main,
            variable=window._galaxy_detail_display_var,
            size=9,
            color=MUTED,
            justify="left",
            anchor="w",
            wraplength=650,
        )
        detail.pack(fill="x", pady=(LAYOUT["inline"], LAYOUT["content"]))

        progress = tk.Frame(main, bg=PANEL)
        progress.pack(fill="x")
        window._galaxy_progress_bar = ttk.Progressbar(
            progress,
            variable=window.percent_var,
            maximum=100,
            style="Galaxy.Horizontal.TProgressbar",
        )
        window._galaxy_progress_bar.pack(fill="x")
        window._percent_text_var = tk.StringVar(value="0%")
        _label(progress, variable=window._percent_text_var, size=8, weight="bold", color=MUTED).pack(
            anchor="e", pady=(LAYOUT["micro"], LAYOUT["none"])
        )

        stats = tk.Frame(main, bg=PANEL)
        stats.pack(fill="x", pady=(LAYOUT["content"], LAYOUT["none"]))
        metrics = (("速度", window.speed_var), ("剩余时间", window.eta_var), ("当前文件已下载", window.size_var))
        for index, (title, variable) in enumerate(metrics):
            stats.grid_columnconfigure(index, weight=1)
            cell = _metric(stats, title, variable)
            cell.grid(
                row=0,
                column=index,
                sticky="ew",
                padx=(
                    LAYOUT["none"] if index == 0 else LAYOUT["micro"],
                    LAYOUT["micro"] if index < 2 else LAYOUT["none"],
                ),
            )

        advanced = tk.Frame(main, bg=PANEL)
        advanced.pack(fill="x", pady=(LAYOUT["section"], LAYOUT["none"]))
        window._advanced_open = False
        toggle_row = tk.Frame(advanced, bg=PANEL)
        toggle_row.pack(fill="x")
        from desktop_advanced_layout import CLOSED_TITLE, title_width
        window._advanced_toggle_var = tk.StringVar(value=CLOSED_TITLE)
        toggle = tk.Button(
            toggle_row,
            textvariable=window._advanced_toggle_var,
            command=lambda: _toggle_advanced(window),
            font=("Segoe UI", 9, "bold"),
            width=title_width(window, ("Segoe UI", 9, "bold")),
            bg=PANEL,
            fg=TEXT,
            activebackground=PANEL,
            activeforeground=ACCENT_HOVER,
            relief="flat",
            bd=0,
            highlightthickness=0,
            cursor="hand2",
            padx=LAYOUT["none"],
            pady=LAYOUT["micro"],
        )
        toggle.pack(side="left")
        window._advanced_toggle_button = toggle
        window._advanced_summary_var = tk.StringVar(value="片段 · 章节 · 字幕/音轨 · SponsorBlock · aria2c")
        _label(toggle_row, variable=window._advanced_summary_var, size=8, color=SUBTLE).pack(side="right")
        window._advanced_panel = tk.Frame(
            advanced,
            bg=PANEL_2,
            padx=LAYOUT["content"],
            pady=LAYOUT["content"],
            highlightthickness=1,
            highlightbackground=BORDER_SOFT,
        )
        _build_advanced_panel(window, engine_module)

        actions = tk.Frame(main, bg=PANEL)
        actions.pack(fill="x", side="bottom", pady=(LAYOUT["section"], LAYOUT["none"]))
        window.cancel_button = ActionButton(actions, text="取消当前任务", command=window.cancel, kind="danger")
        window.cancel_button.pack(side="left")
        window.cancel_button.state(["disabled"])
        window.folder_button = ActionButton(actions, text="打开下载目录", command=window.open_folder, kind="secondary")
        window.folder_button.pack(side="right")

        queue_head = tk.Frame(side, bg=PANEL)
        queue_head.pack(fill="x")
        title = _section_title(queue_head, "下载队列", "当前任务结束后自动执行")
        title.pack(side="left", fill="x", expand=True)
        window._queue_clear_button = ActionButton(
            queue_head,
            text="清空",
            command=lambda: _clear_queue_from_ui(window),
            kind="ghost",
            compact=True,
        )
        window._queue_clear_button.pack(side="right", anchor="n")
        window._queue_clear_button.state(["disabled"])

        window._queue_count_var = tk.StringVar(value="当前 0 · 等待 0")
        _label(side, variable=window._queue_count_var, size=8, weight="bold", color=CYAN).pack(
            anchor="w", pady=(LAYOUT["content"], LAYOUT["inline"])
        )
        window._queue_panel = tk.Frame(side, bg=PANEL)
        window._queue_panel.pack(fill="both", expand=True)

        system = tk.Frame(side, bg=PANEL)
        system.pack(fill="x", side="bottom", pady=(LAYOUT["content"], LAYOUT["none"]))
        _divider(system).pack(fill="x", pady=(LAYOUT["none"], LAYOUT["content"]))
        _label(system, "运行环境", size=9, weight="bold").pack(anchor="w")
        runtime = tk.Frame(system, bg=PANEL)
        runtime.pack(fill="x", pady=(LAYOUT["inline"], LAYOUT["content"]))
        ffmpeg_ready = engine_module.ffmpeg_dir() is not None
        ytdlp_ready = engine_module.external_ytdlp_path(engine_module.app_dir()) is not None
        aria2_ready = aria2c_available(engine_module)
        _status_chip(runtime, "FFmpeg", ffmpeg_ready).pack(
            side="left", padx=(LAYOUT["none"], LAYOUT["micro"])
        )
        _status_chip(runtime, "yt-dlp", ytdlp_ready).pack(
            side="left", padx=(LAYOUT["none"], LAYOUT["micro"])
        )
        _status_chip(runtime, "aria2", aria2_ready, optional=True).pack(side="left")

        _label(system, "版本与更新", size=9, weight="bold").pack(anchor="w")
        window._latest_var = tk.StringVar(value=f"当前 v{engine_module.VERSION} · 未检查")
        _label(system, variable=window._latest_var, size=8, color=MUTED).pack(
            anchor="w", pady=(LAYOUT["micro"], LAYOUT["inline"])
        )
        window._update_button = ActionButton(
            system,
            text="检查稳定版更新",
            command=lambda: _check_update(window, engine_module),
            kind="ghost",
            compact=True,
        )
        window._update_button.pack(fill="x")
        _label(
            system,
            "更新只在你确认后打开 Release；不会静默替换 EXE。",
            size=7,
            color=SUBTLE,
            wraplength=245,
            justify="left",
        ).pack(anchor="w", pady=(LAYOUT["inline"], LAYOUT["none"]))

        run_after_build_ui_hooks(window)
        window._galaxy_ui_tick()
        window._galaxy_queue_tick()

    def ui_tick(window) -> None:
        try:
            with window._state_lock:
                status = dict(window._bridge_snapshot)
            state = status.get("state")
            title = str(status.get("status") or "")
            detail = str(status.get("detail") or "")
            display_title = {
                "ready": "就绪", "starting": "正在准备", "resuming": "正在继续", "downloading": "正在下载",
                "processing": "正在处理", "completed": "下载完成", "pausing": "正在暂停",
                "paused": "已暂停", "cancelling": "正在取消", "cancelled": "已取消",
                "failed": "下载失败",
            }.get(state, title)
            if title in {"No output produced", "Archive skipped", "Partial output"}:
                display_title = {"No output produced": "未生成最终文件", "Archive skipped": "归档跳过", "Partial output": "部分完成"}[title]
                display_detail = detail
            elif title == "Download finished":
                display_detail = "当前文件或轨道已下载；等待其他文件及最终处理。"
            elif state == "processing":
                display_detail = (
                    "正在合并视频与音频；最终文件尚未完成。"
                    if "Merger" in detail else "正在处理并保存最终文件；完成后即可打开。"
                )
            elif title == "Completed":
                display_detail = detail if detail.startswith("已确认") else "已将确认的媒体文件保存至下载目录。"
            elif title == "Cancelled":
                display_detail = "本次下载已取消。"
            elif title == "Ready" and detail == "Waiting for a download job":
                display_detail = "等待下载任务"
            else:
                display_detail = detail
            window._galaxy_status_display_var.set(display_title)
            window._galaxy_detail_display_var.set(display_detail)
            determinate = status.get("progressDeterminate", True)
            scope = status.get("progressScope", "job")
            percent = max(0, min(100, round(status.get("progress", 0))))
            if state == "completed":
                label = "100%"
            elif state == "processing":
                label = "处理中 · 进度未知"
            elif state == "paused":
                label = "已暂停"
            elif state in {"failed", "cancelled"}:
                label = "部分完成" if status.get("outputOutcome") == "partial" else "未完成"
            elif state in {"pausing", "cancelling"}:
                label = "正在停止"
            elif state == "downloading":
                label = f"当前文件 / 轨道 · {percent}%" if determinate and scope == "file" else "下载中 · 总量未知"
            elif state == "ready":
                label = "0%"
            else:
                label = "正在准备"
            presenter = getattr(window, "_galaxy_transfer_presentation", None)
            window._percent_text_var.set("" if state == "ready" and presenter is not None else label)
            bar = getattr(window, "_galaxy_progress_bar", None)
            # The current native workbench owns a state-aware compact
            # presentation. Legacy native layouts retain their original bar.
            if presenter is None:
                indeterminate = bool(status.get("busy")) and not determinate and state not in {"failed", "cancelled", "paused"}
            else:
                indeterminate = presenter.update(status)
            if bar is not None and indeterminate != getattr(window, "_galaxy_progress_indeterminate", False):
                if indeterminate:
                    bar.configure(variable="", mode="indeterminate")
                    bar.start(80)
                else:
                    bar.stop()
                    variable = presenter.progress_value if presenter is not None else window.percent_var
                    bar.configure(mode="determinate", variable=variable)
                window._galaxy_progress_indeterminate = indeterminate
        except Exception:
            pass
        try:
            window.after(180, window._galaxy_ui_tick)
        except tk.TclError:
            pass

    def queue_tick(window) -> None:
        try:
            lock = getattr(window, "_queue_lock", None)
            if lock is not None:
                with lock:
                    pending = list(getattr(window, "pending_jobs", []))
            else:
                pending = list(getattr(window, "pending_jobs", []))
            waiting = len(pending)
            active = 1 if bool(getattr(window, "running", False)) else 0
            window._queue_summary_var.set(f"等待 {waiting} 项")
            window._queue_count_var.set(f"当前 {active} · 等待 {waiting}")
            if waiting:
                window._queue_clear_button.state(["!disabled"])
            else:
                window._queue_clear_button.state(["disabled"])
            _render_queue(window, pending)
        except Exception:
            pass
        try:
            window.after(650, window._galaxy_queue_tick)
        except tk.TclError:
            pass
        run_queue_tick_hooks(window)

    window_cls._build_ui = build_ui
    window_cls._galaxy_ui_tick = ui_tick
    window_cls._galaxy_queue_tick = queue_tick
    window_cls._galaxy_desktop_ui_installed = True
    return window_cls


def _queue_row_action(master, *, text: str, command, disabled: bool = False):
    """The actual waiting-row command, with a measured native hit target."""
    button = ActionButton(master, text=text, command=command, kind="ghost", compact=True)
    # The shared native ActionButton normally supplies this already; retain
    # a 44x44 target even for an older facade/font with very narrow glyphs.
    for padding, requested in (("padx", button.winfo_reqwidth()), ("pady", button.winfo_reqheight())):
        extra = max(0, (44 - requested + 1) // 2)
        if extra:
            button.configure(**{padding: int(button.cget(padding)) + extra})
    if disabled:
        button.state(["disabled"])
        # The shared native ActionButton opts into focus explicitly. At a
        # queue boundary that would leave an inert control in Tab order.
        button.configure(takefocus=False)
    return button


def _capture_queue_row_focus(window, panel):
    focus = str(window.tk.call("focus"))
    for index, row in enumerate(panel.winfo_children()):
        for action, button in getattr(row, "_galaxy_queue_action_buttons", {}).items():
            if focus == str(button) and button.winfo_viewable():
                return (getattr(row, "_galaxy_queue_job_id", ""), action, index, focus)
    return None


def _restore_queue_row_focus(window, panel, saved):
    if saved is None:
        return
    job_id, action, index, old_path = saved
    rows = [row for row in panel.winfo_children() if getattr(row, "_galaxy_queue_job_id", "")]
    row = next((item for item in rows if item._galaxy_queue_job_id == job_id), None)
    if row is None and rows:
        # Removal: next waiting row at that position, otherwise previous.
        row = rows[min(index, len(rows)-1)]
    target = None
    if row is not None:
        buttons = row._galaxy_queue_action_buttons
        # Moving to an endpoint can make the original direction disabled.
        # Prefer its enabled opposite on the same logical item, not a
        # different job or a dead widget.
        opposite = {"up": "down", "down": "up", "remove": "remove"}[action]
        for name in (action, opposite, "remove", "up", "down"):
            candidate = buttons.get(name)
            if candidate is not None and str(candidate.cget("state")) != "disabled":
                target = candidate
                break
    if target is None:
        target = getattr(window, "_queue_pause_button", None)
    if target is None:
        return

    # New widgets map at idle. Cancel the prior one-shot on destruction or a
    # newer render and do not override a different current user focus.
    old_timer = getattr(window, "_galaxy_queue_focus_timer", None)
    if old_timer is not None:
        try:
            window.after_cancel(old_timer)
        except tk.TclError:
            pass
    if not getattr(panel, "_galaxy_queue_focus_cleanup_bound", False):
        panel._galaxy_queue_focus_cleanup_bound = True
        def dispose(event):
            if event.widget is panel:
                pending = getattr(window, "_galaxy_queue_focus_timer", None)
                window._galaxy_queue_focus_timer = None
                if pending is not None:
                    try:
                        window.after_cancel(pending)
                    except tk.TclError:
                        pass
        panel.bind("<Destroy>", dispose, add="+")

    def restore(attempt=0):
        window._galaxy_queue_focus_timer = None
        try:
            focus = str(window.tk.call("focus"))
            if (not target.winfo_exists() or str(target.cget("state")) == "disabled"
                    or focus not in {"", str(window), old_path, str(target)}
                    or not panel.winfo_viewable()):
                return
            if target.winfo_viewable():
                target.focus_set()
            elif attempt < 8:
                # The wrapped row can need a second native geometry/map
                # pass after idle. Retry only this owned focus target with
                # a short finite budget, never after a different user focus.
                window._galaxy_queue_focus_timer = window.after(16, lambda: restore(attempt+1))
        except tk.TclError:
            pass
    # Do not restore in a nested idle flush while Tk's original Button
    # key/mouse class binding is still unwinding on the destroyed widget.
    # The next native frame is bounded and the same focus guards apply.
    window._galaxy_queue_focus_timer = window.after(16, restore)


def _queue_display_projection(value, width, measure, lines, unreliable, *, force=False):
    """Display-only head/tail cuts; the original queue label stays on its job."""
    from desktop_native_v17 import (_status_clusters, _status_fallback_candidate,
                                    _status_fit_count, _status_fits_two_lines)

    clusters = _status_clusters(value)
    unsafe = [i for i, cluster in enumerate(clusters)
              if _status_fallback_candidate(cluster) and unreliable(cluster)]
    if not force and not unsafe and (measure(value) <= width or
            (lines == 2 and _status_fits_two_lines(value, width, measure))):
        return value, False
    marker = "… " if lines == 2 else "…"
    if measure(marker) > width:
        marker = "…" if measure("…") <= width else ""
    head = clusters[:unsafe[0]] if unsafe else clusters
    if lines == 2:
        leading = min(_status_fit_count(head, width, measure), max(0, len(clusters)-1))
        first = "".join(head[:leading]).rstrip()
        rest = clusters[max(leading, unsafe[-1]+1):] if unsafe else clusters[min(len(clusters), leading+1):]
        trailing = _status_fit_count(rest, max(0, width-measure(marker)), measure, suffix=True)
        tail = rest[-trailing:] if trailing else []
        while tail and measure(marker+"".join(tail)) > width:
            tail = tail[1:]
        second = (marker + "".join(tail).lstrip()).rstrip()
        return (first + "\n" + second if first else second), True
    # Secondary hostname uses a single quiet line and keeps its domain end.
    budget = max(0, width-measure(marker))
    rest = clusters[unsafe[-1]+1:] if unsafe else clusters
    trailing = min(_status_fit_count(rest, budget//2, measure, suffix=True),
                   max(0, len(clusters)-1))
    tail = rest[-trailing:] if trailing else []
    if not unsafe and trailing:
        head = head[:-trailing]
    leading = min(_status_fit_count(head, max(0, budget-measure("".join(tail))), measure),
                  max(0, len(clusters)-trailing-1))
    result = "".join(head[:leading]) + marker + "".join(tail)
    while leading and measure(result) > width:
        leading -= 1
        result = "".join(head[:leading]) + marker + "".join(tail)
    return result, True


class _QueueLabelProjection:
    """One reusable unmapped native measuring Label for each queue font."""
    def __init__(self, window, example):
        options = {name: example.cget(name) for name in
                   ("font", "padx", "pady", "borderwidth", "highlightthickness", "justify")}
        self.probe = tk.Label(window, **options)
        self.font = tkfont.Font(master=window, font=options["font"])
        self.padding = 2 * sum(example.winfo_pixels(options[key]) for key in
                               ("padx", "borderwidth", "highlightthickness"))
        self.glyphs = {}

    def native_size(self, value, wrap):
        self.probe.configure(text=value, wraplength=wrap)
        return self.probe.winfo_reqwidth(), self.probe.winfo_reqheight()

    def glyph_checker(self):
        from desktop_native_v17 import _status_native_glyph_unreliable
        line_height = self.font.metrics("linespace")
        sentinel = self.font.measure("M")
        remaining = 24

        def check(cluster):
            nonlocal remaining
            key = (line_height, cluster)
            if key in self.glyphs:
                return self.glyphs[key]
            if remaining <= 0:
                return True
            remaining -= 1
            if len(self.glyphs) >= 128:
                self.glyphs.clear()
            self.glyphs[key] = _status_native_glyph_unreliable(
                cluster, self.font, line_height, self.padding, self.native_size, sentinel)
            return self.glyphs[key]
        return check

    def natural_width(self, raw):
        # Only genuinely short, reliably measured text may share the action
        # row. An invalid font measurement must never force inline controls.
        from desktop_native_v17 import _status_clusters, _status_fallback_candidate
        unreliable = self.glyph_checker()
        try:
            if any(_status_fallback_candidate(c) and unreliable(c) for c in _status_clusters(raw)):
                return float("inf")
            width, height = self.native_size(raw, 0)
            nominal = self.font.measure(raw)
            if (width <= self.padding or nominal <= 0 or abs(width-self.padding-nominal)>2
                    or height > self.font.metrics("linespace")+8):
                return float("inf")
            return width
        finally:
            self.probe.configure(text="")

    def publish(self, label, value, width, lines, wrap):
        from desktop_native_v17 import _status_clusters, _status_fallback_candidate
        height_limit = lines*self.font.metrics("linespace")+8
        native = self.native_size(value, wrap)
        if native[0] > width or native[1]>height_limit or (value.strip() and native[0]<=self.padding):
            return False
        if any(_status_fallback_candidate(c) for c in _status_clusters(value)):
            self.native_size("", 0)
            if self.native_size(value, wrap) != native:
                return False
        if str(label.cget("text")) != value or int(label.cget("wraplength")) != wrap:
            label.configure(text=value, wraplength=wrap)
        return (label.winfo_reqwidth(), label.winfo_reqheight()) == native

    def fit(self, label, raw, width, lines):
        line_height = self.font.metrics("linespace")
        key = (raw, width, lines, line_height)
        if getattr(label, "_galaxy_queue_projection_key", None) == key:
            return False
        budget = max(1, width-self.padding-2)

        def display(value, clipped):
            return self.publish(label, value, width, lines, 0 if clipped else budget)

        try:
            value, clipped = _queue_display_projection(raw, budget, self.font.measure, lines, self.glyph_checker())
            if display(value, clipped):
                return True
            # Preserve whole fallback clusters in the authoritative raw
            # label. A native run that's inconsistent is omitted visibly.
            for allowance in (budget, max(1,budget*3//4)):
                value, clipped = _queue_display_projection(raw, allowance, self.font.measure,
                                                            lines, lambda _: True, force=True)
                if display(value, clipped):
                    return True
            if not display("…", True):
                label.configure(text="", wraplength=0)
            return True
        finally:
            self.probe.configure(text="")
            label._galaxy_queue_projection_key = key
            # Remember the normal, native-validated projection separately
            # from any later collision-only decoration.
            label._galaxy_queue_base_projection = (str(label.cget("text")), int(label.cget("wraplength")), width, lines)


def _queue_label_projection(window, label):
    key = tuple(str(label.cget(name)) for name in
                ("font", "padx", "pady", "borderwidth", "highlightthickness", "justify"))
    projectors = getattr(window, "_galaxy_queue_label_projectors", None)
    if projectors is None:
        projectors = window._galaxy_queue_label_projectors = {}
    if key not in projectors:
        projectors[key] = _QueueLabelProjection(window, label)
    return projectors[key]


def _queue_restore_base(entry):
    label, raw, lines, projector = entry
    base, wrap, width, _ = label._galaxy_queue_base_projection
    if str(label.cget("text")) == base and int(label.cget("wraplength")) == wrap:
        return
    if not projector.publish(label, base, width, lines, wrap):
        label._galaxy_queue_projection_key = None
        projector.fit(label, raw, width, lines)
    projector.probe.configure(text="")


def _queue_collision_middle_title(entry, prefix, middle, suffix):
    from desktop_native_v17 import _status_fallback_candidate, _status_fit_count

    label, _raw, lines, projector = entry
    base, _wrap, width, _ = label._galaxy_queue_base_projection
    measure = projector.font.measure
    budget = max(1, width-projector.padding-2)
    unreliable = projector.glyph_checker()
    # A differing glyph that cannot really be painted must not masquerade
    # as a distinguishing label. Use the short-ID fallback instead.
    if not middle or any(_status_fallback_candidate(c) and unreliable(c) for c in middle):
        projector.probe.configure(text="")
        return None
    marker = "… "
    mid = "".join(middle).strip()
    allowance = budget-measure(marker)
    if not mid or allowance <= 0:
        projector.probe.configure(text="")
        return None
    if measure(mid)>allowance:
        mid, _ = _queue_display_projection(mid, allowance, measure, 1, unreliable)
    if not mid or mid.strip("… ")=="":
        projector.probe.configure(text="")
        return None
    # Spend the first-line residual on real common context; the second
    # line retains the already validated original distinguishing suffix.
    unsafe = next((i for i,c in enumerate(prefix) if _status_fallback_candidate(c) and unreliable(c)), len(prefix))
    first_budget = max(0, budget-measure(" … " + mid))
    n = _status_fit_count(prefix[:unsafe], first_budget, measure)
    head = "".join(prefix[:n]).rstrip()
    first = head+" … "+mid if head else marker+mid
    while head and measure(first)>budget:
        n -= 1
        head = "".join(prefix[:n]).rstrip()
        first = head+" … "+mid if head else marker+mid
    second = base.rsplit("\n",1)[-1] if "\n" in base else ""
    if not second.startswith("…"):
        unsafe_tail = max((i for i,c in enumerate(suffix) if _status_fallback_candidate(c) and unreliable(c)), default=-1)
        tail = suffix[unsafe_tail+1:]
        count = _status_fit_count(tail, max(0,budget-measure(marker)), measure, suffix=True)
        second = marker+"".join(tail[-count:]).lstrip() if count else "…"
    value = first+"\n"+second
    projector.probe.configure(text="")
    if lines != 2 or not projector.publish(label, value, width, lines, 0):
        _queue_restore_base(entry)
        projector.probe.configure(text="")
        return None
    projector.probe.configure(text="")
    return value


def _queue_collision_code(row, code):
    # Reuse the quiet existing source label. Keep the full normal title and
    # a bounded domain tail, never a raw URL or a new widget/hover layer.
    from desktop_native_v17 import _status_clusters, _status_fallback_candidate, _status_fit_count

    entries = row._galaxy_queue_projection_labels
    prefix = "同名 " + code
    if len(entries)>1:
        entry = entries[1]
        label, raw, lines, projector = entry
        _base, _wrap, width, _ = label._galaxy_queue_base_projection
        measure = projector.font.measure
        budget = max(1, width-projector.padding-2)
        remaining = budget-measure(prefix+" · ")
        unreliable = projector.glyph_checker()
        clusters = _status_clusters(raw)
        cut = max((i for i,c in enumerate(clusters) if _status_fallback_candidate(c) and unreliable(c)), default=-1)
        safe = clusters[cut+1:]
        if cut<0 and measure(raw)<=remaining:
            suffix = raw
        else:
            n = _status_fit_count(safe, max(0,remaining-measure("…")), measure, suffix=True)
            suffix = "…"+"".join(safe[-n:]) if n else ""
        values = (prefix+" · "+suffix, prefix) if suffix else (prefix,)
    else:
        entry = entries[0]
        label, _raw, lines, projector = entry
        base, _wrap, width, _ = label._galaxy_queue_base_projection
        first = base.split("\n",1)[0]
        values = (first+"\n"+prefix, prefix)
    for value in values:
        if projector.publish(label, value, width, lines, 0):
            projector.probe.configure(text="")
            return True
    # An impossible transient width cannot silently show a failed alias.
    _queue_restore_base(entry)
    projector.probe.configure(text="")
    return False


def _prune_queue_collision_codes(window, pending):
    from desktop_queue_collision import pending_queue_display_codes

    job_ids = [str(getattr(item,"job_id","") or "") for item in pending]
    counts = {job_id:job_ids.count(job_id) for job_id in set(job_ids)}
    seen = getattr(window,"_galaxy_queue_seen_codes",{})
    retired = getattr(window,"_galaxy_queue_retired_codes",set())
    # A number a person actually saw can never silently identify another
    # task later in this window. Never retain codes that were not shown.
    retired.update(code for job_id,code in seen.items() if counts.get(job_id)!=1)
    window._galaxy_queue_retired_codes = retired
    issued = pending_queue_display_codes(job_ids,getattr(window,"_galaxy_queue_issued_codes",{}),retired=retired)
    window._galaxy_queue_issued_codes = issued
    ids = set(issued)
    window._galaxy_queue_seen_codes = {job_id:code for job_id,code in seen.items()
                                      if issued.get(job_id)==code}
    # A group may survive a reorder but never retain a now solitary alias.
    groups = [tuple(job_id for job_id in group if job_id in ids)
              for group in getattr(window,"_galaxy_queue_alias_groups",())]
    window._galaxy_queue_alias_groups = [group for group in groups if len(group)>1]
    active = getattr(window,"_galaxy_queue_active_codes",{})
    window._galaxy_queue_active_codes = {job_id:active[job_id] for group in window._galaxy_queue_alias_groups
                                        for job_id in group if job_id in active}


def _reconcile_queue_collisions(window):
    from desktop_queue_collision import common_title_parts

    window._galaxy_queue_collision_timer = None
    panel = getattr(window,"_queue_panel",None)
    if panel is None or not panel.winfo_exists():
        return
    rows = [row for row in panel.winfo_children() if getattr(row,"_galaxy_queue_projection_labels",None)]
    if not rows:
        return
    # Wait for the actual text columns to finish their ordinary projection.
    # A subsequent Configure supplies the missing row; never spin or call
    # update() while the native grid is still laying out the labels.
    for row in rows:
        width = max(1,row._galaxy_queue_text_frame.winfo_width()-2)
        if any(getattr(e[0],"_galaxy_queue_base_projection",(None,None,None,None))[2]!=width
               for e in row._galaxy_queue_projection_labels):
            return
    signature = tuple((row._galaxy_queue_job_id, tuple((e[1],e[0]._galaxy_queue_base_projection)
                       for e in row._galaxy_queue_projection_labels)) for row in rows)
    if signature == getattr(window,"_galaxy_queue_collision_signature",None):
        return
    window._galaxy_queue_collision_signature = signature
    for row in rows:
        for entry in row._galaxy_queue_projection_labels:
            _queue_restore_base(entry)

    def groups(values):
        by_view = {}
        for row in values:
            labels = row._galaxy_queue_projection_labels
            identity = tuple(str(e[0].cget("text")) for e in labels)
            if identity[0]:
                by_view.setdefault(identity,[]).append(row)
        return [group for group in by_view.values() if len(group)>1]

    # First retain meaningful differences for distinct full names. A code
    # is not a substitute for a real short distinguishing word that fits.
    for group in groups(rows):
        originals = [row._galaxy_queue_projection_labels[0][1] for row in group]
        if len(set(originals))>1:
            prefix,middles,suffix = common_title_parts(originals)
            for row,middle in zip(group,middles):
                _queue_collision_middle_title(row._galaxy_queue_projection_labels[0],prefix,middle,suffix)

    # Remaining identical visible rows (including truly identical titles)
    # need a transparent short local code, based solely on their random ID.
    active = {}
    alias_groups = []
    issued = window._galaxy_queue_issued_codes
    for group in groups(rows):
        ids = tuple(row._galaxy_queue_job_id for row in group)
        for row in group:
            job_id = row._galaxy_queue_job_id
            code = issued.get(job_id,"")
            if code and _queue_collision_code(row,code):
                active[job_id] = code
            elif code:
                # A residual *actual* projected collision may occur even
                # for different raw names. If the existing inline column
                # could not hold the full code, give the layout one bounded
                # reserve for this row lifetime. Its Configure will publish
                # a new base; never recurse or toggle the reserve back and
                # forth while the same rendered list is alive.
                label,_raw,lines,projector = row._galaxy_queue_projection_labels[-1]
                width = label._galaxy_queue_base_projection[2]
                reserve = projector.natural_width("同名 "+code)+4
                if reserve>width and reserve>getattr(row,"_galaxy_queue_code_min_width",0):
                    row._galaxy_queue_code_min_width = reserve
                    row._galaxy_queue_fit_layout()
        if any(job_id in active for job_id in ids):
            alias_groups.append(ids)
    window._galaxy_queue_active_codes = active
    window._galaxy_queue_seen_codes.update(active)
    window._galaxy_queue_alias_groups = alias_groups


def _schedule_queue_collision(window):
    if getattr(window,"_galaxy_queue_collision_timer",None) is None:
        render_key = getattr(window,"_galaxy_queue_render_key",None)
        def reconcile():
            if render_key == getattr(window,"_galaxy_queue_render_key",None):
                _reconcile_queue_collisions(window)
        window._galaxy_queue_collision_timer = window.after_idle(reconcile)


def _arrange_queue_row(row, badge, text, labels, actions):
    """Measure the real title and controls, wrapping only when needed."""
    row.grid_columnconfigure(1, weight=1)
    gap = int(LAYOUT["inline"])
    none = LAYOUT["none"]
    badge.grid(row=0, column=0, sticky="nw", padx=(none, gap))
    text.grid(row=0, column=1, sticky="ew")
    ordered = [row._galaxy_queue_action_buttons[key]
               for key in ("up", "down", "remove") if key in row._galaxy_queue_action_buttons]
    natural_text = max((projector.natural_width(raw) for w, raw, lines, projector in labels), default=1)
    # Exact duplicate title+host tasks always need an entire short code.
    # Reserve its measured width before deciding whether the existing
    # actions fit inline. The code is never clipped to make inline fit.
    natural_text = max(natural_text, getattr(row,"_galaxy_queue_code_min_width",0))
    layout = None

    row._galaxy_queue_projection_labels = labels
    row._galaxy_queue_text_frame = text
    def fit_text(event):
        width = max(1, event.width-2)
        changed = False
        for label, raw, lines, projector in labels:
            if projector.fit(label, raw, width, lines):
                changed = True
        if changed:
            _schedule_queue_collision(row.winfo_toplevel())
    text.bind("<Configure>", fit_text, add="+")

    def fit(event=None):
        nonlocal layout
        width = max(1, (event.width if event is not None else row.winfo_width())
                    - 2 * (int(row.cget("padx")) + int(row.cget("bd")) + int(row.cget("highlightthickness"))))
        if not ordered:
            text.grid_configure(columnspan=2)
            return
        total = sum(w.winfo_reqwidth() for w in ordered) + gap*(len(ordered)-1)
        required_text = max(natural_text,getattr(row,"_galaxy_queue_code_min_width",0))
        inline = width >= badge.winfo_reqwidth() + gap + required_text + gap + total
        columns = len(ordered)
        if not inline:
            # Normally the three actions fit below even in the wide rail's
            # narrow column. Very narrow widths get extra rows, never tiny
            # targets or clipped titles.
            for count in range(len(ordered), 0, -1):
                required = sum(max(w.winfo_reqwidth() for w in ordered[i::count])
                               for i in range(count)) + gap*(count-1)
                if required <= width or count == 1:
                    columns = count
                    break
        key = (inline, columns)
        if key == layout:
            return
        layout = key
        if inline:
            text.grid_configure(columnspan=1)
            actions.grid(row=0, column=2, sticky="e", padx=(gap, none), pady=none)
        else:
            text.grid_configure(columnspan=2)
            actions.grid(row=1, column=0, columnspan=3, sticky="e", padx=none, pady=(gap, none))
        # Reconfigure already-managed controls in place. Unmapping every
        # button during a width change loses native keyboard focus on some
        # Tk/font/window-manager combinations even when the identity survives.
        for idx, button in enumerate(ordered):
            col = idx % columns
            button.grid(row=idx//columns, column=col, sticky="e",
                        padx=(none, gap if col < columns-1 else none), pady=(gap if idx >= columns else none, none))
    row._galaxy_queue_fit_layout = fit
    row.bind("<Configure>", fit, add="+")
    fit()


def _render_queue(window, pending: list[Any]) -> None:
    panel = window._queue_panel
    compact = getattr(window, "_galaxy_transfer_presentation", None) is not None
    if compact and not pending:
        existing = getattr(window, "_galaxy_queue_empty_label", None)
        if existing is not None and existing.winfo_exists() and existing.master is panel:
            # An unchanged empty queue should not rebuild every timer tick.
            return
    # An unchanged waiting list must not destroy focused cancel/reorder
    # widgets on every 650 ms timer (including while the other compact pane
    # is shown). A new identity/order or visible label still rebuilds it.
    key = tuple((id(item), str(getattr(item, "job_id", "")),
                 str(getattr(item, "label", "")), str(getattr(item, "source_host", "")))
                for item in pending)
    if compact and pending and getattr(window, "_galaxy_queue_render_key", None) == key and panel.winfo_children():
        return
    window._galaxy_queue_render_key = key
    timer = getattr(window,"_galaxy_queue_collision_timer",None)
    if timer is not None:
        window.after_cancel(timer)
        window._galaxy_queue_collision_timer = None
    window._galaxy_queue_collision_signature = None
    _prune_queue_collision_codes(window,pending)
    saved_focus = _capture_queue_row_focus(window, panel)
    for child in panel.winfo_children():
        child.destroy()
    if compact:
        # Grid keeps the complete vertical list while a canvas reports
        # its old height during width-dependent row wrapping. Pack can
        # temporarily unmap the focused last row when earlier rows grow.
        panel.grid_columnconfigure(0, weight=1)
    window._galaxy_queue_empty_label = None
    if not pending:
        empty = tk.Frame(
            panel,
            bg=PANEL,
            padx=LAYOUT["micro"],
            pady=LAYOUT["inline"],
        )
        if compact:
            empty.grid(row=0, column=0, sticky="ew")
        else:
            empty.pack(fill="x")
        if compact:
            label = _label(empty, "暂无等待任务。提交新任务后会自动排队。", size="body",
                           color=MUTED, bg=PANEL, wraplength=245, justify="left", anchor="w")
            label.pack(fill="x", anchor="w")

            def fit_empty(event):
                width = max(1, event.width)
                if int(label.cget("wraplength")) != width:
                    label.configure(wraplength=width)

            label.bind("<Configure>", fit_empty, add="+")
            window._galaxy_queue_empty_label = empty
        else:
            _label(empty, "暂无等待任务", size=9, weight="bold", bg=PANEL).pack(anchor="w")
            _label(
                empty,
                "提交新任务后自动排队。",
                size=8,
                color=MUTED,
                bg=PANEL,
                wraplength=245,
                justify="left",
            ).pack(anchor="w", pady=(LAYOUT["micro"], LAYOUT["none"]))
        _restore_queue_row_focus(window, panel, saved_focus)
        return

    from collections import Counter
    # Only true duplicate raw display pairs require the up-front code
    # allowance. Distinct long names/hosts already use their full measured
    # natural column width; ordinary short rows keep the earlier layout.
    raw_counts = Counter((str(getattr(item,"label","Queued download") or "Queued download"),
                          str(getattr(item,"source_host","") or "")) for item in pending[:8])
    for index, queued in enumerate(pending[:8], start=1):
        row = tk.Frame(
            panel,
            bg=PANEL_2,
            padx=LAYOUT["content"],
            pady=LAYOUT["inline"],
            highlightthickness=1,
            highlightbackground=BORDER_SOFT,
        )
        if compact:
            row.grid(row=index-1, column=0, sticky="ew", pady=(LAYOUT["none"], LAYOUT["inline"]))
        else:
            row.pack(fill="x", pady=(LAYOUT["none"], LAYOUT["inline"]))
        number = tk.Frame(row, bg=PANEL_3, padx=LAYOUT["inline"], pady=LAYOUT["micro"])
        _label(number, f"{index:02d}", size=7, weight="bold", color=ACCENT_HOVER, bg=PANEL_3).pack()
        text = tk.Frame(row, bg=PANEL_2)
        label = str(getattr(queued, "label", "Queued download") or "Queued download")
        host = str(getattr(queued, "source_host", "") or "")
        title = _label(text, "…", size=8, weight="bold", bg=PANEL_2,
                       wraplength=220, justify="left", anchor="w")
        title.pack(fill="x")
        labels = [(title, label, 2, _queue_label_projection(window, title))]
        if host:
            host_label = _label(text, "…", size=7, color=SUBTLE, bg=PANEL_2,
                                wraplength=220, justify="left", anchor="w")
            host_label.pack(fill="x", pady=(LAYOUT["micro"], LAYOUT["none"]))
            labels.append((host_label, host, 1, _queue_label_projection(window, host_label)))
        job_id = str(getattr(queued, "job_id", "") or "")
        row._galaxy_queue_job_id = job_id
        if raw_counts[(label,host)]>1:
            code = window._galaxy_queue_issued_codes.get(job_id,"")
            if code:
                # The same native font as the eventual existing source
                # line, plus the Configure column margin. No new widget.
                row._galaxy_queue_code_min_width = labels[-1][3].natural_width("同名 "+code)+4
        row._galaxy_queue_action_buttons = {}
        actions = tk.Frame(row, bg=PANEL_2)
        row._galaxy_queue_action_area = actions
        run_queue_row_hooks(window, row, queued, index - 1, pending)
        if job_id:
            row._galaxy_queue_action_buttons["remove"] = _queue_row_action(
                actions, text="移除", command=lambda value=job_id: _cancel_queued_from_ui(window, value))
        _arrange_queue_row(row, number, text, labels, actions)
    if len(pending) > 8:
        more = _label(panel, f"另有 {len(pending) - 8} 项等待", size=8, color=MUTED)
        if compact:
            more.grid(row=8, column=0, sticky="w", padx=LAYOUT["micro"], pady=(LAYOUT["micro"], LAYOUT["none"]))
        else:
            more.pack(anchor="w", padx=LAYOUT["micro"], pady=(LAYOUT["micro"], LAYOUT["none"]))
    _restore_queue_row_focus(window, panel, saved_focus)


def _cancel_queued_from_ui(window, job_id: str) -> None:
    removed = None
    lock = getattr(window, "_queue_lock", None)
    if lock is None:
        return
    with lock:
        pending = getattr(window, "pending_jobs", [])
        for index, queued in enumerate(pending):
            if str(getattr(queued, "job_id", "")) == job_id:
                removed = pending.pop(index)
                break
    if removed is not None:
        window.set_status(
            window.status_var.get(),
            f"已从等待队列移除：{str(getattr(removed, 'label', 'Queued download'))[:70]}",
        )


def _clear_queue_from_ui(window) -> None:
    clear = getattr(window, "clear_queued_jobs", None)
    if not callable(clear):
        return
    count = int(clear())
    if count:
        window.set_status(window.status_var.get(), f"已清空 {count} 个等待任务；当前任务不受影响。")


def _build_advanced_panel(window, engine_module) -> None:
    from desktop_advanced_layout import field_rows, flow_controls, section_columns, wrap_check, wrap_label

    panel = window._advanced_panel
    preferences = load_preferences(engine_module)
    sponsor_values = set(preferences.get("sponsorBlockCategories") or [])
    window._media_pref_vars = {
        "segmentStart": tk.StringVar(value=str(preferences.get("segmentStart") or "")),
        "segmentEnd": tk.StringVar(value=str(preferences.get("segmentEnd") or "")),
        "splitChapters": tk.BooleanVar(value=bool(preferences.get("splitChapters", False))),
        "subtitleMode": tk.StringVar(value=str(preferences.get("subtitleMode") or "both")),
        "subtitleLanguages": tk.StringVar(value=",".join(preferences.get("subtitleLanguages") or [])),
        "audioLanguages": tk.StringVar(value=",".join(preferences.get("audioLanguages") or [])),
        "useAria2c": tk.BooleanVar(value=bool(preferences.get("useAria2c", False))),
    }
    for category, _label_text in SPONSOR_LABELS:
        window._media_pref_vars[f"sb:{category}"] = tk.BooleanVar(value=category in sponsor_values)

    presets = tk.Frame(panel, bg=PANEL_2)
    presets.pack(fill="x")
    _label(presets, "快捷方案", size=8, weight="bold", bg=PANEL_2).pack(anchor="w")
    preset_actions = tk.Frame(presets, bg=PANEL_2)
    preset_actions.pack(fill="x", pady=(LAYOUT["micro"], LAYOUT["none"]))
    preset_buttons = []
    for key, label in (("standard", "标准"), ("course", "课程/播客"), ("clean", "去赞助"), ("fast", "高速")):
        button = ActionButton(
            preset_actions,
            text=label,
            command=lambda value=key: _apply_preset(window, engine_module, value),
            kind="ghost",
            compact=True,
        )
        if key == "fast" and not aria2c_available(engine_module):
            button.state(["disabled"])
        preset_buttons.append(button)
    flow_controls(preset_actions, preset_buttons)

    window._preset_status_var = tk.StringVar(value="所有高级项默认关闭；快捷方案只修改下面这些默认值。")
    preset_status = _label(panel, variable=window._preset_status_var, size=7, color=SUBTLE, bg=PANEL_2)
    preset_status.pack(anchor="w", pady=(LAYOUT["inline"], LAYOUT["content"]))
    wrap_label(panel, preset_status)

    columns = tk.Frame(panel, bg=PANEL_2)
    columns.pack(fill="x")
    columns.grid_columnconfigure(0, weight=1, uniform="advanced")
    columns.grid_columnconfigure(1, weight=1, uniform="advanced")

    left = tk.Frame(columns, bg=PANEL_2)
    left.grid(row=0, column=0, sticky="new", padx=(LAYOUT["none"], LAYOUT["content"]))
    right = tk.Frame(columns, bg=PANEL_2)
    right.grid(row=0, column=1, sticky="new", padx=(LAYOUT["content"], LAYOUT["none"]))

    _label(left, "片段与章节", size=8, weight="bold", bg=PANEL_2).pack(anchor="w")
    segment = tk.Frame(left, bg=PANEL_2)
    segment.pack(fill="x", pady=(LAYOUT["inline"], LAYOUT["none"]))
    field_rows(segment, (
        (_label(segment, "开始", size=7, color=MUTED, bg=PANEL_2),
         _entry(segment, window._media_pref_vars["segmentStart"], width=11)),
        (_label(segment, "结束", size=7, color=MUTED, bg=PANEL_2),
         _entry(segment, window._media_pref_vars["segmentEnd"], width=11)),
    ), allow_two=True)
    segment_hint = _label(left, "例如 01:20 → 03:45；留空表示完整视频。", size=7, color=SUBTLE, bg=PANEL_2)
    segment_hint.pack(anchor="w", pady=(LAYOUT["micro"], LAYOUT["micro"]))
    wrap_label(left, segment_hint)
    chapters = _check(left, "按章节拆分", window._media_pref_vars["splitChapters"])
    chapters.pack(anchor="w")
    wrap_check(left, chapters)

    _divider(left, bg=PANEL_2).pack(fill="x", pady=(LAYOUT["content"], LAYOUT["inline"]))
    _label(left, "字幕与音轨", size=8, weight="bold", bg=PANEL_2).pack(anchor="w")
    subtitle = tk.Frame(left, bg=PANEL_2)
    subtitle.pack(fill="x", pady=(LAYOUT["inline"], LAYOUT["none"]))
    field_rows(subtitle, (
        (_label(subtitle, "字幕来源", size=7, color=MUTED, bg=PANEL_2),
         ttk.Combobox(
             subtitle,
             textvariable=window._media_pref_vars["subtitleMode"],
             values=("manual", "auto", "both"),
             width=9,
             state="readonly",
             style="Galaxy.TCombobox",
         )),
    ))
    language = tk.Frame(left, bg=PANEL_2)
    language.pack(fill="x", pady=(LAYOUT["inline"], LAYOUT["none"]))
    field_rows(language, (
        (_label(language, "字幕语言", size=7, color=MUTED, bg=PANEL_2),
         _entry(language, window._media_pref_vars["subtitleLanguages"], width=22)),
        (_label(language, "音轨语言", size=7, color=MUTED, bg=PANEL_2),
         _entry(language, window._media_pref_vars["audioLanguages"], width=22)),
    ))

    _label(right, "SponsorBlock", size=8, weight="bold", bg=PANEL_2).pack(anchor="w")
    sponsor_hint = _label(right, "按分类移除区段，默认全部关闭。", size=7, color=SUBTLE, bg=PANEL_2)
    sponsor_hint.pack(anchor="w", pady=(LAYOUT["micro"], LAYOUT["inline"]))
    wrap_label(right, sponsor_hint)
    sponsor_grid = tk.Frame(right, bg=PANEL_2)
    sponsor_grid.pack(fill="x")
    sponsor_controls = [
        _check(sponsor_grid, label_text, window._media_pref_vars[f"sb:{category}"])
        for category, label_text in SPONSOR_LABELS
    ]
    flow_controls(sponsor_grid, sponsor_controls, maximum=2)

    _divider(right, bg=PANEL_2).pack(fill="x", pady=(LAYOUT["content"], LAYOUT["inline"]))
    _label(right, "下载器", size=8, weight="bold", bg=PANEL_2).pack(anchor="w")
    aria2 = _check(right, "aria2c 多连接加速（yt-dlp 仍负责解析）", window._media_pref_vars["useAria2c"])
    aria2.pack(anchor="w", pady=(LAYOUT["inline"], LAYOUT["none"]))
    wrap_check(right, aria2)
    if not aria2c_available(engine_module):
        aria2.configure(state="disabled", disabledforeground=SUBTLE, takefocus=False)
        aria2_hint = _label(
            right,
            "未检测到 aria2c；安装后重新启动 Engine 即可启用。",
            size=7,
            color=SUBTLE,
            bg=PANEL_2,
        )
        aria2_hint.pack(anchor="w", pady=(LAYOUT["micro"], LAYOUT["none"]))
        wrap_label(right, aria2_hint)

    section_columns(columns, left, right)
    buttons = tk.Frame(panel, bg=PANEL_2)
    buttons.pack(fill="x", pady=(LAYOUT["content"], LAYOUT["none"]))
    flow_controls(buttons, (
        ActionButton(
            buttons,
            text="恢复默认",
            command=lambda: _reset_media_preferences(window, engine_module),
            kind="ghost",
            compact=True,
        ),
        ActionButton(
            buttons,
            text="保存默认设置",
            command=lambda: _save_media_preferences(window, engine_module),
            kind="secondary",
            compact=True,
        ),
    ))


def _entry(master, variable: tk.Variable, width: int) -> tk.Entry:
    return tk.Entry(
        master,
        textvariable=variable,
        width=width,
        font=("Segoe UI", 8),
        bg=BG,
        fg=TEXT,
        insertbackground=TEXT,
        relief="flat",
        bd=0,
        highlightthickness=1,
        highlightbackground=BORDER,
        highlightcolor=ACCENT,
    )


def _check(master, text: str, variable: tk.BooleanVar) -> tk.Checkbutton:
    return tk.Checkbutton(
        master,
        text=text,
        variable=variable,
        font=("Segoe UI", 8),
        bg=PANEL_2,
        fg=MUTED,
        activebackground=PANEL_2,
        activeforeground=TEXT,
        selectcolor=BG,
        highlightthickness=0,
        bd=0,
        cursor="hand2",
    )


def _toggle_advanced(window) -> None:
    from desktop_advanced_layout import CLOSED_TITLE, OPEN_TITLE

    window._advanced_open = not bool(getattr(window, "_advanced_open", False))
    if window._advanced_open:
        window._advanced_panel.pack(fill="x", pady=(LAYOUT["inline"], LAYOUT["none"]))
        window._advanced_toggle_var.set(OPEN_TITLE)
    else:
        panel = window._advanced_panel
        # A native mouse click need not focus its Button. Return an input's
        # focus to the owning disclosure before hiding the subtree.
        focus = str(window.tk.call("focus"))
        path = str(panel)
        toggle = getattr(window, "_advanced_toggle_button", None)
        if toggle is not None and (focus == path or focus.startswith(path + ".")):
            toggle.focus_set()
        panel.pack_forget()
        window._advanced_toggle_var.set(CLOSED_TITLE)


def _apply_preset(window, engine_module, preset: str) -> None:
    values = window._media_pref_vars
    values["segmentStart"].set("")
    values["segmentEnd"].set("")
    values["splitChapters"].set(False)
    values["subtitleMode"].set("both")
    values["subtitleLanguages"].set("")
    values["audioLanguages"].set("")
    values["useAria2c"].set(False)
    for category, _label_text in SPONSOR_LABELS:
        values[f"sb:{category}"].set(False)

    if preset == "course":
        values["splitChapters"].set(True)
        window._preset_status_var.set("课程/播客：按章节拆分；字幕来源保留人工 + 自动。")
    elif preset == "clean":
        for category in ("sponsor", "selfpromo", "interaction"):
            values[f"sb:{category}"].set(True)
        window._preset_status_var.set("去赞助：移除赞助、自我推广和互动提醒；不会移除片头片尾。")
    elif preset == "fast":
        values["useAria2c"].set(bool(aria2c_available(engine_module)))
        window._preset_status_var.set("高速：启用 aria2c；yt-dlp 继续负责格式选择与调度。")
    else:
        window._preset_status_var.set("标准：恢复完整视频与默认 yt-dlp 行为。")


def _save_media_preferences(window, engine_module) -> None:
    values = window._media_pref_vars
    categories = [
        category
        for category, _label_text in SPONSOR_LABELS
        if bool(values[f"sb:{category}"].get())
    ]
    cleaned = save_preferences(
        engine_module,
        {
            "segmentStart": values["segmentStart"].get(),
            "segmentEnd": values["segmentEnd"].get(),
            "splitChapters": bool(values["splitChapters"].get()),
            "subtitleMode": values["subtitleMode"].get(),
            "subtitleLanguages": values["subtitleLanguages"].get(),
            "audioLanguages": values["audioLanguages"].get(),
            "sponsorBlockCategories": categories,
            "useAria2c": bool(values["useAria2c"].get()),
        },
    )
    for key in ("segmentStart", "segmentEnd", "subtitleMode"):
        values[key].set(str(cleaned.get(key) or ""))
    values["subtitleLanguages"].set(",".join(cleaned.get("subtitleLanguages") or []))
    values["audioLanguages"].set(",".join(cleaned.get("audioLanguages") or []))
    cleaned_categories = set(cleaned.get("sponsorBlockCategories") or [])
    for category, _label_text in SPONSOR_LABELS:
        values[f"sb:{category}"].set(category in cleaned_categories)
    values["useAria2c"].set(bool(cleaned.get("useAria2c", False)))
    window._preset_status_var.set("已保存。新任务在网页没有单独覆盖时会使用这些默认值。")


def _reset_media_preferences(window, engine_module) -> None:
    _apply_preset(window, engine_module, "standard")
    _save_media_preferences(window, engine_module)
    window._preset_status_var.set("已恢复并保存标准默认设置。")


_DIAGNOSTICS_COPY_FEEDBACK_MS = 1800


def _show_diagnostics_copy_feedback(window) -> None:
    """A local action receipt must not replace the current transfer status."""
    button = getattr(window, "_copy_diag_button", None)
    if button is None or not button.winfo_exists():
        return
    previous = getattr(button, "_galaxy_diagnostics_copy_feedback", None)
    original = str(button.cget("text"))
    if previous is not None:
        if original == previous[2]:
            original = previous[1]
        try:
            button.after_cancel(previous[3])
        except tk.TclError:
            pass

    # The two existing navigation captions get same-length feedback. Keep
    # the native command, icon, focus, style and measured target unchanged.
    notice = "复制成功" if len(original) <= 4 else "诊断复制成功"
    token = object()
    button.configure(text=notice)

    def restore():
        current = getattr(button, "_galaxy_diagnostics_copy_feedback", None)
        if current is None or current[0] is not token:
            return
        button._galaxy_diagnostics_copy_feedback = None
        try:
            if button.winfo_exists() and str(button.cget("text")) == notice:
                button.configure(text=original)
        except tk.TclError:
            pass

    timer = button.after(_DIAGNOSTICS_COPY_FEEDBACK_MS, restore)
    button._galaxy_diagnostics_copy_feedback = (token, original, notice, timer)
    if not getattr(button, "_galaxy_diagnostics_copy_cleanup_bound", False):
        button._galaxy_diagnostics_copy_cleanup_bound = True

        def dispose(event):
            if event.widget is not button:
                return
            pending = getattr(button, "_galaxy_diagnostics_copy_feedback", None)
            button._galaxy_diagnostics_copy_feedback = None
            if pending is not None:
                try:
                    button.after_cancel(pending[3])
                except tk.TclError:
                    pass

        button.bind("<Destroy>", dispose, add="+")


def _copy_diagnostics(window, engine_module) -> None:
    try:
        queue_length = len(getattr(window, "pending_jobs", []))
        text = "\n".join(
            (
                "Galaxy Local Engine diagnostics",
                f"version={engine_module.VERSION}",
                f"status={window.status_var.get()}",
                f"ffmpeg={'ready' if engine_module.ffmpeg_dir() is not None else 'missing'}",
                f"yt-dlp={'ready' if engine_module.external_ytdlp_path(engine_module.app_dir()) is not None else 'missing'}",
                f"aria2c={'ready' if aria2c_available(engine_module) else 'missing'}",
                f"active={'1' if bool(getattr(window, 'running', False)) else '0'}",
                f"queued={queue_length}",
            )
        )
        window.clipboard_clear()
        window.clipboard_append(text)
        window.update_idletasks()
        _show_diagnostics_copy_feedback(window)
    except tk.TclError:
        pass


def _check_update(window, engine_module) -> None:
    button = window._update_button
    button.state(["disabled"])
    window._latest_var.set(f"当前 v{engine_module.VERSION} · 正在检查…")

    def worker() -> None:
        info = check_latest_stable(engine_module.VERSION)

        def finish() -> None:
            button.state(["!disabled"])
            if info.error:
                window._latest_var.set(f"当前 v{engine_module.VERSION} · 检查失败")
                messagebox.showwarning(
                    engine_module.APP_NAME,
                    f"无法检查 GitHub 稳定版更新。\n\n{info.error}",
                    parent=window,
                )
                return
            latest = info.latest_version or "—"
            if not info.update_available:
                window._latest_var.set(f"当前 v{engine_module.VERSION} · 最新 v{latest}")
                messagebox.showinfo(
                    engine_module.APP_NAME,
                    f"当前版本 v{engine_module.VERSION} 已是最新稳定版。",
                    parent=window,
                )
                return
            window._latest_var.set(f"当前 v{engine_module.VERSION} · 可更新 v{latest}")
            approved = messagebox.askyesno(
                engine_module.APP_NAME,
                f"发现稳定版 v{latest}。\n\n是否打开 GitHub Release 页面？\n程序不会自动替换当前 EXE。",
                parent=window,
            )
            if approved:
                webbrowser.open(info.release_url)

        try:
            window.after(0, finish)
        except tk.TclError:
            pass

    threading.Thread(target=worker, name="GalaxyUpdateCheck", daemon=True).start()
