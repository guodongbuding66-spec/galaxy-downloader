"""Native Tk acceptance: every workbench action must be fully reachable.

A canvas window remains mapped when its contents have scrolled out of view.
Mapping is used only to identify a layout state, not as a visibility test.
Run with a real Tk display. This harness never runs download/update commands.
"""
from __future__ import annotations

import argparse
import os
import sys
import time
import tkinter as tk
import tkinter.font as tkfont
from pathlib import Path
from tkinter import ttk

ROOT = Path(__file__).resolve().parents[1]


def rect(widget):
    x, y = widget.winfo_rootx(), widget.winfo_rooty()
    return x, y, x + widget.winfo_width(), y + widget.winfo_height()


def contains(outer, inner):
    return outer[0] <= inner[0] <= inner[2] <= outer[2] and outer[1] <= inner[1] <= inner[3] <= outer[3]


def native_hit_report(app, x, y):
    """Distinguish OS/taskbar coverage from a different widget inside Tk."""
    from desktop_dpi import native_window_metrics
    metrics = native_window_metrics(app)
    report = f"work={metrics.work} frame={metrics.frame} client={metrics.client} Tk={metrics.tk_client} DPI={metrics.dpi}"
    if metrics.hwnd is None:
        return report
    try:
        import ctypes
        from ctypes import wintypes
        user32 = ctypes.windll.user32
        hit_at = user32.WindowFromPoint
        hit_at.argtypes = [wintypes.POINT]
        hit_at.restype = wintypes.HWND
        ancestor = user32.GetAncestor
        ancestor.argtypes = [wintypes.HWND, wintypes.UINT]
        ancestor.restype = wintypes.HWND
        get_class = user32.GetClassNameW
        get_class.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
        get_class.restype = ctypes.c_int
        tw = max(1, metrics.tk_client[2] - metrics.tk_client[0])
        th = max(1, metrics.tk_client[3] - metrics.tk_client[1])
        px = round(metrics.client[0] + (x - metrics.tk_client[0]) * (metrics.client[2] - metrics.client[0]) / tw)
        py = round(metrics.client[1] + (y - metrics.tk_client[1]) * (metrics.client[3] - metrics.client[1]) / th)
        hit = hit_at(wintypes.POINT(px, py))
        name = ctypes.create_unicode_buffer(256)
        if hit:
            get_class(hit, name, len(name))
        same_window = bool(hit and (ancestor(hit, 2) or hit) == metrics.hwnd)
        return report + f" Win32 point={(px, py)} hit-class={name.value!r} same-window={same_window}"
    except Exception as exc:
        return report + f" Win32 hit unavailable ({type(exc).__name__})"


def assert_work_area(app, label, requested=None, target=None):
    """Report real dimensions and fail if the decorated client is outside the usable monitor."""
    from desktop_dpi import native_window_metrics
    metrics = native_window_metrics(app)
    actual = (app.winfo_width(), app.winfo_height())
    print(f"{label}: screen={(app.winfo_screenwidth(), app.winfo_screenheight())} "
          f"work={metrics.work} frame={metrics.frame} client={metrics.client} "
          f"Tk={metrics.tk_client} DPI={metrics.dpi} Tk scaling={app.tk.call('tk', 'scaling')} "
          f"requested={requested} target={target} actual={actual}", flush=True)
    if os.name == "nt" and metrics.hwnd is None:
        raise RuntimeError(f"Could not verify the actual Windows work area for {label}")
    if not contains(metrics.work, metrics.frame) or not contains(metrics.work, metrics.client):
        raise RuntimeError(f"Native window extends beyond the work area in {label}: {metrics}")
    if target is not None and actual != target:
        raise RuntimeError(f"Viewport is not the requested work-area-constrained size: {actual} != {target}")
    if requested is not None and requested != actual:
        print(f"{label}: full requested viewport unavailable on this monitor; testing actual {actual} without relaxing any action checks", flush=True)
    return actual


def set_test_viewport(app, requested, label):
    from desktop_dpi import resize_to_work_area
    target = resize_to_work_area(app, *requested)
    app.update_idletasks()
    app.update()
    time.sleep(0.15)
    app.update()
    return assert_work_area(app, label, requested, target)


def scroll_target(origin, size, viewport_size, region_start, region_end):
    """Center an action in its vertical viewport, clamped to the scroll range."""
    span = region_end - region_start
    if span <= viewport_size:
        return 0.0
    max_offset = span - viewport_size
    return min(max_offset, max(0, origin + size / 2 - viewport_size / 2 - region_start)) / span


