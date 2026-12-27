"""Native Tk alignment, scrolling and existing settings actions on owned test state.

No actual media tasks, component updates, diagnostics or user settings are used.
Run under Xvfb; use a 680x560 screen to exercise the true 640px dialog minimum.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import runpy
import sys
import tempfile
import time
import tkinter as tk
from tkinter import ttk

from PIL import ImageGrab
from native_test_runtime import isolated_runtime

SOURCE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SOURCE / "local-engine"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--screens", type=Path, required=True)
    parser.add_argument("--theme", choices=("light", "dark"), required=True)
    parser.add_argument("--geometry", default="760x720")
    parser.add_argument("--tk-scale", type=float, default=1.333)
    args = parser.parse_args()
    out = args.screens.resolve()
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="galaxy-settings-alignment-") as temp:
        os.environ.update(isolated_runtime(Path(temp) / "runtime"))
        from desktop_appearance import save_mode

        save_mode(args.theme)
        old_init = tk.Tk.__init__

        def scaled(widget, *a, **k):
            old_init(widget, *a, **k)
            widget.tk.call("tk", "scaling", args.tk_scale)

        tk.Tk.__init__ = scaled
        import entrypoint, desktop_runtime as runtime, desktop_manager as manager
        from desktop_hooks import show_desktop_presenter
        from workspace_policy import load_workspace_preferences, DEFAULT_WORKSPACE_PREFERENCES

        runtime.disk_health = lambda *_: {"warning": False, "freeBytes": 128 * 1024**3, "totalBytes": 256 * 1024**3}
        helper = runpy.run_path(str(SOURCE / "scripts/test-native-media-cleanup-batch-ui.py"))
        Pointer, descendants, bounds, fully_visible = (helper[name] for name in ("Pointer", "descendants", "bounds", "fully_visible"))
        pointer = Pointer()
        engine = entrypoint.engine
        app = engine.EngineWindow(None)
        app.geometry(f"{min(1366, app.winfo_screenwidth())}x{min(900, app.winfo_screenheight())}+0+0")
        app.update()
        errors = []
        app.report_callback_exception = lambda *exc: errors.append(str(exc[1]))
        report = {"theme": args.theme, "requestedGeometry": args.geometry, "scale": args.tk_scale, "checks": {}, "errors": errors}
        checks = report["checks"]

        def settle(seconds=.07):
            until = time.monotonic() + seconds
            while time.monotonic() < until:
                app.update()
                time.sleep(.005)

        try:
            show_desktop_presenter(app, "settings")
            dialog = app._settings_window
            dialog.geometry(args.geometry + "+0+0")
            settle(.2)
            report["actualGeometry"] = dialog.geometry()
            canvas, = [w for w in descendants(dialog) if isinstance(w, tk.Canvas)]

            def reveal(w):
                p = w.master
                while p is not None and p is not canvas:
                    p = p.master
                if p is not canvas:
                    return
                for _ in range(2):
                    area = canvas.bbox("all")
                    if not area:
                        return
                    if w.winfo_rooty() < canvas.winfo_rooty() or w.winfo_rooty() + w.winfo_height() > canvas.winfo_rooty() + canvas.winfo_height():
                        top = canvas.canvasy(w.winfo_rooty() - canvas.winfo_rooty())
                        canvas.yview_moveto((top-area[1]-(canvas.winfo_height()-w.winfo_height())/2)/(area[3]-area[1]))
                        settle(.05)

            def click(w):
                reveal(w)
                w.focus_force()
                settle()
                pointer.click(w)
                settle()

            def label(text):
                return next(w for w in descendants(dialog) if isinstance(w, tk.Label) and w.cget("text") == text)

            def combo(values):
                return next(w for w in descendants(dialog) if isinstance(w, ttk.Combobox) and tuple(str(v) for v in w.cget("values")) == tuple(values))

            def button(text, top=dialog):
                return next(w for w in descendants(top) if isinstance(w, tk.Button) and w.cget("text") == text)

            def screenshot(name, top=dialog):
                settle()
                ImageGrab.grab(xdisplay=os.environ["DISPLAY"], bbox=bounds(top)).save(out / f"{name}.png")

            def geometry(widget):
                return list(bounds(widget))

            def nonoverlap(rectangles):
                return all(max(a[0], b[0]) >= min(a[2], b[2]) or max(a[1], b[1]) >= min(a[3], b[3])
                           for index, a in enumerate(rectangles) for b in rectangles[index+1:])

            def measurements():
                widgets = {
                    "fileHeading": label("文件命名"), "historyHeading": label("下载历史"),
                    "filePicker": combo(manager.STYLE_KEYS), "historyPicker": combo(("20", "50", "80", "150", "300")),
                    "spaceLabel": label("低空间提醒"), "logLabel": label("上限"),
                    "spacePicker": combo(("0", "1", "2", "5", "10", "20", "50")),
                    "logPicker": combo(("128", "256", "512", "1024", "2048")),
                    "spaceUnit": label("GB"), "logUnit": label("KB"),
                }
                return {key: geometry(w) for key, w in widgets.items()}

            def alignment(m):
                f, h = m["fileHeading"], m["historyHeading"]
                side_by_side = f[0] != h[0]
                return {
                    "fileHeadings": abs(f[1]-h[1]) <= 1 if side_by_side else h[1] >= m["filePicker"][3],
                    "numericLabelStart": abs(m["spaceLabel"][0]-m["logLabel"][0]) <= 1,
                    "numericPickerStart": abs(m["spacePicker"][0]-m["logPicker"][0]) <= 1,
                    "numericPickerEnd": abs(m["spacePicker"][2]-m["logPicker"][2]) <= 1,
                    "unitStart": abs(m["spaceUnit"][0]-m["logUnit"][0]) <= 1,
                }

            canvas.yview_moveto(0)
            settle()
            report["initialGeometry"] = measurements()
            checks.update(alignment(report["initialGeometry"]))
            screenshot("settings-top")
            reveal(combo(("0", "1", "2", "5", "10", "20", "50")))
            screenshot("space-row")
            reveal(combo(("128", "256", "512", "1024", "2048")))
            screenshot("limit-row")

            controls = [w for w in descendants(dialog) if isinstance(w, (tk.Button, tk.Checkbutton, ttk.Combobox))]
            assert len(controls) == 15
            body_controls = [w for w in controls if not isinstance(w, tk.Button)]
            fixed_controls = [w for w in controls if isinstance(w, tk.Button)]
            canvas.yview_moveto(0)
            settle()
            checks["controlsDoNotOverlap"] = nonoverlap([bounds(w) for w in body_controls]) and nonoverlap([bounds(w) for w in fixed_controls])

            def target_audit():
                receipts = []
                for w in controls:
                    reveal(w)
                    settle(.035)
                    receipts.append({
                        "text": str(w.get()) if isinstance(w, ttk.Combobox) else w.cget("text"),
                        "bounds": geometry(w), "width": w.winfo_width(), "height": w.winfo_height(),
                        "requestedWidth": w.winfo_reqwidth(), "hit": fully_visible(w, dialog),
                    })
                assert all(row["hit"] and row["width"] >= row["requestedWidth"]-2 and row["height"] >= 44 for row in receipts), receipts
                return receipts

            report["controls"] = target_audit()
            original = args.geometry
            wider = min(app.winfo_screenwidth()-40, 1400 if args.tk_scale > 2 else 960)
            narrower = min(app.winfo_screenwidth()-40, 680)
            report["resize"] = []
            for width in (narrower, wider if wider != narrower else narrower, int(original.split("x")[0])):
                dialog.geometry(f"{width}x{original.split('x')[1]}+0+0")
                settle(.16)
                m = measurements()
                assert all(alignment(m).values()), (width, m)
                target_audit()
                report["resize"].append({"width": width, "geometry": m})
            checks["resizePreservesAlignmentAndTargets"] = True

            # Reveal every visible-label widget in the one scroll surface;
            # the actual text request, not a guessed glyph width, must fit.
            labels = []
            for w in descendants(dialog):
                if not isinstance(w, tk.Label) or not w.winfo_manager() or not str(w.cget("text")).strip():
                    continue
                reveal(w)
                labels.append({"text": w.cget("text"), "actual": [w.winfo_width(), w.winfo_height()],
                               "requested": [w.winfo_reqwidth(), w.winfo_reqheight()],
                               "visible": fully_visible(w, dialog)})
            report["labels"] = labels
            checks["allLabelsReadable"] = all(l["visible"] and l["actual"][0] >= l["requested"][0]-2
                                               and l["actual"][1] >= l["requested"][1]-2 for l in labels)

            def traverse(reverse):
                first = button("外观")
                first.focus_force()
                settle()
                visited = {first}
                shift = pointer.x11.XKeysymToKeycode(pointer.d, pointer.x11.XStringToKeysym(b"Shift_L"))
                for _ in range(60):
                    if reverse:
                        pointer.xtst.XTestFakeKeyEvent(pointer.d, shift, 1, 0)
                    pointer.key("Tab")
                    if reverse:
                        pointer.xtst.XTestFakeKeyEvent(pointer.d, shift, 0, 0)
                        pointer.x11.XSync(pointer.d, 0)
                    settle(.045)
                    focused = dialog.focus_get()
                    if focused is first:
                        return len(set(controls) & visited)
                    assert focused and focused.winfo_toplevel() is dialog and focused not in visited
                    if focused in controls:
                        assert fully_visible(focused, dialog), bounds(focused)
                    visited.add(focused)
                raise AssertionError("settings focus cycle did not wrap")

            report["focusTour"] = [traverse(False), traverse(True)]
            checks["all15KeyboardBothDirections"] = report["focusTour"] == [15, 15]
            click(button("外观"))
            appearance = dialog._appearance_window
            screenshot("appearance", appearance)
            click(button("关闭", appearance))
            checks["appearanceFocusReturned"] = not appearance.winfo_exists() and dialog.focus_get() is button("外观")

            # Change only an existing history-count option in the disposable
            # workspace; the true popup click and Reset/Save semantics remain.
            field = combo(("20", "50", "80", "150", "300"))
            reveal(field)
            field.focus_force()
            settle()
            x, y, right, bottom = bounds(field)
            pointer.xtst.XTestFakeMotionEvent(pointer.d, -1, right-9, (y+bottom)//2, 0)
            pointer.xtst.XTestFakeButtonEvent(pointer.d, 1, 1, 0)
            pointer.xtst.XTestFakeButtonEvent(pointer.d, 1, 0, 0)
            pointer.x11.XSync(pointer.d, 0)
            settle()
            popup = app.tk.call("ttk::combobox::PopdownWindow", str(field))
            assert int(app.tk.call("winfo", "viewable", popup))

            def tcl_descendants(path):
                for child in app.tk.splitlist(app.tk.call("winfo", "children", path)):
                    yield child
                    yield from tcl_descendants(child)

            listbox = next(c for c in tcl_descendants(popup) if app.tk.call("winfo", "class", c) == "Listbox")
            app.tk.call(listbox, "see", 3)
            settle()
            x, y, width, height = map(int, app.tk.splitlist(app.tk.call(listbox, "bbox", 3)))
            px = int(app.tk.call("winfo", "rootx", listbox)) + x + min(width-1, 20)
            py = int(app.tk.call("winfo", "rooty", listbox)) + y + height//2
            assert str(app.tk.call("winfo", "containing", px, py)) == str(listbox)
            pointer.xtst.XTestFakeMotionEvent(pointer.d, -1, px, py, 0)
            pointer.xtst.XTestFakeButtonEvent(pointer.d, 1, 1, 0)
            pointer.xtst.XTestFakeButtonEvent(pointer.d, 1, 0, 0)
            pointer.x11.XSync(pointer.d, 0)
            settle()
            checks["selectedValueOnlyDraft"] = field.get() == "150" and load_workspace_preferences(engine) == DEFAULT_WORKSPACE_PREFERENCES
            click(button("保存设置"))
            expected = dict(DEFAULT_WORKSPACE_PREFERENCES, historyLimit=150)
            checks["saveChangedOnlyHistoryCount"] = load_workspace_preferences(engine) == expected
            click(button("恢复默认"))
            checks["resetOnlyDraft"] = field.get() == "80" and load_workspace_preferences(engine) == expected
            click(button("保存设置"))
            checks["savedDefaultsRestored"] = load_workspace_preferences(engine) == DEFAULT_WORKSPACE_PREFERENCES
            screenshot("restored-defaults")
            checks["noCallbackErrors"] = not errors
            assert all(checks.values()), checks
            report["passed"] = True
        finally:
            (out / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=1))
            pointer.close()
            app.destroy()


if __name__ == "__main__":
    main()
