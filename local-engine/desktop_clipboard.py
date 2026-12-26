from __future__ import annotations

import json
import re
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from urllib.parse import urlsplit

import desktop_ui as ui
from desktop_hooks import register_after_build_ui_hook, registered_after_build_ui_hooks
from runtime_storage import state_dir as runtime_state_dir

PREFERENCES_FILENAME = "desktop-features.json"
POLL_INTERVAL_MS = 900
MAX_CLIPBOARD_CHARS = 16_384
MAX_URL_CHARS = 4_096
_URL_RE = re.compile(r"https?://[^\s<>\"']+", re.IGNORECASE)

DEFAULT_DESKTOP_FEATURE_PREFERENCES: dict[str, bool] = {
    # Reading the clipboard is privacy-sensitive. Keep the feature disabled
    # until the user explicitly opts in; the choice is then persisted locally.
    "clipboardMonitorEnabled": False,
}


def _preferences_path(engine_module) -> Path:
    target = runtime_state_dir(engine_module)
    target.mkdir(parents=True, exist_ok=True)
    return target / PREFERENCES_FILENAME


def clean_desktop_feature_preferences(value: object) -> dict[str, bool]:
    raw = value if isinstance(value, dict) else {}
    return {
        "clipboardMonitorEnabled": bool(raw.get("clipboardMonitorEnabled", False)),
    }


def load_desktop_feature_preferences(engine_module) -> dict[str, bool]:
    try:
        raw = json.loads(_preferences_path(engine_module).read_text(encoding="utf-8"))
    except (OSError, TypeError, ValueError):
        return dict(DEFAULT_DESKTOP_FEATURE_PREFERENCES)
    return clean_desktop_feature_preferences(raw)


def save_desktop_feature_preferences(engine_module, preferences: dict[str, Any]) -> dict[str, bool]:
    cleaned = clean_desktop_feature_preferences(preferences)
    path = _preferences_path(engine_module)
    temporary = path.with_suffix(".tmp")
    try:
        temporary.write_text(json.dumps(cleaned, ensure_ascii=False, indent=2), encoding="utf-8")
        temporary.replace(path)
    except OSError:
        try:
            temporary.unlink()
        except OSError:
            pass
        raise
    return cleaned


def extract_clipboard_http_url(value: object) -> str | None:
    """Return the first syntactically valid HTTP(S) URL without network access.

    Clipboard monitoring must never perform DNS lookups or media parsing on its
    own. The normal Galaxy public-URL validator remains the final boundary when
    the user explicitly requests a preview.
    """
    text = str(value or "")
    if not text or len(text) > MAX_CLIPBOARD_CHARS:
        return None
    match = _URL_RE.search(text)
    if match is None:
        return None
    candidate = match.group(0).rstrip(".,;:!?)]}\"")
    if not candidate or len(candidate) > MAX_URL_CHARS:
        return None
    try:
        parsed = urlsplit(candidate)
    except ValueError:
        return None
    if parsed.scheme.lower() not in {"http", "https"} or not parsed.hostname:
        return None
    if parsed.username is not None or parsed.password is not None:
        return None
    return candidate


def _host_label(value: str) -> str:
    try:
        return str(urlsplit(value).hostname or "链接")[:80]
    except ValueError:
        return "链接"


def _set_detection_state(window, text: str, *, candidate: str | None = None) -> None:
    window._clipboard_candidate = candidate
    status = getattr(window, "_clipboard_status_var", None)
    if status is not None:
        status.set(text[:220])
    button = getattr(window, "_clipboard_preview_button", None)
    if button is not None:
        if candidate:
            button.state(["!disabled"])
        else:
            button.state(["disabled"])


def _persist_enabled(window, engine_module, enabled: bool) -> None:
    window._clipboard_monitor_enabled = bool(enabled)
    try:
        save_desktop_feature_preferences(
            engine_module,
            {"clipboardMonitorEnabled": bool(enabled)},
        )
    except OSError:
        # Monitoring can still work for this session even if persistence fails.
        pass


def _next_poll_generation(window) -> int:
    generation = int(getattr(window, "_clipboard_poll_generation", 0)) + 1
    window._clipboard_poll_generation = generation
    return generation


