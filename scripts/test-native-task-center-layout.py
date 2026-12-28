"""Real native Task Center compact/high-DPI geometry and actual UI controls.

Actual Tk/X11, real waiting-queue mutations and clipboard. Other job/provider
results are controlled at their external action boundaries (no real downloads,
retry, launch, or deletion). Long self-owned data exercises full text details.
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
import tkinter.font as tkfont
from tkinter import ttk
from types import SimpleNamespace

from PIL import ImageGrab
from native_test_runtime import isolated_runtime, task_center_model_values

SOURCE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SOURCE / "local-engine"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--screens", type=Path, required=True)
    parser.add_argument("--geometry", default="1120x720")
    parser.add_argument("--tk-scale", type=float, default=1.333)
    parser.add_argument("--appearance", choices=("dark", "light"), default="light")
    parser.add_argument("--tree-padding", type=int, default=0,
                        help="Exercise real ttk horizontal theme padding independently of the host defaults")
    args = parser.parse_args()
    output = args.screens.resolve()
    output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="galaxy-task-center-layout-") as tmp:
        os.environ.update(isolated_runtime(Path(tmp) / "runtime"))
        from desktop_appearance import save_mode
        save_mode(args.appearance)
        old_init = tk.Tk.__init__
        def scaled(widget, *a, **k):
            old_init(widget, *a, **k)
            widget.tk.call("tk", "scaling", args.tk_scale)
        tk.Tk.__init__ = scaled
        import entrypoint
        import task_center
        from desktop_hooks import show_desktop_presenter
        from desktop_design_tokens import THEME_MODE
        from job_queue import QueuedMediaJob
        assert THEME_MODE == args.appearance
        pointer_type = runpy.run_path(str(SOURCE / "scripts/test-native-media-cleanup-batch-ui.py"))["Pointer"]
        app = entrypoint.engine.EngineWindow(None)
        app.geometry("1366x900+10+10")
        app.update()
        pointer = pointer_type()
        errors, checks, action_calls = [], [], []
        app.report_callback_exception = lambda *exc: errors.append(str(exc[1]))
        app.tk.createcommand("bgerror", lambda message: errors.append(str(message)))
        def settle(seconds=.08):
            end = time.monotonic() + seconds
            while time.monotonic() < end:
                app.update()
                time.sleep(.008)
        def descendants(widget):
            for child in widget.winfo_children():
                yield child
                yield from descendants(child)
        def bounds(widget):
            x, y = widget.winfo_rootx(), widget.winfo_rooty()
            return x, y, x + widget.winfo_width(), y + widget.winfo_height()
        def shot(name):
            settle()
            ImageGrab.grab(xdisplay=os.environ["DISPLAY"], bbox=bounds(dialog)).save(output / (name + ".png"))
        def buttons():
            return {str(w.cget("text")): w for w in descendants(dialog) if isinstance(w, tk.Button)}
        def click(label):
            widget = buttons()[label]
            assert str(widget.cget("state")) != "disabled", (label, widget.cget("state"))
            widget.focus_force()
            settle()
            pointer.click(widget)
            settle()
            assert not errors, errors
            checks.append(label)

        def audit_layout():
            result = []
            targets = buttons()
            assert len(targets) == 14, list(targets)
            for label, widget in targets.items():
                assert widget.winfo_ismapped() and widget.winfo_height() >= 44 and widget.winfo_width() >= widget.winfo_reqwidth(), (label, bounds(widget))
                x, y, right, bottom = bounds(widget)
                parent = widget.master
                while parent is not None:
                    a, b, c, d = bounds(parent)
                    assert a <= x and b <= y and c >= right and d >= bottom, (label, "clipped", bounds(widget), bounds(parent))
                    if parent == dialog:
                        break
                    parent = parent.master
                for px in (x + 4, (x + right)//2, right - 5):
                    assert app.winfo_containing(px, (y + bottom)//2) is widget, (label, "hit target", px)
                result.append({"label": label, "state": str(widget.cget("state")), "bounds": bounds(widget), "requiredWidth": widget.winfo_reqwidth()})
            boxes = [item["bounds"] for item in result]
            for i, a in enumerate(boxes):
                for b in boxes[i+1:]:
                    assert max(a[0], b[0]) >= min(a[2], b[2]) or max(a[1], b[1]) >= min(a[3], b[3]), ("overlap", a, b)
            groups = {}
            for item in result:
                groups[item["bounds"][1]] = groups.get(item["bounds"][1], 0) + 1
            assert len(groups) <= 2 and min(groups.values()) > 1, ("isolated footer action", groups)
            labels = []
            for label in (w for w in descendants(dialog) if isinstance(w, tk.Label)):
                assert label.winfo_ismapped() and label.winfo_width() >= label.winfo_reqwidth() and label.winfo_height() >= label.winfo_reqheight(), str(label)
                labels.append({"text": str(label.cget("text")), "bounds": bounds(label), "requiredWidth": label.winfo_reqwidth()})
            return {"buttons": result, "labels": labels, "actionRowCounts": list(groups.values())}

        report = {"geometry": args.geometry, "scale": args.tk_scale, "appearance": args.appearance,
                  "checks": checks, "controlledActionCalls": action_calls, "errors": errors}
        original_rows = task_center._task_rows
        owned_file = Path(tmp) / "owned.txt"
        owned_file.write_text("owned R50 fixture", encoding="utf-8")
        owned_source = "http://127.0.0.1/owned-task-center"
        long_detail = "真实自有测试说明 " * 18 + "最后一行完整保留"
        long_advice = "恢复须由用户明确操作 " * 8 + "末尾核验"
        # New safe-source presentation fixture; not a legacy stored record.
        history_item = {"id": "owned-history", "filePath": str(owned_file), "retryable": True, "smartRetryable": True, "retrySourceStatus": "safe-source"}
        def row(key, kind, state, label, **values):
            return {"key": key, "kind": kind, "state": state, "label": label,
                    "sourceHost": "127.0.0.1", "sourceUrl": owned_source,
                    "videoQuality": "1080p", "when": "2026-12-26 00:00",
                    "detail": long_detail, "advice": long_advice, **values}
        fixture_rows = [
            row("qa-provider", "provider", "active", "Owned provider", providerName="qa-owned", providerTaskId="P0", providerActions=("pause", "resume", "retry", "cancel")),
            row("qa-resume", "resume", "interrupted", "Owned resume", jobId="R0", sourceUrl=""),
            row("qa-history", "history", "completed", "Owned history", item=history_item, failureLabel="自有测试"),
            row("qa-active", "active", "active", "Owned active"),
        ]
        task_center._task_rows = lambda window, engine: [*original_rows(window, engine), *fixture_rows]
        task_center.perform_local_task_action = lambda provider, task, action: (action_calls.append([provider, task, action]) or SimpleNamespace(ok=True, message="QA owned action"))
        app.resume_job = lambda job_id: (action_calls.append(["resume", job_id]) or True)
        app.discard_resume_job = lambda job_id: (action_calls.append(["discard", job_id]) or True)
        task_center._standard_retry = lambda window, engine, item, parent: action_calls.append(["retry", item["id"]])
        task_center._smart_retry = lambda window, engine, item, parent: action_calls.append(["smart", item["id"]])
        def show_details_stub(window, _engine, *, opener):
            assert window is app and opener.winfo_viewable() and opener.cget("text") == "任务详情"
            assert opener is buttons()["任务详情"] and opener.winfo_toplevel() is app._task_center_window
            action_calls.append(["details"])
        task_center.extras._show_job_details = show_details_stub
        task_center.extras._open_path = lambda path, select_file=False: action_calls.append(["open-path", path.name, select_file])
        approved = False
        task_center.messagebox.askyesno = lambda *a, **k: approved

        try:
            if args.tree_padding:
                ttk.Style(app).configure("Galaxy.TaskCenter.Treeview", padding=(args.tree_padding, 0))
            show_desktop_presenter(app, "history")
            settle()
            dialog = app._task_center_window
            dialog.geometry(args.geometry + "+10+10")
            settle(.25)
            tree = next(w for w in descendants(dialog) if isinstance(w, ttk.Treeview))
            detail = next(w for w in descendants(dialog) if isinstance(w, tk.Text))
            search = next(w for w in descendants(dialog) if isinstance(w, tk.Entry))
            combo = next(w for w in descendants(dialog) if isinstance(w, ttk.Combobox))
            report["initial"] = audit_layout()
            style = ttk.Style(dialog)
            heading_font = tkfont.Font(master=dialog, font=style.lookup(tree.cget("style") + ".Heading", "font"))
            report["columns"] = []
            for column in tree.cget("columns"):
                title = tree.heading(column, "text")
                required = heading_font.measure(title) + 16
                actual = int(tree.column(column, "width"))
                assert actual >= required, (title, actual, required)
                report["columns"].append({"title": title, "actual": actual, "required": required})
            report["treeViewport"] = {
                "width": tree.winfo_width(), "xview": tree.xview(), "theme": style.theme_use(),
                "themePadding": args.tree_padding, "headingFont": heading_font.actual(),
            }
            shot("initial")
            assert tuple(tree.xview()) == (0.0, 1.0), ("normal headers not simultaneously visible", tree.xview())

            def audit_headers():
                first_row = tree.get_children()[0]
                result = []
                for index, column in enumerate(tree.cget("columns"), 1):
                    x, y, width, _ = tree.bbox(first_row, column)
                    assert x >= 0 and x + width <= tree.winfo_width(), (column, "outside viewport", x, width)
                    center = x + width // 2
                    assert tree.identify_column(center) == f"#{index}", (column, "wrong heading target", center)
                    assert tree.identify_region(center, y // 2) == "heading", (column, "heading not hittable")
                    result.append({"column": column, "x": x, "width": width})
                return result

            report["visibleHeaders"] = audit_headers()
            row_height = int(style.lookup(tree.cget("style"), "rowheight"))
            cell_font = tkfont.Font(master=dialog, font=style.lookup(tree.cget("style"), "font"))
            assert row_height >= cell_font.metrics("linespace") + 8

            def select(label):
                iid = next(i for i in tree.get_children() if task_center_model_values(tree,i)[4] == label)
                tree.see(iid)
                tree.xview_moveto(0)
                settle()
                x, y, width, height = tree.bbox(iid, "state")
                assert height == row_height
                assert y >= 0 and y + height <= tree.winfo_height(), (label, tree.bbox(iid), tree.winfo_height())
                px = tree.winfo_rootx() + x + width // 2
                py = tree.winfo_rooty() + y + height // 2
                assert tree.identify_row(y + height // 2) == iid and app.winfo_containing(px, py) is tree
                assert pointer.xtst.XTestFakeMotionEvent(pointer.d, -1, px, py, 0)
                assert pointer.xtst.XTestFakeButtonEvent(pointer.d, 1, 1, 0)
                assert pointer.xtst.XTestFakeButtonEvent(pointer.d, 1, 0, 0)
                pointer.x11.XSync(pointer.d, 0)
                settle()
                assert tree.selection() == (iid,), (label, tree.selection())
                return iid

            def traverse(reverse=False):
                # Use real X keyboard traversal from search, and verify every
                # enabled action remains reachable without mouse positioning.
                search.focus_force()
                settle(.04)
                visited = set()
                expected = {w for w in buttons().values() if str(w.cget("state")) != "disabled"}
                shift = pointer.x11.XKeysymToKeycode(pointer.d, pointer.x11.XStringToKeysym(b"Shift_L"))
                tab = pointer.x11.XKeysymToKeycode(pointer.d, pointer.x11.XStringToKeysym(b"Tab"))
                for _ in range(50):
                    if reverse:
                        pointer.xtst.XTestFakeKeyEvent(pointer.d, shift, 1, 0)
                    pointer.xtst.XTestFakeKeyEvent(pointer.d, tab, 1, 0)
                    pointer.xtst.XTestFakeKeyEvent(pointer.d, tab, 0, 0)
                    if reverse:
                        pointer.xtst.XTestFakeKeyEvent(pointer.d, shift, 0, 0)
                    pointer.x11.XSync(pointer.d, 0)
                    settle(.025)
                    focused = dialog.focus_get()
                    if focused is search:
                        break
                    assert focused is not None and focused.winfo_toplevel() is dialog, ("focus left dialog", focused)
                    assert focused not in visited, ("focus cycle before search", str(focused))
                    visited.add(focused)
                else:
                    raise AssertionError("Tab traversal did not return to search")
                assert expected.issubset(visited), ("unreachable actions", [w.cget("text") for w in expected - visited])
                return len(visited), len(expected)

            # Real queue pause and waiting-list order mutations; never submit
            # network tasks, and never unpause while the fixture queue is full.
            click("完成后暂停")
            assert app.queue_paused
            with app._queue_lock:
                app.pending_jobs.extend(QueuedMediaJob(key, SimpleNamespace(source_url=owned_source + "/" + key, video_quality="best"), label, "127.0.0.1")
                                        for key, label in (("a", "alpha"), ("b", "bravo"), ("c", "charlie")))
            settle(.85)
            def order():
                return [item.job_id for item in app.pending_jobs]
            # A rebuilt Treeview can retain a painted selection but lose
            # its keyboard cursor. Match on machine state (no actual transfer).
            combo.set("等待")
            settle()
            first = select("alpha")
            tree.selection_add(next(i for i in tree.get_children() if tree.item(i, "values")[4] == "bravo"))
            search.focus_force()
            settle()
            for key in "queued":
                pointer.key(key)
                settle(.025)
            assert tree.focus() == first, ("same matching records lost keyboard cursor", tree.focus(), first)
            assert {tree.item(i, "values")[4] for i in tree.selection()} == {"alpha", "bravo"}
            tree.focus_force()
            settle()
            pointer.key("Down")
            settle()
            assert [tree.item(i, "values")[4] for i in tree.selection()] == ["bravo"]
            # Now the iids change. Preserve bravo, not its former numeric slot.
            search.delete(0, "end")
            search.insert(0, "bravo")
            settle()
            assert tree.item(tree.focus(), "values")[4] == "bravo"
            search.delete(0, "end")
            search.insert(0, "charlie")
            settle()
            assert not tree.focus() and not tree.selection(), "hidden row focus transferred to unrelated task"
            search.delete(0, "end")
            combo.set("全部")
            settle()
            report["filterKeyboardCursor"] = "preserved on same and reindexed rows, cleared when hidden"
            select("charlie")
            report["queueKeyboard"] = {"forward": traverse(), "reverse": traverse(True)}
            click("上移")
            assert order() == ["a", "c", "b"]
            click("下移")
            assert order() == ["a", "b", "c"]
            click("移到顶部")
            assert order() == ["c", "a", "b"]
            click("移除等待")
            assert order() == ["a", "b"]
            select("alpha")
            click("复制来源")
            assert app.clipboard_get() == owned_source + "/a"
            # True keyboard input into the native search field and real filter
            # selection update the actual product query/range traces.
            search.focus_force()
            settle()
            for key in "alpha":
                pointer.key(key)
            settle()
            assert [tree.item(i, "values")[4] for i in tree.get_children()] == ["alpha"]
            search.delete(0, "end")
            settle()
            combo.current(list(task_center.FILTERS).index("完成"))
            settle()
            assert [task_center_model_values(tree,i)[4] for i in tree.get_children()] == ["Owned history"]
            combo.current(0)
            settle()
            checks.append("搜索/范围")

            select("Owned provider")
            for label, expected in (
                ("暂停任务", "pause"), ("继续任务", "resume"), ("重试任务", "retry"), ("取消任务", "cancel"),
            ):
                report["providerLayout"] = audit_layout()
                click(label)
                assert action_calls[-1] == ["qa-owned", "P0", expected]
            shot("provider-selected")
            select("Owned resume")
            click("继续任务")
            assert action_calls[-1] == ["resume", "R0"]
            before = len(action_calls)
            click("放弃恢复")
            assert len(action_calls) == before
            approved = True
            click("放弃恢复")
            assert action_calls[-1] == ["discard", "R0"]
            select("Owned history")
            report["historyKeyboard"] = {"forward": traverse(), "reverse": traverse(True)}
            for label, expected in (
                ("原参数重试", ["retry", "owned-history"]), ("智能重试", ["smart", "owned-history"]),
                ("打开文件", ["open-path", "owned.txt", False]), ("定位文件", ["open-path", "owned.txt", True]),
            ):
                assert app.queue_paused
                click(label)
                assert action_calls[-1] == expected
            shot("history-selected")
            select("Owned active")
            click("任务详情")
            assert action_calls[-1] == ["details"]

            # Long full detail is not clipped/mutated; fixed-height native Text
            # exposes the final line by scrolling and keeps all controls intact.
            content = detail.get("1.0", "end-1c")
            assert long_detail in content and long_advice in content
            assert detail.yview()[1] < 1.0
            detail.yview_moveto(1)
            settle()
            assert detail.yview()[1] == 1.0
            shot("detail-end")
            report["final"] = audit_layout()

            # Enlarging a real native column must reveal a real horizontal
            # scrollbar, not silently hide or clip the last headers.
            original_width = tree.column("task", "width")
            tree.column("task", width=max(1300, original_width + 500))
            settle()
            horizontal = next(w for w in descendants(dialog) if isinstance(w, ttk.Scrollbar) and str(w.cget("orient")) == "horizontal")
            assert horizontal.winfo_ismapped() and tree.xview()[1] < 1.0
            tree.xview_moveto(1)
            settle()
            assert tree.xview()[1] == 1.0
            shot("horizontal-end")
            report["horizontalScroll"] = True
            tree.column("task", width=original_width)
            tree.xview_moveto(0)
            settle()

            # The padding stress profile uses real, wider ttk chrome. Reflow
            # both ways and preserve a deliberate non-elastic column resize.
            if args.tree_padding:
                original_size = (dialog.winfo_width(), dialog.winfo_height())
                original_source = int(tree.column("source", "width"))
                original_task = int(tree.column("task", "width"))
                dialog.geometry(f"{original_size[0]+120}x{original_size[1]}+10+10")
                settle(.2)
                assert tree.xview() == (0.0, 1.0)
                assert int(tree.column("source", "width")) >= original_source
                assert int(tree.column("task", "width")) > original_task
                tree.column("source", width=original_source+600)
                settle()
                assert horizontal.winfo_ismapped() and tree.xview()[1] < 1.0
                dialog.geometry(f"{original_size[0]}x{original_size[1]}+10+10")
                settle(.2)
                assert int(tree.column("source", "width")) == original_source+600
                assert horizontal.winfo_ismapped() and tree.xview()[1] < 1.0
                tree.column("source", width=original_source)
                tree.xview_moveto(0)
                settle()
                assert tree.xview() == (0.0, 1.0), ("restored width", tree.xview())
                report["themeResize"] = {"expanded": True, "manualWidthPreserved": True, "restoredXview": tree.xview()}
                shot("padding-restored")
            # History clock: select actual native rows, not just a formatter.
            # Keep the raw zone (including -00:00), exact fractional seconds
            # and unknown-zone semantics visible in detail at every width/DPI.
            clock_fixtures = (
                ("2026-12-27T07:20:00Z", "2026-12-27 07:20:00 UTC", "UTC"),
                ("2026-12-27T07:20:00.123456789Z", "2026-12-27 07:20:00.123456789 UTC", "UTC"),
                ("2026-12-27T15:20:00.987654+08:00", "2026-12-27 15:20:00.987654 +08:00", "+08:00"),
                ("2026-12-27T01:50:17-05:30", "2026-12-27 01:50:17 -05:30", "-05:30"),
                ("2026-12-27T07:20:00+00:00", "2026-12-27 07:20:00 +00:00", "+00:00"),
                ("2026-12-27T07:20:00-00:00", "2026-12-27 07:20:00 -00:00", "-00:00"),
                ("2026-12-27T07:20:00", "2026-12-27 07:20:00", ""),
                ("2026-12-27", "2026-12-27", ""),
                ("TZ TEST BUZZ", "TZ TEST BUZZ", ""),
                ("", "—", ""),
                ("2026-12-27T15:20:00+0530", "2026-12-27 15:20:00 +0530", "+0530"),
                ("2026-12-27T07:20Z", "2026-12-27 07:20 UTC", "UTC"),
            )
            history_rows = [{"id": f"clock-{i}", "state": "completed",
                             "fileName": f"Clock fixture {i}", "finishedAt": raw}
                            for i, (raw, _, _) in enumerate(clock_fixtures)]
            history_loader = task_center.load_history
            clock_checks = []
            try:
                task_center.load_history = lambda *_: history_rows
                combo.set("完成")
                settle()
                for i, (raw, full, zone) in enumerate(clock_fixtures):
                    iid = select(f"Clock fixture {i}")
                    when = tree.set(iid, "when")
                    assert not zone or when.endswith(zone), (raw, when)
                    assert cell_font.measure(when) + 8 <= tree.bbox(iid, "when")[2], (raw, when, "clipped cell")
                    assert f" · {full} · " in detail.get("1.0", "end-1c"), (raw, full)
                    start = detail.search(full, "1.0", stopindex="end")
                    end = f"{start}+{len(full)-1}c"
                    detail.see(end)
                    settle(.03)
                    assert detail.bbox(start) and detail.bbox(end), (raw, "detail not readable")
                    clock_checks.append({"raw": raw, "when": when, "full": full})
                    if i in (1, 3):
                        shot(f"clock-{i}")
                assert [row["finishedAt"] for row in history_rows] == [raw for raw, _, _ in clock_fixtures]
                assert tree.xview() == (0.0, 1.0)
                report["clockDisplay"] = clock_checks
            finally:
                task_center.load_history = history_loader
                combo.set("全部")
                settle()
            assert not errors, errors
            # Remove owned pending entries without ever starting an I/O job.
            with app._queue_lock:
                app.pending_jobs.clear()
            click("继续队列")
            assert not app.queue_paused
            report["ownedFileUnchanged"] = owned_file.read_text(encoding="utf-8") == "owned R50 fixture"
            assert report["ownedFileUnchanged"]
        finally:
            (output / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
            pointer.close()
            app.destroy()


if __name__ == "__main__":
    main()
