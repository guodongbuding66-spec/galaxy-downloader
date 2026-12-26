"""Actual Reader workspace UI on self-authored local files.

Real X11/Tk input, Reader's actual local SQLite/import/settings/annotation APIs
through the visible UI. Only the system file chooser is adapted to select
the owned fixture; no external network, no protected documents.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import runpy
import sys
import tempfile
import time
import tkinter as tk
from tkinter import ttk
from tkinter.scrolledtext import ScrolledText

from PIL import ImageGrab
from native_test_runtime import isolated_runtime

SOURCE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SOURCE / "local-engine"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--screens", type=Path, required=True)
    parser.add_argument("--geometry", default="1120x760")
    parser.add_argument("--tk-scale", type=float, default=1.333)
    parser.add_argument("--appearance", choices=("dark", "light"), default="light")
    args = parser.parse_args()
    out = args.screens.resolve()
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="galaxy-reader-workspace-") as tmp:
        root = Path(tmp)
        os.environ.update(isolated_runtime(root / "runtime"))
        from desktop_appearance import save_mode
        save_mode(args.appearance)
        original = tk.Tk.__init__
        def scaled(widget, *values, **kwargs):
            original(widget, *values, **kwargs)
            widget.tk.call("tk", "scaling", args.tk_scale)
        tk.Tk.__init__ = scaled
        import entrypoint
        import desktop_reader as reader
        from desktop_design_tokens import THEME_MODE
        from reader_workspace import list_books, list_bookmarks, list_annotations, book_file_path
        assert THEME_MODE == args.appearance
        pointer_cls = runpy.run_path(str(SOURCE / "scripts/test-native-media-cleanup-batch-ui.py"))["Pointer"]
        fixture = root / ("owned-reader-alpha-" + "long-title-" * 9 + ".txt")
        fixture.write_text("Owned local reader fixture. These are self-authored test notes.\n" * 24, encoding="utf-8")
        digest = hashlib.sha256(fixture.read_bytes()).hexdigest()
        chooser_calls = []
        reader.filedialog.askopenfilename = lambda **kwargs: chooser_calls.append(str(kwargs.get("title"))) or str(fixture)
        errors, checks = [], []
        app = entrypoint.engine.EngineWindow(None)
        app.geometry(("1366x900" if args.tk_scale < 2 else "1020x720") + "+10+10")
        app.report_callback_exception = lambda *exc: errors.append(str(exc[1]))
        app.tk.createcommand("bgerror", lambda message: errors.append(str(message)))
        app.update()
        pointer = pointer_cls()

        def settle(seconds=.07):
            end = time.monotonic() + seconds
            while time.monotonic() < end:
                app.update()
                time.sleep(.008)

        def descendants(widget):
            for child in widget.winfo_children():
                if isinstance(child, tk.Toplevel):
                    continue
                yield child
                yield from descendants(child)

        def bounds(widget):
            x, y = widget.winfo_rootx(), widget.winfo_rooty()
            return x, y, x + widget.winfo_width(), y + widget.winfo_height()

        def reveal(widget):
            parents = []
            current = widget.master
            while current is not None and current is not widget.winfo_toplevel():
                if isinstance(current, tk.Canvas):
                    parents.append(current)
                current = current.master
            for canvas in parents:
                region = canvas.bbox("all")
                if region and region[3] > region[1]:
                    top = canvas.canvasy(widget.winfo_rooty() - canvas.winfo_rooty())
                    canvas.yview_moveto((top - region[1] - (canvas.winfo_height() - widget.winfo_height()) / 2)
                                        / (region[3] - region[1]))
                    settle(.04)

        def click_widget(widget):
            assert str(widget.cget("state")) != "disabled", (str(widget), "disabled")
            reveal(widget)
            widget.focus_force()
            settle()
            pointer.click(widget)
            settle(.12)
            assert not errors, errors

        def opening():
            toggle = next(w for w in descendants(app) if isinstance(w, tk.Button) and
                          str(w.cget("textvariable")) == str(app._advanced_toggle_var))
            if not app._advanced_open:
                click_widget(toggle)
            assert app._advanced_open
            button = next(w for w in descendants(app) if isinstance(w, tk.Button) and w.cget("text") == "打开 Reader")
            click_widget(button)
            window = app._reader_workspace_window
            assert window.winfo_exists() and window.winfo_ismapped()
            window.geometry(args.geometry + "+10+10")
            settle(.22)
            return window

        def active(widget, window, notebook):
            current = widget
            while current.master is not None and current is not window:
                if current.master is notebook and str(current) != str(notebook.select()):
                    return False
                current = current.master
            return True

        def button(window, label):
            return next(w for w in descendants(window) if isinstance(w, tk.Button) and w.cget("text") == label and
                        active(w, window, notebook))

        def click(label):
            click_widget(button(dialog, label))
            checks.append(label)

        def shot(name, window=None):
            settle()
            ImageGrab.grab(xdisplay=os.environ["DISPLAY"], bbox=bounds(window or dialog)).save(out / (name + ".png"))

        def text_values(window):
            return [w.get("1.0", "end-1c") for w in descendants(window)
                    if isinstance(w, tk.Text) and str(w.cget("state")) == "disabled"]

        def status(expected):
            assert expected in text_values(dialog), (expected, text_values(dialog))

        def count(expected):
            assert any(w.winfo_ismapped() and str(w.cget("text")) == expected for w in descendants(dialog)
                       if isinstance(w, tk.Label)), expected

        def select_tab(index):
            if notebook.index(notebook.select()) != index:
                notebook.focus_force()
                settle(.04)
                move = "Right" if index > notebook.index(notebook.select()) else "Left"
                while notebook.index(notebook.select()) != index:
                    previous = notebook.index(notebook.select())
                    pointer.key(move)
                    settle(.1)
                    assert notebook.index(notebook.select()) != previous, "notebook keyboard navigation stalled"
            assert notebook.index(notebook.select()) == index

        def audit_page(index, name):
            select_tab(index)
            result = []
            for w in descendants(dialog):
                if not active(w, dialog, notebook) or not w.winfo_manager():
                    continue
                if isinstance(w, (tk.Button, tk.Checkbutton)):
                    assert w.winfo_ismapped(), ("unmapped action", w.cget("text"))
                    reveal(w)
                    x,y,r,b = bounds(w)
                    assert w.winfo_width() >= w.winfo_reqwidth() and w.winfo_height() >= max(44, w.winfo_reqheight()), (w.cget("text"), bounds(w))
                    p = w.master
                    while p is not None:
                        a,c,d,e = bounds(p)
                        assert a <= x and c <= y and d >= r and e >= b, ("action clipped", w.cget("text"), str(p))
                        if p is dialog:break
                        p = p.master
                    assert all(app.winfo_containing(px,(y+b)//2) is w for px in (x+4,(x+r)//2,r-5)), ("hit", w.cget("text"))
                    result.append({"label": str(w.cget("text")), "state": str(w.cget("state")), "bounds": bounds(w),
                                   "requiredWidth": w.winfo_reqwidth(), "requiredHeight": w.winfo_reqheight()})
                elif isinstance(w, tk.Label) and str(w.cget("text") or "").strip():
                    assert w.winfo_ismapped() and w.winfo_width() >= w.winfo_reqwidth() and w.winfo_height() >= w.winfo_reqheight(), ("label",w.cget("text"))
                elif isinstance(w, (tk.Entry, ttk.Combobox)):
                    assert w.winfo_ismapped(), ("field unmapped", str(w))
                    x, _, r, _ = bounds(w)
                    p = w.master
                    while p is not None:
                        a, _, d, _ = bounds(p)
                        assert a <= x and r <= d, ("field horizontal clipping",str(w))
                        if p is dialog:break
                        p = p.master
            # Page transitions keep the always-visible import/search/count
            # outside every scrolled notebook page.
            for label in ("导入", "搜索/刷新"):
                w = button(dialog, label)
                assert not any(isinstance(parent, tk.Canvas) for parent in ancestors(w, dialog))
            assert len(result) >= 3, result
            shot(name)
            return result

        def ancestors(widget, top):
            current = widget.master
            while current is not None and current is not top:
                yield current
                current = current.master

        def traverse(reverse=False):
            query.focus_force()
            settle(.06)
            expected = {w for w in descendants(dialog) if isinstance(w,(tk.Button,tk.Checkbutton)) and
                        active(w,dialog,notebook) and w.winfo_ismapped() and str(w.cget("state")) != "disabled"}
            visited = set()
            shift = pointer.x11.XKeysymToKeycode(pointer.d,pointer.x11.XStringToKeysym(b"Shift_L"))
            tab = pointer.x11.XKeysymToKeycode(pointer.d,pointer.x11.XStringToKeysym(b"Tab"))
            for _ in range(90):
                if reverse:pointer.xtst.XTestFakeKeyEvent(pointer.d,shift,1,0)
                pointer.xtst.XTestFakeKeyEvent(pointer.d,tab,1,0)
                pointer.xtst.XTestFakeKeyEvent(pointer.d,tab,0,0)
                if reverse:pointer.xtst.XTestFakeKeyEvent(pointer.d,shift,0,0)
                pointer.x11.XSync(pointer.d,0)
                settle(.035)
                focused = dialog.focus_get()
                if focused is query:break
                assert focused is not None and focused.winfo_toplevel() is dialog and focused not in visited, ("keyboard focus",focused)
                visited.add(focused)
                if focused in expected:
                    x,y,r,b=bounds(focused)
                    assert app.winfo_containing((x+r)//2,(y+b)//2) is focused, ("keyboard target hidden",str(focused))
            else:raise AssertionError("keyboard cyclic traversal did not return to search")
            assert expected.issubset(visited), ("unreachable actions", [w.cget("text") for w in expected-visited])
            return {"focusStops":len(visited),"enabledActions":len(expected)}

        def set_entry(widget, value):
            reveal(widget)
            widget.focus_force()
            settle(.05)
            widget.delete(0,"end")
            widget.insert(0,value)
            settle(.05)

        def fields(kind):
            return [w for w in descendants(dialog) if isinstance(w,kind) and active(w,dialog,notebook) and w.winfo_ismapped()]

        def book():
            rows=list_books(entrypoint.engine)
            assert len(rows)==1,rows
            return rows[0]

        report={"geometry":args.geometry,"scale":args.tk_scale,"appearance":args.appearance,"checks":checks,"errors":errors}
        try:
            assert list_books(entrypoint.engine)==[]
            dialog=opening()
            notebook=next(w for w in descendants(dialog) if isinstance(w,ttk.Notebook))
            query=next(w for w in descendants(dialog) if isinstance(w,tk.Entry) and w.master==button(dialog,"搜索/刷新").master)
            shot("empty")
            import_action = button(dialog, "导入")
            x, y, r, b = bounds(import_action)
            report["firstUseImport"] = {"mapped": bool(import_action.winfo_ismapped()), "bounds": bounds(import_action),
                                        "requiredWidth": import_action.winfo_reqwidth(), "requiredHeight": import_action.winfo_reqheight()}
            assert import_action.winfo_ismapped() and import_action.winfo_width() >= import_action.winfo_reqwidth() and import_action.winfo_height() >= 44 and app.winfo_containing((x+r)//2,(y+b)//2) is import_action, ("first-use import not reachable", report["firstUseImport"])
            count("0 本")
            empty_save = button(dialog, "保存进度")
            reveal(empty_save)
            settle()
            assert str(empty_save.cget("state")) == "disabled"
            # A real click on the disabled action may neither run its
            # command nor write to the empty shelf.
            pointer.click(empty_save)
            settle(.12)
            status("就绪")
            checks.append("空书库保存进度禁用")
            assert not list_books(entrypoint.engine)
            # Actual mouse click into import; chooser returns owned local text.
            click("导入")
            assert chooser_calls == ["导入 Reader"]
            item=book()
            ident=item["id"]
            assert item["title"]==fixture.stem and item["format"]=="txt"
            assert hashlib.sha256(book_file_path(entrypoint.engine,ident).read_bytes()).hexdigest()==digest
            count("1 本")
            status("已导入")
            assert any(fixture.stem in value for value in text_values(dialog))
            shot("imported")

            # Search real Reader's catalog using actual X11 key events.
            query.focus_force()
            settle()
            for key in "absentxyz":pointer.key(key)
            settle()
            click("搜索/刷新")
            count("0 本")
            set_entry(query,"alpha")
            pointer.key("Return")
            settle()
            count("1 本")
            status("书籍列表已刷新")
            checks.append("搜索键盘Return")
            set_entry(query,"")
            click("搜索/刷新")

            progress_entries=[w for w in fields(tk.Entry) if w is not query and not isinstance(w,ttk.Combobox)]
            assert len(progress_entries)==2
            progress,locator=progress_entries
            set_entry(progress,"37.5")
            set_entry(locator,"page:2")
            click("保存进度")
            assert book()["progressPercent"]==37.5 and book()["locator"]=="page:2"
            status("进度已保存")
            click("添加书签")
            marks=list_bookmarks(entrypoint.engine,ident)
            assert len(marks)==1 and marks[0]["locator"]=="page:2" and marks[0]["label"]=="37.5%"
            status("书签已添加")
            set_entry(progress,"bad")
            click("保存进度")
            assert any(value.startswith("失败：") for value in text_values(dialog))
            assert book()["progressPercent"]==37.5
            checks.append("invalid progress did not write")
            set_entry(progress,"37.5")
            report["progressLayout"]=audit_page(0,"progress")
            report["progressKeyboard"]={"forward":traverse(),"reverse":traverse(True)}
            for label in ("打开 PDF 阅读器","打开 EPUB 阅读器","打开 CBZ 阅读器"):
                assert str(button(dialog,label).cget("state"))=="disabled"

            select_tab(1)
            entries=[w for w in fields(tk.Entry) if w is not query and not isinstance(w,ttk.Combobox)]
            assert len(entries)==2
            set_entry(entries[0],"22")
            set_entry(entries[1],"640")
            combos=fields(ttk.Combobox)
            assert len(combos)==3
            combos[0].current(tuple(combos[0].cget("values")).index("sepia"))
            settle()
            assert all(str(w.cget("state"))=="disabled" for w in combos[1:])
            focus=next(w for w in fields(tk.Checkbutton) if "Focus Mode" in str(w.cget("text")))
            click_widget(focus)
            checks.append("专注模式")
            click("保存阅读设置")
            settings=book()["settings"]
            assert settings["fontSize"]==22 and settings["contentWidth"]==640 and settings["theme"]=="sepia" and settings["focusMode"] is True
            status("阅读设置已保存")
            report["settingsLayout"]=audit_page(1,"settings")
            report["settingsKeyboard"]={"forward":traverse(),"reverse":traverse(True)}

            select_tab(2)
            annotation_combo=fields(ttk.Combobox)[0]
            annotation_combo.current(tuple(annotation_combo.cget("values")).index("note"))
            annotation_locator=next(w for w in fields(tk.Entry) if w is not query and not isinstance(w,ttk.Combobox))
            set_entry(annotation_locator,"page:2")
            editors=[w for w in fields(ScrolledText)]
            assert len(editors)==2
            editors[0].insert("1.0","Owned local reader fixture.")
            editors[1].insert("1.0","QA self-authored note")
            click("添加标注")
            records=list_annotations(entrypoint.engine,ident)
            assert len(records)==1 and records[0]["kind"]=="note" and records[0]["locator"]=="page:2" and records[0]["note"]=="QA self-authored note"
            status("标注已添加")
            report["annotationLayout"]=audit_page(2,"annotation-added")
            report["annotationKeyboard"]={"forward":traverse(),"reverse":traverse(True)}
            assert records and list_annotations(entrypoint.engine,ident)
            click("删除所选")
            assert list_annotations(entrypoint.engine,ident)==[]
            status("标注已删除")
            shot("annotation-deleted")

            # Real close/reopen preserves all persisted file/reading data.
            dialog.tk.call(dialog.protocol("WM_DELETE_WINDOW"))
            settle()
            assert not dialog.winfo_exists()
            dialog=opening()
            notebook=next(w for w in descendants(dialog) if isinstance(w,ttk.Notebook))
            query=next(w for w in descendants(dialog) if isinstance(w,tk.Entry) and w.master==button(dialog,"搜索/刷新").master)
            current=book()
            assert current["progressPercent"]==37.5 and current["locator"]=="page:2" and current["settings"]==settings
            assert len(list_bookmarks(entrypoint.engine,ident))==1 and not list_annotations(entrypoint.engine,ident)
            assert hashlib.sha256(fixture.read_bytes()).hexdigest()==digest
            assert hashlib.sha256(book_file_path(entrypoint.engine,ident).read_bytes()).hexdigest()==digest
            report["ownedSHA256"]=digest;report["managedSHA256"]=digest;report["reopenPersisted"]=True
            shot("reopened")
            assert not errors,errors
        finally:
            (out/"report.json").write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf-8")
            pointer.close()
            app.destroy()


if __name__=="__main__":
    main()
