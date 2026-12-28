from __future__ import annotations

from collections import Counter
import math
import threading
import tkinter as tk
from dataclasses import dataclass
from tkinter import ttk
from typing import Any

import bridge
import desktop_ui as ui
from desktop_hooks import register_after_build_ui_hook
from download_profiles import DownloadProfileError, list_profiles

_BROWSER_LABELS = {
    "不使用浏览器登录": "none",
    "Microsoft Edge": "edge",
    "Google Chrome": "chrome",
    "Firefox": "firefox",
    "Brave": "brave",
}
_BROWSER_BY_KEY = {value: label for label, value in _BROWSER_LABELS.items()}
_AUTO_PROFILE_LABEL = "自动匹配"
_QUICK_PROFILE_PRECEDENCE = "本次格式与登录环境优先，下载方案补充其余设置；仅主动选择浏览器才读取 Cookie。"


@dataclass(frozen=True)
class QuickPreview:
    source_url: str
    title: str
    platform: str
    duration_seconds: float | None
    video_options: tuple[dict[str, Any], ...]
    audio_options: tuple[dict[str, Any], ...]
    default_video_id: str | None
    default_audio_id: str | None
    collection_count: int
    caption: str = ""
    author: str = ""

    @property
    def has_exact_formats(self) -> bool:
        return bool(self.video_options or self.audio_options)


def _text(value: object, fallback: str = "") -> str:
    text = " ".join(str(value or "").split()).strip()
    return text or fallback


def _safe_float(value: object) -> float | None:
    try:
        number = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    return number if number >= 0 else None


def _human_duration(seconds: float | None) -> str:
    if seconds is None:
        return "时长未知"
    total = max(0, int(round(seconds)))
    hours, remainder = divmod(total, 3600)
    minutes, secs = divmod(remainder, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes}:{secs:02d}"


def _human_size(value: object) -> str | None:
    try:
        size = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    if size <= 0:
        return None
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if size < 1024 or unit == "TB":
            return f"{size:.1f} {unit}"
        size /= 1024
    return None


def _option_label(option: dict[str, Any]) -> str:
    label = _text(option.get("label"), _text(option.get("formatId"), "未知格式"))
    size = _human_size(option.get("filesize") or option.get("filesizeApprox"))
    return f"{label} · {size}" if size else label


def _valid_public_option(option: object, expected_prefix: str) -> dict[str, Any] | None:
    if not isinstance(option, dict):
        return None
    option_id = _text(option.get("id"))
    format_id = _text(option.get("formatId"))
    if not format_id or option_id != f"{expected_prefix}:{format_id}":
        return None
    # The Local Bridge owns format-id validation. The desktop treats this
    # object as an opaque identity and never turns labels or URLs into selectors.
    return dict(option)


def _public_options(raw_options, kind: str) -> tuple[dict[str, Any], ...]:
    by_id: dict[str, dict[str, Any]] = {}
    for raw in raw_options or ():
        item = _valid_public_option(raw, kind)
        if item is None:
            continue
        option_id = _text(item["id"])
        previous = by_id.get(option_id)
        if previous is not None and previous != item:
            # A real catalog already has unique IDs. An inconsistent repeated
            # public identity cannot authorize either of its conflicting rows.
            raise ValueError("解析结果包含冲突的格式标识，请重新解析。")
        by_id.setdefault(option_id, item)
    return tuple(by_id.values())


def preview_from_parse_result(source_url: str, result: object) -> QuickPreview:
    if not isinstance(result, dict) or not result.get("success"):
        if isinstance(result, dict):
            message = _text(result.get("error") or result.get("message"), "无法解析这个链接。")
            code = _text(result.get("code"))
            if code:
                message = f"{code}: {message}"
        else:
            message = "本地解析器返回了无效结果。"
        raise ValueError(message)

    data = result.get("data")
    if not isinstance(data, dict):
        raise ValueError("解析成功但没有可预览的媒体信息。")

    catalog = data.get("formatCatalog") if isinstance(data.get("formatCatalog"), dict) else {}
    videos = _public_options(catalog.get("videoOptions"), "video")
    audios = _public_options(catalog.get("audioOptions"), "audio")
    default_video_id = _text(catalog.get("defaultVideoId")) if isinstance(catalog, dict) else ""
    default_audio_id = _text(catalog.get("defaultAudioId")) if isinstance(catalog, dict) else ""
    if default_video_id and not any(_text(item.get("id")) == default_video_id for item in videos):
        default_video_id = ""
    if default_audio_id and not any(_text(item.get("id")) == default_audio_id for item in audios):
        default_audio_id = ""

    return QuickPreview(
        source_url=_text(source_url),
        title=_text(data.get("title"), "未命名媒体"),
        platform=_text(data.get("platform"), "unknown"),
        duration_seconds=_safe_float(data.get("duration")),
        video_options=videos,
        audio_options=audios,
        # A malformed/missing recommendation is not permission to choose
        # another stream. The native control will ask for an explicit choice.
        default_video_id=default_video_id or None,
        default_audio_id=default_audio_id or None,
        collection_count=max(1, int(_safe_float(data.get("collectionCount")) or 1)),
        caption=str(data.get("textContent") or data.get("desc") or "").strip()[:50000],
        author=_text(data.get("author"))[:300],
    )


