from __future__ import annotations

import tkinter as tk
import tkinter.font as tkfont
import time
import unicodedata
import webbrowser
from tkinter import ttk

from desktop_design_tokens import COLOR, LAYOUT, THEME_MODE, TYPE, font, target_padding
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


def _brand_mark(canvas: tk.Canvas, side: int) -> None:
    from desktop_icon_raster import brand_png
    canvas.delete("all")
    logo = tk.PhotoImage(master=canvas, data=brand_png(side, ui.TEXT, ui.ACCENT), format="png")
    canvas._galaxy_brand_image = logo
    canvas.create_image(side / 2, side / 2, image=logo)


def _make_titlebar_icon(master: tk.Misc, size: int = 32) -> tk.PhotoImage:
    from desktop_icon_raster import brand_png
    return tk.PhotoImage(master=master, data=brand_png(size, ui.TEXT, ui.ACCENT), format="png")


def _configure_styles(window) -> None:
    style = ttk.Style(window)
    try:
        style.theme_use("clam")
    except tk.TclError:
        pass
    if THEME_MODE == "light":
        # Third-party and legacy dialogs also use plain Tk/ttk controls.
        # Theme them when they do not explicitly select a Galaxy style.
        for resource, value in (
            ("*background", ui.PANEL), ("*foreground", ui.TEXT),
            ("*activeBackground", ui.PANEL_2), ("*activeForeground", ui.TEXT),
            ("*selectBackground", ui.ACCENT), ("*selectForeground", COLOR["on_accent"]),
            ("*highlightColor", ui.FOCUS),
        ):
            window.option_add(resource, value, "interactive")
        style.configure(".", background=ui.PANEL, foreground=ui.TEXT,
                        bordercolor=ui.BORDER, fieldbackground=ui.PANEL_3,
                        lightcolor=ui.PANEL, darkcolor=ui.PANEL,
                        troughcolor=ui.PANEL_2, selectbackground=ui.ACCENT,
                        selectforeground=COLOR["on_accent"], focuscolor=ui.FOCUS)
        style.configure("TFrame", background=ui.PANEL)
        style.configure("TLabel", background=ui.PANEL, foreground=ui.TEXT)
        style.configure("TEntry", fieldbackground=ui.PANEL_3, foreground=ui.TEXT,
                        insertcolor=ui.TEXT)
        style.configure("TCombobox", fieldbackground=ui.PANEL_3, foreground=ui.TEXT,
                        background=ui.PANEL_2, arrowcolor=ui.MUTED)
        for control in ("TEntry", "TCombobox"):
            style.map(control, fieldbackground=[("disabled", ui.PANEL_2), ("readonly", ui.PANEL_3)],
                      foreground=[("disabled", ui.SUBTLE), ("readonly", ui.TEXT)],
                      bordercolor=[("focus", ui.FOCUS)])
        for control in ("TButton", "TCheckbutton", "TRadiobutton", "TNotebook.Tab"):
            style.configure(control, background=ui.PANEL, foreground=ui.TEXT)
            style.map(control, background=[("pressed", ui.PANEL_2), ("active", ui.PANEL_2)],
                      foreground=[("disabled", ui.SUBTLE)],
                      bordercolor=[("focus", ui.FOCUS)])
        style.map("TNotebook.Tab", background=[("selected", COLOR["selection_fill"]), ("active", ui.PANEL_2)],
                  foreground=[("selected", COLOR["selection_text"]), ("disabled", ui.SUBTLE)])
        style.configure("TCheckbutton", indicatorcolor=ui.PANEL_3)
        style.configure("TRadiobutton", indicatorcolor=ui.PANEL_3)
        style.configure("Treeview", background=ui.PANEL_3, fieldbackground=ui.PANEL_3, foreground=ui.TEXT)
        style.map("Treeview", background=[("selected", ui.ACCENT)], foreground=[("selected", COLOR["on_accent"])])
        style.configure("Treeview.Heading", background=ui.PANEL_2, foreground=ui.TEXT)
        style.map("Treeview.Heading", background=[("active", ui.PANEL)], foreground=[("active", ui.TEXT)])
        for control in ("Vertical.TScrollbar", "Horizontal.TScrollbar"):
            style.configure(control, troughcolor=ui.PANEL, background=COLOR["scroll_thumb"],
                            bordercolor=ui.PANEL, arrowcolor=ui.TEXT,
                            lightcolor=COLOR["scroll_thumb"], darkcolor=COLOR["scroll_thumb"])
            style.map(control, background=[("pressed", COLOR["scroll_thumb_hover"]), ("active", COLOR["scroll_thumb_hover"])])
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


class _ComponentStatusRow:
    """A named component plus a literal status; never rely only on color."""

    def __init__(self, master, label: str, *, capability=False, optional=False):
        self.capability = capability
        self.optional = optional
        self.row = tk.Frame(master, bg=ui.PANEL, pady=3)
        self.row.grid_columnconfigure(1, weight=1)
        ratio = max(1.0, float(master.tk.call("tk", "scaling")) / (96.0 / 72.0))
        self.side = max(14, round(15 * ratio))
        self.icon = tk.Canvas(self.row, width=self.side, height=self.side, bg=ui.PANEL, bd=0, highlightthickness=0)
        self.icon.grid(row=0, column=0, sticky="w")
        self.name = _label(self.row, label, size="body_sm", color=ui.MUTED, anchor="w")
        self.name.grid(row=0, column=1, sticky="ew", padx=(7, 5))
        self.status = _label(self.row, "", size="body_sm", color=ui.SUBTLE, anchor="e")
        self.status.grid(row=0, column=2, sticky="e")
        self._last = object()
        self._layout = None
        self._name_font = tkfont.Font(master=master, font=self.name.cget("font"))
        self._status_font = tkfont.Font(master=master, font=self.status.cget("font"))
        self.row.bind("<Configure>", lambda event: self.fit(event.width), add="+")

    def fit(self, width=None):
        width = self.row.winfo_width() if width is None else width
        if width <= 1:
            return
        needed = (self.side + 12 + 8 + self._name_font.measure(self.name.cget("text"))
                  + self._status_font.measure(self.status.cget("text")))
        stacked = width < needed
        if stacked != self._layout:
            self._layout = stacked
            self.name.grid_configure(columnspan=2 if stacked else 1)
            self.row.grid_columnconfigure(2, weight=0, minsize=0)
            if stacked:
                self.status.grid(row=1, column=1, columnspan=2, sticky="w", padx=(7, 0))
            else:
                self.status.grid(row=0, column=2, columnspan=1, sticky="e", padx=0)
        limit = max(1, width - self.side - 16) if stacked else 0
        for label in (self.name, self.status):
            if int(label.cget("wraplength") or 0) != limit:
                label.configure(wraplength=limit, justify="left")

    def update(self, detected, *, optional=None):
        if optional is not None:
            self.optional = optional
        key = (detected, self.optional)
        if key == self._last:
            return
        self._last = key
        if detected is None:
            label, color = "未确认", ui.SUBTLE
        elif detected:
            label, color = ("可用" if self.capability else "已检测到"), ui.SUCCESS
        else:
            label = "不可用" if self.capability else "未检测到"
            color = ui.SUBTLE if self.optional else ui.DANGER
        self.status.configure(text=label, fg=color)
        self.fit()
        size = self.side
        stroke = max(1, round(size / 12))
        self.icon.delete("all")
        self.icon.create_oval(2, 2, size-2, size-2, outline=color, width=stroke)
        if detected:
            self.icon.create_line(size*.27, size*.52, size*.43, size*.68, size*.73, size*.35,
                                  fill=color, width=stroke, capstyle="round", joinstyle="round")
        elif detected is None or self.optional:
            self.icon.create_line(size*.32, size*.5, size*.68, size*.5, fill=color, width=stroke)
        else:
            self.icon.create_line(size*.5, size*.28, size*.5, size*.56, fill=color, width=stroke, capstyle="round")
            self.icon.create_oval(size*.44, size*.65, size*.56, size*.77, outline="", fill=color)