def descendants(parent):
    # A canvas child can be offscreen and not viewable, yet still managed.
    # Exclude intentionally hidden states (e.g. collapsed panel/preview).
    for child in parent.winfo_children():
        if child.winfo_toplevel() is not parent.winfo_toplevel() or not child.winfo_manager():
            continue
        yield child
        yield from descendants(child)


def ancestors(widget):
    widget = widget.master
    while widget is not None:
        yield widget
        widget = widget.master


def scrollbars(canvas):
    for child in canvas.master.winfo_children():
        if isinstance(child, ttk.Scrollbar) and str(child.cget("orient")) == "vertical":
            yield child


def scroll_to(app, canvas, fraction):
    bars = list(scrollbars(canvas))
    if len(bars) != 1:
        raise RuntimeError(f"Expected one usable scrollbar for {canvas}, got {len(bars)}")
    bar = bars[0]
    if not bar.winfo_ismapped() or not contains(rect(app), rect(bar)):
        raise RuntimeError(f"Scrollbar is not usable: {bar}")
    command = str(bar.cget("command"))
    if not command:
        raise RuntimeError(f"Scrollbar is disconnected: {bar}")
    # Invoke the actual Tcl command used by the visible scrollbar, not a
    # test-only canvas.yview override. Confirm the thumb follows the viewport.
    bar.tk.call(*bar.tk.splitlist(command), "moveto", fraction)
    app.update_idletasks()
    app.update()
    start, end = canvas.yview()
    actual = tuple(float(value) for value in bar.get())
    if len(actual) != 2 or abs(actual[0] - start) > 0.01 or abs(actual[1] - end) > 0.01:
        raise RuntimeError(f"Scrollbar and viewport disagree: {bar} {actual} != {(start, end)}")
    # A broken/no-op command must not pass merely because the thumb already
    # happens to match the unchanged viewport.
    expected = min(max(0.0, fraction), max(0.0, 1.0 - (end - start)))
    if abs(start - expected) > max(0.01, 2 / max(1, int(canvas.winfo_height()))):
        raise RuntimeError(f"Scrollbar cannot move to {fraction:.3f}: {canvas} {start:.3f}")


def reveal(app, widget):
    # Outermost first. No horizontal scrolling is provided: horizontal
    # clipping remains an error rather than being ignored.
    for canvas in reversed([a for a in ancestors(widget) if isinstance(a, tk.Canvas) and a.cget("yscrollcommand")]):
        region = canvas.bbox("all")
        if region is None:
            raise RuntimeError(f"Missing scroll region: {canvas}")
        # Tk may report a stale root coordinate for a completely clipped
        # child. Use its geometry inside the canvas window, independent of
        # the current scroll offset.
        child = widget
        local_y = 0
        while child.master is not canvas:
            local_y += child.winfo_y()
            child = child.master
        window_items = [
            item for item in canvas.find_all()
            if canvas.type(item) == "window" and str(canvas.itemcget(item, "window")) == str(child)
        ]
        if len(window_items) != 1 or canvas.itemcget(window_items[0], "anchor") != "nw":
            raise RuntimeError(f"Unsupported or missing workbench canvas window for {widget}")
        origin = canvas.coords(window_items[0])[1] + local_y
        target = scroll_target(origin, widget.winfo_height(), canvas.winfo_height(), region[1], region[3])
        scroll_to(app, canvas, target)


