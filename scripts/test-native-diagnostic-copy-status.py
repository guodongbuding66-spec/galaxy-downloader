"""Actual native Copy Diagnostics must not overwrite transfer progress/status.

Only invented details, a legal synthetic long name, a fresh isolated Tk
runtime/clipboard and production local callbacks. No downloads, real tasks,
source files, external URLs or real user data. XTest uses the real nav action.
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

from PIL import ImageGrab


def run(args):
    root = args.source.resolve() if args.source else Path(__file__).resolve().parents[1]
    fingerprint = subprocess.check_output(["git","rev-parse","HEAD","HEAD^{tree}"], cwd=root, text=True).splitlines()
    if args.expect_commit:
        assert fingerprint[0] == args.expect_commit
    sys.path[:0] = [str(root/"scripts"), str(root/"local-engine")]
    args.out.mkdir(parents=True, exist_ok=False)
    from native_test_runtime import isolated_runtime
    with tempfile.TemporaryDirectory(prefix="owned-diagnostic-copy-") as td:
        os.environ.update(isolated_runtime(Path(td)/"runtime"))
        from desktop_appearance import save_mode
        save_mode(args.theme)
        original = tk.Tk.__init__
        def scaled(widget, *a, **kw):
            original(widget, *a, **kw)
            widget.tk.call("tk", "scaling", args.scale)
        tk.Tk.__init__ = scaled

        import entrypoint
        Input = runpy.run_path(str(root/"scripts/test-native-media-library-stable-filters.py"))["Input"]
        helper = runpy.run_path(str(root/"scripts/test-native-transfer-presentation.py"))
        reveal, within = helper["reveal"], helper["within"]
        app = entrypoint.engine.EngineWindow(None)
        app.geometry(args.geometry + "+5+5")
        inp = Input()
        button = app._copy_diag_button
        original_caption = str(button.cget("text"))
        presenter = app._galaxy_transfer_presentation
        checks, observations, errors = {}, {}, []
        report = {}
        closed = False
        physical_screen = [app.winfo_screenwidth(),app.winfo_screenheight()]
        app.report_callback_exception = lambda *exc: errors.append(str(exc[1]))
        app.tk.createcommand("bgerror", lambda msg: errors.append(str(msg)))
        fields = ("state","status","detail","busy","progress","progressScope","progressDeterminate",
                  "speed","eta","downloaded","outputOutcome","verifiedOutputCount")

        def check(name, value):
            checks[name] = bool(value)

        def settle(seconds=.12):
            until=time.monotonic()+seconds
            while time.monotonic()<until:
                app.update()
                time.sleep(.004)

        def wait(pred, seconds=5):
            until=time.monotonic()+seconds
            while time.monotonic()<until:
                settle(.025)
                if pred():
                    return
            raise AssertionError("timed out waiting for visible native status")

        def rect(w):
            return [w.winfo_rootx(),w.winfo_rooty(),w.winfo_width(),w.winfo_height()]

        def hits(w):
            x,y,width,height=rect(w)
            return (w.winfo_viewable() and within(w)
                    and w.winfo_containing(x+width//2,y+height//2) is w)

        def snapshot():
            with app._state_lock:
                return {k:app._bridge_snapshot.get(k) for k in fields}

        def shot(name):
            app.update_idletasks()
            ImageGrab.grab().save(args.out/(name+".png"))

        def value_state():
            return {"snapshot":snapshot(),
                    "statusVar":app.status_var.get(),"detailVar":app.detail_var.get(),
                    "title":app._galaxy_status_display_var.get(),"detail":app._galaxy_detail_display_var.get(),
                    "actualDetailLabel":str(presenter.detail.cget("text")),
                    "progressLabel":app._percent_text_var.get(),
                    "progressBar":float(app._galaxy_progress_bar.cget("value")),
                    "progressMode":str(app._galaxy_progress_bar.cget("mode")),
                    "progressMapped":bool(presenter.progress.winfo_ismapped()),
                    "activeMetrics":{key:variable.get() for key,cell,variable,_ in presenter.cells
                                     if cell.winfo_ismapped() and variable.get()},
                    "buttonCaption":str(button.cget("text")),
                    "mainPane":rect(app._compact_workbench_main),
                    "buttonWidth":button.winfo_width(),"buttonHeight":button.winfo_height(),
                    "focus":str(app.tk.call("focus"))}

        def copied_label():
            caption=str(button.cget("text"))
            feedback="已复制" in caption or "复制成功" in caption
            # For a dedicated visible notice implementation, count its
            # actual mapped widget and text, not an internal flag.
            for widget in helper["descendants"](app):
                if not isinstance(widget,(tk.Label,tk.Button)) or not widget.winfo_viewable():
                    continue
                text=str(widget.cget("text"))
                if ("诊断信息已复制" in text or "诊断复制成功" in text) and within(widget):
                    feedback=True
            return feedback

        def set_visible(title, detail):
            app.set_status(title, detail)
            wait(lambda: (snapshot()["status"] == title and app.status_var.get()==title
                          and app.detail_var.get()==detail))
            # The display owns the production periodic bridge tick. No
            # manual repaint or direct write to the presentation variable.
            wait(lambda: app._galaxy_status_display_var.get() and
                 (app._galaxy_detail_display_var.get()==detail
                  or (title=="Ready" and app._galaxy_detail_display_var.get()=="等待下载任务")))

        def pending_feedback_timer():
            current=getattr(button,"_galaxy_diagnostics_copy_feedback",None)
            return current[3] if current else None

        def timer_exists(timer):
            if not timer:
                return False
            try:
                app.tk.call("after","info",timer)
                return True
            except tk.TclError:
                return False

        def copy_attempt(label, key=None):
            reveal(app, presenter.state_line)
            settle(.12)
            before=value_state()
            shot(label+"-before")
            # This is the private Xvfb clipboard; initialize an invented
            # marker to prove actual clipboard replacement on every action.
            marker="OWNED synthetic clipboard marker "+label
            app.clipboard_clear()
            app.clipboard_append(marker)
            app.update_idletasks()
            reveal(app,button)
            settle(.08)
            assert hits(button),(label,"navigation target not reachable",rect(button))
            if key:
                button.focus_force()
                settle(.06)
                assert app.focus_displayof() is button
                inp.key(key)
            else:
                x,y,w,h=rect(button)
                inp.click(x+w//2,y+h//2)
            # Native ActionButton feedback may complete on release. Wait for
            # the real copied clipboard receipt, then at least one bridge tick.
            wait(lambda:app.clipboard_get()!=marker)
            clipboard=app.clipboard_get()
            settle(.28)
            after=value_state()
            check(label+"_real_clipboard_copy",clipboard.startswith("Galaxy Local Engine diagnostics")
                  and "\nstatus="+before["statusVar"]+"\n" in clipboard
                  and "version=" in clipboard and "ffmpeg=" in clipboard and "queued=" in clipboard)
            check(label+"_authoritative_snapshot_unchanged",after["snapshot"]==before["snapshot"])
            check(label+"_raw_status_vars_unchanged",after["statusVar"]==before["statusVar"]
                  and after["detailVar"]==before["detailVar"])
            check(label+"_visible_status_and_detail_unchanged",after["title"]==before["title"]
                  and after["detail"]==before["detail"]
                  and after["actualDetailLabel"]==before["actualDetailLabel"])
            check(label+"_progress_metrics_unchanged",
                  all(after[k]==before[k] for k in ("progressLabel","progressBar","progressMode","progressMapped","activeMetrics")))
            check(label+"_copy_feedback_visible_and_target_preserved",copied_label() and hits(button)
                  and button.winfo_height()>=44)
            check(label+"_main_pane_geometry_stable",after["mainPane"]==before["mainPane"])
            if key:
                check(label+"_keyboard_focus_preserved",app.focus_displayof() is button)
            reveal(app,presenter.state_line)
            settle(.10)
            shot(label+"-after")
            observations[label]={"activation":key or "mouse","before":before,"after":after,
                                 "copiedClipboard":clipboard}

        def root_exists():
            try:
                return bool(app.winfo_exists())
            except tk.TclError:
                return False

        def sequence():
            nonlocal report, closed
            try:
                settle(.35)
                check("fresh_runtime_does_not_run_task",not app.running and not app._galaxy_worker_in_flight)
                set_visible("Ready","Waiting for a download job")
                copy_attempt("01-ready-mouse")

                # Error details remain visible even if diagnostic logging is
                # disabled; copying must never replace them.
                failed="OWNED E-TEST-IO：自造本地读取失败 · 日本語 エラー · 한국어 오류 · العربية · detalle de prueba."
                app.running=False
                set_visible("Download failed",failed)
                copy_attempt("02-failed-mouse")
                first_timer=pending_feedback_timer()
                copy_attempt("03-failed-repeat-space","space")
                second_timer=pending_feedback_timer()
                check("repeat_copy_replaces_previous_feedback_timer",
                      first_timer and second_timer and first_timer!=second_timer
                      and not timer_exists(first_timer) and timer_exists(second_timer)
                      and str(button.cget("text"))=="复制成功")
                check("repeated_copy_keeps_original_failure_text",snapshot()["detail"]==failed
                      and app._galaxy_detail_display_var.get()==failed)

                # Genuine progress callback uses a legal <=255-byte filename
                # composed solely of invented multilingual text. No file is
                # created and no actual transfer/worker is started.
                filename="Owned_制造测试"*8+"_日本語_한국어_العربية_"+("LongName"*8)+".mp4"
                assert 100 < len(filename.encode("utf-8")) <= 255
                app.running=True
                app.progress_hook({"status":"downloading","filename":str(Path(td)/filename),
                                   "downloaded_bytes":375000,"total_bytes":1000000,"speed":25000,"eta":25})
                wait(lambda: snapshot()["state"]=="downloading" and snapshot()["detail"]==filename
                     and app._galaxy_detail_display_var.get()==filename
                     and app._percent_text_var.get().endswith("%"))
                check("actual_progress_hook_preserves_invented_long_name_and_known_total",
                      snapshot()["detail"]==filename and snapshot()["progressScope"]=="file"
                      and snapshot()["progressDeterminate"] and abs(snapshot()["progress"]-37.5)<1e-6)
                # The installed X11 Button intentionally has no native
                # Return activation (the existing ActionButton gate enforces
                # this). Test its unchanged semantics rather than demanding
                # the unrelated shortcut; Space is the real keyboard action.
                reveal(app,button)
                settle(.08)
                button.focus_force()
                settle(.08)
                before_return=snapshot()
                app.clipboard_clear()
                app.clipboard_append("OWNED native Return nonaction")
                app.update_idletasks()
                inp.key("Return")
                settle(.28)
                check("x11_return_preserves_native_nonactivation",
                      not str(app.tk.call("bind","Button","<Return>")).strip()
                      and app.clipboard_get()=="OWNED native Return nonaction"
                      and snapshot()==before_return)
                copy_attempt("04-downloading-space","space")

                # Re-emit the true failure status after the progress state.
                # No transfer exists, so only the UI state model is restored.
                app.running=False
                set_visible("Download failed",failed)
                copy_attempt("05-return-to-failure-mouse")
                final_before=value_state()
                wait(lambda:str(button.cget("text"))==original_caption,5)
                settle(.20)
                final_after=value_state()
                check("feedback_restores_original_button_caption_and_command",
                      str(button.cget("text"))==original_caption and bool(button.cget("command")))
                check("feedback_expiry_does_not_change_current_state",
                      final_after["snapshot"]==final_before["snapshot"] and final_after["detail"]==final_before["detail"]
                      and pending_feedback_timer() is None)
                shot("06-feedback-cleared")
                # Close the real main window through its installed WM
                # close protocol while our receipt is pending. An arbitrary
                # isolated nav-child removal is not a production close path.
                copy_attempt("07-main-close-pending","space")
                last_timer=pending_feedback_timer()
                assert timer_exists(last_timer)
                check("no_actual_task_worker_or_download",not app.running and not app._galaxy_worker_in_flight)
                close_command=app.protocol("WM_DELETE_WINDOW")
                assert close_command
                app.tk.call(close_command)
                deadline=time.monotonic()+4
                while root_exists() and time.monotonic()<deadline:
                    app.update()
                    time.sleep(.01)
                closed=not root_exists()
                check("actual_main_close_protocol_destroys_window",closed)
                check("main_close_cancels_owned_feedback_timer",
                      not timer_exists(last_timer) and pending_feedback_timer() is None)
                check("main_close_does_not_change_transfer",snapshot()==final_before["snapshot"])
                check("zero_tk_callback_errors",not errors)
            except BaseException as exc:
                checks["test_exception"]=False
                observations["exception"]=repr(exc)
                if root_exists():
                    shot("test-exception")
            finally:
                report={"sourceCommit":fingerprint[0],"sourceTree":fingerprint[1],
                        "physicalScreen":physical_screen,
                        "geometry":args.geometry,"scale":args.scale,"theme":args.theme,
                        "checks":checks,"observations":observations,"errors":errors,
                        "passed":bool(checks) and all(checks.values()) and not errors}
                (args.out/"report.json").write_text(json.dumps(report,ensure_ascii=False,indent=2))
                print(json.dumps({"checks":checks,"errors":errors,"passed":report["passed"]},ensure_ascii=False),flush=True)
                if root_exists():
                    app.after(10,app.quit)

        try:
            app.after(150,sequence)
            app.mainloop()
        finally:
            app.running=False
            inp.close()
            if root_exists():
                app.destroy()
    return 0 if report.get("passed") else 1


if __name__ == "__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source",type=Path)
    parser.add_argument("--expect-commit")
    parser.add_argument("--theme",choices=("dark","light"),required=True)
    parser.add_argument("--geometry",required=True)
    parser.add_argument("--scale",type=float,required=True)
    parser.add_argument("--out",type=Path,required=True)
    raise SystemExit(run(parser.parse_args()))