class _ComponentStatusPresentation:
    """Local discovery only; external yt-dlp is not the embedded engine."""

    def __init__(self, parent, engine_module):
        self.engine = engine_module
        self.rows = {
            "ffmpeg": _ComponentStatusRow(parent, "FFmpeg"),
            "externalYtdlp": _ComponentStatusRow(parent, "yt-dlp（外部）", optional=True),
            "embeddedYtdlp": _ComponentStatusRow(parent, "内置引擎", capability=True),
            "aria2": _ComponentStatusRow(parent, "aria2（可选）", optional=True),
        }
        for row in self.rows.values():
            row.row.pack(fill="x")
        self.next_check = 0.0
        self.refresh(force=True)

    @staticmethod
    def _local_check(check):
        try:
            return bool(check())
        except (OSError, RuntimeError, ValueError):
            return None

    def refresh(self, *, force=False):
        now = time.monotonic()
        if not force and now < self.next_check:
            return
        self.next_check = now + 5.0
        engine = self.engine
        embedded = callable(getattr(engine, "YoutubeDL", None))
        self.rows["ffmpeg"].update(self._local_check(lambda: engine.ffmpeg_dir() is not None))
        self.rows["externalYtdlp"].update(
            self._local_check(lambda: engine.external_ytdlp_path(engine.app_dir()) is not None), optional=embedded)
        self.rows["embeddedYtdlp"].update(embedded)
        self.rows["aria2"].update(self._local_check(lambda: aria2c_available(engine)))


