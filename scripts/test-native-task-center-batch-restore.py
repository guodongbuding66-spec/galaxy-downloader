"""Isolated real Tk/XTest benchmark of multiselection restoration, no real tasks.
Physical input, native callbacks and Tk mainloop. History 300 uses actual load;
1000/3000 bypass history capacity only as synthetic presentation pressure.
"""
from __future__ import annotations

import argparse
import ctypes
from ctypes.util import find_library
import json
import os
from pathlib import Path
import statistics
import subprocess
import sys
import tempfile
import threading
import time
import tkinter as tk
from tkinter import ttk
from types import SimpleNamespace


def parse():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--source",type=Path,required=True,help="Read-only checkout to import")
    p.add_argument("--expect-commit",required=True)
    p.add_argument("--rows",type=int,choices=(300,1000,3000),required=True)
    p.add_argument("--rounds",type=int,choices=(3,),default=3)
    p.add_argument("--appearance",choices=("light","dark"),default="light")
    p.add_argument("--geometry",default="1120x720")
    p.add_argument("--tk-scale",type=float,default=1.3333)
    p.add_argument("--output",type=Path,required=True)
    p.add_argument("--screenshots",action="store_true",help="Only two screenshots outside measured interval")
    p.add_argument("--require-batched",action="store_true",
                   help="Deterministic event-count gate; no absolute wall-time threshold")
    p.add_argument("--timeout-ms",type=int,default=20000,help="Per-step timeout; not a performance threshold")
    return p.parse_args()


class Input:
    def __init__(self):
        self.x11=ctypes.CDLL(find_library("X11") or "libX11.so.6")
        self.xtst=ctypes.CDLL(find_library("Xtst") or "libXtst.so.6")
        self.x11.XOpenDisplay.argtypes=[ctypes.c_char_p];self.x11.XOpenDisplay.restype=ctypes.c_void_p
        self.x11.XKeysymToKeycode.argtypes=[ctypes.c_void_p,ctypes.c_ulong];self.x11.XKeysymToKeycode.restype=ctypes.c_uint
        self.x11.XStringToKeysym.argtypes=[ctypes.c_char_p];self.x11.XStringToKeysym.restype=ctypes.c_ulong
        self.x11.XSync.argtypes=[ctypes.c_void_p,ctypes.c_int];self.x11.XCloseDisplay.argtypes=[ctypes.c_void_p]
        self.xtst.XTestFakeMotionEvent.argtypes=[ctypes.c_void_p,ctypes.c_int,ctypes.c_int,ctypes.c_int,ctypes.c_ulong]
        self.xtst.XTestFakeButtonEvent.argtypes=[ctypes.c_void_p,ctypes.c_uint,ctypes.c_int,ctypes.c_ulong]
        self.xtst.XTestFakeKeyEvent.argtypes=[ctypes.c_void_p,ctypes.c_uint,ctypes.c_int,ctypes.c_ulong]
        self.d=self.x11.XOpenDisplay(None)
        if not self.d:raise RuntimeError("No X11 display; use isolated Xvfb")
    def click(self,x,y):
        self.xtst.XTestFakeMotionEvent(self.d,-1,x,y,0)
        self.xtst.XTestFakeButtonEvent(self.d,1,1,0);self.xtst.XTestFakeButtonEvent(self.d,1,0,0)
        self.x11.XSync(self.d,0)
    def ctrl_a(self):
        ctrl=self.x11.XKeysymToKeycode(self.d,self.x11.XStringToKeysym(b"Control_L"))
        key=self.x11.XKeysymToKeycode(self.d,self.x11.XStringToKeysym(b"a"))
        assert ctrl and key
        self.xtst.XTestFakeKeyEvent(self.d,ctrl,1,0)
        self.xtst.XTestFakeKeyEvent(self.d,key,1,0);self.xtst.XTestFakeKeyEvent(self.d,key,0,0)
        self.xtst.XTestFakeKeyEvent(self.d,ctrl,0,0);self.x11.XSync(self.d,0)
    def close(self):self.x11.XCloseDisplay(self.d)


def rss_mib():
    try:
        return int(Path("/proc/self/statm").read_text().split()[1])*os.sysconf("SC_PAGE_SIZE")/1048576
    except (OSError,ValueError,IndexError):
        return None


