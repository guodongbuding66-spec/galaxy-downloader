"""Linux/X11 native keyboard regression for the installed Desktop hook.

XTest sends real X input to the current focus; no invoking the handler, no
targeted Tk event_generate, no external media/network. The real music library
is empty and the EPUB is a self-authored local fixture. Screenshots and JSON
record each independently isolated case, including a failure before cleanup.
"""
from __future__ import annotations

import argparse
import ctypes
from ctypes.util import find_library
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
import traceback
from types import SimpleNamespace
from unittest.mock import patch

from PIL import ImageGrab

SOURCE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SOURCE / "local-engine"))
import desktop_accessibility as accessibility
import desktop_hooks


class Keyboard:
    def __init__(self):
        self.x11 = ctypes.CDLL(find_library("X11") or "libX11.so.6")
        self.xtst = ctypes.CDLL(find_library("Xtst") or "libXtst.so.6")
        self.x11.XOpenDisplay.argtypes = [ctypes.c_char_p]
        self.x11.XOpenDisplay.restype = ctypes.c_void_p
        self.x11.XKeysymToKeycode.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
        self.x11.XKeysymToKeycode.restype = ctypes.c_uint
        self.x11.XStringToKeysym.argtypes = [ctypes.c_char_p]
        self.x11.XStringToKeysym.restype = ctypes.c_ulong
        self.x11.XSync.argtypes = [ctypes.c_void_p, ctypes.c_int]
        self.x11.XCloseDisplay.argtypes = [ctypes.c_void_p]
        self.xtst.XTestFakeKeyEvent.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_int, ctypes.c_ulong]
        self.xtst.XTestFakeKeyEvent.restype = ctypes.c_int
        self.display = self.x11.XOpenDisplay(None)
        assert self.display, "X11 display unavailable"

    def key(self, name, down):
        code = self.x11.XKeysymToKeycode(self.display, self.x11.XStringToKeysym(name.encode("ascii")))
        assert code, name
        assert self.xtst.XTestFakeKeyEvent(self.display, code, int(down), 0)

    def press(self, name="Escape"):
        self.key(name, True)
        self.key(name, False)
        self.x11.XSync(self.display, 0)

    def close(self):
        self.x11.XCloseDisplay(self.display)


def settle(root, seconds=.09):
    until = time.monotonic() + seconds
    while time.monotonic() < until:
        root.update()
        time.sleep(.008)


def focus(root, widget):
    widget.focus_force()  # Activate this real X window/control in the isolated X server.
    settle(root)
    assert root.focus_get() == widget, (str(root.focus_get()), str(widget))


def descendants(widget):
    for child in widget.winfo_children():
        yield child
        yield from descendants(child)


def popup(parent, name, *, geometry="430x200+455+25"):
    dialog = tk.Toplevel(parent)
    dialog.title(name)
    dialog.geometry(geometry)
    tk.Label(dialog, text=name, font=("TkDefaultFont", 13, "bold")).pack(pady=8)
    first = tk.Entry(dialog, width=36)
    first.insert(0, "First keyboard control")
    first.pack(pady=5)
    second = tk.Entry(dialog, width=36)
    second.insert(0, "Second keyboard control")
    second.pack(pady=5)
    close_calls = []

    def close():
        close_calls.append("wm-delete")
        dialog.destroy()

    dialog.protocol("WM_DELETE_WINDOW", close)
    return dialog, first, second, close_calls


def child_cleanup(ctx):
    root = ctx.root
    dialog, first, _, calls = popup(root, "Focused child — Escape closes")
    settle(root)
    focus(root, first)
    ctx.shot("before")
    ctx.escape()
    assert not dialog.winfo_exists() and calls == ["wm-delete"] and root.winfo_exists(), calls


