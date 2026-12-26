"""Rendered native Tk theme/contrast, scrollbar and input quality QA."""
from __future__ import annotations

import argparse
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import time
import tkinter as tk
import tkinter.font as tkfont
from tkinter import ttk

from PIL import Image, ImageGrab
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "local-engine"))
from native_test_runtime import isolated_runtime
from native_workbench_test_views import visible_workbench_views, ensure_target_view


def descendants(widget):
    yield widget
    for child in widget.winfo_children():
        if not isinstance(child, tk.Toplevel):
            yield from descendants(child)


def ancestors(widget):
    parent = widget.master
    while parent is not None:
        yield parent
        parent = parent.master


def bounds(widget):
    x, y = widget.winfo_rootx(), widget.winfo_rooty()
    return x, y, x + widget.winfo_width(), y + widget.winfo_height()


def full_bounds(widget):
    a, b, c, d = bounds(widget)
    return all(x <= a and y <= b and c <= r and d <= s for x, y, r, s in map(bounds, ancestors(widget)))


def reveal(app, widget):
    ensure_target_view(app, widget)
    for parent in ancestors(widget):
        if isinstance(parent, tk.Canvas):
            region = parent.bbox("all")
            if region and region[3] > region[1]:
                top = parent.canvasy(widget.winfo_rooty() - parent.winfo_rooty())
                target = top - (parent.winfo_height() - widget.winfo_height()) / 2
                parent.yview_moveto((target - region[1]) / (region[3] - region[1]))
                app.update()
    app.update()


def color(root, value):
    return tuple(round(channel / 257) for channel in root.winfo_rgb(value))


def contrast(root, foreground, background):
    def luminance(value):
        values = [channel / 65535 for channel in root.winfo_rgb(value)]
        values = [channel / 12.92 if channel <= .04045 else ((channel + .055) / 1.055) ** 2.4 for channel in values]
        return sum(a * b for a, b in zip(values, (.2126, .7152, .0722)))
    a, b = sorted((luminance(foreground), luminance(background)))
    return (b + .05) / (a + .05)


def capture(app, target):
    # A Tk geometry flush alone is not enough: process X expose/redraw events
    # before the actual screen capture.
    app.update()
    time.sleep(.08)
    app.update()
    image = ImageGrab.grab(xdisplay=os.environ.get("DISPLAY"))
    image.save(target)
    return image


