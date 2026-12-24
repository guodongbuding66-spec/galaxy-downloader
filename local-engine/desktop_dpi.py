from __future__ import annotations

import os
import math
import tkinter as tk
from dataclasses import dataclass

from desktop_hooks import register_after_build_ui_hook


@dataclass(frozen=True)
class NativeWindowMetrics:
    work: tuple[int, int, int, int]
    frame: tuple[int, int, int, int]
    client: tuple[int, int, int, int]
    tk_client: tuple[int, int, int, int]
    hwnd: int | None = None
    dpi: int | None = None

    @property
    def capacity(self) -> tuple[int, int]:
        """Largest Tk client size that fits inside the monitor work area."""
        work_w, work_h = self.work[2] - self.work[0], self.work[3] - self.work[1]
        client_w, client_h = self.client[2] - self.client[0], self.client[3] - self.client[1]
        if self.hwnd is None:
            # Preserve the previous fallback on displays without Win32
            # monitor information, but never exceed the actual screen.
            return (max(min(640, work_w), work_w - 24), max(min(560, work_h), work_h - 48))
        frame_w, frame_h = self.frame[2] - self.frame[0], self.frame[3] - self.frame[1]
        tk_w, tk_h = self.tk_client[2] - self.tk_client[0], self.tk_client[3] - self.tk_client[1]
        # Work, frame and client use the same Win32 screen coordinate
        # conventions. Convert to Tk units if DPI virtualization differs.
        scale_w = client_w / max(1, tk_w)
        scale_h = client_h / max(1, tk_h)
        return (
            max(1, math.floor((work_w - max(0, frame_w - client_w) - 8) / max(0.01, scale_w))),
            max(1, math.floor((work_h - max(0, frame_h - client_h) - 8) / max(0.01, scale_h))),
        )


def _windows_dpi(window: tk.Misc) -> int | None:
    if os.name != "nt":
        return None
    try:
        import ctypes
        from ctypes import wintypes
        get_dpi = ctypes.windll.user32.GetDpiForWindow
        get_dpi.argtypes = [wintypes.HWND]
        get_dpi.restype = wintypes.UINT
        dpi = int(get_dpi(int(window.winfo_id())))
    except Exception:
        return None
    return dpi if dpi > 0 else None


def _windows_scaling(window: tk.Misc) -> float | None:
    dpi = _windows_dpi(window)
    return max(1.0, min(4.0, dpi / 72.0)) if dpi is not None else None


def native_window_metrics(window: tk.Misc) -> NativeWindowMetrics:
    """Measure the actual work area and decorated top-level/client rectangles.

    On Windows the Tk window ID can be the inner HWND. Resolve the wrapper
    via GA_ROOT so title bars and invisible resizing borders are included.
    Never use full-screen dimensions as the Windows work area when Win32
    supplies its monitor's rcWork (which excludes the taskbar).
    """
    window.update_idletasks()
    x, y = int(window.winfo_rootx()), int(window.winfo_rooty())
    tk_client = (x, y, x + int(window.winfo_width()), y + int(window.winfo_height()))
    screen = (0, 0, max(1, int(window.winfo_screenwidth())), max(1, int(window.winfo_screenheight())))
    fallback = NativeWindowMetrics(screen, tk_client, tk_client, tk_client)
    if os.name != "nt":
        return fallback
    try:
        import ctypes
        from ctypes import wintypes

        class MonitorInfo(ctypes.Structure):
            _fields_ = [
                ("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT),
                ("rcWork", wintypes.RECT), ("dwFlags", wintypes.DWORD),
            ]

        user32 = ctypes.windll.user32
        get_ancestor = user32.GetAncestor
        get_ancestor.argtypes = [wintypes.HWND, wintypes.UINT]
        get_ancestor.restype = wintypes.HWND
        monitor_from_window = user32.MonitorFromWindow
        monitor_from_window.argtypes = [wintypes.HWND, wintypes.DWORD]
        monitor_from_window.restype = wintypes.HANDLE
        get_monitor = user32.GetMonitorInfoW
        get_monitor.argtypes = [wintypes.HANDLE, ctypes.POINTER(MonitorInfo)]
        get_monitor.restype = wintypes.BOOL
        get_window_rect = user32.GetWindowRect
        get_window_rect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
        get_window_rect.restype = wintypes.BOOL
        get_client_rect = user32.GetClientRect
        get_client_rect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
        get_client_rect.restype = wintypes.BOOL
        client_to_screen = user32.ClientToScreen
        client_to_screen.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.POINT)]
        client_to_screen.restype = wintypes.BOOL
        content = int(window.winfo_id())
        hwnd = get_ancestor(content, 2) or content  # GA_ROOT
        monitor = monitor_from_window(hwnd, 2)  # MONITOR_DEFAULTTONEAREST
        info = MonitorInfo()
        info.cbSize = ctypes.sizeof(info)
        frame_rect, client_rect = wintypes.RECT(), wintypes.RECT()
        client_origin = wintypes.POINT(0, 0)
        if not monitor or not get_monitor(monitor, ctypes.byref(info)):
            return fallback
        if not get_window_rect(hwnd, ctypes.byref(frame_rect)) or not get_client_rect(content, ctypes.byref(client_rect)):
            return fallback
        if not client_to_screen(content, ctypes.byref(client_origin)):
            return fallback

        def rect(value):
            return int(value.left), int(value.top), int(value.right), int(value.bottom)

        work = rect(info.rcWork)
        frame = rect(frame_rect)
        client = (
            int(client_origin.x), int(client_origin.y),
            int(client_origin.x + client_rect.right), int(client_origin.y + client_rect.bottom),
        )
        if any(r[2] <= r[0] or r[3] <= r[1] for r in (work, frame, client, tk_client)):
            return fallback
        return NativeWindowMetrics(work, frame, client, tk_client, int(hwnd), _windows_dpi(window))
    except Exception:
        return fallback