def map_focus(ctx):
    root = ctx.root
    focus(root, ctx.root_entry)
    dialog = tk.Toplevel(root)
    dialog.title("Background dialog must not steal focus")
    dialog.geometry("430x250+455+25")
    tk.Label(dialog, text="Background dialog must not steal focus").pack()
    tk.Entry(dialog, state="disabled").pack()
    tk.Entry(dialog, takefocus=False).pack()
    disabled_ttk = ttk.Entry(dialog)
    disabled_ttk.state(["disabled"])
    disabled_ttk.pack()
    first = tk.Entry(dialog)
    first.insert(0, "First eligible")
    first.pack()
    second = tk.Entry(dialog)
    second.insert(0, "Chosen by user")
    second.pack()
    settle(root)
    ctx.shot("background")
    assert root.focus_get() == ctx.root_entry, root.focus_get()
    dialog.focus_force()
    settle(root)
    assert root.focus_get() == first, ("initial activation", root.focus_get())
    focus(root, second)
    dialog.withdraw()
    settle(root)
    focus(root, ctx.root_entry)
    dialog.deiconify()
    settle(root)
    assert root.focus_get() == ctx.root_entry, ("remap stole focus", root.focus_get())
    dialog.focus_force()
    settle(root)
    # The explicit user choice is retained as the dialog's focus history.
    # Native window managers choose the activation target; under Xvfb, force
    # activation targets the top, so do not overwrite that with first.
    assert root.focus_get() != first, ("remap reset to first", root.focus_get())
    focus(root, second)
    ctx.escape()
    assert not dialog.winfo_exists()


def explicit_focus(ctx):
    root = ctx.root
    focus(root, ctx.root_entry)
    dialog, first, second, calls = popup(root, "Dialog-defined focus wins")
    # Product readers intentionally select their reading control before Map.
    second.focus_set()
    settle(root)
    assert dialog.focus_lastfor() == second, ("explicit pre-Map focus lost", dialog.focus_lastfor(), first)
    assert root.focus_get() in (ctx.root_entry, second), root.focus_get()
    focus(root, second)
    ctx.escape()
    assert not dialog.winfo_exists() and calls == ["wm-delete"]


def opt_out(ctx):
    root = ctx.root
    dialog, first, _, calls = popup(root, "Escape and initial focus opt-out")
    dialog._galaxy_escape_disabled = True
    dialog._galaxy_initial_focus_disabled = True
    settle(root)
    focus(root, dialog)
    ctx.shot("opt-out-top")
    ctx.escape()
    assert dialog.winfo_exists() and not calls
    focus(root, first)
    ctx.escape()
    assert dialog.winfo_exists() and not calls
    dialog._galaxy_escape_disabled = False
    ctx.escape()
    assert not dialog.winfo_exists() and calls == ["wm-delete"]


def repeat_configure(ctx):
    root = ctx.root
    custom = []
    dialog, first, _, calls = popup(root, "Repeated configure — one close callback")
    # A legitimate close handler may decline to close (e.g. confirm unsaved
    # work). Repeated configure/install must not invoke it twice per key.
    def close_request():
        custom.append("request")
    for _ in range(4):
        accessibility.configure_dialog_accessibility(dialog, close_handler=close_request)
        accessibility.install_desktop_accessibility(root)
        accessibility.install_desktop_accessibility(dialog)
        desktop_hooks.run_after_build_ui_hooks(root)
    settle(root)
    focus(root, first)
    ctx.escape()
    assert custom == ["request"] and dialog.winfo_exists() and not calls, custom
    ctx.escape()
    assert custom == ["request", "request"] and dialog.winfo_exists() and not calls
    # A specialized late binding must supersede a configured fallback.
    own = []
    dialog.bind("<Escape>", lambda _e: own.append("specific"), add="+")
    ctx.escape()
    assert own == ["specific"] and custom == ["request", "request"] and not calls
    assert dialog.winfo_exists()
    dialog.destroy()


def child_specific(ctx):
    root = ctx.root
    dialog, first, second, calls = popup(root, "Widget-specific Escape is not dismissed")
    actions = []
    first.bind("<Escape>", lambda _event: actions.append("entry"))
    second.bind("<Escape>", lambda _event: (actions.append("break"), "break")[1])
    settle(root)
    focus(root, first)
    ctx.escape()
    assert dialog.winfo_exists() and actions == ["entry"] and not calls
    focus(root, second)
    ctx.escape()
    assert dialog.winfo_exists() and actions == ["entry", "break"] and not calls
    focus(root, dialog)
    ctx.escape()
    assert not dialog.winfo_exists() and calls == ["wm-delete"]