def _option_by_id(options: tuple[dict[str, Any], ...], option_id: str | None) -> dict[str, Any] | None:
    target = _text(option_id)
    matches = [item for item in options if target and _text(item.get("id")) == target]
    return matches[0] if len(matches) == 1 else None


def build_quick_download_payload(
    preview: QuickPreview,
    *,
    selected_video_id: str | None,
    selected_audio_id: str | None,
    browser: str = "none",
    download_profile_id: str | None = None,
) -> dict[str, Any]:
    video = _option_by_id(preview.video_options, selected_video_id)
    audio = _option_by_id(preview.audio_options, selected_audio_id)
    if (preview.video_options or selected_video_id is not None) and video is None:
        raise ValueError("请选择一个有效的视频格式。")
    muxed = video is not None and _text(video.get("streamType")) == "muxed"
    if not muxed and selected_audio_id is not None and audio is None:
        raise ValueError("请选择一个有效的音频格式。")
    if not preview.video_options and preview.audio_options and audio is None:
        raise ValueError("请选择一个有效的音频格式。")
    if video is None and audio is None:
        raise ValueError("这个解析结果没有可用于本机下载的真实媒体格式。")

    payload: dict[str, Any] = {
        "sourceUrl": preview.source_url,
        # The user has made an exact media/login choice in this native
        # workbench. A profile can supply defaults for other settings.
        "quickFormatIntent": True,
        "browser": browser if browser in _BROWSER_BY_KEY else "none",
        "collectionMode": "single",
        "includeSubtitle": False,
        "includeCover": False,
        "skipPreviouslyDownloaded": False,
        "displayTitle": preview.title[:120],
    }

    if download_profile_id:
        payload["downloadProfileId"] = str(download_profile_id)

    if video is not None:
        video_format_id = _text(video.get("formatId"))
        stream_type = _text(video.get("streamType"))
        muxed = stream_type == "muxed"
        payload["videoFormatId"] = video_format_id
        payload["selectedVideoHasAudio"] = muxed
        height = video.get("height")
        payload["videoQuality"] = f"{int(height)}p" if isinstance(height, (int, float)) and height > 0 else video_format_id
        if muxed:
            payload["includeAudio"] = True
            payload["audioFormatId"] = None
        elif audio is not None:
            payload["includeAudio"] = True
            payload["audioFormatId"] = _text(audio.get("formatId"))
            abr = audio.get("audioBitrate")
            payload["audioQuality"] = str(int(round(float(abr)))) if isinstance(abr, (int, float)) and abr > 0 else _text(audio.get("formatId"), "best")
        else:
            payload["includeAudio"] = False
            payload["audioFormatId"] = None
    else:
        payload["includeAudio"] = True
        payload["audioFormatId"] = _text(audio.get("formatId")) if audio else None
        payload["videoFormatId"] = None
        payload["selectedVideoHasAudio"] = False
        payload["videoQuality"] = "audio-only"
        abr = audio.get("audioBitrate") if audio else None
        payload["audioQuality"] = str(int(round(float(abr)))) if isinstance(abr, (int, float)) and abr > 0 else _text(audio.get("formatId") if audio else "", "best")
    return payload


def _submission_result(result: object) -> tuple[bool, str, str]:
    if isinstance(result, tuple) and len(result) >= 2:
        return bool(result[0]), _text(result[1]), ""
    accepted = bool(getattr(result, "accepted", False))
    message = _text(getattr(result, "message", ""))
    code = _text(getattr(result, "code", ""))
    return accepted, message, code


def _window_exists(window: tk.Misc | None) -> bool:
    if window is None:
        return False
    try:
        return bool(window.winfo_exists())
    except tk.TclError:
        return False


def _browser_key(label: str) -> str:
    return _BROWSER_LABELS.get(_text(label), "none")


def _clear_quick_preview(window, *, retain_format_selection: bool = False) -> None:
    window._quick_preview = None
    if not retain_format_selection:
        window._quick_format_binding = None
    for attribute in ("_quick_title_var", "_quick_meta_var"):
        variable = getattr(window, attribute, None)
        if variable is not None:
            variable.set("")
    window._quick_preview_panel.pack_forget()
    window._quick_download_button.state(["disabled"])
    if hasattr(window, "_quick_caption_button"):
        window._quick_caption_button.state(["disabled"])


def _quick_intent(window) -> tuple[str, str]:
    browser_var = getattr(window, "_quick_browser_var", None)
    return (_text(window._quick_url_var.get()),
            _browser_key(browser_var.get()) if browser_var is not None else "none")


def _quick_actions_busy(window) -> bool:
    return (getattr(window, "_galaxy_close_pending", False)
            or getattr(window, "_quick_parsing", False) or getattr(window, "_quick_submitting", False)
            or getattr(window, "_quick_original_images_busy", False))


