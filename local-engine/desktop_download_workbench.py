from __future__ import annotations

import time
import tkinter as tk
from types import SimpleNamespace
from typing import Any

import bridge
import desktop_quick_download as quick
import desktop_ui as ui
from desktop_hooks import register_after_build_ui_hook, registered_after_build_ui_hooks
from desktop_design_tokens import LAYOUT, MOTION
from desktop_accessibility import reduced_motion_requested


_PHASE_LABELS = (
    "1  粘贴链接",
    "2  解析预览",
    "3  选择格式",
    "4  下载 / 排队",
)


def workbench_phase_from_state(value: object) -> int:
    text = quick._text(value).lower()
    if any(token in text for token in ("提交", "已开始下载", "已加入等待队列", "下载任务", "队列")):
        return 4
    if any(token in text for token in ("解析完成", "视频 ", "音频 ", "选择格式", "真实格式", "格式列表已更新", "请选择一个有效的")):
        return 3
    if any(token in text for token in ("校验", "解析", "联网")):
        return 2
    return 1


def audio_control_mode(video_option: object, audio_count: int) -> str:
    if isinstance(video_option, dict) and quick._text(video_option.get("streamType")) == "muxed":
        return "embedded"
    if audio_count > 0:
        return "separate"
    return "none"


def _cancel_phase_motion(window) -> None:
    pending = getattr(window, "_workbench_phase_timer", None)
    window._workbench_phase_timer = None
    if pending is not None:
        try:
            window.after_cancel(pending)
        except tk.TclError:
            pass


def _phase_color(widget, first: str, last: str, fraction: float) -> str:
    a = widget.winfo_rgb(first)
    b = widget.winfo_rgb(last)
    return "#" + "".join(f"{round((x + (y-x)*fraction) / 257):02x}" for x, y in zip(a, b))


def _set_phase(window, phase: int) -> None:
    labels = getattr(window, "_workbench_phase_widgets", ())
    try:
        if not labels or not all(label.winfo_exists() for label in labels):
            _cancel_phase_motion(window)
            return
    except tk.TclError:
        _cancel_phase_motion(window)
        return
    previous = getattr(window, "_workbench_phase", None)
    # Repeated status text in the same stage must not restart an animation.
    if previous == phase:
        return
    _cancel_phase_motion(window)
    window._workbench_phase = phase
    for index, label in enumerate(labels, start=1):
        active = index == phase
        complete = index < phase
        label.configure(fg=ui.TEXT if active else (ui.CYAN if complete else ui.SUBTLE),
                        bg=ui.PANEL_3 if active else ui.PANEL_2)
    if (previous is None or not 1 <= phase <= len(labels)
            or bool(getattr(window, "_galaxy_reduced_motion", False)) or reduced_motion_requested()):
        return
    # Only a real phase change gets a brief color-plane cue. Text/state and
    # controls update immediately; no geometry, focus, progress or command is
    # animated. A newer phase and destruction both cancel the old timer.
    label = labels[phase-1]
    label.configure(bg=ui.PANEL_2)
    started = time.monotonic()
    duration = MOTION["fast_ms"] / 1000
    def advance():
        window._workbench_phase_timer = None
        try:
            if not label.winfo_exists() or getattr(window, "_workbench_phase", None) != phase:
                return
            elapsed = min(1.0, max(0.0, (time.monotonic() - started) / duration))
            if elapsed >= 1.0 or bool(getattr(window, "_galaxy_reduced_motion", False)) or reduced_motion_requested():
                label.configure(bg=ui.PANEL_3)
                return
            label.configure(bg=_phase_color(label, ui.PANEL_2, ui.PANEL_3, 1-(1-elapsed)**3))
            window._workbench_phase_timer = window.after(16, advance)
        except tk.TclError:
            return
    window._workbench_phase_timer = window.after(16, advance)


def _selected_video_option(window) -> dict[str, Any] | None:
    preview = getattr(window, "_quick_preview", None)
    if not isinstance(preview, quick.QuickPreview):
        return None
    option_id = quick._selected_format_id(window, "video")
    return quick._option_by_id(preview.video_options, option_id)