def native_control_classes(ctx):
    root = ctx.root
    # Tk Entry/TEntry/Text have a built-in comment-only Escape binding. It
    # must not incorrectly disarm closing, unlike a real widget-specific
    # cancel action. This also exercises a regular keyboard-focused button.
    for kind in (ttk.Entry, tk.Text, tk.Button):
        dialog, _, _, calls = popup(root, f"Focused {kind.__name__}")
        extra = kind(dialog, height=2) if kind is tk.Text else kind(dialog)
        if kind is tk.Text:
            extra.configure(width=30)
        elif kind is tk.Button:
            extra.configure(text="Keyboard target")
        extra.pack()
        settle(root)
        focus(root, extra)
        ctx.shot(f"focused-{kind.__name__}")
        ctx.escape()
        assert not dialog.winfo_exists() and calls == ["wm-delete"], kind


def modified_shortcut(ctx):
    root = ctx.root
    dialog, first, _, calls = popup(root, "Modified key is not plain Escape")
    specific = []
    first.bind("<Shift-Escape>", lambda _event: specific.append("shift"))
    settle(root)
    focus(root, first)
    keyboard = ctx.keyboard
    keyboard.key("Shift_L", True)
    try:
        keyboard.press()
    finally:
        keyboard.key("Shift_L", False)
        keyboard.x11.XSync(keyboard.display, 0)
    settle(root)
    assert dialog.winfo_exists() and specific == ["shift"] and not calls
    ctx.escape()
    assert not dialog.winfo_exists() and calls == ["wm-delete"]


def reentrant_cleanup(ctx):
    root = ctx.root
    dialog, first, _, _ = popup(root, "Close handler pumps the event loop")
    calls = []
    def close():
        calls.append("wm-delete")
        if len(calls) == 1:
            # Simulate actual queued keyboard input while a cleanup handler
            # performs work. It must not enter that same cleanup twice.
            ctx.keyboard.press()
            settle(root)
            if dialog.winfo_exists():
                dialog.destroy()
    dialog.protocol("WM_DELETE_WINDOW", close)
    settle(root)
    focus(root, first)
    ctx.escape()
    assert not dialog.winfo_exists() and calls == ["wm-delete"], calls


def multiple_dialogs(ctx):
    root = ctx.root
    parent, p_entry, _, parent_calls = popup(root, "Parent dialog")
    nested, n_entry, _, nested_calls = popup(parent, "Nested modal dialog", geometry="430x200+455+280")
    peer, peer_entry, _, peer_calls = popup(root, "Independent peer", geometry="430x200+455+520")
    nested.transient(parent)
    nested.grab_set()
    settle(root)
    focus(root, n_entry)
    ctx.shot("all-open")
    ctx.escape()
    assert not nested.winfo_exists() and nested_calls == ["wm-delete"]
    assert parent.winfo_exists() and peer.winfo_exists() and not parent_calls and not peer_calls
    assert root.grab_current() is None
    focus(root, p_entry)
    ctx.escape()
    assert not parent.winfo_exists() and parent_calls == ["wm-delete"] and peer.winfo_exists()
    focus(root, peer_entry)
    ctx.escape()
    assert not peer.winfo_exists() and peer_calls == ["wm-delete"]
    reopened, _, entry, reopened_calls = popup(root, "Reopened dialog")
    settle(root)
    focus(root, entry)
    ctx.shot("reopened")
    ctx.escape()
    assert not reopened.winfo_exists() and reopened_calls == ["wm-delete"]


def modal_implicit_focus(ctx):
    root = ctx.root
    parent, parent_entry, _, parent_calls = popup(root, "Parent with locked modal")
    settle(root)
    focus(root, parent_entry)
    form, first, _, form_calls = popup(parent, "Grab modal without explicit focus", geometry="430x200+455+280")
    form.transient(parent)
    form.grab_set()
    settle(root)
    ctx.shot("modal-open")
    # Real media batch parameters form uses transient()+grab_set() without
    # an explicit focus_set. Keyboard belongs to the modal, not the parent.
    focused = root.focus_get()
    ctx.escape()
    assert focused == first, ("grabbed modal did not get initial focus", focused,
                              "parent close calls", parent_calls, "modal close calls", form_calls)
    assert parent.winfo_exists() and parent_calls == []
    assert not form.winfo_exists() and form_calls == ["wm-delete"]
    assert root.grab_current() is None
    focus(root, parent_entry)
    ctx.escape()
    assert not parent.winfo_exists() and parent_calls == ["wm-delete"]


