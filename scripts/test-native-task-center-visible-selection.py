"""Actual X11 task-center viewport continuity on at most 300 history records."""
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

SOURCE = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(SOURCE / "local-engine"), str(SOURCE / "scripts")]
from native_test_runtime import (
    isolated_runtime, task_center_model_values, TaskCenterProjectionGeometryMismatch,
)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--screens", required=True, type=Path)
    parser.add_argument("--appearance", choices=("light", "dark"), default="light")
    parser.add_argument("--geometry", default="1120x720")
    parser.add_argument("--tk-scale", type=float, default=1.333)
    parser.add_argument("--history-rows", type=int, choices=(100, 300), default=300)
    args = parser.parse_args()
    out = args.screens.resolve()
    out.mkdir(parents=True, exist_ok=True)
    count = args.history_rows
    with tempfile.TemporaryDirectory(prefix="galaxy-task-viewport-") as tmp:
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

        # Only synthetic terminal-history records and three display rows.
        records = [
            {"id": f"history-{i:05}", "state": "failed" if i % 5 == 0 else "completed",
             "fileName": f"Fixture Sample {i:05}", "finishedAt": "2026-12-27T07:20:00Z", "detail": "Synthetic activity."}
            for i in range(count)
        ]
        waiting = [
            {"key": f"queued-{i}", "kind": "queued", "state": "queued", "jobId": f"visual-only-{i}",
             "label": f"Queue item {i}", "when": f"#{i+1}", "detail": "Synthetic row."}
            for i in range(3)
        ]
        pristine = copy.deepcopy((waiting, records))
        task_center.load_history = lambda *_: records
        task_center._task_rows = lambda window, engine: [*waiting, *task_center._history_rows(engine)]
        pointer_class = runpy.run_path(str(SOURCE / "scripts/test-native-media-cleanup-batch-ui.py"))["Pointer"]
        pointer = pointer_class()
        app = entrypoint.engine.EngineWindow(None)
        app.geometry("1366x900+0+0")
        app.update()
        errors = []
        app.report_callback_exception = lambda *exc: errors.append("".join(traceback.format_exception(*exc)))
        report = {"historyRows": count, "appearance": args.appearance, "geometry": args.geometry, "scale": args.tk_scale, "checks": {}, "errors": errors}
        checks = report["checks"]

        def settle(seconds=.06):
            until = time.monotonic() + seconds
            while time.monotonic() < until:
                app.update()
                time.sleep(.005)

        def descendants(widget):
            for child in widget.winfo_children():
                yield child
                yield from descendants(child)

        def bounds(w):
            x, y = w.winfo_rootx(), w.winfo_rooty()
            return x, y, x+w.winfo_width(), y+w.winfo_height()

        def click(x, y, button=1):
            pointer.xtst.XTestFakeMotionEvent(pointer.d, -1, x, y, 0)
            pointer.xtst.XTestFakeButtonEvent(pointer.d, button, 1, 0)
            pointer.xtst.XTestFakeButtonEvent(pointer.d, button, 0, 0)
            pointer.x11.XSync(pointer.d, 0)
            settle()

        def fake_modifier(name, down):
            code = pointer.x11.XKeysymToKeycode(pointer.d, pointer.x11.XStringToKeysym(name.encode("ascii")))
            assert code
            pointer.xtst.XTestFakeKeyEvent(pointer.d, code, int(down), 0)
            pointer.x11.XSync(pointer.d, 0)

        try:
            show_desktop_presenter(app, "history")
            dialog = app._task_center_window
            dialog.geometry(args.geometry + "+5+5")
            settle(.2)
            tree = next(w for w in descendants(dialog) if isinstance(w, ttk.Treeview))
            selector = next(w for w in descendants(dialog) if isinstance(w, ttk.Combobox))
            search = next(w for w in descendants(dialog) if isinstance(w, tk.Entry))

            def name(index):
                return f"Fixture Sample {index:05}"

            def snapshot():
                chosen = [task_center_model_values(tree,i)[4] for i in tree.selection()]
                cursor = tree.focus()
                return {"selected": chosen, "focus": task_center_model_values(tree,cursor)[4] if cursor else "",
                        "focusBox": list(tree.bbox(cursor)) if cursor else [],
                        "selectedBoxes": {task_center_model_values(tree,i)[4]: list(tree.bbox(i)) for i in tree.selection()},
                        "xview": list(tree.xview()), "yview": list(tree.yview()), "rows": len(tree.get_children())}

            def screenshot(tag):
                settle()
                ImageGrab.grab(xdisplay=os.environ["DISPLAY"], bbox=bounds(dialog)).save(out / f"{tag}.png")

            def select(index, multiple=False):
                iid = next(i for i in tree.get_children() if task_center_model_values(tree,i)[4] == name(index))
                tree.see(iid)
                settle()
                x, y, w, h = tree.bbox(iid, "state")
                px = tree.winfo_rootx()+x+w//2
                py = tree.winfo_rooty()+y+h//2
                assert tree.identify_row(y+h//2) == iid and app.winfo_containing(px, py) is tree
                if multiple:
                    fake_modifier("Control_L", True)
                try:
                    click(px, py)
                finally:
                    if multiple:
                        fake_modifier("Control_L", False)
                assert iid in tree.selection(), snapshot()
                if not multiple:
                    assert tree.focus() == iid, snapshot()

            def filter_click(display):
                index = tuple(task_center.FILTERS).index(display)
                selector.focus_force()
                settle()
                x, y, right, bottom = bounds(selector)
                click(right-9, (y+bottom)//2)
                popup = app.tk.call("ttk::combobox::PopdownWindow", str(selector))
                assert int(app.tk.call("winfo", "viewable", popup))

                def tcl_children(path):
                    for child in app.tk.splitlist(app.tk.call("winfo", "children", path)):
                        yield child
                        yield from tcl_children(child)

                lb = next(c for c in tcl_children(popup) if app.tk.call("winfo", "class", c) == "Listbox")
                app.tk.call(lb, "see", index)
                settle(.03)
                x, y, w, h = map(int, app.tk.splitlist(app.tk.call(lb, "bbox", index)))
                px = int(app.tk.call("winfo", "rootx", lb))+x+min(w-1, 20)
                py = int(app.tk.call("winfo", "rooty", lb))+y+h//2
                assert str(app.tk.call("winfo", "containing", px, py)) == str(lb)
                click(px, py)
                assert selector.current() == index and selector.get() == display
                assert not errors, errors

            def wheel_to_end():
                x, y, r, b = bounds(tree)
                pointer.xtst.XTestFakeMotionEvent(pointer.d, -1, (x+r)//2, (y+b)//2, 0)
                for _ in range(count+5):
                    pointer.xtst.XTestFakeButtonEvent(pointer.d, 5, 1, 0)
                    pointer.xtst.XTestFakeButtonEvent(pointer.d, 5, 0, 0)
                pointer.x11.XSync(pointer.d, 0)
                settle(.15)
                assert tree.yview()[1] == 1.0, tree.yview()

            high = (int(count*.72)//5)*5
            low = 15
            assert high % 5 == low % 5 == 0
            filtered_names = [name(i) for i in range(0, count, 5)]
            report["cases"] = {}

            def case(key, before, after):
                report["cases"][key] = {"before": before, "after": after}

            # The initial responsive resize can leave deliberately deferred
            # offscreen projections. Audit the actual viewport immediately;
            # only honest, measured offscreen geometry mismatches may wait.
            started = time.monotonic()
            deadline = started + 2.0
            expected = [
                ("等待", "—", "—", f"#{i+1}", f"Queue item {i}", "—")
                for i in range(3)
            ] + [
                ("失败" if i % 5 == 0 else "完成", "—", "—", None, name(i), "—")
                for i in range(count)
            ]
            expected_iids = tuple(str(i) for i in range(len(expected)))
            audit = report["initialProjectionAudit"] = {
                "deadlineSeconds": 2.0, "rows": len(expected), "passes": 0,
                "firstPending": None, "lastPending": None, "allRowsMeasured": 0,
            }
            while True:
                audit["passes"] += 1
                assert tuple(tree.get_children()) == expected_iids
                assert tree.winfo_viewable() and tree.winfo_height() > 0
                # Include any partially visible boundary row. Native hit
                # testing supplements bbox intersection rather than using a
                # full-row-only test or a product projection-batch flag.
                boxes = {iid: tuple(tree.bbox(iid)) for iid in expected_iids}
                visible = {
                    iid for iid, box in boxes.items()
                    if box and box[1] < tree.winfo_height() and box[1] + box[3] > 0
                }
                visible.update(tree.identify_row(y) for y in range(tree.winfo_height()))
                visible.discard("")
                assert visible and visible <= set(expected_iids), visible
                if audit["passes"] == 1:
                    audit["firstVisible"] = {iid: boxes[iid] for iid in expected_iids if iid in visible}
                for iid in expected_iids:
                    if iid in visible:
                        task_center_model_values(tree, iid)

                # A projection exception must not postpone a loss of row
                # identity, order, canonical text, or a non-projected field.
                # These expectations come directly from this synthetic fixture.
                history_times = set()
                for iid, canonical in zip(expected_iids, expected):
                    raw = tuple(map(str, dialog._task_center_row_values(iid)))
                    shown = tuple(map(str, tree.item(iid, "values")))
                    assert len(raw) == len(shown) == 6, (iid, raw, shown)
                    assert all(actual == wanted for actual, wanted in zip(raw, canonical)
                               if wanted is not None), (iid, canonical, raw)
                    if canonical[3] is None:
                        assert raw[3] in ("12-27 07:20 UTC", "07:20 UTC"), (iid, raw)
                        history_times.add(raw[3])
                    assert all(shown[index] == raw[index] for index in (0, 2, 3)), (iid, raw, shown)
                assert len(history_times) == 1, history_times
                assert (waiting, records) == pristine
                assert not errors, errors

                pending = []
                for iid in expected_iids:
                    if iid in visible:
                        continue
                    try:
                        task_center_model_values(tree, iid)
                    except TaskCenterProjectionGeometryMismatch as exc:
                        pending.append((iid, str(exc)))
                elapsed = time.monotonic() - started
                if pending:
                    first_iid, first_error = pending[0]
                    detail = {"iid": first_iid, "bbox": boxes[first_iid],
                              "elapsedSeconds": elapsed, "count": len(pending),
                              "error": first_error}
                    if audit["firstPending"] is None:
                        audit["firstPending"] = detail
                        print("initial offscreen projection pending:", json.dumps(detail, ensure_ascii=False), flush=True)
                    audit["lastPending"] = detail
                assert time.monotonic() <= deadline, ("initial projection timeout", audit)
                if not pending:
                    # No event pump between these exhaustive measurements:
                    # all rows and all six actual values must now pass the
                    # original strict helper together, before any interaction.
                    for iid in expected_iids:
                        task_center_model_values(tree, iid)
                        audit["allRowsMeasured"] += 1
                    audit["elapsedSeconds"] = time.monotonic() - started
                    assert time.monotonic() <= deadline, ("initial projection audit timeout", audit)
                    print("initial projection settled:", json.dumps(audit, ensure_ascii=False), flush=True)
                    break
                app.update()
                time.sleep(.005)

            select(high)
            before = snapshot()
            screenshot("visible-before")
            filter_click("失败")
            after = snapshot()
            screenshot("visible-after")
            case("visibleSelectionSurvives", before, after)
            checks["visibleSurvivorStaysOnScreen"] = bool(before["focusBox"] and after["focusBox"])
            checks["logicalSelectionUnchanged"] = after["focus"] == name(high) and after["selected"] == [name(high)]
            checks["filteredOrderUnchanged"] = [task_center_model_values(tree,i)[4] for i in tree.get_children()] == filtered_names

            # When the person scrolled away deliberately, preserve that
            # viewport instead of jumping back to an old selection.
            filter_click("全部")
            select(low)
            wheel_to_end()
            before = snapshot()
            assert before["focus"] == name(low) and not before["focusBox"]
            filter_click("失败")
            after = snapshot()
            case("previouslyOffscreen", before, after)
            checks["offscreenSelectionNotPulledBack"] = (after["focus"] == name(low) and after["selected"] == [name(low)]
                                                        and not after["focusBox"] and after["yview"][1] == 1.0)
            screenshot("offscreen-intent")

            filter_click("全部")
            select(high+1)
            before = snapshot()
            filter_click("失败")
            after = snapshot()
            case("focusFilteredOut", before, after)
            checks["filteredOutFocusNotReused"] = bool(before["focusBox"]) and not after["selected"] and not after["focus"]

            # Two selections remain, but only the previously visible,
            # surviving focused row anchors the viewport.
            filter_click("全部")
            select(high)
            select(low, multiple=True)
            # Tk's Control-click extends selection without moving its
            # logical cursor. Return to the original focused high row.
            assert snapshot()["focus"] == name(high)
            tree.see(tree.focus())
            settle()
            before = snapshot()
            assert set(before["selected"]) == {name(low), name(high)} and before["focus"] == name(high)
            filter_click("失败")
            after = snapshot()
            case("multiSelectionVisibleCursor", before, after)
            checks["multiSelectedLogicalRowsRemain"] = set(after["selected"]) == {name(low), name(high)} and after["focus"] == name(high)
            checks["multiVisibleCursorOnlyAnchors"] = bool(after["focusBox"]) and not after["selectedBoxes"].get(name(low))
            screenshot("multi-visible")

            # If the cursor disappears, a different surviving selected row
            # must not become an automatic scroll anchor.
            filter_click("全部")
            select(high+1)
            select(low, multiple=True)
            assert snapshot()["focus"] == name(high+1)
            tree.see(tree.focus())
            settle()
            before = snapshot()
            filter_click("失败")
            after = snapshot()
            case("multiFocusFilteredOut", before, after)
            checks["otherSelectionNotPromoted"] = after["selected"] == [name(low)] and not after["focus"] and not after["selectedBoxes"].get(name(low))
            screenshot("multi-filtered-out")

            filter_click("全部")
            search.focus_force()
            settle()
            pointer.key("f")
            settle()
            assert len(tree.get_children()) == count
            select(high)
            before = snapshot()
            search.focus_force()
            settle()
            pointer.key("i")
            settle()
            after = snapshot()
            case("sameResultQuery", before, after)
            checks["sameResultQueryKeepsViewport"] = before["selected"] == after["selected"] and before["focus"] == after["focus"] and before["yview"] == after["yview"]
            tree.focus_force()
            settle()
            pointer.key("Down")
            settle()
            checks["directionAfterSameResult"] = snapshot()["selected"] == [name(high+1)]
            search.delete(0, "end")
            settle()

            # A deliberately enlarged non-fitting column retains horizontal
            # scroll position when a visible cursor needs vertical revealing.
            select(high)
            original_width = int(tree.column("task", "width"))
            tree.column("task", width=max(1300, original_width+500))
            tree.xview_moveto(.5)
            settle()
            before = snapshot()
            assert before["focusBox"] and before["xview"] != [0.0, 1.0]
            filter_click("失败")
            after = snapshot()
            case("manualHorizontalViewport", before, after)
            checks["horizontalViewportPreserved"] = before["xview"] == after["xview"]
            checks["manualWidthPreserved"] = int(tree.column("task", "width")) == max(1300, original_width+500)
            checks["horizontalScrollStillAllowsVerticalAnchor"] = bool(after["focusBox"]) and after["focus"] == name(high)
            tree.column("task", width=original_width)
            tree.xview_moveto(0)
            settle()
            checks["fixtureDataUnchanged"] = (waiting, records) == pristine
            checks["noCallbackErrors"] = not errors
            report["passed"] = all(checks.values())
        finally:
            (out / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
            pointer.close()
            app.destroy()
        assert report["passed"], checks


if __name__ == "__main__":
    main()