def _sync_quick_parse_controls(window) -> None:
    busy = _quick_actions_busy(window)
    window._quick_parse_button.state(["disabled"] if busy else ["!disabled"])
    original_images = getattr(window, "_original_images_button", None)
    if original_images is not None:
        original_images.state(["disabled"] if busy else ["!disabled"])
    cancel = getattr(window, "_quick_parse_cancel_button", None)
    if cancel is not None:
        if (not getattr(window, "_galaxy_close_pending", False)
                and (window._quick_parsing or getattr(window, "_quick_original_images_busy", False))):
            cancel.state(["!disabled"])
            cancel.grid()
        else:
            # A focused action must not leave keyboard focus on an
            # invisible widget when the request finishes or is cancelled.
            # ttk's native list popup is a Tcl-only widget: focus_get()
            # can raise KeyError while the browser selection trace fires.
            if str(window.tk.call("focus")) == str(cancel):
                window._quick_url_entry.focus_set()
            cancel.state(["disabled"])
            cancel.grid_remove()


def _invalidate_quick_parse(window) -> None:
    token = getattr(window, "_quick_parse_token", None)
    if token is not None:
        token.set()
    window._quick_parse_token = None
    window._quick_parse_generation += 1
    window._quick_parsing = False


def _invalidate_original_image_parse(window) -> None:
    token = getattr(window, "_quick_original_images_token", None)
    if token is not None:
        token.set()
    window._quick_original_images_token = None
    window._quick_original_images_busy = False


def _on_quick_url_changed(window) -> None:
    # Variable writes are not necessarily new intent: pasting the same link
    # (or changing only outer whitespace) must not re-admit a pending parse.
    # Explicitly changing the login environment *is* a new parse intent.
    intent = _quick_intent(window)
    previous = window._quick_intent_key
    if intent == previous:
        return
    window._quick_intent_key = intent
    _invalidate_quick_parse(window)
    _clear_quick_preview(window)
    _sync_quick_parse_controls(window)
    if not _quick_actions_busy(window):
        window._quick_state_var.set(
            "登录环境已修改，请重新解析。" if intent[0] == previous[0] else "链接已修改，请重新解析。"
        )


def _cancel_quick_parse(window, event=None):
    if getattr(window, "_galaxy_close_pending", False):
        return None
    original_images = bool(getattr(window, "_quick_original_images_busy", False))
    if not window._quick_parsing and not original_images:
        return None
    if event is not None:
        # A modal/native popup may own the keyboard even if an underlying
        # widget retains stale focus. Honor its Escape, and modified shortcuts.
        state = int(getattr(event, "state", 0) or 0)
        modifiers = 0xED
        system = window.tk.call("tk", "windowingsystem")
        if system == "aqua":
            modifiers |= 0x10
        elif system == "win32":
            modifiers |= 0x20000
        if state & modifiers:
            return None
        grabbed = str(window.tk.call("grab", "current", str(window)))
        target = str(event.widget)
        if grabbed and not (target == grabbed or target.startswith(grabbed + ".")):
            return None
    if original_images:
        _invalidate_original_image_parse(window)
        # An original-image parse is independent of an already valid media
        # preview. Preserve it if the user's URL/login intent did not change.
        preview = getattr(window, "_quick_preview", None)
        if isinstance(preview, QuickPreview) and preview.has_exact_formats:
            window._quick_download_button.state(["!disabled"])
        _sync_quick_parse_controls(window)
        window._quick_state_var.set("已取消本次原图解析，可重新开始。")
    else:
        _invalidate_quick_parse(window)
        _clear_quick_preview(window)
        _sync_quick_parse_controls(window)
        window._quick_state_var.set("已取消本次解析，可重新解析。")
    if event is not None and event.widget in (window._quick_parse_button, getattr(window, "_original_images_button", None)):
        window._quick_url_entry.focus_set()
    return "break"


def _bind_quick_url_state(window) -> None:
    window._quick_parse_generation = 0
    window._quick_parsing = False
    window._quick_submitting = False
    window._quick_original_images_busy = False
    window._quick_original_images_token = None
    window._quick_original_images_workers = []
    window._quick_parse_token = None
    window._quick_intent_key = _quick_intent(window)
    window._quick_url_var.trace_add("write", lambda *_args: _on_quick_url_changed(window))
    browser_var = getattr(window, "_quick_browser_var", None)
    if browser_var is not None:
        browser_var.trace_add("write", lambda *_args: _on_quick_url_changed(window))
    # Widget-local Escape intentionally leaves dialogs and native combobox
    # popups' own Escape behaviors untouched.
    for widget in (getattr(window, "_quick_url_entry", None),
                   getattr(window, "_quick_parse_button", None),
                   getattr(window, "_quick_parse_cancel_button", None)):
        if widget is not None:
            widget.bind("<Escape>", lambda event: _cancel_quick_parse(window, event), add="+")
    if isinstance(window, tk.Misc):
        def dispose(event):
            if event.widget is window:
                # No Tk writes while the root is being destroyed.
                _invalidate_quick_parse(window)
                _invalidate_original_image_parse(window)
        window.bind("<Destroy>", dispose, add="+")
    _sync_quick_parse_controls(window)


