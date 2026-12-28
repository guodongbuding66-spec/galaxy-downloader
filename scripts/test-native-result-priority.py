"""Actual Tk result placement, explicit navigation and non-stealing focus.

Only the presentation callback receives self-authored synthetic metadata.
No parser, network call, media file, or download/submission is performed.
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
import tkinter as tk
from unittest.mock import patch
from PIL import ImageGrab
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/"scripts"),str(ROOT/"local-engine")]
from native_test_runtime import isolated_runtime
from native_workbench_test_views import select_view


def run(args):
    args.out.mkdir(parents=True,exist_ok=False)
    temp=tempfile.TemporaryDirectory()
    os.environ.update(isolated_runtime(Path(temp.name)/"runtime"))
    from desktop_appearance import save_mode
    save_mode(args.theme)
    old_init=tk.Tk.__init__
    def scaled(widget,*a,**kw):
        old_init(widget,*a,**kw)
        widget.tk.call("tk","scaling",args.scale)
    tk.Tk.__init__=scaled
    import entrypoint
    import desktop_quick_download as quick
    app=entrypoint.engine.EngineWindow(None)
    app.geometry(args.geometry+"+0+0")
    pointer=runpy.run_path(str(ROOT/"scripts/test-native-media-cleanup-batch-ui.py"))["Pointer"]()
    checks={}
    metrics={}
    LAYOUT_FOR_TEST=12  # Scroll just past the secondary-section insertion point.
    queue=[]
    error=[]
    app.report_callback_exception=lambda *exc:error.append(str(exc[1]))
    def settle(n=.09):
        end=time.monotonic()+n
        while time.monotonic()<end:
            app.update()
            time.sleep(.007)
    def shot(name):
        settle()
        ImageGrab.grab(xdisplay=os.environ["DISPLAY"]).save(args.out/(name+".png"))
    def bounds(w):
        return [w.winfo_rootx(),w.winfo_rooty(),w.winfo_rootx()+w.winfo_width(),w.winfo_rooty()+w.winfo_height()]
    def visible(w):
        if w is None or not w.winfo_viewable():
            return False
        x,y,r,b=bounds(w)
        p=w.master
        while p is not None:
            a,c,d,e=bounds(p)
            if x<a or y<c or r>d or b>e:return False
            if p is app:break
            p=p.master
        return True
    def hit(w):
        return visible(w) and app.winfo_containing(w.winfo_rootx()+w.winfo_width()//2,w.winfo_rooty()+w.winfo_height()//2) is w
    def click(w):
        assert hit(w),(str(w),bounds(w))
        pointer.click(w);settle()
    def key(k):
        pointer.key(k);settle(.06)
    def canvas_ancestor(w):
        parent=w.master
        while parent is not None:
            if isinstance(parent,tk.Canvas):return parent
            parent=parent.master
        raise AssertionError("no canvas")
    settle(.20)
    entry=app._quick_url_entry
    canvas=canvas_ancestor(entry)
    parse=app._quick_parse_button
    cancel=app._quick_parse_cancel_button
    preview_panel=app._quick_preview_panel
    jump=getattr(app,"_quick_result_jump",None)
    original=app._original_images_button
    desc=app._quick_description_label
    profile=app._quick_profile_combo
    video=app._quick_video_combo
    audio=app._quick_audio_combo
    download=app._quick_download_button
    def top():
        canvas.yview_moveto(0);settle()
    def jump_available():
        return jump is not None and jump.winfo_manager()=="grid" and str(jump.cget("state"))!="disabled"
    def show_pending(win,_engine,callback,**_kw):
        # This is presentation lifecycle only: no validation, extraction,
        # networking or submission is invoked by the fixture.
        quick._clear_quick_preview(win)
        token=threading.Event()
        win._quick_parse_token=token
        win._quick_parsing=True
        quick._sync_quick_parse_controls(win)
        win._quick_state_var.set("正在解析自有界面测试…")
        queue.append((token,callback))
    def finish(preview,error_text=""):
        token,cb=queue.pop(0)
        if token.is_set():
            return False
        app._quick_parse_token=None
        app._quick_parsing=False
        quick._sync_quick_parse_controls(app)
        cb(preview,error_text)
        settle()
        return True
    def fake_preview(*,audio_only=False,empty=False,long_title=False):
        title="自有静帧和静音界面样例"
        if long_title:title+=" · "+"这是自有超长标题排版测试 "*22
        return quick.QuickPreview(source_url="https://example.invalid/owned-fixture",
                        title=title,platform="本地测试",duration_seconds=0,
            video_options=() if audio_only or empty else ({"id":"v","formatId":"v","label":"1080p · MP4 · 静帧样例","streamType":"video-only","height":1080,"filesize":12000},),
            audio_options=() if empty else ({"id":"a","formatId":"a","label":"M4A · AAC · 静音样例","audioBitrate":96,"filesize":3200},),
            default_video_id=None if audio_only or empty else "v",default_audio_id=None if empty else "a",
            collection_count=1,caption="自有界面样例")
    def start():
        top()
        click(parse)
        assert queue
    def focus_profile():
        # Real Tab traversal to the existing profile control while pending.
        entry.focus_force();settle()
        for _ in range(30):
            if app.focus_get() is profile:return
            key("Tab")
        raise AssertionError("profile not keyboard-reachable")
    try:
        top()
        checks["empty_has_no_result_navigation"]=not jump_available() and not preview_panel.winfo_ismapped()
        click(entry);entry.insert(0,"https://example.invalid/owned-fixture");settle()
        with patch.object(quick,"_start_quick_parse",side_effect=show_pending):
            start()
            checks["pending_cancel_without_result_jump"]=visible(cancel) and not jump_available()
            pos=canvas.canvasy(0)
            focus=app.focus_get()
            shot("01-pending")
            assert finish(fake_preview())
            checks["background_result_does_not_steal_focus_or_scroll"]=app.focus_get() is focus and canvas.canvasy(0)==pos
            checks["candidate_before_secondary_tools"]=preview_panel.winfo_rooty()<desc.winfo_rooty()<original.winfo_rooty()
            checks["cancel_slot_only_contains_result_jump"]=jump_available() and not cancel.winfo_ismapped() and hit(jump) and min(jump.winfo_width(),jump.winfo_height())>=44
            metrics["initial"]={"canvas":bounds(canvas),"video":bounds(video),"download":bounds(download),"original":bounds(original),"preview":bounds(preview_panel)}
            shot("02-result-at-top")
            if jump_available():
                click(jump)
                checks["explicit_jump_focuses_first_real_format"]=app.focus_get() is video and hit(video)
                checks["explicit_jump_exposes_real_download_cta"]=hit(download)
            else:
                checks["explicit_jump_focuses_first_real_format"]=False
                checks["explicit_jump_exposes_real_download_cta"]=False
            metrics["jumped"]={"canvas":bounds(canvas),"video":bounds(video),"download":bounds(download)}
            shot("03-explicit-jump")
            top()
            if jump_available():
                jump.focus_force();settle()
                # Tk native Space invocation may schedule the standard
                # pressed-feedback interval; measure the actual response.
                started=time.monotonic()
                pointer.key("space")
                while time.monotonic()-started<.35:
                    app.update()
                    if app.focus_get() is video and hit(video):break
                    time.sleep(.005)
                metrics["keyboard_jump_latency_ms"]=round((time.monotonic()-started)*1000,2)
                metrics["keyboard_jump_focus"]=str(app.focus_get())
                checks["keyboard_jump_focuses_actual_format"]=app.focus_get() is video and hit(video)
                shot("03b-keyboard-jump")
            else:
                checks["keyboard_jump_focuses_actual_format"]=False
            # Native traversal after format navigation follows the visible
            # result before secondary profile/original tools.
            if jump_available():
                seen=[]
                for _ in range(25):
                    w=app.focus_get()
                    if w in seen or w is None:break
                    seen.append(w)
                    if w is profile:break
                    key("Tab")
                checks["tab_order_result_before_secondary_profile"]=video in seen and audio in seen and download in seen and profile in seen and seen.index(download)<seen.index(profile)
            else:
                checks["tab_order_result_before_secondary_profile"]=False
            # Same URL parsed again with keyboard focus on the previous
            # result entrance: hiding it must leave no focus on a stale target.
            top()
            if jump_available():jump.focus_force();settle()
            start()
            checks["same_url_reparse_clears_old_jump"]=not jump_available() and not preview_panel.winfo_ismapped() and visible(cancel)
            checks["hidden_jump_does_not_keep_focus"]=app.focus_get() is not jump or jump is None
            click(cancel)
            checks["real_cancel_removes_result_and_cancel"]=not jump_available() and not preview_panel.winfo_ismapped() and not cancel.winfo_ismapped()
            assert not finish(fake_preview())
            checks["cancelled_fixture_not_presented"]=not jump_available() and not preview_panel.winfo_ismapped()
            start()
            assert finish(None,"解析失败：自有测试没有结果")
            checks["failed_result_no_stale_navigation"]=not jump_available() and not preview_panel.winfo_ismapped()
            start()
            assert finish(fake_preview(empty=True),"已识别页面，但没有可用格式")
            checks["no_formats_never_exposes_result_cta"]=not jump_available() and str(download.cget("state"))=="disabled"
            # Audio only uses the actual enabled audio combobox, never a
            # disabled video control or placeholder.
            start()
            cancel.focus_force();settle()
            assert app.focus_get() is cancel
            assert finish(fake_preview(audio_only=True))
            checks["completed_parse_releases_hidden_cancel_focus"]=app.focus_get() is entry and not cancel.winfo_ismapped()
            top()
            if jump_available():click(jump)
            checks["audio_only_jump_real_enabled_target"]=app.focus_get() is audio and hit(audio)
            # Edit URL through the real focused field; any previous preview is
            # invalidated by the application's own existing trace.
            top();entry.focus_force();settle();entry.insert("end","?new=1");settle()
            checks["link_edit_hides_previous_jump"]=not jump_available() and not preview_panel.winfo_ismapped()
            # While another control below the new insertion point is focused,
            # preserve its existing visible location as the result arrives.
            start()
            focus_profile()
            before=bounds(profile)
            assert visible(profile)
            shot("04-pending-focused-profile")
            assert finish(fake_preview(long_title=True))
            after=bounds(profile)
            view=canvas.yview()
            delta=after[1]-before[1]
            metrics["profile_anchor"]={"before":before,"after":after,"view":view,"residual_px":delta}
            checks["result_does_not_steal_other_control_focus"]=app.focus_get() is profile
            # A large viewport with little remaining content cannot always
            # maintain the exact y coordinate. Require the closest possible
            # scroll boundary as well as a fully visible focused control.
            clamped=(delta>0 and view[1]>=.9999) or (delta<0 and view[0]<=.0001)
            checks["result_preserves_focused_profile_view"]=visible(profile) and (abs(delta)<=2 or clamped)
            shot("05-result-keeps-profile")
            top()
            if jump_available():
                click(jump)
                checks["long_result_explicit_jump_reaches_format"]=app.focus_get() is video and hit(video)
            else:checks["long_result_explicit_jump_reaches_format"]=False
            top()
            # Passive scrolling while pending: the result should preserve
            # the previously viewed lower tools even without a focused item
            # there. This viewport setup stands in for user wheel input.
            start()
            canvas.focus_force();settle()
            box=canvas.bbox("all")
            scroll_to=canvas.canvasy(desc.winfo_rooty()-canvas.winfo_rooty())+LAYOUT_FOR_TEST
            canvas.yview_moveto(scroll_to/max(1,box[3]-box[1]));settle()
            old_anchor=desc.winfo_rooty()
            old_focus=app.focus_get()
            old_top=canvas.canvasy(0)
            assert finish(fake_preview())
            # On a wide screen with no initial scrolling, no passive anchor
            # is needed; with a lower viewport the measured anchor is stable.
            anchor_was_below_insertion=old_top>0 and old_anchor<=canvas.winfo_rooty()
            checks["passive_lower_view_preserved"]=app.focus_get() is old_focus and (
                abs(desc.winfo_rooty()-old_anchor)<=2 if anchor_was_below_insertion
                else abs(canvas.canvasy(0)-old_top)<=2
            )
            metrics["passive_anchor"]={"before":old_anchor,"after":desc.winfo_rooty(),"old_top":old_top}
            top()
            start()
            click(app._settings_button)
            settings=app._settings_window
            settings.focus_force();settle()
            focus=app.focus_get()
            assert finish(fake_preview())
            checks["result_does_not_steal_settings_window"]=settings.winfo_exists() and app.focus_get() is focus
            shot("06-keeps-settings")
            settings.destroy();settle()
            top()
            # If compact queue is the selected page while the background
            # result arrives, don't navigate away or change the chosen view.
            start()
            compact=select_view(app,"queue")
            settle()
            if compact:
                assert finish(fake_preview())
                checks["background_result_respects_queue_view"]=app._compact_workbench_queue.winfo_ismapped() and not app._compact_workbench_main.winfo_ismapped()
                shot("07-keeps-queue")
                select_view(app,"workspace");settle()
                checks["return_to_workspace_restores_result_jump"]=jump_available()
            else:
                assert finish(fake_preview())
                checks["background_result_respects_queue_view"]=True
                checks["return_to_workspace_restores_result_jump"]=jump_available()
        checks["no_callback_errors"]=not error
    finally:
        report={"theme":args.theme,"scale":args.scale,"geometry":args.geometry,"checks":checks,"metrics":metrics,"errors":error}
        (args.out/"result.json").write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf-8")
        pointer.close()
        app.destroy()
        temp.cleanup()
    print(json.dumps(checks),flush=True)
    assert checks and all(checks.values()),checks


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--theme",required=True,choices=("dark","light"))
    parser.add_argument("--scale",type=float,required=True)
    parser.add_argument("--geometry",required=True)
    parser.add_argument("--out",type=Path,required=True)
    run(parser.parse_args())