def _update_format_summary(window) -> None:
    summary_var = getattr(window, "_workbench_format_summary_var", None)
    if summary_var is None:
        return
    preview = getattr(window, "_quick_preview", None)
    if not isinstance(preview, quick.QuickPreview):
        summary_var.set("解析后会显示真实 format_id 对应的清晰度、编码和音频组合。")
        return

    video = _selected_video_option(window)
    audio = quick._option_by_id(preview.audio_options, quick._selected_format_id(window, "audio"))
    # The selected IDs above are authoritative. Only then show their full
    # (unclipped) display projections, including an ID for indistinguishable
    # metadata. A stale/unrecognized text must never look like a selection.
    video_label = (window._quick_video_combo.get() if video is not None
                   else ("请选择视频格式" if preview.video_options else "仅音频"))
    audio_label = (window._quick_audio_combo.get() if audio is not None
                   else ("请选择音频格式" if preview.audio_options else "无独立音频"))
    mode = audio_control_mode(video, len(preview.audio_options))
    if mode == "embedded":
        audio_label = "视频已包含音频"
    elif mode == "none":
        audio_label = "无独立音频"
    summary_var.set(f"当前选择：{video_label}  ·  {audio_label}")


def _sync_audio_control(window) -> None:
    preview = getattr(window, "_quick_preview", None)
    if not isinstance(preview, quick.QuickPreview):
        return
    video = _selected_video_option(window)
    mode = audio_control_mode(video, len(preview.audio_options))
    hint_var = getattr(window, "_workbench_audio_hint_var", None)
    if mode == "embedded":
        window._quick_audio_combo.configure(state="disabled")
        if hint_var is not None:
            hint_var.set("当前视频已包含音频，无需再选择独立音轨。")
    elif mode == "separate":
        window._quick_audio_combo.configure(state="readonly")
        if hint_var is not None:
            if not preview.video_options:
                hint_var.set("当前仅提供音频格式，可直接选择所需音轨下载。")
            elif video is None:
                hint_var.set("请先选择视频格式，再选择所需的独立音轨。")
            else:
                hint_var.set("当前视频为独立视频流，可选择音频轨道后由 FFmpeg 合并。")
    else:
        window._quick_audio_combo.configure(state="disabled")
        if hint_var is not None:
            hint_var.set("当前解析结果没有独立音频轨道。")
    _update_format_summary(window)


def _show_parse_failure(window, message: str) -> None:
    quick._show_parse_error(window, message or "解析失败。")
    status = getattr(window, "_galaxy_quick_status_label", None)
    if status is not None:
        status.configure(fg=ui.DANGER)


def _quick_canvas(widget):
    parent = getattr(widget, "master", None)
    while parent is not None:
        if isinstance(parent, tk.Canvas):
            return parent
        parent = getattr(parent, "master", None)
    return None


def _move_quick_view(canvas, offset: float) -> None:
    bounds = canvas.bbox("all")
    if not bounds or bounds[3] <= bounds[1]:
        return
    extent = bounds[3] - bounds[1]
    lower = bounds[1]
    upper = max(lower, bounds[3] - canvas.winfo_height())
    canvas.yview_moveto((min(upper, max(lower, offset)) - lower) / extent)


def _show_preview_first(window) -> None:
    preview = window._quick_preview_panel
    description = getattr(window, "_quick_description_label", None)
    if description is None or description.winfo_manager() != "pack":
        preview.pack(fill="x", pady=(10, 0))
        return
    canvas = _quick_canvas(description)
    anchor = None
    before = 0
    if canvas is not None and canvas.winfo_viewable():
        # A result belongs above secondary tools, but a user may have scrolled
        # beyond this insertion point while the parse was pending. Restore the
        # old on-screen anchor instead of unexpectedly jumping to the result.
        top = canvas.winfo_rooty()
        bottom = top + canvas.winfo_height()
        if description.winfo_rooty() <= top and canvas.yview()[0] > 0:
            anchor = description
        try:
            focused = window.focus_get()
        except KeyError:  # native combobox's Tcl-owned popup
            focused = None
        if (focused is not None and focused.winfo_viewable()
                and focused.winfo_toplevel() == window
                and str(focused).startswith(str(canvas) + ".")
                and description.winfo_rooty() <= focused.winfo_rooty()
                and top <= focused.winfo_rooty()
                and focused.winfo_rooty() + focused.winfo_height() <= bottom):
            anchor = focused
        if anchor is not None:
            before = anchor.winfo_rooty() - top
    # The phase flow is packed before the description. Results now directly
    # follow it, ahead of all unrelated image and clipboard actions.
    preview.pack(fill="x", before=description, pady=(10, 0))
    if anchor is not None:
        # Layout only; never pump input events or force focus. Restore a
        # displaced anchor in the same synchronous presentation transaction.
        window.update_idletasks()
        if anchor.winfo_exists() and canvas.winfo_viewable():
            displacement = anchor.winfo_rooty() - canvas.winfo_rooty() - before
            if displacement:
                _move_quick_view(canvas, canvas.canvasy(0) + displacement)