def _start_quick_parse(window, engine_module, show_result, *, thread_name="GalaxyQuickParse") -> None:
    # Admission is shared by every entry point (mouse, Return, clipboard and
    # protocol handoff); the button's visual disabled state is not a lock.
    if (getattr(window, "_galaxy_close_pending", False)
            or not _window_exists(window) or _quick_actions_busy(window)):
        return
    intent = _quick_intent(window)
    source_url, browser = intent
    if not source_url:
        _show_parse_error(window, "请粘贴一个 HTTP(S) 媒体链接。")
        return

    window._quick_parse_generation += 1
    generation = window._quick_parse_generation
    token = threading.Event()
    window._quick_parse_token = token
    window._quick_parsing = True
    _clear_quick_preview(window, retain_format_selection=True)
    _sync_quick_parse_controls(window)
    window._quick_state_var.set("正在后台校验公网链接…")

    def finish(preview, error):
        if (token.is_set() or not _window_exists(window)
                or getattr(window, "_galaxy_close_pending", False)
                or generation != window._quick_parse_generation
                or token is not window._quick_parse_token or intent != _quick_intent(window)):
            return
        # Only this generation can publish a preview or release admission.
        window._quick_parse_token = None
        window._quick_parsing = False
        _sync_quick_parse_controls(window)
        show_result(preview, error)

    def worker():
        try:
            if token.is_set():
                return
            # DNS policy validation must never freeze Tk's input thread.
            validated_url = engine_module._validated_source_url(source_url)
            if token.is_set():
                return
            result = bridge.parse_with_bundled_ytdlp(validated_url, browser, cancel_event=token)
            if token.is_set():
                return
            preview = preview_from_parse_result(validated_url, result)
            error = "" if preview.has_exact_formats else "已识别页面，但没有可精确选择的视频/音频格式。"
        except Exception as exc:  # noqa: BLE001
            preview, error = None, str(exc)
        if token.is_set():
            return
        try:
            window.after(0, lambda: finish(preview, error))
        except (tk.TclError, RuntimeError):
            pass

    try:
        threading.Thread(target=worker, name=thread_name, daemon=True).start()
    except RuntimeError as exc:
        finish(None, str(exc))


def _show_parse_error(window, message: str) -> None:
    _clear_quick_preview(window)
    window._quick_state_var.set(message[:280])


@dataclass(frozen=True)
class _FormatBinding:
    preview: QuickPreview
    intent: tuple[str, str]
    videos: tuple[tuple[str, str], ...]  # (canonical ID, unique display projection)
    audios: tuple[tuple[str, str], ...]

    def rows(self, kind: str) -> tuple[tuple[str, str], ...]:
        return self.videos if kind == "video" else self.audios


def _format_number(value: object, divisor: float, unit: str) -> str:
    number = _safe_float(value)
    if number is None or not math.isfinite(number) or number <= 0:
        return ""
    return f"{number / divisor:g} {unit}"


def _clip_format_text(value: str, limit: int) -> str:
    return value if len(value) <= limit else value[:limit - 1] + "…"


def _format_rows(options: tuple[dict[str, Any], ...], kind: str) -> tuple[tuple[str, str], ...]:
    # Retain catalog ordering. Labels are presentation only, never an ID key.
    # Move known size/language ahead of decorative feature tags so common
    # high-DPI dropdowns expose the meaningful differences before clipping.
    base_names = [_option_label(item) for item in options]
    counts = Counter(base_names)
    projected = []
    for option, base in zip(options, base_names):
        parts = base.split(" · ")
        priority = []
        if kind == "video":
            size = _human_size(option.get("filesize") or option.get("filesizeApprox"))
            if size:
                priority.append(size)
            if counts[base] > 1:
                priority.append(_format_number(option.get("videoBitrate"), 1, "kbps"))
        else:
            language = _text(option.get("language"))
            if language:
                priority.append(language)
            if counts[base] > 1:
                priority.insert(0, _format_number(option.get("sampleRate"), 1000, "kHz"))
        if counts[base] > 1:
            # Restrict the optional protocol cue to genuine, familiar labels.
            protocol = {"https": "HTTPS", "http": "HTTP", "m3u8_native": "HLS",
                        "m3u8": "HLS", "http_dash_segments": "DASH"}.get(_text(option.get("protocol")), "")
            priority.append(protocol)
        ordered = [parts[0]]
        for part in (*priority, *parts[1:]):
            if part and part not in ordered:
                ordered.append(part)
        # Exceptional parser text must not make the workbench thousands of
        # pixels tall. Preserve genuine leading attributes and explicitly
        # shorten only the visual projection, never the option or selector.
        bounded = " · ".join(_clip_format_text(part, 48) for part in ordered)
        label = _clip_format_text(bounded, 120)
        projected.append((label, label != " · ".join(ordered)))

    # ttk matches current() to its display values, so those values must be
    # unique as well. When metadata cannot distinguish rows, a short row
    # number stays visible and the canonical format ID is shown in context.
    used = set()
    rows = []
    repeated = Counter(label for label, _ in projected)
    identities = Counter(_text(item.get("id")) for item in options)
    for index, (option, (label, clipped)) in enumerate(zip(options, projected), start=1):
        option_id = _text(option.get("id"))
        if not option_id or identities[option_id] != 1:
            continue
        if clipped or repeated[label] > 1 or label in used:
            # Valid catalog IDs are at most 128 characters. Keep the full ID
            # in the selected summary; only malformed excess display text is
            # shortened (the underlying option remains untouched).
            format_id = _clip_format_text(_text(option.get("formatId")), 128)
            label = f"#{index} · {label} · ID {format_id}"
        while label in used:
            label = f"#{index} · {label}"
        used.add(label)
        rows.append((option_id, label))
    return tuple(rows)