class _CurrentTaskActions:
    """Same commands/controls, a compact state-sensitive action hierarchy."""

    def __init__(self, window, parent):
        self.window = window
        self.parent = parent
        self.cancel = window.cancel_button
        self.details = window._job_detail_button
        self.folder = window.folder_button
        self.file = window._open_file_button
        self.widgets = (self.cancel, self.details, self.folder, self.file)
        self._layout = None
        self._presentation = None
        for button in self.widgets:
            button.pack_forget()
            # Uniform labels and targets without the oversized 2x2 desktop
            # grid. Existing native focus/hover/pressed behavior is retained.
            button._normal_padx = 11
            button.configure(font=font("body_sm", bold=True), padx=11)
            _compact_shell_action(button)
        parent.bind("<Configure>", lambda event: self.fit(int(event.width)), add="+")
        self.fit()

    def fit(self, width=None):
        width = self.parent.winfo_width() if width is None else width
        needed = sum(w.winfo_reqwidth() for w in self.widgets) + 3 * 7
        needed_pair = 2 * max(w.winfo_reqwidth() for w in self.widgets) + 7
        columns = 4 if width >= needed else (2 if width >= needed_pair else 1)
        if columns == self._layout:
            return
        self._layout = columns
        for button in self.widgets:
            button.grid_forget()
        for index in range(5):
            self.parent.grid_columnconfigure(index, weight=0, uniform="", minsize=0)
        if columns == 4:
            self.parent.grid_columnconfigure(2, weight=1, minsize=7)
            self.cancel.grid(row=0, column=0, sticky="w")
            self.details.grid(row=0, column=1, padx=(7, 0), sticky="w")
            self.folder.grid(row=0, column=3, padx=(0, 7), sticky="e")
            self.file.grid(row=0, column=4, sticky="e")
        else:
            for index in range(columns):
                self.parent.grid_columnconfigure(index, weight=1, uniform="current-actions")
            for index, button in enumerate(self.widgets):
                button.grid(row=index // columns, column=index % columns, sticky="ew",
                            padx=(0, 7) if columns == 2 and index % 2 == 0 else 0,
                            pady=(0, 5) if index // columns < (len(self.widgets)-1)//columns else 0)

    def update(self, status):
        # Existing verified-file admission remains authoritative. A partial
        # result may open its completed item, but never gets full-success
        # primary emphasis. Legacy completion without a receipt stays neutral.
        enabled = str(self.file.cget("state")) != "disabled"
        outcome = status.get("outputOutcome")
        count = status.get("verifiedOutputCount")
        complete = (enabled and status.get("state") == "completed" and outcome == "complete"
                    and type(count) is int and count > 0)
        partial = enabled and status.get("state") == "failed" and outcome == "partial"
        presentation = (complete, partial)
        if presentation == self._presentation:
            return
        self.file.set_kind("primary" if complete else "secondary")
        self.file.configure(text="打开已完成文件" if partial else "打开文件")
        self.fit()
        self._presentation = presentation


def _status_clusters(text: str) -> list[str]:
    """Keep common combining/variation/ZWJ sequences intact in visual cuts."""
    clusters: list[str] = []
    for char in text:
        if clusters and (unicodedata.category(char).startswith("M") or char == "\u200d"
                         or clusters[-1].endswith("\u200d") or "\U0001f3fb" <= char <= "\U0001f3ff"
                         or ("\U0001f1e6" <= char <= "\U0001f1ff"
                             and len(clusters[-1]) == 1
                             and "\U0001f1e6" <= clusters[-1] <= "\U0001f1ff")):
            clusters[-1] += char
        else:
            clusters.append(char)
    return clusters


def _status_fit_count(clusters: list[str], width: int, measure, *, suffix=False) -> int:
    low, high = 0, len(clusters)
    while low < high:
        middle = (low + high + 1) // 2
        part = clusters[-middle:] if suffix else clusters[:middle]
        if measure("".join(part)) <= width:
            low = middle
        else:
            high = middle - 1
    return low


def _status_fits_two_lines(value: str, width: int, measure) -> bool:
    # Approximate Tk's actual word/character breaks using the same configured
    # font, retaining explicit lines and stopping as soon as a third is needed.
    lines = 0
    for physical in value.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        lines += 1
        if lines > 2:
            return False
        if measure(physical) <= width:
            continue
        remaining = _status_clusters(physical)
        while remaining:
            count = _status_fit_count(remaining, width, measure)
            if count >= len(remaining):
                break
            if count <= 0:
                return False
            # Prefer the last complete word when Tk can break there.
            split = next((i for i in range(count, 0, -1) if remaining[i-1].isspace()), count)
            skip = split
            while skip < len(remaining) and remaining[skip].isspace():
                skip += 1
            remaining = remaining[skip:]
            if remaining:
                lines += 1
                if lines > 2:
                    return False
    return True


def _status_fallback_candidate(cluster: str) -> bool:
    # Native fallback for joined/variation and pictographic glyphs can be
    # different from the configured text font (notably color fonts on X11).
    return any(char in "\u200d\ufe0f" or (ord(char) >= 0x2600
               and unicodedata.category(char) == "So") for char in cluster)


def _status_native_glyph_unreliable(cluster, text_font, line_height, padding, native_size, sentinel_width):
    """Cross-check nominal and native geometry for a fallback glyph run."""
    context = "M" + cluster + "M"
    metrics = [(text_font.measure(cluster), native_size(cluster, 0),
                text_font.measure(context), native_size(context, 0)) for _ in range(3)]
    return (len(set(metrics)) != 1 or any(
        nominal <= 0 or nominal > max(8, len(cluster)*line_height*3)
        or native_width <= padding
        or abs(native_width - padding - nominal) > 2
        or native_height > line_height + 8
        or abs(run_nominal - (2 * sentinel_width + nominal)) > 4
        or abs(run_width - padding - run_nominal) > 2
        or run_height > line_height + 8
        for nominal, (native_width, native_height), run_nominal, (run_width, run_height) in metrics))


def _project_transfer_detail(value: str, width: int, measure, *, unreliable=None,
                             force=False) -> tuple[str, bool]:
    """Bound only the on-screen status; never alter its authoritative value."""
    clusters = _status_clusters(" ".join(value.split()))
    unsafe = [index for index, cluster in enumerate(clusters)
              if unreliable is not None and _status_fallback_candidate(cluster) and unreliable(cluster)]
    if not force and not unsafe and _status_fits_two_lines(value, width, measure):
        return value, False
    # A visible middle ellipsis exposes both the error/title beginning and
    # its distinguishing tail (often the file extension). The existing
    # Task Details action is explicitly indicated, not another scroll pane.
    marker = "… 任务详情 · "
    if measure(marker) > width:
        marker = "…详情 "
    if measure(marker) > width:
        marker = "…" if measure("…") <= width else ""
    # A broken fallback cluster is middle omission, not a modified original
    # glyph: exact prefix before the first, exact suffix after the last.
    head = clusters[:unsafe[0]] if unsafe else clusters
    leading = min(_status_fit_count(head, width, measure), max(0, len(clusters)-1))
    first = "".join(clusters[:leading]).rstrip()
    rest = clusters[max(leading, unsafe[-1]+1):] if unsafe else clusters[leading:]
    trailing = _status_fit_count(rest, max(0, width-measure(marker)), measure, suffix=True)
    tail = rest[-trailing:] if trailing else []
    while tail and measure(marker+"".join(tail)) > width:
        tail = tail[1:]
    tail_text = "".join(tail).lstrip()
    if marker.endswith("· ") and tail_text.startswith("·"):
        tail_text = tail_text[1:].lstrip()
    second = marker + tail_text if tail_text else marker.rstrip().removesuffix("·").rstrip()
    return (first + "\n" + second if first else second), True


class _TransferPresentation:
    """Compact status; transfer geometry and metrics exist only when useful.

    Keep the actual bridge status as the source of truth. Showing a progress
    control is not a substitute for a known total or a verified final file.
    """

    _ACTIVE = frozenset({"starting", "resuming", "downloading", "processing"})
    _METRICS = (("速度", "speed"), ("剩余时间", "eta"), ("当前文件已下载", "downloaded"))
    _UNAVAILABLE = frozenset({"", "—", "-", "n/a", "na", "unknown", "none"})

    def __init__(self, window, current, engine_module):
        self.window = window
        self.current = current
        self.engine_module = engine_module
        self.state_line = tk.Frame(current, bg=ui.PANEL)
        self.state_line.pack(fill="x", pady=(LAYOUT["inline"], LAYOUT["none"]))
        self.state_line.grid_columnconfigure(1, weight=1)
        self.state = _label(self.state_line, variable=window._galaxy_status_display_var,
                            size="body", weight="bold", color=ui.MUTED, anchor="w")
        # Keep the raw display variable available to the bridge/UI and the
        # existing details dialog. Only this Label receives a projection.
        self.detail_display = tk.StringVar(value=window._galaxy_detail_display_var.get())
        self.detail = _label(self.state_line, variable=self.detail_display,
                             size="body_sm", color=ui.MUTED, justify="left",
                             anchor="nw", wraplength=400)
        self.detail_truncated = False
        self._detail_projection_key = None
        self._detail_identity = None
        self._detail_font = tkfont.Font(master=window, font=self.detail.cget("font"))
        self._detail_probe = None
        self._detail_glyphs = {}
        self._state_layout = None
        self._status_font = tkfont.Font(master=window, font=self.state.cget("font"))
        self._state_wrap = 0
        self._message_min = tkfont.Font(master=window, font=font("body_sm")).measure("等待下载任务")
        self._progress_wrap = 0

        self.progress = tk.Frame(current, bg=ui.PANEL)
        window._percent_text_var = tk.StringVar(value="")
        self.progress_label = _label(self.progress, variable=window._percent_text_var,
                                     size="body_sm", weight="bold", color=ui.MUTED,
                                     anchor="w", justify="left")
        self.progress_label.pack(fill="x")
        # Both the number and the bar use the same UI snapshot. The raw
        # engine variable can advance between these display ticks.
        self.progress_value = tk.DoubleVar(value=0.0)
        window._galaxy_progress_indeterminate = False
        window._galaxy_progress_bar = ttk.Progressbar(
            self.progress, variable=self.progress_value, maximum=100,
            style="Galaxy.Horizontal.TProgressbar",
        )
        window._galaxy_progress_bar.pack(fill="x", pady=(LAYOUT["micro"], LAYOUT["none"]))

        self.metrics = tk.Frame(current, bg=ui.PANEL)
        self.cells = []
        for title, key in self._METRICS:
            cell = tk.Frame(self.metrics, bg=ui.PANEL)
            _label(cell, title, size="caption", color=ui.SUBTLE, anchor="w", justify="left").pack(anchor="w", fill="x")
            value = tk.StringVar(value="")
            label = _label(cell, variable=value, size="body", weight="bold",
                           justify="left", anchor="w")
            label.pack(anchor="w", fill="x", pady=(LAYOUT["micro"], LAYOUT["none"]))
            self.cells.append((key, cell, value, label))
        self.visible = ()
        self._metric_layout = None
        self._metric_wrap = 0
        self._min_metric_width = max(
            tkfont.Font(master=window, font=font("caption")).measure(title)
            for title, _key in self._METRICS
        ) + 2 * LAYOUT["section"]
        self.state_line.bind("<Configure>", self._fit, add="+")
        self.current.bind("<Configure>", self._fit, add="+")
        self._fit()

    def _native_detail_size(self, text, wrap):
        # Never pack/grid this single measuring label. Native layout is
        # synchronous for requested geometry; do not enter the event loop.
        if self._detail_probe is None:
            options = {name: self.detail.cget(name) for name in
                       ("font", "padx", "pady", "borderwidth", "highlightthickness", "justify")}
            self._detail_probe = tk.Label(self.window, **options)
        self._detail_probe.configure(text=text, wraplength=wrap)
        return self._detail_probe.winfo_reqwidth(), self._detail_probe.winfo_reqheight()

    def _set_detail_projection(self, raw, width):
        line_height = self._detail_font.metrics("linespace")
        height_limit = 2 * line_height + 8
        budget = max(1, width - 6)
        probes_left = 24
        padding = 2 * sum(self.detail.winfo_pixels(self.detail.cget(name))
                          for name in ("padx", "borderwidth", "highlightthickness"))
        sentinel_width = self._detail_font.measure("M")

        def unreliable(cluster):
            nonlocal probes_left
            key = (line_height, cluster)
            if key in self._detail_glyphs:
                return self._detail_glyphs[key]
            if probes_left <= 0:
                return True
            probes_left -= 1
            # Tk/X11's faulty color-font fallback has returned wildly
            # inconsistent and even negative font.measure() results for
            # an identical ZWJ emoji. Compare actual Label geometry to
            # repeated nominal widths, also rejecting nonsensical sizes.
            suspect = _status_native_glyph_unreliable(cluster, self._detail_font, line_height, padding,
                                                       self._native_detail_size, sentinel_width)
            if len(self._detail_glyphs) >= 128:
                self._detail_glyphs.clear()
            self._detail_glyphs[key] = suspect
            return suspect

        def display(candidate, truncated):
            # Projected lines are already explicit. Disable implicit
            # wrapping only if native requested width AND height fit.
            wrap = 0 if truncated else budget
            native_width, native_height = self._native_detail_size(candidate, wrap)
            has_text = any(not char.isspace() and unicodedata.category(char)[0] not in "CM"
                           for char in candidate)
            if native_width > width or native_height > height_limit or (has_text and native_width <= padding):
                return False
            if any(_status_fallback_candidate(cluster) for cluster in _status_clusters(candidate)):
                # The same configured text can produce inconsistent native
                # requests on a broken fallback font; a fresh text layout
                # must agree before publishing it.
                self._native_detail_size("", 0)
                if self._native_detail_size(candidate, wrap) != (native_width, native_height):
                    return False
            if int(self.detail.cget("wraplength")) != wrap:
                self.detail.configure(wraplength=wrap)
            if self.detail_display.get() != candidate:
                self.detail_display.set(candidate)
            actual = (self.detail.winfo_reqwidth(), self.detail.winfo_reqheight())
            return (actual == (native_width, native_height)
                    and actual[0] <= width and actual[1] <= height_limit)

        try:
            candidate, truncated = _project_transfer_detail(raw, budget, self._detail_font.measure,
                                                            unreliable=unreliable)
            if display(candidate, truncated):
                self.detail_truncated = truncated
                return
            # Even a nominally good glyph can fail when laid out in a
            # full run. Bounded conservative fallback on the *display*
            # only; keep ordinary text and the exact raw status untouched.
            for reduced in (budget, max(1, budget * 3 // 4)):
                candidate, truncated = _project_transfer_detail(
                    raw, reduced, self._detail_font.measure,
                    unreliable=lambda _cluster: True, force=True)
                if display(candidate, truncated):
                    self.detail_truncated = True
                    return
            for cue in ("… 任务详情", "…"):
                if display(cue, True):
                    self.detail_truncated = True
                    return
            # During an exceptionally small, transient layout no glyph
            # may fit. Never leave a failed large candidate visible.
            if self.detail_display.get():
                self.detail_display.set("")
            self.detail_truncated = True
        finally:
            if self._detail_probe is not None:
                self._detail_probe.configure(text="")

    def _fit(self, _event=None):
        width = self.current.winfo_width()
        if width <= 1:
            width = max(160, self.current.winfo_reqwidth())
        # Actual DPI-scaled labels determine fit. Keep a long translated
        # status readable rather than squeezing it against the message.
        state_width = self._status_font.measure(self.window._galaxy_status_display_var.get()) + 2
        stacked = width < state_width + LAYOUT["content"] + self._message_min
        if stacked != self._state_layout:
            self._state_layout = stacked
            if stacked:
                self.state.grid(row=0, column=0, columnspan=2, sticky="w")
                self.detail.grid(row=1, column=0, columnspan=2, sticky="ew",
                                 padx=LAYOUT["none"], pady=(LAYOUT["micro"], LAYOUT["none"]))
            else:
                self.state.grid(row=0, column=0, columnspan=1, sticky="nw")
                self.detail.grid(row=0, column=1, columnspan=1, sticky="ew",
                                 padx=(LAYOUT["content"], LAYOUT["none"]), pady=LAYOUT["none"])
        if width != self._state_wrap:
            self._state_wrap = width
            self.state.configure(wraplength=max(1, width))
        detail_width = max(1, width if stacked else width - state_width - LAYOUT["content"])
        raw_detail = self.window._galaxy_detail_display_var.get()
        projection_key = (raw_detail, detail_width, self._detail_font.metrics("linespace"))
        if projection_key != self._detail_projection_key:
            self._set_detail_projection(raw_detail, detail_width)
            self._detail_projection_key = projection_key
        if width != self._progress_wrap:
            self._progress_wrap = width
            self.progress_label.configure(wraplength=max(1, width))

        if not self.visible:
            return
        columns = max(1, min(len(self.visible), (width + LAYOUT["section"]) // self._min_metric_width))
        layout = (self.visible, columns)
        if layout != self._metric_layout:
            self._metric_layout = layout
            for _, cell, _, _ in self.cells:
                cell.grid_forget()
            for column in range(len(self.cells)):
                self.metrics.grid_columnconfigure(column, weight=0, uniform="")
            for column in range(columns):
                self.metrics.grid_columnconfigure(column, weight=1, uniform="transfer")
            for index, cell_index in enumerate(self.visible):
                cell = self.cells[cell_index][1]
                row, column = divmod(index, columns)
                cell.grid(row=row, column=column, sticky="nsew",
                          padx=(LAYOUT["none"], LAYOUT["section"] if column < columns - 1 else LAYOUT["none"]),
                          pady=(LAYOUT["inline"] if row else LAYOUT["none"], LAYOUT["none"]))
        cell_width = max(1, (width - (columns - 1) * LAYOUT["section"]) // columns)
        if cell_width != self._metric_wrap:
            self._metric_wrap = cell_width
            for _, _, _, label in self.cells:
                label.configure(wraplength=cell_width)

    def sync_queue_status(self, status=None):
        if status is None:
            with self.window._state_lock:
                status = dict(self.window._bridge_snapshot)
        state = str(status.get("state") or "ready")
        active = bool(status.get("busy")) and state not in {"ready", "completed", "failed", "cancelled", "paused"}
        lock = getattr(self.window, "_queue_lock", None)
        if lock is None:
            pending = list(getattr(self.window, "pending_jobs", ()))
            paused = bool(getattr(self.window, "queue_paused", False))
        else:
            with lock:
                pending = list(getattr(self.window, "pending_jobs", ()))
                paused = bool(getattr(self.window, "queue_paused", False))
        waiting = len(pending)
        summary = f"等待 {waiting} 项" + (" · 暂停" if paused else "")
        count = f"当前 {int(active)} · 等待 {waiting}" + (" · 已暂停" if paused else "")
        for name, value in (("_queue_summary_var", summary), ("_queue_count_var", count)):
            variable = getattr(self.window, name, None)
            if variable is not None and variable.get() != value:
                variable.set(value)
        # Summary, list and clear action must describe the same captured
        # queue state. The 180 ms transfer/status tick used to publish a
        # new count while the 650 ms queue tick still showed old actions.
        clear = getattr(self.window, "_queue_clear_button", None)
        if clear is not None:
            clear.state(["!disabled"] if pending else ["disabled"])
        if getattr(self.window, "_queue_panel", None) is not None:
            ui._render_queue(self.window, pending)
        button = getattr(self.window, "_queue_pause_button", None)
        if button is not None:
            text = "继续队列" if paused else "完成后暂停" if active else "暂停队列"
            if str(button.cget("text")) != text:
                button.configure(text=text)
        try:
            from desktop_extras import _sync_history_button
            _sync_history_button(self.window, self.engine_module, waiting_count=waiting)
        except Exception:
            # This auxiliary count must never interrupt real transfer
            # progress/metrics or the already-synchronized queue controls.
            pass

    @staticmethod
    def _status_identity(status):
        return tuple(status.get(key) for key in ("state", "status", "detail"))

    def _remember_visible_status(self, status) -> None:
        from desktop_task_identity import task_ui_run

        # The UI receives a captured bridge snapshot every 180ms. Associate
        # the exact visible string only with matching current job/run and
        # status, never with a newly dispatched job that has not painted yet.
        signature = self._status_identity(status)
        with self.window._state_lock:
            job = getattr(self.window, "job", None)
            run = task_ui_run(self.window, job)
            matches = self._status_identity(self.window._bridge_snapshot) == signature
        self._detail_identity = ((job, run, signature, self.window._galaxy_detail_display_var.get())
                                 if matches and (job is None or run is not None) else None)

    def full_status_for_details(self, expected_job) -> str | None:
        from desktop_task_identity import task_ui_run

        captured = self._detail_identity
        if not self.detail_truncated or captured is None:
            return None
        job, run, signature, text = captured
        with self.window._state_lock:
            current_job = getattr(self.window, "job", None)
            matching = (current_job is job and current_job is expected_job
                        and task_ui_run(self.window, current_job) is run
                        and self._status_identity(self.window._bridge_snapshot) == signature)
        return text if matching and self.window._galaxy_detail_display_var.get() == text else None

    def update(self, status):
        state = str(status.get("state") or "ready")
        self.sync_queue_status(status)
        from desktop_extras import _sync_open_file_state
        _sync_open_file_state(self.window, force=False)
        components = getattr(self.window, "_galaxy_component_status", None)
        if components is not None:
            components.refresh()
        partial = status.get("outputOutcome") == "partial"
        color = {
            "ready": ui.MUTED, "starting": ui.CYAN, "resuming": ui.CYAN,
            "downloading": ui.CYAN, "processing": ui.CYAN,
            "completed": ui.SUCCESS, "pausing": COLOR["warning"], "paused": COLOR["warning"],
            "cancelling": COLOR["warning"], "cancelled": ui.MUTED,
            "failed": COLOR["warning"] if partial else ui.DANGER,
        }.get(state, ui.MUTED)
        if str(self.state.cget("fg")) != color:
            self.state.configure(fg=color)
        active = state in self._ACTIVE and bool(status.get("busy"))
        if active and not self.progress.winfo_manager():
            self.progress.pack(fill="x", pady=(LAYOUT["inline"], LAYOUT["none"]))
        elif not active and self.progress.winfo_manager():
            self.progress.pack_forget()

        visible = []
        if state == "downloading" and active:
            for index, (key, _cell, variable, _label_widget) in enumerate(self.cells):
                value = str(status.get(key) or "").strip()
                if value.casefold() in self._UNAVAILABLE:
                    continue
                if variable.get() != value:
                    variable.set(value)
                visible.append(index)
        self.visible = tuple(visible)
        if self.visible:
            if not self.metrics.winfo_manager():
                self.metrics.pack(fill="x", pady=(LAYOUT["content"], LAYOUT["none"]))
        else:
            if self.metrics.winfo_manager():
                self.metrics.pack_forget()
            self._metric_layout = None
        self._fit()
        self._remember_visible_status(status)
        determinate_file = (state == "downloading" and status.get("progressDeterminate")
                            and status.get("progressScope") == "file")
        reduced_motion = bool(getattr(self.window, "_galaxy_reduced_motion", False))
        bar = self.window._galaxy_progress_bar
        show_bar = active and (determinate_file or not reduced_motion)
        if show_bar and not bar.winfo_manager():
            bar.pack(fill="x", pady=(LAYOUT["micro"], LAYOUT["none"]))
        elif not show_bar and bar.winfo_manager():
            bar.pack_forget()
        if determinate_file and active:
            progress = max(0.0, min(99.0, float(status.get("progress") or 0.0)))
            if self.progress_value.get() != progress:
                self.progress_value.set(progress)
        # Only genuine preparation/download/processing can animate. A
        # paused, cancelled, failed or finished receipt never keeps spinning.
        return bool(active and not determinate_file and not reduced_motion)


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
    from desktop_icon_raster import nav_png
    ratio = max(1.0, float(window.tk.call("tk", "scaling")) / (96.0 / 72.0))
    side = max(16, min(64, round(16 * ratio)))
    gap = max(6, min(24, round(6 * ratio)))
    return tk.PhotoImage(master=window, data=nav_png(key, side, gap, ui.MUTED), format="png")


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
        storage = button is getattr(window, "_storage_button", None)
        warning = storage and bool(getattr(window, "_storage_warning", False))
        button.configure(image=icon, compound="left", anchor="w", padx=7,
                         font=font("body_sm"),
                         bg=ui.BG, fg=ui.WARNING if warning else ui.MUTED, activebackground=ui.PANEL_3,
                         activeforeground=ui.WARNING if warning else ui.TEXT, highlightbackground=ui.BG)
        _compact_shell_action(button)
        if storage:
            # Reserve a stable measured amount column (up to five GB
            # digits plus tenths). Extremely large amounts wrap within the
            # same rail instead of widening the whole workbench.
            metrics = tkfont.Font(master=window, font=button.cget("font"))
            cap = max(metrics.measure("磁盘不足"), metrics.measure("99999.9 GB"))
            natural_text = max((metrics.measure(line) for line in str(button.cget("text")).splitlines()), default=0)
            overhead = max(0, button.winfo_reqwidth() - natural_text)
            button.configure(justify="left", wraplength=cap)
            # _arrange_buttons uses one pixel of grid padding on each side.
            window._galaxy_storage_nav_min_width = cap + overhead + 2
    window._galaxy_nav_icons = icons


def _arrange_buttons(parent, *, columns=2, leading=None, compact=False):
    """Reflow existing controls without replacing their commands or focus."""
    widgets = [widget for widget in parent.winfo_children() if widget.winfo_manager() == "pack"]
    for widget in widgets:
        widget.pack_forget()
    if leading in widgets:
        widgets.remove(leading)
    else:
        leading = None
    pad = 1 if compact else 3
    for widget in widgets:
        if compact and isinstance(widget, ui.ActionButton):
            _compact_shell_action(widget)
    layout = None

    def fit(width=None):
        nonlocal layout
        width = parent.winfo_width() if width is None else width
        maximum = max((w.winfo_reqwidth() + pad*2 for w in widgets), default=1)
        count = columns if width <= 1 else max(1, min(columns, width // maximum))
        if count == layout:
            return
        layout = count
        for col in range(columns):
            parent.grid_columnconfigure(col, weight=1 if col < count else 0,
                                        uniform="action" if col < count else "", minsize=0)
        row = 0
        if leading is not None:
            leading.grid(row=0, column=0, columnspan=count, sticky="ew", pady=(0, 5 if compact else 8))
            row = 1
        for index, widget in enumerate(widgets):
            widget.grid(row=row + index // count, column=index % count, sticky="ew", padx=pad, pady=pad)

    parent.bind("<Configure>", lambda event: fit(event.width), add="+")
    if columns > 1:
        for widget in widgets:
            widget.bind("<Configure>", lambda _event: fit(), add="+")
    fit()


def _fit_original_entry_actions(window) -> None:
    """Stack the original-image entry buttons only if their existing labels
    cannot share a row. No module action or source selection is touched."""
    actions = getattr(window, "_original_images_actions", None)
    if actions is None:
        return
    head = actions.master
    buttons = [w for w in actions.pack_slaves() if isinstance(w, ui.ActionButton)]
    if not buttons:
        return
    original = {w: w.pack_info() for w in buttons}
    layout = None

    def fit(_event=None):
        nonlocal layout
        width = head.winfo_width()
        if width <= 1:
            return
        wide = width >= sum(w.winfo_reqwidth() + LAYOUT["inline"] for w in buttons)
        if wide == layout:
            return
        layout = wide
        for button in buttons:
            if wide:
                kwargs = {k: v for k, v in original[button].items() if k != "in"}
                button.pack_configure(**kwargs)
            else:
                button.pack_configure(side="top", fill="none", anchor="w",
                                      padx=0, pady=(0, LAYOUT["micro"]))

    head.bind("<Configure>", fit, add="+")
    head.after_idle(fit)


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
        highlightbackground=ui.BORDER_SOFT,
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
    url_row.pack(fill="x", pady=(LAYOUT["inline"], 0))
    window._quick_url_row = url_row
    url_row.grid_columnconfigure(1, weight=1)
    link_label = _label(url_row, "链接", size="body_sm", color=ui.MUTED, bg=ui.PANEL_2)
    link_label.grid(row=0, column=0, sticky="w", padx=(0, 8))
    window._quick_url_var = tk.StringVar()
    # Decorative card boundaries remain quiet. The dark palette's normal
    # border is only 1.37:1 against the elevated input fill; reuse its
    # already approved scroll-thumb tone solely for interactive inputs.
    control_edge = COLOR["scroll_thumb"] if THEME_MODE == "dark" else ui.BORDER
    entry = tk.Entry(
        url_row,
        textvariable=window._quick_url_var,
        font=font("body"),
        bg=ui.PANEL_3,
        fg=ui.TEXT,
        insertbackground=ui.TEXT,
        selectbackground=COLOR["button_primary"],
        selectforeground=COLOR["button_primary_text"],
        relief="flat",
        bd=0,
        highlightthickness=2,
        highlightbackground=control_edge,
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
    url_layout = None
    entry_width = int(entry.cget("width"))
    field_font = tkfont.Font(master=window, font=entry.cget("font"))
    min_input = max(88, field_font.measure("https://") + 12)

    def fit_url(event=None):
        nonlocal url_layout
        width = event.width if event is not None else url_row.winfo_width()
        if width <= 1:
            return
        parse = window._quick_parse_button
        actions_needed = paste_button.winfo_reqwidth() + parse.winfo_reqwidth() + 8
        wide_needed = link_label.winfo_reqwidth() + min_input + actions_needed + 16
        mode = "wide" if width >= wide_needed else ("paired" if width >= max(actions_needed, link_label.winfo_reqwidth()+min_input+8) else "stack")
        if mode == url_layout:
            return
        url_layout = mode
        for column in range(4):
            url_row.grid_columnconfigure(column, weight=0, minsize=0)
        entry.configure(width=entry_width if mode == "wide" else 1)
        if mode == "wide":
            url_row.grid_columnconfigure(1, weight=1)
            link_label.grid(row=0, column=0, columnspan=1, sticky="w", padx=(0, 8), pady=0)
            entry.grid(row=0, column=1, columnspan=1, sticky="ew", padx=0, pady=0, ipady=9)
            paste_button.grid(row=0, column=2, columnspan=1, sticky="", padx=(8, 0), pady=0)
            parse.grid(row=0, column=3, columnspan=1, sticky="", padx=(8, 0), pady=0)
        elif mode == "paired":
            url_row.grid_columnconfigure(1, weight=1)
            link_label.grid(row=0, column=0, columnspan=1, sticky="w", padx=(0, 8), pady=0)
            entry.grid(row=0, column=1, columnspan=2, sticky="ew", padx=0, pady=0, ipady=9)
            paste_button.grid(row=1, column=0, columnspan=1, sticky="w", padx=0, pady=(6, 0))
            parse.grid(row=1, column=1, columnspan=2, sticky="e", padx=(8, 0), pady=(6, 0))
        else:
            url_row.grid_columnconfigure(0, weight=1)
            link_label.grid(row=0, column=0, columnspan=1, sticky="w", padx=0, pady=0)
            entry.grid(row=1, column=0, columnspan=1, sticky="ew", padx=0, pady=0, ipady=9)
            paste_button.grid(row=2, column=0, columnspan=1, sticky="w", padx=0, pady=(6, 0))
            parse.grid(row=3, column=0, columnspan=1, sticky="ew", padx=0, pady=(6, 0))

    url_row.bind("<Configure>", fit_url, add="+")
    url_row.after_idle(fit_url)

    # Pending parses retain the primary target in place and expose a
    # separate cancellation action beside their truthful status. Reserving
    # its natural slot avoids shifting the workbench as it appears/disappears.
    window._quick_state_var = tk.StringVar(value="等待链接 · 不会在后台读取剪贴板或自动联网")
    status_row = tk.Frame(panel, bg=ui.PANEL_2)
    status_row.pack(fill="x", pady=(LAYOUT["inline"], 0))
    window._quick_status_row = status_row
    status_row.grid_columnconfigure(0, weight=1)
    status_label = _label(status_row, variable=window._quick_state_var, size="body", color=ui.CYAN,
                          bg=ui.PANEL_2, wraplength=620, justify="left", anchor="w")
    status_label.grid(row=0, column=0, sticky="ew")
    window._galaxy_quick_status_label = status_label
    cancel_parse = ui.ActionButton(status_row, text="取消解析", kind="ghost",
                                   command=lambda: quick._cancel_quick_parse(window), compact=True)
    _compact_shell_action(cancel_parse)
    cancel_parse.grid(row=0, column=1, sticky="e", padx=(8, 0))
    # Reserve the same physical slot for a result-navigation affordance.
    # The workbench presentation wires its command and visibility; it never
    # replaces the real download button.
    result_jump = ui.ActionButton(status_row, text="查看格式", kind="secondary",
                                  command=lambda: None, compact=True)
    _compact_shell_action(result_jump)
    result_jump.grid(row=0, column=1, sticky="e", padx=(8, 0))
    result_jump.grid_remove()
    window._quick_result_jump = result_jump
    reserved = max(cancel_parse.winfo_reqwidth(), result_jump.winfo_reqwidth()) + 8
    status_row.grid_columnconfigure(1, minsize=reserved)
    # At high DPI an ordinary idle/paste explanation occupies two lines
    # while the pending status occupies one. Keep both in the same natural
    # two-line slot; longer genuine errors still grow and wrap normally.
    status_font = tkfont.Font(master=window, font=status_label.cget("font"))
    label_edge = 2 * (int(status_label.cget("pady")) + int(status_label.cget("bd")) + int(status_label.cget("highlightthickness")))
    status_row.grid_rowconfigure(0, minsize=max(cancel_parse.winfo_reqheight(),
                                                 2 * int(status_font.metrics("linespace")) + label_edge))
    window._quick_parse_cancel_button = cancel_parse
    cancel_parse.grid_remove()

    # The work begins with a real input, not a stack of introductory copy.
    # Keep the complete explanation just after the action/phase row.
    description = _label(panel, "粘贴网页链接，本机解析真实图片、视频和音频资源",
                         size="body", color=ui.MUTED, bg=ui.PANEL_2,
                         anchor="w", justify="left", wraplength=620)
    description.pack(fill="x", pady=(LAYOUT["inline"], 0))
    window._quick_description_label = description

    def wrap_quick(event):
        width = max(100, event.width - 2 * int(panel.cget("padx")) - 4)
        if int(description.cget("wraplength")) != width:
            description.configure(wraplength=width)
    def wrap_status(event):
        width = max(60, event.width - reserved - 2)
        if int(status_label.cget("wraplength")) != width:
            status_label.configure(wraplength=width)
    panel.bind("<Configure>", wrap_quick, add="+")
    status_row.bind("<Configure>", wrap_status, add="+")

    combo_style = "Workbench.Galaxy.TCombobox"
    input_style = ttk.Style(window)
    input_style.configure(combo_style, padding=(10, 10), bordercolor=control_edge,
                          lightcolor=control_edge, darkcolor=control_edge)
    input_style.map(combo_style, bordercolor=[("focus", ui.FOCUS)])
    # Create the preview before the secondary controls so native Tab
    # traversal follows the displayed order when a result is presented.
    # It stays unpacked until a result is available.
    preview_panel = tk.Frame(panel, bg=ui.PANEL_3, padx=15, pady=13, highlightthickness=1, highlightbackground=ui.BORDER)
    window._quick_preview_panel = preview_panel

    controls = tk.Frame(panel, bg=ui.PANEL_2)
    controls.pack(fill="x", pady=(8, 0))
    settings = tk.Frame(controls, bg=ui.PANEL_2)
    settings.pack(fill="x")
    login_label = _label(settings, "登录环境", size="body_sm", color=ui.MUTED, bg=ui.PANEL_2)
    window._quick_browser_var = tk.StringVar(value=quick._BROWSER_BY_KEY["none"])
    login_combo = ttk.Combobox(
        settings, textvariable=window._quick_browser_var, values=tuple(quick._BROWSER_LABELS),
        state="readonly", width=18, style=combo_style,
    )
    profile_label = _label(settings, "下载方案", size="body_sm", color=ui.MUTED, bg=ui.PANEL_2)
    window._quick_profile_var = tk.StringVar(value=quick._AUTO_PROFILE_LABEL)
    window._quick_profile_ids = {quick._AUTO_PROFILE_LABEL: ""}
    window._quick_profile_combo = ttk.Combobox(
        settings, textvariable=window._quick_profile_var, values=(quick._AUTO_PROFILE_LABEL,),
        state="readonly", width=19, style=combo_style,
    )
    refresh = ui.ActionButton(settings, text="刷新",
                              command=lambda: quick._refresh_quick_profiles(window, engine_module),
                              kind="ghost", compact=True)
    _compact_shell_action(refresh)
    settings_layout = None
    combo_font = tkfont.Font(master=window, font=input_style.lookup(combo_style, "font") or font("body_sm"))
    login_extra = max(36, login_combo.winfo_reqwidth() - 18*combo_font.measure("0"))
    profile_extra = max(36, window._quick_profile_combo.winfo_reqwidth() - 19*combo_font.measure("0"))
    login_min = max(combo_font.measure(label) for label in quick._BROWSER_LABELS) + login_extra
    profile_min = combo_font.measure(quick._AUTO_PROFILE_LABEL) + profile_extra

    def reflow_settings(event=None):
        nonlocal settings_layout
        width = event.width if event is not None else settings.winfo_width()
        required = sum(w.winfo_reqwidth() for w in (login_label, login_combo, profile_label, window._quick_profile_combo, refresh)) + 42
        row_min = max(login_label.winfo_reqwidth()+login_min+8,
                      profile_label.winfo_reqwidth()+profile_min+refresh.winfo_reqwidth()+16)
        mode = "wide" if width >= required else ("rows" if width >= row_min else "stack")
        if mode == settings_layout:
            return
        settings_layout = mode
        for col in range(5):
            settings.grid_columnconfigure(col, weight=0, minsize=0)
        settings.grid_columnconfigure(1, weight=1)
        login_label.grid(row=0, column=0, sticky="w", pady=2)
        if mode == "wide":
            settings.grid_columnconfigure(3, weight=1)
            login_combo.grid(row=0, column=1, columnspan=1, sticky="ew", padx=(8, 12), pady=2)
            profile_label.grid(row=0, column=2, sticky="w", pady=2)
            window._quick_profile_combo.grid(row=0, column=3, columnspan=1, sticky="ew", padx=(8, 6), pady=2)
            refresh.grid(row=0, column=4, sticky="e", pady=2)
        elif mode == "rows":
            login_combo.grid(row=0, column=1, columnspan=2, sticky="ew", padx=(8, 0), pady=2)
            profile_label.grid(row=1, column=0, sticky="w", pady=2)
            window._quick_profile_combo.grid(row=1, column=1, columnspan=1, sticky="ew", padx=(8, 8), pady=2)
            refresh.grid(row=1, column=2, sticky="e", pady=2)
        else:
            settings.grid_columnconfigure(0, weight=1)
            settings.grid_columnconfigure(1, weight=0)
            login_label.grid(row=0, column=0, sticky="w", pady=2)
            login_combo.grid(row=1, column=0, columnspan=2, sticky="ew", padx=0, pady=2)
            profile_label.grid(row=2, column=0, sticky="w", pady=2)
            refresh.grid(row=2, column=1, sticky="e", pady=2)
            window._quick_profile_combo.grid(row=3, column=0, columnspan=2, sticky="ew", padx=0, pady=2)

    settings.bind("<Configure>", reflow_settings, add="+")
    reflow_settings()
    window._galaxy_quick_settings = settings
    window._galaxy_login_combo = login_combo


    window._quick_title_var = tk.StringVar()
    window._quick_meta_var = tk.StringVar()
    title_region = tk.Frame(preview_panel, bg=ui.PANEL_3)
    title_region.pack(fill="x")
    window._quick_title_display_var = tk.StringVar()
    title = _label(title_region, variable=window._quick_title_display_var, size="title_sm", weight="bold",
                   bg=ui.PANEL_3, wraplength=620, justify="left", anchor="w")
    title.pack(fill="x")
    window._quick_title_label = title
    title_font = tkfont.Font(master=window, font=title.cget("font"))
    expanded_title = False
    title_width = 620

    def title_lines(value, width):
        # Use actual native font measurements, including CJK glyphs. Keep
        # breaks at word boundaries where possible; a long unbroken title
        # can still wrap by character, as the native Label does.
        lines = []
        line = ""
        for word in value.split(" "):
            token = word if not line else " " + word
            if title_font.measure(line + token) <= width:
                line += token
                continue
            if line:
                lines.append(line)
                if len(lines) >= 4:
                    return lines
                line = ""
            if title_font.measure(word) <= width:
                line = word
                continue
            for ch in word:
                if line and title_font.measure(line + ch) > width:
                    lines.append(line)
                    if len(lines) >= 4:
                        return lines
                    line = ""
                line += ch
        if line or not lines:
            lines.append(line)
        return lines

    def update_title():
        try:
            if not title.winfo_exists():
                return
            full = window._quick_title_var.get()
            raw = getattr(getattr(window, "_quick_preview", None), "title", full)
            capped = isinstance(raw, str) and len(raw) > len(full) and raw.startswith(full)
            width = max(100, title_width-8)
            lines = title_lines(full, width)
            long = capped or len(lines) > 3
            if long and not expanded_title:
                # Two measured lines leave room for format controls in the
                # constrained native viewport. The original title variable
                # is never altered, and explicit disclosure shows it whole.
                first = lines[0]
                second = lines[1]
                while second and title_font.measure(second + "…") > width:
                    second = second[:-1]
                display = first + "\n" + second.rstrip() + "…"
            else:
                display = full + ("\n…（标题过长，此处仅展示前 2000 字符）" if capped else "")
            if window._quick_title_display_var.get() != display:
                window._quick_title_display_var.set(display)
            if long:
                if capped:
                    title_toggle.configure(text="收起标题（前2000字）" if expanded_title else "展开标题（前2000字）")
                else:
                    title_toggle.configure(text="收起完整标题" if expanded_title else "展开完整标题")
                if not title_toggle.winfo_manager():
                    title_toggle.pack(before=title, anchor="e", pady=(0, 2))
            elif title_toggle.winfo_manager():
                if window.focus_get() is title_toggle:
                    candidate = getattr(window, "_quick_video_combo", entry)
                    if str(candidate.cget("state")) == "disabled":
                        candidate = entry
                    candidate.focus_set()
                title_toggle.pack_forget()
        except tk.TclError:
            return

    def toggle_title():
        nonlocal expanded_title
        expanded_title = not expanded_title
        update_title()

    title_toggle = ui.ActionButton(title_region, text="展开完整标题", command=toggle_title,
                                   kind="ghost", compact=True)
    _compact_shell_action(title_toggle)
    window._quick_title_toggle = title_toggle

    def changed_title(*_args):
        nonlocal expanded_title
        expanded_title = False
        update_title()
    window._quick_title_var.trace_add("write", changed_title)
    meta = _label(preview_panel, variable=window._quick_meta_var, size="body_sm", color=ui.MUTED,
                  bg=ui.PANEL_3, wraplength=620, justify="left", anchor="w")
    meta.pack(fill="x", pady=(4, 10))

    format_row = tk.Frame(preview_panel, bg=ui.PANEL_3)
    format_row.pack(fill="x")
    video_label = _label(format_row, "视频", size="body_sm", color=ui.MUTED, bg=ui.PANEL_3)
    window._quick_video_var = tk.StringVar()
    window._quick_video_combo = ttk.Combobox(format_row, textvariable=window._quick_video_var,
                                              width=16, state="disabled", style=combo_style)
    audio_label = _label(format_row, "音频", size="body_sm", color=ui.MUTED, bg=ui.PANEL_3)
    window._quick_audio_var = tk.StringVar()
    window._quick_audio_combo = ttk.Combobox(format_row, textvariable=window._quick_audio_var,
                                              width=16, state="disabled", style=combo_style)
    format_layout = None
    def fit_formats(event=None):
        nonlocal format_layout
        width = event.width if event is not None else format_row.winfo_width()
        required = sum(w.winfo_reqwidth() for w in (video_label, audio_label, window._quick_video_combo, window._quick_audio_combo)) + 32
        wide = width >= required
        if wide == format_layout:
            return
        format_layout = wide
        for col in range(4):
            format_row.grid_columnconfigure(col, weight=0)
        format_row.grid_columnconfigure(1, weight=1)
        video_label.grid(row=0, column=0, sticky="w", pady=2)
        if wide:
            format_row.grid_columnconfigure(3, weight=1)
            window._quick_video_combo.grid(row=0, column=1, sticky="ew", padx=(8, 16), pady=2)
            audio_label.grid(row=0, column=2, sticky="w", pady=2)
            window._quick_audio_combo.grid(row=0, column=3, sticky="ew", padx=(8, 0), pady=2)
        else:
            window._quick_video_combo.grid(row=0, column=1, sticky="ew", padx=(8, 0), pady=2)
            audio_label.grid(row=1, column=0, sticky="w", pady=2)
            window._quick_audio_combo.grid(row=1, column=1, sticky="ew", padx=(8, 0), pady=2)
    format_row.bind("<Configure>", fit_formats, add="+")
    fit_formats()

    footer = tk.Frame(preview_panel, bg=ui.PANEL_3)
    footer.pack(fill="x", pady=(12, 0))
    footer_note = _label(footer, quick._QUICK_PROFILE_PRECEDENCE + " 商品图尝试原尺寸 CDN 并自动回退。",
                         size="body_sm", color=ui.SUBTLE, bg=ui.PANEL_3,
                         wraplength=620, anchor="w", justify="left")
    footer_note.pack(fill="x", pady=(0, 6))
    def wrap_preview(event):
        nonlocal title_width
        width = max(100, event.width - 2 * int(preview_panel.cget("padx")) - 4)
        for label in (title, meta, footer_note):
            if int(label.cget("wraplength")) != width:
                label.configure(wraplength=width)
        if width != title_width:
            title_width = width
            update_title()
    preview_panel.bind("<Configure>", wrap_preview, add="+")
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
    window._quick_format_binding = None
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
        window.geometry(f"{min(screen_w, 1400, max(920, screen_w - 72))}x{min(screen_h, 900, max(560, screen_h - 120))}")
        window.minsize(min(920, screen_w), min(560, screen_h))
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
        ratio = max(1.0, float(window.tk.call("tk", "scaling")) / (96.0 / 72.0))
        mark_size = max(38, min(64, round(38 * ratio)))
        mark = tk.Canvas(identity, width=mark_size, height=mark_size, bg=ui.BG, bd=0, highlightthickness=0)
        mark.pack(side="left", padx=(0, 12))
        _brand_mark(mark, mark_size)
        window._galaxy_brand_canvas = mark
        copy = tk.Frame(identity, bg=ui.BG)
        copy.pack(side="left", anchor="w", fill="x", expand=True)
        from desktop_advanced_layout import wrap_label
        window._galaxy_brand_title = _label(copy, "Galaxy Local Engine", size="title_sm", weight="bold", bg=ui.BG)
        window._galaxy_brand_title.pack(anchor="w")
        wrap_label(copy, window._galaxy_brand_title)
        brand_meta = _label(
            copy,
            f"本机媒体工作台  ·  Engine {engine_module.VERSION}  ·  UI {NATIVE_UI_REVISION}",
            size="caption",
            color=ui.MUTED,
            bg=ui.BG,
        )
        brand_meta.pack(anchor="w", pady=(2, 0))
        wrap_label(copy, brand_meta)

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
        window._galaxy_transfer_presentation = _TransferPresentation(window, current, engine_module)

        _hairline(main).pack(fill="x", pady=(LAYOUT["content"], LAYOUT["inline"]))
        advanced = tk.Frame(main, bg=ui.PANEL)
        advanced.pack(fill="x")
        window._advanced_open = False
        toggle_row = tk.Frame(advanced, bg=ui.PANEL)
        toggle_row.pack(fill="x")
        from desktop_advanced_layout import CLOSED_TITLE, title_width
        window._advanced_toggle_var = tk.StringVar(value=CLOSED_TITLE)
        toggle_font = font("body", bold=True)
        toggle = ui.ActionButton(
            toggle_row,
            text=CLOSED_TITLE,
            command=lambda: ui._toggle_advanced(window),
            kind="ghost",
            width=title_width(window, toggle_font),
        )
        # The shared native button owns keyboard/click feedback. Keep this
        # disclosure visually aligned with its parent rather than a tile.
        toggle._base = ui.PANEL
        toggle._hover = ui.PANEL_2
        toggle._outline = ui.PANEL
        toggle.configure(textvariable=window._advanced_toggle_var, font=toggle_font,
                         bg=ui.PANEL, fg=ui.TEXT, activebackground=ui.PANEL_2,
                         activeforeground=ui.TEXT, highlightbackground=ui.PANEL, padx=6,
                         anchor="w")
        toggle.pack(side="left")
        window._advanced_toggle_button = toggle
        window._advanced_summary_var = tk.StringVar(value="片段 · 章节 · 字幕/音轨 · SponsorBlock · aria2c")
        advanced_summary = _label(advanced, variable=window._advanced_summary_var, size="body_sm",
                                  color=ui.SUBTLE, wraplength=620, justify="left", anchor="w")
        advanced_summary.pack(fill="x", pady=(0, 4))
        def wrap_advanced_summary(event):
            width = max(100, event.width - 4)
            if int(advanced_summary.cget("wraplength")) != width:
                advanced_summary.configure(wraplength=width)
        advanced.bind("<Configure>", wrap_advanced_summary, add="+")
        window._advanced_panel = tk.Frame(advanced, bg=ui.PANEL_2, padx=16, pady=16, highlightthickness=1, highlightbackground=ui.BORDER_SOFT)
        ui._build_advanced_panel(window, engine_module)

        actions = tk.Frame(main, bg=ui.PANEL)
        # Keep the original main parent: quick-download hooks locate it
        # via cancel_button.master.master. In visual order these controls
        # immediately follow the current task, before secondary settings.
        actions.pack(fill="x", after=current, pady=(LAYOUT["inline"], LAYOUT["none"]))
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
        window._galaxy_component_status = _ComponentStatusPresentation(component_rows, engine_module)
        window._latest_var = tk.StringVar(value=f"Engine {engine_module.VERSION} · UI {NATIVE_UI_REVISION}")
        runtime_meta = _label(runtime_box, variable=window._latest_var, size="caption", color=ui.SUBTLE)
        runtime_meta.pack(anchor="w", pady=(0, 8))
        wrap_label(runtime_box, runtime_meta)
        window._update_button = ui.ActionButton(runtime_box, text="检查稳定版更新", command=lambda: ui._check_update(window, engine_module), kind="ghost", compact=True)
        window._update_button.pack(fill="x")

        # Three columns stay intact on genuinely wide displays. A compact
        # window uses one full-height work surface at a time; an empty queue
        # must not permanently consume the lower third of the primary pane.
        # No widget/command is cloned or rebuilt when switching.
        window._compact_workbench_main = main_outer
        window._compact_workbench_queue = rail_outer
        window._compact_workbench_view = "workspace"
        compact_bar = tk.Frame(body, bg=ui.PANEL, padx=10, pady=3)
        compact_bar.grid_columnconfigure(0, weight=1)
        count_label = _label(compact_bar, variable=window._queue_count_var,
                             size="body_sm", color=ui.MUTED, bg=ui.PANEL,
                             justify="left", anchor="w", wraplength=330)
        count_label.grid(row=0, column=0, sticky="ew")
        window._compact_workbench_count_label = count_label
        switch_labels = {"workspace": "队列与组件  ›", "queue": "‹  返回工作区"}
        current_layout = None

        def show_view(view):
            if view not in switch_labels:
                return
            window._compact_workbench_view = view
            reflow()

        # Explicit preview handoffs can request the workspace. Background
        # queue updates never call this function or take over the user's view.
        window._show_compact_workbench_view = show_view

        def switch_view():
            if current_layout is None or not current_layout[0]:
                return
            show_view("queue" if window._compact_workbench_view == "workspace" else "workspace")

        switch = ui.ActionButton(compact_bar, text=switch_labels["workspace"],
                                 command=switch_view, kind="secondary", compact=True)
        _compact_shell_action(switch)
        switch.grid(row=0, column=1, sticky="e", padx=(8, 0))
        # Reserve both measured action labels; the counter's wrapping and
        # action location do not jump when the selected view changes.
        switch_width = switch.winfo_reqwidth()
        switch.configure(text=switch_labels["queue"])
        switch_width = max(switch_width, switch.winfo_reqwidth())
        switch.configure(text=switch_labels["workspace"])
        compact_bar.grid_columnconfigure(1, minsize=switch_width+8)
        window._compact_workbench_switch = switch

        def fit_count(event):
            width = max(1, event.width-2)
            if int(count_label.cget("wraplength")) != width:
                count_label.configure(wraplength=width)
        count_label.bind("<Configure>", fit_count, add="+")

        def within_surface(path, surface):
            return path == str(surface) or path.startswith(str(surface) + ".")

        def remember_wide_pane(event):
            # A modeless dialog, the navigation rail or the OS can own
            # focus by the time a Configure event narrows the workbench.
            # Remember only the *actual* last focused work surface. Do not
            # move focus or switch views on a FocusIn notification.
            if current_layout is None or current_layout[0]:
                return
            path = str(event.widget)
            if path != str(window.tk.call("focus")):
                return
            if within_surface(path, rail_outer):
                window._compact_workbench_view = "queue"
            elif within_surface(path, main_outer):
                window._compact_workbench_view = "workspace"

        focus_binding = window.bind("<FocusIn>", remember_wide_pane, add="+")
        def release_pane_binding(event):
            if event.widget is body and focus_binding:
                window.unbind("<FocusIn>", focus_binding)
        body.bind("<Destroy>", release_pane_binding, add="+")

        def refresh_queue_view():
            # Same snapshot drives the summary, actions and stable rows;
            # revealing the rail never starts another repeating timer.
            window._galaxy_transfer_presentation.sync_queue_status()

        def reflow(event=None):
            nonlocal current_layout
            width = body.winfo_width()
            if width <= 1:
                return
            ratio = max(1.0, float(window.tk.call("tk", "scaling")) / (96.0 / 72.0))
            compact = width < round(1140 * ratio)
            dense = compact and width < round(480 * ratio)
            outer_gap = LAYOUT["inline"] if dense else LAYOUT["content"]
            nav_gap = LAYOUT["micro"] if dense else 8
            pane_gap = LAYOUT["inline"] - 2 if dense else 10
            rail_width = 0 if compact else round(280 * ratio)
            focus_path = str(window.tk.call("focus"))
            if compact and current_layout is not None and not current_layout[0]:
                # Preserve the pane actually in use when narrowing a wide
                # window; never send keyboard focus into an unmapped pane.
                if within_surface(focus_path, rail_outer):
                    window._compact_workbench_view = "queue"
                elif within_surface(focus_path, main_outer):
                    window._compact_workbench_view = "workspace"
            view = window._compact_workbench_view
            layout_key = (compact, rail_width, view if compact else None, dense)
            if layout_key == current_layout:
                return
            current_layout = layout_key
            # Reclaim nested horizontal gutters on genuinely small,
            # high-DPI work areas; preserve the exact font and targets.
            body.configure(padx=outer_gap)
            header_actions.configure(padx=LAYOUT["micro"] if dense else 6)
            main.configure(padx=LAYOUT["inline"] if dense else 14)
            rail.configure(padx=LAYOUT["inline"] if dense else 12)
            nav_outer.grid_configure(padx=(0, nav_gap))
            # The old desktop 430px floor applied even in the compact
            # single-surface mode, pushing the footer/scrollbar beyond the
            # actual display beside a high-DPI navigation rail.
            body.grid_columnconfigure(1, minsize=0 if compact else 430)
            body.grid_columnconfigure(2, minsize=rail_width)
            body.grid_rowconfigure(0, weight=1, minsize=0)
            body.grid_rowconfigure(1, weight=0, minsize=0)
            nav_outer.grid_configure(rowspan=2 if compact else 1)
            if compact:
                compact_bar.grid(row=1, column=1, sticky="ew", padx=(0, pane_gap), pady=(8, 0))
                switch.configure(text=switch_labels[view])
                visible, hidden = (main_outer, rail_outer) if view == "workspace" else (rail_outer, main_outer)
                if view == "queue":
                    refresh_queue_view()
                visible.grid(row=0, column=1, sticky="nsew", padx=(0, pane_gap), pady=0)
                if within_surface(focus_path, hidden):
                    switch.focus_set()
                hidden.grid_remove()
            else:
                if not rail_outer.winfo_ismapped():
                    refresh_queue_view()
                main_outer.grid(row=0, column=1, sticky="nsew", padx=(0, 10), pady=0)
                rail_outer.grid(row=0, column=2, sticky="nsew", padx=0, pady=0)
                if focus_path == str(switch):
                    # The compact-only switch is about to disappear.
                    # Preserve focus in the selected pane without stealing
                    # unrelated/dialog/application focus on resize.
                    target = (getattr(window, "_quick_url_entry", None) if view == "workspace"
                              else getattr(window, "_queue_pause_button", None))
                    if target is not None:
                        target.focus_set()
                compact_bar.grid_remove()

        body.bind("<Configure>", reflow, add="+")
        window.after_idle(reflow)

        run_after_build_ui_hooks(window)
        from desktop_advanced_layout import reflow_hook_cards
        reflow_hook_cards(window._advanced_panel)
        _fit_original_entry_actions(window)
        _flatten_navigation(window, header_actions)
        _arrange_buttons(header_actions, columns=1, leading=nav_title, compact=True)
        if getattr(window, "_galaxy_storage_nav_min_width", 0):
            header_actions.grid_columnconfigure(0, minsize=window._galaxy_storage_nav_min_width)
        # At large DPI the fixed 166px rail used to squeeze the native
        # labels beneath their measured text width. Derive its minimum
        # from real button requests, frame padding and the scrollbar.
        nav_bar = next(child for child in nav_outer.winfo_children() if isinstance(child, ttk.Scrollbar))
        nav_minimum = 166

        def fit_navigation(_event=None):
            nonlocal nav_minimum
            ratio = max(1.0, float(window.tk.call("tk", "scaling")) / (96.0 / 72.0))
            gap = LAYOUT["micro"] if body.winfo_width() < round(480 * ratio) else 8
            required = max(166, header_actions.winfo_reqwidth() + nav_bar.winfo_reqwidth() + gap)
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
        # Queue suspension is a secondary operation, not the primary
        # download action. Keep the same real button/command and its 44px target.
        pause = getattr(window, "_queue_pause_button", None)
        if pause is not None and pause.winfo_manager() == "pack":
            pause.pack_configure(fill="none", anchor="w")
        window._galaxy_current_actions = _CurrentTaskActions(window, actions)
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
