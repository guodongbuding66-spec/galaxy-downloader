"""Real waiting row pointer/keyboard actions and layout on owned paused jobs.

The existing scheduler/admission and actual row commands are untouched by the
fixture. A fail-closed transfer adapter records any accidental dispatch;
no external service, media, authentication or download is used.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import runpy
import sys
import tempfile
import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import font as tkfont
from unittest.mock import patch

from PIL import ImageGrab
ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "local-engine"), str(ROOT / "scripts")]
from native_test_runtime import isolated_runtime

LABELS = {"A": "Owned fixture A", "B": "Owned fixture B", "C": "Owned fixture C",
          "D": "Owned fixture D 中文长标题尺寸与顺序完整显示边界",
          **{k: "Owned fixture "+k for k in "EFGHI"}}
COMMAND_LABELS = {
    "up": {"↑", "↑ 上移", "上移"},
    "down": {"↓", "↓ 下移", "下移"},
    "remove": {"×", "移除", "× 移除"},
}


def run(args):
    out = args.screens.resolve()
    out.mkdir(parents=True, exist_ok=False)
    checks, screens, errors, snapshots, dispatches = {}, [], [], [], []
    report = {"theme": args.theme, "geometry": args.geometry, "tkScale": args.tk_scale,
              "checks": checks, "screens": screens, "errors": errors, "states": snapshots, "unexpectedDispatches": dispatches,
              "sourceHashes": {name: hashlib.sha256((ROOT / "local-engine" / name).read_bytes()).hexdigest()
                               for name in ("_desktop_ui_impl.py", "desktop_extras.py", "desktop_native_v17.py")}}
    with tempfile.TemporaryDirectory(prefix="owned-queue-target-", dir=out.parent) as tmp:
        os.environ.update(isolated_runtime(Path(tmp) / "runtime"))
        os.environ["REDUCE_MOTION"] = "1"
        from desktop_appearance import read_mode, save_mode
        if args.theme == "light":
            save_mode("light")
        assert read_mode() == args.theme
        real_init = tk.Tk.__init__

        def scaled(w, *a, **kw):
            real_init(w, *a, **kw)
            w.tk.call("tk", "scaling", args.tk_scale)

        tk.Tk.__init__ = scaled
        import entrypoint
        engine = entrypoint.engine
        app = engine.EngineWindow(None)
        app.geometry(args.geometry + "+10+10")
        helper = runpy.run_path(str(ROOT / "scripts/test-native-media-cleanup-batch-ui.py"))
        Pointer, descendants, bounds, fully_visible = (helper[k] for k in ("Pointer", "descendants", "bounds", "fully_visible"))
        pointer = Pointer()
        app.report_callback_exception = lambda *exc: errors.append(str(exc[1]))
        app.tk.createcommand("bgerror", lambda msg: errors.append(str(msg)))
        source_base = "https://1.1.1.1/owned-queue-target/"
        owned = {source_base + k for k in LABELS}

        class ForbiddenTransfer:
            def __init__(self, _options):
                dispatches.append("unexpected real worker admission")
                raise AssertionError("No download should start while testing the paused waiting list")

        def settle(seconds=.075):
            end = time.monotonic() + seconds
            while time.monotonic() < end:
                app.update()
                time.sleep(.008)

        def wait(pred, timeout=7):
            end = time.monotonic() + timeout
            while time.monotonic() < end:
                settle(.025)
                if pred():
                    return
            raise AssertionError(("timeout", app._queue_count_var.get(), order()))

        def reveal(widget):
            p = widget.master
            while p is not None and not isinstance(p, tk.Canvas):
                p = p.master
            if isinstance(p, tk.Canvas):
                region = p.bbox("all")
                assert region
                top = p.canvasy(widget.winfo_rooty() - p.winfo_rooty())
                p.yview_moveto((top - region[1] - (p.winfo_height() - widget.winfo_height()) / 2) / (region[3] - region[1]))
                settle(.075)

        def hit(widget, edges=True):
            reveal(widget)
            if not fully_visible(widget, app):
                return False
            x, y, r, b = bounds(widget)
            if not edges:
                return True
            return all(app.winfo_containing(px, py) is widget
                       for px, py in ((x+4, (y+b)//2), (r-5, (y+b)//2), ((x+r)//2, y+4), ((x+r)//2, b-5)))

        def click(widget):
            assert hit(widget), ("actual target unreachable", str(widget), bounds(widget))
            widget.focus_force()
            settle(.045)
            pointer.click(widget)
            settle(.10)

        def key(widget, keysym):
            assert hit(widget)
            widget.focus_force()
            settle(.04)
            pointer.key(keysym)
            settle(.13)

        def shift_tab():
            shift = pointer.x11.XKeysymToKeycode(pointer.d, pointer.x11.XStringToKeysym(b"Shift_L"))
            tab = pointer.x11.XKeysymToKeycode(pointer.d, pointer.x11.XStringToKeysym(b"Tab"))
            for code, down in ((shift, 1), (tab, 1), (tab, 0), (shift, 0)):
                pointer.xtst.XTestFakeKeyEvent(pointer.d, code, down, 0)
            pointer.x11.XSync(pointer.d, 0)

        def shot(name, target=None):
            if target is not None:
                reveal(target)
            settle(.075)
            p = out / (name+".png")
            ImageGrab.grab(xdisplay=os.environ["DISPLAY"], bbox=bounds(app)).save(p)
            screens.append(p.name)

        def order():
            with app._queue_lock:
                return [item.job.source_url.removeprefix(source_base) for item in app.pending_jobs]

        def submit(identity):
            replies = []
            caller = threading.Thread(target=lambda: replies.append(app.submit_bridge_job({
                "sourceUrl": source_base+identity, "displayTitle": LABELS[identity],
                "includeAudio": False, "browser": "none"})))
            caller.start()
            wait(lambda: bool(replies))
            caller.join(4)
            assert replies[0].code == "QUEUED" and replies[0].accepted, replies[0]

        def row(identity):
            prefix = "Owned fixture " + identity
            return next((w for w in app._queue_panel.winfo_children()
                         if any(isinstance(c, tk.Label) and str(c.cget("text")).startswith(prefix) for c in descendants(w))), None)

        def button(identity, action):
            r = row(identity)
            if r is None:
                return None
            return next((w for w in descendants(r) if isinstance(w, tk.Button) and w.cget("text") in COMMAND_LABELS[action]), None)

        def focused():
            raw = str(app.tk.call("focus"))
            for identity in order():
                for action in COMMAND_LABELS:
                    target = button(identity, action)
                    if target is not None and str(target) == raw:
                        return [identity, action]
            if raw == str(app._queue_pause_button):
                return ["queue", "pause"]
            return ["other", raw]

        def measure(identity, action):
            w = button(identity, action)
            assert w is not None
            visible = hit(w)
            f = tkfont.Font(master=app, font=w.cget("font"))
            wr = bounds(w); rr = bounds(row(identity))
            return {"label": w.cget("text"), "width": w.winfo_width(), "height": w.winfo_height(),
                    "textWidth": f.measure(w.cget("text")), "hit": visible,
                    "bounds": wr, "state": w.cget("state"),
                    "relativeBounds": [wr[0]-rr[0],wr[1]-rr[1],wr[2]-rr[0],wr[3]-rr[1]],
                    "rowSize": [rr[2]-rr[0],rr[3]-rr[1]], "identity": str(w), "rowBounds": rr}

        def layout(identity):
            r = row(identity)
            assert r is not None
            text_labels = [w for w in descendants(r) if isinstance(w, tk.Label)
                           and (str(w.cget("text")).startswith("Owned fixture") or str(w.cget("text")) == "1.1.1.1")]
            actual = []
            for label in text_labels:
                reveal(label)
                lr = bounds(label); rr = bounds(r)
                actual.append({"text": label.cget("text"), "visible": fully_visible(label, app),
                               "width": label.winfo_width(), "reqWidth": label.winfo_reqwidth(),
                               "height": label.winfo_height(), "reqHeight": label.winfo_reqheight(),
                               "relativeBounds": [lr[0]-rr[0],lr[1]-rr[1],lr[2]-rr[0],lr[3]-rr[1]],
                               "rowSize": [rr[2]-rr[0],rr[3]-rr[1]], "bounds": lr})
            return actual

        def record(name):
            item = {"case": name, "order": order(), "focus": focused(),
                    "count": app._queue_count_var.get(), "paused": app.bridge_status()["queuePaused"], "controls": {}, "text": {}}
            for identity in order():
                for action in COMMAND_LABELS:
                    if button(identity, action) is not None:
                        item["controls"][identity+":"+action] = measure(identity, action)
                item["text"][identity] = layout(identity)
            snapshots.append(item)
            return item

        def require_targets(item):
            return all(a["hit"] and a["width"] >= 44 and a["height"] >= 44
                       and a["width"] >= a["textWidth"]+10
                       for a in item["controls"].values())

        def require_readable(item):
            return all(label["visible"] and label["width"] >= label["reqWidth"]-2 and label["height"] >= label["reqHeight"]-2
                       for labels in item["text"].values() for label in labels)

        def no_row_overlap(item):
            for id_, labels in item["text"].items():
                widgets = labels + [a for key, a in item["controls"].items() if key.startswith(id_+":")]
                for index, widget in enumerate(widgets):
                    x1,y1,x2,y2 = widget["relativeBounds"]
                    width,height = widget["rowSize"]
                    if not (0 <= x1 < x2 <= width and 0 <= y1 < y2 <= height):
                        return False
                    for other in widgets[index+1:]:
                        l,t,r,b = other["relativeBounds"]
                        if max(l,x1) < min(r,x2) and max(t,y1) < min(b,y2):
                            return False
            return True

        def displayed_order():
            keys = {str(row(k)): k for k in LABELS if row(k) is not None}
            # Check the actual mapped, non-overlapping vertical row order
            # (the list can use pack or grid), not just Tk manager order.
            displayed = [w for w in app._queue_panel.winfo_children()
                         if str(w) in keys and w.winfo_ismapped()]
            displayed.sort(key=lambda w: w.winfo_rooty())
            if any(a.winfo_rooty()+a.winfo_height() > b.winfo_rooty()
                   for a,b in zip(displayed, displayed[1:])):
                return []
            return [keys[str(w)] for w in displayed]

        def expect_order(expected):
            start = time.monotonic()
            # The scheduler changes immediately, but an old set of rows is
            # not evidence that the rendered order/owned focus restoration
            # has committed. Check the actual mapped visual order, then the finite
            # callback's completion; never wait on the *expected focus*.
            wait(lambda: order() == expected and displayed_order() == expected)
            wait(lambda: getattr(app, "_galaxy_queue_focus_timer", None) is None)
            report.setdefault("renderTransitions", []).append({
                "scheduler": order(), "displayed": displayed_order(),
                "focusTimerPending": getattr(app, "_galaxy_queue_focus_timer", None) is not None,
                "elapsedMs": round((time.monotonic()-start)*1000),
            })

        def traverse(reverse=False):
            app._queue_pause_button.focus_force()
            settle(.06)
            visited, visited_controls = set(), []
            for _ in range(120):
                shift_tab() if reverse else pointer.key("Tab")
                settle(.025)
                w = app.focus_get()
                assert w is not None and w.winfo_viewable()
                if str(w) in visited:
                    break
                visited.add(str(w))
                owner = focused()
                if owner[0] in order():
                    assert hit(w), (owner, bounds(w))
                    visited_controls.append(tuple(owner))
            enabled = [(identity, action) for identity in order() for action in COMMAND_LABELS
                       if (w := button(identity, action)) is not None and str(w.cget("state")) != "disabled"]
            unique = list(dict.fromkeys(visited_controls))
            desired = list(reversed(enabled)) if reverse else enabled
            ordered = len(unique) == len(desired) and any(unique == desired[i:]+desired[:i] for i in range(len(desired)))
            return set(enabled) <= set(visited_controls), unique, enabled, ordered

        def sequence():
            try:
                settle(.2)
                toggle = app._compact_workbench_switch
                if toggle.winfo_viewable() and not app._compact_workbench_queue.winfo_viewable():
                    click(toggle)
                assert app._compact_workbench_queue.winfo_viewable()
                click(app._queue_pause_button)
                wait(lambda: app.bridge_status()["queuePaused"])
                for identity in ("A", "B", "C"):
                    submit(identity)
                expect_order(["A","B","C"])
                start = record("three-waiting")
                checks["allNineQueueTargetsAtLeast44AndReachable"] = len(start["controls"]) == 9 and require_targets(start)
                checks["allInitialRowTextReadable"] = require_readable(start)
                checks["initialRowControlsAndTextDoNotOverlap"] = no_row_overlap(start)
                checks["queueActionsHaveExplicitMeaningfulText"] = all({"up":"上移","down":"下移","remove":"移除"}[k.split(":")[1]] in a["label"] for k,a in start["controls"].items())
                checks["boundaryMoveDisabledExactly"] = (
                    start["controls"]["A:up"]["state"] == "disabled" and start["controls"]["C:down"]["state"] == "disabled"
                    and all(start["controls"][k]["state"] != "disabled" for k in ("A:down","B:up","B:down","C:up","A:remove","B:remove","C:remove")))
                shot("01-three-owned-waiters", row("B"))
                click(button("A", "up"))
                key(button("C", "down"), "space")
                checks["disabledBoundaryActionsNeverReorder"] = order() == ["A","B","C"]
                # Mouse down, then native Space up; check real scheduler order
                # and focus restored by logical identity after rebuilding.
                click(button("B","down"))
                expect_order(["A","C","B"])
                checks["realMouseReorder"] = True
                report.setdefault("focusTransitions", {})["focusFollowsMovedItemToEnabledOpposite"] = {"actual": focused(), "expected": ["B","up"]}
                checks["focusFollowsMovedItemToEnabledOpposite"] = focused() == ["B","up"]
                shot("02-moved-to-bottom", button("B","up"))
                key(button("B","up"), "space")
                expect_order(["A","B","C"])
                checks["realKeyboardReorder"] = True
                report.setdefault("focusTransitions", {})["focusStaysOnSameLogicalMove"] = {"actual": focused(), "expected": ["B","up"]}
                checks["focusStaysOnSameLogicalMove"] = focused() == ["B","up"]
                shot("03-keyboard-moved-back", button("B","up"))
                click(button("B","remove"))
                expect_order(["A","C"])
                checks["realMouseRemoveOnlyChosenWaitingItem"] = True
                report.setdefault("focusTransitions", {})["removeFocusGoesToNextWaitingItem"] = {"actual": focused(), "expected": ["C","remove"]}
                checks["removeFocusGoesToNextWaitingItem"] = focused() == ["C","remove"]
                shot("04-mouse-removed", button("C","remove"))
                app._queue_pause_button.focus_force()
                settle(.06)
                submit("D")
                expect_order(["A","C","D"])
                checks["unrelatedFocusSurvivesQueueRefresh"] = focused() == ["queue","pause"]
                long = record("long-title")
                checks["longRowFitsWithoutOverlapOrClipping"] = require_targets(long) and require_readable(long) and no_row_overlap(long)
                shot("05-long-row", button("D","remove"))
                # Audit actual native keyboard cycles with all enabled controls;
                # no direct focus-setting of row endpoints during traversal.
                forward, visited_f, required_f, order_f = traverse()
                backward, visited_b, required_b, order_b = traverse(True)
                report["traversal"] = {"forward": visited_f, "reverse": visited_b, "required": required_f}
                checks["allEnabledRowsReachableInBothTabDirections"] = forward and backward and required_f == required_b
                checks["tabOrderMatchesVisualMoveAndRemoveOrder"] = order_f and order_b
                if not args.baseline and args.tk_scale < 2:
                    # A real resize switches narrow/wide pane while focused
                    # controls keep their identity and meaning.
                    target = button("D","remove")
                    target.focus_force()
                    settle(.10)
                    resize_events = []
                    target.bind("<Unmap>", lambda e: resize_events.append("unmap") if e.widget is target else None, add="+")
                    target.bind("<FocusOut>", lambda e: resize_events.append("focusout") if e.widget is target else None, add="+")
                    app.geometry("1366x900+10+10")
                    settle(.15)
                    wide = record("wide-layout")
                    wide_target = button("D","remove")
                    checks["resizeWideRetainsSameFocusAndAllTargets"] = wide_target is target and app.focus_get() is target and require_targets(wide) and require_readable(wide) and no_row_overlap(wide)
                    app.geometry("1020x720+10+10")
                    settle(.15)
                    narrow = record("narrow-layout")
                    checks["resizeCompactRetainsSameFocusAndAllTargets"] = button("D","remove") is target and app.focus_get() is target and require_targets(narrow) and require_readable(narrow) and no_row_overlap(narrow)
                    report["resizeFocusedWidgetEvents"] = list(resize_events)
                    checks["resizeNeverUnmapsFocusedRowAction"] = "unmap" not in resize_events
                    checks["resizeNeverTemporarilyLosesFocusedRowAction"] = "focusout" not in resize_events
                    shot("06-resized", target)
                checks["longRowRemovalActuallyReachable"] = hit(button("D","remove"))
                if args.baseline and not checks["longRowRemovalActuallyReachable"]:
                    shot("06-long-removal-unreachable")
                    return
                key(button("D","remove"), "space")
                expect_order(["A","C"])
                checks["realKeyboardRemoveOnlyChosenWaitingItem"] = order() == ["A","C"]
                key(button("C","remove"), "space")
                expect_order(["A"])
                report.setdefault("focusTransitions", {})["lastRowRemovalFocusFallsBackToPrevious"] = {"actual": focused(), "expected": ["A","remove"]}
                checks["lastRowRemovalFocusFallsBackToPrevious"] = focused() == ["A","remove"]
                click(button("A","remove"))
                expect_order([])
                report.setdefault("focusTransitions", {})["lastItemRemovalFocusReturnsToQueue"] = {"actual": focused(), "expected": ["queue","pause"]}
                checks["lastItemRemovalFocusReturnsToQueue"] = focused() == ["queue","pause"]
                checks["noResidualFocusRestoreTimer"] = getattr(app, "_galaxy_queue_focus_timer", None) is None
                checks["emptyQueueConsistentAndNoDispatch"] = (
                    app._queue_clear_button.cget("state") == "disabled"
                    and app._queue_count_var.get() == "当前 0 · 等待 0 · 已暂停"
                    and not dispatches and not app.running)
                click(app._queue_pause_button)
                wait(lambda: not app.bridge_status()["queuePaused"])
                checks["resumeEmptyQueueDoesNotStartAnything"] = not dispatches and not app.running and order() == []
                shot("07-empty-queue", app._queue_pause_button)
                if not args.baseline:
                    # The visible-list footer shares this geometry manager;
                    # a ninth owned waiter stays waiting, then becomes a
                    # visible eighth row after actual removal of row eight.
                    click(app._queue_pause_button)
                    wait(lambda: app.bridge_status()["queuePaused"])
                    for identity in "ABCDEFGHI":
                        submit(identity)
                    def overflow_footer():
                        return next((w for w in app._queue_panel.winfo_children()
                                     if isinstance(w, tk.Label) and "另有 1 项等待" in str(w.cget("text"))
                                     and w.winfo_ismapped()), None)
                    # Nine has the same visible first-eight order as eight;
                    # only the actual new footer plus the committed render
                    # proves the ninth is reflected in the workbench.
                    wait(lambda: order() == list("ABCDEFGHI") and displayed_order() == list("ABCDEFGH")
                         and overflow_footer() is not None)
                    wait(lambda: getattr(app, "_galaxy_queue_focus_timer", None) is None)
                    footer = overflow_footer()
                    checks["overflowFooterAfterEightWaitingRows"] = bool(footer and footer.winfo_ismapped() and row("I") is None
                        and footer.winfo_rooty() >= row("H").winfo_rooty()+row("H").winfo_height())
                    if footer is not None:
                        shot("08-overflow-queue", footer)
                    click(button("H","remove"))
                    expect_order(list("ABCDEFGI"))
                    checks["overflowRowBecomesNextVisibleWithoutDispatch"] = (
                        row("I") is not None and hit(button("I","remove"))
                        and not any(isinstance(w, tk.Label) and "另有" in str(w.cget("text"))
                                    for w in app._queue_panel.winfo_children())
                        and app.bridge_status()["queuePaused"] and not app.running and not dispatches)
                    shot("09-overflow-next-visible", button("I","remove"))
                    if args.tk_scale < 2:
                        # Both panes are visible on wide windows. While a real
                        # modeless diagnostic dialog owns keyboard focus, a
                        # wide-to-compact resize must keep the *last used* pane
                        # rather than whichever pane happened to be compact
                        # last time. Exercise both directions without invoking
                        # pane-selection internals or moving focus on resize.
                        observations = []
                        for pane in ("queue", "workspace"):
                            app.geometry("1020x720+10+10")
                            settle(.14)
                            opposite = "workspace" if pane == "queue" else "queue"
                            if app._compact_workbench_view != opposite:
                                click(app._compact_workbench_switch)
                            assert app._compact_workbench_view == opposite
                            app.geometry("1366x900+10+10")
                            settle(.18)
                            assert app._compact_workbench_main.winfo_viewable() and app._compact_workbench_queue.winfo_viewable()
                            initial = order()
                            if pane == "queue":
                                # Real reversible scheduler operations in the
                                # queue, not a synthetic FocusIn event.
                                key(button("D", "up"), "space")
                                expect_order(list("ABDCEFGI"))
                                key(button("D", "down"), "space")
                                expect_order(initial)
                                target = button("D", "down")
                            else:
                                target = app._quick_url_entry
                                click(target)
                                pointer.key("q")
                                settle(.08)
                                assert target.get().endswith("q")
                                pointer.key("BackSpace")
                                settle(.08)
                            before = {"focus": str(app.tk.call("focus")), "lastView": app._compact_workbench_view}
                            launch = app._diagnostic_log_button
                            reveal(launch)
                            pointer.click(launch)
                            wait(lambda: getattr(app,"_diagnostic_log_window",None) is not None)
                            dialog = app._diagnostic_log_window
                            settle(.18)
                            field = next(w for w in descendants(dialog) if isinstance(w, tk.Entry))
                            # Xvfb without a window manager does not activate
                            # toplevels. Activate the actual open dialog, then
                            # let a real pointer interaction select its Entry.
                            dialog.focus_force()
                            pointer.click(field)
                            settle(.10)
                            assert app.focus_get() is field
                            app.geometry("1020x720+10+10")
                            settle(.18)
                            expected = app._compact_workbench_queue if pane == "queue" else app._compact_workbench_main
                            opposite_widget = app._compact_workbench_main if pane == "queue" else app._compact_workbench_queue
                            observation = {"pane": pane, "oppositeInitialCompactPane": opposite,
                                "beforeDialog": before, "actualCompactPane": app._compact_workbench_view,
                                "dialogOwnsFocus": app.focus_get() is field, "targetMapped": bool(target.winfo_viewable()),
                                "expectedPaneVisible": bool(expected.winfo_viewable()), "otherPaneVisible": bool(opposite_widget.winfo_viewable())}
                            checks[pane+"RemainsVisibleWithExternalDialogFocus"] = (app._compact_workbench_view == pane
                                and observation["targetMapped"] and observation["expectedPaneVisible"] and not observation["otherPaneVisible"])
                            checks[pane+"ResizeDoesNotStealDiagnosticFocus"] = observation["dialogOwnsFocus"]
                            pointer.key("Escape")
                            wait(lambda: not dialog.winfo_exists())
                            observation["paneAfterClosingDialog"] = app._compact_workbench_view
                            checks[pane+"StillVisibleAfterClosingDiagnosticDialog"] = (app._compact_workbench_view == pane
                                and expected.winfo_viewable() and not opposite_widget.winfo_viewable() and initial == order() and not dispatches)
                            observations.append(observation)
                            shot("10-last-used-"+pane+"-after-dialog")
                        report["externalDialogResizes"] = observations
            except BaseException as exc:
                report["failure"] = repr(exc)
                try:
                    shot("failure")
                except Exception:
                    pass
            finally:
                app.after(20, app.quit)

        try:
            with (patch.object(engine, "YoutubeDL", ForbiddenTransfer),
                  patch.object(engine, "external_ytdlp_path", return_value=None),
                  patch.object(engine, "_validated_source_url", side_effect=lambda u: u if u in owned else (_ for _ in ()).throw(AssertionError("unowned source")))):
                app.after(120, sequence)
                app.mainloop()
        finally:
            pointer.close()
            app.cancel_event.set()
            if app.winfo_exists():
                app.destroy()
        report["result"] = "PASS" if checks and all(checks.values()) and not errors and not dispatches and not report.get("failure") else "FAIL"
        (out/"report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf8")
        print(json.dumps(checks, ensure_ascii=False), flush=True)
        assert report["result"] == "PASS", (checks, errors, report.get("failure"), dispatches)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--screens", type=Path, required=True)
    parser.add_argument("--geometry", required=True)
    parser.add_argument("--tk-scale", type=float, required=True)
    parser.add_argument("--theme", choices=("dark", "light"), required=True)
    parser.add_argument("--baseline", action="store_true")
    run(parser.parse_args())