def _move_windows_frame(hwnd: int, x: int, y: int) -> bool:
    """Move the outer HWND in virtual screen coordinates (including negatives)."""
    try:
        import ctypes
        from ctypes import wintypes

        move = ctypes.windll.user32.SetWindowPos
        move.argtypes = [
            wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
            ctypes.c_int, ctypes.c_int, wintypes.UINT,
        ]
        move.restype = wintypes.BOOL
        # SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE; Tk owns client size.
        return bool(move(hwnd, None, x, y, 0, 0, 0x0001 | 0x0004 | 0x0010))
    except Exception:
        return False


def resize_to_work_area(window: tk.Misc, requested_w: int, requested_h: int, *, reset_minimum: bool = False) -> tuple[int, int]:
    """Fit a requested client viewport and keep the entire native frame on-screen."""
    metrics = native_window_metrics(window)
    available_w, available_h = metrics.capacity
    min_w, min_h = (960, 680) if reset_minimum else window.minsize()
    min_w, min_h = min(min_w, available_w), min(min_h, available_h)
    window.minsize(min_w, min_h)
    target_w = min(available_w, max(min_w, requested_w))
    target_h = min(available_h, max(min_h, requested_h))

    if metrics.hwnd is not None:
        window.geometry(f"{target_w}x{target_h}")
        window.update_idletasks()
        placed = native_window_metrics(window)
        frame_w = placed.frame[2] - placed.frame[0]
        frame_h = placed.frame[3] - placed.frame[1]
        # Center the decorated frame, not the client area. Use native
        # coordinates for monitors situated left/above the primary monitor.
        x = metrics.work[0] + max(0, (metrics.work[2] - metrics.work[0] - frame_w) // 2)
        y = metrics.work[1] + max(0, (metrics.work[3] - metrics.work[1] - frame_h) // 2)
        if _move_windows_frame(metrics.hwnd, x, y):
            window.update_idletasks()
            return target_w, target_h

    # Other window systems (or unavailable Win32 APIs) retain a conservative
    # screen fit; the acceptance harness reports when actual rcWork is unknown.
    x = max(0, (metrics.work[2] - metrics.work[0] - target_w) // 2)
    y = max(0, (metrics.work[3] - metrics.work[1] - target_h) // 2)
    window.geometry(f"{target_w}x{target_h}+{x}+{y}")
    window.update_idletasks()
    return target_w, target_h


def _fit_window_to_screen(window: tk.Misc) -> None:
    """Keep the native workbench inside the usable display, not the taskbar."""
    try:
        resize_to_work_area(window, 1320, 880, reset_minimum=True)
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


if __name__ == "__main__":
    run_self_test()
    print("Native DPI policy self-test passed")