def _toggle_monitor(window, engine_module) -> None:
    enabled = bool(window._clipboard_monitor_var.get())
    _persist_enabled(window, engine_module, enabled)
    window._clipboard_last_text = None
    generation = _next_poll_generation(window)
    if enabled:
        _set_detection_state(
            window,
            "剪贴板监听已开启：只识别 HTTP(S) 链接，不会自动联网解析。",
        )
        _poll_clipboard(window, engine_module, generation)
    else:
        _set_detection_state(window, "剪贴板监听已关闭，不会读取剪贴板。")


def _poll_clipboard(window, engine_module, generation: int) -> None:
    if generation != int(getattr(window, "_clipboard_poll_generation", 0)):
        return
    if not bool(getattr(window, "_clipboard_monitor_enabled", False)):
        return

    try:
        raw = window.clipboard_get()
    except Exception:
        raw = ""
    text = str(raw or "")
    if text != getattr(window, "_clipboard_last_text", None):
        window._clipboard_last_text = text
        candidate = extract_clipboard_http_url(text)
        current = ""
        url_var = getattr(window, "_quick_url_var", None)
        if url_var is not None:
            try:
                current = str(url_var.get() or "").strip()
            except Exception:
                current = ""
        if candidate and candidate != current:
            _set_detection_state(
                window,
                f"检测到 {_host_label(candidate)} 链接。点击“预览剪贴板链接”后才会联网。",
                candidate=candidate,
            )
        elif candidate and candidate == current:
            _set_detection_state(window, "剪贴板中的链接已经在下载工作台中。")
        else:
            _set_detection_state(window, "正在监听剪贴板，尚未发现 HTTP(S) 媒体链接。")
    try:
        window.after(
            POLL_INTERVAL_MS,
            lambda: _poll_clipboard(window, engine_module, generation),
        )
    except Exception:
        pass


def _preview_clipboard_candidate(window, engine_module) -> None:
    candidate = str(getattr(window, "_clipboard_candidate", "") or "").strip()
    if not candidate:
        return
    url_var = getattr(window, "_quick_url_var", None)
    if url_var is None:
        return
    url_var.set(candidate)
    if getattr(window, "_quick_submitting", False) or getattr(window, "_quick_original_images_busy", False):
        _set_detection_state(window, "已送入下载工作台；上一任务提交结束后可点击解析。")
    else:
        _set_detection_state(window, "已送入下载工作台，正在解析预览…")
    # Import lazily to avoid a module-cycle during workbench registration.
    import desktop_download_workbench as workbench

    workbench._parse_quick_url_async(window, engine_module)