def _quick_result_available(window) -> bool:
    preview = getattr(window, "_quick_preview", None)
    panel = getattr(window, "_quick_preview_panel", None)
    cancel = getattr(window, "_quick_parse_cancel_button", None)
    return bool(preview is not None and preview.has_exact_formats
                and panel is not None and panel.winfo_manager() == "pack"
                and not quick._quick_actions_busy(window)
                and (cancel is None or cancel.winfo_manager() != "grid"))


def _jump_to_quick_formats(window) -> None:
    # This is an explicit user action, never a background completion hook.
    if not _quick_result_available(window):
        return
    panel = window._quick_preview_panel
    if not panel.winfo_viewable():
        return
    window.update_idletasks()
    targets = (window._quick_video_combo, window._quick_audio_combo, window._quick_download_button)
    target = next((w for w in targets if w.winfo_viewable()
                   and str(w.cget("state")) != "disabled"), None)
    if target is None:
        return
    canvas = _quick_canvas(panel)
    if canvas is not None:
        top = canvas.winfo_rooty()
        panel_start = canvas.canvasy(panel.winfo_rooty() - top)
        target_start = canvas.canvasy(target.winfo_rooty() - top)
        end = canvas.canvasy(window._quick_download_button.winfo_rooty() - top
                             + window._quick_download_button.winfo_height())
        # Show the whole result where it fits; otherwise prioritize the
        # format controls and the real CTA over metadata above them.
        start = panel_start if end - panel_start <= canvas.winfo_height() - LAYOUT["inline"] else target_start
        visible_top = canvas.canvasy(0)
        visible_bottom = visible_top + canvas.winfo_height()
        if not (visible_top <= target_start and end <= visible_bottom):
            _move_quick_view(canvas, start - LAYOUT["inline"])
    target.focus_set()


def _sync_quick_result_jump(window) -> None:
    button = getattr(window, "_quick_result_jump", None)
    if button is None or not button.winfo_exists():
        return
    if _quick_result_available(window):
        button.state(["!disabled"])
        button.grid()
    else:
        if str(window.tk.call("focus")) == str(button):
            window._quick_url_entry.focus_set()
        button.state(["disabled"])
        button.grid_remove()


def _parse_quick_url_async(window, engine_module) -> None:
    def show_result(preview, error):
        if preview is None:
            _show_parse_failure(window, error)
            return
        window._quick_preview = preview
        if hasattr(window, "_quick_caption_button"):
            window._quick_caption_button.state(["!disabled"] if preview.caption else ["disabled"])
        # Keep the original parsed title in QuickPreview. Exceptional display
        # caps are disclosed; the original data is never truncated.
        window._quick_title_var.set(preview.title[:2000])
        meta = f"{preview.platform} · {quick._human_duration(preview.duration_seconds)}"
        if preview.collection_count > 1:
            meta += f" · {preview.collection_count} 个项目（当前先下载第 1 项）"
        window._quick_meta_var.set(meta)
        quick._sync_format_controls(window, preview)
        _sync_audio_control(window)
        _show_preview_first(window)
        if preview.has_exact_formats:
            window._quick_download_button.state(["!disabled"])
            window._quick_state_var.set(quick._format_ready_message(window, preview))
        else:
            window._quick_download_button.state(["disabled"])
            window._quick_state_var.set(error)

    quick._start_quick_parse(window, engine_module, show_result, thread_name="GalaxyWorkbenchParse")


def _submit_with_phase(window, engine_module) -> None:
    if quick._quick_actions_busy(window):
        return
    _set_phase(window, 4)
    quick._submit_quick_download(window, engine_module)


