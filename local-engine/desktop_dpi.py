from __future__ import annotations

import os
import tkinter as tk

from desktop_hooks import register_after_build_ui_hook


def _windows_scaling(window: tk.Misc) -> float | None:
    if os.name != "nt":
        return None
    try:
        import ctypes
        hwnd = int(window.winfo_id())
        dpi = int(ctypes.windll.user32.GetDpiForWindow(hwnd))
    except Exception:
        return None
    if dpi <= 0:
        return None
    return max(1.0, min(4.0, dpi / 72.0))


def _work_area(window: tk.Misc) -> tuple[int, int, int, int, int, int]:
    """Actual work rectangle and native non-client overhead, in Tk pixels.

    X11's reported screen is authoritative in the absence of a platform
    desktop work-area API. On Windows, use the current monitor's work area
    instead of assuming its entire screen is available behind the taskbar.
    """
    screen = (0, 0, int(window.winfo_screenwidth()), int(window.winfo_screenheight()), 0, 0)
    if os.name != "nt":
        return screen
    try:
        import ctypes
        from ctypes import wintypes

        class MonitorInfo(ctypes.Structure):
            _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT),
                        ("rcWork", wintypes.RECT), ("dwFlags", wintypes.DWORD)]

        user32 = ctypes.windll.user32
        user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
        user32.GetAncestor.restype = wintypes.HWND
        user32.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
        user32.MonitorFromWindow.restype = wintypes.HANDLE
        user32.GetMonitorInfoW.argtypes = [wintypes.HANDLE, ctypes.POINTER(MonitorInfo)]
        user32.GetMonitorInfoW.restype = wintypes.BOOL
        hwnd = user32.GetAncestor(window.winfo_id(), 2) or window.winfo_id()
        monitor = user32.MonitorFromWindow(hwnd, 2)
        info = MonitorInfo()
        info.cbSize = ctypes.sizeof(MonitorInfo)
        if not monitor or not user32.GetMonitorInfoW(monitor, ctypes.byref(info)):
            return screen
        work = info.rcWork
        frame, client = wintypes.RECT(), wintypes.RECT()
        user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
        user32.GetWindowRect.restype = wintypes.BOOL
        user32.GetClientRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
        user32.GetClientRect.restype = wintypes.BOOL
        chrome_w, chrome_h = 0, 0
        if user32.GetWindowRect(hwnd, ctypes.byref(frame)) and user32.GetClientRect(hwnd, ctypes.byref(client)):
            chrome_w = max(0, frame.right - frame.left - (client.right - client.left))
            chrome_h = max(0, frame.bottom - frame.top - (client.bottom - client.top))
        width, height = work.right - work.left, work.bottom - work.top
        if width > chrome_w and height > chrome_h:
            return work.left, work.top, width, height, chrome_w, chrome_h
    except (AttributeError, OSError, ValueError, tk.TclError):
        pass
    return screen


