"""Real native task-center/legacy-queue timer ownership and close/reopen QA."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import runpy
import sys
import tempfile
import time
import traceback
import tkinter as tk
from tkinter import ttk

from PIL import ImageGrab
from native_test_runtime import isolated_runtime

SOURCE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SOURCE / "local-engine"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--screens", type=Path, required=True)
    args = parser.parse_args()
    output = args.screens.resolve()
    output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="galaxy-task-dialog-") as tmp:
        os.environ.update(isolated_runtime(Path(tmp) / "runtime"))
        import entrypoint
        import desktop_manager
        from desktop_hooks import show_desktop_presenter
        pointer_type = runpy.run_path(str(SOURCE / "scripts/test-native-media-cleanup-batch-ui.py"))["Pointer"]
        app = entrypoint.engine.EngineWindow(None)
        app.geometry("1366x900+10+10")
        app.update()
        pointer = pointer_type()
        errors, results = [], []
        app.report_callback_exception = lambda *exc: errors.append("".join(traceback.format_exception(*exc)))
        app.tk.createcommand("bgerror", lambda message: errors.append(str(message)))

        def settle(seconds=.12):
            end = time.monotonic() + seconds
            while time.monotonic() < end:
                app.update()
                time.sleep(.01)

        def timers():
            active = {}
            for callback in app.tk.splitlist(app.tk.call("after", "info")):
                detail = app.tk.splitlist(app.tk.call("after", "info", callback))
                if detail and str(detail[0]).endswith("tick"):
                    active[str(callback)] = str(detail[0])
            return active

        def owned_timers(dialog):
            commands = set(dialog._tclCommands or ())
            return {key: value for key, value in timers().items() if value in commands}

        def descendants(widget):
            for child in widget.winfo_children():
                yield child
                yield from descendants(child)

        def capture(name):
            settle()
            ImageGrab.grab(xdisplay=os.environ["DISPLAY"]).save(output / (name + ".png"))

        def opened(show, attribute):
            old = set(timers())
            show()
            settle(.1)
            dialog = getattr(app, attribute)
            assert dialog is not None and dialog.winfo_exists() and dialog.winfo_ismapped()
            owned = owned_timers(dialog)
            assert len(owned) == 1 and set(owned).isdisjoint(old), (attribute, "one owned timer", owned)
            handle, callback = next(iter(owned.items()))
            focus = next((w for w in descendants(dialog) if isinstance(w, (tk.Entry, ttk.Combobox, ttk.Treeview))), dialog)
            focus.focus_force()
            settle(.08)
            assert dialog.focus_get() is focus
            return dialog, handle, callback, focus

        try:
            for label, show, attribute in (
                ("task-center", lambda: show_desktop_presenter(app, "history"), "_task_center_window"),
                # Actual legacy presenter is kept as a fallback, though the
                # installed history and queue presentations both use center.
                ("legacy-queue", lambda: desktop_manager._show_queue_manager(app, entrypoint.engine), "_queue_manager_window"),
            ):
                for mode in ("escape", "wm", "destroy"):
                    dialog, handle, callback, focus = opened(show, attribute)
                    # Verify normal periodic refresh remains alive for 2+
                    # intervals, without losing keyboard focus.
                    if mode == "wm":
                        settle(1.65)
                        assert dialog.focus_get() is focus
                        # Tcl after handles are unique timer identities. The
                        # transient Python/Tcl command name may be reused after
                        # its previous callback fires; names are not identities.
                        assert handle not in timers(), "old one-shot should have fired"
                        owned = owned_timers(dialog)
                        assert len(owned) == 1 and handle not in owned, "periodic refresh missing"
                    capture(label + "-" + mode + "-open")
                    closing_handles = set(owned_timers(dialog))
                    assert len(closing_handles) == 1
                    if mode == "escape":
                        pointer.key("Escape")
                    elif mode == "wm":
                        dialog.tk.call(dialog.protocol("WM_DELETE_WINDOW"))
                    else:
                        dialog.destroy()
                    settle(.1)
                    assert not dialog.winfo_exists()
                    pending_after_close = closing_handles & set(timers())
                    # Reopen immediately before the previous timer would have
                    # fired. The new dialog and its own refresh must survive.
                    fresh, fresh_handle, _, fresh_focus = opened(show, attribute)
                    settle(1.65)
                    assert fresh.winfo_exists() and app.winfo_exists() and fresh.focus_get() is fresh_focus
                    assert getattr(app, attribute, None) is fresh
                    assert len(owned_timers(fresh)) == 1 and fresh_handle not in owned_timers(fresh)
                    # Preserve real old-red evidence: check the closed handle
                    # immediately, then allow two periods to catch any bgerror.
                    observation = {"presenter": label, "close": mode, "closedTimerHandles": sorted(closing_handles),
                                   "pendingImmediatelyAfterClose": sorted(pending_after_close), "freshInitialHandle": fresh_handle,
                                   "freshCurrentHandles": sorted(owned_timers(fresh)), "errorsAfterReopen": list(errors)}
                    results.append(observation)
                    assert not pending_after_close and not errors, observation
                    capture(label + "-" + mode + "-reopened")
                    final_handles = set(owned_timers(fresh))
                    fresh.tk.call(fresh.protocol("WM_DELETE_WINDOW"))
                    settle(.1)
                    pending_final_close = final_handles & set(timers())
                    settle(1.65)
                    assert not fresh.winfo_exists() and getattr(app, attribute, None) is None
                    observation.update({"finalClosedHandles": sorted(final_handles), "pendingAfterFinalClose": sorted(pending_final_close),
                                        "reopened": True, "waitAfterCloseSeconds": 1.65, "focusPreservedAcrossRefresh": True,
                                        "errors": list(errors)})
                    assert not pending_final_close and not errors, observation
        finally:
            (output / "report.json").write_text(json.dumps({"cases": results, "errors": errors}, ensure_ascii=False, indent=2), encoding="utf-8")
            pointer.close()
            app.destroy()


if __name__ == "__main__":
    main()
