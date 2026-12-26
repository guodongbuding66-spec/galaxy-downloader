from __future__ import annotations

import shutil
import tempfile
import threading
from pathlib import Path
from typing import Any, Iterable

import media_cleanup_workbench as legacy
from media_cleanup import (
    CleanupRegion,
    MediaCleanupCancelled,
    MediaCleanupError,
    MediaCleanupResult,
    MediaProbe,
    _tool_path,
    _validate_input,
    cleanup_visible_overlay,
    probe_media,
)
from media_cleanup_comparison import render_cleanup_comparison
from media_cleanup_inpainting import inpaint_visible_overlay_image
from media_cleanup_suggestions import suggest_visible_overlay_for_media
from media_cleanup_tracking import (
    cleanup_tracked_visible_overlay,
    track_visible_overlay_for_video,
)

MODE_IMAGE_INPAINT = "image-inpaint"
MODE_VIDEO_STATIC = "video-static"
MODE_VIDEO_TRACKED = "video-tracked"
WORKBENCH_MODES = frozenset({MODE_IMAGE_INPAINT, MODE_VIDEO_STATIC, MODE_VIDEO_TRACKED})


def workbench_mode_values(media_kind: str) -> tuple[tuple[str, str], ...]:
    if media_kind == "image":
        return (("智能修复（Inpainting）", MODE_IMAGE_INPAINT),)
    if media_kind == "video":
        return (
            ("固定水印区域", MODE_VIDEO_STATIC),
            ("移动水印跟踪", MODE_VIDEO_TRACKED),
        )
    raise MediaCleanupError("Unsupported media kind for cleanup workbench")


def normalize_workbench_mode(media_kind: str, requested: object = "") -> str:
    allowed = {value for _label, value in workbench_mode_values(media_kind)}
    clean = str(requested or "").strip().lower()
    if clean in allowed:
        return clean
    return MODE_IMAGE_INPAINT if media_kind == "image" else MODE_VIDEO_STATIC


def validate_workbench_regions(
    media_kind: str,
    mode: str,
    regions: Iterable[CleanupRegion],
) -> tuple[CleanupRegion, ...]:
    normalized = tuple(item.validate() for item in regions)
    if not normalized:
        raise MediaCleanupError("At least one visible-overlay region is required")
    if len(normalized) > 16:
        raise MediaCleanupError("At most 16 cleanup regions are supported")
    selected_mode = normalize_workbench_mode(media_kind, mode)
    if selected_mode == MODE_VIDEO_TRACKED and len(normalized) != 1:
        raise MediaCleanupError("Moving watermark tracking requires exactly one confirmed region")
    return normalized


def execute_workbench_cleanup(
    ffmpeg_directory: Path,
    source: Path,
    probe: MediaProbe,
    regions: Iterable[CleanupRegion],
    *,
    mode: str,
    anchor_seconds: float = 0.0,
    cancel_event: threading.Event | None = None,
    progress_callback=None,
) -> MediaCleanupResult:
    normalized = validate_workbench_regions(probe.media_kind, mode, regions)
    selected_mode = normalize_workbench_mode(probe.media_kind, mode)
    if selected_mode == MODE_IMAGE_INPAINT:
        return inpaint_visible_overlay_image(
            source,
            normalized,
            cancel_event=cancel_event,
            progress_callback=progress_callback,
        )
    if selected_mode == MODE_VIDEO_TRACKED:
        ffmpeg_path = _tool_path(ffmpeg_directory, "ffmpeg")
        if progress_callback:
            progress_callback(2.0, "Tracking moving visible overlay")
        track = track_visible_overlay_for_video(
            ffmpeg_path,
            source,
            probe,
            normalized[0],
            anchor_seconds=max(0.0, float(anchor_seconds)),
        )
        if cancel_event is not None and cancel_event.is_set():
            raise MediaCleanupCancelled("Temporal visible-overlay cleanup was cancelled")
        if progress_callback:
            progress_callback(10.0, "Moving overlay track ready")

        def scaled(percent: float, message: str) -> None:
            if progress_callback:
                progress_callback(10.0 + max(0.0, min(100.0, percent)) * 0.9, message)

        return cleanup_tracked_visible_overlay(
            ffmpeg_directory,
            source,
            track,
            cancel_event=cancel_event,
            progress_callback=scaled,
        )
    return cleanup_visible_overlay(
        ffmpeg_directory,
        source,
        normalized,
        cancel_event=cancel_event,
        progress_callback=progress_callback,
    )