def _install_clipboard_controls(window, engine_module) -> None:
    panel = getattr(window, "_quick_download_panel", None)
    if panel is None:
        return

    preferences = load_desktop_feature_preferences(engine_module)
    enabled = bool(preferences["clipboardMonitorEnabled"])
    window._clipboard_monitor_enabled = enabled
    window._clipboard_last_text = None
    window._clipboard_candidate = None
    window._clipboard_poll_generation = 0
    window._clipboard_monitor_var = ui.tk.BooleanVar(value=enabled)
    window._clipboard_status_var = ui.tk.StringVar(
        value=(
            "剪贴板监听已开启：只识别链接，不会自动联网解析。"
            if enabled
            else "剪贴板监听已关闭，不会读取剪贴板。"
        )
    )

    row = ui.tk.Frame(panel, bg=ui.PANEL_2)
    row.pack(fill="x", pady=(8, 0))
    # Use a theme-specific checkbox on the existing graphite panel,
    # preserving its variable, command and native keyboard semantics.
    from desktop_design_tokens import font, target_padding
    from tkinter import font as tkfont
    checkbox_font = font("body_sm")
    line_height = int(tkfont.Font(master=row, font=checkbox_font).metrics("linespace"))
    checkbox_style = "Galaxy.Clipboard.TCheckbutton"
    style = ui.ttk.Style(row)
    padding = target_padding(line_height, compact=True)
    style.configure(checkbox_style, font=checkbox_font, background=ui.PANEL_2,
                    foreground=ui.TEXT, indicatorcolor=ui.PANEL_3,
                    lightcolor=ui.BORDER, darkcolor=ui.BORDER, bordercolor=ui.BORDER,
                    padding=(8, padding))
    style.map(checkbox_style, background=[("active", ui.PANEL_3)],
              foreground=[("disabled", ui.SUBTLE)],
              indicatorcolor=[("selected", ui.ACCENT), ("disabled", ui.PANEL_2)],
              bordercolor=[("focus", ui.FOCUS)])
    # Clam's built-in indicator paints a white rectangle even when its
    # indicatorcolor lookup says otherwise. A small DPI-scaled image element
    # makes the actual selected/unselected visual agree with the palette;
    # the widget remains a native ttk.Checkbutton with its original command.
    scale = max(1.0, float(row.tk.call("tk", "scaling")) / (96.0 / 72.0))
    side = max(16, round(16 * scale))
    edge = max(1, round(scale))
    gap = max(5, round(5 * scale))

    def indicator(selected: bool = False, disabled: bool = False):
        icon = ui.tk.PhotoImage(master=row, width=side + gap, height=side)
        border = ui.SUBTLE if not disabled else ui.BORDER
        fill = ui.ACCENT if selected else ui.PANEL_3
        icon.put(border, to=(0, 0, side, side))
        icon.put(fill, to=(edge, edge, side - edge, side - edge))
        if selected:
            # Two short diagonal segments, rendered at device scale.
            size = side - 2 * edge
            points = ((0.18, 0.50), (0.41, 0.73), (0.83, 0.25))
            for (x0, y0), (x1, y1) in zip(points, points[1:]):
                for step in range(size + 1):
                    t = step / size
                    x = edge + round((x0 + (x1 - x0) * t) * size)
                    y = edge + round((y0 + (y1 - y0) * t) * size)
                    icon.put(ui.COLOR["checkmark"], to=(x, y, min(side, x + edge + 1), min(side, y + edge + 1)))
        return icon

    images = (indicator(), indicator(selected=True), indicator(disabled=True))
    window._clipboard_indicator_images = images
    element = "Galaxy.Clipboard.indicator"
    if element not in style.element_names():
        style.element_create(element, "image", images[0], ("disabled", images[2]),
                             ("selected", images[1]), sticky="")
    style.layout(checkbox_style, [
        ("Checkbutton.padding", {"sticky": "nswe", "children": [
            (element, {"side": "left", "sticky": ""}),
            ("Checkbutton.focus", {"side": "left", "sticky": "w", "children": [
                ("Checkbutton.label", {"sticky": "nswe"})]}),
        ]}),
    ])
    check = ui.ttk.Checkbutton(
        row,
        style=checkbox_style,
        text="监听剪贴板",
        variable=window._clipboard_monitor_var,
        command=lambda: _toggle_monitor(window, engine_module),
    )
    hint = ui._label(
        row,
        variable=window._clipboard_status_var,
        size="body_sm",
        color=ui.SUBTLE,
        bg=ui.PANEL_2,
        wraplength=440,
        justify="left",
        anchor="w",
    )
    preview = ui.ActionButton(
        row,
        text="预览剪贴板链接",
        command=lambda: _preview_clipboard_candidate(window, engine_module),
        kind="ghost",
        compact=True,
    )
    window._clipboard_preview_button = preview
    layout = None

    def reflow(event=None):
        nonlocal layout
        width = event.width if event is not None else row.winfo_width()
        if width <= 1:
            return
        # Wide layout uses 10px + 8px of hint margins. Reserve the actual
        # margins, then its native label padding, rather than clipping the
        # final glyph on DPI-scaled widths near the layout threshold.
        controls_width = check.winfo_reqwidth() + preview.winfo_reqwidth() + 18
        # Give the status copy its own row when the DPI/viewport cannot fit
        # all three controls. Never shrink the preview action into ellipsis.
        mode = "wide" if width >= controls_width + 150 else "compact" if width >= controls_width else "stack"
        if mode != layout:
            layout = mode
            for column in range(3):
                row.grid_columnconfigure(column, weight=0)
            if mode == "wide":
                row.grid_columnconfigure(1, weight=1)
                check.grid(row=0, column=0, sticky="w")
                hint.grid(row=0, column=1, sticky="ew", padx=(10, 8), pady=0, columnspan=1)
                preview.grid(row=0, column=2, sticky="e", padx=0, pady=0, columnspan=1)
            elif mode == "compact":
                row.grid_columnconfigure(0, weight=1)
                check.grid(row=0, column=0, sticky="w")
                preview.grid(row=0, column=1, sticky="e", padx=(8, 0), pady=0, columnspan=1)
                hint.grid(row=1, column=0, sticky="ew", padx=0, pady=(4, 0), columnspan=2)
            else:
                row.grid_columnconfigure(0, weight=1)
                check.grid(row=0, column=0, sticky="w")
                hint.grid(row=1, column=0, sticky="ew", padx=0, pady=(4, 0), columnspan=1)
                preview.grid(row=2, column=0, sticky="ew", padx=0, pady=(4, 0), columnspan=1)
        wrap = max(40, width - controls_width - 4) if mode == "wide" else max(40, width - 4)
        if int(hint.cget("wraplength")) != wrap:
            hint.configure(wraplength=wrap)

    check.grid(row=0, column=0, sticky="w")
    hint.grid(row=1, column=0, sticky="ew", columnspan=2)
    preview.grid(row=0, column=1, sticky="e", padx=(8, 0))
    row.grid_columnconfigure(0, weight=1)
    row.bind("<Configure>", reflow, add="+")
    row.after_idle(reflow)
    window._clipboard_preview_button.state(["disabled"])

    if enabled:
        generation = _next_poll_generation(window)
        try:
            window.after(250, lambda: _poll_clipboard(window, engine_module, generation))
        except Exception:
            pass


