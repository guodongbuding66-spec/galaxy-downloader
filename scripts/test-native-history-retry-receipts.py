"""R121 test-only actual Tk historical retry receipt ownership audit.

Uses real EngineWindow/Task Center and real paused JobScheduler. All history
records and URLs are owned synthetic; original queue submission is called.
Private UI path version: observe real parser and exact _tk_handoff on_final;
only the actual final callback's delivery is held (or real claimed enqueue
is gated for the 504 case). No downloader/remote connection, no production source change.
Run on a real X11/Xvfb display with the required Tk and XTest dependencies.
"""
from __future__ import annotations
import argparse,hashlib,json,os,runpy,subprocess,sys,tempfile,threading,time,traceback
from pathlib import Path
from unittest.mock import patch

CASES=("same-standard","cross-smart-standard","sidebar-reopen","different-id-same-url",
       "legacy-component","definite-reject-then-retry","claimed-timeout-late-ack")
EXTRA_CASES=("unclaimed-timeout-no-late-admission",)
MAIN_DETAIL="Owned R121 unrelated main task detail"
FILES=("desktop_manager.py","task_center.py","desktop_hooks.py","job_queue.py","job_scheduler.py",
       "job_history.py","failure_policy.py","entrypoint.py","desktop_ui.py","_desktop_ui_impl.py",
       "desktop_task_identity.py","desktop_native_v17.py","desktop_preview_handoff.py","bridge_submission_policy.py","recovery_policy.py")