def _format_control_id(window, kind: str, binding: _FormatBinding | None) -> str | None:
    if binding is None:
        return None
    rows = binding.rows(kind)
    combo = getattr(window, f"_quick_{kind}_combo")
    if tuple(combo["values"]) != tuple(label for _, label in rows):
        return None
    index = combo.current()
    return rows[index][0] if 0 <= index < len(rows) else None


def _selected_format_id(window, kind: str) -> str | None:
    binding = getattr(window, "_quick_format_binding", None)
    if (binding is None or binding.preview is not getattr(window, "_quick_preview", None)
            or binding.intent != _quick_intent(window)):
        return None
    return _format_control_id(window, kind, binding)


def _sync_format_controls(window, preview: QuickPreview) -> None:
    previous = getattr(window, "_quick_format_binding", None)
    intent = _quick_intent(window)
    retain = (previous is not None and previous.preview.source_url == preview.source_url
              and previous.intent == intent)
    binding = _FormatBinding(preview, intent,
                             _format_rows(preview.video_options, "video"),
                             _format_rows(preview.audio_options, "audio"))
    targets = {}
    for kind, default_id in (("video", preview.default_video_id), ("audio", preview.default_audio_id)):
        # Refresh reorders display rows, not a user's actual selected format.
        # If that format disappeared, leave an explicit unselected control
        # rather than silently choosing a different stream.
        # A newly appearing group on this same intent has no prior
        # selected format. A parser recommendation is not user selection.
        targets[kind] = _format_control_id(window, kind, previous) if retain else default_id
    if retain:
        # Entire groups can disappear, too. Ask for a new single-stream
        # choice rather than silently turning an old A/V selection into
        # audio-only or silent video. A muxed video already contains audio.
        if previous.videos and not binding.videos:
            targets["audio"] = None
        chosen_video = _option_by_id(preview.video_options, targets["video"])
        if (previous.audios and not binding.audios
                and chosen_video is not None and _text(chosen_video.get("streamType")) != "muxed"):
            targets["video"] = None
        # Losing a selection in an earlier refresh does not erase the old
        # group's existence. Also, retaining an ID is only safe if the
        # actual chosen video's embedded-audio semantics stayed the same.
        old_video = _option_by_id(previous.preview.video_options, targets["video"])
        if (old_video is not None and chosen_video is not None
                and (_text(old_video.get("streamType")) == "muxed")
                != (_text(chosen_video.get("streamType")) == "muxed")):
            targets["video"] = None
    for kind, target_id in targets.items():
        rows = binding.rows(kind)
        combo = getattr(window, f"_quick_{kind}_combo")
        combo.configure(values=tuple(label for _, label in rows))
        index = next((index for index, (option_id, _) in enumerate(rows)
                      if option_id == target_id), None)
        if index is None:
            getattr(window, f"_quick_{kind}_var").set("")
        else:
            combo.current(index)
        combo.configure(state="readonly" if rows else "disabled")
    window._quick_format_binding = binding


def _format_selection_error(window, preview: QuickPreview) -> str:
    video = _option_by_id(preview.video_options, _selected_format_id(window, "video"))
    if preview.video_options and video is None:
        return "请选择一个有效的视频格式。"
    if (preview.audio_options and (video is None or _text(video.get("streamType")) != "muxed")
            and _option_by_id(preview.audio_options, _selected_format_id(window, "audio")) is None):
        return "请选择一个有效的音频格式。"
    return ""


def _format_ready_message(window, preview: QuickPreview) -> str:
    issue = _format_selection_error(window, preview)
    if issue:
        return f"格式列表已更新 · {issue}"
    return f"解析完成 · 视频 {len(preview.video_options)} 个格式 · 音频 {len(preview.audio_options)} 个格式"


def _sync_selected_format_status(window) -> None:
    preview = getattr(window, "_quick_preview", None)
    if not isinstance(preview, QuickPreview) or _quick_actions_busy(window):
        return
    # A corrected selection clears only our reselect prompt, never a running
    # task, download receipt or parser failure message.
    state = window._quick_state_var.get()
    if state.startswith("格式列表已更新 ·") or state in ("请选择一个有效的视频格式。", "请选择一个有效的音频格式。"):
        window._quick_state_var.set(_format_ready_message(window, preview))


