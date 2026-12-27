"""Real Tk/X11 subscriptions form, list, persisted settings and manual checks.

Source URLs are reserved .invalid fixtures in a fresh isolated runtime.
Only metadata discovery, acceptance of an auto-download queue submission and
message-box answers are controlled boundaries. The actual subscription storage,
parsing, scheduler policy, checks, baseline and acknowledgement are exercised.
No external website, credentials, actual download, or user records are used.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import runpy
import sys
import tempfile
import threading
import time
import traceback
import tkinter as tk
import tkinter.font as tkfont
from tkinter import ttk

from PIL import ImageGrab
from native_test_runtime import isolated_runtime

SOURCE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SOURCE / "local-engine"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--screens", type=Path, required=True)
    parser.add_argument("--geometry", default="1020x620")
    parser.add_argument("--form-geometry", default="650x560")
    parser.add_argument("--tk-scale", type=float, default=1.333)
    parser.add_argument("--appearance", choices=("light", "dark"), default="light")
    args = parser.parse_args()
    output = args.screens.resolve()
    output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="galaxy-subscriptions-qa-") as tmp:
        root = Path(tmp)
        os.environ.update(isolated_runtime(root / "runtime"))
        from desktop_appearance import save_mode
        save_mode(args.appearance)
        old_init = tk.Tk.__init__

        def scaled(widget, *a, **k):
            old_init(widget, *a, **k)
            widget.tk.call("tk", "scaling", args.tk_scale)
        tk.Tk.__init__ = scaled

        import entrypoint
        import desktop_subscriptions as desktop
        import subscriptions as storage
        from subscription_scheduler import due_subscription_ids
        from desktop_design_tokens import THEME_MODE
        assert THEME_MODE == args.appearance
        native = runpy.run_path(str(SOURCE / "scripts/test-native-media-cleanup-batch-ui.py"))
        pointer = native["Pointer"]()
        visible = native["fully_visible"]
        app = entrypoint.engine.EngineWindow(None)
        app.geometry(("1366x900" if args.tk_scale < 2 else "1020x720") + "+10+10")
        errors, checks, warnings, confirmations, discovered, submitted = [], [], [], [], [], []
        app.report_callback_exception = lambda *exc: errors.append("".join(traceback.format_exception(*exc)))
        app.tk.createcommand("bgerror", lambda message: errors.append(str(message)))
        app.update()

        engine = entrypoint.engine
        provider = {"ids": ("old",), "error": "", "block": False}
        started = threading.Event()
        release = threading.Event()
        alpha_url = "https://owned.example.invalid/channel?a=1"
        beta_url = "https://owned.example.invalid/playlist"

        def owned_metadata(_engine, item, *, max_entries=20):
            assert item["sourceUrl"] in (alpha_url, beta_url), "unexpected external source"
            assert item["browser"] == "none", "test must not read any browser credentials"
            discovered.append({"source": item["sourceUrl"], "maxEntries": max_entries})
            if provider["block"]:
                started.set()
                assert release.wait(5), "test provider release timeout"
            if provider["error"]:
                raise RuntimeError(provider["error"])
            return storage.parse_subscription_payload({
                "title": "Owned metadata provider",
                "entries": [{"id": value, "title": f"Owned {value}", "webpage_url": f"https://owned.example.invalid/media/{value}"}
                            for value in provider["ids"]],
            })

        storage.inspect_subscription_source = owned_metadata
        # Isolate automatic timer dispatch while exercising the actual manual
        # scheduler policy. Due eligibility is checked through its real API.
        desktop.due_subscription_ids = lambda *_a, **_k: []
        app.submit_bridge_job = lambda payload: (submitted.append(dict(payload)) or True, "owned-qa")
        desktop.messagebox.showwarning = lambda _title, text, **_kw: warnings.append(str(text))
        answer = {"yes": False}
        desktop.messagebox.askyesno = lambda _title, text, **_kw: (confirmations.append(str(text)) or answer["yes"])

        report = {"geometry": args.geometry, "formGeometry": args.form_geometry, "scale": args.tk_scale,
                  "appearance": args.appearance, "checks": checks, "errors": errors, "providerCalls": discovered,
                  "controlledQueueAdmissions": submitted, "warnings": warnings, "confirmationPrompts": confirmations}
        dialog = None

        def settle(seconds=.08):
            deadline = time.monotonic() + seconds
            while time.monotonic() < deadline:
                app.update()
                time.sleep(.008)

        def until(predicate, timeout=4):
            deadline = time.monotonic() + timeout
            while not predicate() and time.monotonic() < deadline:
                settle(.04)
            assert predicate(), "condition timed out"

        def descendants(widget):
            for child in widget.winfo_children():
                if isinstance(child, tk.Toplevel):
                    continue
                yield child
                yield from descendants(child)

        def shot(window, name):
            settle(.08)
            x, y = window.winfo_rootx(), window.winfo_rooty()
            ImageGrab.grab(bbox=(x, y, x + window.winfo_width(), y + window.winfo_height())).save(output / (name + ".png"))

        def buttons(window):
            return {str(w.cget("text")): w for w in descendants(window) if isinstance(w, tk.Button)}

        def enabled(widget):
            return str(widget.cget("state")) != "disabled"

        def hit(widget):
            assert visible(widget, widget.winfo_toplevel()), ("not visible", str(widget), widget.winfo_geometry())
            x, y = widget.winfo_rootx(), widget.winfo_rooty()
            assert widget.winfo_containing(x + widget.winfo_width() // 2, y + widget.winfo_height() // 2) is widget

        def click_widget(widget, *, focus=True):
            assert enabled(widget), ("disabled", str(widget))
            if focus:
                widget.focus_force()
                settle(.07)  # Scroll-surface FocusIn reveals the actual control.
            hit(widget)
            pointer.click(widget)
            settle(.12)
            assert not errors, errors

        def click(window, label):
            click_widget(buttons(window)[label])

        def change_entry(widget, value):
            click_widget(widget)
            widget.delete(0, "end")
            widget.insert(0, value)
            settle(.07)
            assert widget.get() == value

        def choose(combo, value):
            # Real native dropdown; use the Tcl-owned popup row coordinates,
            # not a simulated ComboboxSelected event or variable mutation.
            combo.focus_force()
            settle(.08)
            hit(combo)
            x = combo.winfo_rootx() + combo.winfo_width() - 12
            y = combo.winfo_rooty() + combo.winfo_height() // 2
            pointer.xtst.XTestFakeMotionEvent(pointer.d, -1, x, y, 0)
            pointer.xtst.XTestFakeButtonEvent(pointer.d, 1, 1, 0)
            pointer.xtst.XTestFakeButtonEvent(pointer.d, 1, 0, 0)
            pointer.x11.XSync(pointer.d, 0)
            settle(.12)
            index = tuple(combo.cget("values")).index(value)
            popup = str(combo.tk.call("ttk::combobox::PopdownWindow", str(combo)))

            def tcl_children(path):
                for child in combo.tk.splitlist(combo.tk.call("winfo", "children", path)):
                    yield str(child)
                    yield from tcl_children(child)
            listbox = next(c for c in tcl_children(popup) if str(combo.tk.call("winfo", "class", c)) == "Listbox")
            assert int(combo.tk.call("winfo", "ismapped", listbox))
            combo.tk.call(listbox, "see", index)
            settle(.04)
            px, py, width, height = map(int, combo.tk.splitlist(combo.tk.call(listbox, "bbox", index)))
            px += int(combo.tk.call("winfo", "rootx", listbox)) + max(2, width // 2)
            py += int(combo.tk.call("winfo", "rooty", listbox)) + height // 2
            assert str(combo.tk.call("winfo", "containing", px, py)) == listbox
            pointer.xtst.XTestFakeMotionEvent(pointer.d, -1, px, py, 0)
            pointer.xtst.XTestFakeButtonEvent(pointer.d, 1, 1, 0)
            pointer.xtst.XTestFakeButtonEvent(pointer.d, 1, 0, 0)
            pointer.x11.XSync(pointer.d, 0)
            settle(.1)
            assert combo.get() == value, (combo.get(), value)

        def checkbox_value(widget):
            return bool(int(widget.getvar(widget.cget("variable"))))

        def set_checkbox(widget, value):
            if checkbox_value(widget) != value:
                click_widget(widget)
            assert checkbox_value(widget) == value

        def keyboard_cycle(window, start, expected, reverse=False):
            start.focus_force()
            settle(.08)
            seen = set()
            shift = pointer.x11.XKeysymToKeycode(pointer.d, pointer.x11.XStringToKeysym(b"Shift_L"))
            tab = pointer.x11.XKeysymToKeycode(pointer.d, pointer.x11.XStringToKeysym(b"Tab"))
            for _ in range(45):
                if reverse:
                    pointer.xtst.XTestFakeKeyEvent(pointer.d, shift, 1, 0)
                pointer.xtst.XTestFakeKeyEvent(pointer.d, tab, 1, 0)
                pointer.xtst.XTestFakeKeyEvent(pointer.d, tab, 0, 0)
                if reverse:
                    pointer.xtst.XTestFakeKeyEvent(pointer.d, shift, 0, 0)
                pointer.x11.XSync(pointer.d, 0)
                settle(.07)
                focused = window.focus_get()
                if focused is start:
                    break
                assert focused is not None and focused.winfo_toplevel() is window and focused not in seen, ("focus cycle", focused)
                seen.add(focused)
                if focused in expected:
                    # Focus must itself bring the element fully into view,
                    # not merely reach a hidden widget behind the canvas.
                    hit(focused)
            else:
                raise AssertionError("Tab did not cycle")
            assert set(expected).issubset(seen | {start}), [str(w) for w in set(expected) - seen - {start}]
            return len(seen)

        def audit_buttons(window, names):
            actual = buttons(window)
            assert set(actual) == set(names), list(actual)
            result = {}
            for label, widget in actual.items():
                entry = {"mapped": bool(widget.winfo_ismapped()), "width": widget.winfo_width(),
                         "height": widget.winfo_height(), "reqWidth": widget.winfo_reqwidth(), "enabled": enabled(widget)}
                result[label] = entry
                assert entry["mapped"] and entry["height"] >= 44 and entry["width"] >= entry["reqWidth"], (label, entry)
                hit(widget)
            return result

        def open_workspace():
            # Tk can report a child mapped even when an ancestor canvas
            # is unmapped. Reveal the real compact queue surface first.
            if not app._subscriptions_button.winfo_viewable():
                switch = app._compact_workbench_switch
                assert switch.winfo_viewable()
                click_widget(switch)
                assert app._compact_workbench_queue.winfo_viewable()
                assert app._subscriptions_button.winfo_viewable()
            click_widget(app._subscriptions_button)
            window = app._subscriptions_window
            assert window.winfo_exists() and window.winfo_ismapped()
            window.geometry(args.geometry + "+20+20")
            settle(.18)
            return window

        def rows():
            return storage.load_subscriptions(engine)

        def item(source=alpha_url):
            return next(row for row in rows() if row["sourceUrl"] == source)

        def tree():
            return next(w for w in descendants(dialog) if isinstance(w, ttk.Treeview))

        def select(title):
            table = tree()
            table.xview_moveto(0)
            iid = next(i for i in table.get_children() if table.item(i, "values")[0] == title)
            table.see(iid)
            settle(.05)
            x, y, width, height = table.bbox(iid, "title")
            px, py = table.winfo_rootx() + x + min(30, width // 2), table.winfo_rooty() + y + height // 2
            assert table.winfo_containing(px, py) is table
            pointer.xtst.XTestFakeMotionEvent(pointer.d, -1, px, py, 0)
            pointer.xtst.XTestFakeButtonEvent(pointer.d, 1, 1, 0)
            pointer.xtst.XTestFakeButtonEvent(pointer.d, 1, 0, 0)
            pointer.x11.XSync(pointer.d, 0)
            settle(.08)
            assert table.selection() == (iid,)

        def feedback():
            widget = next(w for w in descendants(dialog) if isinstance(w, tk.Text))
            return widget.get("1.0", "end-1c")

        def count_text():
            return next(str(w.cget("text")) for w in descendants(dialog) if isinstance(w, tk.Label) and "个订阅" in str(w.cget("text")))

        def form(label, driver):
            # The real action enters a modal wait_window. Drive its controls
            # via Tk's actual event loop while preserving the nested wait.
            finished = []

            def drive():
                window = next(w for w in dialog.winfo_children() if isinstance(w, tk.Toplevel))
                try:
                    window.geometry(args.form_geometry + "+40+40")
                    settle(.18)
                    entries = [w for w in descendants(window) if isinstance(w, tk.Entry) and not isinstance(w, ttk.Combobox)]
                    combos = [w for w in descendants(window) if isinstance(w, ttk.Combobox)]
                    checks_by_label = {str(w.cget("text")): w for w in descendants(window) if isinstance(w, tk.Checkbutton)}
                    assert len(entries) == 2 and len(combos) == 4 and len(checks_by_label) == 3
                    driver(window, entries, combos, checks_by_label)
                    assert not window.winfo_exists()
                    finished.append(True)
                except BaseException:
                    errors.append(traceback.format_exc())
                    if window.winfo_exists():
                        window.destroy()
            app.after(150, drive)
            click(dialog, label)
            assert finished == [True], errors

        def verify(label, condition):
            assert condition, label
            checks.append(label)

        def journey():
            nonlocal dialog
            try:
                dialog = open_workspace()
                shot(dialog, "empty")
                labels = ("新增订阅", "编辑", "删除", "立即检查", "刷新")
                report["mainEmpty"] = audit_buttons(dialog, labels)
                report["mainLabels"] = []
                for widget in descendants(dialog):
                    if isinstance(widget, tk.Label):
                        actual = (widget.winfo_width(), widget.winfo_height())
                        required = (widget.winfo_reqwidth(), widget.winfo_reqheight())
                        assert actual[0] >= required[0] and actual[1] >= required[1], (widget.cget("text"), actual, required)
                        report["mainLabels"].append({"text": str(widget.cget("text")), "size": actual, "required": required})
                verify("空列表禁用选择动作", not rows() and all(not enabled(buttons(dialog)[n]) for n in ("编辑", "删除", "立即检查")))
                click(dialog, "刷新")
                verify("真实刷新空列表不联网", count_text() == "共 0 个订阅 · 自动下载 0 个" and not discovered)

                def create_alpha(window, entries, combos, toggles):
                    report["modalFooter"] = audit_buttons(window, ("保存订阅", "取消"))
                    expected = [*entries, *combos, *toggles.values(), *buttons(window).values()]
                    report["modalKeyboard"] = [keyboard_cycle(window, entries[0], expected),
                                               keyboard_cycle(window, entries[0], expected, True)]
                    # Intro, policy note and every form label are measured
                    # at the actual DPI. A long note is scrollable, never
                    # horizontally cut or compressed to a 1px label.
                    report["formLabels"] = []
                    for widget in descendants(window):
                        if isinstance(widget, tk.Label):
                            actual = (widget.winfo_width(), widget.winfo_height())
                            required = (widget.winfo_reqwidth(), widget.winfo_reqheight())
                            assert actual[0] >= required[0] and actual[1] >= required[1], (widget.cget("text"), actual, required)
                            report["formLabels"].append({"text": str(widget.cget("text")), "size": actual, "required": required})
                    canvas = next(w for w in descendants(window) if isinstance(w, tk.Canvas))
                    canvas.yview_moveto(0);settle(.08)
                    shot(window, "form-intro")
                    canvas.yview_moveto(1);settle(.08)
                    shot(window, "form-policy")
                    assert not discovered
                    click(window, "保存订阅")
                    verify("空URL保留表单并明确警告", window.winfo_exists() and "请输入" in warnings[-1] and not rows())
                    change_entry(entries[0], alpha_url + "&utm_source=owned&token=fixture-only")
                    change_entry(entries[1], "Owned alpha")
                    choose(combos[1], "30 分钟")
                    choose(combos[2], "1080")
                    choose(combos[3], "192")
                    click_widget(entries[0])
                    shot(window, "form-top")
                    toggles["下载视频时包含音频"].focus_force()
                    settle(.08);hit(toggles["下载视频时包含音频"])
                    shot(window, "form-bottom")
                    click(window, "保存订阅")
                form("新增订阅", create_alpha)
                alpha = item()
                verify("新增本地记录、规范化秘密查询、默认不自动下载",
                       len(rows()) == 1 and alpha["title"] == "Owned alpha" and alpha["sourceUrl"] == alpha_url
                       and alpha["intervalMinutes"] == 30 and alpha["videoQuality"] == "1080"
                       and alpha["audioQuality"] == "192" and alpha["browser"] == "none" and alpha["enabled"]
                       and alpha["includeAudio"] and not alpha["autoDownload"] and not discovered and not due_subscription_ids(engine))

                def duplicate(window, entries, _combos, _toggles):
                    change_entry(entries[0], alpha_url)
                    click(window, "保存订阅")
                form("新增订阅", duplicate)
                verify("真实重复来源拒绝不产生第二条", len(rows()) == 1 and "already subscribed" in warnings[-1] and not discovered)

                def cancel_new(window, entries, combos, _toggles):
                    change_entry(entries[0], beta_url)
                    for browser in ("Microsoft Edge", "Google Chrome", "Firefox", "Brave", "不使用浏览器登录"):
                        choose(combos[0], browser)
                    click(window, "取消")
                form("新增订阅", cancel_new)
                verify("真实浏览器标签切换并取消，无凭证访问或写入", len(rows()) == 1 and not discovered)

                for invalid_source in ("https://user:fixture@owned.example.invalid/channel", "http://localhost/owned"):
                    def invalid(window, entries, _combos, _toggles):
                        change_entry(entries[0], invalid_source)
                        click(window, "保存订阅")
                    form("新增订阅", invalid)
                    assert len(rows()) == 1 and "Invalid subscription settings" in warnings[-1] and not discovered
                verify("凭证URL与localhost校验保持拒绝，0元数据请求", True)

                def create_beta(window, entries, _combos, _toggles):
                    change_entry(entries[0], beta_url)
                    change_entry(entries[1], "Owned beta")
                    click(window, "保存订阅")
                form("新增订阅", create_beta)
                verify("第二条新增与计数独立", len(rows()) == 2 and count_text() == "共 2 个订阅 · 自动下载 0 个" and not discovered)
                select("Owned alpha")
                report["mainSelected"] = audit_buttons(dialog, labels)
                report["mainKeyboard"] = [keyboard_cycle(dialog, tree(), list(buttons(dialog).values())),
                                          keyboard_cycle(dialog, tree(), list(buttons(dialog).values()), True)]
                table = tree()
                heading_font = tkfont.Font(master=dialog, font=ttk.Style(dialog).lookup(table.cget("style") + ".Heading", "font"))
                report["columns"] = []
                for key in table.cget("columns"):
                    title = table.heading(key, "text")
                    actual = int(table.column(key, "width"))
                    required = heading_font.measure(title) + 16
                    assert actual >= required, (title, actual, required)
                    report["columns"].append({"title": title, "width": actual, "required": required})
                cell_font = tkfont.Font(master=dialog, font=ttk.Style(dialog).lookup(table.cget("style"), "font"))
                for column, values in {"interval": tuple(desktop.INTERVAL_LABELS.values()),
                                       "last": ("未检查", "2026-12-26 00:00:00 UTC"),
                                       "result": ("正常", "等待首次检查")}.items():
                    assert int(table.column(column, "width")) >= max(cell_font.measure(value) for value in values) + 16
                assert table.xview()[1] < 1
                horizontal = next(w for w in descendants(dialog) if isinstance(w, ttk.Scrollbar) and str(w.cget("orient")) == "horizontal")
                hit(horizontal)
                px = horizontal.winfo_rootx() + horizontal.winfo_width() - 5
                py = horizontal.winfo_rooty() + horizontal.winfo_height() // 2
                pointer.xtst.XTestFakeMotionEvent(pointer.d, -1, px, py, 0)
                pointer.xtst.XTestFakeButtonEvent(pointer.d, 1, 1, 0)
                pointer.xtst.XTestFakeButtonEvent(pointer.d, 1, 0, 0)
                pointer.x11.XSync(pointer.d, 0)
                settle(.08)
                assert table.xview()[0] > 0, "actual horizontal scrollbar click must scroll"
                table.xview_moveto(1);settle(.08)
                assert table.xview()[1] == 1
                shot(dialog, "table-horizontal-end")
                table.xview_moveto(0);settle(.08)
                shot(dialog, "populated")

                click(dialog, "立即检查")
                until(lambda: "首次检查完成" in feedback())
                verify("真实首次检查基线、不提交旧内容",
                       item()["seenEntryIds"] == ["old"] and item()["lastCheckedAt"] and len(discovered) == 1 and not submitted)
                assert tree().item(tree().selection()[0], "values")[5].endswith(" UTC"), "the actual UTC time label must be complete"
                provider["ids"] = ("new-manual", "old")
                click(dialog, "立即检查")
                until(lambda: "仅标记为已查看" in feedback())
                verify("非自动检查只标记新内容", "new-manual" in item()["seenEntryIds"] and len(discovered) == 2 and not submitted)
                assert count_text() == "共 2 个订阅 · 自动下载 0 个"
                shot(dialog, "manual-check")

                def edit_disabled(window, entries, combos, toggles):
                    assert entries[0].get() == alpha_url and entries[1].get() == "Owned alpha"
                    assert combos[1].get() == "30 分钟" and combos[2].get() == "1080"
                    set_checkbox(toggles["启用这个订阅"], False)
                    set_checkbox(toggles["发现新内容后自动加入下载队列"], True)
                    set_checkbox(toggles["下载视频时包含音频"], False)
                    choose(combos[1], "15 分钟")
                    choose(combos[2], "720")
                    choose(combos[3], "128")
                    change_entry(entries[1], "Owned alpha edited")
                    shot(window, "edit-options")
                    click(window, "保存订阅")
                form("编辑", edit_disabled)
                now = item()
                verify("真编辑三开关与画质间隔持久化及停用不调度",
                       now["id"] == alpha["id"] and now["title"] == "Owned alpha edited" and not now["enabled"]
                       and now["autoDownload"] and not now["includeAudio"] and now["intervalMinutes"] == 15
                       and now["videoQuality"] == "720" and now["audioQuality"] == "128" and not due_subscription_ids(engine))
                assert count_text() == "共 2 个订阅 · 自动下载 0 个"
                select("Owned alpha edited")

                def enable(window, _entries, _combos, toggles):
                    set_checkbox(toggles["启用这个订阅"], True)
                    click(window, "保存订阅")
                form("编辑", enable)
                verify("启用自动下载计数且未触发外部任务", item()["enabled"] and count_text() == "共 2 个订阅 · 自动下载 1 个" and not due_subscription_ids(engine) and not submitted)
                provider["ids"] = ("new-auto", "new-manual", "old")
                click(dialog, "立即检查")
                until(lambda: "已加入队列 1 项" in feedback())
                verify("真实手动自动下载检查只提交新条目",
                       len(submitted) == 1 and submitted[0]["sourceUrl"].endswith("/new-auto")
                       and submitted[0]["videoQuality"] == "720" and submitted[0]["audioQuality"] == "128"
                       and submitted[0]["includeAudio"] is False and submitted[0]["browser"] == "none"
                       and "new-auto" in item()["seenEntryIds"] and len(discovered) == 3)
                shot(dialog, "auto-check")

                # Real failed check, persisted state, bounded full feedback.
                provider["error"] = "Owned metadata fixture failure. " + "details visible by scrolling. " * 20
                select("Owned alpha edited")
                click(dialog, "立即检查")
                until(lambda: feedback().startswith("订阅检查失败"))
                verify("真实检查失败保留计数与可读状态", provider["error"] in feedback() and item()["lastError"] and len(submitted) == 1)
                assert count_text() == "共 2 个订阅 · 自动下载 1 个"
                shot(dialog, "check-error")
                status_view = next(w for w in descendants(dialog) if isinstance(w, tk.Text))
                assert status_view.yview()[1] < 1
                status_view.yview_moveto(1);settle(.08)
                assert status_view.yview()[1] == 1
                shot(dialog, "check-error-end")
                provider["error"] = ""

                # While a check is pending, real controls are disabled and a
                # closed window's completion must not touch a replaced view.
                provider["block"] = True
                provider["ids"] = ("new-auto", "new-manual", "old")
                select("Owned alpha edited")
                click(dialog, "立即检查")
                assert started.wait(2)
                assert feedback() == "正在检查订阅源…"
                verify("进行中选择动作真实禁用", all(not enabled(buttons(dialog)[n]) for n in ("编辑", "删除", "立即检查")))
                shot(dialog, "checking")
                # The table double-click is also an edit entry point. During
                # a check it must respect the disabled action.
                table = tree()
                x, y, width, height = table.bbox(table.selection()[0], "title")
                px, py = table.winfo_rootx() + x + min(30, width // 2), table.winfo_rooty() + y + height // 2
                pointer.xtst.XTestFakeMotionEvent(pointer.d, -1, px, py, 0)
                unexpected_modal = []
                def close_unexpected():
                    for child in dialog.winfo_children():
                        if isinstance(child, tk.Toplevel):
                            unexpected_modal.append(True)
                            child.destroy()
                app.after(120, close_unexpected)
                for _ in range(2):
                    pointer.xtst.XTestFakeButtonEvent(pointer.d, 1, 1, 0)
                    pointer.xtst.XTestFakeButtonEvent(pointer.d, 1, 0, 0)
                pointer.x11.XSync(pointer.d, 0)
                settle(.24)
                assert not unexpected_modal and not any(isinstance(w, tk.Toplevel) for w in dialog.winfo_children())
                old_dialog = dialog
                old_dialog.tk.call(old_dialog.protocol("WM_DELETE_WINDOW"))
                settle(.08)
                assert not old_dialog.winfo_exists()
                release.set()
                until(lambda: not item()["lastError"])
                settle(.2)
                assert not errors, errors
                provider["block"] = False
                dialog = open_workspace()
                verify("关闭待检查窗口并重开保留真实本地状态", len(rows()) == 2 and item()["enabled"] and not item()["lastError"])
                select("Owned alpha edited")

                # Deleting a subscription requires explicit confirmation and
                # must never touch existing output files.
                guard = engine.default_download_dir() / "owned-user-file.txt"
                guard.write_bytes(b"owned fixture: keep this file")
                before = rows()
                click(dialog, "删除")
                verify("拒绝删除确认不修改订阅或文件", rows() == before and guard.read_bytes() == b"owned fixture: keep this file")
                assert "不会删除已经下载的文件" in confirmations[-1]
                answer["yes"] = True
                click(dialog, "删除")
                verify("确认仅删除所选本地订阅并保留其他项与文件", len(rows()) == 1 and item(beta_url)["title"] == "Owned beta" and guard.read_bytes() == b"owned fixture: keep this file")
                select("Owned beta")
                click(dialog, "删除")
                verify("逐条确认删除后空列表正确", not rows() and count_text() == "共 0 个订阅 · 自动下载 0 个" and guard.exists())
                assert all(not enabled(buttons(dialog)[n]) for n in ("编辑", "删除", "立即检查"))
                shot(dialog, "empty-after-delete")
                verify("全程受控元数据与一次队列准入，未执行真实外网下载", len(discovered) == 5 and len(submitted) == 1 and not errors)
            except BaseException:
                errors.append(traceback.format_exc())
            finally:
                release.set()
                (output / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
                app.quit()

        app.after(100, journey)
        app.mainloop()
        pointer.close()
        app.destroy()
        assert not errors, errors
        print(f"Passed {len(checks)} actual subscription checks ({args.appearance} {args.geometry}, scaling {args.tk_scale})")


if __name__ == "__main__":
    main()