def _fit_geometry(area: tuple[int, int, int, int, int, int]) -> tuple[int, int, int, int, int, int]:
    left, top, width, height, chrome_w, chrome_h = area
    client_w, client_h = max(1, width - chrome_w), max(1, height - chrome_h)
    # Comfort margins and original desktop targets are preserved when
    # available. A minimum must never invent pixels beyond the real area.
    available_w = min(client_w, max(640, client_w - 24))
    available_h = min(client_h, max(560, client_h - 48))
    target_w, target_h = min(1320, available_w), min(880, available_h)
    min_w, min_h = min(960, target_w), min(680, target_h)
    x = left + max(0, (width - target_w - chrome_w) // 2)
    y = top + max(0, (height - target_h - chrome_h) // 2)
    return target_w, target_h, min_w, min_h, x, y


def _fit_window_to_screen(window: tk.Misc) -> None:
    """Keep the native workbench entirely inside its real work area."""
    try:
        target_w, target_h, min_w, min_h, x, y = _fit_geometry(_work_area(window))
        window.minsize(min_w, min_h)
        window.geometry(f"{target_w}x{target_h}+{x}+{y}")
        window.update_idletasks()
    except tk.TclError:
        return


def _responsive_header(window: tk.Misc) -> None:
    """Wrap the secondary toolbar under the brand when width is constrained.

    Several optional desktop modules append actions beside “复制诊断”. Keeping
    all of them on the same row as the brand clipped the right-most buttons on
    1000–1100px work areas. Re-flowing the existing native controls preserves
    every command and keyboard target without creating a second toolbar API.
    """
    copy_button = getattr(window, "_copy_diag_button", None)
    if copy_button is None:
        return
    try:
        actions = copy_button.master
        header = actions.master
        siblings = [child for child in header.winfo_children() if child is not actions]
        identity = siblings[0] if siblings else None
        width = int(window.winfo_width())
        if width <= 1160 and identity is not None:
            actions.pack_forget()
            identity.pack_forget()
            identity.pack(side="top", fill="x", anchor="w")
            actions.pack(side="top", fill="x", anchor="w", pady=(12, 0))
        elif identity is not None:
            actions.pack_forget()
            identity.pack_forget()
            identity.pack(side="left", fill="x", expand=True)
            actions.pack(side="right", anchor="center")
        window.update_idletasks()
    except tk.TclError:
        return


def _polish_compact_controls(window: tk.Misc) -> None:
    """Remove small-screen text clipping without changing feature behavior."""
    gallery = getattr(window, "_gallery_dl_fallback_button", None)
    if gallery is not None:
        try:
            gallery.configure(text="gallery-dl")
        except tk.TclError:
            pass

    # The former all-caps LOCAL chip was visually louder than its importance.
    # Keep the local-only cue, but in normal sentence-style UI copy.
    panel = getattr(window, "_quick_download_panel", None)
    if panel is None:
        return

    def visit(widget: tk.Misc) -> None:
        try:
            if widget.winfo_class() == "Label" and str(widget.cget("text")) == "LOCAL":
                widget.configure(text="本机")
            for child in widget.winfo_children():
                visit(child)
        except tk.TclError:
            return

    visit(panel)


def apply_native_dpi(window: tk.Misc) -> None:
    """Respect Windows DPI, fit the window, then adapt the native layout."""
    scaling = _windows_scaling(window)
    if scaling is not None:
        try:
            window.tk.call("tk", "scaling", scaling)
            window.update_idletasks()
        except tk.TclError:
            pass
    _fit_window_to_screen(window)
    _responsive_header(window)
    _polish_compact_controls(window)


def install_native_dpi_policy(engine_module):
    window_cls = engine_module.EngineWindow
    if getattr(window_cls, "_galaxy_native_dpi_installed", False):
        return window_cls
    register_after_build_ui_hook(window_cls, "native-dpi", apply_native_dpi, order=1000)
    window_cls._galaxy_native_dpi_installed = True
    return window_cls


def run_self_test() -> None:
    assert callable(apply_native_dpi)
    assert callable(_fit_window_to_screen)
    assert callable(_responsive_header)
    assert callable(_polish_compact_controls)
    assert callable(install_native_dpi_policy)
    assert _fit_geometry((0, 0, 640, 480, 0, 0)) == (640, 480, 640, 480, 0, 0)
    assert _fit_geometry((0, 0, 640, 720, 0, 0)) == (640, 672, 640, 672, 0, 24)
    for area in ((0, 0, 1920, 1080, 0, 0), (0, 30, 640, 450, 16, 48),
                 (-1920, 36, 1920, 1000, 18, 50)):
        left, top, w, h, chrome_w, chrome_h = area
        tw, th, mw, mh, x, y = _fit_geometry(area)
        assert 0 < mw <= tw and 0 < mh <= th
        assert left <= x and top <= y and x + tw + chrome_w <= left + w and y + th + chrome_h <= top + h


if __name__ == "__main__":
    run_self_test()
    print("Native DPI policy self-test passed")