def modal_escape_guard(ctx):
    root = ctx.root
    parent, parent_entry, _, parent_calls = popup(root, "Background parent")
    settle(root)
    focus(root, parent_entry)
    modal, first, _, modal_calls = popup(parent, "Grab modal with explicit focus opt-out", geometry="430x200+455+280")
    modal._galaxy_initial_focus_disabled = True
    modal.transient(parent)
    modal.grab_set()
    settle(root)
    assert root.focus_get() == parent_entry
    ctx.shot("opt-out-modal-with-parent-focus")
    ctx.escape()
    # A grab blocks the parent even if the modal intentionally opted out of
    # focus initialization or a focus event arrived in the wrong window.
    assert parent.winfo_exists() and modal.winfo_exists() and not parent_calls and not modal_calls
    focus(root, first)
    ctx.escape()
    assert parent.winfo_exists() and not parent_calls
    assert not modal.winfo_exists() and modal_calls == ["wm-delete"]
    assert root.grab_current() is None
    focus(root, parent_entry)
    ctx.escape()
    assert not parent.winfo_exists() and parent_calls == ["wm-delete"]


def modal_late_grab(ctx):
    root = ctx.root
    focus(root, ctx.root_entry)
    modal, first, _, calls = popup(root, "Modal grabs after already mapped", geometry="430x200+455+280")
    modal.transient(root)
    settle(root)
    assert root.focus_get() == ctx.root_entry
    modal.grab_set()
    settle(root)
    assert root.focus_get() == ctx.root_entry
    ctx.escape()
    # Do not replay Escape to a different dialog. Repair the now-stale
    # keyboard ownership, and only the next real key closes the modal.
    assert root.winfo_exists() and modal.winfo_exists() and not calls
    assert root.focus_get() == first
    ctx.shot("keyboard-recovered")
    ctx.escape()
    assert not modal.winfo_exists() and calls == ["wm-delete"] and root.grab_current() is None


def modal_other_app_focus(ctx):
    root = ctx.root
    # A separate Tk interpreter with input focus is an independently
    # active app/window on this X display. Modal Map must not activate a
    # different interpreter, even when it owns an app-local grab.
    other = tk.Tk()
    other.geometry("410x180+20+270")
    tk.Label(other, text="Other Tk application retains active focus").pack()
    other_entry = tk.Entry(other)
    other_entry.pack()
    try:
        other.update()
        other_entry.focus_force()
        other.update()
        assert other.focus_get() == other_entry
        form, first, _, calls = popup(root, "Inactive app's modal", geometry="430x200+455+280")
        form.transient(root)
        form.grab_set()
        settle(root)
        other.update()
        ctx.shot("other-app-active")
        assert other.focus_get() == other_entry and root.focus_get() is None
        # Deliberately activate the original app. Its modal can now receive
        # keyboard focus; it must not leave the underlying root as target.
        ctx.root_entry.focus_force()
        settle(root)
        assert root.focus_get() == first, root.focus_get()
        ctx.escape()
        assert not form.winfo_exists() and calls == ["wm-delete"]
        assert root.winfo_exists() and root.grab_current() is None
    finally:
        other.destroy()


def combo_popup(ctx):
    root = ctx.root
    dialog, first, _, calls = popup(root, "Combobox popup: Escape cancels choice")
    combo = ttk.Combobox(dialog, values=("One", "Two", "Three"), state="readonly")
    combo.current(0)
    combo.pack()
    settle(root)
    focus(root, combo)
    # Post the native Tk popup; the real keyboard Escape must dismiss it,
    # not destroy the containing dialog. The popup has Tcl-only widgets.
    combo.tk.call("ttk::combobox::Post", combo._w)
    settle(root)
    path = combo.tk.call("ttk::combobox::PopdownWindow", combo._w)
    assert int(combo.tk.call("winfo", "ismapped", path))
    ctx.shot("combobox-open")
    ctx.escape()
    assert dialog.winfo_exists() and not calls and not int(combo.tk.call("winfo", "ismapped", path))
    focus(root, first)
    ctx.escape()
    assert not dialog.winfo_exists() and calls == ["wm-delete"]