def _submit_quick_download(window, engine_module) -> None:
    if _quick_actions_busy(window):
        return
    preview = getattr(window, "_quick_preview", None)
    if not isinstance(preview, QuickPreview):
        _show_parse_error(window, "请先解析链接并选择格式。")
        return
    video_id = _selected_format_id(window, "video")
    audio_id = _selected_format_id(window, "audio")
    browser = _browser_key(window._quick_browser_var.get())
    profile_id = getattr(window, "_quick_profile_ids", {}).get(window._quick_profile_var.get(), "")
    try:
        issue = _format_selection_error(window, preview)
        if issue:
            raise ValueError(issue)
        payload = build_quick_download_payload(
            preview,
            selected_video_id=video_id,
            selected_audio_id=audio_id,
            browser=browser,
            download_profile_id=profile_id or None,
        )
    except ValueError as exc:
        # Keep the valid preview in view so the user can correct selection.
        window._quick_state_var.set(str(exc))
        return

    window._quick_submitting = True
    window._quick_download_button.state(["disabled"])
    _sync_quick_parse_controls(window)
    window._quick_state_var.set("正在提交到本机下载队列…")

    def worker() -> None:
        try:
            result = window.submit_bridge_job(payload)
            accepted, message, code = _submission_result(result)
        except Exception as exc:  # noqa: BLE001
            accepted, message, code = False, str(exc), ""

        def finish() -> None:
            if not _window_exists(window):
                return
            window._quick_submitting = False
            _sync_quick_parse_controls(window)
            if window._quick_preview is preview:
                window._quick_download_button.state(["!disabled"])
            else:
                window._quick_state_var.set(("上一链接任务已提交" if accepted else "上一链接任务提交失败") + "；当前链接请重新解析。")
                return
            if accepted:
                prefix = "已加入等待队列" if code == "QUEUED" else "已开始下载"
                window._quick_state_var.set(f"{prefix} · {message or preview.title}"[:280])
            else:
                window._quick_state_var.set(f"提交失败{f' ({code})' if code else ''}：{message or '未知错误'}"[:280])

        try:
            window.after(0, finish)
        except tk.TclError:
            pass

    threading.Thread(target=worker, name="GalaxyQuickSubmit", daemon=True).start()


def _show_quick_caption(window) -> None:
    from tkinter import filedialog
    from pathlib import Path
    preview = getattr(window, "_quick_preview", None)
    if not isinstance(preview, QuickPreview) or not preview.caption:
        window._quick_state_var.set("解析结果未提供发布文案。口播请使用字幕与转写。")
        return
    dialog = tk.Toplevel(window)
    dialog.title("作品文案")
    dialog.configure(bg=ui.PANEL)
    dialog.geometry("680x500")
    dialog.minsize(360, 260)
    dialog.transient(window)
    frame = tk.Frame(dialog, bg=ui.PANEL, padx=16, pady=14)
    frame.pack(fill="both", expand=True)
    ui._label(frame, preview.title, size=13, weight="bold", wraplength=600, justify="left").pack(anchor="w", fill="x")
    ui._label(frame, "发布文案 / 非语音转写", size=9, color=ui.MUTED).pack(anchor="w", pady=(4, 12))
    controls = tk.Frame(frame, bg=ui.PANEL)
    controls.pack(side="bottom", fill="x", pady=(10, 0))
    text = tk.Text(frame, wrap="word", bg=ui.PANEL_2, fg=ui.TEXT, insertbackground=ui.TEXT, font=("Segoe UI", 11), relief="flat", padx=10, pady=10)
    text.insert("1.0", preview.caption)
    text.configure(state="disabled")
    text.pack(fill="both", expand=True)
    def copy():
        dialog.clipboard_clear()
        dialog.clipboard_append(preview.caption)
        window._quick_state_var.set("已复制作品文案")
    def save():
        path = filedialog.asksaveasfilename(parent=dialog, defaultextension=".txt", initialfile="galaxy-caption.txt", filetypes=[("Text", "*.txt"), ("Markdown", "*.md")])
        if path:
            try:
                content = preview.caption + "\n"
                if Path(path).suffix.lower() == ".md":
                    content = "# " + preview.title + "\n\n" + content
                Path(path).write_text(content, encoding="utf-8")
                window._quick_state_var.set("已保存作品文案")
            except OSError as exc:
                window._quick_state_var.set("保存失败：" + str(exc))
    ui.ActionButton(controls, text="复制文案", command=copy, kind="primary").pack(side="left")
    ui.ActionButton(controls, text="导出 TXT / MD", command=save, kind="secondary").pack(side="left", padx=8)
    ui.ActionButton(controls, text="关闭", command=dialog.destroy, kind="ghost").pack(side="right")


def _parse_quick_url(window, engine_module) -> None:
    def show_result(preview, error):
        if preview is None:
            _show_parse_error(window, error or "解析失败。")
            return
        window._quick_preview = preview
        if hasattr(window, "_quick_caption_button"):
            window._quick_caption_button.state(["!disabled"] if preview.caption else ["disabled"])
        window._quick_title_var.set(preview.title[:140])
        meta = f"{preview.platform} · {_human_duration(preview.duration_seconds)}"
        if preview.collection_count > 1:
            meta += f" · {preview.collection_count} 个项目（当前先下载第 1 项）"
        window._quick_meta_var.set(meta)
        _sync_format_controls(window, preview)
        window._quick_preview_panel.pack(fill="x", pady=(10, 0))
        if preview.has_exact_formats:
            window._quick_download_button.state(["!disabled"])
            window._quick_state_var.set(_format_ready_message(window, preview))
        else:
            window._quick_download_button.state(["disabled"])
            window._quick_state_var.set(error)

    _start_quick_parse(window, engine_module, show_result)


