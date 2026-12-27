"""Actual native appearance selection and restart in three independent processes.

The same isolated installed runtime persists the user's choice. Real Tk and
XTest mouse/keyboard input, no palette injection, no external network/media.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import time
import tkinter as tk
from tkinter import ttk

from PIL import ImageGrab
from native_test_runtime import isolated_runtime
from native_workbench_test_views import select_view

SOURCE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SOURCE / "local-engine"))


def descendants(widget):
    for child in widget.winfo_children():
        if not isinstance(child, tk.Toplevel):
            yield child
            yield from descendants(child)


def child(args):
    from desktop_appearance import preference_path, read_mode
    original = tk.Tk.__init__
    def scaled(widget, *a, **k):
        original(widget, *a, **k)
        widget.tk.call("tk", "scaling", args.tk_scale)
    tk.Tk.__init__ = scaled
    import entrypoint
    import desktop_ui as ui
    from desktop_design_tokens import COLOR, THEME_MODE
    from desktop_hooks import show_desktop_presenter
    pointer_type = runpy.run_path(str(SOURCE / "scripts/test-native-media-cleanup-batch-ui.py"))["Pointer"]
    mode, next_mode = {"first": ("dark", "light"), "second": ("light", "dark"), "third": ("dark", None)}[args.phase]
    assert read_mode() == THEME_MODE == mode
    assert COLOR["bg"] == ("#E8ECF1" if mode == "light" else "#0E1116")
    app = entrypoint.engine.EngineWindow(None)
    app.geometry(args.geometry + "+10+10")
    app.update()
    pointer = pointer_type()
    errors = []
    app.report_callback_exception = lambda *exc: errors.append(str(exc[1]))
    app.tk.createcommand("bgerror", lambda value: errors.append(str(value)))
    report = {"phase": args.phase, "mode": mode, "background": ui.BG, "dialogs": [], "errors": errors}
    target = args.screens / args.phase
    target.mkdir(parents=True, exist_ok=False)
    def settle():
        app.update()
        time.sleep(.09)
        app.update()
    def shot(widget, name):
        settle()
        rect = (widget.winfo_rootx(), widget.winfo_rooty(),
                widget.winfo_rootx() + widget.winfo_width(), widget.winfo_rooty() + widget.winfo_height())
        ImageGrab.grab(xdisplay=os.environ["DISPLAY"], bbox=rect).save(target / (name + ".png"))
    def click(widget):
        widget.focus_force()
        settle()
        pointer.click(widget)
        settle()
    def action(parent, label):
        return next(w for w in descendants(parent) if isinstance(w, tk.Button) and w.cget("text") == label)
    def contrast(a, b):
        def lum(value):
            nums = [x / 65535 for x in app.winfo_rgb(value)]
            return sum(w * (x / 12.92 if x <= .04045 else ((x + .055) / 1.055) ** 2.4)
                       for w, x in zip((.2126, .7152, .0722), nums))
        lo, hi = sorted((lum(a), lum(b)))
        return (hi + .05) / (lo + .05)
    def audit(window, name):
        assert window.cget("bg") == ui.BG, (name, window.cget("bg"))
        text_count = 0
        minimum = 99.0
        ttk_count = 0
        selected_count = 0
        style = ttk.Style(window)
        for widget in descendants(window):
            if not widget.winfo_viewable():
                continue
            if not isinstance(widget, ttk.Widget) and isinstance(widget, (tk.Label, tk.Button, tk.Checkbutton, tk.Radiobutton, tk.Text, tk.Entry, tk.Listbox)):
                state = str(widget.cget("state")) if "state" in widget.keys() else "normal"
                fg, bg = widget.cget("fg"), widget.cget("bg")
                if state == "disabled" and "disabledforeground" in widget.keys():
                    fg = widget.cget("disabledforeground") or fg
                if fg and bg:
                    ratio = contrast(fg, bg)
                    # Disabled controls are not subject to the active text
                    # threshold. Their pixel foreground differs from normal.
                    if state != "disabled":
                        assert ratio >= 4.49, (mode, name, str(widget), fg, bg, ratio)
                        minimum = min(minimum, ratio)
                        text_count += 1
                if isinstance(widget, (tk.Entry, tk.Text, tk.Listbox)):
                    selected_bg, selected_fg = widget.cget("selectbackground"), widget.cget("selectforeground")
                    if selected_bg and selected_fg:
                        assert contrast(selected_fg, selected_bg) >= 4.49, (name, "selected text", selected_fg, selected_bg)
                        if mode == "light":
                            assert contrast(selected_bg, bg) >= 3, (name, "selection imperceptible", selected_bg, bg)
                        selected_count += 1
            elif isinstance(widget, (ttk.Treeview, ttk.Combobox, ttk.Checkbutton, ttk.Entry)):
                base = str(widget.cget("style")) or widget.winfo_class()
                states = widget.state()
                fg = style.lookup(base, "foreground", state=states)
                bg = style.lookup(base, "fieldbackground" if isinstance(widget, (ttk.Treeview, ttk.Combobox, ttk.Entry)) else "background", state=states)
                if fg and bg and "disabled" not in states:
                    assert contrast(fg, bg) >= 4.49, (mode, name, base, fg, bg)
                    ttk_count += 1
                if isinstance(widget, ttk.Treeview):
                    selected_bg = style.lookup(base, "background", state=("selected",))
                    selected_fg = style.lookup(base, "foreground", state=("selected",))
                    assert contrast(selected_fg, selected_bg) >= 4.49, (name, "tree selection", selected_fg, selected_bg)
                    if mode == "light":
                        assert contrast(selected_bg, bg) >= 3, (name, "tree selection imperceptible", selected_bg, bg)
                    selected_count += 1
        report["dialogs"].append({"name": name, "activeTextWidgets": text_count, "minContrast": minimum, "ttkWidgets": ttk_count,
                                   "selectedStylesChecked": selected_count})
    def close(window):
        # Use actual Escape keyboard through accessibility integration.
        focus = next((w for w in descendants(window) if isinstance(w, tk.Button) and w.winfo_ismapped()
                      and str(w.cget("state")) != "disabled"), window)
        focus.focus_force()
        settle()
        pointer.key("Escape")
        settle()
        assert not window.winfo_exists(), str(window)
    try:
        audit(app, "main")
        shot(app, "main")
        if select_view(app, "queue"):
            audit(app, "main-queue")
            shot(app, "main-queue")
            assert select_view(app, "workspace")
        if args.phase == "third":
            assert not errors
            return
        click(app._settings_button)
        settings = app._settings_window
        audit(settings, "settings")
        shot(settings, "settings")
        # Both existing save and new appearance actions remain reachable.
        for label in ("保存设置", "恢复默认", "查看诊断日志", "外观"):
            assert action(settings, label).winfo_height() >= 44
            w = action(settings, label)
            assert app.winfo_containing(w.winfo_rootx() + w.winfo_width() // 2,
                                       w.winfo_rooty() + w.winfo_height() // 2) is w, label
        # Inspect the original setting state, but never change it.
        workspace_path = preference_path().with_name("workspace-options.json")
        original_workspace = workspace_path.read_bytes() if workspace_path.is_file() else None
        click(action(settings, "外观"))
        appearance = settings._appearance_window
        audit(appearance, "appearance")
        shot(appearance, "appearance-before")
        radio = next(w for w in descendants(appearance) if isinstance(w, tk.Radiobutton) and w.cget("value") == next_mode)
        assert radio.winfo_height() >= 44
        # Closing an unsaved choice must not commit it. This is real native
        # input, not writing the preference directly from the test.
        click(radio)
        click(action(appearance, "关闭"))
        assert read_mode() == mode and not appearance.winfo_exists()
        if args.phase == "first":
            assert not preference_path().exists()
        click(action(settings, "外观"))
        appearance = settings._appearance_window
        radio = next(w for w in descendants(appearance) if isinstance(w, tk.Radiobutton) and w.cget("value") == next_mode)
        variable = radio.cget("variable")
        assert radio.getvar(variable) == mode
        # True keyboard selection and actual save click on the reopened dialog.
        radio.focus_force()
        settle()
        assert appearance.focus_get() is radio
        pointer.key("space")
        settle()
        assert radio.getvar(variable) == next_mode
        report["unsavedChoiceDidNotPersist"] = True
        report["keyboardAppearanceSelection"] = True
        click(action(appearance, "保存外观"))
        assert read_mode() == next_mode and THEME_MODE == mode and app.cget("bg") == ui.BG
        assert json.loads(preference_path().read_text(encoding="utf-8")) == {"version": 1, "mode": next_mode}
        assert (workspace_path.read_bytes() if workspace_path.is_file() else None) == original_workspace
        assert any("重新打开本机工作台后生效" in str(w.cget("text")) for w in descendants(appearance) if isinstance(w, tk.Label))
        shot(appearance, "appearance-saved")
        report["saved"] = next_mode
        click(action(appearance, "关闭"))
        assert not appearance.winfo_exists()
        close(settings)
        for key, attr in (
            ("history", "_task_center_window"), ("library", "_media_library_window"),
            ("subscriptions", "_subscriptions_window"), ("transcript", "_transcript_workspace_window"),
            ("tools", "_tools_window"),
        ):
            show_desktop_presenter(app, key)
            settle()
            window = getattr(app, attr)
            audit(window, key)
            shot(window, key)
            close(window)
        click(app._diagnostic_log_button)
        window = app._diagnostic_log_window
        audit(window, "logs")
        shot(window, "logs")
        close(window)
        click(app._media_cleanup_button)
        window = app._media_cleanup_workbench
        audit(window, "media-cleanup")
        # Exact preview backdrop/placeholder contrast in the themed editor.
        previews = [w for w in descendants(window) if isinstance(w, tk.Canvas)
                    and w.cget("bg") == COLOR["media_preview"]]
        assert previews, "missing neutral preview"
        for canvas in previews:
            for item in canvas.find_all():
                if canvas.type(item) == "text":
                    fill = canvas.itemcget(item, "fill")
                    assert contrast(fill, canvas.cget("bg")) >= 4.5, (fill, canvas.cget("bg"))
        shot(window, "media-cleanup")
        close(window)
        assert not errors, errors
    finally:
        (target / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        pointer.close()
        app.destroy()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--screens", type=Path, required=True)
    parser.add_argument("--geometry", default="1366x900")
    parser.add_argument("--tk-scale", type=float, default=1.333)
    parser.add_argument("--phase", choices=("first", "second", "third"))
    args = parser.parse_args()
    args.screens = args.screens.resolve()
    if args.phase:
        return child(args)
    args.screens.mkdir(parents=True, exist_ok=True)
    from desktop_appearance import read_mode, save_mode
    with tempfile.TemporaryDirectory(prefix="galaxy-appearance-") as tmp:
        # Explicit pure persistence checks, including invalid/unsupported
        # schemas, missing path, overlarge input and link preservation.
        path = Path(tmp) / "preference.json"
        assert read_mode(path) == "dark" and not path.exists()
        for bad in (b"[]", b'{"version":2,"mode":"light"}', b'{"version":1,"mode":"pink"}', b"{" * 300):
            path.write_bytes(bad)
            assert read_mode(path) == "dark"
        save_mode("light", path)
        assert read_mode(path) == "light"
        try:
            save_mode("pink", path)
        except ValueError:
            pass
        else:
            raise AssertionError("unknown appearance accepted")
        assert read_mode(path) == "light"
        if os.name != "nt":
            link = Path(tmp) / "link.json"
            link.symlink_to(path)
            assert read_mode(link) == "dark"
            try:
                save_mode("dark", link)
            except OSError:
                pass
            else:
                raise AssertionError("linked setting overwritten")
            assert link.is_symlink() and read_mode(path) == "light"
        env = dict(os.environ, **isolated_runtime(Path(tmp) / "runtime"))
        for phase in ("first", "second", "third"):
            subprocess.run([sys.executable, str(Path(__file__).resolve()), "--screens", str(args.screens),
                            "--geometry", args.geometry, "--tk-scale", str(args.tk_scale), "--phase", phase],
                           env=env, check=True, timeout=70)
        persisted = Path(env["GALAXY_HOME"]) / "state" / "desktop-appearance.json"
        assert read_mode(persisted) == "dark"
        print("Native appearance dark -> light -> dark persisted in three independent Tk processes")


if __name__ == "__main__":
    main()