def _install_flow_bar(window) -> None:
    panel = window._quick_download_panel
    # Keep the cancellation/status row immediately under the primary input;
    # the phase strip follows it so even scaled compact windows expose cancel.
    anchor = getattr(window, "_quick_status_row", None) or getattr(window, "_quick_url_row", None)
    children = panel.winfo_children()
    head = children[0] if children else None
    flow = ui.tk.Frame(panel, bg=ui.PANEL_2)
    if anchor is not None:
        flow.pack(fill="x", after=anchor, pady=(LAYOUT["inline"], 0))
    elif head is not None:
        flow.pack(fill="x", after=head, pady=(LAYOUT["inline"], 0))
    else:
        flow.pack(fill="x", pady=(LAYOUT["inline"], 0))
    widgets = []
    for text in _PHASE_LABELS:
        label = ui._label(flow, text, size="body_sm", weight="normal", color=ui.SUBTLE,
                          bg=ui.PANEL_2, padx=8, pady=4, anchor="w")
        widgets.append(label)
    layout = None
    def fit(event=None):
        nonlocal layout
        width = event.width if event is not None else flow.winfo_width()
        columns = 1
        for count in (4, 2):
            required = sum(max(w.winfo_reqwidth() for w in widgets[index::count]) for index in range(count)) + 5*(count-1)
            if width >= required:
                columns = count
                break
        if columns == layout:
            return
        layout = columns
        for index, label in enumerate(widgets):
            label.grid(row=index//columns, column=index%columns, sticky="w", padx=(0, 5 if index%columns < columns-1 else 0), pady=(4 if index//columns else 0, 0))
    flow.bind("<Configure>", fit, add="+")
    fit()
    def dispose(event):
        if event.widget is flow:
            _cancel_phase_motion(window)
            window._workbench_phase_widgets = ()
    flow.bind("<Destroy>", dispose, add="+")
    window._workbench_phase_widgets = tuple(widgets)
    window._workbench_phase = None
    window._workbench_phase_timer = None
    _set_phase(window, 1)


def _install_preview_summary(window) -> None:
    preview = window._quick_preview_panel
    children = preview.winfo_children()
    footer = children[-1] if children else None
    summary = ui.tk.Frame(preview, bg=ui.PANEL_3)
    if footer is not None:
        summary.pack(fill="x", before=footer, pady=(8, 0))
    else:
        summary.pack(fill="x", pady=(8, 0))

    window._workbench_format_summary_var = ui.tk.StringVar(
        value="解析后会显示真实 format_id 对应的清晰度、编码和音频组合。"
    )
    summary_label = ui._label(summary, variable=window._workbench_format_summary_var,
                              size="body_sm", color=ui.CYAN, bg=ui.PANEL_3,
                              wraplength=610, justify="left", anchor="w")
    summary_label.pack(fill="x")
    window._workbench_audio_hint_var = ui.tk.StringVar(value="选择视频格式后会自动判断是否需要独立音轨。")
    audio_hint = ui._label(summary, variable=window._workbench_audio_hint_var,
                           size="body_sm", color=ui.SUBTLE, bg=ui.PANEL_3,
                           wraplength=610, justify="left", anchor="w")
    audio_hint.pack(fill="x", pady=(2, 0))
    def fit_summary(event):
        width = max(100, event.width-4)
        for label in (summary_label, audio_hint):
            if int(label.cget("wraplength")) != width:
                label.configure(wraplength=width)
    summary.bind("<Configure>", fit_summary, add="+")


def _enhance_quick_panel(window, engine_module) -> None:
    if not hasattr(window, "_quick_download_panel"):
        return
    panel = window._quick_download_panel
    panel.configure(padx=LAYOUT["section"], pady=LAYOUT["content"], highlightbackground=ui.BORDER_SOFT)
    window._quick_url_entry.configure(font=ui.font("body"))
    window._quick_parse_button.configure(text="解析并预览")
    window._quick_download_button.configure(text="下载 / 加入队列")

    _install_flow_bar(window)
    _install_preview_summary(window)

    window._quick_parse_button.configure(command=lambda: _parse_quick_url_async(window, engine_module))
    window._quick_url_entry.bind("<Return>", lambda _event: _parse_quick_url_async(window, engine_module))
    window._quick_download_button.configure(command=lambda: _submit_with_phase(window, engine_module))
    window._quick_video_combo.bind("<<ComboboxSelected>>", lambda _event: _sync_audio_control(window), add="+")
    window._quick_audio_combo.bind("<<ComboboxSelected>>", lambda _event: _update_format_summary(window), add="+")
    for combo in (window._quick_video_combo, window._quick_audio_combo):
        combo.bind("<<ComboboxSelected>>", lambda _event: quick._sync_selected_format_status(window), add="+")

    result_jump = getattr(window, "_quick_result_jump", None)
    if result_jump is not None:
        result_jump.configure(command=lambda: _jump_to_quick_formats(window))
        for widget in (window._quick_preview_panel, window._quick_parse_cancel_button):
            for sequence in ("<Map>", "<Unmap>"):
                widget.bind(sequence, lambda _event: _sync_quick_result_jump(window), add="+")
        _sync_quick_result_jump(window)

    def on_state_change(*_args) -> None:
        _sync_quick_result_jump(window)
        value = window._quick_state_var.get()
        _set_phase(window, workbench_phase_from_state(value))
        status = getattr(window, "_galaxy_quick_status_label", None)
        if status is not None:
            if value.startswith(("提交失败", "解析失败", "下载失败", "无法", "无效")):
                color = ui.DANGER
            elif value.startswith(("请先", "请粘贴", "链接已修改", "登录环境已修改", "已取消本次解析", "已识别页面，但没有")):
                color = ui.WARNING
            else:
                color = ui.CYAN
            try:
                if status.winfo_exists():
                    status.configure(fg=color)
            except tk.TclError:
                pass

    window._quick_state_var.trace_add("write", on_state_change)
    window._workbench_state_trace = on_state_change


def install_desktop_download_workbench(engine_module):
    window_cls = engine_module.EngineWindow
    if getattr(window_cls, "_galaxy_desktop_download_workbench_installed", False):
        return window_cls
    register_after_build_ui_hook(
        window_cls,
        "desktop-download-workbench",
        lambda window: _enhance_quick_panel(window, engine_module),
        order=45,
    )
    window_cls._galaxy_desktop_download_workbench_installed = True

    # Runtime engines already have the complete Job and queue contract here.
    # Keep the light hook-registry unit fixture compatible by installing the
    # protocol preview and gallery-dl layers only when those capabilities are present.
    if hasattr(engine_module, "Job") and hasattr(window_cls, "submit_bridge_job"):
        from desktop_gallery_dl import install_desktop_gallery_dl
        from desktop_preview_handoff import install_desktop_preview_handoff

        install_desktop_preview_handoff(engine_module)
        install_desktop_gallery_dl(engine_module)

    from desktop_platform_features import install_desktop_platform_features

    install_desktop_platform_features(engine_module)
    return window_cls


def run_desktop_download_workbench_self_test() -> None:
    assert workbench_phase_from_state("粘贴链接后点击解析") == 2
    assert workbench_phase_from_state("正在后台校验公网链接") == 2
    assert workbench_phase_from_state("解析完成 · 视频 8 个格式 · 音频 4 个格式") == 3
    assert workbench_phase_from_state("已加入等待队列") == 4
    assert audio_control_mode({"streamType": "muxed"}, 5) == "embedded"
    assert audio_control_mode({"streamType": "video-only"}, 5) == "separate"
    assert audio_control_mode({"streamType": "video-only"}, 0) == "none"

    from desktop_platform_features import (
        run_desktop_platform_features_self_test,
        verify_windows_tray_dependencies,
    )
    from desktop_preview_handoff import run_desktop_preview_handoff_self_test

    run_desktop_preview_handoff_self_test()
    run_desktop_platform_features_self_test()
    assert verify_windows_tray_dependencies() is True

    class Window:
        @staticmethod
        def bridge_status(_window=None):
            return {}

    engine = SimpleNamespace(EngineWindow=Window)
    install_desktop_download_workbench(engine)
    assert "desktop-download-workbench" in registered_after_build_ui_hooks(Window)
    assert Window._galaxy_desktop_download_workbench_installed is True
    assert Window._galaxy_desktop_clipboard_monitor_installed is True
    assert Window._galaxy_desktop_tray_installed is True