def assert_button(app, button):
    reveal(app, button)
    area = rect(button)
    label = str(button.cget("text"))
    if not button.winfo_ismapped():
        raise RuntimeError(f"Unreachable button {label!r}: not mapped after scrolling")
    for parent in ancestors(button):
        if not contains(rect(parent), area):
            raise RuntimeError(f"Unreachable or clipped button {label!r}: {area}, ancestor {parent} {rect(parent)}")
    if label.strip():
        if isinstance(button, ttk.Button):
            style = ttk.Style(app)
            button_font = style.lookup(str(button.cget("style")) or "TButton", "font") or "TkDefaultFont"
        else:
            button_font = button.cget("font")
        measured = tkfont.Font(master=app, font=button_font).measure(label)
        if button.winfo_height() < 44 or button.winfo_width() < measured + 12:
            raise RuntimeError(f"Button {label!r} fails 44px/text fit: {button.winfo_width()}x{button.winfo_height()}, text {measured}px")
    # Verify that every action actually has a hittable surface, even when
    # disabled. Never invoke task, download, clear, update or folder actions.
    x1, y1, x2, y2 = area
    for x, y in (((x1 + x2) // 2, (y1 + y2) // 2), (x1 + 3, y1 + 3), (x2 - 4, y2 - 4)):
        hit = app.winfo_containing(x, y)
        if hit is not button:
            raise RuntimeError(f"Button {label!r} cannot be reached at {(x, y)}; actual Tk hit={hit}; "
                               f"{native_hit_report(app, x, y)}")


def assert_focus_visible(app, widget):
    if widget is None or widget is app:
        raise RuntimeError("Keyboard focus was lost")
    area = rect(widget)
    if not widget.winfo_ismapped() or any(not contains(rect(parent), area) for parent in ancestors(widget)):
        raise RuntimeError(f"Keyboard focus is clipped: {widget}, {area}")
    x1, y1, x2, y2 = area
    hit = app.winfo_containing((x1 + x2) // 2, (y1 + y2) // 2)
    if hit is None or (hit is not widget and widget not in ancestors(hit)):
        x, y = (x1 + x2) // 2, (y1 + y2) // 2
        raise RuntimeError(f"Keyboard focus is covered: {widget}; actual Tk hit={hit}; {native_hit_report(app, x, y)}")


def audit_keyboard(app, state):
    """Drive the platform's actual Tab and Shift+Tab traversals."""
    def cycle(reverse):
        app.focus_force()
        app.update()
        first = app.tk_focusNext()
        first.focus_force()
        app.update()
        seen = []
        # A complete traversal must return to its starting focus; never
        # silently stop at an arbitrary number of widgets or skip offscreen.
        for _ in range(1000):
            widget = app.focus_get()
            if widget in seen:
                if widget is not first:
                    raise RuntimeError(f"Keyboard traversal did not close its cycle: {widget}")
                return seen
            assert_focus_visible(app, widget)
            seen.append(widget)
            widget.event_generate("<KeyPress-Tab>", state=1 if reverse else 0, when="tail")
            app.update_idletasks()
            app.update()
        raise RuntimeError("Keyboard traversal failed to complete")

    forward = cycle(False)
    backward = cycle(True)
    if len(forward) < 2 or set(forward) != set(backward):
        raise RuntimeError(f"Inconsistent keyboard traversal in {state}")
    print(f"{state}: Tab {len(forward)}, Shift+Tab {len(backward)}, all focus targets visible")
    # Leave the test's last focus before pointer-based scrolling, just as a
    # user moving to a different pane would.
    app.focus_force()
    app.update()


def audit_paging(app):
    canvases = [w for w in descendants(app) if isinstance(w, tk.Canvas) and hasattr(w, "_galaxy_scroll_window")]
    exercised = 0
    for canvas in canvases:
        canvas.focus_force()
        app.update()
        scroll_to(app, canvas, 0.0)
        if canvas.yview()[1] >= 1.0:
            continue
        exercised += 1
        canvas.event_generate("<KeyPress-Next>", when="tail")
        app.update()
        if canvas.yview()[0] <= 0 or app.focus_get() is not canvas:
            raise RuntimeError(f"PgDn failed or moved focus in {canvas}")
        canvas.event_generate("<KeyPress-Prior>", when="tail")
        app.update()
        if canvas.yview()[0] > 0.01 or app.focus_get() is not canvas:
            raise RuntimeError(f"PgUp failed or moved focus in {canvas}")
    if exercised < 1:
        raise RuntimeError("No vertically overflowing workbench regions were exercised")
    app.focus_force()
    app.update()
    print(f"PgUp/PgDn verified on {exercised} overflowing regions")


def audit_delayed_manual_scroll(app):
    """An active focus must not cause delayed scroll-back after pointer scroll."""
    original = app._original_images_button
    canvas = next(a for a in ancestors(original) if isinstance(a, tk.Canvas) and hasattr(a, "_galaxy_scroll_window"))
    eligible = [original]
    eligible.extend(
        widget for widget in reversed(list(descendants(app)))
        if isinstance(widget, tk.Button)
        and str(widget.cget("state")) != "disabled"
        and canvas in ancestors(widget)
        and widget is not original
    )
    selected = None
    for button in eligible:
        if str(button.cget("state")) == "disabled":
            continue
        button.focus_force()
        app.update()
        if app.focus_get() is button and canvas.canvasy(0) > 0:
            selected = button
            break
    if selected is None:
        raise RuntimeError("Manual scroll-away test could not find a below-fold keyboard target")
    assert_focus_visible(app, selected)
    scroll_to(app, canvas, 0.0)
    if canvas.canvasy(0) != 0:
        raise RuntimeError("Scrollbar did not reach top")
    other = [
        w for w in descendants(app)
        if isinstance(w, tk.Canvas) and hasattr(w, "_galaxy_scroll_window") and w is not canvas
    ][-1]  # the queue/status rail
    fixtures = [tk.Frame(w._galaxy_scroll_window[0], height=31) for w in (canvas, other)]
    done = tk.BooleanVar(app, value=False)
    events = []
    def expand():
        for frame in fixtures:
            frame.pack(fill="x")
        events.append("expanded")
    def collapse():
        for frame in fixtures:
            frame.destroy()
        events.append("collapsed")
    app.after(75, expand)
    app.after(170, collapse)
    app.after(330, lambda: done.set(True))
    app.wait_variable(done)
    app.update_idletasks()
    app.update()
    if events != ["expanded", "collapsed"]:
        raise RuntimeError("Delayed geometry fixtures did not complete")
    if canvas.canvasy(0) != 0 or app.focus_get() is not selected:
        raise RuntimeError(f"Delayed layout changed intentional scrollbar position: {canvas.canvasy(0)}")
    selected.event_generate("<KeyPress-Tab>", when="tail")
    app.update()
    next_focus = app.focus_get()
    if next_focus is selected:
        raise RuntimeError("Manual scroll-away prevented genuine Tab focus transition")
    assert_focus_visible(app, next_focus)
    app.focus_force()
    app.update()
    print("Delayed same-pane/other-pane geometry, intentional scroll-away and resumed Tab reveal verified")


def audit_state(app, state):
    buttons = [widget for widget in descendants(app) if isinstance(widget, (tk.Button, ttk.Button))]
    if not buttons:
        raise RuntimeError(f"No native actions found in state {state}")
    for button in buttons:
        assert_button(app, button)
    inputs = [widget for widget in descendants(app) if isinstance(widget, (tk.Entry, ttk.Combobox))]
    for widget in inputs:
        reveal(app, widget)
        area = rect(widget)
        min_width = 120 if widget is app._quick_url_entry else 64
        if not widget.winfo_ismapped() or widget.winfo_width() < min_width:
            raise RuntimeError(f"Unreachable or squeezed input {widget}: {widget.winfo_width()}px < {min_width}px")
        if any(not contains(rect(parent), area) for parent in ancestors(widget)):
            raise RuntimeError(f"Input is clipped after scrolling: {widget}")
    badge = getattr(app, "_quick_local_badge", None)
    if badge is None:
        raise RuntimeError("Local-status badge missing")
    reveal(app, badge)
    if badge.winfo_width() < badge.winfo_reqwidth() or any(not contains(rect(parent), rect(badge)) for parent in ancestors(badge)):
        raise RuntimeError(f"Local-status badge is clipped: {badge.winfo_width()}px < {badge.winfo_reqwidth()}px")
    print(f"{state}: {len(buttons)} native buttons fully reachable, 44px/text-fit passed; {len(inputs)} inputs reachable")
    audit_keyboard(app, state)
    return len(buttons)


def reset_scroll(app):
    for canvas in descendants(app):
        if isinstance(canvas, tk.Canvas) and canvas.cget("yscrollcommand"):
            scroll_to(app, canvas, 0.0)


def audit_workbench(app, viewport):
    # The latest workbench intentionally has three independent vertical
    # regions. Prove that all are present and each has a connected bar.
    canvases = [w for w in descendants(app) if isinstance(w, tk.Canvas) and w.cget("yscrollcommand")]
    if len(canvases) != 3:
        raise RuntimeError(f"Expected three native workbench scroll regions, got {len(canvases)}")
    for canvas in canvases:
        scroll_to(app, canvas, 0.0)
        scroll_to(app, canvas, 1.0)
        scroll_to(app, canvas, 0.0)

    audit_paging(app)
    initial_count = audit_state(app, f"{viewport} / default")
    original_button = getattr(app, "_original_images_button", None)
    if original_button is None or str(original_button.cget("text")) != "下载页面原图":
        raise RuntimeError("Native original-image action missing or incorrect")
    assert_button(app, original_button)

    # Expand the real advanced toggle and verify every newly exposed
    # button. This command only shows/hides local settings.
    advanced_toggle = next(w for w in descendants(app) if isinstance(w, tk.Button) and str(w.cget("text")).startswith("高级下载"))
    assert_button(app, advanced_toggle)
    advanced_toggle.invoke()
    app.update_idletasks()
    app.update()
    if not app._advanced_open or audit_state(app, f"{viewport} / advanced") <= initial_count:
        raise RuntimeError("Expanded advanced settings were not covered")
    audit_delayed_manual_scroll(app)
    advanced_toggle.invoke()
    app.update_idletasks()
    app.update()

    # Expose the preview controls with synthetic information. Do not
    # parse a URL or download actual media.
    app._quick_title_var.set("Offline preview QA")
    app._quick_meta_var.set("Synthetic format selection")
    app._quick_preview_panel.pack(fill="x", pady=(10, 0))
    app.update_idletasks()
    app.update()
    if audit_state(app, f"{viewport} / synthetic preview") <= initial_count:
        raise RuntimeError("Preview controls were not covered")
    app._quick_preview_panel.pack_forget()
    app.update_idletasks()
    app.update()
    reset_scroll(app)


def run():
    from PIL import ImageGrab

    sys.path.insert(0, str(ROOT / "local-engine"))
    import entrypoint  # noqa: F401 - installs desktop hooks
    import engine

    app = engine.EngineWindow(None)
    try:
        app.update_idletasks()
        app.deiconify()
        app.lift()
        app.update()
        time.sleep(0.6)
        app.update()
        assert_work_area(app, "native initial placement")
        w, h = set_test_viewport(app, (1020, 720), "native target 1020×720")
        audit_workbench(app, f"native actual {w}×{h}")
        x, y = app.winfo_rootx(), app.winfo_rooty()
        shot = ImageGrab.grab(bbox=(x, y, x + w, y + h), all_screens=True)
        if (shot.width, shot.height) != (w, h):
            raise RuntimeError(f"Native workbench screenshot does not cover the complete viewport: {shot.width}x{shot.height} != {w}x{h}")
        out = ROOT / "qa" / "native-workbench-v17.png"
        out.parent.mkdir(exist_ok=True)
        shot.save(out)
        print(f"Captured native workbench: {shot.width}x{shot.height}; unreachable buttons: 0; target failures: 0")
    finally:
        app.destroy()


def run_dpi_stress():
    # Simulate high DPI in Tk, independently from the platform DPI gate.
    # Do not change the app's actual minimum dimensions or invoke commands
    # that download, modify files, or open external applications.
    sys.path.insert(0, str(ROOT / "local-engine"))
    import entrypoint  # noqa: F401
    import desktop_dpi
    import engine

    requested_scale = 8 / 3  # 200% relative to 96 DPI
    original_init = tk.Tk.__init__
    original_scaling = desktop_dpi._windows_scaling
    def init_at_scale(self, *args, **kwargs):
        original_init(self, *args, **kwargs)
        self.tk.call("tk", "scaling", requested_scale)
    tk.Tk.__init__ = init_at_scale
    desktop_dpi._windows_scaling = lambda _window: requested_scale
    app = None
    try:
        app = engine.EngineWindow(None)
        app.deiconify()
        app.lift()
        app.update_idletasks()
        app.update()
        assert_work_area(app, "simulated 200% DPI initial placement")
        min_w, min_h = app.minsize()
        capacity_w, capacity_h = desktop_dpi.native_window_metrics(app).capacity
        max_w = min(1440, capacity_w)
        max_h = min(900, capacity_h)
        if min_w > max_w or min_h > max_h:
            raise RuntimeError(f"Product minimum is larger than usable client area: {(min_w, min_h)} > {(max_w, max_h)}")
        viewports = [(min_w, min_h), (1020, 720), (max_w, max_h)]
        tested = set()
        for requested in dict.fromkeys(viewports):
            w, h = set_test_viewport(app, requested, f"simulated 200% DPI target {requested[0]}×{requested[1]}")
            if (w, h) in tested:
                continue
            tested.add((w, h))
            audit_workbench(app, f"simulated 200% DPI actual {w}×{h}")
    finally:
        tk.Tk.__init__ = original_init
        desktop_dpi._windows_scaling = original_scaling
        if app is not None:
            app.destroy()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--dpi-stress", action="store_true", help="Simulated 200% Tk scaling at supported viewport sizes")
    args = parser.parse_args()
    if args.dpi_stress:
        run_dpi_stress()
    else:
        run()