def _refresh_quick_profiles(window, engine_module) -> None:
    profile_var = getattr(window, "_quick_profile_var", None)
    current_label = profile_var.get() if profile_var is not None else _AUTO_PROFILE_LABEL
    current_id = getattr(window, "_quick_profile_ids", {}).get(current_label, "")
    labels: dict[str, str] = {_AUTO_PROFILE_LABEL: ""}
    try:
        profiles = list_profiles(engine_module)
    except DownloadProfileError as exc:
        window._quick_state_var.set(f"Profiles 读取失败：{exc}")
        profiles = []
    for profile in profiles:
        name = _text(profile.get("name"), "Profile")
        profile_id = _text(profile.get("id"))
        label = name
        suffix = 2
        while label in labels:
            label = f"{name} ({suffix})"
            suffix += 1
        labels[label] = profile_id
    window._quick_profile_ids = labels
    window._quick_profile_combo.configure(values=tuple(labels))
    selected = next((label for label, pid in labels.items() if pid and pid == current_id), _AUTO_PROFILE_LABEL)
    window._quick_profile_var.set(selected)


def _paste_quick_url(window) -> None:
    try:
        value = _text(window.clipboard_get())
    except tk.TclError:
        value = ""
    if value:
        window._quick_url_var.set(value)
        if not _quick_actions_busy(window) and window._quick_preview is None:
            window._quick_state_var.set("链接已粘贴。点击“解析预览”后才会联网解析。")


def _build_quick_panel(window, engine_module) -> None:
    main = window.cancel_button.master.master
    first_child = main.winfo_children()[0] if main.winfo_children() else None
    panel = tk.Frame(main, bg=ui.PANEL_2, padx=14, pady=12, highlightthickness=1, highlightbackground=ui.BORDER_SOFT)
    if first_child is not None:
        panel.pack(fill="x", before=first_child, pady=(0, 14))
    else:
        panel.pack(fill="x", pady=(0, 14))
    window._quick_download_panel = panel

    head = tk.Frame(panel, bg=ui.PANEL_2)
    head.pack(fill="x")
    ui._label(head, "快速下载", size=10, weight="bold", bg=ui.PANEL_2).pack(side="left")
    ui._label(head, "粘贴 → 解析 → 选真实格式 → 下载", size=7, color=ui.SUBTLE, bg=ui.PANEL_2).pack(side="right")

    row = tk.Frame(panel, bg=ui.PANEL_2)
    row.pack(fill="x", pady=(9, 0))
    row.grid_columnconfigure(0, weight=1)
    window._quick_url_var = tk.StringVar()
    entry = tk.Entry(
        row,
        textvariable=window._quick_url_var,
        font=("Segoe UI", 9),
        bg=ui.BG,
        fg=ui.TEXT,
        insertbackground=ui.TEXT,
        relief="flat",
        bd=0,
        highlightthickness=1,
        highlightbackground=ui.BORDER,
        highlightcolor=ui.ACCENT,
    )
    entry.grid(row=0, column=0, sticky="ew", ipady=7)
    window._quick_url_entry = entry
    ui.ActionButton(row, text="粘贴", command=lambda: _paste_quick_url(window), kind="ghost", compact=True).grid(row=0, column=1, padx=(7, 0))
    window._quick_parse_button = ui.ActionButton(
        row,
        text="解析预览",
        command=lambda: _parse_quick_url(window, engine_module),
        kind="primary",
        compact=True,
    )
    window._quick_parse_button.grid(row=0, column=2, padx=(7, 0))
    entry.bind("<Return>", lambda _event: _parse_quick_url(window, engine_module))

    options = tk.Frame(panel, bg=ui.PANEL_2)
    options.pack(fill="x", pady=(8, 0))
    ui._label(options, "登录环境", size=7, color=ui.MUTED, bg=ui.PANEL_2).pack(side="left")
    window._quick_browser_var = tk.StringVar(value=_BROWSER_BY_KEY["none"])
    ttk.Combobox(
        options,
        textvariable=window._quick_browser_var,
        values=tuple(_BROWSER_LABELS),
        state="readonly",
        width=18,
        style="Galaxy.TCombobox",
    ).pack(side="left", padx=(7, 10))
    ui._label(options, "Profile", size=7, color=ui.MUTED, bg=ui.PANEL_2).pack(side="left", padx=(8, 0))
    window._quick_profile_var = tk.StringVar(value=_AUTO_PROFILE_LABEL)
    window._quick_profile_ids = {_AUTO_PROFILE_LABEL: ""}
    window._quick_profile_combo = ttk.Combobox(
        options,
        textvariable=window._quick_profile_var,
        values=(_AUTO_PROFILE_LABEL,),
        state="readonly",
        width=20,
        style="Galaxy.TCombobox",
    )
    window._quick_profile_combo.pack(side="left", padx=(7, 5))
    ui.ActionButton(
        options,
        text="刷新",
        command=lambda: _refresh_quick_profiles(window, engine_module),
        kind="ghost",
        compact=True,
    ).pack(side="left")
    ui._label(
        options,
        _QUICK_PROFILE_PRECEDENCE,
        size=7,
        color=ui.SUBTLE,
        bg=ui.PANEL_2,
    ).pack(side="left", padx=(8, 0))

    window._quick_state_var = tk.StringVar(value="粘贴链接后点击解析。普通启动和剪贴板读取不会自动联网。")
    ui._label(
        panel,
        variable=window._quick_state_var,
        size=7,
        color=ui.CYAN,
        bg=ui.PANEL_2,
        wraplength=650,
        justify="left",
    ).pack(anchor="w", pady=(7, 0))

    preview_panel = tk.Frame(panel, bg=ui.PANEL_3, padx=12, pady=10, highlightthickness=1, highlightbackground=ui.BORDER)
    window._quick_preview_panel = preview_panel
    window._quick_title_var = tk.StringVar()
    window._quick_meta_var = tk.StringVar()
    ui._label(preview_panel, variable=window._quick_title_var, size=10, weight="bold", bg=ui.PANEL_3, wraplength=620, justify="left").pack(anchor="w")
    ui._label(preview_panel, variable=window._quick_meta_var, size=7, color=ui.MUTED, bg=ui.PANEL_3).pack(anchor="w", pady=(3, 8))

    format_row = tk.Frame(preview_panel, bg=ui.PANEL_3)
    format_row.pack(fill="x")
    format_row.grid_columnconfigure(1, weight=1)
    format_row.grid_columnconfigure(3, weight=1)
    ui._label(format_row, "视频", size=7, color=ui.SUBTLE, bg=ui.PANEL_3).grid(row=0, column=0, sticky="w")
    window._quick_video_var = tk.StringVar()
    window._quick_video_combo = ttk.Combobox(format_row, textvariable=window._quick_video_var, state="disabled", style="Galaxy.TCombobox")
    window._quick_video_combo.grid(row=0, column=1, sticky="ew", padx=(6, 12))
    ui._label(format_row, "音频", size=7, color=ui.SUBTLE, bg=ui.PANEL_3).grid(row=0, column=2, sticky="w")
    window._quick_audio_var = tk.StringVar()
    window._quick_audio_combo = ttk.Combobox(format_row, textvariable=window._quick_audio_var, state="disabled", style="Galaxy.TCombobox")
    window._quick_audio_combo.grid(row=0, column=3, sticky="ew", padx=(6, 0))
    for combo in (window._quick_video_combo, window._quick_audio_combo):
        combo.bind("<<ComboboxSelected>>", lambda _event: _sync_selected_format_status(window), add="+")

    footer = tk.Frame(preview_panel, bg=ui.PANEL_3)
    footer.pack(fill="x", pady=(9, 0))
    ui._label(
        footer,
        "格式来自本机 yt-dlp 的真实 format_id；不会用临时 CDN URL 充当格式身份。",
        size=7,
        color=ui.SUBTLE,
        bg=ui.PANEL_3,
    ).pack(side="left")
    window._quick_download_button = ui.ActionButton(
        footer,
        text="下载所选格式",
        command=lambda: _submit_quick_download(window, engine_module),
        kind="primary",
        compact=True,
    )
    window._quick_download_button.pack(side="right")
    window._quick_download_button.state(["disabled"])

    window._quick_preview = None
    window._quick_format_binding = None
    _bind_quick_url_state(window)
    _refresh_quick_profiles(window, engine_module)


