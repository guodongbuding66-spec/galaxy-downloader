"""Native task-center visual and reading-continuity acceptance.

All rows are synthetic presentation data; no task is downloaded or retried.
Run under Xvfb with the same native test dependencies as the layout gate.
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
    parser.add_argument("--appearance", choices=("light", "dark"), default="light")
    parser.add_argument("--geometry", default="1120x720")
    parser.add_argument("--tk-scale", type=float, default=1.333)
    args = parser.parse_args()
    output = args.screens.resolve()
    output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="galaxy-task-center-visual-") as tmp:
        os.environ.update(isolated_runtime(Path(tmp) / "runtime"))
        from desktop_appearance import save_mode

        save_mode(args.appearance)
        original_init = tk.Tk.__init__

        def scaled(widget, *a, **k):
            original_init(widget, *a, **k)
            widget.tk.call("tk", "scaling", args.tk_scale)

        tk.Tk.__init__ = scaled
        import entrypoint
        import task_center
        from desktop_hooks import show_desktop_presenter

        pointer_class = runpy.run_path(str(SOURCE / "scripts/test-native-media-cleanup-batch-ui.py"))["Pointer"]
        pointer = pointer_class()
        app = entrypoint.engine.EngineWindow(None)
        app.geometry("1366x900+5+5")
        app.update()
        title = "2026-" + "Project Northwind QA segment " * 8 + "-FINAL-REPORT-VERIFIED-TAIL"
        long_detail = "\n".join(f"第{i:02d}行 · Product handover checklist and quality note" for i in range(1, 25))
        records = [
            {"id": "one", "fileName": title, "state": "completed", "finishedAt": "2026-12-27T07:20:00.123456789Z",
             "detail": long_detail, "failureAdvice": "下端完整说明: END-OF-DETAIL"},
            {"id": "two", "fileName": "传输中断 / 合成项目二", "state": "failed", "finishedAt": "2026-12-26T15:20:00+08:00",
             "detail": long_detail, "retryable": True},
            {"id": "three", "fileName": "待核验项目三 / 日常任务清单", "state": "completed", "finishedAt": "2026-12-26T17:20:00Z",
             "detail": "合成示例，不执行任何任务。"},
        ]
        task_center.load_history = lambda *_: records
        errors: list[str] = []
        app.report_callback_exception = lambda *exc: errors.append(str(exc[1]))
        report = {"appearance": args.appearance, "size": args.geometry, "tkScale": args.tk_scale, "errors": errors, "checks": {}}
        checks = report["checks"]

        def settle(seconds=.06):
            deadline = time.monotonic() + seconds
            while time.monotonic() < deadline:
                app.update()
                time.sleep(.005)

        def descendants(widget):
            for child in widget.winfo_children():
                yield child
                yield from descendants(child)

        def bounds(widget):
            x, y = widget.winfo_rootx(), widget.winfo_rooty()
            return x, y, x + widget.winfo_width(), y + widget.winfo_height()

        try:
            show_desktop_presenter(app, "history")
            dialog = app._task_center_window
            dialog.geometry(args.geometry + "+5+5")
            settle(.2)
            tree = next(w for w in descendants(dialog) if isinstance(w, ttk.Treeview))
            search = next(w for w in descendants(dialog) if isinstance(w, tk.Entry))
            detail = next(w for w in descendants(dialog) if isinstance(w, tk.Text))
            buttons = [w for w in descendants(dialog) if isinstance(w, tk.Button)]
            assert len(buttons) == 14

            def shot(name):
                settle()
                ImageGrab.grab(xdisplay=os.environ["DISPLAY"], bbox=bounds(dialog)).save(output / f"{name}.png")

            def select(index):
                iid = str(index)
                tree.see(iid)
                settle()
                x, y, w, h = tree.bbox(iid, "state")
                px = tree.winfo_rootx() + x + w // 2
                py = tree.winfo_rooty() + y + h // 2
                assert app.winfo_containing(px, py) is tree and tree.identify_row(y + h // 2) == iid
                pointer.xtst.XTestFakeMotionEvent(pointer.d, -1, px, py, 0)
                pointer.xtst.XTestFakeButtonEvent(pointer.d, 1, 1, 0)
                pointer.xtst.XTestFakeButtonEvent(pointer.d, 1, 0, 0)
                pointer.x11.XSync(pointer.d, 0)
                settle()
                assert tree.selection() == (iid,)

            def wheel_to_bottom():
                x, y, right, bottom = bounds(detail)
                pointer.xtst.XTestFakeMotionEvent(pointer.d, -1, (x + right) // 2, (y + bottom) // 2, 0)
                for _ in range(60):
                    pointer.xtst.XTestFakeButtonEvent(pointer.d, 5, 1, 0)
                    pointer.xtst.XTestFakeButtonEvent(pointer.d, 5, 0, 0)
                pointer.x11.XSync(pointer.d, 0)
                settle()
                assert detail.yview()[1] == 1.0, detail.yview()

            checks["headersLeftAligned"] = all(str(tree.heading(col, "anchor")) == "w" for col in tree["columns"])
            checks["alternatingRows"] = len({tree.item(i, "tags") for i in tree.get_children()}) >= 2
            select(0)
            shot("selected-long")
            checks["completeName"] = title in detail.get("1.0", "end-1c")
            wheel_to_bottom()
            shot("scroll-before-refresh")
            records[0]["detail"] = long_detail.replace("第02行", "第02行 已更新")
            settle(1.0)
            checks["bottomReadingPosition"] = detail.yview()[1] > .95
            checks["refreshedData"] = "第02行 已更新" in detail.get("1.0", "end-1c")
            shot("scroll-after-refresh")
            detail.yview_moveto(.45)
            settle()
            top_line = detail.index("@2,2").split(".")[0]
            records[0]["detail"] = long_detail.replace("第02行", "第02行 又一次更新")
            settle(1.0)
            checks["middleReadingPosition"] = detail.index("@2,2").split(".")[0] == top_line
            select(1)
            checks["newSelectionStartsAtTop"] = detail.yview()[0] == 0.
            shot("failed")
            search.focus_force()
            settle()
            for key in "verified":
                pointer.key(key)
            pointer.key("minus")
            for key in "tail":
                pointer.key(key)
            settle()
            checks["fullNameSearchable"] = search.get() == "verified-tail" and len(tree.get_children()) == 1
            search.delete(0, "end")
            search.insert(0, "a-query-with-no-match")
            settle()
            message = detail.get("1.0", "end-1c")
            checks["actionableEmptyState"] = "筛选" in message and "搜索" in message
            hint = next((w for w in descendants(dialog) if isinstance(w, tk.Label) and w.cget("text") == "没有匹配的任务"), None)
            checks["visibleEmptyHint"] = hint is not None and bool(hint.winfo_viewable()) and str(hint.cget("takefocus")) in {"", "0"}
            if hint is not None:
                x, y, r, b = bounds(hint)
                tx, ty, tr, tb = bounds(tree)
                checks["emptyHintInsideResults"] = tx <= x <= r <= tr and ty <= y <= b <= tb
            shot("no-match")
            search.delete(0, "end")
            settle()
            checks["noHintOverRows"] = not any(isinstance(w, tk.Label) and w.cget("text") == "没有匹配的任务" for w in descendants(dialog))
            checks["tableHasVisibleRows"] = any(tree.bbox(i) for i in tree.get_children())
            checks["horizontalNoOverflow"] = tree.xview() == (0., 1.)
            report["treeHeight"], report["detailHeight"] = tree.winfo_height(), detail.winfo_height()
            rectangles = [bounds(w) for w in buttons]
            dx, dy, dr, db = bounds(dialog)
            report["controls"] = []
            for w, (x, y, r, b) in zip(buttons, rectangles):
                assert w.winfo_viewable() and w.winfo_height() >= 44 and w.winfo_width() >= w.winfo_reqwidth()
                assert dx <= x <= r <= dr and dy <= y <= b <= db
                assert app.winfo_containing((x+r)//2, (y+b)//2) is w
                report["controls"].append({"label": w.cget("text"), "bounds": [x, y, r, b], "enabled": w.cget("state") != "disabled"})
            for i, a in enumerate(rectangles):
                for b in rectangles[i+1:]:
                    assert max(a[0], b[0]) >= min(a[2], b[2]) or max(a[1], b[1]) >= min(a[3], b[3])
            checks["noCallbackErrors"] = not errors
            assert all(checks.values()), checks
            shot("restored-results")
            report["passed"] = True
        finally:
            (output / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
            pointer.close()
            app.destroy()


if __name__ == "__main__":
    main()