def music_specific(ctx):
    from desktop_music import _show_music
    from headless_music_api import HeadlessMusicApi
    root = ctx.root
    # Real local empty music API, isolated with no network/media, not a fake
    # Escape callback. The actual application handler clears a search and
    # returns None; it must not fall through and close even on the Toplevel.
    for name in ("downloads", "program", "data", "state"):
        (ctx.temp / name).mkdir()
    api = HeadlessMusicApi(ctx.temp / "downloads", program_dir=ctx.temp / "program",
                           data_dir=ctx.temp / "data", state_dir=ctx.temp / "state")
    with patch("desktop_music._api", return_value=api):
        _show_music(root, SimpleNamespace())
    dialog = root._music_workspace_window
    dialog.geometry("1040x720+20+20")
    settle(root)
    entry = next(w for w in descendants(dialog) if isinstance(w, tk.Entry))
    entry.insert(0, "local fixture query")
    focus(root, entry)
    ctx.escape()
    assert dialog.winfo_exists() and entry.get() == ""
    entry.insert(0, "clear with top focused")
    focus(root, dialog)
    ctx.shot("music-before-direct-escape")
    ctx.escape()
    assert dialog.winfo_exists() and entry.get() == "" and root._music_workspace_window is dialog
    focus(root, entry)
    ctx.shot("music-after-clear")


def epub_specific(ctx):
    from desktop_epub_reader import show_epub_reader
    from reader_workspace import import_book, update_reader_settings
    root = ctx.root
    temp = ctx.temp
    for name in ("data", "state"):
        (temp / name).mkdir()

    class Engine:
        APP_NAME = "R23 native EPUB fixture"
        app_dir = staticmethod(lambda: temp)
        data_dir = staticmethod(lambda: temp / "data")
        state_dir = staticmethod(lambda: temp / "state")

    path = temp / "self-authored.epub"
    runpy.run_path(str(SOURCE / "scripts/test-local-desktop-epub-reader.py"))["_write_epub"](path)
    book = import_book(Engine, path, title="R23 local fixture")
    # Use the actual reader control, not a stand-in for its Escape callback.
    update_reader_settings(Engine, book["id"], {"focusMode": True})
    book["settings"] = {**(book.get("settings") or {}), "focusMode": True}
    changes = []
    dialog = show_epub_reader(Engine, book, parent=root, on_change=lambda: changes.append("changed"))
    dialog.geometry("1120x740+10+10")
    settle(root)
    reader = next(w for w in descendants(dialog) if isinstance(w, tk.Text) and "Galaxy desktop reading" in w.get("1.0", "end"))
    focus_check = next(w for w in descendants(dialog) if isinstance(w, ttk.Checkbutton) and w.cget("text") == "Focus")
    # Ensure actual reader starts in focus mode via its actual control.
    if focus_check.instate(["!selected"]):
        focus_check.invoke()
        settle(root)
    assert focus_check.instate(["selected"])
    focus(root, reader)
    ctx.shot("epub-focus-mode")
    ctx.escape()
    assert dialog.winfo_exists() and focus_check.instate(["!selected"])
    ctx.shot("epub-focus-mode-exited")
    ctx.escape()
    assert not dialog.winfo_exists() and changes


def root_not_dialog(ctx):
    root = ctx.root
    calls = []
    root.protocol("WM_DELETE_WINDOW", lambda: calls.append("root-close"))
    focus(root, ctx.root_entry)
    ctx.escape()
    assert root.winfo_exists() and not calls
    dialog, first, _, _ = popup(root, "No WM_DELETE fallback")
    dialog.protocol("WM_DELETE_WINDOW", "")
    settle(root)
    focus(root, first)
    ctx.escape()
    assert not dialog.winfo_exists() and root.winfo_exists() and not calls


