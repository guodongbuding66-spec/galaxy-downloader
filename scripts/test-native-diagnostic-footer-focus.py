"""Real Tk/XTest diagnostic footer focus across legitimate wide/compact sizes.

Use only isolated local log data and the actual diagnostic dialog. The real
clipboard resides in this isolated Xvfb. No network or user data is used.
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

from PIL import ImageGrab

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "local-engine"), str(ROOT / "scripts")]
from native_test_runtime import isolated_runtime

BUTTONS = ("清空日志", "打开日志目录", "刷新", "复制当前视图")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--screens", type=Path, required=True)
    parser.add_argument("--theme", choices=("dark", "light"), required=True)
    parser.add_argument("--tk-scale", type=float, default=3.333)
    args = parser.parse_args()
    evidence = args.screens.resolve()
    evidence.mkdir(parents=True, exist_ok=False)
    report = {"requestedScale": args.tk_scale, "theme": args.theme,
              "checks": {}, "resize": [], "errors": []}
    checks, errors = report["checks"], report["errors"]
    with tempfile.TemporaryDirectory(prefix="owned-diag-focus-", dir=evidence.parent) as temporary:
        home = Path(temporary)
        os.environ.update(isolated_runtime(home/"runtime"))
        os.environ["REDUCE_MOTION"] = "1"
        from desktop_appearance import save_mode, read_mode
        if args.theme == "light":
            save_mode("light")
        assert read_mode() == args.theme
        initialize = tk.Tk.__init__
        def scaled(widget, *positional, **kwargs):
            initialize(widget, *positional, **kwargs)
            widget.tk.call("tk", "scaling", args.tk_scale)
        tk.Tk.__init__ = scaled
        import entrypoint
        from workspace_policy import load_workspace_preferences, save_workspace_preferences
        from runtime_health import append_diagnostic_event, diagnostic_log_path
        engine = entrypoint.engine
        app = engine.EngineWindow(None)
        app.geometry("1366x900+10+10")
        api = runpy.run_path(str(ROOT/"scripts/test-native-media-cleanup-batch-ui.py"))
        Pointer, descendants, bounds, fully_visible = (api[k] for k in ("Pointer", "descendants", "bounds", "fully_visible"))
        pointer = Pointer()
        app.report_callback_exception = lambda *exc: errors.append(str(exc[1]))
        app.tk.createcommand("bgerror", lambda value: errors.append(str(value)))
        def settle(seconds=.12):
            until = time.monotonic() + seconds
            while time.monotonic() < until:
                app.update()
                time.sleep(.008)
        def reveal(widget):
            current = widget.master
            while current is not None and current is not widget.winfo_toplevel():
                if isinstance(current, tk.Canvas):
                    area = current.bbox("all")
                    if area and area[3] > area[1]:
                        location = current.canvasy(widget.winfo_rooty() - current.winfo_rooty())
                        current.yview_moveto((location-area[1]-(current.winfo_height()-widget.winfo_height())/2) /
                                             (area[3]-area[1]))
                        settle(.08)
                current = current.master
        def screenshot(dialog, name):
            settle(.05)
            ImageGrab.grab(xdisplay=os.environ["DISPLAY"], bbox=bounds(dialog)).save(evidence/(name+".png"))
        dialog = None
        try:
            settle(.2)
            assert save_workspace_preferences(engine, {**load_workspace_preferences(engine), "diagnosticLogEnabled": True})["diagnosticLogEnabled"]
            assert append_diagnostic_event(engine,"INFO","fixture-own-focus","Owned diagnostic footer action")
            assert append_diagnostic_event(engine,"INFO","fixture-other-row","Another owned entry")
            log = diagnostic_log_path(engine)
            assert log.resolve().is_relative_to(home.resolve())
            original = hashlib.sha256(log.read_bytes()).hexdigest()
            launch = app._diagnostic_log_button
            reveal(launch)
            launch.focus_force()
            settle(.06)
            assert fully_visible(launch, app), bounds(launch)
            pointer.click(launch)
            settle(.2)
            dialog = app._diagnostic_log_window
            assert dialog is not None and dialog.winfo_exists()
            controls = {label: next(w for w in descendants(dialog) if isinstance(w,tk.Button) and w.cget("text")==label)
                        for label in BUTTONS}
            target = controls["复制当前视图"]
            text = next(w for w in descendants(dialog) if isinstance(w,tk.Text))
            footer = target.master
            # Both widths must be allowed by the actual window. Higher DPI
            # legitimately crosses the measured one-row/two-row threshold.
            minimum = dialog.minsize()
            wide = max(1200, sum(w.winfo_reqwidth() for w in controls.values()) + 120)
            wide = min(wide, app.winfo_screenwidth()-70)
            narrow = minimum[0]
            height = max(780, minimum[1])
            dialog.geometry(f"{wide}x{height}+30+30")
            dialog.lift()
            dialog.focus_force()
            settle(.25)
            needed = sum(w.winfo_reqwidth() for w in controls.values())+21
            report["actualScale"] = float(app.tk.call("tk","scaling"))
            report["actualMinimum"] = minimum
            report["wideRequest"] = [wide,height]
            report["narrowRequest"] = [narrow,height]
            report["actualFooterWide"] = footer.winfo_width()
            report["neededOneRow"] = needed
            def placement():
                return {label: {key: str(widget.grid_info()[key]) for key in ("row","column","sticky","padx","pady")}
                        for label, widget in controls.items()}
            initial_placing = placement()
            report["initialWidePlacement"] = initial_placing
            initial_rows = len({int(w.grid_info()["row"]) for w in controls.values()})
            checks["wideActualOneRow"] = initial_rows == 1 and all(fully_visible(w,dialog) for w in controls.values())
            expected_clip = text.get("1.0","end-1c")
            assert "fixture-own-focus" in expected_clip and "fixture-other-row" in expected_clip
            # Start by actually clicking the non-destructive copy action,
            # then never force focus on it during the resize transitions.
            target.focus_force()
            settle(.07)
            pointer.click(target)
            settle(.12)
            checks["actualMouseCopyStart"] = dialog.clipboard_get() == expected_clip and dialog.focus_get() is target
            screenshot(dialog,"wide-copy-start")
            for index, (label, control) in enumerate(controls.items()):
                # Establish focus via genuine native Tab traversal. Only
                # measure these actions, never invoke clear/folder here.
                if dialog.focus_get() is not control:
                    for _ in range(30):
                        pointer.key("Tab")
                        settle(.035)
                        if dialog.focus_get() is control:
                            break
                assert dialog.focus_get() is control, (label, dialog.focus_get())
                events = []
                phase = ["compact"]
                bindings = []
                ancestors = [control, footer]
                def callback(event, widget, name):
                    if event.widget is widget:
                        events.append({"phase":phase[0],"event":name,
                                       "widget":"target" if widget is control else "footer",
                                       "mapped":bool(widget.winfo_ismapped()),
                                       "focus":str(dialog.focus_get()),
                                       "target":str(control),
                                       "dialogGeometry":dialog.geometry()})
                for widget in ancestors:
                    for name in ("Map","Unmap","FocusIn","FocusOut"):
                        sequence="<"+name+">"
                        fn=widget.bind(sequence,lambda ev,w=widget,n=name:callback(ev,w,n),add="+")
                        bindings.append((widget,sequence,fn))
                result={"label":label,"focusAtStart":dialog.focus_get() is control,"transitions":[]}
                try:
                    for phase_name,target_width in (("compact",narrow),("wide",wide)):
                        phase[0]=phase_name
                        dialog.geometry(f"{target_width}x{height}+30+30")
                        settle(.25)
                        position={"phase":phase_name,"actualWidth":dialog.winfo_width(),
                                  "footerWidth":footer.winfo_width(),
                                  "rows":len({int(w.grid_info()["row"]) for w in controls.values()}),
                                  "sameFocus":dialog.focus_get() is control,
                                  "allTargets":all(w.winfo_width()>=44 and w.winfo_height()>=44
                                                   and w.winfo_width()>=w.winfo_reqwidth()-2
                                                   and w.winfo_height()>=w.winfo_reqheight()-2
                                                   and fully_visible(w,dialog) for w in controls.values()),
                                  "sameWidget":next(w for w in descendants(dialog) if isinstance(w,tk.Button) and w.cget("text")==label) is control,
                                  "textHeight":text.winfo_height(), "placement":placement()}
                        if label=="复制当前视图":
                            dialog.clipboard_clear()
                            dialog.clipboard_append("owned synthetic clipboard sentinel")
                            dialog.update_idletasks()
                            # This actual keypress must still operate the
                            # focused button after the real resize.
                            if position["sameFocus"] and position["sameWidget"]:
                                pointer.key("space")
                                settle(.12)
                                position["realSpaceCopiesCurrentView"] = dialog.clipboard_get()==expected_clip
                            else:
                                # Never send a key to a different action
                                # (e.g. clearing logs) when the actual
                                # control lost focus; record a failure.
                                position["realSpaceCopiesCurrentView"] = False
                        screenshot(dialog,f"focus-{index+1}-{phase_name}")
                        result["transitions"].append(position)
                finally:
                    # This diagnostic ends with the dialog still alive; no
                    # callback reads a destroyed widget during teardown.
                    for widget,sequence,fn in bindings:
                        widget.unbind(sequence,fn)
                result["events"] = events
                report["resize"].append(result)
                # If old code actually loses focus, restore it only to
                # allow the next independent control trial. Never claim
                # the failed transition or keyboard activation passed.
                if not dialog.focus_get() is control:
                    control.focus_force()
                    settle(.05)
            transitioned=all(row["transitions"][0]["rows"]==2 and row["transitions"][1]["rows"]==1 for row in report["resize"])
            report["actualResponsiveTransition"]=transitioned
            checks["genuineTwoRowToOneRowTransitions"] = transitioned
            checks["sameFocusAndReachableOnEveryResize"] = all(t["sameFocus"] and t["sameWidget"] and t["allTargets"] and t["textHeight"]>=45 for r in report["resize"] for t in r["transitions"])
            checks["widePlacementRestoredExactly"] = all(r["transitions"][1]["placement"]==initial_placing for r in report["resize"])
            checks["neverUnmapsOrLosesFocusedControl"] = all(not any(e["event"] in {"Unmap","FocusOut"} and e["widget"]=="target" for e in r["events"]) for r in report["resize"])
            checks["actualCopySpaceAfterBothResizes"] = all(t["realSpaceCopiesCurrentView"] for r in report["resize"] if r["label"]=="复制当前视图" for t in r["transitions"])
            checks["originalLogUnchanged"] = original==hashlib.sha256(log.read_bytes()).hexdigest()
            checks["noProductCallbackErrors"] = not errors
            report["result"]="PASS" if all(checks.values()) else "FAIL"
        except BaseException as error:
            report["failure"]=repr(error)
            report["result"]="FAIL"
            if dialog is not None:
                screenshot(dialog,"failure")
            raise
        finally:
            report["sourceSHA256"]=hashlib.sha256((ROOT/"local-engine/desktop_runtime.py").read_bytes()).hexdigest()
            (evidence/"report.json").write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf-8")
            pointer.close()
            app.destroy()
    print(json.dumps(checks,ensure_ascii=False))
    assert report["result"]=="PASS",checks


if __name__=="__main__":
    main()