def hit(app, widget):
    left, top, right, bottom = bounds(widget)
    for x in (left + 4, (left + right) // 2, right - 5):
        assert app.winfo_containing(x, (top + bottom) // 2) is widget, (widget, "hit")


def readable(app, widget):
    assert full_bounds(widget), (widget, "clipped")
    hit(app, widget)
    measured = tkfont.Font(master=app, font=widget.cget("font"))
    assert widget.winfo_width() >= measured.measure(widget.cget("text")) + 12
    assert widget.winfo_height() >= max(44, measured.metrics("linespace") + 8)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--screens", type=Path, required=True)
    parser.add_argument("--geometry", default="1366x900")
    parser.add_argument("--tk-scale", type=float)
    parser.add_argument("--appearance", choices=("dark", "light"), default="dark")
    args = parser.parse_args()
    args.screens.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="galaxy-visual-") as directory:
        os.environ.update(isolated_runtime(Path(directory) / "runtime"))
        if args.appearance == "light":
            from desktop_appearance import save_mode
            save_mode("light")
        if args.tk_scale:
            original = tk.Tk.__init__

            def scaled(widget, *values, **kwargs):
                original(widget, *values, **kwargs)
                widget.tk.call("tk", "scaling", args.tk_scale)

            tk.Tk.__init__ = scaled
        import entrypoint
        import desktop_ui as ui
        from desktop_design_tokens import COLOR, THEME_MODE
        assert THEME_MODE == args.appearance

        app = entrypoint.engine.EngineWindow(None)
        app.geometry(args.geometry + "+10+10")
        app.update()
        style = ttk.Style(app)
        report = {
            "appearance": THEME_MODE, "geometry": args.geometry, "tkScale": float(app.tk.call("tk", "scaling")),
            "buttons": [], "scrollbars": [], "clipboard": {},
        }
        tk_errors = []
        app.report_callback_exception = lambda *exc: tk_errors.append(str(exc[1]))
        try:
            widgets = list(descendants(app))
            canvases = [item for item in widgets if isinstance(item, tk.Canvas) and item.winfo_viewable()]
            for canvas in canvases:
                canvas.yview_moveto(0)
            top_image = capture(app, args.screens / "top.png")
            header, quick = app._galaxy_workbench_header, app._quick_download_panel
            assert header.winfo_rooty() < quick.winfo_rooty(), "Heading must precede primary task"
            assert app._quick_profile_var.get() == "自动匹配"
            assert app._transcript_button.cget("text") == "字幕文稿"
            nav = app._copy_diag_button.master
            nav_buttons = [widget for widget in nav.winfo_children() if isinstance(widget, ui.ActionButton)]
            assert len(nav_buttons) == 7 and len(app._galaxy_nav_icons) == 7
            assert app._galaxy_nav_current.master is nav
            assert all(button.cget("image") and button.cget("command") for button in nav_buttons)
            report["navigation"] = {"functionalActions": len(nav_buttons), "linearIcons": len(app._galaxy_nav_icons),
                                    "staticCurrentMarker": True}
            def alpha_edges(icon):
                data=app.tk.call(str(icon), "data", "-format", "png")
                with Image.open(io.BytesIO(data)) as image:
                    histogram=image.convert("RGBA").getchannel("A").histogram()
                return {"transparent":histogram[0],"subpixel":sum(histogram[1:255])}
            icon_shapes=[alpha_edges(button.cget("image")) for button in nav_buttons]
            brand_edges=alpha_edges(app._galaxy_brand_canvas._galaxy_brand_image)
            assert all(shape["transparent"]>0 and shape["subpixel"]>0 for shape in (*icon_shapes,brand_edges))
            assert all(tkfont.Font(master=app,font=button.cget("font")).actual("weight")=="normal" for button in nav_buttons)
            brand_size=abs(tkfont.Font(master=app,font=app._galaxy_brand_title.cget("font")).actual("size"))
            page_size=abs(tkfont.Font(master=app,font=app._galaxy_workbench_header.winfo_children()[0].cget("font")).actual("size"))
            assert brand_size<page_size
            report["navigation"]["iconAlphaEdges"]=icon_shapes
            report["navigation"]["brandAlphaEdges"]=brand_edges
            report["navigation"]["brandPt"],report["navigation"]["pagePt"]=brand_size,page_size
            login, profile = app._galaxy_login_combo, app._quick_profile_combo
            report["settingsSameRow"] = login.grid_info()["row"] == profile.grid_info()["row"]
            if args.geometry == "1366x900" and not args.tk_scale:
                assert report["settingsSameRow"]
            if args.tk_scale and args.tk_scale > 2:
                assert not report["settingsSameRow"]
            for combo in (login, profile):
                assert combo.winfo_reqwidth() <= combo.winfo_width(), (combo, "combo too narrow")
            audited_bars = set()
            for view in visible_workbench_views(app):
                for canvas in (item for item in widgets if isinstance(item, tk.Canvas) and item.winfo_viewable()):
                    canvas.yview_moveto(0)
                top_image = capture(app, args.screens / f"top-{view}.png")
                for bar in (item for item in widgets if isinstance(item, ttk.Scrollbar)):
                    if str(bar.cget("style")) != "Galaxy.Vertical.TScrollbar" or not bar.master.winfo_ismapped() or bar in audited_bars:
                        continue
                    audited_bars.add(bar)
                    first, last = map(float, bar.get())
                    needed = first > 0 or last < 1
                    assert bool(bar.winfo_ismapped()) == needed
                    row = {"viewName": view, "needed": needed, "view": [first, last], "mapped": bool(bar.winfo_ismapped())}
                    if needed:
                        name = bar.cget("style")
                        fg, bg = style.lookup(name, "background"), style.lookup(name, "troughcolor")
                        row["contrast"] = contrast(app, fg, bg)
                        assert row["contrast"] >= 3
                        # Actual screenshot pixels in the thumb/trough are
                        # required, not just ttk style lookups.
                        l, t, r, b = bounds(bar)
                        pixels = {top_image.getpixel((x, y))[:3] for x in range(l, r) for y in range(t, b)}
                        assert color(app, fg) in pixels and color(app, bg) in pixels
                    else:
                        parent = bar.master
                        l, t, r, b = bounds(parent)
                        x = r - max(1, bar.winfo_reqwidth() // 2)
                        y = (t + b) // 2
                        pixel = top_image.getpixel((x, y))[:3]
                        assert pixel == color(app, parent.cget("bg")), (pixel, parent.cget("bg"))
                        row["hiddenGutterPixel"] = list(pixel)
                    report["scrollbars"].append(row)
            assert len(report["scrollbars"]) == 3

            # Audit every actual mapped custom action. Hidden dialogs and
            # collapsed controls are separately covered by the viewport QA.
            for view in visible_workbench_views(app):
                for widget in (item for item in widgets if isinstance(item, ui.ActionButton) and item.winfo_viewable()):
                    reveal(app, widget)
                    readable(app, widget)
                    text = widget.cget("text")
                    normal, hover, fg = widget._base, widget._hover, widget.cget("fg")
                    state = str(widget.cget("state"))
                    row = {"viewName": view, "text": text, "state": state, "bounds": bounds(widget),
                           "normalContrast": contrast(app, fg, normal), "hoverContrast": contrast(app, fg, hover)}
                    if widget in nav_buttons:
                        icon_width = int(app.tk.call("image", "width", widget.cget("image")))
                        font_width = tkfont.Font(master=app, font=widget.cget("font")).measure(text)
                        border = 2 * (int(widget.cget("bd")) + int(widget.cget("highlightthickness")))
                        required = icon_width + font_width + 2 * int(widget.cget("padx")) + border
                        assert widget.winfo_width() >= required, (text, widget.winfo_width(), required)
                        row["iconAndTextRequiredWidth"] = required
                    if state != "disabled":
                        assert min(row["normalContrast"], row["hoverContrast"]) >= 4.5, row
                    else:
                        assert widget.cget("bg") == COLOR["button_disabled"], row
                    report["buttons"].append(row)
            assert len(report["buttons"]) >= 24
            primary = app._quick_parse_button
            reveal(app, primary)
            readable(app, primary)
            app.update()
            before = bounds(primary)
            original_command = primary.cget("command")
            calls = []
            # Exercise the real Tk button event bindings with a local no-I/O
            # callback; no parsing/network request belongs to this visual QA.
            primary.configure(command=lambda: calls.append("clicked"))
            center = (primary.winfo_width() // 2, primary.winfo_height() // 2)
            primary.event_generate("<Enter>", x=center[0], y=center[1])
            app.update()
            assert primary.cget("bg") == COLOR["button_primary_hover"]
            primary.state(["!disabled"])
            assert primary.cget("bg") == COLOR["button_primary_hover"], "Refresh must not reset hover"
            hover_image = capture(app, args.screens / "primary-hover.png")
            l, t, r, b = before
            assert color(app, COLOR["button_primary_hover"]) in {
                hover_image.getpixel((x, y))[:3] for x in range(l, r) for y in range(t, b)
            }
            primary.event_generate("<ButtonPress-1>", x=center[0], y=center[1])
            app.update()
            assert bounds(primary) == before and primary.cget("relief") == "sunken"
            primary.event_generate("<ButtonRelease-1>", x=center[0], y=center[1])
            app.update()
            assert bounds(primary) == before and calls == ["clicked"]
            primary.event_generate("<Leave>")
            primary.configure(command=original_command)
            report["primaryPress"] = {"noGeometryShift": True, "oneCallback": True}

            check = next(item for item in widgets if isinstance(item, ttk.Checkbutton) and item.cget("text") == "监听剪贴板")
            reveal(app, check)
            assert full_bounds(check) and check.winfo_height() >= 44
            hit(app, check)
            name = str(check.cget("style"))
            assert name == "Galaxy.Clipboard.TCheckbutton"
            assert contrast(app, style.lookup(name, "foreground"), style.lookup(name, "background")) >= 4.5
            assert app._clipboard_monitor_var.get() is False
            off_image = capture(app, args.screens / "clipboard-off.png")
            # Test-only clipboard belongs to this isolated X display. Enabling
            # monitoring with non-URL text must not start parsing/network.
            app.clipboard_clear()
            app.clipboard_append("owned visual fixture; not a link")
            x, y = check.winfo_width() // 2, check.winfo_height() // 2
            check.event_generate("<ButtonPress-1>", x=x, y=y)
            check.event_generate("<ButtonRelease-1>", x=x, y=y)
            app.update()
            assert app._clipboard_monitor_var.get() is True
            assert app._clipboard_monitor_enabled is True
            assert app._clipboard_candidate is None
            on_image = capture(app, args.screens / "clipboard-on.png")
            l, t, r, b = bounds(check)
            off_colors = {off_image.getpixel((px, py))[:3] for px in range(l, r) for py in range(t, b)}
            on_colors = {on_image.getpixel((px, py))[:3] for px in range(l, r) for py in range(t, b)}
            assert color(app, ui.PANEL_3) in off_colors
            assert color(app, ui.ACCENT) in on_colors and color(app, ui.ACCENT) not in off_colors
            assert color(app, COLOR["checkmark"]) in on_colors
            assert contrast(app, COLOR["checkmark"], ui.ACCENT) >= 3
            # Real keyboard toggle; prove the custom visual did not replace
            # the native command/variable or break accessibility semantics.
            check.focus_force()
            check.event_generate("<KeyPress-space>")
            check.event_generate("<KeyRelease-space>")
            app.update()
            assert app._clipboard_monitor_var.get() is False
            assert app._clipboard_monitor_enabled is False
            report["clipboard"] = {"targetHeight": check.winfo_height(), "realMouseToggle": True,
                                   "realKeyboardToggle": True, "visualStateChanged": True, "noAutoParse": True}
            reveal(app, app._open_file_button)
            capture(app, args.screens / "actions.png")
            # A width transition must update the scrollbar's visual presence
            # without losing the real canvas<->scrollbar connection.
            geometries = ("1366x900", "1020x720", args.geometry)
            for geometry in geometries:
                app.geometry(geometry + "+10+10")
                app.update()
                time.sleep(.05)
                app.update()
                for bar in (item for item in widgets if isinstance(item, ttk.Scrollbar) and str(item.cget("style")) == "Galaxy.Vertical.TScrollbar"):
                    first, last = map(float, bar.get())
                    if bar.master.winfo_ismapped():
                        assert bool(bar.winfo_ismapped()) == (first > 0 or last < 1)
                    else:
                        assert not bar.winfo_ismapped()
            assert not tk_errors, tk_errors
            report["resizeTransitions"] = len(geometries)
            report["tkErrors"] = tk_errors
            print(json.dumps(report, ensure_ascii=False), flush=True)
        finally:
            (args.screens / "audit.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
            app.close_app()


if __name__ == "__main__":
    main()