def pending_destroy(ctx):
    root = ctx.root
    dialog, _, _, _ = popup(root, "Destroyed before pending Map/Focus")
    root.update_idletasks()
    dialog.focus_force()
    # Queue scheduled focus work, then destroy immediately. No stale Tcl
    # callback or attempt to focus a replacement with a reused widget path.
    accessibility._focus_dialog_on_map(SimpleNamespace(widget=dialog))
    dialog.destroy()
    settle(root)
    focus(root, ctx.root_entry)
    ctx.escape()
    assert root.winfo_exists() and not ctx.errors


def same_path_reopen(ctx):
    root = ctx.root
    first = tk.Toplevel(root, name="reused")
    first.geometry("310x180+455+25")
    tk.Entry(first).pack()
    root.update_idletasks()
    accessibility._focus_dialog_on_map(SimpleNamespace(widget=first))
    first.destroy()
    replacement = tk.Toplevel(root, name="reused")
    replacement.geometry("310x180+455+25")
    replacement._galaxy_initial_focus_disabled = True
    new_input = tk.Entry(replacement)
    new_input.pack()
    settle(root)
    focus(root, replacement)
    assert not ctx.errors and root.focus_get() == replacement
    ctx.escape()
    assert not replacement.winfo_exists() and root.winfo_exists()


CASES = [child_cleanup, map_focus, explicit_focus, opt_out, repeat_configure,
         child_specific, native_control_classes, modified_shortcut, reentrant_cleanup,
         multiple_dialogs, modal_implicit_focus, modal_escape_guard, modal_late_grab, modal_other_app_focus,
         combo_popup, music_specific, epub_specific,
         root_not_dialog, pending_destroy, same_path_reopen]


class NativeWindow(tk.Tk):
    pass


def run_case(case, keyboard, screens):
    root = NativeWindow()
    root.title("Galaxy — real native keyboard regression")
    root.geometry("420x180+20+25")
    tk.Label(root, text="Galaxy Downloader · Keyboard QA", font=("TkDefaultFont", 14, "bold")).pack(pady=10)
    tk.Label(root, text=case.__name__, font=("TkDefaultFont", 11)).pack()
    root_entry = tk.Entry(root, width=40)
    root_entry.insert(0, "Main workbench keyboard control")
    root_entry.pack(pady=8)
    errors = []
    root.report_callback_exception = lambda *args: errors.append("".join(traceback.format_exception(*args)))
    root.tk.createcommand("bgerror", lambda msg: errors.append(str(msg)))
    desktop_hooks.run_after_build_ui_hooks(root)
    settle(root)

    def shot(suffix):
        ImageGrab.grab(xdisplay=os.environ["DISPLAY"]).save(screens / f"{case.__name__}-{suffix}.png")

    def escape():
        keyboard.press()
        settle(root)

    with tempfile.TemporaryDirectory(prefix="dialog-fixture-", dir=screens) as directory:
        ctx = SimpleNamespace(root=root, root_entry=root_entry, errors=errors,
                              escape=escape, shot=shot, temp=Path(directory), keyboard=keyboard)
        try:
            case(ctx)
            assert not errors, errors
            shot("pass")
            return {"case": case.__name__, "status": "PASS", "callbackErrors": errors}
        except Exception as exc:
            shot("fail")
            return {"case": case.__name__, "status": "FAIL", "error": str(exc),
                    "traceback": traceback.format_exc(), "callbackErrors": errors}
        finally:
            try:
                root.destroy()
            except tk.TclError:
                pass


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--screens", type=Path, required=True)
    args = parser.parse_args()
    args.screens.mkdir(parents=True, exist_ok=True)
    keyboard = Keyboard()
    try:
        results = []
        for case in CASES:
            outcome = run_case(case, keyboard, args.screens)
            results.append(outcome)
            print(json.dumps(outcome, ensure_ascii=False), flush=True)
    finally:
        keyboard.close()
    source = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=SOURCE, text=True).strip()
    tree = subprocess.check_output(["git", "rev-parse", "HEAD^{tree}"], cwd=SOURCE, text=True).strip()
    report = {"commit": source, "tree": tree, "keyboard": "XTestFakeKeyEvent to actual X focus",
              "system": tk.TkVersion, "cases": results}
    (args.screens / "report.json").write_text(json.dumps(report, indent=2, ensure_ascii=False))
    if any(result["status"] != "PASS" for result in results):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