def install_desktop_quick_download(engine_module):
    window_cls = engine_module.EngineWindow
    if getattr(window_cls, "_galaxy_desktop_quick_download_installed", False):
        return window_cls

    register_after_build_ui_hook(
        window_cls,
        "desktop-quick-download",
        lambda window: _build_quick_panel(window, engine_module),
        order=40,
    )
    window_cls._galaxy_desktop_quick_download_installed = True
    return window_cls


def run_desktop_quick_download_self_test() -> None:
    result = {
        "success": True,
        "data": {
            "title": "Example",
            "platform": "youtube",
            "duration": 61,
            "formatCatalog": {
                "videoOptions": [
                    {
                        "id": "video:137",
                        "formatId": "137",
                        "label": "1080p · AVC · MP4",
                        "streamType": "video-only",
                        "height": 1080,
                    }
                ],
                "audioOptions": [
                    {
                        "id": "audio:251",
                        "formatId": "251",
                        "label": "160 kbps · OPUS · WEBM",
                        "streamType": "audio-only",
                        "audioBitrate": 160,
                    }
                ],
                "defaultVideoId": "video:137",
                "defaultAudioId": "audio:251",
            },
        },
    }
    preview = preview_from_parse_result("https://example.test/watch", result)
    payload = build_quick_download_payload(
        preview,
        selected_video_id="video:137",
        selected_audio_id="audio:251",
    )
    assert payload["videoFormatId"] == "137"
    assert payload["audioFormatId"] == "251"
    assert "downloadProfileId" not in payload
    profiled = build_quick_download_payload(
        preview,
        selected_video_id="video:137",
        selected_audio_id="audio:251",
        download_profile_id="a" * 32,
    )
    assert profiled["downloadProfileId"] == "a" * 32
    assert profiled["videoFormatId"] == "137"
    assert "downloadUrl" not in str(payload)
