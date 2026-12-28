"""Native long status projection audit (self-authored callbacks, no task).

Compare short vs exceptionally long status text at the same real canvas
anchor, using production progress_hook/set_status and actual XTest scrolling.
No parsing/network/download/file writes except synthetic test artifacts.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import time
import tkinter as tk
from tkinter import font as tkfont

from PIL import ImageGrab


def run(args):
    root=args.source.resolve() if args.source else Path(__file__).resolve().parents[1]
    commit,tree=subprocess.check_output(["git","rev-parse","HEAD","HEAD^{tree}"],cwd=root,text=True).splitlines()
    if args.expect_commit:
        assert commit==args.expect_commit
    sys.path[:0]=[str(root/"scripts"),str(root/"local-engine")]
    args.out.mkdir(parents=True,exist_ok=False)
    from native_test_runtime import isolated_runtime
    with tempfile.TemporaryDirectory(prefix="owned-status-projection-") as td:
        os.environ.update(isolated_runtime(Path(td)/"runtime"))
        from desktop_appearance import save_mode
        save_mode(args.theme)
        original=tk.Tk.__init__
        def scaled(widget,*a,**kw):
            original(widget,*a,**kw)
            widget.tk.call("tk","scaling",args.scale)
        tk.Tk.__init__=scaled
        import entrypoint
        helper=runpy.run_path(str(root/"scripts/test-native-transfer-presentation.py"))
        Input=runpy.run_path(str(root/"scripts/test-native-media-library-stable-filters.py"))["Input"]
        app=entrypoint.engine.EngineWindow(None)
        app.geometry(args.geometry+"+5+5")
        inp=Input()
        presenter=app._galaxy_transfer_presentation
        canvas=next(w for w in helper["ancestors"](presenter.current) if isinstance(w,tk.Canvas))
        check_results,metrics,errors={},{},[]
        report={}
        app.report_callback_exception=lambda *exc:errors.append(str(exc[1]))
        app.tk.createcommand("bgerror",lambda msg:errors.append(str(msg)))

        def check(name,value):
            check_results[name]=bool(value)

        def settle(seconds=.10):
            end=time.monotonic()+seconds
            while time.monotonic()<end:
                app.update()
                time.sleep(.004)

        def wait(pred,seconds=5):
            end=time.monotonic()+seconds
            while time.monotonic()<end:
                settle(.02)
                if pred():
                    return
            raise AssertionError("actual bridge/current display did not settle")

        def snap():
            with app._state_lock:
                return dict(app._bridge_snapshot)

        def rect(w):
            return [w.winfo_rootx(),w.winfo_rooty(),w.winfo_width(),w.winfo_height()]

        def intersects(w):
            if not w.winfo_viewable():
                return 0.0
            x,y,width,height=rect(w)
            cx,cy,cw,ch=rect(canvas)
            overlap=max(0,min(x+width,cx+cw)-max(x,cx))*max(0,min(y+height,cy+ch)-max(y,cy))
            return round(overlap/max(1,width*height),4)

        def hit(w):
            if w is None or not w.winfo_viewable():
                return False
            x,y,width,height=rect(w)
            return intersects(w)>=.995 and w.winfo_containing(x+width//2,y+height//2) is w

        def shot(name):
            app.update_idletasks()
            ImageGrab.grab().save(args.out/(name+".png"))

        def current_top():
            # Always compare the same logical current-card anchor. Unlike
            # revealing each individual child this never hides the geometry
            # cost of a long state line.
            app.update_idletasks()
            bounds=canvas.bbox("all")
            top=canvas.canvasy(presenter.current.winfo_rooty()-canvas.winfo_rooty())
            assert bounds and bounds[3]>bounds[1]
            canvas.yview_moveto((top-bounds[1])/(bounds[3]-bounds[1]))
            settle(.13)

        def wheel_down():
            # Genuine X11 wheel over the main scroll surface. Choose an
            # embedded content location, never another navigation pane.
            x,y,w,h=rect(canvas)
            px,py=x+w//2,y+h//2
            assert inp.xtst.XTestFakeMotionEvent(inp.d,-1,px,py,0)
            assert inp.xtst.XTestFakeButtonEvent(inp.d,5,1,0)
            assert inp.xtst.XTestFakeButtonEvent(inp.d,5,0,0)
            inp.x11.XSync(inp.d,0)
            settle(.035)

        def discover_full_status():
            # Do not presume a new implementation exists in the baseline.
            w=getattr(presenter,"full_status_button",None)
            if w is None:
                w=next((node for node in helper["descendants"](presenter.state_line)
                        if isinstance(node,tk.Button) and "完整状态" in str(node.cget("text"))),None)
            return w

        def record_case(name,raw,kind):
            current_top()
            dialog_button=discover_full_status()
            widgets={"state":presenter.state,"detail":presenter.detail,
                     "progressLabel":presenter.progress_label,
                     "progressBar":app._galaxy_progress_bar,
                     "taskDetails":app._job_detail_button,
                     "cancel":app.cancel_button,"folder":app.folder_button,
                     "file":app._open_file_button}
            if dialog_button is not None:
                widgets["fullStatus"]=dialog_button
            for key,cell,_variable,_value in presenter.cells:
                widgets["metric_"+key]=cell
            def visible():
                return {k:{"rect":rect(w),"mapped":bool(w.winfo_ismapped()),"visibleRatio":intersects(w),
                           "hit":hit(w)} for k,w in widgets.items()}
            start_widgets=visible()
            line_height=int(tkfont.Font(master=app,font=presenter.detail.cget("font")).metrics("linespace"))
            raw_display=app._galaxy_detail_display_var.get()
            actual_shown=str(presenter.detail.cget("text"))
            normalized=" ".join(raw.split())
            first,sep,second=actual_shown.partition("\n")
            # Count the retained original characters, not the added visible
            # cue/newline: on a wide font, adding "任务详情" can make a
            # genuinely shorter *source projection* longer in codepoints.
            marker="… 任务详情 · "
            has_cue=bool(sep and second.startswith(marker))
            tail=second[len(marker):] if has_cue else ""
            retained=len(first)+len(tail) if has_cue else len(actual_shown)
            projection={"explicitCue":has_cue,"sourceChars":len(normalized),"retainedChars":retained,
                        "headAndTailExact":bool(has_cue and first and tail and normalized.startswith(first)
                                                and normalized.endswith(tail)),
                        "omitsMiddle":bool(has_cue and retained<len(normalized))}
            data={"state":snap().get("state"),"rawLength":len(raw),
                  "rawUTF8Bytes":len(raw.encode("utf-8")),"rawSHA256":hashlib.sha256(raw.encode()).hexdigest(),
                  "snapshotExact":snap().get("detail")==raw,
                  "rawDetailVarExact":app.detail_var.get()==raw,
                  "unclippedDisplayExact":raw_display==raw,
                  "actualShown":actual_shown,"sourceProjection":projection,
                  "viewport":rect(canvas),"stateLine":rect(presenter.state_line),"currentCard":rect(presenter.current),
                  "lineHeight":line_height,"progressLabel":app._percent_text_var.get(),
                  "progressBarValue":float(app._galaxy_progress_bar.cget("value")),
                  "metricValues":{k:v.get() for k,cell,v,_ in presenter.cells if cell.winfo_ismapped()},
                  "startYView":canvas.yview(),"widgetsAtAnchor":start_widgets}
            shot(name+"-anchor")
            first_progress=None
            first_details=None
            first_both=None
            if kind=="error":
                first_progress="not-applicable"
            for step in range(41):
                progress=(intersects(widgets["progressBar"])>=.995
                          and intersects(widgets["progressLabel"])>=.995)
                details=hit(widgets["taskDetails"])
                if progress and first_progress is None:
                    first_progress=step
                if details and first_details is None:
                    first_details=step
                if progress and details and first_both is None:
                    first_both=step
                if (kind=="error" and details) or (kind=="download" and first_progress is not None and first_details is not None):
                    break
                if step==40:
                    break
                previous=canvas.yview()
                wheel_down()
                if canvas.yview()==previous:
                    # Distinguish a missing wheel response from an empty
                    # scrolling extent without pretending reachability.
                    data["wheelStoppedAt"]=step
                    break
            data.update(firstProgressWheel=first_progress,firstDetailsWheel=first_details,
                        firstBothWheel=first_both,lastYView=canvas.yview())
            shot(name+"-after-wheel")
            metrics[name]=data
            check(name+"_raw_exact",data["snapshotExact"] and data["rawDetailVarExact"] and data["unclippedDisplayExact"])
            return data

        def assert_presentation(short,long,kind):
            # General small-screen rule: the long message must not consume
            # an additional page or hide a control that the short state
            # fits. Record the real geometry and wheel locations even on
            # physical displays where the short layout itself must scroll.
            name="long_"+kind
            threshold=2*max(short["lineHeight"],long["lineHeight"])+8
            check(name+"_at_most_two_visible_text_lines",long["widgetsAtAnchor"]["detail"]["rect"][3]<=threshold)
            projection=long["sourceProjection"]
            check(name+"_explicit_middle_projection",
                  projection["explicitCue"] and projection["headAndTailExact"] and projection["omitsMiddle"])
            # Prefer the existing task-details action; the explicit visible
            # cue must explain that it contains the complete source status.
            # At the physical 800px/200% short baseline Task Details
            # itself requires two wheel notches. Use its same real
            # reachability budget rather than asserting impossible anchor hit.
            reuse_details = ("任务详情" in long["actualShown"]
                             and long["firstDetailsWheel"] is not None
                             and short["firstDetailsWheel"] is not None
                             and long["firstDetailsWheel"]<=short["firstDetailsWheel"]+3)
            specific_action = bool(long["widgetsAtAnchor"].get("fullStatus",{}).get("hit"))
            check(name+"_disclosure_physically_visible",reuse_details or specific_action)
            check(name+"_no_extra_page_to_details",
                  long["firstDetailsWheel"] is not None and short["firstDetailsWheel"] is not None
                  and long["firstDetailsWheel"]<=short["firstDetailsWheel"]+3)
            if kind=="download":
                check(name+"_progress_exact_after_projection",
                      long["progressLabel"]==short["progressLabel"]
                      and long["progressBarValue"]==short["progressBarValue"] and long["metricValues"]==short["metricValues"])
                check(name+"_progress_not_displaced_extra_page",long["firstProgressWheel"] is not None
                      and short["firstProgressWheel"] is not None
                      and long["firstProgressWheel"]<=short["firstProgressWheel"]+3)
                if short["firstBothWheel"] is not None:
                    check(name+"_progress_and_details_can_be_co_visible",long["firstBothWheel"] is not None
                          and long["firstBothWheel"]<=short["firstBothWheel"]+3)
            else:
                check(name+"_failure_detail_not_full_screen",long["stateLine"][3]<long["viewport"][3])

        def actual_progress(filename):
            app.running=True
            app.progress_hook({"status":"downloading","filename":str(Path(td)/filename),
                               "downloaded_bytes":375000,"total_bytes":1000000,"speed":25000,"eta":25})
            wait(lambda:snap().get("state")=="downloading" and snap().get("detail")==filename
                 and app.detail_var.get()==filename and app._galaxy_detail_display_var.get()==filename
                 and app._percent_text_var.get().endswith("%"))

        def actual_failure(detail):
            app.running=False
            app.set_status("Download failed",detail)
            wait(lambda:snap().get("state")=="failed" and snap().get("detail")==detail
                 and app.detail_var.get()==detail and app._galaxy_detail_display_var.get()==detail
                 and not presenter.progress.winfo_ismapped())

        def dialog_rect(w):
            return rect(w)

        def dialog_visible(w, dialog):
            if not w.winfo_viewable():
                return False
            x,y,width,height=dialog_rect(w)
            parent=w.master
            while parent is not None:
                px,py,pw,ph=dialog_rect(parent)
                if not (px<=x and py<=y and x+width<=px+pw and y+height<=py+ph):
                    return False
                if parent is dialog:
                    return True
                parent=parent.master
            return False

        def dialog_hit(w, dialog):
            x,y,width,height=dialog_rect(w)
            return dialog_visible(w,dialog) and w.winfo_containing(x+width//2,y+height//2) is w

        def click_actual(w, dialog=None):
            helper["reveal"](app,w)
            settle(.08)
            assert dialog_hit(w,dialog) if dialog is not None else hit(w)
            x,y,width,height=rect(w)
            inp.click(x+width//2,y+height//2)
            settle(.14)

        def focus_owner():
            try:
                return app.focus_get()
            except (KeyError,tk.TclError):
                return None

        def label_text(w):
            if "textvariable" in w.keys() and w.cget("textvariable"):
                return str(w.getvar(w.cget("textvariable")))
            return str(w.cget("text")) if "text" in w.keys() else ""

        def find_button(dialog,caption):
            return next((w for w in helper["descendants"](dialog)
                         if isinstance(w,tk.Button) and label_text(w)==caption),None)

        def find_status_label(dialog):
            key=next(w for w in helper["descendants"](dialog)
                     if isinstance(w,tk.Label) and label_text(w)=="打开时的完整状态")
            return next(w for w in key.master.winfo_children() if isinstance(w,tk.Label) and w is not key)

        def detail_windows():
            return [w for w in app.winfo_children() if isinstance(w,tk.Toplevel)
                    and w.winfo_exists() and "任务详情" in w.title()]

        def open_details():
            click_actual(app._job_detail_button)
            wait(lambda:len(detail_windows())==1)
            dialog=detail_windows()[0]
            assert focus_owner() is not None and focus_owner().winfo_toplevel() is dialog
            return dialog

        def clipboard_exact(action,dialog,expected):
            app.clipboard_clear()
            app.clipboard_append("OWNED independent status-copy marker")
            app.update_idletasks()
            click_actual(action,dialog)
            wait(lambda:app.clipboard_get()!="OWNED independent status-copy marker")
            return app.clipboard_get()==expected

        def key_chord(key,modifier=None):
            if modifier:
                code=inp.x11.XKeysymToKeycode(inp.d,inp.x11.XStringToKeysym(modifier.encode("ascii")))
                assert code
                inp.xtst.XTestFakeKeyEvent(inp.d,code,1,0)
                inp.x11.XSync(inp.d,0)
            inp.key(key)
            if modifier:
                inp.xtst.XTestFakeKeyEvent(inp.d,code,0,0)
                inp.x11.XSync(inp.d,0)
            settle(.065)

        def tab_tour(dialog,body,required,reverse):
            body.focus_force()
            settle(.08)
            seen=[]
            valid=True
            for _ in range(24):
                focused=focus_owner()
                if focused is None or focused.winfo_toplevel() is not dialog:
                    valid=False
                    break
                if str(focused) in seen:
                    break
                seen.append(str(focused))
                if not dialog_visible(focused,dialog):
                    valid=False
                key_chord("Tab","Shift_L" if reverse else None)
            return valid and all(str(w) in seen for w in required),seen

        def read_status_with_real_pages(dialog,body,status_label):
            # The existing one Canvas permits Home and PgDn through real
            # focus. Overlapping physical intervals prove the WHOLE status
            # could be read without introducing an inner scroll region.
            body.focus_force()
            settle(.08)
            key_chord("Home")
            intervals=[]
            page_count=0
            for _ in range(100):
                _x,y,_w,h=rect(status_label)
                _cx,cy,_cw,ch=rect(body)
                first=max(0,cy-y)
                last=min(h,cy+ch-y)
                if first<last:
                    intervals.append((first,last))
                covered=0
                for a,b in sorted(intervals):
                    if a>covered+2:
                        break
                    covered=max(covered,b)
                if covered>=h-2:
                    return True,{"pages":page_count,"height":h,"coverage":covered}
                before=body.yview()
                key_chord("Next")
                page_count+=1
                if body.yview()==before:
                    break
            return False,{"pages":page_count,"height":status_label.winfo_height(),"intervals":intervals[:4]}

        def synthetic_job(suffix="initial"):
            from desktop_task_identity import begin_task_ui_run, mark_task_ui_metrics_ready
            job=entrypoint.engine.Job(source_url="https://example.invalid/owned-format-status/"+suffix+"?owned_fixture_query=synthetic-parameter-marker",
                                     video_quality="1080p",audio_quality="320k",include_audio=True,
                                     include_subtitle=True,subtitle_lang="zh,en",collection_mode="selected",
                                     collection_items=(1,3,5))
            fields={"segment_start":15.,"segment_end":90.,"subtitle_languages":("zh-Hans","en","de","fr","es","ar","ja"),
                    "audio_languages":("zh","en","de"),"split_chapters":True,
                    "sponsorblock_categories":("sponsor","intro","outro"),"use_aria2c":True,
                    "skip_previously_downloaded":True,"network_retry_profile":"resilient",
                    "rate_limit_mbps":5,"concurrent_fragments":2}
            for k,v in fields.items():
                object.__setattr__(job,k,v)
            app.job=job
            run=begin_task_ui_run(app,job)
            assert run is not None
            mark_task_ui_metrics_ready(app,run)
            return job

        def audit_full_dialog(raw,name,*,long_error=False):
            import desktop_extras as extras
            expected=extras._job_lines(app)
            ordinary_copy="\n".join(f"{key}: {value}" for key,value in expected)
            assert len(expected)==21
            assert "synthetic-parameter-marker" not in ordinary_copy
            app.clipboard_clear()
            app.clipboard_append("OWNED marker before opening details")
            app.update_idletasks()
            dialog=open_details()
            check(name+"_opening_never_automatically_copies_raw",app.clipboard_get()=="OWNED marker before opening details")
            body=next(w for w in helper["descendants"](dialog) if isinstance(w,tk.Canvas))
            full_label=find_status_label(dialog)
            copy_status=find_button(dialog,"复制完整状态")
            copy_params=find_button(dialog,"复制任务信息")
            close_button=find_button(dialog,"关闭")
            assert all(w is not None for w in (copy_status,copy_params,close_button))
            start_footer=(rect(copy_params),rect(close_button))
            status_before=snap()
            check(name+"_same_existing_single_details_dialog",
                  len(detail_windows())==1 and sum(isinstance(w,tk.Canvas) for w in helper["descendants"](dialog))==1)
            check(name+"_complete_original_label_preserved",label_text(full_label)==raw)
            check(name+"_three_real_visible_actions",dialog_hit(copy_status,dialog)
                  and dialog_hit(copy_params,dialog) and dialog_hit(close_button,dialog))
            caution=next(w for w in helper["descendants"](dialog) if isinstance(w,tk.Label)
                         and "完整状态可能含原始链接" in label_text(w))
            check(name+"_explicit_raw_copy_warning_visible_before_copy",dialog_visible(caution,dialog))
            shot(name+"-full-status-anchor")
            check(name+"_explicit_full_status_clipboard_exact",clipboard_exact(copy_status,dialog,raw))
            check(name+"_original_parameter_copy_unchanged",clipboard_exact(copy_params,dialog,ordinary_copy)
                  and extras._job_lines(app)==expected)
            check(name+"_copy_does_not_modify_current_snapshot",snap()==status_before)
            if long_error:
                complete,info=read_status_with_real_pages(dialog,body,full_label)
                check(name+"_real_page_reading_covers_entire_original",complete)
                metrics[name+"_read_coverage"]=info
                shot(name+"-full-status-end")
            check(name+"_ordinary_footer_fixed_and_reachable",
                  start_footer==(rect(copy_params),rect(close_button)) and dialog_hit(copy_params,dialog)
                  and dialog_hit(close_button,dialog))
            for reverse in (False,True):
                ok,seen=tab_tour(dialog,body,(copy_status,copy_params,close_button),reverse)
                check(name+("_reverse_tab_all_actions" if reverse else "_forward_tab_all_actions"),ok)
                metrics[name+("_reverse_focus" if reverse else "_forward_focus")]=seen
            if long_error:
                # A genuine background status transition must not replace
                # the displayed/copied snapshot already explicitly opened.
                actual_failure("OWNED E-NEW: 恢复短状态")
                check(name+"_background_transition_keeps_opened_original",label_text(full_label)==raw
                      and app._galaxy_detail_display_var.get()=="OWNED E-NEW: 恢复短状态")
                check(name+"_snapshot_copy_still_exact_after_new_status",clipboard_exact(copy_status,dialog,raw))
                # A modeless current-task dialog can remain open while the
                # user returns to the workbench. A real Space activation on
                # the actual focused opener must replace that old snapshot,
                # not stack another details window or return stale content.
                newer=("OWNED E-SECOND: "+("重新读取合成文本 "*120)
                       +" https://example.invalid/owned?synthetic_status_query=ONLY-OWNED-MARKER · NEW-END")
                actual_failure(newer)
                old_dialog=dialog
                helper["reveal"](app,app._job_detail_button)
                app.lift()
                app._job_detail_button.focus_force()
                settle(.08)
                assert focus_owner() is app._job_detail_button
                key_chord("space")
                wait(lambda:len(detail_windows())==1 and detail_windows()[0] is not old_dialog)
                dialog=detail_windows()[0]
                body=next(w for w in helper["descendants"](dialog) if isinstance(w,tk.Canvas))
                replacement_label=find_status_label(dialog)
                replacement_copy=find_button(dialog,"复制完整状态")
                close_button=find_button(dialog,"关闭")
                check(name+"_explicit_reopen_replaces_old_without_stacking",
                      not old_dialog.winfo_exists() and len(detail_windows())==1
                      and label_text(replacement_label)==newer and focus_owner() is body)
                check(name+"_new_snapshot_copy_exact",clipboard_exact(replacement_copy,dialog,newer))
                actual_failure("OWNED E-NEW: 恢复短状态")
            # Ensure the real caller is back in view without altering the
            # dialog's own keyboard focus. Escape must return to actual
            # opener when it is still physically accessible.
            helper["reveal"](app,app._job_detail_button)
            settle(.08)
            body.focus_force()
            settle(.04)
            assert focus_owner() is body
            if long_error:
                key_chord("Escape")
            else:
                click_actual(close_button,dialog)
            check(name+"_real_close_returns_actual_main_caller",
                  not dialog.winfo_exists() and focus_owner() is app._job_detail_button)

        def audit_glyph_boundaries():
            # Real native fallback can be platform-dependent: a healthy
            # short emoji must remain exact, an unstable glyph must not
            # consume rows or silently remove the original from Details.
            # Preserve a normal Unicode control exactly in both cases.
            standard="OWNED ✓ · cafe\u0301 · 日本語"
            actual_failure(standard)
            current_top()
            check("ordinary_short_unicode_retains_exact_visual_value",
                  presenter.detail_display.get()==standard and not presenter.detail_truncated)
            emoji="👩\u200d💻"
            cases=(("middle","OWNED "+emoji+" cue.mp4","OWNED","cue.mp4"),
                   ("leading",emoji+" tail.mp4","","tail.mp4"),
                   ("trailing","OWNED head "+emoji,"OWNED head",""),
                   ("only",emoji,"",""))
            for key,raw,head,tail in cases:
                actual_failure(raw)
                current_top()
                shown=presenter.detail_display.get()
                font=tkfont.Font(master=app,font=presenter.detail.cget("font"))
                native_limit=2*font.metrics("linespace")+8
                padding=2*sum(presenter.detail.winfo_pixels(presenter.detail.cget(name))
                              for name in ("padx","borderwidth","highlightthickness"))
                prefix="emoji_"+key
                check(prefix+"_native_height_and_width_fit",
                      presenter.detail.winfo_height()<=native_limit
                      and presenter.detail.winfo_reqheight()<=native_limit
                      and presenter.detail.winfo_reqwidth()<=presenter.detail.winfo_width()+2)
                # A real nonempty label requesting only its own padding
                # is a blank-text false green, even at the correct height.
                # With visible safe affixes the natural request must also
                # contain each ordinary prefix/suffix.
                ordinary_width=max(font.measure(head),font.measure(tail),1)
                check(prefix+"_nonblank_native_glyph_width",
                      presenter.detail.winfo_reqwidth()>=padding+ordinary_width)
                check(prefix+"_raw_snapshot_unchanged",snap().get("detail")==raw
                      and app.detail_var.get()==raw and app._galaxy_detail_display_var.get()==raw)
                check(prefix+"_healthy_exact_or_explicit_middle_omission",
                      (not presenter.detail_truncated and shown==raw)
                      or (presenter.detail_truncated and "任务详情" in shown
                          and emoji not in shown and shown.startswith(head) and shown.rstrip().endswith(tail)))
                probe=getattr(presenter,"_detail_probe",None)
                if probe is not None:
                    check(prefix+"_reusable_probe_not_mapped_or_retaining_raw",
                          not probe.winfo_ismapped() and str(probe.cget("text"))=="")
                metrics[prefix]={"actualShown":shown,"rawLength":len(raw),
                                 "truncated":presenter.detail_truncated,
                                 "actual":rect(presenter.detail),
                                 "requested":[presenter.detail.winfo_reqwidth(),presenter.detail.winfo_reqheight()],
                                 "lineHeight":font.metrics("linespace")}
                shot("08-"+prefix)
                if presenter.detail_truncated:
                    check(prefix+"_exact_original_available_in_existing_details",
                          presenter.full_status_for_details(app.job)==raw)
                    if key=="middle":
                        dialog=open_details()
                        copy_status=find_button(dialog,"复制完整状态")
                        check(prefix+"_existing_dialog_actual_copy_unchanged",
                              label_text(find_status_label(dialog))==raw and
                              clipboard_exact(copy_status,dialog,raw))
                        body=next(w for w in helper["descendants"](dialog) if isinstance(w,tk.Canvas))
                        helper["reveal"](app,app._job_detail_button)
                        body.focus_force()
                        settle(.05)
                        key_chord("Escape")
                        check(prefix+"_details_returns_caller",not dialog.winfo_exists()
                              and focus_owner() is app._job_detail_button)
            # Re-emitting the same status across ordinary UI ticks must not
            # cause repeated text writes or growing probe widgets.
            probe=getattr(presenter,"_detail_probe",None)
            writes=[]
            watch=presenter.detail_display.trace_add("write",lambda *_:writes.append(1))
            settle(.65)
            presenter.detail_display.trace_remove("write",watch)
            check("emoji_projection_cached_across_normal_ticks",not writes
                  and getattr(presenter,"_detail_probe",None) is probe)
            # Deterministic transient-width injection, not a claim of a
            # physically 2px desktop. A layout where even the ellipsis
            # cannot fit must not leave the preceding oversized label.
            short="OWNED restored short"
            actual_failure(short)
            current_top()
            original_width=presenter.current.winfo_width
            try:
                presenter.current.winfo_width=lambda:2
                presenter._fit()
                check("injected_impossible_width_clears_only_visual",
                      presenter.detail_display.get()=="" and presenter.detail_truncated
                      and snap().get("detail")==short and app.detail_var.get()==short
                      and presenter.full_status_for_details(app.job)==short)
            finally:
                presenter.current.winfo_width=original_width
                presenter._fit()
            settle(.08)
            check("injected_width_recovery_restores_exact_short_visual",
                  presenter.detail_display.get()==short and not presenter.detail_truncated
                  and snap().get("detail")==short and presenter.detail.winfo_height()<=
                      2*presenter._detail_font.metrics("linespace")+8)

        def audit_stale_boundaries():
            from desktop_task_identity import begin_task_ui_run, mark_task_ui_metrics_ready
            import desktop_extras as extras
            old_text="OWNED E-STALE: "+("合成旧状态 "*150)+" · OLD-END"
            for transition in ("new-job","same-job-new-run","same-run-new-status"):
                actual_failure(old_text)
                assert presenter.full_status_for_details(app.job)==old_text
                helper["reveal"](app,app._job_detail_button)
                settle(.08)
                before_visible=app._galaxy_detail_display_var.get()
                if transition=="new-job":
                    synthetic_job("new-owner")
                    app.set_status("Download failed","OWNED unpainted new job")
                elif transition=="same-job-new-run":
                    run=begin_task_ui_run(app,app.job)
                    assert run is not None
                    mark_task_ui_metrics_ready(app,run)
                    app.set_status("Download failed",old_text)
                else:
                    app.set_status("Download failed","OWNED unpainted new status")
                # Deterministically exercise the exact sub-180ms boundary:
                # genuine production status writes update the bridge now, but
                # the next UI tick has intentionally not been pumped yet.
                check("stale_"+transition+"_actual_old_display_still_present",
                      before_visible==old_text and app._galaxy_detail_display_var.get()==old_text)
                check("stale_"+transition+"_snapshot_identity_refuses_old_text",
                      presenter.full_status_for_details(app.job) is None)
                # Invoke the installed existing native action before the next
                # presentation tick; all ordinary activations elsewhere are
                # genuine XTest mouse/Space. This avoids timing a race.
                app._job_detail_button.invoke()
                settle(.16)
                dialog=detail_windows()[0]
                check("stale_"+transition+"_details_never_combines_old_status_new_parameters",
                      len(detail_windows())==1 and find_button(dialog,"复制完整状态") is None
                      and any(isinstance(w,tk.Label) and "当前状态正在更新" in label_text(w)
                              for w in helper["descendants"](dialog)))
                expected="\n".join(f"{k}: {v}" for k,v in extras._job_lines(app))
                check("stale_"+transition+"_ordinary_copy_remains_correct",
                      clipboard_exact(find_button(dialog,"复制任务信息"),dialog,expected))
                helper["reveal"](app,app._job_detail_button)
                body=next(w for w in helper["descendants"](dialog) if isinstance(w,tk.Canvas))
                body.focus_force()
                settle(.04)
                key_chord("Escape")
                check("stale_"+transition+"_close_returns_caller",not dialog.winfo_exists()
                      and focus_owner() is app._job_detail_button)
                shot("07-stale-"+transition+"-returned")

            # A global terminal error can remain when there is no Job. A
            # matching no-job snapshot is still valid and can be read.
            app.job=None
            no_job="OWNED no-job error "+("合成无任务状态 "*70)+" NO-JOB-END"
            actual_failure(no_job)
            dialog=open_details()
            check("no_job_long_error_details_still_preserves_exact_status",label_text(find_status_label(dialog))==no_job)
            check("no_job_full_copy_explicit_exact",clipboard_exact(find_button(dialog,"复制完整状态"),dialog,no_job))
            check("no_job_original_parameters_copy_unchanged",
                  clipboard_exact(find_button(dialog,"复制任务信息"),dialog,"状态: 当前没有任务"))
            body=next(w for w in helper["descendants"](dialog) if isinstance(w,tk.Canvas))
            body.focus_force()
            settle(.04)
            key_chord("Escape")
            check("no_job_details_closes",not dialog.winfo_exists())

        def sequence():
            nonlocal report
            try:
                settle(.35)
                synthetic_job()
                short_name="Owned-demo.mp4"
                actual_progress(short_name)
                short=record_case("01-short-filename",short_name,"download")
                check("short_filename_visible_unchanged",short["actualShown"]==short_name)
                long_name="Owned_制造测试"*8+"_日本語_한국어_العربية_"+("LongName"*8)+".mp4"
                assert len(long_name.encode("utf-8"))==248
                actual_progress(long_name)
                long=record_case("02-long-multilingual-filename",long_name,"download")
                # Extension remains meaningful in either projection or
                # baseline raw string; final disclosure must keep all bytes.
                check("long_filename_extension_distinguishable",".mp4" in long["actualShown"])
                assert_presentation(short,long,"download")
                writes=[]
                watch=presenter.detail_display.trace_add("write",lambda *_:writes.append(1))
                before_rect=rect(presenter.detail)
                settle(.65)  # multiple ordinary production 180ms UI ticks
                presenter.detail_display.trace_remove("write",watch)
                check("unchanged_repeated_tick_does_not_rewrite_or_reflow_projection",
                      not writes and rect(presenter.detail)==before_rect)
                audit_full_dialog(long_name,"05-long-name-details")
                short_error="OWNED E-IO: 自造本地读取失败"
                actual_failure(short_error)
                short=record_case("03-short-error",short_error,"error")
                check("short_error_visible_unchanged",short["actualShown"]==short_error)
                long_error=("OWNED E-LONG: 自造错误 · 日本語 · العربية · cafe\u0301 · 👩\u200d💻\n"
                            +("中日英 multilingual\u0301 한국어 العربية 0123456789\n"*110)
                            +"请查看模拟的尾部处理建议，不涉及真实用户文件。 · END-OWNED")
                assert len(long_error)>4096
                actual_failure(long_error)
                long=record_case("04-extreme-multiline-error",long_error,"error")
                assert_presentation(short,long,"error")
                check("long_error_first_and_last_meaningful_cues_preserved",
                      "OWNED E-LONG" in long["actualShown"] and "END-OWNED" in long["actualShown"])
                audit_full_dialog(long_error,"06-long-error-details",long_error=True)
                # Explicit fresh open after the previous snapshot was closed
                # must show only the new ordinary 21-field task information.
                ordinary=open_details()
                check("new_short_status_has_no_redundant_disclosure",find_button(ordinary,"复制完整状态") is None
                      and len(detail_windows())==1)
                ordinary_body=next(w for w in helper["descendants"](ordinary) if isinstance(w,tk.Canvas))
                ordinary_body.focus_force()
                settle(.05)
                key_chord("Escape")
                check("ordinary_details_still_returns_actual_opener",not ordinary.winfo_exists()
                      and focus_owner() is app._job_detail_button)
                audit_glyph_boundaries()
                audit_stale_boundaries()
                check("no_actual_task_worker_or_download",not app.running and not app._galaxy_worker_in_flight)
                check("zero_tk_callback_errors",not errors)
            except BaseException as exc:
                check_results["test_exception"]=False
                metrics["exception"]=repr(exc)
                shot("test-exception")
            finally:
                report={"sourceCommit":commit,"sourceTree":tree,"physicalScreen":[app.winfo_screenwidth(),app.winfo_screenheight()],
                        "geometry":args.geometry,"scale":args.scale,"theme":args.theme,
                        "checks":check_results,"measurements":metrics,"errors":errors,
                        "passed":bool(check_results) and all(check_results.values()) and not errors}
                (args.out/"report.json").write_text(json.dumps(report,ensure_ascii=False,indent=2))
                print(json.dumps({"checks":check_results,"errors":errors,"passed":report["passed"]},ensure_ascii=False),flush=True)
                app.after(10,app.quit)

        try:
            app.after(150,sequence)
            app.mainloop()
        finally:
            app.running=False
            inp.close()
            app.destroy()
    return 0 if report.get("passed") else 1


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--source",type=Path)
    p.add_argument("--expect-commit")
    p.add_argument("--out",type=Path,required=True)
    p.add_argument("--theme",choices=("light","dark"),required=True)
    p.add_argument("--geometry",required=True)
    p.add_argument("--scale",type=float,required=True)
    raise SystemExit(run(p.parse_args()))
