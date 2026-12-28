"""Real native Tool Manager click/admission test, with external actions controlled.

The window, layout/hit detection, input, command binding, request dispatch,
busy/availability states and result feedback are production Tk. Use actual
installed FFmpeg version detection. External provider/install/reset operations
are replaced only at the ManagedToolAction boundary; no network or tool changes.
"""
from __future__ import annotations

import argparse
import ast
import json
import os
from pathlib import Path
import runpy
import shutil
import tempfile
import threading
import time
import traceback
import tkinter as tk
import tkinter.font as tkfont

from PIL import ImageGrab
from native_test_runtime import isolated_runtime
import sys

SOURCE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SOURCE / "local-engine"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--screens", type=Path, required=True)
    parser.add_argument("--tk-scale", type=float, default=1.333)
    parser.add_argument("--geometry", default="900x760")
    args = parser.parse_args()
    # Look for the specific missed constructor contract across native callers.
    # Calls that expand keyword dictionaries still require actual UI tests.
    missing = []
    for source_file in (SOURCE / "local-engine").glob("*.py"):
        for node in ast.walk(ast.parse(source_file.read_text(encoding="utf-8"))):
            if not isinstance(node, ast.Call):
                continue
            name = node.func.attr if isinstance(node.func, ast.Attribute) else node.func.id if isinstance(node.func, ast.Name) else ""
            if name == "ActionButton" and not any(keyword.arg in ("command", None) for keyword in node.keywords):
                missing.append(f"{source_file.name}:{node.lineno}")
    assert not missing, f"ActionButton missing explicit command: {missing}"
    output = args.screens.resolve()
    output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="galaxy-tools-") as tmp:
        os.environ.update(isolated_runtime(Path(tmp) / "runtime"))
        original = tk.Tk.__init__

        def scaled(widget, *a, **k):
            original(widget, *a, **k)
            widget.tk.call("tk", "scaling", args.tk_scale)
        tk.Tk.__init__ = scaled
        import entrypoint
        import desktop_tools as tools
        from managed_tool_actions import ManagedToolActionResult
        pointer_type = runpy.run_path(str(SOURCE / "scripts/test-native-media-cleanup-batch-ui.py"))["Pointer"]
        ffmpeg = shutil.which("ffmpeg")
        assert ffmpeg, "Real FFmpeg on PATH is required"
        # Product resolves a directory as the executable location; provide the
        # actual installed fixture path, not an invented version or ready flag.
        entrypoint.engine.ffmpeg_dir = lambda: Path(ffmpeg).parent
        app = entrypoint.engine.EngineWindow(None)
        app.geometry("1020x720+5+5")
        app.update()
        pointer = pointer_type()
        errors, requests, notices, confirmations = [], [], [], []
        app.report_callback_exception = lambda *exc: errors.append("".join(traceback.format_exception(*exc)))
        app.tk.createcommand("bgerror", lambda msg: errors.append(str(msg)))

        def pump(seconds=.12):
            app.after(max(1, int(seconds * 1000)), app.quit)
            app.mainloop()
            app.update()

        def shot(name, window=None):
            pump()
            window = window or app
            box = (window.winfo_rootx(), window.winfo_rooty(),
                   window.winfo_rootx() + window.winfo_width(), window.winfo_rooty() + window.winfo_height())
            ImageGrab.grab(xdisplay=os.environ["DISPLAY"], bbox=box).save(output / (name + ".png"))

        def descendants(widget):
            for child in widget.winfo_children():
                yield child
                yield from descendants(child)

        def open_dialog():
            app._tools_button.focus_force()
            pump()
            pointer.click(app._tools_button)
            pump()
            assert not errors, errors
            dialog = app._tools_window
            assert dialog.winfo_exists() and dialog.winfo_ismapped()
            dialog.geometry(args.geometry + "+10+10")
            pump(.2)
            return dialog

        def controls(dialog):
            return {w.cget("text"): w for w in descendants(dialog) if isinstance(w, tk.Button)}

        def click(dialog, label):
            w = controls(dialog)[label]
            w.focus_force()
            pump()
            pointer.click(w)
            pump(.12)
            return w

        def audit_text(dialog):
            rows = []
            for widget in descendants(dialog):
                if not isinstance(widget, tk.Label) or not widget.winfo_ismapped():
                    continue
                value = str(widget.cget("text") or "")
                variable = widget.cget("textvariable")
                if variable:
                    value = str(widget.getvar(variable))
                if not value:
                    continue
                req_w, req_h = widget.winfo_reqwidth(), widget.winfo_reqheight()
                width, height = widget.winfo_width(), widget.winfo_height()
                assert req_w <= width and req_h <= height, (value, req_w, req_h, width, height)
                left, right = widget.winfo_rootx(), widget.winfo_rootx() + width
                parent = widget.master
                canvas = None
                while parent is not None:
                    if isinstance(parent, tk.Canvas):
                        canvas = parent
                    assert parent.winfo_rootx() <= left and right <= parent.winfo_rootx() + parent.winfo_width(), (value, "horizontal clipping")
                    if parent == dialog:
                        break
                    parent = parent.master
                # A label can be taller than a compact viewport, but both
                # its first and final rendered line must become physically
                # readable at some scroll position. Do not equate mapped
                # with visible, or require the whole label at once.
                line = tkfont.Font(master=app, font=widget.cget("font")).metrics("linespace")
                if canvas is not None:
                    region = canvas.bbox("all")
                    original_view = canvas.yview()[0]
                    assert region and region[3] > region[1]
                    for offset in (min(height - 1, line // 2), max(0, height - line // 2 - 1)):
                        content_y = canvas.canvasy(widget.winfo_rooty() + offset - canvas.winfo_rooty())
                        canvas.yview_moveto((content_y - canvas.winfo_height() / 2 - region[1]) / (region[3] - region[1]))
                        app.update()
                        point = (widget.winfo_rootx() + width // 2, widget.winfo_rooty() + offset)
                        assert app.winfo_containing(*point) is widget, (value, "unreadable line", point, canvas.yview())
                    canvas.yview_moveto(original_view)
                    app.update()
                else:
                    assert dialog.winfo_rooty() <= widget.winfo_rooty() and widget.winfo_rooty() + height <= dialog.winfo_rooty() + dialog.winfo_height(), (value, "vertical clipping")
                rows.append({"text": value, "width": width, "height": height, "requiredWidth": req_w, "requiredHeight": req_h,
                             "firstAndLastLineReachable": True})
            assert len(rows) >= 12, rows
            return rows

        report = {"scale": args.tk_scale, "geometry": args.geometry, "errors": errors, "checks": [], "requests": requests}
        actual_inventory = tools.tool_inventory(entrypoint.engine, refresh=True)
        assert actual_inventory["ffmpegReady"] and "ffmpeg version" in actual_inventory["ffmpegVersion"].lower(), actual_inventory
        report["actualFFmpegVersion"] = actual_inventory["ffmpegVersion"]
        release = threading.Event()
        approved = False

        # Declared controlled external operation fixture: no network, no
        # installation/deletion. Real product busy/result lifecycle remains.
        def execute(_engine, request):
            requests.append([request.tool, request.action, request.user_initiated, request.channel])
            assert release.wait(8), "test did not release controlled operation"
            return ManagedToolActionResult(request.tool, request.action, False, False, "failed",
                                           "bundled", None, None, None, None, False, "QA: provider not contacted")

        def ask(*a, **k):
            confirmations.append(str(a[1]))
            return approved

        tools.perform_managed_tool_action = execute
        tools.messagebox.askyesno = ask
        tools.messagebox.showinfo = lambda *a, **k: notices.append(str(a[1]))
        tools.messagebox.showwarning = lambda *a, **k: notices.append(str(a[1]))
        # This exercises real availability policy in both branches. Only the
        # inventory's managed-presence and reviewed-source fixture are varied.
        real_inventory = tools.tool_inventory
        managed = False
        def inventory(*a, **k):
            value = dict(real_inventory(*a, **k))
            value["managedYtDlpReady"] = managed
            value["galleryDlReady"] = managed
            return value
        tools.tool_inventory = inventory
        tools.existing_managed_ffmpeg = lambda _engine: Path(ffmpeg).parent if managed else None
        tools.trusted_ffmpeg_source_available = lambda: True
        try:
            dialog = open_dialog()
            shot("tools-top", dialog)
            report["initialText"] = audit_text(dialog)
            assert len(controls(dialog)) == 10, controls(dialog)
            for name, widget in controls(dialog).items():
                assert widget.winfo_exists() and widget.cget("command"), ("missing command", name)
                assert widget.winfo_height() >= 44, (name, widget.winfo_height())
            for label in ("恢复随包 FFmpeg", "恢复随包 yt-dlp", "移除 gallery-dl"):
                assert str(controls(dialog)[label].cget("state")) == "disabled", label
            click(dialog, "在线安装 / 更新 FFmpeg")
            assert confirmations and not requests, "declined consent dispatched operation"
            report["checks"].append("declined install has no request")
            approved = True

            def activate(label, expected):
                previous = len(requests)
                release.clear()
                canvas = next(w for w in descendants(dialog) if isinstance(w, tk.Canvas))
                target = controls(dialog)[label]
                target.focus_force()
                pump()
                scroll_before = canvas.canvasy(0)
                pointer.click(target)
                pump(.12)
                until = time.monotonic() + 5
                while len(requests) == previous and time.monotonic() < until:
                    pump()
                assert len(requests) == previous + 1 and requests[-1][:3] == list(expected) + [True], (label, requests)
                assert all(str(button.cget("state")) == "disabled" for button in controls(dialog).values()), label
                footer_state = next(w for w in descendants(dialog)
                                    if isinstance(w, tk.Label) and w.cget("textvariable")
                                    and str(w.getvar(w.cget("textvariable"))) == "工具操作进行中…")
                x,y=footer_state.winfo_rootx(),footer_state.winfo_rooty()
                assert app.winfo_containing(x+footer_state.winfo_width()//2,y+footer_state.winfo_height()//2) is footer_state
                assert abs(canvas.canvasy(0)-scroll_before)<=1, (label,"busy state jumped scroll",scroll_before,canvas.canvasy(0))
                assert app.focus_get().winfo_toplevel()==dialog, (label,"focus escaped tools")
                if label == "更新 yt-dlp":
                    shot("tools-busy", dialog)
                release.set()
                until = time.monotonic() + 8
                while str(controls(dialog)["刷新本地状态"].cget("state")) == "disabled" and time.monotonic() < until:
                    pump()
                assert str(controls(dialog)["刷新本地状态"].cget("state")) == "normal", label
                assert str(footer_state.getvar(footer_state.cget("textvariable"))) == "本地工具与版本"
                report.setdefault("busyFeedback",[]).append({"action":label,"stationaryScroll":True,"footerVisible":True})
                assert notices and "QA: provider not contacted" in notices[-1], (label, notices)
                assert not errors, errors
                report["checks"].append(label)

            for label, request in (
                ("检查 FFmpeg 更新", ("ffmpeg", "check")),
                ("在线安装 / 更新 FFmpeg", ("ffmpeg", "install")),
                ("从随包创建托管副本", ("ffmpeg", "seed")),
                ("检查 gallery-dl 更新", ("gallery-dl", "check")),
                ("安装 gallery-dl", ("gallery-dl", "install")),
                ("更新 yt-dlp", ("yt-dlp", "update")),
            ):
                activate(label, request)
            managed = True
            click(dialog, "刷新本地状态")
            assert len(requests) == 6
            report["checks"].append("刷新本地状态")
            for label, request in (
                ("恢复随包 FFmpeg", ("ffmpeg", "reset")),
                ("移除 gallery-dl", ("gallery-dl", "remove")),
                ("恢复随包 yt-dlp", ("yt-dlp", "reset")),
            ):
                activate(label, request)
            shot("tools-bottom", dialog)
            report["resultText"] = audit_text(dialog)
            dialog.destroy()
            pump()
            dialog = open_dialog()
            assert len(controls(dialog)) == 10
            shot("tools-reopen", dialog)
            report["reopenText"] = audit_text(dialog)
            assert not errors, errors
            report["checks"].append("reopen")
        finally:
            release.set()
            (output / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
            pointer.close()
            app.destroy()


if __name__ == "__main__":
    main()