TITLES={"A":"Owned retry history A","B":"Owned retry history B"}
IDS={"A":"owned-r121-history-a","B":"owned-r121-history-b"}
# Two different histories deliberately share an identical safe synthetic URL.
OWNED_URL="https://owned-r121.invalid/same-owned-source"
FILL_URL="https://owned-r121.invalid/owned-queue-filler"

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--source",type=Path,required=True)
    p.add_argument("--expect-commit",required=True);p.add_argument("--expect-tree",required=True)
    p.add_argument("--out",type=Path,required=True);p.add_argument("--geometry",default="1120x720")
    p.add_argument("--tk-scale",type=float,default=1.333);p.add_argument("--theme",choices=("light","dark"),default="light")
    p.add_argument("--case",action="append",choices=CASES+EXTRA_CASES);a=p.parse_args()
    source=a.source.resolve();out=a.out.resolve();out.mkdir(parents=True,exist_ok=False)
    def fingerprint():
        c,t=subprocess.check_output(["git","-C",str(source),"rev-parse","HEAD","HEAD^{tree}"],text=True).splitlines()
        return {"commit":c,"tree":t,"clean":not subprocess.check_output(["git","-C",str(source),"diff","HEAD","--",*[f"local-engine/{f}" for f in FILES]]),
                "sha256":{f:hashlib.sha256((source/"local-engine"/f).read_bytes()).hexdigest() for f in FILES}}
    before=fingerprint();assert (before["commit"],before["tree"],before["clean"])==(a.expect_commit,a.expect_tree,True)
    sys.path[:0]=[str(source/"local-engine"),str(source/"scripts")]
    # Imports and actual Tk construction are deliberately only in main().
    import tkinter as tk
    from tkinter import ttk
    from PIL import ImageGrab
    from native_test_runtime import isolated_runtime, task_center_model_values
    checks,errors,unexpected,shots,observations,modals,attempts=[],[],[],[],{},[],[]
    report={"scope":__doc__,"source_before":before,"checks":{},"errors":errors,"unexpectedTransfers":unexpected,
            "screens":shots,"observations":observations,"modals":modals,"attempts":attempts}
    def check(name,ok):
        report["checks"][name]=bool(ok);print("PASS" if ok else "FAIL",name,flush=True)
    with tempfile.TemporaryDirectory(prefix="galaxy-owned-r121-retry-") as temp:
        os.environ.update(isolated_runtime(Path(temp)/"runtime"));os.environ["REDUCE_MOTION"]="1"
        from desktop_appearance import save_mode
        save_mode(a.theme)
        real_tk_init=tk.Tk.__init__
        def scaled(w,*args,**kwargs):
            real_tk_init(w,*args,**kwargs);w.tk.call("tk","scaling",a.tk_scale)
        tk.Tk.__init__=scaled
        import entrypoint,desktop_manager,task_center,job_history,job_queue
        from desktop_hooks import registered_desktop_presenter
        from job_scheduler import media_worker_slot_busy
        from desktop_design_tokens import THEME_MODE
        engine=entrypoint.engine
        app=engine.EngineWindow(None);app.geometry(a.geometry+"+10+10")
        report["physicalScreen"]=[app.winfo_screenwidth(),app.winfo_screenheight()]
        report["actualTkScale"]=float(app.tk.call("tk","scaling"));report["theme"]=THEME_MODE
        assert THEME_MODE==a.theme
        helpers=runpy.run_path(str(source/"scripts/test-native-media-cleanup-batch-ui.py"))
        Pointer,descendants,bounds,fully_visible=(helpers[k] for k in ("Pointer","descendants","bounds","fully_visible"));pointer=Pointer()
        app.report_callback_exception=lambda *e:errors.append(str(e[1]))
        app.tk.createcommand("bgerror",lambda msg:errors.append(str(msg)))
        class ForbiddenTransfer:
            def __init__(self,*_args,**_kwargs):
                unexpected.append("unexpected transfer while actual queue paused");raise AssertionError("No downloader may execute")
        def validate(url):
            assert url in (OWNED_URL,FILL_URL),"only owned synthetic source permitted"
            return url
        def settle(seconds=.07):
            end=time.monotonic()+seconds
            while time.monotonic()<end:app.update();time.sleep(.006)
        def wait(pred,seconds=7):
            end=time.monotonic()+seconds
            while time.monotonic()<end:
                settle(.025)
                if pred():return True
            return bool(pred())
        def shot(label):
            app.update_idletasks();path=out/(label+".png")
            ImageGrab.grab(xdisplay=os.environ["DISPLAY"]).save(path);shots.append(path.name)
        def canvas_of(w):
            p=w.master
            while p is not None and not isinstance(p,tk.Canvas):p=p.master
            return p
        def reach(w):
            # Real wheel exposure, not programmatic focus/invoke. Adapted
            # from the existing physical compact native R120 harness.
            top=w.winfo_toplevel();canvas=canvas_of(w)
            if canvas is not None:canvas.yview_moveto(0);settle(.04)
            for _ in range(90):
                if fully_visible(w,top):
                    x,y,r,b=bounds(w)
                    if (0<=x<r<=app.winfo_screenwidth() and 0<=y<b<=app.winfo_screenheight()
                            and app.winfo_containing((x+r)//2,(y+b)//2) is w):return True
                if canvas is None:break
                x,y=canvas.winfo_rootx(),canvas.winfo_rooty();cw,ch=canvas.winfo_width(),canvas.winfo_height()
                found=None
                for dx in (3,6,9,12,cw-4,cw-8,cw//2):
                    for dy in (ch//2,ch//4,3*ch//4,4,ch-5):
                        px,py=x+dx,y+dy;hit=app.winfo_containing(px,py)
                        if not isinstance(hit,(tk.Frame,tk.Label,ttk.Frame,ttk.Label)):continue
                        node=hit
                        while node is not None and node is not canvas:node=getattr(node,"master",None)
                        if node is canvas:found=(px,py);break
                    if found:break
                if not found:break
                previous=canvas.yview();pointer.xtst.XTestFakeMotionEvent(pointer.d,-1,*found,0)
                pointer.xtst.XTestFakeButtonEvent(pointer.d,5,1,0);pointer.xtst.XTestFakeButtonEvent(pointer.d,5,0,0)
                pointer.x11.XSync(pointer.d,0);settle(.04)
                if canvas.yview()==previous:break
            return False
        def click(w,enabled=True):
            assert reach(w),("actual target unreachable",str(w),str(w.cget("text")))
            if enabled:assert str(w.cget("state"))!="disabled",("unexpected disabled",str(w))
            pointer.click(w);settle(.10)
        def button(d,text,allow_pending=False,allow_hidden=False):
            names={text}
            if allow_pending and text in ("原参数重试","重新下载"):names.add("提交确认中")
            def candidates():
                return [w for w in descendants(d) if isinstance(w,tk.Button) and str(w.cget("text")) in names
                        and (w.winfo_ismapped() or allow_hidden)]
            assert wait(lambda:bool(candidates())),("missing actual retry control",names)
            found=candidates();assert len(found)==1,("ambiguous actual retry control",names)
            return found[0]
        def hidden_disabled_smart(u):
            # A compact surface deliberately hides inapplicable actions. The
            # actual existing widget must still be disabled and excluded from
            # keyboard focus; never invoke or claim a click on a hidden widget.
            return (not u.winfo_ismapped() and not u.winfo_viewable()
                    and str(u.cget("state"))=="disabled" and str(u.cget("takefocus")) in ("0","false"))
        def action_states(d):
            out={}
            for text in ("原参数重试","智能重试"):
                u=button(d,text,allow_pending=True,allow_hidden=(text=="智能重试"))
                mapped=bool(u.winfo_ismapped())
                if not mapped:assert text=="智能重试" and hidden_disabled_smart(u)
                hit=reach(u) if mapped else False
                if text=="原参数重试":assert mapped and hit,"pending status action must remain physically reachable"
                out[text]={"label":str(u.cget("text")),"state":str(u.cget("state")),
                           "mapped":mapped,"viewable":bool(u.winfo_viewable()),"takefocus":str(u.cget("takefocus")),"hitTest":hit}
            return out
        def pending_press(d,text):
            u=button(d,text,allow_pending=True,allow_hidden=(text=="智能重试"))
            if u.winfo_ismapped():
                click(u,enabled=False)
                return
            assert text=="智能重试" and hidden_disabled_smart(u)
            # Prove a real XTest keyboard Tab circuit cannot reach the hidden
            # action. There is no synthetic invoke, fabricated click or claim
            # that an unmapped control was physically clicked.
            tree=next(w for w in descendants(d) if isinstance(w,ttk.Treeview))
            tree.focus_force();settle(.05);assert d.focus_get() is tree
            trace=[str(tree)];returned=False
            for _ in range(40):
                pointer.key("Tab");settle(.04)
                focused=d.focus_get();trace.append(str(focused))
                assert focused is not u,"hidden disabled smart retry acquired real focus"
                if focused is tree:returned=True;break
            assert returned,"actual Tab did not complete an in-dialog circuit"
            report.setdefault("hiddenPendingSmart",[]).append({"case":current_case[0],"mapped":False,
                "physicalClickPossible":False,"state":str(u.cget("state")),"takefocus":str(u.cget("takefocus")),
                "tabCycle":trace,"returned":returned})
        def restored_actions(d):
            result={}
            for name in ("原参数重试","智能重试"):
                u=button(d,name)
                result[name]={"enabled":str(u.cget("state"))!="disabled","hitTest":reach(u),"bounds":bounds(u)}
            report.setdefault("restoredRetryActions",[]).append({"case":current_case[0],"actions":result})
            return all(x["enabled"] and x["hitTest"] for x in result.values())
        def visible_text(d):
            values=[]
            for w in descendants(d):
                if not isinstance(w,(tk.Label,ttk.Label,tk.Button,ttk.Button)) or not w.winfo_viewable():continue
                try:
                    var=str(w.cget("textvariable") or "")
                    values.append(str(w.getvar(var)) if var else str(w.cget("text") or ""))
                except tk.TclError:continue
            return "\n".join(values)
        def visible_receipt(d,messages):
            for w in descendants(d):
                if not isinstance(w,(tk.Label,ttk.Label)) or not w.winfo_viewable():continue
                var=str(w.cget("textvariable") or "")
                label=str(w.getvar(var)) if var else str(w.cget("text") or "")
                if not any(msg in label for msg in messages):continue
                x,y,r,b=bounds(w)
                if (fully_visible(w,d) and 0<=x<r<=app.winfo_screenwidth() and 0<=y<b<=app.winfo_screenheight()
                        and w.winfo_reqwidth()<=w.winfo_width() and w.winfo_reqheight()<=w.winfo_height()):return True
            return False
        def pending_visible(d):
            return visible_receipt(d,("重试提交中，等待确认",))
        def accepted_visible(d):
            return visible_receipt(d,("重试已加入等待队列","重试已提交"))
        def open_center():
            toggle=app._compact_workbench_switch
            if toggle.winfo_viewable() and not app._compact_workbench_queue.winfo_viewable():click(toggle)
            click(app._history_button)
            assert wait(lambda:getattr(app,"_task_center_window",None) is not None)
            d=app._task_center_window;d.focus_force();settle(.08);return d
        def close_center():
            d=getattr(app,"_task_center_window",None)
            if d is not None:
                # Invoke real registered WM protocol, not widget.destroy
                # substitution. Xvfb has no real window decoration.
                d.tk.call(d.protocol("WM_DELETE_WINDOW"));settle(.08)
            assert getattr(app,"_task_center_window",None) is None
        def select_history(d,key,legacy=False):
            title=TITLES[key];tree=next(w for w in descendants(d) if isinstance(w,ttk.Treeview))
            stored=[r for r in job_history.load_history(engine)
                    if r.get("state")=="failed" and str(r.get("fileName") or r.get("label"))==title]
            assert len(stored)==1 and stored[0]["id"]==IDS[key],("owned exact history identity not unique",title)
            def lookup():
                # Actual history and an accepted waiting row can show the
                # same label. The owned history is the FAILED row, never
                # the queue row. Exact seeded title + visible history state
                # is the independent fixture's identity precondition.
                matches=[iid for iid in tree.get_children()
                         if str(tree.set(iid,"state"))=="失败"
                         and title in (tuple(str(v) for v in tree.item(iid,"values")) if legacy else task_center_model_values(tree,iid))]
                assert len(matches)<=1,("ambiguous owned history fixture",title,matches)
                return matches[0] if matches else None
            # A real queue clear/refresh may legally replace Treeview iids.
            # Resolve the exact current visible history row after each event
            # loop turn, never carry an obsolete widget iid across it.
            deadline=time.monotonic()+4
            while time.monotonic()<deadline:
                iid=lookup()
                if iid is None:
                    settle(.05);continue
                tree.see(iid);tree.xview_moveto(0);settle(.06)
                if lookup()!=iid:continue
                col="time" if legacy else "state";box=tree.bbox(iid,col)
                if not box:continue
                x,y,w,h=box;px=tree.winfo_rootx()+x+w//2;py=tree.winfo_rooty()+y+h//2
                assert app.winfo_containing(px,py) is tree
                pointer.xtst.XTestFakeMotionEvent(pointer.d,-1,px,py,0);pointer.xtst.XTestFakeButtonEvent(pointer.d,1,1,0)
                pointer.xtst.XTestFakeButtonEvent(pointer.d,1,0,0);pointer.x11.XSync(pointer.d,0);settle(.08)
                current=lookup()
                if current is not None and tree.selection()==(current,):
                    return
            raise AssertionError(("failed to select exact actual historical row",title,tree.selection(),lookup()))
        def open_legacy_component():
            # Lower-order presenter is NOT current sidebar route. This
            # tests its actual dialog as compatibility component only.
            desktop_manager._show_history_manager(app,engine);d=app._history_window
            d.focus_force();settle(.08);return d
        def close_legacy(d):
            if d and d.winfo_exists():d.tk.call(d.protocol("WM_DELETE_WINDOW"));settle(.05)
        def raw_children(path):
            for child in app.tk.splitlist(app.tk.call("winfo","children",path)):
                yield child;yield from raw_children(child)
        # Observe and acknowledge actual owned warning dialogs via XTest.
        modal_active=[True]
        current_case=["setup"]
        def poll_modal():
            if not modal_active[0]:return
            for child in raw_children("."):
                if "__tk__messagebox" not in child or str(app.tk.call("winfo","class",child)) not in ("Button","TButton"):continue
                if str(app.tk.call(child,"cget","-text")).casefold() not in ("ok","确定"):continue
                if not int(app.tk.call("winfo","ismapped",child)):continue
                d=str(app.tk.call("winfo","toplevel",child))
                labels=[str(app.tk.call(v,"cget","-text")) for v in raw_children(d) if str(app.tk.call("winfo","class",v)) in ("Label","TLabel")]
                modals.append({"case":current_case[0],"labels":labels})
                shot(current_case[0]+f"-modal-{len(modals)}")
                x,y,w,h=[int(app.tk.call("winfo",k,child)) for k in ("rootx","rooty","width","height")]
                pointer.xtst.XTestFakeMotionEvent(pointer.d,-1,x+w//2,y+h//2,0)
                pointer.xtst.XTestFakeButtonEvent(pointer.d,1,1,0);pointer.xtst.XTestFakeButtonEvent(pointer.d,1,0,0);pointer.x11.XSync(pointer.d,0)
                break
            if modal_active[0]:app.after(30,poll_modal)
        def queue():
            with app._queue_lock:
                return [{"id":row.job_id,"label":row.label,"source":row.job.source_url,
                         "fragments":getattr(row.job,"concurrent_fragments",None)} for row in app.pending_jobs]
        def queued_summaries():return [{"id":r["id"],"label":r["label"],"fragments":r["fragments"]} for r in queue()]
        def seed_histories():
            for key,title in TITLES.items():
                result=job_history.append_history(engine,{"id":IDS[key],"state":"failed","label":title,"fileName":title,
                    "sourceUrl":OWNED_URL,"detail":"HTTP Error 503: Service Unavailable","finishedAt":"2026-12-27T00:00:00Z",
                    "videoQuality":"best","retryPayload":{"sourceUrl":OWNED_URL,"includeAudio":False,"browser":"none",
                        "concurrentFragments":4,"skipPreviouslyDownloaded":True}})
                assert result and result["id"]==IDS[key] and result.get("retryable") and result.get("smartRetryable")
            assert {r["id"] for r in job_history.load_history(engine)}==set(IDS.values())
        original_submit=app.submit_bridge_job
        original_enqueue=app.scheduler.enqueue
        original_parse=engine.job_from_payload
        original_handoff=job_queue._tk_handoff
        lock=threading.Lock();tls=threading.local()
        admitted_action=[None];entry_holds={}
        held_gate=[None];claim_gate=[None];unclaimed_gate=[None]
        statuses=[];original_status=app.set_status
        def observe_status(title,detail="",*args,**kwargs):
            if any(x in str(detail) for x in ("历史任务","智能重试","重试","等待","确认","提交")):
                statuses.append({"case":current_case[0],"title":str(title),"detail":str(detail),"at":time.monotonic()})
            return original_status(title,detail,*args,**kwargs)
        def fixture_identity(payload):
            txt=str(payload.get("displayTitle") or "")
            # Test-only correlation to unique seeded visible title; never
            # product retry identity. Production history ID is not in payload.
            return next((k for k,v in TITLES.items() if txt in (v,"智能重试 · "+v)),None)
        def observed_parse(payload):
            key=fixture_identity(payload)
            if key is None:
                # Filler uses ordinary real bridge, same owned-only guard.
                tls.entry=None;return original_parse(payload)
            with lock:
                item={"case":current_case[0],"historyId":IDS[key],"mode":"smart" if str(payload.get("displayTitle")).startswith("智能重试") else "standard",
                      "skipArchive":payload.get("skipPreviouslyDownloaded"),"fragments":payload.get("concurrentFragments"),
                      "startAt":time.monotonic(),"receiptReturned":False}
                attempts.append(item);gate=held_gate[0]
                if gate and gate["key"]==key and not gate["used"]:
                    gate["used"]=True;entry_holds[id(item)]=gate
            tls.entry=item
            return original_parse(payload)  # original actual validation, no fake Job
        def observed_enqueue(queued):
            entry=admitted_action[0]
            position=original_enqueue(queued)  # real paused scheduler admission, exactly once
            if entry is not None:
                with lock:
                    entry.update(realEnqueueCalled=True,realAdmissionPosition=position,
                                 realQueuedId=queued.job_id if position is not None else None,
                                 admissionAccepted=position is not None,admissionAt=time.monotonic())
            return position
        def deliver_final(entry,callback,args,kwargs):
            # Deliver ORIGINAL callback and its original arguments exactly
            # once; withhold only delivery, never invent acceptance/rejection.
            try:return callback(*args,**kwargs)
            finally:
                with lock:entry["receiptReturned"]=True;entry["receiptAt"]=time.monotonic()
        def observed_handoff(after,action,*args,**kwargs):
            entry=getattr(tls,"entry",None)
            if entry is None:return original_handoff(after,action,*args,**kwargs)
            callback=kwargs.get("on_final")
            if not callable(callback):raise AssertionError("actual private history final receipt callback not supplied")
            gate=entry_holds.get(id(entry))
            def real_action():
                prior=admitted_action[0];admitted_action[0]=entry
                try:return action()
                finally:admitted_action[0]=prior
            def real_final(*cb_args,**cb_kwargs):
                with lock:
                    entry["nativeFinalCallbackAt"]=time.monotonic()
                    entry["nativeFinalArgs"]=[repr(x) for x in cb_args]
                    entry["nativeFinalKwargs"]={k:repr(v) for k,v in cb_kwargs.items()}
                    # If a real result object is part of the callback, retain
                    # its actual fields, never synthesize a receipt code.
                    result=next((x for x in (*cb_args,*cb_kwargs.values()) if hasattr(x,"accepted") and hasattr(x,"code")),None)
                    if result is not None:entry.update(actualAccepted=bool(result.accepted),actualCode=result.code,actualMessage=str(result.message))
                if gate is not None:
                    with lock:
                        assert "nativeCallback" not in gate,"duplicate native settlement callback"
                        gate["nativeCallback"]=(entry,callback,cb_args,cb_kwargs)
                    gate["held"].set()
                    return None
                return deliver_final(entry,callback,cb_args,cb_kwargs)
            kwargs={**kwargs,"on_final":real_final}
            # Optional, separate actual unclaimed-cancellation fixture: hold
            # the real scheduled callback before any Tk claim, then deliver
            # that exact callback via the original Tk after on release.
            delayed=unclaimed_gate[0]
            chosen_after=after
            if delayed and delayed["historyId"]==entry["historyId"] and not delayed["used"]:
                delayed["used"]=True
                def deferred_after(delay,callback):
                    delayed["deferred"]=(after,delay,callback)
                    delayed["scheduled"].set()
                    return "owned-deferred-original-tk-callback"
                chosen_after=deferred_after
            try:
                outcome=original_handoff(chosen_after,real_action,*args,**kwargs)
                with lock:
                    entry["handoffOutcome"]=str(outcome);entry["handoffReturnedAt"]=time.monotonic()
                    if claim_gate[0] and claim_gate[0]["historyId"]==entry["historyId"]:claim_gate[0]["actualResult"].set()
                return outcome
            finally:tls.entry=None
        def gate_receipt(key):
            g={"key":key,"used":False,"held":threading.Event(),"release":threading.Event()};held_gate[0]=g;return g
        def attempt_rows(case,key=None):
            with lock:return [dict(x) for x in attempts if x["case"]==case and (key is None or x["historyId"]==IDS[key])]
        def receipt_done(case):return all(r["receiptReturned"] for r in attempt_rows(case))
        def release(g,case):
            # The genuine callback was captured after the real admission;
            # invoke it in the actual Tk thread where it normally ran.
            assert "nativeCallback" in g,"no genuine final callback reached receipt gate"
            entry,callback,args,kwargs=g.pop("nativeCallback")
            entry_holds.pop(id(entry),None)
            deliver_final(entry,callback,args,kwargs)
            g["release"].set();assert wait(lambda:receipt_done(case));held_gate[0]=None;settle(.23)
        def fresh(case):
            current_case[0]=case;assert not media_worker_slot_busy(app) and app.bridge_status()["queuePaused"]
            close_center();app.clear_queued_jobs();assert not queue()
            d=open_center()
            # Synthetic existing unrelated main-workbench detail. The retry
            # feedback must remain the selected historical row's local UI.
            app.detail_var.set(MAIN_DETAIL);settle(.05);return d
        def hold_first(case,d,key,mode,accepted=True):
            select_history(d,key);g=gate_receipt(key)
            click(button(d,"智能重试" if mode=="smart" else "原参数重试"))
            assert wait(lambda:g["held"].is_set()),"actual result was not held"
            first=attempt_rows(case,key)[0]
            assert first.get("realEnqueueCalled") and first.get("admissionAccepted")==accepted and first.get("nativeFinalArgs")==["'done'"] and not first["receiptReturned"],first
            check(case+"_actual_first_receipt_held",True)
            check(case+"_real_pending_context_and_both_actions_disabled",wait(lambda:pending_visible(d),3)
                  and all(x["state"]=="disabled" for x in action_states(d).values()))
            return g
        def same_record_gate(case,initial,second,reopen=False,legacy=False):
            d=fresh(case);g=hold_first(case,d,"A",initial)
            assert len(queue())==1
            # A full actual 750ms Task Center refresh tick must not re-arm
            # a retry merely because the immutable history row still exists.
            settle(.90)
            if reopen:
                close_center();d=open_center();select_history(d,"A");settle(.90)
                check(case+"_reopened_actual_pending_context_visible_and_disabled",pending_visible(d)
                      and all(x["state"]=="disabled" for x in action_states(d).values()))
            if legacy:
                compatibility=open_legacy_component();select_history(compatibility,"A",legacy=True)
                visible_state=str(button(compatibility,"重新下载",allow_pending=True).cget("state"))
                check(case+"_actual_legacy_pending_context_visible_and_disabled",pending_visible(compatibility) and visible_state=="disabled")
                click(button(compatibility,"重新下载",allow_pending=True),enabled=False)
            else:
                visible_state=action_states(d);pending_press(d,"智能重试" if second=="smart" else "原参数重试")
            settle(.75)
            observations[case]={"pendingState":visible_state,"waitingWhileHeld":queued_summaries(),"attemptsWhileHeld":attempt_rows(case,"A"),
                "legacyComponentOnly":legacy,"reopenedViaActualSidebar":reopen}
            check(case+"_same_history_id_one_actual_request_while_receipt_pending",len(attempt_rows(case,"A"))==1 and len(queue())==1)
            shot(case+"-pending")
            if legacy:
                # Keep the actual compatibility window visible through the
                # real final admission receipt. Compare the same five button
                # instances and the real fixed footer/table, not a rebuilt
                # dialog or a configured/requested geometry.
                select_history(compatibility,"A",legacy=True)
                legacy_tree=next(w for w in descendants(compatibility) if isinstance(w,ttk.Treeview))
                before_actions=(button(compatibility,"清空历史"),button(compatibility,"重新下载",allow_pending=True),
                                button(compatibility,"打开文件"),button(compatibility,"定位文件"),button(compatibility,"复制来源"))
                footer=before_actions[0].master
                assert compatibility.focus_displayof() is legacy_tree,"actual legacy selection must have real keyboard focus"
                assert all(w.master is footer and reach(w) for w in before_actions)
                before_layout={"dialog":bounds(compatibility),"table":bounds(legacy_tree),"footer":bounds(footer),
                               "buttons":[bounds(w) for w in before_actions],"selection":tuple(legacy_tree.selection()),
                               "focus":str(compatibility.focus_displayof()),"widgets":[str(w) for w in before_actions],
                               "values":[tuple(legacy_tree.item(i,"values")) for i in legacy_tree.selection()]}
                release(g,case)
                real_ack=wait(lambda:accepted_visible(compatibility),3)
                after_actions=(button(compatibility,"清空历史"),button(compatibility,"重新下载"),
                               button(compatibility,"打开文件"),button(compatibility,"定位文件"),button(compatibility,"复制来源"))
                after_layout={"dialog":bounds(compatibility),"table":bounds(legacy_tree),"footer":bounds(footer),
                              "buttons":[bounds(w) for w in after_actions],"selection":tuple(legacy_tree.selection()),
                              "focus":str(compatibility.focus_displayof()),"widgets":[str(w) for w in after_actions],
                              "values":[tuple(legacy_tree.item(i,"values")) for i in legacy_tree.selection()]}
                check(case+"_same_legacy_window_actual_ack_visible_and_retry_enabled",real_ack and str(after_actions[1].cget("state"))!="disabled" and all(reach(w) for w in after_actions))
                check(case+"_same_legacy_window_receipt_does_not_move_controls_or_focus",before_actions==after_actions and before_layout==after_layout and compatibility.focus_displayof() is legacy_tree)
                observations[case]["sameLegacyWindowLayout"]={"pending":before_layout,"accepted":after_layout}
                shot(case+"-same-window-ack")
                close_legacy(compatibility)
            else:
                release(g,case)
            select_history(d,"A")
            check(case+"_actual_selected_history_ack_visible_after_release",wait(lambda:accepted_visible(d),3) and restored_actions(d))
            # A definite accepted receipt must not create permanent dedup.
            before_count=len(queue());before_attempts=len(attempt_rows(case,"A"))
            select_history(d,"A")
            click(button(d,"原参数重试"),enabled=False)
            returned=wait(lambda:len(attempt_rows(case,"A"))>=before_attempts+1 and all(r["receiptReturned"] for r in attempt_rows(case,"A")),3)
            settle(.15)
            check(case+"_after_confirmed_accept_explicit_retry_allowed",returned and len(attempt_rows(case,"A"))==before_attempts+1 and len(queue())==before_count+1)
        def different_id(case):
            d=fresh(case);g=hold_first(case,d,"A","standard")
            settle(.90);select_history(d,"B");click(button(d,"智能重试"),enabled=False)
            b_returned=wait(lambda:len(attempt_rows(case,"B"))==1 and attempt_rows(case,"B")[0].get("receiptReturned"),4)
            rows=queue();ob=attempt_rows(case)
            observations[case]={"waiting":queued_summaries(),"attempts":ob}
            check(case+"_different_ids_same_url_independent_acceptance",b_returned and len(rows)==2 and len({r["id"] for r in rows})==2 and all(r["source"]==OWNED_URL for r in rows)
                  and len(attempt_rows(case,"A"))==len(attempt_rows(case,"B"))==1)
            check(case+"_standard_smart_original_payload_contract",len(ob)==2 and ob[0]["skipArchive"] is False and ob[1]["skipArchive"] is False and ob[0]["fragments"]==4 and ob[1]["fragments"]==2)
            shot(case+"-independent");release(g,case)
            select_history(d,"A")
            check(case+"_both_actions_restored_after_independent_ack",wait(lambda:accepted_visible(d),3) and restored_actions(d))
        def fill_real_queue():
            # Not UI retry attribution. Actual original bridge policy and
            # actual JobScheduler capacity, isolated filler source only.
            for i in range(25):
                reply=[]
                t=threading.Thread(target=lambda:reply.append(original_submit({"sourceUrl":FILL_URL,"displayTitle":f"Owned queue filler {i}","includeAudio":False,"browser":"none"})))
                t.start();assert wait(lambda:bool(reply));t.join(2);assert reply[0].accepted and reply[0].code=="QUEUED"
            assert len(queue())==25
        def reject_retry(case):
            d=fresh(case);fill_real_queue();g=hold_first(case,d,"A","standard",accepted=False)
            settle(.90);pending_press(d,"智能重试");settle(.60)
            check(case+"_same_history_one_actual_request_before_definite_reject_receipt",len(attempt_rows(case,"A"))==1 and len(queue())==25)
            release(g,case)
            check(case+"_definite_queue_full_actual_local_receipt",wait(lambda:visible_receipt(d,("队列已满，重试未提交",)),3))
            app.clear_queued_jobs();assert not queue()
            old=len(attempt_rows(case,"A"));select_history(d,"A")
            check(case+"_both_actions_restored_after_definite_reject",restored_actions(d))
            click(button(d,"原参数重试"),enabled=False)
            returned=wait(lambda:len(attempt_rows(case,"A"))>=old+1 and all(r["receiptReturned"] for r in attempt_rows(case,"A")),4)
            settle(.15)
            check(case+"_definite_reject_then_new_retry_real_accept",returned and len(queue())==1 and attempt_rows(case,"A")[-1].get("admissionAccepted") is True)
        def claimed_timeout(case):
            d=fresh(case);select_history(d,"A");receipt_gate=gate_receipt("A")
            # Gate INSIDE real enqueue after _tk_handoff claimed its Future.
            # Controller only signals Events, never touches Tk. The private
            # native callback is additionally held AFTER actual late enqueue
            # so we can physically try another retry with the true 504 still
            # unconfirmed, while GUI remains responsive.
            claimed,allow,late=threading.Event(),threading.Event(),threading.Event()
            gate={"historyId":IDS["A"],"actualResult":threading.Event()};claim_gate[0]=gate
            real_admission=[];base_enqueue=app.scheduler.enqueue
            def gated_enqueue(row):
                if not claimed.is_set():
                    claimed.set()
                    if not allow.wait(6):errors.append("owned claimed callback gate expired")
                    position=base_enqueue(row);real_admission.append({"id":row.job_id,"position":position,"at":time.monotonic()});late.set()
                    return position
                return base_enqueue(row)
            def controller():
                if not claimed.wait(5):errors.append("real accept callback never claimed")
                gate["actualResult"].wait(3.1);allow.set()
            app.scheduler.enqueue=gated_enqueue;thread=threading.Thread(target=controller,daemon=True);thread.start()
            try:
                click(button(d,"原参数重试"))
                assert wait(lambda:late.is_set() and receipt_gate["held"].is_set(),6)
                thread.join(2);settle(.90)
                first=attempt_rows(case,"A")[0];rows=queue()
                check(case+"_real_claimed_late_admission_exact_one",claimed.is_set() and late.is_set() and len(real_admission)==1 and len(rows)==1 and rows[0]["id"]==real_admission[0]["id"])
                check(case+"_actual_timeout_then_native_late_done_receipt",first.get("handoffOutcome")=="expired" and first.get("nativeFinalArgs")==["'done'"]
                      and first.get("nativeFinalCallbackAt",0)>=first.get("handoffReturnedAt",float("inf")) and not first["receiptReturned"])
                check(case+"_actual_unconfirmed_pending_no_false_reject",pending_visible(d)
                      and all(x["state"]=="disabled" for x in action_states(d).values())
                      and not any(m["case"]==case and any("无法" in x for x in m["labels"]) for m in modals))
                pending_press(d,"智能重试");settle(.65)
                check(case+"_unconfirmed_504_never_silently_queues_same_history_again",len(queue())==1 and len(attempt_rows(case,"A"))==1)
                shot(case+"-pending-late")
                observations[case]={"firstActualSubmission":first,"realLateAdmission":real_admission,"pendingActions":action_states(d),"pendingVisible":pending_visible(d)}
                release(receipt_gate,case)
                check(case+"_real_late_ack_reconciled_as_actual_queued_success",wait(lambda:accepted_visible(d),3) and restored_actions(d)
                      and not any(m["case"]==case and any("无法" in x for x in m["labels"]) for m in modals))
                count=len(queue());n=len(attempt_rows(case,"A"));select_history(d,"A")
                click(button(d,"原参数重试"),enabled=False);settle(.75)
                check(case+"_after_actual_late_confirmed_receipt_retry_allowed",len(queue())==count+1 and len(attempt_rows(case,"A"))==n+1)
                shot(case+"-late-confirmed")
            finally:
                allow.set();claim_gate[0]=None;app.scheduler.enqueue=base_enqueue;thread.join(2)
        def unclaimed_timeout(case):
            d=fresh(case);select_history(d,"A")
            gate={"historyId":IDS["A"],"used":False,"scheduled":threading.Event()}
            unclaimed_gate[0]=gate
            try:
                click(button(d,"原参数重试"))
                assert wait(lambda:gate["scheduled"].is_set())
                check(case+"_actual_pending_before_claim_cancellation",pending_visible(d))
                pending_press(d,"智能重试");settle(.10)
                check(case+"_same_history_no_duplicate_while_unclaimed_receipt_pending",len(attempt_rows(case,"A"))==1 and not queue())
                assert wait(lambda:receipt_done(case),5)
                first=attempt_rows(case,"A")[0]
                check(case+"_real_unclaimed_cancel_final_expired_without_enqueue",first.get("handoffOutcome")=="expired"
                      and first.get("nativeFinalArgs")==["'expired'"] and not first.get("realEnqueueCalled") and not queue())
                check(case+"_local_definite_not_executed_receipt",wait(lambda:visible_receipt(d,("提交未执行，可再次重试",)),3) and restored_actions(d))
                # Run precisely the callback _tk_handoff originally gave Tk.
                # Its already-cancelled Future must refuse the UI claim.
                after,delay,callback=gate.pop("deferred")
                after(delay,callback);settle(.45)
                check(case+"_actual_late_unclaimed_callback_does_not_enqueue",not queue())
                observations[case]={"first":first,"state":visible_text(d),"queueAfterLateCallback":queued_summaries()}
                unclaimed_gate[0]=None
                click(button(d,"原参数重试"),enabled=False);settle(.75)
                check(case+"_explicit_retry_after_definite_unclaimed_failure_accepts",len(queue())==1 and len(attempt_rows(case,"A"))==2 and accepted_visible(d))
                shot(case+"-late-cancelled")
            finally:
                unclaimed_gate[0]=None
        def scenario():
            try:
                settle(.2);seed_histories()
                check("actual_installed_sidebar_history_presenter_is_task_center",registered_desktop_presenter(type(app),"history")=="task-center")
                toggle=app._compact_workbench_switch
                if toggle.winfo_viewable() and not app._compact_workbench_queue.winfo_viewable():click(toggle)
                click(app._queue_pause_button);assert wait(lambda:app.bridge_status()["queuePaused"])
                engine.job_from_payload=observed_parse;job_queue._tk_handoff=observed_handoff
                app.scheduler.enqueue=observed_enqueue;app.set_status=observe_status;app.after(30,poll_modal)
                for case in a.case or CASES+EXTRA_CASES:
                    if case=="same-standard":same_record_gate(case,"standard","standard")
                    elif case=="cross-smart-standard":same_record_gate(case,"smart","standard")
                    elif case=="sidebar-reopen":same_record_gate(case,"standard","smart",reopen=True)
                    elif case=="different-id-same-url":different_id(case)
                    elif case=="legacy-component":same_record_gate(case,"smart","standard",legacy=True)
                    elif case=="definite-reject-then-retry":reject_retry(case)
                    elif case=="claimed-timeout-late-ack":claimed_timeout(case)
                    elif case=="unclaimed-timeout-no-late-admission":unclaimed_timeout(case)
                    check(case+"_unrelated_main_workbench_detail_preserved",app.detail_var.get()==MAIN_DETAIL)
                    print("CASE_FINISHED",case,flush=True)
                check("all_real_attempts_are_owned_and_no_worker_dispatched",not unexpected and not media_worker_slot_busy(app) and app.bridge_status()["queuePaused"])
                check("all_fixture_history_rows_remain_exact",set(r["id"] for r in job_history.load_history(engine))==set(IDS.values()))
                check("no_callback_or_worker_errors",not errors)
            except BaseException as e:
                report["exception"]=repr(e);report["traceback"]=traceback.format_exc();print("ERROR",repr(e),report["traceback"],flush=True)
                try:shot("exception")
                except Exception:pass
            finally:
                modal_active[0]=False
                if held_gate[0] and "nativeCallback" in held_gate[0]:
                    entry,callback,args,kwargs=held_gate[0].pop("nativeCallback");entry_holds.pop(id(entry),None)
                    deliver_final(entry,callback,args,kwargs)
                if held_gate[0]:held_gate[0]["release"].set()
                app.after(25,app.quit)
        try:
            with patch.object(engine,"YoutubeDL",ForbiddenTransfer),patch.object(engine,"external_ytdlp_path",return_value=None),patch.object(engine,"_validated_source_url",side_effect=validate):
                app.after(120,scenario);app.mainloop()
        finally:
            if held_gate[0]:held_gate[0]["release"].set()
            pointer.close();app.scheduler.enqueue=original_enqueue
            engine.job_from_payload=original_parse;job_queue._tk_handoff=original_handoff
            if app.winfo_exists():app.destroy()
            tk.Tk.__init__=real_tk_init
    report["source_after"]=fingerprint();check("source_unchanged",report["source_after"]==before)
    report["passed"]=bool(report["checks"]) and all(report["checks"].values()) and not errors and not unexpected and "exception" not in report
    (out/"report.json").write_text(json.dumps(report,ensure_ascii=False,indent=2));print(json.dumps({"checks":len(report["checks"]),"passed":sum(report["checks"].values()),"exception":report.get("exception"),"errors":errors},ensure_ascii=False))
    raise SystemExit(0 if report["passed"] else 1)
if __name__=="__main__":main()
