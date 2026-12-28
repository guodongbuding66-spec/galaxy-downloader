"""Actual native pause/storage-failure acceptance with owned controlled extractor.

Real EngineWindow, scheduler, worker wrappers, progress hooks, task-center
widgets, messageboxes and ResumeStateStore. The extractor only appends
self-authored bytes inside its own temporary stage; no external request,
real platform download, protected media or successful media output.
"""
from __future__ import annotations

import argparse, errno, json, os, runpy, subprocess, sys, tempfile, threading, time
from pathlib import Path
from unittest.mock import patch
import tkinter as tk
from tkinter import ttk
from PIL import ImageGrab


def run(a):
    source=a.source.resolve()
    commit,tree=subprocess.check_output(["git","rev-parse","HEAD","HEAD^{tree}"],cwd=source,text=True).splitlines()
    assert not a.expect_commit or commit==a.expect_commit
    a.out.mkdir(parents=True,exist_ok=False)
    sys.path[:0]=[str(source/"scripts"),str(source/"local-engine")]
    from native_test_runtime import isolated_runtime
    report={"sourceCommit":commit,"sourceTree":tree,"theme":a.theme,"scale":a.scale,
            "geometry":a.geometry,"checks":{},"events":{},"errors":[],"workerRuns":[],"faults":[]}
    checks,events,errors,runs=report["checks"],report["events"],report["errors"],report["workerRuns"]
    def check(k,v):checks[k]=bool(v)
    with tempfile.TemporaryDirectory(prefix="r120-native-owned-") as td:
        runtime=Path(td)/"runtime"
        os.environ.update(isolated_runtime(runtime))
        from desktop_appearance import save_mode
        save_mode(a.theme)
        original_tk=tk.Tk.__init__
        def scaled(w,*x,**kw):original_tk(w,*x,**kw);w.tk.call("tk","scaling",a.scale)
        tk.Tk.__init__=scaled
        import entrypoint
        from native_media_output import current_session
        from job_scheduler import media_worker_slot_busy
        engine=entrypoint.engine
        helper=runpy.run_path(str(source/"scripts/test-native-media-cleanup-batch-ui.py"))
        pointer=helper["Pointer"]()
        descendants=helper["descendants"]
        fully_visible=helper["fully_visible"]
        app=engine.EngineWindow(None);app.geometry(a.geometry+"+5+5")
        from desktop_design_tokens import THEME_MODE
        assert THEME_MODE==a.theme
        report["actualTheme"]=THEME_MODE
        report["actualTkScale"]=float(app.tk.call("tk","scaling"))
        report["physicalScreen"]=[app.winfo_screenwidth(),app.winfo_screenheight()]
        app.report_callback_exception=lambda *e:errors.append(str(e[1]))
        app.tk.createcommand("bgerror",lambda m:errors.append(str(m)))
        owned={k:"https://owned-r120.invalid/fixture-"+k for k in "ABC"}
        store=app._resume_store
        original_write=store._write_unlocked
        fault_mode=["none"];failure_started=[False]
        worker_errors=[]

        def write_fault(records):
            state=records[0]["state"] if records else "remove"
            fault=(fault_mode[0]=="pausing" and state=="pausing") or (
                fault_mode[0]=="terminal" and failure_started[0])
            if fault:
                report["faults"].append({"mode":fault_mode[0],"state":state})
                raise OSError(errno.ENOSPC,"Owned synthetic recovery write failure")
            result=original_write(records)
            if fault_mode[0]=="terminal" and state=="pausing":
                failure_started[0]=True
            return result

        class OwnedExtractor:
            def __init__(self,opts):self.opts=opts
            def __enter__(self):return self
            def __exit__(self,*_):return False
            def extract_info(self,url,download=True):
                if url!=owned["A"]:
                    worker_errors.append("Unexpected waiting job executed")
                    raise AssertionError("Only owned active A may execute")
                assert download
                session=current_session()
                template=self.opts["outtmpl"]["default"]
                parent=Path(str(Path(template).parent).replace("%(extractor_key)s","Generic")
                      .replace("%(id)s","A").replace("%(playlist_index|single)s","single").replace("%%","%"))
                assert session is not None and session.current is not None
                assert parent.is_relative_to(session.current.directory) and "%(" not in str(parent)
                parent.mkdir(parents=True,exist_ok=True)
                part=parent/"owned-pause.bin.part"
                assert not part.exists()
                meta={"id":str(app._active_resume_job_id),"bytes":0,"cancelled":False,"ownedStage":True}
                runs.append(meta)
                total=8*1024*1024
                chunk=b"OWNED-R120-FIXTURE\n"*512
                try:
                    with part.open("wb") as f:
                        # Real owned bytes are written; the normal hooks
                        # report exactly those bytes and honor cancel_event.
                        while True:
                            if meta["bytes"]+len(chunk)<total*0.8:
                                f.write(chunk);f.flush();meta["bytes"]+=len(chunk)
                            frame={"status":"downloading","downloaded_bytes":meta["bytes"],
                                   "total_bytes":total,"speed":len(chunk)/0.015,"eta":10,"filename":str(part)}
                            for hook in self.opts.get("progress_hooks",[]):hook(frame)
                            time.sleep(.015)
                except engine.DownloadCancelled:
                    meta["cancelled"]=True
                    raise

        def validate(url):
            assert url in owned.values(),"not an owned fixture URL"
            return url
        def pump():
            try:app.update();return True
            except tk.TclError:return False
        def settle(t=.08):
            end=time.monotonic()+t
            while time.monotonic()<end:
                if not pump():break
                time.sleep(.005)
        def wait(pred,t=12):
            end=time.monotonic()+t
            while time.monotonic()<end:
                if not pump():break
                if pred():return True
                time.sleep(.005)
            return bool(pred())
        def shot(name):
            app.update_idletasks();ImageGrab.grab(xdisplay=os.environ["DISPLAY"]).save(a.out/(name+".png"))
        def ids():
            with app._queue_lock:return [item.job_id for item in app.pending_jobs]
        def bridge():return app.bridge_status()
        def rows_of(d):
            return next(w for w in descendants(d) if isinstance(w,ttk.Treeview))
        def canvas_of(w):
            p=w.master
            while p is not None:
                if isinstance(p,tk.Canvas):return p
                p=p.master
            return None
        def reach(w):
            top=w.winfo_toplevel()
            canvas=canvas_of(w)
            if canvas is not None:canvas.yview_moveto(0);settle(.04)
            for _ in range(90):
                if fully_visible(w,top):return True
                if canvas is None:break
                x,y,cw,ch=canvas.winfo_rootx(),canvas.winfo_rooty(),canvas.winfo_width(),canvas.winfo_height()
                found=None
                for dx in (3,6,9,12,cw-4,cw-8,cw//2):
                    for dy in (ch//2,ch//4,3*ch//4,4,ch-5):
                        px,py=x+dx,y+dy;hit=app.winfo_containing(px,py)
                        if not isinstance(hit,(tk.Frame,tk.Label,ttk.Frame,ttk.Label)):continue
                        z=hit
                        while z is not None and z is not canvas:z=z.master
                        if z is canvas:found=(px,py);break
                    if found:break
                if not found:break
                before=canvas.yview();pointer.xtst.XTestFakeMotionEvent(pointer.d,-1,*found,0)
                pointer.xtst.XTestFakeButtonEvent(pointer.d,5,1,0);pointer.xtst.XTestFakeButtonEvent(pointer.d,5,0,0)
                pointer.x11.XSync(pointer.d,0);settle(.035)
                if canvas.yview()==before:break
            return False
        def click(w):
            assert reach(w),("unreachable",str(w),str(w.cget("text")))
            assert str(w.cget("state"))!="disabled"
            pointer.click(w);settle(.08)
        def get_button(d,text):
            return next(w for w in descendants(d) if isinstance(w,tk.Button) and str(w.cget("text"))==text and w.winfo_ismapped())
        def open_center():
            toggle=app._compact_workbench_switch
            if toggle.winfo_viewable() and not app._compact_workbench_queue.winfo_viewable():click(toggle)
            click(app._history_button)
            assert wait(lambda:getattr(app,"_task_center_window",None) is not None)
            d=app._task_center_window;d.focus_force();settle(.08);return d
        def close_center():
            d=app._task_center_window
            if d is not None:
                d.tk.call(d.protocol("WM_DELETE_WINDOW"));settle(.07)
        def select(d,state):
            tree=rows_of(d)
            assert wait(lambda:any(tree.item(i,"values")[0]==state for i in tree.get_children()))
            iid=next(i for i in tree.get_children() if tree.item(i,"values")[0]==state)
            tree.see(iid);tree.xview_moveto(0);settle(.06)
            x,y,w,h=tree.bbox(iid,"state");px=tree.winfo_rootx()+x+w//2;py=tree.winfo_rooty()+y+h//2
            assert app.winfo_containing(px,py) is tree
            pointer.xtst.XTestFakeMotionEvent(pointer.d,-1,px,py,0)
            pointer.xtst.XTestFakeButtonEvent(pointer.d,1,1,0);pointer.xtst.XTestFakeButtonEvent(pointer.d,1,0,0)
            pointer.x11.XSync(pointer.d,0);settle(.09);assert tree.selection()==(iid,)
            return tree
        def raw_children(path):
            for child in app.tk.splitlist(app.tk.call("winfo","children",path)):
                yield child;yield from raw_children(child)
        def arm_modal(name):
            seen=[];end=time.monotonic()+10
            def poll():
                for child in raw_children("."):
                    if "__tk__messagebox" not in child or str(app.tk.call("winfo","class",child)) not in ("Button","TButton"):continue
                    if str(app.tk.call(child,"cget","-text")).casefold() not in ("ok","确定"):continue
                    if not int(app.tk.call("winfo","ismapped",child)):continue
                    d=str(app.tk.call("winfo","toplevel",child))
                    labels=[str(app.tk.call(v,"cget","-text")) for v in raw_children(d)
                            if str(app.tk.call("winfo","class",v)) in ("Label","TLabel")]
                    seen.extend(labels);shot(name)
                    x,y,w,h=[int(app.tk.call("winfo",k,child)) for k in ("rootx","rooty","width","height")]
                    pointer.xtst.XTestFakeMotionEvent(pointer.d,-1,x+w//2,y+h//2,0)
                    pointer.xtst.XTestFakeButtonEvent(pointer.d,1,1,0);pointer.xtst.XTestFakeButtonEvent(pointer.d,1,0,0)
                    pointer.x11.XSync(pointer.d,0);return
                if time.monotonic()<end:app.after(20,poll)
            app.after(20,poll);return seen
        def submit(k,code):
            replies=[]
            t=threading.Thread(target=lambda:replies.append(app.submit_bridge_job({
               "sourceUrl":owned[k],"displayTitle":"Owned "+k,"includeAudio":False,"browser":"none"})))
            t.start();assert wait(lambda:replies);t.join(2)
            assert replies[0].accepted and replies[0].code==code,replies[0]
        def show_progress(name):
            close_center()
            toggle=app._compact_workbench_switch
            if toggle.winfo_viewable() and app._compact_workbench_queue.winfo_viewable():click(toggle)
            label=app._galaxy_transfer_presentation.progress_label
            check(name+"_actual_progress_label_visible",reach(label))
            shot(name)
        def state(ident):
            b=bridge();r=store.get(ident)
            return {"state":b.get("state"),"progress":b.get("progress"),"speed":b.get("speed"),
                    "active":b.get("activeJobId"),"running":bool(app.running),"queuePaused":bool(getattr(app,"queue_paused",False)),
                    "slotBusy":media_worker_slot_busy(app),"cancel":app.cancel_event.is_set(),
                    "pause":app.pause_event.is_set(),"waitingIds":ids(),
                    "durableState":r.get("state") if r else None,"pauseError":b.get("pauseStorageError"),
                    "public":[{k:i.get(k) for k in ("id","state","recoveryStorageWarning")} for i in b["resumeJobs"]]}
        def wm_close():
            cb=app.protocol("WM_DELETE_WINDOW")
            if cb:app.tk.call(cb)
            else:app.close_app()
            settle(.06)

        final_close=[False];final_ident=[None]

        def scenario():
            try:
                settle(.25)
                submit("A","ACCEPTED")
                assert wait(lambda:len(runs)==1 and bridge().get("state")=="downloading")
                ident=bridge()["activeJobId"];assert ident and runs[0]["id"]==ident
                submit("B","QUEUED");submit("C","QUEUED");waiting=ids();assert len(waiting)==2
                assert wait(lambda:bridge().get("progress",0)>1 and bridge().get("speed") not in ("—",None))
                # Real task-center Pause rejection, existing running job and
                # exact waiting records continue without cancellation.
                d=open_center();select(d,"进行中")
                before=state(ident);fault_mode[0]="pausing"
                info=arm_modal("01-pause-store-failure-modal")
                click(get_button(d,"暂停当前"));settle(.18);after=state(ident)
                check("first_pause_failure_real_warning",any("无法保存暂停恢复记录" in x for x in info))
                check("failed_pause_no_cancel_no_hold_and_progress_continues",
                      after["running"] and after["state"]=="downloading" and not after["cancel"] and not after["pause"]
                      and after["waitingIds"]==waiting and after["queuePaused"]==before["queuePaused"]
                      and after["progress"]>before["progress"] and after["durableState"]=="running")
                events["pauseFailure"]={"before":before,"after":after,"modal":info}
                show_progress("02-running-after-failed-pause")
                info=arm_modal("03-close-refused-modal")
                close_before=state(ident);wm_close();close_after=state(ident)
                check("failed_close_keeps_real_window_and_waiters",app.winfo_exists() and not getattr(app,"_galaxy_close_pending",False)
                      and close_after["running"] and close_after["waitingIds"]==waiting and not close_after["cancel"]
                      and any("本次关闭已取消" in x for x in info))
                events["closeRejected"]={"before":close_before,"after":close_after,"modal":info}
                # Storage recovers: same actual worker can now pause.
                fault_mode[0]="none";d=open_center();select(d,"进行中")
                click(get_button(d,"暂停当前"))
                assert wait(lambda:not media_worker_slot_busy(app) and store.get(ident) and store.get(ident)["state"]=="paused")
                paused=state(ident)
                check("storage_recovered_same_id_pause_success",paused["state"]=="paused" and paused["queuePaused"]
                      and paused["waitingIds"]==waiting and not paused["running"] and len(runs)==1)
                select(d,"暂停");shot("04-original-id-durable-pause")
                click(get_button(d,"重新开始"))
                assert wait(lambda:len(runs)==2 and app.running and bridge()["activeJobId"]==ident)
                check("same_id_real_resume_worker_admission",runs[1]["id"]==ident and ids()==waiting)
                # After the *first* durable pausing commit, all subsequent
                # recovery-store writes fail. The worker really stops; the
                # durable pausing record is not relabelled on disk.
                # Successful explicit resume lifts the main client. Reopen
                # the modeless Task Center through its actual visible button
                # before another physical row hit (rather than clicking
                # a coordinate hidden behind the lifted main window).
                d=open_center();select(d,"进行中");fault_mode[0]="terminal";failure_started[0]=False
                click(get_button(d,"暂停当前"))
                assert wait(lambda:not media_worker_slot_busy(app) and any(
                    r["id"]==ident and r["state"]=="interrupted" for r in bridge()["resumeJobs"]))
                degraded=state(ident);select(d,"中断")
                detail=next(w for w in descendants(d) if isinstance(w,tk.Text))
                detail_text=detail.get("1.0","end-1c")
                check("degraded_actual_task_center_row_and_warning",degraded["durableState"]=="pausing"
                      and "最终恢复状态未能保存" in detail_text and get_button(d,"重新开始").cget("state")!="disabled"
                      and degraded["waitingIds"]==waiting)
                # Existing detail surface is scrollable; use its actual
                # native Text wheel to expose the warning where necessary.
                detail.see("end");settle(.06);shot("05-finalizer-fault-interrupted-same-id")
                events["degraded"]={"state":degraded,"detail":detail_text}
                info=arm_modal("06-resume-store-still-failed-modal")
                click(get_button(d,"重新开始"))
                check("failed_resume_does_not_consume_same_id_or_queue",not media_worker_slot_busy(app)
                      and store.get(ident)["state"]=="pausing" and ids()==waiting
                      and any("本机存储" in x for x in info))
                fault_mode[0]="none";select(d,"中断");click(get_button(d,"重新开始"))
                assert wait(lambda:len(runs)==3 and app.running and bridge()["activeJobId"]==ident)
                check("degraded_same_id_restarts_after_storage_recovery",runs[2]["id"]==ident)
                show_progress("07-resumed-same-id")
                events["resumed"]=state(ident)
                # Successful explicit close now commits pause, shuts down
                # actual worker and removes waiting queue only after the
                # real pause admission was accepted.
                final_close[0]=True;final_ident[0]=ident
                # Initiate the registered actual close callback and return
                # to the outer Tk event loop. Pumping nested update() after
                # root destruction is not the production shutdown lifecycle.
                def shutdown_watchdog():
                    report["exception"]="actual mainloop did not close within 15 seconds"
                    app.quit()
                app.after(15000,shutdown_watchdog)
                cb=app.protocol("WM_DELETE_WINDOW")
                if cb:app.tk.call(cb)
                else:app.close_app()
            except BaseException as exc:
                report["exception"]=repr(exc)
                import traceback;report["traceback"]=traceback.format_exc()
                try:shot("99-exception")
                except Exception:pass
            finally:
                if not final_close[0] or "exception" in report:
                    try:app.quit()
                    except tk.TclError:pass

        try:
            with patch.object(engine,"YoutubeDL",OwnedExtractor),patch.object(engine,"external_ytdlp_path",return_value=None),                 patch.object(engine,"_validated_source_url",side_effect=validate),patch.object(store,"_write_unlocked",side_effect=write_fault):
                app.after(100,scenario);app.mainloop()
                if final_close[0]:
                    try:alive=bool(app.winfo_exists())
                    except tk.TclError:alive=False
                    durable=store.get(final_ident[0])
                    check("normal_close_after_storage_recovered",not alive and durable is not None and durable["state"]=="paused")
                    check("all_three_controlled_workers_cancelled_no_unintended_waiter",len(runs)==3 and all(r["cancelled"] for r in runs)
                          and not worker_errors)
                    check("no_tk_callback_errors",not errors)
                    events["closed"]={"windowAlive":alive,"durableId":durable["id"] if durable else None,
                                      "durableState":durable["state"] if durable else None,
                                      "mainloopExitedWithoutNestedPump":True}
        finally:
            # Do not leave any owned synthetic worker running if a fixture
            # fails. No actual user files or real task is involved.
            fault_mode[0]="none"
            app.cancel_event.set()
            try:
                if app.winfo_exists():
                    settle(.3);app.destroy()
            except tk.TclError:pass
            pointer.close();tk.Tk.__init__=original_tk
    report["passed"]=bool(checks) and all(checks.values()) and not errors and not worker_errors and "exception" not in report
    report["workerErrors"]=worker_errors
    (a.out/"report.json").write_text(json.dumps(report,ensure_ascii=False,indent=2))
    print(json.dumps({"passed":report["passed"],"checks":len(checks),"failed":[k for k,v in checks.items() if not v],
                      "exception":report.get("exception"),"workers":len(runs)},ensure_ascii=False))
    return 0 if report["passed"] else 1

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--source",type=Path,default=Path(__file__).resolve().parents[1]);p.add_argument("--expect-commit")
    p.add_argument("--out",type=Path,required=True);p.add_argument("--theme",choices=("light","dark"),required=True)
    p.add_argument("--scale",type=float,required=True);p.add_argument("--geometry",required=True)
    raise SystemExit(run(p.parse_args()))