def run(a):
    a.source=a.source.resolve()
    def git(*args):return subprocess.check_output(["git","-C",str(a.source),*args],text=True).strip()
    commit=git("rev-parse","HEAD");tree_id=git("rev-parse","HEAD^{tree}")
    if commit != a.expect_commit:
        raise RuntimeError(f"Wrong source: expected {a.expect_commit}, got {commit}")
    source_status=git("status","--porcelain")
    if source_status:
        raise RuntimeError("Require an exact clean source tree")
    a.output.mkdir(parents=True,exist_ok=False)
    sys.path[:0]=[str(a.source/"local-engine"),str(a.source/"scripts")]
    from native_test_runtime import isolated_runtime, task_center_model_values
    temp=tempfile.TemporaryDirectory(prefix="galaxy-select-perf-")
    root=Path(temp.name)/"runtime"
    os.environ.update(isolated_runtime(root))
    from desktop_appearance import save_mode
    save_mode(a.appearance)
    import job_history, task_center, desktop_ui as ui
    from workspace_policy import save_workspace_preferences
    assert Path(task_center.__file__).resolve().is_relative_to(a.source)
    assert Path(job_history.__file__).resolve().is_relative_to(a.source)
    def deny_network(event,_args):
        if event in {"socket.connect","socket.getaddrinfo","socket.gethostbyname","socket.bind"}:
            raise AssertionError("This synthetic benchmark must never open Python network sockets")
    sys.addaudithook(deny_network)
    (root/"downloads").mkdir()
    module=SimpleNamespace(APP_NAME="Galaxy Local Engine",app_dir=lambda:root,state_dir=lambda:root/"state",
                           default_download_dir=lambda:root/"downloads")
    save_workspace_preferences(module,{"historyLimit":300,"historyEnabled":True})
    n=a.rows;pressure=n>300
    def record(i,state=None,identity=None):
        return {"id":identity or f"fixture-{i:06}","state":state or ("failed" if i%2==0 else "completed"),
                "label":f"Synthetic fixture {i:06}","videoQuality":"1080p",
                "finishedAt":"2026-12-27T00:00:00Z","sourceUrl":"","filePath":"","detail":"Synthetic UI only"}
    raw=[record(i) for i in range(n)]
    def clean_rows(items):
        result=[job_history._clean_item(module,item) for item in items]
        assert all(result)
        return result
    presentation=clean_rows(raw)
    if pressure:
        # Keep the actual task-center history row projection, signatures, native
        # table and selection. Only bypass product retention for pressure.
        task_center.load_history=lambda *_args: presentation
    else:
        # Actual production load_history/clean_item on self-authored state.
        # Set up via real history write outside all measured intervals.
        job_history._write_history(module,presentation)
    class Fixture(tk.Tk):
        def __init__(self):
            super().__init__()
            self.tk.call("tk","scaling",a.tk_scale)
            self.title("Synthetic task-center benchmark; no live engine")
            self.geometry("1x1+0+0")
            self.configure(bg=ui.BG)
            self.job=None;self.running=False;self.pending_jobs=[];self.queue_paused=False
    app=Fixture()
    inp=Input()
    errors=[];checks={};samples=[];heartbeats=[];selection_events=[]
    status={"done":False,"case":"setup","round":0}
    def fail(exc):
        errors.append(repr(exc));status["done"]=True
        try:app.quit()
        except tk.TclError:pass
    def guard(fn):
        def call(*args):
            if status["done"]:return
            try:return fn(*args)
            except BaseException as exc:fail(exc)
        return call
    def require(name,truth):
        checks[f"{status['round']}/{status['case']}/{name}"]=bool(truth)
        if not truth:raise AssertionError(f"{status['round']}/{status['case']}/{name}")
    def schedule(ms,fn):app.after(ms,guard(fn))
    app.report_callback_exception=lambda *e:fail(e[1])
    app.tk.createcommand("bgerror",lambda s:fail(RuntimeError(s)))
    t_start=time.perf_counter()
    rss_before=rss_mib()
    task_center._show_task_center(app,module)
    dialog=app._task_center_window;dialog.geometry(a.geometry+"+10+10")
    def widgets(w):
        for child in w.winfo_children():
            yield child
            yield from widgets(child)
    tree=next(w for w in widgets(dialog) if isinstance(w,ttk.Treeview))
    combo=next(w for w in widgets(dialog) if isinstance(w,ttk.Combobox))
    def selection_observer(_event=None):
        # Do not query selection here: that would add O(N) to each callback.
        selection_events.append(time.perf_counter())
    tree.bind("<<TreeviewSelect>>",selection_observer,add="+")
    def heartbeat():
        heartbeats.append(time.perf_counter())
        if not status["done"]:schedule(16,heartbeat)
    schedule(16,heartbeat)
    def expected_items(filter_state=""):
        return [item for item in raw if not filter_state or item["state"]==filter_state]
    def model_rows(filter_state=""):
        return [row for row in task_center._task_rows(app,module) if task_center._matches_filter(row,filter_state,"")]
    def identities_for_iids(rows):
        return {str(index):task_center._row_identity(row) for index,row in enumerate(rows)}
    def focus_identity(rows):
        return identities_for_iids(rows).get(tree.focus())
    def selected_identities(rows):
        mapping=identities_for_iids(rows)
        return {mapping[iid] for iid in tree.selection()}
    def id_counts(rows):
        from collections import Counter
        return Counter(task_center._row_identity(row) for row in rows)
    def verify_view(filter_state,want_ids,want_focus,*,expected_count=None):
        # Entire ordered model and every actual visible tree row checked
        # outside the measured interval. Numeric IIDs are mapped only after
        # checking exact projection, order and independent fixture identity.
        rows=model_rows(filter_state);expected=expected_items(filter_state)
        require("model_count_matches_fixture",len(rows)==len(expected))
        require("model_ids_match_fixture_order",
                [str((r.get("item") or {}).get("id")) for r in rows]==[item["id"] for item in expected])
        children=tuple(tree.get_children())
        require("actual_tree_iid_count_order",children==tuple(str(i) for i in range(len(rows))))
        for iid,row in zip(children,rows):
            vals=task_center_model_values(tree,iid)
            full=task_center._tree_values(row,short_time=False)
            short=task_center._tree_values(row,short_time=True)
            if vals not in (full,short):
                raise AssertionError(f"Canonical actual row differs from model at iid {iid}")
        require("every_actual_projection_matches",True)
        actual=selected_identities(rows)
        require("exact_selected_identities",actual==want_ids)
        if expected_count is not None:require("actual_selection_cardinality",len(tree.selection())==expected_count)
        require("logical_focus_identity",focus_identity(rows)==want_focus)
        if want_focus is not None:
            require("intended_focus_row_visible",bool(tree.bbox(tree.focus())))
        return rows
    def gentle_done():
        if status["done"]:return
        status["done"]=True;app.quit()
    def shot(name):
        if a.screenshots:
            from PIL import ImageGrab
            ImageGrab.grab().save(a.output/(name+".png"))
    def measure(name,dispatch,predicate,finish,*,kind="interaction"):
        status["case"]=name
        begin=time.perf_counter();cpu=time.process_time()
        event_index=len(selection_events)
        prior_heartbeat=heartbeats[-1] if heartbeats else begin
        hb_index=len(heartbeats)
        dispatch()
        deadline=begin+a.timeout_ms/1000
        probe_cpu_ms=0.0
        probe_calls=0
        def probe():
            nonlocal probe_cpu_ms, probe_calls
            p0=time.process_time()
            result=predicate()
            probe_cpu_ms+=(time.process_time()-p0)*1000
            probe_calls+=1
            return result
        def await_idle():
            # An idle barrier only reports after the real event queue drains.
            # Polling checks count/first row, not O(N) identity validation.
            now=time.perf_counter()
            if now>=deadline:raise TimeoutError(f"Timed out waiting for {name}")
            if not probe():
                schedule(5 if kind=="interaction" else 20,lambda:app.after_idle(guard(await_idle)))
                return
            app.after_idle(guard(finalize))
        def finalize():
            # Follow one more idle barrier so all native selection events
            # generated by a rebuild are included before stopping the clock.
            if not probe():
                schedule(5,lambda:app.after_idle(guard(await_idle)));return
            end=time.perf_counter()
            times=[prior_heartbeat,*heartbeats[hb_index:],end]
            gaps=[max(0,(right-left)*1000) for left,right in zip(times,times[1:])]
            sample={"round":status["round"],"name":name,"kind":kind,"elapsed_ms":(end-begin)*1000,
                    "python_cpu_ms":(time.process_time()-cpu)*1000,
                    "harness_probe_cpu_ms":probe_cpu_ms,"harness_probe_calls":probe_calls,
                    "tree_select_events":len(selection_events)-event_index,
                    "heartbeat_max_gap_ms":max(gaps,default=0),
                    "heartbeat_max_delay_over_16_ms":max(0,max(gaps,default=0)-16),
                    "heartbeat_samples":len(heartbeats)-hb_index,"rss_mib":rss_mib(),
                    "visible_count":len(tree.get_children()),"selected_count":len(tree.selection()),
                    "focus_iid":tree.focus()}
            samples.append(sample)
            if a.require_batched:
                # Real Tk emits one event for selection deletion and at
                # most one for a single batch set (Ctrl+A emits one).
                # Keep checking exact identities even if this gate fails.
                checks[f"{status['round']}/{name}/native_select_events_at_most_two"] = sample["tree_select_events"] <= 2
            # Validation and screenshots are deliberately after the stopwatch.
            finish(sample)
        app.after_idle(guard(await_idle))
    def quick(count,selected,filter_label,first_label=None):
        children=tree.get_children()
        if len(children)!=count or len(tree.selection())!=selected or combo.get()!=filter_label:
            return False
        return first_label is None or (bool(children) and str(task_center_model_values(tree,children[0])[4])==first_label)
    def hit_tree(index,after):
        status["case"]="pointer_anchor"
        iid=tree.get_children()[index];tree.see(iid);tree.focus_force()
        def click():
            b=tree.bbox(iid)
            require("adequate_actual_row_bbox",bool(b))
            x,y,w,h=b;px=tree.winfo_rootx()+min(12,w-2);py=tree.winfo_rooty()+y+h//2
            require("real_pointer_hit",tree.identify_row(py-tree.winfo_rooty())==iid and tree.winfo_containing(px,py)==tree)
            inp.click(px,py)
            schedule(70,lambda:after(iid))
        schedule(50,click)
    def popup_paths(widget,path):
        for child in widget.tk.splitlist(widget.tk.call("winfo","children",path)):
            yield str(child);yield from popup_paths(widget,child)
    def open_filter_popup(label,ready):
        # Only final real popdown item click is measured (opening separate).
        x=combo.winfo_rootx()+combo.winfo_width()-9;y=combo.winfo_rooty()+combo.winfo_height()//2
        inp.click(x,y)
        def find():
            pop=str(combo.tk.call("ttk::combobox::PopdownWindow",str(combo)))
            if not bool(int(combo.tk.call("winfo","ismapped",pop))):
                schedule(10,find);return
            lb=next(child for child in popup_paths(combo,pop)
                    if str(combo.tk.call("winfo","class",child))=="Listbox")
            index=tuple(combo["values"]).index(label)
            combo.tk.call(lb,"see",index)
            def coords():
                x,y,w,h=map(int,combo.tk.splitlist(combo.tk.call(lb,"bbox",index)))
                px=int(combo.tk.call("winfo","rootx",lb))+x+w//2
                py=int(combo.tk.call("winfo","rooty",lb))+y+h//2
                ready(lambda:inp.click(px,py))
            schedule(30,coords)
        schedule(60,find)
    def bulk_select(name,focus_key,done):
        anticipated=model_rows()
        want={task_center._row_identity(row) for row in anticipated}
        tree.focus_force()
        def after_focus():
            measure(name,inp.ctrl_a,lambda:quick(n,n,"全部"),
                    lambda _: (verify_view("",want,focus_key,expected_count=n),done(want)))
        schedule(60,after_focus)
    def filter_half(all_selected,focus_key):
        target=model_rows("failed")
        before_counts=id_counts(model_rows());new_counts=id_counts(target)
        survivors={key for key in all_selected if before_counts[key]==1 and new_counts[key]==1}
        def ready(dispatch):
            measure("filter_half_after_ctrl_a",dispatch,lambda:quick(len(target),len(survivors),"失败"),
                    lambda _: (verify_view("failed",survivors,focus_key,expected_count=len(survivors)),
                               shot("01-filtered-multiselect") if status["round"]==1 else None,
                               schedule(100,lambda:return_all(survivors,focus_key))))
        open_filter_popup("失败",ready)
    def return_all(survivors,focus_key):
        def ready(dispatch):
            measure("return_all_without_reselecting_hidden",dispatch,lambda:quick(n,len(survivors),"全部"),
                    lambda _: (verify_view("",survivors,focus_key,expected_count=len(survivors)),
                               schedule(100,lambda:bulk_select("ctrl_a_before_auto_refresh",focus_key,
                                                             lambda ids:auto_refresh(ids,focus_key)))))
        open_filter_popup("全部",ready)
    def auto_refresh(previous_selected,focus_key):
        # User-selected all; new synthetic history record causes key-order
        # rebuild; last old row is evicted to keep the same count.
        new=record(n+status["round"],state="completed")
        old_counts=id_counts(model_rows())
        raw.insert(0,new);raw.pop()
        prepared=clean_rows(raw)
        present_ids={item["id"] for item in raw}
        want={key for key in previous_selected if key[2] in present_ids and old_counts[key]==1}
        publication_ms=[0.0];write_done=threading.Event();write_errors=[]
        def publish():
            if pressure:
                presentation[:]=prepared;write_done.set()
            else:
                # Real history append/write on an isolated fixture writer
                # thread, as normal history finalization occurs off Tk.
                # No actual task worker or network is constructed.
                def writer():
                    start=time.perf_counter()
                    try:
                        saved=job_history.append_history(module,new)
                        if not saved or saved["id"]!=new["id"]:raise RuntimeError("Synthetic history append failed")
                    except BaseException as exc:write_errors.append(exc)
                    finally:
                        publication_ms[0]=(time.perf_counter()-start)*1000
                        write_done.set()
                threading.Thread(target=writer,daemon=True).start()
        def published_and_visible():
            if write_errors:raise write_errors[0]
            return write_done.is_set() and quick(n,n-1,"全部",first_label=new["label"])
        def finished(sample):
            sample["fixture_publication_ms"]=publication_ms[0]
            verify_view("",want,focus_key,expected_count=len(want))
            if status["round"]==a.rounds:shot("02-auto-rebuilt-multiselect")
            schedule(150,next_round)
        # Finish all synthetic preprocessing and allow heartbeats to recover
        # before measuring. Never charge an artificial O(N) fixture build to
        # the product's mainloop-block interval.
        schedule(100,lambda:measure("auto_refresh_one_new_history_same_count",publish,
                                    published_and_visible,finished,kind="poll"))
    def next_round():
        if status["round"]>=a.rounds:
            schedule(100,gentle_done);return
        status["round"]+=1
        # Pick an actual failed row in the middle so identity and viewport
        # continuity can be checked through both filter transitions.
        index=next(i for i in range(n//2,n) if raw[i]["state"]=="failed")
        def anchored(iid):
            expected=model_rows();focus_key=task_center._row_identity(expected[index])
            require("actual_pointer_single_selected",tree.selection()==(iid,) and tree.focus()==iid)
            bulk_select("ctrl_a_initial",focus_key,lambda ids:schedule(100,lambda:filter_half(ids,focus_key)))
        hit_tree(index,anchored)
    def begin():
        require("initial_rows",len(tree.get_children())==n)
        status["initial_open_ms"]=(time.perf_counter()-t_start)*1000
        status["rss_before_mib"]=rss_before;status["rss_open_mib"]=rss_mib()
        next_round()
    schedule(350,begin) # unmeasured layout stabilization; open_ms includes this explicit settle
    # A watchdog for setup/popdown failures; each measured operation has
    # its own timeout as well. No indefinite waits.
    schedule((a.timeout_ms*5+3000)*a.rounds,lambda:fail(TimeoutError("Benchmark watchdog")))
    try:app.mainloop()
    finally:
        inp.close();app.destroy();temp.cleanup()
    if len(samples)!=a.rounds*5:
        errors.append(f"Expected {a.rounds*5} samples, received {len(samples)}")
    summary={}
    for name in sorted({s["name"] for s in samples}):
        entries=[s for s in samples if s["name"]==name]
        summary[name]={key:{"median":statistics.median([s[key] for s in entries]),
                            "max":max(s[key] for s in entries)}
                       for key in ("elapsed_ms","python_cpu_ms","tree_select_events","heartbeat_max_gap_ms",
                                   "heartbeat_max_delay_over_16_ms","harness_probe_cpu_ms")}
    final={"commit":commit,"tree":tree_id,"product_blob":git("rev-parse","HEAD:local-engine/task_center.py"),
           "rows":n,"mode":"synthetic presentation pressure, exceeds history retention" if pressure
           else "300 self-authored records, actual history loader; legal history setting",
           "geometry":a.geometry,"tk_scale":a.tk_scale,"appearance":a.appearance,"rounds":a.rounds,
           "deterministic_event_limit":2 if a.require_batched else None,
           "measurement_notes":"Real native Tk mainloop, XTest actual click/Ctrl+A; first corrected-state double-idle completion. "
           "Heartbeat max inter-callback includes any mainloop stall, not physical screen frame; auto refresh latency includes 750ms poll. "
           "Full identity/order validation is after timing; fixture publication uses own writer or in-memory list; no actual engine/provider/history-button hook.",
           "checks":checks,"errors":errors,"samples":samples,"summary":summary,"startup":status,
           "source_clean_unchanged":git("status","--porcelain")==source_status,
           "passed":len(samples)==a.rounds*5 and all(checks.values()) and not errors}
    (a.output/"report.json").write_text(json.dumps(final,ensure_ascii=False,indent=2))
    print(json.dumps({"rows":n,"passed":final["passed"],"errors":errors,"summary":summary},ensure_ascii=False))
    return 0 if final["passed"] else 1


if __name__=="__main__":raise SystemExit(run(parse()))
