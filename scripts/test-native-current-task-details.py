"""Actual native details content/reachability; synthetic unexecuted Job only."""
from __future__ import annotations
import argparse,json,os,runpy,sys,tempfile,time,tkinter as tk
from pathlib import Path
from tkinter import ttk, font as tkfont
from PIL import ImageGrab
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/"scripts"),str(ROOT/"local-engine")]
from native_test_runtime import isolated_runtime

def run(a):
    a.out.mkdir(parents=True,exist_ok=False)
    tmp=tempfile.TemporaryDirectory();os.environ.update(isolated_runtime(Path(tmp.name)/"runtime"))
    from desktop_appearance import save_mode
    save_mode(a.theme)
    orig=tk.Tk.__init__
    def scaled(w,*args,**kw):orig(w,*args,**kw);w.tk.call("tk","scaling",a.scale)
    tk.Tk.__init__=scaled
    import entrypoint,desktop_extras as extras,desktop_ui as ui
    app=entrypoint.engine.EngineWindow(None)
    app.geometry(a.geometry+"+0+0")
    pointer=runpy.run_path(str(ROOT/"scripts/test-native-media-cleanup-batch-ui.py"))["Pointer"]()
    checks={};metrics={};errors=[];failure=[]
    app.report_callback_exception=lambda *exc:errors.append(repr(exc[1]))
    app.tk.createcommand("bgerror",lambda s:errors.append(str(s)))
    def settle(n=.08):
        until=time.monotonic()+n
        while time.monotonic()<until:app.update();time.sleep(.006)
    def wait(predicate,seconds=.7):
        until=time.monotonic()+seconds
        while time.monotonic()<until:
            app.update()
            if predicate():return True
            time.sleep(.01)
        return False
    def walk(w):
        for c in w.winfo_children():
            if not isinstance(c,tk.Toplevel):yield c;yield from walk(c)
    def label(w):
        if "textvariable" in w.keys() and w.cget("textvariable"):
            try:return str(w.getvar(w.cget("textvariable")))
            except tk.TclError:pass
        return str(w.cget("text")) if "text" in w.keys() else ""
    def box(w):return [w.winfo_rootx(),w.winfo_rooty(),w.winfo_rootx()+w.winfo_width(),w.winfo_rooty()+w.winfo_height()]
    def screen(w):
        x,y,r,b=box(w);return 0<=x<r<=app.winfo_screenwidth() and 0<=y<b<=app.winfo_screenheight()
    def clip(w,top):
        if w is None or not w.winfo_viewable():return None
        x,y,r,b=box(w);u,v,z,t=0,0,app.winfo_screenwidth(),app.winfo_screenheight()
        p=w.master
        while p is not None:
            q,f,g,h=box(p);u,v,z,t=max(u,q),max(v,f),min(z,g),min(t,h)
            if p is top:break
            p=p.master
        return max(x,u),max(y,v),min(r,z),min(b,t)
    def hit(w,top):
        if w is None or clip(w,top)!=tuple(box(w)):return False
        x,y,r,b=box(w)
        return app.winfo_containing((x+r)//2,(y+b)//2) is w
    def xy(x,y,button=1,delay=.08):
        pointer.xtst.XTestFakeMotionEvent(pointer.d,-1,int(x),int(y),0)
        pointer.xtst.XTestFakeButtonEvent(pointer.d,button,1,0);pointer.xtst.XTestFakeButtonEvent(pointer.d,button,0,0)
        pointer.x11.XSync(pointer.d,0);settle(delay)
    def click(w,top):
        if not hit(w,top):return False
        x,y,r,b=box(w);xy((x+r)//2,(y+b)//2);return True
    def key(name,modifier=None):
        def code(n):return pointer.x11.XKeysymToKeycode(pointer.d,pointer.x11.XStringToKeysym(n.encode("ascii")))
        if modifier:pointer.xtst.XTestFakeKeyEvent(pointer.d,code(modifier),1,0)
        k=code(name);pointer.xtst.XTestFakeKeyEvent(pointer.d,k,1,0);pointer.xtst.XTestFakeKeyEvent(pointer.d,k,0,0)
        if modifier:pointer.xtst.XTestFakeKeyEvent(pointer.d,code(modifier),0,0)
        pointer.x11.XSync(pointer.d,0);settle()
    def shot(name):
        settle();ImageGrab.grab(xdisplay=os.environ["DISPLAY"]).save(a.out/(name+".png"))
    def button(d,caption):
        return next((w for w in walk(d) if isinstance(w,(tk.Button,ttk.Button)) and label(w)==caption),None)
    def ancestor_canvas(w):
        p=w.master
        while p is not None:
            if isinstance(p,tk.Canvas):return p
            p=p.master
        return None
    def reveal(w,top):
        c=ancestor_canvas(w)
        for _ in range(60):
            if hit(w,top):return True
            if c is None:return False
            x,y,r,b=box(c);old=c.yview()
            xy(x+5,(y+b)//2,5 if w.winfo_rooty()+w.winfo_height()>b else 4,.04)
            if c.yview()==old:break
        return hit(w,top)
    def open_details(opener=None,owner=None):
        prev={str(w) for w in app.winfo_children() if isinstance(w,tk.Toplevel)}
        opener=app._job_detail_button if opener is None else opener
        owner=app if owner is None else owner
        if not(reveal(opener,owner) and click(opener,owner)):return None
        settle(.18)
        return next((w for w in app.winfo_children() if isinstance(w,tk.Toplevel) and str(w) not in prev and "任务详情" in w.title()),None)
    def own_focus(d):
        w=app.focus_get();return w is not None and w.winfo_toplevel() is d
    def close_remaining(d):
        if d and d.winfo_exists():d.destroy();settle()
    def measure_rows(d,expected):
        pairs=[]
        for name,value in expected:
            k=next((w for w in walk(d) if isinstance(w,tk.Label) and label(w)==name),None)
            v=next((w for w in k.master.winfo_children() if isinstance(w,tk.Label) and w is not k),None) if k else None
            pairs.append((name,k,v,str(value or "—")))
        return pairs
    def coverage(d,canvas,pairs):
        intervals={name:[[],[]] for name,*_ in pairs}
        def capture():
            for name,k,v,_ in pairs:
                for i,w in enumerate((k,v)):
                    if w is None or w.winfo_width()<w.winfo_reqwidth() or w.winfo_height()<w.winfo_reqheight():continue
                    rect=clip(w,d)
                    if rect is None:continue
                    x,y,r,b=box(w);l,t,rr,bb=rect
                    if l>x or rr<r or t>=bb:continue
                    intervals[name][i].append((t-y,bb-y))
        capture()
        positions=[canvas.yview()] if canvas else []
        if canvas:
            for _ in range(200):
                if canvas.yview()[1]>=.999:break
                old=canvas.yview();x,y,r,b=box(canvas)
                xy(x+10,(y+b)//2,5,.025);capture();positions.append(canvas.yview())
                if canvas.yview()==old:break
        def covered(w,segs):
            if w is None or not segs:return False
            end=0
            for low,high in sorted(segs):
                if low>end+1:return False
                end=max(end,high)
            return end>=w.winfo_height()-1
        rows=[]
        for name,k,v,expected_value in pairs:
            ok=covered(k,intervals[name][0]) and covered(v,intervals[name][1])
            rows.append({"field":name,"complete_over_actual_scroll":ok,"value_chars":len(expected_value),
                         "title_size":[k.winfo_width(),k.winfo_height()] if k else None,
                         "value_size":[v.winfo_width(),v.winfo_height()] if v else None})
        return rows,positions
    def tab_tour(d,canvas,copy,close,rev=False):
        canvas.focus_force();settle();seen=[];valid=True
        for _ in range(30):
            w=app.focus_get()
            if w is None or w.winfo_toplevel() is not d:valid=False;break
            if str(w) in seen:break
            seen.append(str(w))
            if clip(w,d)!=tuple(box(w)):valid=False
            key("Tab","Shift_L" if rev else None)
        return valid and str(copy) in seen and str(close) in seen,seen
    def set_job(long):
        source="https://example.invalid/owned-preview"
        if long:source="https://example.invalid/synthetic-preview/"+"catalogue-precise-format-"*12+"end-marker"
        job=entrypoint.engine.Job(source_url=source,video_quality="1080p",audio_quality="320k",include_audio=True,include_subtitle=True,subtitle_lang="zh,en",collection_mode="selected",collection_items=(1,3,5))
        for name,value in {"segment_start":15.,"segment_end":90.,"subtitle_languages":("zh-Hans","en","de","fr","es","it","ar","ja"),"audio_languages":("zh","en","de","fr"),"split_chapters":True,"sponsorblock_categories":("sponsor","intro","outro"),"use_aria2c":True,"skip_previously_downloaded":True,"network_retry_profile":"resilient","rate_limit_mbps":5,"concurrent_fragments":2}.items():
            object.__setattr__(job,name,value)
        app.job=job
        app._update_bridge(state="failed",status="Failed",detail="合成任务：测试源未完成",busy=False,outputOutcome="",verifiedOutputCount=0)
        settle(.25)
        return job
    def task_center_focus_return():
        # Actual second entry point. The synthesized active row never starts a
        # worker. Test only the wide profile where existing task-center rows
        # are already visibly accessible; small task-center layout is separate.
        set_job(False)
        started=[]
        def forbidden_start(*args,**kwargs):
            started.append(True)
            raise AssertionError("Synthetic state must not execute a job")
        app.start_job=forbidden_start
        app.running=True
        app._update_bridge(state="working",status="Working",busy=True)
        settle(.25)
        tc=None
        try:
            entry=app._history_button
            opened=reveal(entry,app) and click(entry,app)
            tc=getattr(app,"_task_center_window",None)
            checks["task_center_actual_open"]=opened and tc is not None and tc.winfo_exists()
            if not checks["task_center_actual_open"]:return
            tree=next((w for w in walk(tc) if isinstance(w,ttk.Treeview)),None)
            items=tree.get_children() if tree is not None else ()
            row=tree.bbox(items[0]) if items else ()
            if row:
                x,y,w,h=row
                xy(tree.winfo_rootx()+x+min(24,w//2),tree.winfo_rooty()+y+h//2)
                settle()
            checks["task_center_active_row_real_selection"]=bool(items and tree.selection()==(items[0],))
            caller=button(tc,"任务详情")
            details=open_details(caller,tc) if caller is not None else None
            checks["task_center_explicit_details_actual_open"]=details is not None and own_focus(details)
            if details is None:return
            shot("task-center-details-open")
            key("Escape")
            checks["task_center_escape_returns_actual_caller"]=not details.winfo_exists() and app.focus_get() is caller
            metrics["task_center_caller"]={"expected":str(caller),"returned":str(app.focus_get())}
            shot("task-center-details-return")
            close_remaining(details)

            details=open_details(caller,tc)
            checks["task_center_explicit_details_reopens"]=details is not None and own_focus(details)
            if details is None:return
            # If the task ends while the modeless details snapshot is open,
            # the now-disabled origin must not be forced into focus, nor
            # should the workbench's separate Details action be substituted.
            app.running=False
            app._update_bridge(state="failed",status="Failed",busy=False)
            checks["task_center_origin_becomes_disabled"]=wait(lambda:str(caller.cget("state"))=="disabled",3.0)
            calls=[]
            targets=(caller,app._job_detail_button,app._compact_workbench_switch,app)
            originals=[(w,w.focus_force) for w in targets]
            for w,original in originals:
                def observed(*args,_w=w,_original=original,**kwargs):
                    calls.append(str(_w))
                    return _original(*args,**kwargs)
                w.focus_force=observed
            try:
                if own_focus(details):key("Escape")
            finally:
                for w,original in originals:w.focus_force=original
            checks["task_center_disabled_origin_no_forced_fallback"]=not details.winfo_exists() and not calls
            metrics["disabled_origin_focus_calls"]=calls
            shot("task-center-disabled-origin-return")
            close_remaining(details)
        finally:
            app.running=False
            if tc is not None and tc.winfo_exists():
                tc.destroy()
            checks["task_center_no_job_executed"]=not started

    def sequence():
        try:
            settle(.25)
            d=open_details();checks["empty_real_open"]=d is not None
            if d is None:return
            expected=extras._job_lines(app)
            checks["empty_original_state"]=expected==[("状态","当前没有任务")] and any(label(w)=="当前没有任务" and clip(w,d)==tuple(box(w)) for w in walk(d) if isinstance(w,tk.Label))
            checks["empty_focus_owns_details"]=own_focus(d)
            checks["empty_copy_visible"]=hit(button(d,"复制任务信息"),d)
            shot("01-empty")
            if own_focus(d):key("Escape")
            checks["empty_escape_returns_actual_opener"]=not d.winfo_exists() and app.focus_get() is app._job_detail_button
            close_remaining(d)
            for mode in ("short","long"):
                job=set_job(mode=="long");expected=extras._job_lines(app);before=app.bridge_status().get("state")
                d=open_details();checks[mode+"_actual_open"]=d is not None
                if d is None:continue
                checks[mode+"_physical_window"]=screen(d)
                pairs=measure_rows(d,expected);canvases=[w for w in walk(d) if isinstance(w,tk.Canvas)]
                canvas=canvases[0] if len(canvases)==1 else None
                copy=button(d,"复制任务信息");close=button(d,"关闭")
                checks[mode+"_all_21_raw_fields_preserved"]=len(expected)==21 and all(k is not None and v is not None and label(v)==raw for _,k,v,raw in pairs)
                def one_line_label(w):
                    if w is None:return False
                    line=tkfont.Font(master=d,font=w.cget("font")).metrics("linespace")
                    edge=2*(int(w.cget("pady"))+int(w.cget("bd"))+int(w.cget("highlightthickness")))
                    return w.winfo_reqheight()<=line+edge+2
                checks[mode+"_parameter_labels_remain_one_line"]=all(one_line_label(k) for _,k,_,_ in pairs)
                checks[mode+"_one_scroll_region"]=len(canvases)==1
                checks[mode+"_initial_owned_canvas_focus"]=canvas is not None and app.focus_get() is canvas and str(canvas.master.cget("highlightbackground"))==ui.FOCUS
                checks[mode+"_footer_targets_available"]=all(hit(w,d) and min(w.winfo_width(),w.winfo_height())>=44 for w in (copy,close))
                initial_copy=box(copy) if copy else None;initial_close=box(close) if close else None
                shot(mode+"-top")
                rows,positions=coverage(d,canvas,pairs)
                metrics[mode]={"window":box(d),"fields":rows,"wheel_positions":positions,"footer_before":[initial_copy,initial_close]}
                checks[mode+"_all_21_readable_by_real_wheel"]=len(rows)==21 and all(r["complete_over_actual_scroll"] for r in rows)
                checks[mode+"_mouse_wheel_reaches_bottom"]=bool(positions and positions[0][0]<=.001 and positions[-1][1]>=.999 and len(set(positions))>1)
                checks[mode+"_footer_fixed_during_scroll"]=bool(copy and close and initial_copy==box(copy) and initial_close==box(close) and hit(copy,d) and hit(close,d))
                shot(mode+"-bottom")
                if canvas:
                    # Actual keyboard events from the real focus owner.
                    canvas.focus_force();settle();key("Home")
                    at_top=canvas.yview()[0]<=.001
                    key("Next");page_moved=canvas.yview()[0]>.001
                    key("End");at_end=canvas.yview()[1]>=.999
                    checks[mode+"_keyboard_home_page_end"]=at_top and page_moved and at_end
                    for suffix,rev in (("forward",False),("reverse",True)):
                        ok,seen=tab_tour(d,canvas,copy,close,rev)
                        checks[mode+"_tab_"+suffix+"_all_visible"]=ok
                        metrics[mode]["tab_"+suffix]=seen
                else:
                    checks[mode+"_keyboard_home_page_end"]=False
                    checks[mode+"_tab_forward_all_visible"]=False;checks[mode+"_tab_reverse_all_visible"]=False
                copied=click(copy,d)
                same=False
                if copied:
                    try:same=app.clipboard_get()=="\n".join(f"{k}: {v}" for k,v in expected)
                    except tk.TclError:pass
                checks[mode+"_actual_copy_exact_all_fields"]=copied and same
                checks[mode+"_copy_feedback_visible"]=copied and any(label(w)==f"已复制 {len(expected)} 项参数" and clip(w,d)==tuple(box(w)) for w in walk(d) if isinstance(w,tk.Label))
                checks[mode+"_copy_does_not_move_footer"]=bool(copy and close and initial_copy==box(copy) and initial_close==box(close))
                shot(mode+"-copied")
                if mode=="short" and close is not None:click(close,d)
                elif own_focus(d):key("Escape")
                checks[mode+"_real_close_returns_opener"]=not d.winfo_exists() and app.focus_get() is app._job_detail_button
                close_remaining(d)
                checks[mode+"_job_state_and_values_unchanged"]=app.job is job and extras._job_lines(app)==expected and app.bridge_status().get("state")==before
            shot("02-returned")
            if app.winfo_screenwidth()>=1200 and a.scale<1.6:
                task_center_focus_return()
        except BaseException as exc:
            failure.append(repr(exc));import traceback;traceback.print_exc()
        finally:app.after(10,app.quit)
    try:app.after(120,sequence);app.mainloop()
    finally:
        (a.out/"report.json").write_text(json.dumps({"theme":a.theme,"scale":a.scale,"geometry":a.geometry,"checks":checks,"metrics":metrics,"errors":errors,"harnessFailure":failure},ensure_ascii=False,indent=2),encoding="utf8")
        pointer.close();app.destroy();tmp.cleanup()
    print(sum(checks.values()),"/",len(checks),errors,failure,flush=True)
    assert checks and all(checks.values()) and not errors and not failure
if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--theme",choices=["light","dark"],required=True);p.add_argument("--scale",type=float,required=True);p.add_argument("--geometry",required=True);p.add_argument("--out",type=Path,required=True);run(p.parse_args())
