"""Real task-center UI and history wrapper, synthetic workers only."""
from __future__ import annotations
import argparse, ast, hashlib, json, os, queue, runpy, subprocess, sys, threading, time, tkinter as tk
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace
from tkinter import ttk
from PIL import ImageGrab

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/"local-engine"),str(ROOT/"scripts")]
from native_test_runtime import isolated_runtime

@dataclass(frozen=True)
class FixtureJob:
    source_url: str=""
    video_quality: str="1080p"
    audio_quality: str=""
    collection_mode: str="single"

def run(a):
    a.screens.mkdir(parents=True,exist_ok=False)
    runtime=a.screens/"runtime";os.environ.update(isolated_runtime(runtime))
    from desktop_appearance import save_mode
    save_mode(a.appearance)
    import job_history,task_center,desktop_ui as ui
    from desktop_task_identity import begin_task_ui_run,invalidate_task_ui_run,mark_task_ui_metrics_ready,task_ui_run,task_ui_terminal
    from job_scheduler import media_worker_running
    scenario=a.scenario;A=FixtureJob();B=A if scenario=="same-object" else FixtureJob()
    def no_socket(event,args):
        if event in {"socket.connect","socket.getaddrinfo","socket.gethostbyname","socket.bind"}:
            raise AssertionError("Synthetic test must not open Python network sockets")
    sys.addaudithook(no_socket)
    assert Path(job_history.__file__).resolve().is_relative_to(ROOT) and Path(task_center.__file__).resolve().is_relative_to(ROOT)
    finish_a=threading.Event();finish_b=threading.Event();append_entered=threading.Event();allow_append=threading.Event()
    write_done=threading.Event();allow_receipt=threading.Event()
    checks={};obs={};errors=[];events=[];saved=[];opened=[];t0=time.monotonic()
    def mark(name,**kw):events.append({"event":name,"ms":round((time.monotonic()-t0)*1000,1),**kw})
    def check(name,v):checks[name]=bool(v)
    def require(name,v):
        check(name,v)
        if not v:raise AssertionError(name)
    def walk(w):
        for c in w.winfo_children():yield c;yield from walk(c)
    class FixtureWindow(tk.Tk):
        def __init__(self):
            super().__init__();self.tk.call("tk","scaling",a.tk_scale);self.title("Synthetic worker fixture")
            self.geometry("1x1+0+0");self.configure(bg=ui.BG);self.job=A;self.running=False
            self._galaxy_worker_in_flight=False;self._galaxy_dispatch_reserved=False;self._state_lock=threading.Lock()
            self._bridge_snapshot={};self.pending_jobs=[];self.queue_paused=False;self.cancel_event=threading.Event()
            self.last_path=None;self.detail_var=tk.StringVar(value="Download");self.percent_var=tk.DoubleVar()
            self.cancel_button=ttk.Button(self);self.posts=queue.Queue();self.started_b=False
        def _reset_job_ui(self):
            self.detail_var.set("Download");self.percent_var.set(0)
            self._update_bridge(progress=0,progressScope="job",progressDeterminate=True,speed="—",eta="—",downloaded="—",outputOutcome="")
        def _update_bridge(self,**kw):
            with self._state_lock:self._bridge_snapshot.update(kw)
        def bridge_status(self):
            with self._state_lock:return dict(self._bridge_snapshot)
        def set_status(self,title,detail=None):self._update_bridge(state="starting" if title=="Starting" else "failed",busy=self.running)
        def ui(self,fn,*args):self.posts.put((fn,args))
        def _run_job(self):
            mark("synthetic-worker-enter",job="B" if self.started_b else "A")
            self._update_bridge(state="downloading",busy=True,progress=36,speed="4.0 MiB/s",eta="00:16",downloaded="64 MiB")
            if self.started_b:
                if not finish_b.wait(15):raise AssertionError("B fixture timeout")
                terminal="paused"
            else:
                if not finish_a.wait(15):raise AssertionError("A fixture timeout")
                terminal={"paused":"paused","failed-terminal":"failed","cancelled-terminal":"cancelled"}.get(scenario,"completed")
            # Exact lifecycle ordering of the native base worker, no download.
            self._update_bridge(state=terminal,busy=False,progress=100)
            self.running=False
            mark("base-terminal",state=terminal,slot=self._galaxy_worker_in_flight)
        def _start_next_queued_job(self):
            if not self.started_b and scenario not in {"paused","late"}:
                self.started_b=True;self.job=B;self.start_job();mark("new-run-start")
    # Native admission/owned-wrapper/release definitions, not engine imports or LocalBridge construction.
    engine_file=ROOT/"local-engine"/"engine.py"
    decl=next(n for n in ast.parse(engine_file.read_text()).body if isinstance(n,ast.ClassDef) and n.name=="EngineWindow")
    names={"start_job","_run_owned_job","_release_media_worker_slot"}
    parts=[n for n in decl.body if isinstance(n,ast.FunctionDef) and n.name in names];assert {n.name for n in parts}==names
    namespace=dict(threading=threading,media_worker_running=media_worker_running,begin_task_ui_run=begin_task_ui_run,
                   invalidate_task_ui_run=invalidate_task_ui_run,mark_task_ui_metrics_ready=mark_task_ui_metrics_ready)
    exec(compile(ast.Module(body=parts,type_ignores=[]),str(engine_file),"exec"),namespace)
    for n in names:setattr(FixtureWindow,n,namespace[n])
    (runtime/"downloads").mkdir()
    module=SimpleNamespace(EngineWindow=FixtureWindow,APP_NAME="Galaxy Local Engine",app_dir=lambda:runtime,
                           state_dir=lambda:runtime/"state",default_download_dir=lambda:runtime/"downloads",job_to_payload=lambda _: {})
    if scenario=="scroll":
        for i in range(30):
            assert job_history.append_history(module,{"id":f"older-{i}","label":f"Older {i}","state":"completed"})
    prior=job_history.append_history(module,{"id":"fixture-prior","state":"completed","label":"Download",
                                            "finishedAt":"2026-12-27T00:00:00Z","videoQuality":"1080p"})
    assert prior and prior["id"]=="fixture-prior"
    if scenario=="disabled":
        from workspace_policy import save_workspace_preferences
        save_workspace_preferences(module,{"historyEnabled":False})
    def history_ids():return [r["id"] for r in job_history.load_history(module)]
    initial_ids=history_ids();actual_append=job_history.append_history
    def gated_append(m,row,**kw):
        if scenario=="duplicate":row=dict(row,id="fixture-prior")
        mark("history-wrapper-entered",record_id=row["id"]);append_entered.set()
        if not allow_append.wait(15):raise AssertionError("append timeout")
        if scenario=="append-none":saved.append(None);write_done.set();return None
        if scenario=="write-failure":
            actual_write=job_history._write_history
            def fail(*_):raise OSError("Synthetic history write failure")
            job_history._write_history=fail
            try:return actual_append(m,row,**kw)
            finally:job_history._write_history=actual_write;write_done.set()
        result=actual_append(m,row,**kw);saved.append(result);mark("history-append-returned",id=result["id"]);write_done.set()
        if scenario in {"late","clear-after"} and not allow_receipt.wait(15):raise AssertionError("receipt timeout")
        return result
    job_history.append_history=gated_append;job_history.install_history_policy(module)
    task_center.extras._show_job_details=lambda *_args,**_kw:opened.append("unexpected")
    app=FixtureWindow();app.report_callback_exception=lambda *e:errors.append(str(e[1]));app.tk.createcommand("bgerror",lambda s:errors.append(str(s)))
    prev_hook=threading.excepthook;threading.excepthook=lambda e:errors.append(str(e.exc_value))
    def step():
        while True:
            try:fn,args=app.posts.get_nowait()
            except queue.Empty:break
            fn(*args)
        app.update()
    def settle(t=.1):
        end=time.monotonic()+t
        while time.monotonic()<end:step();time.sleep(.007)
    def wait(event,t=5):
        end=time.monotonic()+t
        while not event.is_set() and time.monotonic()<end:step();time.sleep(.007)
        return event.is_set()
    app.start_job();old_run=task_ui_run(app,A);require("native_admission_has_token",old_run is not None)
    def open_dialog():
        task_center._show_task_center(app,module);d=app._task_center_window;d.geometry(a.geometry+"+10+10");settle(.25)
        return d,next(w for w in walk(d) if isinstance(w,ttk.Treeview)),next(w for w in walk(d) if isinstance(w,tk.Text))
    dialog,tree,detail=open_dialog()
    inp=runpy.run_path(str(ROOT/"scripts"/"test-native-media-library-stable-filters.py"))["Input"]()
    def chosen():return list(tree.selection())
    def rows():return [{"iid":i,"values":list(tree.item(i,"values")),"bbox":list(tree.bbox(i))} for i in tree.get_children()]
    def snapshot(name):
        obs[name]={"ms":round((time.monotonic()-t0)*1000,1),"rows":rows(),"selected":chosen(),"focus":tree.focus(),
                   "history_ids":history_ids(),"detail":detail.get("1.0","end-1c"),"slot":app._galaxy_worker_in_flight,
                   "actual_focus":str(dialog.focus_get()),"yview":list(tree.yview()),
                   "state":app.bridge_status()["state"]}
        ImageGrab.grab().save(a.screens/(name+".png"))
    def click_row(index,ctrl=False):
        i=tree.get_children()[index];tree.see(i);settle(.03);x,y,w,h=tree.bbox(i)
        px=tree.winfo_rootx()+x+12;py=tree.winfo_rooty()+y+h//2
        require("actual_row_hit_"+str(index),tree.identify_row(py-tree.winfo_rooty())==i and tree.winfo_containing(px,py)==tree)
        if ctrl:
            key=inp.x11.XKeysymToKeycode(inp.d,inp.x11.XStringToKeysym(b"Control_L"))
            inp.xtst.XTestFakeKeyEvent(inp.d,key,1,0);inp.x11.XSync(inp.d,0)
        inp.click(px,py);settle(.08)
        if ctrl:inp.xtst.XTestFakeKeyEvent(inp.d,key,0,0);inp.x11.XSync(inp.d,0)
        return i
    def wheel():
        inp.xtst.XTestFakeMotionEvent(inp.d,-1,tree.winfo_rootx()+20,tree.winfo_rooty()+tree.winfo_height()//2,0)
        inp.xtst.XTestFakeButtonEvent(inp.d,5,1,0);inp.xtst.XTestFakeButtonEvent(inp.d,5,0,0);inp.x11.XSync(inp.d,0);settle(.06)
    def choose_filter():
        c=next(w for w in walk(dialog) if isinstance(w,ttk.Combobox));inp.click(c.winfo_rootx()+c.winfo_width()-9,c.winfo_rooty()+c.winfo_height()//2);settle(.06)
        popup=str(c.tk.call("ttk::combobox::PopdownWindow",str(c)))
        def paths(p):
            for child in c.tk.splitlist(c.tk.call("winfo","children",p)):yield str(child);yield from paths(child)
        lb=next(v for v in paths(popup) if str(c.tk.call("winfo","class",v))=="Listbox")
        index=tuple(c["values"]).index("完成");c.tk.call(lb,"see",index);settle(.03)
        x,y,w,h=map(int,c.tk.splitlist(c.tk.call(lb,"bbox",index)))
        inp.click(int(c.tk.call("winfo","rootx",lb))+x+w//2,int(c.tk.call("winfo","rooty",lb))+y+h//2);settle(.08)
        require("actual_filter_changed",c.get()=="完成")
    try:
        require("initial_same_title_active_and_history",[v["values"][0] for v in rows()[:2]]==["进行中","完成"] and [v["values"][4] for v in rows()[:2]]==["Download","Download"])
        tree.focus_force();settle(.04);iid=click_row(0);require("actual_single_selection",chosen()==[iid] and tree.focus()==iid)
        if scenario=="multi":
            other=click_row(1,True);require("actual_multi_selection",set(chosen())=={iid,other})
        if scenario=="scroll":
            for _ in range(15):
                if not tree.bbox(iid):break
                wheel()
            require("actual_scroll_offscreen",not tree.bbox(iid) and iid in chosen())
        if scenario in {"focus-before","reselect-before","key-reselect-before","return-before","page-before","control-before"}:
            target=detail if scenario=="control-before" else next(w for w in walk(dialog) if isinstance(w,tk.Entry))
            inp.click(target.winfo_rootx()+target.winfo_width()//2,target.winfo_rooty()+target.winfo_height()//2);settle(.09)
            require("actual_focus_left_tree_but_selection_remains",dialog.focus_get()==target and chosen()==[iid])
            if scenario=="reselect-before":
                require("actual_reselect_same_active",click_row(0)==iid and tree.focus_displayof()==tree and chosen()==[iid])
            elif scenario in {"key-reselect-before","return-before","page-before"}:
                for _ in range(6):
                    if tree.focus_displayof()==tree:break
                    inp.key("Tab");settle(.04)
                require("actual_tab_returns_to_tree_without_reselection",tree.focus_displayof()==tree and chosen()==[iid])
                if scenario=="key-reselect-before":
                    inp.key("Home");settle(.08)
                    require("actual_navigation_reselect_same_active",tree.focus_displayof()==tree and chosen()==[iid])
                elif scenario=="page-before":
                    inp.key("Next");settle(.08)
                    require("actual_page_down_keeps_old_logical_selection",tree.focus_displayof()==tree and chosen()==[iid])
                    inp.key("Prior");settle(.08)
                    require("actual_page_up_keeps_old_logical_selection",tree.focus_displayof()==tree and chosen()==[iid])
        elif scenario=="blank-before":
            px=tree.winfo_rootx()+20;py=tree.winfo_rooty()+tree.winfo_height()-20
            require("actual_preterminal_blank_hit",not tree.identify_row(py-tree.winfo_rooty()) and tree.winfo_containing(px,py)==tree)
            inp.click(px,py);settle(.09)
            check("blank_click_retains_original_logical_selection",chosen()==[iid])
        elif scenario=="leave-before":
            other=tk.Toplevel(app);other.geometry("200x70+1140+20");entry=tk.Entry(other);entry.pack(fill="both",expand=True)
            settle(.08);entry.focus_force();settle(.05);inp.click(entry.winfo_rootx()+20,entry.winfo_rooty()+10);settle(.08)
            require("actual_other_window_focus_keeps_original_selection",app.focus_get()==entry and chosen()==[iid])
        snapshot("01-before-terminal")
        if scenario=="no-identity":invalidate_task_ui_run(app,old_run)
        if scenario in {"clear-before","clear-reselect-before"}:
            check("actual_clear_while_A_still_selected",job_history.clear_history(module)==len(initial_ids));settle(.83)
            require("old_active_selection_survives_clear",chosen()==[iid])
            if scenario=="clear-reselect-before":
                require("actual_reselect_after_clear",click_row(0)==iid and chosen()==[iid])
        finish_a.set()
        if scenario in {"paused","disabled"}:
            end=time.monotonic()+4
            while app._galaxy_worker_in_flight and not app.started_b and time.monotonic()<end:step();time.sleep(.01)
            settle(.9)
            check("no_eligible_append",not append_entered.is_set() and history_ids()==initial_ids)
            check("no_receipt_selection",task_ui_terminal(app,old_run.token) is None and not chosen());snapshot("02-no-history")
        else:
            require("real_append_wrapper_reached",wait(append_entered))
            require("gap_native_slot_owned_old_records_only",not app.running and app._galaxy_worker_in_flight and history_ids()==([] if scenario in {"clear-before","clear-reselect-before"} else initial_ids))
            if scenario in {"fast","global-stale","disabled-stale"}:
                allow_append.set();require("fast_append_before_timer",write_done.wait(1))
                end=time.monotonic()+.3
                while app.posts.empty() and time.monotonic()<end:time.sleep(.002)
                step();require("old_details_before_sync_refresh",chosen()==[iid] and rows()[0]["values"][0]=="进行中")
                label={"global-stale":"完成后暂停","disabled-stale":"移到顶部"}.get(scenario,"任务详情")
                b=next(w for w in walk(dialog) if isinstance(w,tk.Button) and w.cget("text")==label)
                require("actual_stale_button_expected_state",(str(b.cget("state"))=="disabled")==(scenario=="disabled-stale"))
                cmd=str(b.cget("command"));entered=[]
                def clicked():entered.append(1);b.tk.call(cmd)
                b.configure(command=clicked);inp.click(b.winfo_rootx()+b.winfo_width()//2,b.winfo_rooty()+b.winfo_height()//2);settle(.14)
                check("stale_button_reached_rejected",(bool(entered)==(scenario!="disabled-stale")) and not opened)
            else:
                settle(1.68);snapshot("02-gap-two-ticks")
                check("no_fake_active_in_gap",all(v["values"][0]!="进行中" for v in rows()))
                if scenario!="multi":check("gap_has_no_old_selection",not chosen())
                b=next(w for w in walk(dialog) if isinstance(w,tk.Button) and w.cget("text")=="任务详情")
                check("gap_details_disabled",str(b.cget("state"))=="disabled")
                if scenario=="user-select":
                    old=click_row(0);require("actual_other_history_clicked",chosen()==[old])
                elif scenario=="empty-click":
                    px=tree.winfo_rootx()+20;py=tree.winfo_rooty()+tree.winfo_height()-20
                    require("real_blank_hit",not tree.identify_row(py-tree.winfo_rooty()) and tree.winfo_containing(px,py)==tree)
                    inp.click(px,py);settle(.08)
                elif scenario=="key-cancel":
                    tree.focus_force();settle(.03);inp.key("Home");settle(.08)
                elif scenario=="scroll-pending":
                    wheel()
                elif scenario=="search":
                    s=next(w for w in walk(dialog) if isinstance(w,tk.Entry));s.focus_force();settle(.03)
                    for key in "download":inp.key(key);settle(.016)
                    require("actual_search_entered",s.get()=="download")
                elif scenario=="filter":choose_filter()
                elif scenario=="clear":
                    check("actual_clear_old_records",job_history.clear_history(module)==len(initial_ids));settle(.83)
                elif scenario=="expiry":settle(5.2)
                elif scenario=="close-reopen":dialog.destroy();settle(.1)
                allow_append.set()
            if scenario in {"late","clear-after"}:
                require("commit_done_receipt_delayed",wait(write_done));settle(.9)
                check("history_visible_before_receipt",history_ids()[0]==saved[0]["id"] and not chosen() and task_ui_terminal(app,old_run.token) is None)
                snapshot("03-committed-but-receipt-delayed")
                if scenario=="clear-after":
                    check("actual_clear_committed_record",job_history.clear_history(module)==len(initial_ids)+1);settle(.85)
                allow_receipt.set()
            end=time.monotonic()+4
            while app._galaxy_worker_in_flight and not app.started_b and time.monotonic()<end:step();time.sleep(.01)
            if scenario=="close-reopen":dialog,tree,detail=open_dialog()
            settle(.9);snapshot("04-after-terminal");receipt=task_ui_terminal(app,old_run.token);ids=history_ids()
            if scenario in {"write-failure","append-none"}:check("failed_write_no_receipt_or_selection",receipt is None and ids==initial_ids and not chosen())
            elif scenario=="duplicate":
                check("duplicate_unchanged_underlying_write",ids[:2]==["fixture-prior","fixture-prior"])
                check("duplicate_id_no_receipt_selection",receipt is None and not chosen())
            elif scenario=="clear-after":check("cleared_commit_no_selection",not ids and not chosen())
            else:
                require("real_append_receives_new_unique_id",len(saved)==1 and saved[0] is not None)
                new_id=saved[0]["id"];check("new_exact_id_persisted",ids[0]==new_id and new_id not in initial_ids)
                if scenario=="no-identity":check("unknown_identity_no_receipt",receipt is None)
                else:check("receipt_exact_run_id_and_state",receipt is not None and receipt.token is old_run.token and receipt.history_id==new_id and receipt.state==saved[0]["state"])
                fid=dialog._task_center_get_filter_id();query=next(w for w in walk(dialog) if isinstance(w,tk.Entry)).get().strip().lower()
                visible=[r for r in task_center._task_rows(app,module) if task_center._matches_filter(r,fid,query)]
                require("displayed_count_matches_live_model",len(visible)==len(tree.get_children()))
                pairs=list(zip(tree.get_children(),visible))
                exact=[i for i,r in pairs if (r.get("item") or {}).get("id")==new_id]
                old=[i for i,r in pairs if (r.get("item") or {}).get("id")=="fixture-prior"]
                current=[i for i,r in pairs if r["kind"]=="active"]
                check("never_select_new_same_title_active",not set(current).intersection(chosen()))
                if scenario in {"normal","same-object","fast","late","reselect-before","key-reselect-before","clear-reselect-before","failed-terminal","cancelled-terminal"}:
                    check("follow_exact_new_history_selection_focus",len(exact)==1 and chosen()==exact and tree.focus()==exact[0])
                    check("never_select_old_same_title_history",not set(old).intersection(chosen()))
                elif scenario in {"user-select","multi"}:check("explicit_old_selection_preserved",len(old)==1 and chosen()==old)
                elif scenario=="key-cancel":check("actual_key_prevents_delayed_follow",not set(exact).intersection(chosen()))
                else:check("invalidated_intent_not_followed",not chosen())
                if scenario in {"focus-before","control-before","leave-before"}:
                    check("actual_other_focus_not_stolen",str(dialog.focus_get())==obs["01-before-terminal"]["actual_focus"])
                    check("viewport_not_unasked_moved",list(tree.yview())==obs["01-before-terminal"]["yview"])
                if app.started_b:
                    new=task_ui_run(app,B)
                    check("distinct_new_run_token",new is not None and new.token is not old_run.token)
            check("no_real_action_invoked",not opened)
        check("no_callback_or_worker_error",not errors)
    except BaseException as exc:checks["unhandled_exception"]=False;errors.append(repr(exc))
    finally:
        finish_a.set();finish_b.set();allow_append.set();allow_receipt.set();settle(.25);threading.excepthook=prev_hook
        inp.close();app.destroy()
        def git(*args):return subprocess.check_output(["git","-C",str(ROOT),*args],text=True).strip()
        report={"commit":git("rev-parse","HEAD"),"tree":git("rev-parse","HEAD^{tree}"),"scenario":scenario,
                "product_blobs":{n:git("hash-object",str(ROOT/"local-engine"/n)) for n in ("desktop_task_identity.py","job_history.py","task_center.py")},
                "checks":checks,"observations":obs,"events":events,"errors":errors,"geometry":a.geometry,"scale":a.tk_scale,"appearance":a.appearance,
                "passed":bool(checks) and all(checks.values()) and not errors}
        (a.screens/"report.json").write_text(json.dumps(report,ensure_ascii=False,indent=2));print(json.dumps({"checks":checks,"errors":errors},ensure_ascii=False))
    return 0 if report["passed"] else 1

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--geometry",required=True);p.add_argument("--tk-scale",type=float,required=True)
    p.add_argument("--appearance",choices=("light","dark"),required=True);p.add_argument("--screens",type=Path,required=True)
    p.add_argument("--scenario",choices=("normal","fast","global-stale","disabled-stale","same-object","late","duplicate","write-failure","append-none","disabled","paused","clear","clear-before","clear-reselect-before","clear-after","user-select","empty-click","key-cancel","focus-before","control-before","blank-before","leave-before","reselect-before","key-reselect-before","return-before","page-before","search","filter","multi","scroll","scroll-pending","close-reopen","expiry","no-identity","failed-terminal","cancelled-terminal"),default="normal")
    raise SystemExit(run(p.parse_args()))
