"""Actual Tk workbench viewport, scroll reachability and keyboard QA.

A mapped child of a canvas window is not necessarily visible. Every mapped
native button must have a readable target and be fully reachable by scrolling
its *own* viewport, with real Tk hit-testing. No action is invoked.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sys
import tempfile
import time
import tkinter as tk
import tkinter.font as tkfont
from tkinter import ttk

from PIL import ImageGrab
from native_workbench_test_views import visible_workbench_views

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "local-engine"))


def walk(widget):
    yield widget
    for child in widget.winfo_children():
        # A dialog has its own window, not the main workbench's clipping area.
        if not isinstance(child, tk.Toplevel):
            yield from walk(child)


def ancestors(widget):
    current = widget.master
    while current is not None:
        yield current
        current = current.master


def bounds(widget):
    x, y = widget.winfo_rootx(), widget.winfo_rooty()
    return (x, y, x + widget.winfo_width(), y + widget.winfo_height())


def full_in_ancestors(widget):
    x1, y1, x2, y2 = bounds(widget)
    return all(l <= x1 and t <= y1 and x2 <= r and y2 <= b
               for l, t, r, b in map(bounds, ancestors(widget)))


def hit(app, widget):
    x, y, right, bottom = bounds(widget)
    center_y = (y + bottom) // 2
    # In addition to the center, both interior edges must be reachable.
    points = (((x+right)//2, center_y), (x+4,center_y), (right-5,center_y))
    return all(app.winfo_containing(px, py) is widget for px, py in points)


def scroll_surfaces(widget):
    inner = widget
    for parent in ancestors(widget):
        if isinstance(parent, tk.Canvas):
            owned = [item for item in parent.find_all()
                     if parent.type(item) == "window" and parent.itemcget(item, "window") == str(inner)]
            # Only admit clipping by a real canvas-embedded scroll surface.
            assert owned, (str(widget), str(parent), "not an owned canvas window")
            yield parent
        inner = parent


def reveal(app, widget, canvas):
    old_view = canvas.yview()
    assert old_view != (0.0, 1.0), "Clipped button has no vertical scrolling"
    scrollbar = next((w for w in canvas.master.winfo_children()
                      if isinstance(w, ttk.Scrollbar) and str(w.cget("orient")) == "vertical"), None)
    assert scrollbar is not None and scrollbar.winfo_viewable(), (label(widget), str(canvas), "scrollbar not viewable")
    assert str(scrollbar.cget("command")) and str(canvas.cget("yscrollcommand"))
    assert full_in_ancestors(scrollbar), "Scrollbar is clipped"
    sx, sy, sx2, sy2 = bounds(scrollbar)
    assert app.winfo_containing((sx+sx2)//2, (sy+sy2)//2) is scrollbar, "Scrollbar hit target missing"
    assert all(abs(float(a)-float(b)) < .001 for a,b in zip(scrollbar.get(),old_view)), "Scrollbar not bound to canvas"

    region = canvas.bbox("all")
    assert region is not None and region[3] > region[1]
    viewport = canvas.winfo_height()
    assert widget.winfo_height() <= viewport, "Viewport shorter than action target"
    top = canvas.canvasy(widget.winfo_rooty() - canvas.winfo_rooty())
    desired = top - (viewport-widget.winfo_height())//2
    canvas.yview_moveto((desired-region[1]) / (region[3]-region[1]))
    app.update()


def label(widget):
    return str(widget.cget("text"))


def text_target(app, widget):
    text = label(widget)
    w, h = widget.winfo_width(), widget.winfo_height()
    measured = tkfont.Font(master=app, font=widget.cget("font")).measure(text)
    if text.strip():
        assert h >= 44 and w >= measured + 12, ("44px/text-fit", text, w, h, measured)
    return w, h, measured


def screenshot(app, path):
    app.update_idletasks()
    opts = {"bbox": bounds(app), "all_screens": True}
    if sys.platform.startswith("linux"):
        opts["xdisplay"] = os.environ.get("DISPLAY")
    image = ImageGrab.grab(**opts)
    assert image.size == (app.winfo_width(), app.winfo_height()), image.size
    assert image.width >= 980 and image.height >= 690, image.size
    image.save(path)


def keyboard_pass(app, buttons, *, reverse=False, capture=None, require_advanced=True):
    # Start at the actual root keyboard target; do not focus or invoke the
    # buttons individually. Use Tk's existing Tab bindtags for traversal.
    app.focus_force()
    app.update()
    event = "<Shift-Tab>" if reverse else "<Tab>"
    app.event_generate(event)
    app.update()
    visited = set()
    seen_buttons = set()
    focused_advanced = False
    for _ in range(300):
        focused = app.focus_get()
        assert focused is not None, "Keyboard focus left the workbench"
        marker = str(focused)
        if marker in visited:
            break
        visited.add(marker)
        if isinstance(focused, tk.Button):
            assert focused.winfo_viewable(), ("focused unviewable button", label(focused))
            assert full_in_ancestors(focused) and hit(app, focused), ("focused button clipped or obstructed", label(focused),bounds(focused))
            text_target(app, focused)
            seen_buttons.add(focused)
            if label(focused).startswith("高级下载设置"):
                focused_advanced = True
                if capture is not None:
                    screenshot(app, capture)
        focused.event_generate(event)
        app.update()
    else:
        raise AssertionError("Keyboard traversal did not cycle")
    enabled = {widget for widget in buttons if str(widget.cget("state")) != "disabled"}
    assert enabled <= seen_buttons, ("enabled buttons skipped by Tab", [label(w) for w in enabled-seen_buttons])
    if require_advanced:
        assert focused_advanced, "Advanced settings keyboard target not visited"
    return {"focusStops": len(visited), "buttons": len(seen_buttons), "enabledButtons": len(enabled)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--screens", type=Path, default=Path("qa"))
    parser.add_argument("--name", default="native-workbench-v17")
    parser.add_argument("--geometry", default="1020x720")
    parser.add_argument("--tk-scale", type=float, help="Optional simulated Tk DPI scale, not OS display DPI")
    parser.add_argument("--appearance", choices=("dark", "light"), default="dark")
    args = parser.parse_args()
    args.screens.mkdir(parents=True, exist_ok=True)
    report = {"geometry": args.geometry, "simulatedTkScale": args.tk_scale, "buttons": [], "errors": []}

    with tempfile.TemporaryDirectory(prefix="galaxy-viewport-") as runtime:
        from native_test_runtime import isolated_runtime
        os.environ.update(isolated_runtime(Path(runtime)/"runtime"))
        if args.appearance == "light":
            from desktop_appearance import save_mode
            save_mode("light")
        if args.tk_scale is not None:
            # Set before widgets/fonts are constructed. On Windows the DPI
            # hook must use this same simulated scale for this QA profile.
            original_init = tk.Tk.__init__

            def init_scaled(self, *positional, **kwargs):
                original_init(self, *positional, **kwargs)
                self.tk.call("tk", "scaling", args.tk_scale)

            tk.Tk.__init__ = init_scaled
            import desktop_dpi
            desktop_dpi._windows_scaling = lambda _window: args.tk_scale

        import entrypoint
        from desktop_design_tokens import THEME_MODE
        assert THEME_MODE == args.appearance
        report["appearance"] = THEME_MODE
        app = entrypoint.engine.EngineWindow(None)
        app.report_callback_exception = lambda *exc: report["errors"].append(str(exc[1]))
        try:
            app.minsize(1000, 700)
            app.geometry(f"{args.geometry}+2+2")
            app.update_idletasks()
            app.deiconify()
            app.lift()
            app.update()
            time.sleep(.6)
            app.update()
            report["tkScale"] = float(app.tk.call("tk", "scaling"))
            report["root"] = bounds(app)
            all_buttons = set()
            report["viewTraversal"] = {}
            for view in visible_workbench_views(app):
                buttons = [w for w in walk(app) if isinstance(w, tk.Button) and w.winfo_viewable()]
                assert buttons, "No native workbench buttons inspected"
                all_buttons.update(buttons)
                screenshot(app, args.screens/(args.name+("-queue" if view=="queue" else "")+".png"))
                original = getattr(app, "_original_images_button", None)
                if view != "queue":
                    assert original in buttons and label(original) == "下载页面原图", "Missing original-image action"
                for button in buttons:
                    placement = bounds(button)
                    initially_visible = full_in_ancestors(button)
                    surfaces = list(scroll_surfaces(button))
                    old_views = [(canvas, canvas.yview()) for canvas in surfaces]
                    try:
                        if not initially_visible:
                            assert surfaces, ("Clipped button has no scroll surface", label(button),placement)
                            for canvas in surfaces:
                                reveal(app, button, canvas)
                        assert full_in_ancestors(button), ("Button still clipped after scrolling",label(button),bounds(button))
                        assert hit(app, button), ("Button hit target failed",label(button),bounds(button))
                        w, h, measured = text_target(app, button)
                        report["buttons"].append(dict(view=view,label=label(button),initialBounds=placement,
                                                      visibleInitially=initially_visible,bounds=bounds(button),
                                                      width=w,height=h,textWidth=measured))
                        if button is original:
                            screenshot(app, args.screens/(args.name+"-original-images.png"))
                    finally:
                        for canvas, old_view in old_views:
                            canvas.yview_moveto(old_view[0])
                            app.update()
                # Every button above was actually reachable by pointer after scroll;
                # the keyboard must also automatically reveal the current focus.
                tab_result = keyboard_pass(app, buttons, capture=args.screens/(args.name+"-keyboard"+("-queue" if view=="queue" else "")+".png"), require_advanced=view!="queue")
                shift_result = keyboard_pass(app, buttons, reverse=True, require_advanced=view!="queue")
                report["viewTraversal"][view] = {"tab": tab_result, "shiftTab": shift_result}
                if view != "queue":
                    report["tab"], report["shiftTab"] = tab_result, shift_result
            assert not report["errors"], report["errors"]
            print(json.dumps({"mappedButtons":len(all_buttons), "viewTraversal":report["viewTraversal"],
                              "revealedByScroll":sum(not r["visibleInitially"] for r in report["buttons"]),
                              "tab":report["tab"],"shiftTab":report["shiftTab"],"tkScale":report["tkScale"],
                              "failures":0},ensure_ascii=False),flush=True)
        except BaseException as exc:
            report["errors"].append(str(exc))
            try:
                screenshot(app, args.screens/(args.name+"-failure.png"))
            except Exception:
                pass
            raise
        finally:
            (args.screens/(args.name+".json")).write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
            app.destroy()


if __name__ == "__main__":
    main()
