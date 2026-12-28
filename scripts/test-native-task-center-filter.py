"""Actual native task-center state filters, visible-state search and popup focus.

Only synthetic history/presentation rows are used. No task action, download,
external account, URL, or user data is involved.
"""
from __future__ import annotations

import argparse
import copy
import json
import os
from pathlib import Path
import runpy
import sys
import tempfile
import time
import tkinter as tk
from tkinter import ttk
import traceback

from PIL import ImageGrab
from native_test_runtime import isolated_runtime, task_center_model_values

SOURCE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SOURCE / "local-engine"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--screens", required=True, type=Path)
    parser.add_argument("--appearance", choices=("light", "dark"), default="light")
    parser.add_argument("--geometry", default="1120x720")
    parser.add_argument("--tk-scale", type=float, default=1.333)
    args = parser.parse_args()
    out = args.screens.resolve()
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="galaxy-task-filter-") as tmp:
        os.environ.update(isolated_runtime(Path(tmp) / "runtime"))
        from desktop_appearance import save_mode

        save_mode(args.appearance)
        original_init = tk.Tk.__init__

        def scaled(w, *a, **k):
            original_init(w, *a, **k)
            w.tk.call("tk", "scaling", args.tk_scale)

        tk.Tk.__init__ = scaled
        import entrypoint, task_center
        from desktop_hooks import show_desktop_presenter

        history_items = [
            {"id": "history-completed", "state": "completed", "fileName": "Fixture E", "finishedAt": "2026-12-27T00:00:00Z"},
            {"id": "history-failed", "state": "failed", "fileName": "Fixture F", "finishedAt": "2026-12-27T00:00:01Z"},
            {"id": "history-cancelled", "state": "cancelled", "fileName": "Fixture G", "finishedAt": "2026-12-27T00:00:02Z"},
        ]
        task_center.load_history = lambda *_: history_items
        presentation_rows = [
            {"key": "fixture-" + state, "kind": "presentation-only", "state": state, "label": label,
             "detail": "Synthetic display-only state.", "when": "—"}
            for state, label in (
                ("active", "Fixture A"), ("queued", "Fixture B"), ("paused", "Fixture C"),
                ("interrupted", "Fixture D"), ("vendor_state_x", "Fixture H"),
            )
        ]
        original_rows = task_center._task_rows
        task_center._task_rows = lambda window, engine: [*presentation_rows, *original_rows(window, engine)]
        pristine = copy.deepcopy((history_items, presentation_rows))
        engine = entrypoint.engine
        pointer_class = runpy.run_path(str(SOURCE / "scripts/test-native-media-cleanup-batch-ui.py"))["Pointer"]
        pointer = pointer_class()
        app = engine.EngineWindow(None)
        app.geometry("1366x900+0+0")
        app.update()
        errors = []
        app.report_callback_exception = lambda *exc: errors.append("".join(traceback.format_exception(*exc)))
        report = {"theme": args.appearance, "geometry": args.geometry, "scale": args.tk_scale, "checks": {}, "errors": errors}
        checks = report["checks"]

        def settle(seconds=.075):
            deadline = time.monotonic() + seconds
            while time.monotonic() < deadline:
                app.update()
                time.sleep(.005)

        def descendants(widget):
            for child in widget.winfo_children():
                yield child
                yield from descendants(child)

        def bounds(w):
            x, y = w.winfo_rootx(), w.winfo_rooty()
            return x, y, x+w.winfo_width(), y+w.winfo_height()

        try:
            show_desktop_presenter(app, "history")
            dialog = app._task_center_window
            dialog.geometry(args.geometry + "+5+5")
            settle(.2)
            tree = next(w for w in descendants(dialog) if isinstance(w, ttk.Treeview))
            selector = next(w for w in descendants(dialog) if isinstance(w, ttk.Combobox))
            search = next(w for w in descendants(dialog) if isinstance(w, tk.Entry))
            detail = next(w for w in descendants(dialog) if isinstance(w, tk.Text))
            legacy = dialog._task_center_filter_var
            current_id = dialog._task_center_get_filter_id
            set_id = dialog._task_center_set_filter_id

            def screenshot(name):
                settle()
                ImageGrab.grab(xdisplay=os.environ["DISPLAY"], bbox=bounds(dialog)).save(out / f"{name}.png")

            def labels():
                return [task_center_model_values(tree,i)[4] for i in tree.get_children()]

            def filter_click(index):
                """Use actual X11 mouse on the native combobox popup item."""
                selector.focus_force()
                settle()
                x, y, right, bottom = bounds(selector)
                pointer.xtst.XTestFakeMotionEvent(pointer.d, -1, right-9, (y+bottom)//2, 0)
                pointer.xtst.XTestFakeButtonEvent(pointer.d, 1, 1, 0)
                pointer.xtst.XTestFakeButtonEvent(pointer.d, 1, 0, 0)
                pointer.x11.XSync(pointer.d, 0)
                settle()
                popup = app.tk.call("ttk::combobox::PopdownWindow", str(selector))
                assert int(app.tk.call("winfo", "viewable", popup))

                def tcl_children(path):
                    for child in app.tk.splitlist(app.tk.call("winfo", "children", path)):
                        yield child
                        yield from tcl_children(child)

                listbox = next(c for c in tcl_children(popup) if app.tk.call("winfo", "class", c) == "Listbox")
                app.tk.call(listbox, "see", index)
                settle(.03)
                x, y, w, h = map(int, app.tk.splitlist(app.tk.call(listbox, "bbox", index)))
                px = int(app.tk.call("winfo", "rootx", listbox)) + x + min(20, w-1)
                py = int(app.tk.call("winfo", "rooty", listbox)) + y + h//2
                assert str(app.tk.call("winfo", "containing", px, py)) == str(listbox)
                pointer.xtst.XTestFakeMotionEvent(pointer.d, -1, px, py, 0)
                pointer.xtst.XTestFakeButtonEvent(pointer.d, 1, 1, 0)
                pointer.xtst.XTestFakeButtonEvent(pointer.d, 1, 0, 0)
                pointer.x11.XSync(pointer.d, 0)
                settle()
                assert selector.current() == index
                assert not errors, errors

            def select_row(label):
                iid = next(i for i in tree.get_children() if task_center_model_values(tree,i)[4] == label)
                tree.see(iid)
                settle()
                x, y, w, h = tree.bbox(iid, "state")
                px = tree.winfo_rootx()+x+w//2
                py = tree.winfo_rooty()+y+h//2
                assert tree.identify_row(y+h//2) == iid
                pointer.xtst.XTestFakeMotionEvent(pointer.d, -1, px, py, 0)
                pointer.xtst.XTestFakeButtonEvent(pointer.d, 1, 1, 0)
                pointer.xtst.XTestFakeButtonEvent(pointer.d, 1, 0, 0)
                pointer.x11.XSync(pointer.d, 0)
                settle()
                assert tree.selection() == (iid,)

            canonical_rows = dict(active=["Fixture A"], queued=["Fixture B"], paused=["Fixture C"],
                                  interrupted=["Fixture D"], completed=["Fixture E"], failed=["Fixture F"],
                                  cancelled=["Fixture G"])
            canonical_rows[""] = ["Fixture A", "Fixture B", "Fixture C", "Fixture D", "Fixture H", "Fixture E", "Fixture F", "Fixture G"]
            summary = next(w for w in descendants(dialog) if isinstance(w, tk.Label) and "textvariable" in w.keys()
                           and w.cget("textvariable") and str(w.getvar(w.cget("textvariable"))).startswith("当前 "))
            initial_summary = str(summary.getvar(summary.cget("textvariable")))
            report["popupFilters"] = []
            for index, (display, state_id) in enumerate(task_center.FILTERS.items()):
                filter_click(index)
                assert legacy.get() == selector.get() == display and current_id() == state_id
                assert labels() == canonical_rows[state_id]
                assert str(summary.getvar(summary.cget("textvariable"))) == initial_summary
                report["popupFilters"].append({"id": state_id, "display": display, "rows": labels()})
            checks["allEightActualPopupItems"] = True
            assert set_id("")
            select_row("Fixture E")
            assert "Fixture E" in detail.get("1.0", "end-1c")
            filter_click(tuple(task_center.FILTERS).index("失败"))
            checks["hiddenSelectionDoesNotLeaveStaleDetail"] = not tree.selection() and "Fixture E" not in detail.get("1.0", "end-1c")

            # Existing Chinese programmatic callers and canonical callers
            # retain their meaning; neither invalid text nor ID means All.
            legacy.set("失败")
            settle()
            assert current_id() == "failed" and labels() == ["Fixture F"]
            writes = []
            trace = legacy.trace_add("write", lambda *_: writes.append(legacy.get()))
            try:
                legacy.set("Waiting")
                settle()
                checks["invalidDisplayKeepsLastFilter"] = (current_id() == "failed" and legacy.get() == selector.get() == "失败"
                                                          and labels() == ["Fixture F"] and 0 < len(writes) <= 2)
            finally:
                legacy.trace_remove("write", trace)
            checks["invalidCanonicalKeepsLastFilter"] = not set_id("unknown-state") and current_id() == "failed" and labels() == ["Fixture F"]
            try:
                task_center._show_task_center(app, engine, "not-a-filter")
            except ValueError:
                checks["invalidRouteRejected"] = current_id() == "failed" and labels() == ["Fixture F"]
            else:
                checks["invalidRouteRejected"] = False
            task_center._show_task_center(app, engine, "完成")
            settle()
            checks["legacyRouteStillWorks"] = current_id() == "completed" and labels() == ["Fixture E"]
            show_desktop_presenter(app, "queue")
            settle()
            checks["queueRouteUsesCanonicalId"] = app._task_center_window is dialog and current_id() == "queued" and legacy.get() == "等待" and labels() == ["Fixture B"]
            screenshot("queue-route")
            checks["explicitAllRestoresEveryRow"] = set_id("") and labels() == canonical_rows[""]

            # Chinese Entry insertion exercises the native trace, not an
            # emulated OS IME. English canonical search uses actual key input.
            for text, expected, name in (
                ("完成", ["Fixture E"], "searchCompletedChinese"),
                ("当前", ["Fixture A"], "searchActiveRangeLabel"),
                ("进行中", ["Fixture A"], "searchActiveStateLabel"),
                ("vendor_state_x", ["Fixture H"], "searchUnknownCanonical"),
            ):
                search.delete(0, "end")
                search.insert(0, text)
                settle()
                checks[name] = labels() == expected
                if name == "searchCompletedChinese":
                    screenshot("visible-state-search")
                if name == "searchUnknownCanonical":
                    assert tree.item(tree.get_children()[0], "values")[0] == "vendor_state_x"
            search.delete(0, "end")
            search.focus_force()
            settle()
            for key in "completed":
                pointer.key(key)
            settle()
            checks["searchCanonicalWithRealKeys"] = search.get() == "completed" and labels() == ["Fixture E"]
            screenshot("canonical-state-search")
            search.delete(0, "end")
            settle()

            def traverse(reverse=False):
                search.focus_force()
                settle()
                seen = {search}
                shift = pointer.x11.XKeysymToKeycode(pointer.d, pointer.x11.XStringToKeysym(b"Shift_L"))
                for _ in range(30):
                    if reverse:
                        pointer.xtst.XTestFakeKeyEvent(pointer.d, shift, 1, 0)
                    pointer.key("Tab")
                    if reverse:
                        pointer.xtst.XTestFakeKeyEvent(pointer.d, shift, 0, 0)
                        pointer.x11.XSync(pointer.d, 0)
                    settle(.04)
                    focused = dialog.focus_get()
                    if focused is search:
                        return {selector, tree, detail}.issubset(seen)
                    assert focused and focused.winfo_toplevel() is dialog and focused not in seen
                    if isinstance(focused, tk.Button):
                        assert focused.cget("state") != "disabled"
                    seen.add(focused)
                return False

            checks["keyboardForward"] = traverse()
            checks["keyboardReverse"] = traverse(True)
            checks["fixtureStatesUnchanged"] = (history_items, presentation_rows) == pristine
            checks["fullHorizontalView"] = tree.xview() == (0., 1.)
            checks["noPopupCallbackErrors"] = not errors
            assert all(checks.values()), checks
            report["passed"] = True
            screenshot("restored")
        finally:
            (out / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
            pointer.close()
            app.destroy()


if __name__ == "__main__":
    main()