def _show_workbench_v2(window: Any, engine_module: Any) -> None:
    import tkinter as tk
    from tkinter import filedialog, messagebox, ttk

    import desktop_extras as extras
    import desktop_ui as ui
    from desktop_design_tokens import LAYOUT, font

    existing = getattr(window, "_media_cleanup_workbench", None)
    if existing is not None:
        try:
            if existing.winfo_exists():
                existing.deiconify()
                existing.lift()
                return
        except tk.TclError:
            pass

    dialog = tk.Toplevel(window)
    window._media_cleanup_workbench = dialog
    dialog.title("可见水印清理 2.0 · Galaxy Local Engine")
    dialog.geometry(f"{min(1080, dialog.winfo_screenwidth() - 30)}x{min(840, dialog.winfo_screenheight() - 80)}")
    dialog.minsize(min(900, dialog.winfo_screenwidth() - 30), min(700, dialog.winfo_screenheight() - 80))
    dialog.configure(bg=ui.BG)
    dialog.transient(window)

    state: dict[str, Any] = {
        "source": None,
        "probe": None,
        "plan": None,
        "preview_dir": None,
        "photo": None,
        "drag_start": None,
        "drag_item": None,
        "regions": [],
        "suggestions": [],
        "suggestion_running": False,
        "result": None,
        "comparison": None,
    }

    shell = tk.Frame(dialog, bg=ui.BG, padx=LAYOUT["section"], pady=LAYOUT["content"])
    shell.pack(fill="both", expand=True)
    header = tk.Frame(shell, bg=ui.BG)
    header.pack(fill="x")
    heading = tk.Frame(header, bg=ui.BG)
    heading.pack(fill="x")
    heading.grid_columnconfigure(1, weight=1)
    ui._label(heading, "可见水印清理 2.0", size="title_sm", weight="bold", bg=ui.BG).grid(row=0, column=0, sticky="w")
    source_var = tk.StringVar(value="尚未选择文件")
    # A long local filename may be selected/copied and navigated without
    # wrapping the entire workbench or exposing its absolute path.
    source_view = ui._entry(heading, source_var, 1)
    source_view.configure(state="readonly", readonlybackground=ui.PANEL,
                          selectbackground=ui.COLOR["selection_fill"], selectforeground=ui.COLOR["selection_text"])
    source_view.grid(row=0, column=1, sticky="ew", padx=(LAYOUT["content"], 0), ipady=LAYOUT["micro"])
    introduction = ui._label(
        header,
        "本机处理：图片像素重建、视频固定区域或移动跟踪；候选框须确认才处理。",
        size="caption", color=ui.MUTED, bg=ui.BG, anchor="w", justify="left",
    )
    introduction.pack(fill="x", pady=(LAYOUT["micro"], 0))
    safeguard = ui._label(
        header,
        "仅处理自有或获准内容的可见像素；不会识别、规避或移除 SynthID / C2PA 等不可见来源或真实性标记。",
        size="caption", color=ui.SUBTLE, bg=ui.BG, anchor="w", justify="left",
    )
    safeguard.pack(fill="x", pady=(LAYOUT["micro"], LAYOUT["inline"]))

    def wrap_header(event):
        width = max(1, event.width - LAYOUT["micro"])
        for label in (introduction, safeguard):
            if int(label.cget("wraplength")) != width:
                label.configure(wraplength=width)
    header.bind("<Configure>", wrap_header, add="+")

    controls_row = tk.Frame(shell, bg=ui.BG)
    controls_row.pack(fill="x", pady=(LAYOUT["inline"], 0))
    controls_row.grid_columnconfigure(1, weight=3)
    controls_row.grid_columnconfigure(3, weight=1)
    ui._label(controls_row, "模式", size="body_sm", color=ui.MUTED, bg=ui.BG).grid(row=0, column=0)
    mode_var = tk.StringVar(value="")
    mode_box = ttk.Combobox(controls_row, textvariable=mode_var, state="disabled", width=1, style="Galaxy.TCombobox")
    mode_box.grid(row=0, column=1, sticky="ew", padx=(LAYOUT["inline"], LAYOUT["content"]))
    ui._label(controls_row, "建议位置", size="body_sm", color=ui.MUTED, bg=ui.BG).grid(row=0, column=2)
    profile_var = tk.StringVar(value="自动")
    profile_box = ttk.Combobox(
        controls_row, textvariable=profile_var, values=("自动", "豆包", "Gemini"),
        state="readonly", width=1, style="Galaxy.TCombobox",
    )
    profile_box.grid(row=0, column=3, sticky="ew", padx=(LAYOUT["inline"], 0))
    suggestion_var = tk.StringVar(value="尚未生成建议")

    # Allocate fixed actions and bounded feedback before the flexible media
    # viewport. In the legacy pack order a large preview consumed all height.
    footer = tk.Frame(shell, bg=ui.BG)
    footer.pack(side="bottom", fill="x", pady=(LAYOUT["inline"], 0))
    status_row = tk.Frame(shell, bg=ui.BG)
    status_row.pack(side="bottom", fill="x", pady=(LAYOUT["inline"], 0))
    status_row.grid_columnconfigure(0, weight=1)
    region_var = tk.StringVar(value="已选 0 个区域")
    status_var = tk.StringVar(value="就绪")
    progress_var = tk.DoubleVar(value=0.0)
    feedback = tk.Text(status_row, height=2, width=1, wrap="char", font=font("body_sm"),
                       bg=ui.BG, fg=ui.MUTED, relief="flat", bd=0, highlightthickness=1,
                       highlightbackground=ui.BG, highlightcolor=ui.FOCUS,
                       selectbackground=ui.COLOR["selection_fill"], selectforeground=ui.COLOR["selection_text"],
                       padx=LAYOUT["micro"], pady=LAYOUT["micro"], takefocus=True, state="disabled")
    feedback_scroll = ttk.Scrollbar(status_row, orient="vertical", command=feedback.yview, style="Galaxy.Vertical.TScrollbar")
    status_row.grid_columnconfigure(1, minsize=feedback_scroll.winfo_reqwidth())
    feedback.grid(row=0, column=0, sticky="ew")
    feedback_scroll.grid(row=0, column=1, sticky="ns")

    def update_bar(bar, first, last):
        bar.set(first, last)
        required = float(first) > 0 or float(last) < 1
        if required and bar.winfo_manager() != "grid":
            bar.grid()
        elif not required and bar.winfo_manager() == "grid":
            bar.grid_remove()
    feedback.configure(yscrollcommand=lambda first, last: update_bar(feedback_scroll, first, last))

    def render_feedback(*_args):
        feedback.configure(state="normal")
        feedback.delete("1.0", "end")
        count, separator, coordinates = region_var.get().partition(" · ")
        # Action feedback, confirmed count and suggestion state appear
        # before long coordinate records; the full records remain scrollable.
        feedback.insert("end", status_var.get() + " · " + count + " · " + suggestion_var.get())
        if separator:
            feedback.insert("end", "\n" + coordinates)
        feedback.configure(state="disabled")
        feedback.yview_moveto(0)
    for variable in (status_var, region_var, suggestion_var):
        variable.trace_add("write", render_feedback)
    render_feedback()

    def next_control(event):
        event.widget.tk_focusNext().focus_set()
        return "break"
    def previous_control(event):
        event.widget.tk_focusPrev().focus_set()
        return "break"
    feedback.bind("<Tab>", next_control)
    feedback.bind("<Shift-Tab>", previous_control)
    feedback.bind("<ISO_Left_Tab>", previous_control)
    progress_bar = ttk.Progressbar(status_row, variable=progress_var, maximum=100,
                                   style="Galaxy.Horizontal.TProgressbar")
    progress_bar.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(LAYOUT["micro"], 0))
    progress_bar.grid_remove()

    def fit_feedback(event):
        if event.widget is dialog:
            lines = 1 if event.height < 780 else 2
            if int(feedback.cget("height")) != lines:
                feedback.configure(height=lines)
    dialog.bind("<Configure>", fit_feedback, add="+")

    preview_card = tk.Frame(shell, bg=ui.PANEL, padx=LAYOUT["inline"], pady=LAYOUT["inline"],
                            highlightthickness=1, highlightbackground=ui.BORDER_SOFT)
    preview_card.pack(fill="both", expand=True, pady=(LAYOUT["inline"], 0))
    preview_card.grid_rowconfigure(0, weight=1)
    preview_card.grid_columnconfigure(0, weight=1)
    canvas = tk.Canvas(preview_card, width=1, height=1, bg=ui.COLOR["media_preview"], bd=0,
                       highlightthickness=1, highlightbackground=ui.COLOR["media_preview"],
                       highlightcolor=ui.FOCUS, cursor="crosshair", takefocus=True)
    style = ttk.Style(dialog)
    horizontal_style = "Galaxy.Cleanup.Horizontal.TScrollbar"
    style.configure(horizontal_style, troughcolor=ui.PANEL, background=ui.COLOR["scroll_thumb"],
                    bordercolor=ui.PANEL, lightcolor=ui.COLOR["scroll_thumb"], darkcolor=ui.COLOR["scroll_thumb"],
                    arrowcolor=ui.MUTED)
    style.map(horizontal_style, background=[("pressed", ui.COLOR["scroll_thumb_hover"]),
                                           ("active", ui.COLOR["scroll_thumb_hover"])])
    xbar = ttk.Scrollbar(preview_card, orient="horizontal", command=canvas.xview, style=horizontal_style)
    ybar = ttk.Scrollbar(preview_card, orient="vertical", command=canvas.yview, style="Galaxy.Vertical.TScrollbar")
    preview_card.grid_columnconfigure(1, minsize=ybar.winfo_reqwidth())
    preview_card.grid_rowconfigure(1, minsize=xbar.winfo_reqheight())
    canvas.configure(xscrollcommand=lambda first, last: update_bar(xbar, first, last),
                     yscrollcommand=lambda first, last: update_bar(ybar, first, last))
    canvas.grid(row=0, column=0, sticky="nsew")
    ybar.grid(row=0, column=1, sticky="ns")
    xbar.grid(row=1, column=0, sticky="ew")
    placeholder = canvas.create_text(0, 0, text="选择图片或视频后，在这里框选可见水印区域",
                                     fill=ui.COLOR["media_preview_text"], font=font("body"),
                                     anchor="center", justify="center")
    def fit_media_view():
        plan = state.get("plan")
        if plan is None:
            return
        border = 2 * int(canvas.cget("highlightthickness"))
        width = max(1, canvas.winfo_width() - border)
        height = max(1, canvas.winfo_height() - border)
        left = min(0, (plan.preview_width - width) // 2)
        top = min(0, (plan.preview_height - height) // 2)
        # Center smaller images in the letterbox while keeping their world
        # coordinates exactly (0,0)..(preview_width,preview_height).
        canvas.configure(scrollregion=(left, top, max(plan.preview_width, left + width),
                                       max(plan.preview_height, top + height)))
        if width >= plan.preview_width:
            canvas.xview_moveto(0)
        if height >= plan.preview_height:
            canvas.yview_moveto(0)

    def fit_preview(event):
        if state.get("plan") is None:
            canvas.coords(placeholder, canvas.canvasx(event.width / 2), canvas.canvasy(event.height / 2))
            canvas.itemconfigure(placeholder, width=max(1, event.width - 2 * LAYOUT["section"]))
        else:
            fit_media_view()
    canvas.bind("<Configure>", fit_preview, add="+")
    canvas.configure(scrollregion=(0, 0, 1, 1))

    # The plan stays in image coordinates even when the actual viewport is
    # smaller. Scrollbars/keyboard/wheel expose every pixel without
    # rescaling or changing the user's confirmed source regions.
    def scroll_preview(event, horizontal=False):
        amount = -1 if getattr(event, "num", None) == 4 or getattr(event, "delta", 0) > 0 else 1
        (canvas.xview_scroll if horizontal else canvas.yview_scroll)(amount, "units")
        return "break"
    canvas.bind("<MouseWheel>", scroll_preview)
    canvas.bind("<Button-4>", scroll_preview)
    canvas.bind("<Button-5>", scroll_preview)
    canvas.bind("<Shift-MouseWheel>", lambda event: scroll_preview(event, True))
    canvas.bind("<Shift-Button-4>", lambda event: scroll_preview(event, True))
    canvas.bind("<Shift-Button-5>", lambda event: scroll_preview(event, True))
    for key, command, amount, unit in (
        ("Left", canvas.xview_scroll, -1, "units"), ("Right", canvas.xview_scroll, 1, "units"),
        ("Up", canvas.yview_scroll, -1, "units"), ("Down", canvas.yview_scroll, 1, "units"),
        ("Prior", canvas.yview_scroll, -1, "pages"), ("Next", canvas.yview_scroll, 1, "pages"),
    ):
        canvas.bind(f"<{key}>", lambda _event, call=command, delta=amount, step=unit: (call(delta, step), "break")[1])

    def busy() -> bool:
        return bool(legacy.media_cleanup_active(window) or state.get("suggestion_running"))

    def sync_buttons() -> None:
        running = legacy.media_cleanup_active(window)
        suggesting = bool(state.get("suggestion_running"))
        is_busy = running or suggesting
        has_source = isinstance(state.get("source"), Path)
        has_regions = bool(state.get("regions"))
        has_suggestions = bool(state.get("suggestions"))
        choose_button.state(["disabled"] if is_busy else ["!disabled"])
        suggestion_button.state(["!disabled"] if has_source and not is_busy else ["disabled"])
        accept_button.state(["!disabled"] if has_suggestions and not is_busy else ["disabled"])
        ignore_button.state(["!disabled"] if has_suggestions and not is_busy else ["disabled"])
        undo_button.state(["!disabled"] if has_regions and not is_busy else ["disabled"])
        clear_button.state(["!disabled"] if has_regions and not is_busy else ["disabled"])
        run_button.state(["!disabled"] if has_regions and not is_busy else ["disabled"])
        cancel_button.state(["!disabled"] if running else ["disabled"])
        output_button.state(["!disabled"] if state.get("result") is not None and not is_busy else ["disabled"])
        compare_button.state(["!disabled"] if state.get("result") is not None and not is_busy else ["disabled"])
        mode_box.configure(state="readonly" if has_source and not is_busy else "disabled")
        profile_box.configure(state="readonly" if not is_busy else "disabled")
        if running or state.get("result") is not None:
            if progress_bar.winfo_manager() != "grid":
                progress_bar.grid()
        elif progress_bar.winfo_manager() == "grid":
            progress_bar.grid_remove()
        try:
            focused = dialog.focus_get()
        except (KeyError, tk.TclError):
            focused = None
        for button in action_widgets:
            enabled = str(button.cget("state")) != "disabled"
            button.configure(takefocus=enabled, highlightcolor=ui.FOCUS if enabled else ui.COLOR["button_disabled"])
            if not enabled:
                button.configure(highlightbackground=ui.COLOR["button_disabled"])
                if focused is button:
                    canvas.focus_set()

    def set_running(value: bool) -> None:
        window._galaxy_media_cleanup_running = bool(value)
        sync_buttons()

    def clear_preview_temp() -> None:
        preview_dir = state.get("preview_dir")
        state["preview_dir"] = None
        if preview_dir:
            shutil.rmtree(str(preview_dir), ignore_errors=True)

    def clear_suggestions(message: str = "尚未生成建议") -> None:
        for item, _suggestion in state.get("suggestions", []):
            try:
                canvas.delete(item)
            except tk.TclError:
                pass
        state["suggestions"] = []
        suggestion_var.set(message)
        sync_buttons()

    def update_regions_label() -> None:
        regions = [record[1] for record in state["regions"]]
        if not regions:
            region_var.set("已选 0 个区域")
        else:
            summary = "；".join(
                f"#{index + 1} {region.x},{region.y} {region.width}×{region.height}"
                for index, region in enumerate(regions[:4])
            )
            if len(regions) > 4:
                summary += f"；另 {len(regions) - 4} 个"
            region_var.set(f"已选 {len(regions)} 个区域 · {summary}")
        sync_buttons()

    def reset_regions() -> None:
        for item, _region in state["regions"]:
            try:
                canvas.delete(item)
            except tk.TclError:
                pass
        state["regions"] = []
        drag_item = state.get("drag_item")
        if drag_item is not None:
            try:
                canvas.delete(drag_item)
            except tk.TclError:
                pass
        state["drag_item"] = None
        state["drag_start"] = None
        update_regions_label()

    def selected_mode() -> str:
        probe = state.get("probe")
        if not isinstance(probe, MediaProbe):
            return MODE_VIDEO_STATIC
        mapping = dict(workbench_mode_values(probe.media_kind))
        return mapping.get(mode_var.get(), normalize_workbench_mode(probe.media_kind))

    def configure_modes(media_kind: str) -> None:
        values = workbench_mode_values(media_kind)
        labels = tuple(label for label, _value in values)
        mode_box.configure(values=labels)
        mode_var.set(labels[0])

    def render_source(source: Path) -> None:
        ffmpeg_directory = engine_module.ffmpeg_dir()
        if ffmpeg_directory is None:
            raise MediaCleanupError("FFmpeg / FFprobe is not available in this Local Engine package")
        resolved, media_kind = _validate_input(source)
        ffmpeg_path = _tool_path(ffmpeg_directory, "ffmpeg")
        ffprobe_path = _tool_path(ffmpeg_directory, "ffprobe")
        probe = probe_media(ffprobe_path, resolved, media_kind)
        plan = legacy.build_preview_plan(probe)
        clear_preview_temp()
        preview_dir = Path(tempfile.mkdtemp(prefix="galaxy-cleanup-v2-preview-"))
        preview_path = preview_dir / "preview.png"
        legacy.generate_preview_png(ffmpeg_path, resolved, preview_path, plan)
        photo = tk.PhotoImage(file=str(preview_path))
        state.update(
            source=resolved,
            probe=probe,
            plan=plan,
            preview_dir=preview_dir,
            photo=photo,
            result=None,
            comparison=None,
        )
        reset_regions()
        clear_suggestions()
        configure_modes(media_kind)
        canvas.delete("all")
        fit_media_view()
        canvas.create_image(0, 0, image=photo, anchor="nw")
        canvas.image = photo
        canvas.xview_moveto(0)
        canvas.yview_moveto(0)
        source_var.set(
            f"{resolved.name} · {probe.width}×{probe.height} · {'视频' if media_kind == 'video' else '图片'}"
        )
        status_var.set(
            "图片将使用 Inpainting 重建像素" if media_kind == "image"
            else "可选择固定区域或移动水印跟踪；移动跟踪仅支持 1 个确认区域"
        )
        progress_var.set(0.0)
        sync_buttons()

    def choose_source() -> None:
        path = filedialog.askopenfilename(
            parent=dialog,
            title="选择需要清理可见水印的图片或视频",
            filetypes=(
                ("图片和视频", "*.jpg *.jpeg *.png *.webp *.mp4 *.mov *.mkv *.webm *.m4v"),
                ("所有文件", "*.*"),
            ),
        )
        if not path:
            return
        try:
            render_source(Path(path).expanduser().resolve())
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror(engine_module.APP_NAME, f"无法生成清理预览：\n{exc}", parent=dialog)

    def reveal_suggestion(region: CleanupRegion, plan) -> None:
        # A candidate may be below/right of the current preview viewport.
        # Bring the first actual candidate into view without changing scale,
        # its source coordinates, or whether it has been confirmed.
        x1, y1, x2, y2 = legacy.region_to_canvas_rect(region, plan)
        for get_view, set_view, start, end, extent in (
            (canvas.xview, canvas.xview_moveto, x1, x2, plan.preview_width),
            (canvas.yview, canvas.yview_moveto, y1, y2, plan.preview_height),
        ):
            first, last = get_view()
            visible_start, visible_end = first * extent, last * extent
            span = visible_end - visible_start
            if span > 0 and (start < visible_start or end > visible_end):
                target = (start + end - span) / 2 if end - start <= span else start
                set_view(max(0.0, min(extent - span, target)) / extent)

    def request_suggestions() -> None:
        source = state.get("source")
        probe = state.get("probe")
        plan = state.get("plan")
        if busy() or not isinstance(source, Path) or not isinstance(probe, MediaProbe) or plan is None:
            return
        ffmpeg_directory = engine_module.ffmpeg_dir()
        if ffmpeg_directory is None:
            messagebox.showerror(engine_module.APP_NAME, "FFmpeg 不可用。", parent=dialog)
            return
        try:
            ffmpeg_path = _tool_path(ffmpeg_directory, "ffmpeg")
        except MediaCleanupError as exc:
            messagebox.showerror(engine_module.APP_NAME, str(exc), parent=dialog)
            return
        profile = {"自动": "auto", "豆包": "doubao", "Gemini": "gemini"}.get(profile_var.get(), "auto")
        clear_suggestions("正在分析可见像素候选区…")
        state["suggestion_running"] = True
        status_var.set("正在分析可见水印候选区域…")
        sync_buttons()

        def worker() -> None:
            try:
                suggestions = suggest_visible_overlay_for_media(
                    ffmpeg_path,
                    source,
                    probe,
                    provider_hint=profile,
                )
            except Exception as exc:  # noqa: BLE001
                def failed(error=exc) -> None:
                    state["suggestion_running"] = False
                    suggestion_var.set("自动建议失败")
                    status_var.set("自动建议失败，可继续手动画框")
                    sync_buttons()
                    messagebox.showerror(engine_module.APP_NAME, f"无法生成自动建议：\n{error}", parent=dialog)
                dialog.after(0, failed)
                return

            def completed() -> None:
                state["suggestion_running"] = False
                if state.get("source") != source or state.get("plan") != plan:
                    sync_buttons()
                    return
                if not suggestions:
                    suggestion_var.set("未发现可靠候选区；请手动画框或选择位置先验")
                    status_var.set("没有自动采用任何区域")
                    sync_buttons()
                    return
                limit = 1 if selected_mode() == MODE_VIDEO_TRACKED else 16
                for suggestion in suggestions[:limit]:
                    x1, y1, x2, y2 = legacy.region_to_canvas_rect(suggestion.region, plan)
                    item = canvas.create_rectangle(
                        x1, y1, x2, y2,
                        outline=ui.ACCENT,
                        width=2,
                        dash=(6, 4),
                    )
                    state["suggestions"].append((item, suggestion))
                primary = suggestions[0]
                reveal_suggestion(primary.region, plan)
                source_label = {
                    "edge-analysis": "单帧边缘分析",
                    "temporal-edge-analysis": "多帧稳定区域",
                    "profile": "位置先验（低置信度）",
                }.get(primary.source, primary.source)
                suggestion_var.set(
                    f"候选 {len(state['suggestions'])} 个 · 置信度 {round(primary.confidence * 100)}% · {source_label}"
                )
                status_var.set("虚线框仅为建议；采用后才会参与清理")
                sync_buttons()
            dialog.after(0, completed)

        threading.Thread(target=worker, name="GalaxyMediaCleanupV2Suggest", daemon=True).start()

    def accept_suggestions() -> None:
        if busy() or not state["suggestions"]:
            return
        limit = 1 if selected_mode() == MODE_VIDEO_TRACKED else 16
        available = max(0, limit - len(state["regions"]))
        accepted = state["suggestions"][:available]
        remaining = state["suggestions"][available:]
        for item, suggestion in accepted:
            canvas.itemconfigure(item, dash=(), outline=ui.CYAN, width=2)
            state["regions"].append((item, suggestion.region))
        for item, _suggestion in remaining:
            canvas.delete(item)
        state["suggestions"] = []
        suggestion_var.set(f"已采用 {len(accepted)} 个建议区域")
        status_var.set("实线框会参与清理")
        update_regions_label()

    def ignore_suggestions() -> None:
        if busy():
            return
        clear_suggestions("已忽略自动建议，可重新分析或手动画框")
        status_var.set("自动建议已忽略")

    def on_mode_changed(_event=None) -> None:
        clear_suggestions("处理方式已切换，可重新生成自动建议")
        if selected_mode() == MODE_VIDEO_TRACKED and len(state["regions"]) > 1:
            while len(state["regions"]) > 1:
                item, _region = state["regions"].pop()
                canvas.delete(item)
            update_regions_label()
        mode = selected_mode()
        status_var.set({
            MODE_IMAGE_INPAINT: "图片将使用 Inpainting 重建像素",
            MODE_VIDEO_STATIC: "固定区域清理最多支持 16 个确认区域",
            MODE_VIDEO_TRACKED: "移动跟踪仅支持 1 个确认区域",
        }[mode])
        sync_buttons()

    mode_box.bind("<<ComboboxSelected>>", on_mode_changed)

    def clamp_canvas(event) -> tuple[float, float]:
        plan = state.get("plan")
        if plan is None:
            return 0.0, 0.0
        return (
            min(max(float(canvas.canvasx(event.x)), 0.0), float(plan.preview_width)),
            min(max(float(canvas.canvasy(event.y)), 0.0), float(plan.preview_height)),
        )

    def on_press(event) -> None:
        plan = state.get("plan")
        if busy() or plan is None:
            return
        # Do not turn a click in the letterboxed area into a source pixel.
        if not (0 <= canvas.canvasx(event.x) < plan.preview_width and
                0 <= canvas.canvasy(event.y) < plan.preview_height):
            return
        limit = 1 if selected_mode() == MODE_VIDEO_TRACKED else 16
        if len(state["regions"]) >= limit:
            status_var.set("移动跟踪仅允许 1 个区域" if limit == 1 else "最多支持 16 个区域")
            return
        state["drag_start"] = clamp_canvas(event)
        x, y = state["drag_start"]
        state["drag_item"] = canvas.create_rectangle(
            x, y, x, y,
            outline=ui.ACCENT,
            width=2,
            dash=(5, 3),
        )

    def on_drag(event) -> None:
        if state.get("drag_start") is None or state.get("drag_item") is None:
            return
        x1, y1 = state["drag_start"]
        x2, y2 = clamp_canvas(event)
        canvas.coords(state["drag_item"], x1, y1, x2, y2)

    def on_release(event) -> None:
        plan = state.get("plan")
        start = state.get("drag_start")
        item = state.get("drag_item")
        state["drag_start"] = None
        state["drag_item"] = None
        if plan is None or start is None or item is None:
            return
        x1, y1 = start
        x2, y2 = clamp_canvas(event)
        if abs(x2 - x1) < 3 or abs(y2 - y1) < 3:
            canvas.delete(item)
            return
        try:
            region = legacy.canvas_rect_to_region(x1, y1, x2, y2, plan)
        except MediaCleanupError:
            canvas.delete(item)
            return
        canvas.itemconfigure(item, dash=(), outline=ui.CYAN, width=2)
        state["regions"].append((item, region))
        status_var.set("已确认手动区域；开始清理前可继续调整")
        update_regions_label()

    canvas.bind("<Button-1>", on_press)
    canvas.bind("<B1-Motion>", on_drag)
    canvas.bind("<ButtonRelease-1>", on_release)

    def undo_region() -> None:
        if busy() or not state["regions"]:
            return
        item, _region = state["regions"].pop()
        canvas.delete(item)
        status_var.set("已撤销最后一个确认区域")
        if not state["regions"] and not state["suggestions"]:
            suggestion_var.set("未保留已确认建议，可重新分析")
        update_regions_label()

    def clear_confirmed_regions() -> None:
        if busy():
            return
        reset_regions()
        status_var.set("已清空确认区域")
        if not state["suggestions"]:
            suggestion_var.set("可重新生成建议或手动画框")

    def open_output() -> None:
        result = state.get("result")
        if result is None:
            return
        try:
            extras._open_path(result.output_path.parent)
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror(engine_module.APP_NAME, f"无法打开输出目录：\n{exc}", parent=dialog)

    def show_comparison() -> None:
        result = state.get("result")
        source = state.get("source")
        plan = state.get("plan")
        ffmpeg_directory = engine_module.ffmpeg_dir()
        if result is None or not isinstance(source, Path) or plan is None or ffmpeg_directory is None:
            return
        compare_button.state(["disabled"])
        status_var.set("正在生成处理前 / 后对比…")

        def worker() -> None:
            try:
                artifact = render_cleanup_comparison(
                    ffmpeg_directory,
                    source,
                    result.output_path,
                    seek_seconds=plan.seek_seconds,
                )
            except Exception as exc:  # noqa: BLE001
                def failed(error=exc) -> None:
                    status_var.set("生成前后对比失败")
                    sync_buttons()
                    messagebox.showerror(engine_module.APP_NAME, f"无法生成前后对比：\n{error}", parent=dialog)
                dialog.after(0, failed)
                return

            def completed() -> None:
                state["comparison"] = artifact
                status_var.set(f"前后对比：{artifact.comparison_path.name}")
                compare = tk.Toplevel(dialog)
                compare.title("处理前 / 后对比 · Galaxy Local Engine")
                compare.configure(bg=ui.BG)
                photo = tk.PhotoImage(file=str(artifact.comparison_path))
                frame = tk.Frame(compare, bg=ui.BG, padx=10, pady=10)
                frame.pack(fill="both", expand=True)
                ui._label(frame, "左：处理前 · 右：处理后 · 可滚动查看完整对比",
                          size="body_sm", color=ui.MUTED, bg=ui.BG, anchor="w").grid(
                              row=0, column=0, columnspan=2, sticky="ew", pady=(0, LAYOUT["inline"]))
                comparison_canvas = tk.Canvas(
                    frame,
                    width=min(photo.width(), 1280),
                    height=min(photo.height(), 700),
                    bg=ui.COLOR["media_preview"],
                    highlightthickness=0,
                    scrollregion=(0, 0, photo.width(), photo.height()),
                )
                xbar = ttk.Scrollbar(frame, orient="horizontal", command=comparison_canvas.xview, style=horizontal_style)
                ybar = ttk.Scrollbar(frame, orient="vertical", command=comparison_canvas.yview, style="Galaxy.Vertical.TScrollbar")
                comparison_canvas.configure(xscrollcommand=xbar.set, yscrollcommand=ybar.set)
                comparison_canvas.grid(row=1, column=0, sticky="nsew")
                ybar.grid(row=1, column=1, sticky="ns")
                xbar.grid(row=2, column=0, sticky="ew")
                frame.grid_rowconfigure(1, weight=1)
                frame.grid_columnconfigure(0, weight=1)
                comparison_canvas.create_image(0, 0, image=photo, anchor="nw")
                comparison_canvas.image = photo
                compare.geometry(f"{min(photo.width() + 40, 1320, compare.winfo_screenwidth() - 30)}x{min(photo.height() + 110, 780, compare.winfo_screenheight() - 80)}")
                sync_buttons()
            dialog.after(0, completed)

        threading.Thread(target=worker, name="GalaxyMediaCleanupCompare", daemon=True).start()

    def cancel_cleanup() -> None:
        if legacy.cancel_active_media_cleanup(window):
            status_var.set("正在取消清理任务…")
            sync_buttons()

    def run_cleanup() -> None:
        source = state.get("source")
        probe = state.get("probe")
        plan = state.get("plan")
        regions = tuple(record[1] for record in state["regions"])
        ffmpeg_directory = engine_module.ffmpeg_dir()
        if busy() or not isinstance(source, Path) or not isinstance(probe, MediaProbe) or plan is None or not regions:
            return
        if ffmpeg_directory is None:
            messagebox.showerror(engine_module.APP_NAME, "FFmpeg / FFprobe 不可用。", parent=dialog)
            return
        mode = selected_mode()
        try:
            validate_workbench_regions(probe.media_kind, mode, regions)
        except MediaCleanupError as exc:
            messagebox.showerror(engine_module.APP_NAME, str(exc), parent=dialog)
            return

        event = threading.Event()
        window._galaxy_media_cleanup_cancel_event = event
        state["result"] = None
        state["comparison"] = None
        progress_var.set(0.0)
        status_var.set("正在准备可见水印清理…")
        set_running(True)

        def report(percent: float, message: str) -> None:
            def apply() -> None:
                progress_var.set(max(0.0, min(100.0, float(percent))))
                status_var.set(str(message))
            try:
                dialog.after(0, apply)
            except Exception:
                pass

        def worker() -> None:
            try:
                result = execute_workbench_cleanup(
                    ffmpeg_directory,
                    source,
                    probe,
                    regions,
                    mode=mode,
                    anchor_seconds=plan.seek_seconds,
                    cancel_event=event,
                    progress_callback=report,
                )
            except MediaCleanupCancelled as error:
                def cancelled(stage=getattr(error, "retained_stage_name", "")) -> None:
                    window._galaxy_media_cleanup_cancel_event = None
                    set_running(False)
                    progress_var.set(0.0)
                    status_var.set("清理任务已取消，原文件未修改" + (f"；保留任务暂存 {stage}" if stage else ""))
                dialog.after(0, cancelled)
                return
            except Exception as exc:  # noqa: BLE001
                def failed(error=exc) -> None:
                    window._galaxy_media_cleanup_cancel_event = None
                    set_running(False)
                    progress_var.set(0.0)
                    status_var.set("清理失败")
                    messagebox.showerror(engine_module.APP_NAME, f"可见水印清理失败：\n{error}", parent=dialog)
                dialog.after(0, failed)
                return

            def completed() -> None:
                window._galaxy_media_cleanup_cancel_event = None
                state["result"] = result
                set_running(False)
                progress_var.set(100.0)
                method_label = {
                    MODE_IMAGE_INPAINT: "图片 Inpainting",
                    MODE_VIDEO_STATIC: "固定区域清理",
                    MODE_VIDEO_TRACKED: "移动水印跟踪清理",
                }[mode]
                status_var.set(f"完成 · {method_label} · {result.output_path.name}")
                messagebox.showinfo(
                    engine_module.APP_NAME,
                    f"可见水印清理完成。\n\n输出：{result.output_path}\n审计记录：{result.manifest_path.name}",
                    parent=dialog,
                )
                sync_buttons()
            dialog.after(0, completed)

        threading.Thread(target=worker, name="GalaxyMediaCleanupV2", daemon=True).start()

    choose_button = ui.ActionButton(footer, text="选择文件", command=choose_source, kind="secondary", compact=True)
    suggestion_button = ui.ActionButton(footer, text="自动建议", command=request_suggestions, kind="secondary", compact=True)
    accept_button = ui.ActionButton(footer, text="采用建议", command=accept_suggestions, kind="ghost", compact=True)
    ignore_button = ui.ActionButton(footer, text="忽略建议", command=ignore_suggestions, kind="ghost", compact=True)
    undo_button = ui.ActionButton(footer, text="撤销区域", command=undo_region, kind="ghost", compact=True)
    clear_button = ui.ActionButton(footer, text="清空区域", command=clear_confirmed_regions, kind="ghost", compact=True)
    output_button = ui.ActionButton(footer, text="打开输出目录", command=open_output, kind="ghost", compact=True)
    compare_button = ui.ActionButton(footer, text="处理前 / 后", command=show_comparison, kind="secondary", compact=True)
    cancel_button = ui.ActionButton(footer, text="取消", command=cancel_cleanup, kind="ghost", compact=True)
    run_button = ui.ActionButton(footer, text="开始清理", command=run_cleanup, kind="primary", compact=True)
    action_widgets = (choose_button, suggestion_button, accept_button, ignore_button, undo_button,
                      clear_button, output_button, compare_button, cancel_button, run_button)
    layout_width = None
    import tkinter.font as tkfont
    for button in action_widgets:
        metrics = tkfont.Font(master=dialog, font=button.cget("font"))
        borders = 2 * (int(button.cget("bd")) + int(button.cget("highlightthickness")))
        button.configure(pady=max(4, (44 - metrics.metrics("linespace") - borders + 1) // 2))

    def layout_actions(event=None):
        nonlocal layout_width
        width = footer.winfo_width()
        if width < 10 or width == layout_width:
            return
        layout_width = width
        gap = LAYOUT["micro"]
        entries = [(button, button.winfo_reqwidth()) for button in action_widgets]
        height = max(button.winfo_reqheight() for button in action_widgets)
        def row_width(row):
            return sum(required for _, required in row) + gap * max(0, len(row) - 1)
        rows = [[]]
        for entry in entries:
            if rows[-1] and row_width(rows[-1] + [entry]) > width:
                rows.append([])
            rows[-1].append(entry)
        if len(rows) == 2:
            splits = [(abs(row_width(entries[:i]) - row_width(entries[i:])), i)
                      for i in range(1, len(entries)) if row_width(entries[:i]) <= width and row_width(entries[i:]) <= width]
            if splits:
                _, split = min(splits)
                rows = [entries[:split], entries[split:]]
        for row_index, row in enumerate(rows):
            x = 0
            for button, required in row:
                button.place(x=x, y=row_index * (height + gap), width=required, height=height)
                x += required + gap
        footer.configure(height=len(rows) * height + (len(rows) - 1) * gap)
    footer.bind("<Configure>", layout_actions, add="+")
    sync_buttons()

    def close_dialog() -> None:
        if state.get("suggestion_running"):
            status_var.set("自动建议仍在分析中，完成后即可关闭窗口")
            return
        if legacy.media_cleanup_active(window):
            if not messagebox.askyesno(
                engine_module.APP_NAME,
                "当前清理任务仍在运行。取消任务并关闭窗口？",
                parent=dialog,
            ):
                return
            legacy.cancel_active_media_cleanup(window)
            status_var.set("正在取消清理任务…")

            def wait_for_stop() -> None:
                if legacy.media_cleanup_active(window):
                    dialog.after(100, wait_for_stop)
                    return
                close_dialog()
            dialog.after(100, wait_for_stop)
            return
        clear_preview_temp()
        window._media_cleanup_workbench = None
        dialog.destroy()

    dialog.protocol("WM_DELETE_WINDOW", close_dialog)


def install_media_cleanup_workbench_v2_patch() -> None:
    """Replace only the workbench presenter while preserving legacy hooks.

    `install_media_cleanup_workbench()` keeps owning the button, active/cancel
    attributes and graceful-exit contract. The button resolves `_show_workbench`
    from the legacy module at click time, so patching that symbol is sufficient.
    """
    legacy._show_workbench = _show_workbench_v2
    legacy._galaxy_media_cleanup_v2_patched = True


def run_media_cleanup_workbench_v2_self_test() -> None:
    assert workbench_mode_values("image") == (("智能修复（Inpainting）", MODE_IMAGE_INPAINT),)
    video_values = dict(workbench_mode_values("video"))
    assert video_values["固定水印区域"] == MODE_VIDEO_STATIC
    assert video_values["移动水印跟踪"] == MODE_VIDEO_TRACKED
    assert normalize_workbench_mode("image", "video-static") == MODE_IMAGE_INPAINT
    assert normalize_workbench_mode("video", "bad") == MODE_VIDEO_STATIC
    two = (CleanupRegion(1, 2, 10, 12), CleanupRegion(20, 22, 8, 9))
    assert validate_workbench_regions("image", MODE_IMAGE_INPAINT, two) == two
    try:
        validate_workbench_regions("video", MODE_VIDEO_TRACKED, two)
    except MediaCleanupError as exc:
        assert "exactly one" in str(exc)
    else:
        raise AssertionError("tracked workbench mode accepted multiple regions")
    install_media_cleanup_workbench_v2_patch()
    assert legacy._show_workbench is _show_workbench_v2
    assert getattr(legacy, "_galaxy_media_cleanup_v2_patched", False) is True