def install_desktop_clipboard_monitor(engine_module):
    window_cls = engine_module.EngineWindow
    if getattr(window_cls, "_galaxy_desktop_clipboard_monitor_installed", False):
        return window_cls

    register_after_build_ui_hook(
        window_cls,
        "desktop-clipboard-monitor",
        lambda window: _install_clipboard_controls(window, engine_module),
        order=50,
    )

    original_bridge_status = window_cls.bridge_status

    def bridge_status(window) -> dict[str, Any]:
        payload = original_bridge_status(window)
        payload["clipboardMonitorAvailable"] = True
        payload["clipboardMonitorEnabled"] = bool(
            getattr(window, "_clipboard_monitor_enabled", False)
        )
        return payload

    window_cls.bridge_status = bridge_status
    window_cls._galaxy_desktop_clipboard_monitor_installed = True
    engine_module._galaxy_desktop_clipboard_monitor_installed = True
    return window_cls


def run_desktop_clipboard_monitor_self_test() -> None:
    assert extract_clipboard_http_url("https://example.test/watch") == "https://example.test/watch"
    assert extract_clipboard_http_url("copy https://example.test/v.mp4).") == "https://example.test/v.mp4"
    assert extract_clipboard_http_url("ftp://example.test/file") is None
    assert extract_clipboard_http_url("https://user:pass@example.test/private") is None
    assert extract_clipboard_http_url("not a link") is None
    assert clean_desktop_feature_preferences({"clipboardMonitorEnabled": 1}) == {
        "clipboardMonitorEnabled": True,
    }

    import tempfile

    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)

        class Engine:
            @staticmethod
            def app_dir() -> Path:
                return root

            @staticmethod
            def state_dir() -> Path:
                return root / "state"

        assert load_desktop_feature_preferences(Engine) == DEFAULT_DESKTOP_FEATURE_PREFERENCES
        saved = save_desktop_feature_preferences(Engine, {"clipboardMonitorEnabled": True})
        assert saved["clipboardMonitorEnabled"] is True
        assert load_desktop_feature_preferences(Engine)["clipboardMonitorEnabled"] is True

    class Window:
        @staticmethod
        def bridge_status(_window=None):
            return {}

    engine = SimpleNamespace(EngineWindow=Window)
    install_desktop_clipboard_monitor(engine)
    assert "desktop-clipboard-monitor" in registered_after_build_ui_hooks(Window)
    assert Window._galaxy_desktop_clipboard_monitor_installed is True
