"""R143 native history retry identity: genuine XTest/Tk confirmation and
actual paused scheduler admission, with synthetic raw legacy records and
new blocked history. No network download, external media or user data.
The current sidebar and lower compatibility history window are distinct.
"""
from __future__ import annotations
import argparse,hashlib,json,os,runpy,socket,subprocess,sys,tempfile,time,traceback
from pathlib import Path
from unittest.mock import patch

FILES=("desktop_manager.py","task_center.py","desktop_hooks.py","job_queue.py","job_scheduler.py",
       "job_history.py","failure_policy.py","entrypoint.py","desktop_ui.py","_desktop_ui_impl.py")
TITLES={"standard":"Owned legacy standard","smart":"Owned legacy smart","compat":"Owned legacy compat","blocked":"Owned blocked source"}
IDS={key:"owned-r143-"+key for key in TITLES}
OWNED_URL="https://owned-r143.invalid/stored-address"
DISPLAY_URL="https://owned-r143.invalid/display-only"
LEGACY_WARNING="历史地址已脱敏，无法核实与原始链接一致；重试前请重新输入或确认保存的地址。"
BLOCKED_WARNING="为保护隐私，历史记录未保留原链接的全部参数。请重新输入原始链接后重试。"

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--source",type=Path,required=True)
    p.add_argument("--expect-commit",required=True);p.add_argument("--expect-tree",required=True)
    p.add_argument("--out",type=Path,required=True);p.add_argument("--geometry",default="1120x720")
    p.add_argument("--tk-scale",type=float,default=1.333);p.add_argument("--theme",choices=("light","dark"),default="light")
    a=p.parse_args()
    source=a.source.resolve();out=a.out.resolve();out.mkdir(parents=True,exist_ok=False)
    def fingerprint():
        c,t=subprocess.check_output(["git","-C",str(source),"rev-parse","HEAD","HEAD^{tree}"],text=True).splitlines()
        return {"commit":c,"tree":t,"clean":not subprocess.check_output(["git","-C",str(source),"status","--porcelain"]),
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
    with tempfile.TemporaryDirectory(prefix="galaxy-owned-r143-consent-") as temp:
        root=Path(temp)
        os.environ.update(isolated_runtime(root/"runtime"));os.environ["REDUCE_MOTION"]="1"
        for key,folder in (("HOME","home"),("XDG_CONFIG_HOME","config"),("XDG_CACHE_HOME","cache"),("XDG_DATA_HOME","data"),("XDG_STATE_HOME","xdg-state")):
            target=root/folder;target.mkdir();os.environ[key]=str(target)
        os.environ.update(HTTP_PROXY="http://127.0.0.1:9",HTTPS_PROXY="http://127.0.0.1:9",ALL_PROXY="http://127.0.0.1:9",http_proxy="http://127.0.0.1:9",https_proxy="http://127.0.0.1:9",all_proxy="http://127.0.0.1:9",NO_PROXY="127.0.0.1,localhost",no_proxy="127.0.0.1,localhost")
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
        def queue():
            with app._queue_lock:
                return [{"id":row.job_id,"label":row.label,"source":row.job.source_url,
                         "fragments":getattr(row.job,"concurrent_fragments",None)} for row in app.pending_jobs]
        def validate(url):
            if url!=OWNED_URL:
                unexpected.append("Unexpected retry source")
                raise AssertionError("Only exact owned stored address may be admitted")
            return url

        def seed():
            raw=[]
            for key in ("standard","smart","compat"):
                raw.append(dict(id=IDS[key],state="failed",label=TITLES[key],fileName=TITLES[key],
                    sourceUrl=DISPLAY_URL,detail="HTTP Error 503: Service Unavailable",
                    finishedAt="2026-12-27T00:00:00Z",videoQuality="best",
                    retryPayload=dict(sourceUrl=OWNED_URL,includeAudio=False,browser="none",
                        concurrentFragments=4,skipPreviouslyDownloaded=True)))
            path=job_history._history_path(engine)
            # These three rows intentionally predate retrySourceStatus. Write
            # raw owned migration fixtures, not append(new_record=True).
            path.write_text(json.dumps(raw,ensure_ascii=False,indent=2),encoding="utf8")
            blocked_source=OWNED_URL+"?variant=OWNED-R143-OTHER&token=OWNED-R143-SECRET"
            blocked=job_history.append_history(engine,dict(id=IDS["blocked"],state="failed",
                label=TITLES["blocked"],fileName=TITLES["blocked"],sourceUrl=blocked_source,
                detail="HTTP Error 503: Service Unavailable",finishedAt="2026-12-27T00:00:01Z",
                videoQuality="best",retryPayload=dict(sourceUrl=blocked_source,includeAudio=False,browser="none")))
            assert blocked and blocked.get("retrySourceStatus")=="requires-original-link"
            initial=path.read_bytes()
            records={r["id"]:r for r in job_history.load_history(engine)}
            check("raw_legacy_provenance_is_not_inferred",all(
                "retrySourceStatus" not in records[IDS[k]] and records[IDS[k]]["retryable"]
                and records[IDS[k]]["smartRetryable"] and records[IDS[k]]["sourceUrl"]==DISPLAY_URL
                and records[IDS[k]]["retryPayload"]["sourceUrl"]==OWNED_URL
                for k in ("standard","smart","compat")))
            check("new_blocked_row_no_retry_payload_and_no_secret",not blocked["retryable"] and
                not blocked["smartRetryable"] and not blocked["retryPayload"] and
                b"OWNED-R143-OTHER" not in initial and b"OWNED-R143-SECRET" not in initial)
            return path,initial

        def modal_choice(w,desired,case):
            # Real Tk-created Yes/No dialog, real mouse clicks, no mocked
            # answer or invocation. Read actual default and visible labels.
            got=[];active=[True];deadline=time.monotonic()+4
            def poll():
                if not active[0]:return
                visible_buttons=[]
                for child in raw_children("."):
                    if "__tk__messagebox" not in child or str(app.tk.call("winfo","class",child)) not in ("Button","TButton"):continue
                    if not int(app.tk.call("winfo","ismapped",child)):continue
                    name=child.rsplit(".",1)[-1].casefold()
                    if name in ("yes","no"):
                        visible_buttons.append((name,child))
                buttons=dict(visible_buttons)
                if set(buttons)=={"yes","no"}:
                    modal=str(app.tk.call("winfo","toplevel",buttons[desired]))
                    labels=[str(app.tk.call(v,"cget","-text")) for v in raw_children(modal)
                            if str(app.tk.call("winfo","class",v)) in ("Label","TLabel")]
                    positions={name:[int(app.tk.call("winfo",k,c)) for k in ("rootx","rooty","width","height")] for name,c in buttons.items()}
                    defaults={name:str(app.tk.call(c,"cget","-default")) for name,c in buttons.items()}
                    focus=str(app.tk.call("focus"))
                    inside=all(0<=x<x+width<=app.winfo_screenwidth() and 0<=y<y+height<=app.winfo_screenheight()
                               for x,y,width,height in positions.values())
                    x,y,width,height=positions[desired]
                    hit=str(app.tk.call("winfo","containing",x+width//2,y+height//2))==buttons[desired]
                    entry=dict(case=case,choice=desired,labels=labels,default=defaults,focus=focus,
                        noButton=buttons["no"],positions=positions,buttonsFullyVisible=inside,physicalHit=hit)
                    got.append(entry);modals.append(entry);active[0]=False
                    shot(case+"-dialog-"+desired)
                    if inside and hit:
                        pointer.xtst.XTestFakeMotionEvent(pointer.d,-1,x+width//2,y+height//2,0)
                        pointer.xtst.XTestFakeButtonEvent(pointer.d,1,1,0)
                        pointer.xtst.XTestFakeButtonEvent(pointer.d,1,0,0);pointer.x11.XSync(pointer.d,0)
                    else:pointer.key("Escape")
                    return
                if time.monotonic()>=deadline:
                    active[0]=False
                    # Timeout may mean no modal appeared; never invent Yes.
                    if any("__tk__messagebox" in child for child in raw_children(".")):pointer.key("Escape")
                    return
                app.after(30,poll)
            app.after(30,poll);click(w)
            assert wait(lambda:not active[0],5),"modal monitor did not finish"
            assert got,("actual Yes/No dialog absent",case,desired)
            actual=got[0]
            check(case+"_"+desired+"_actual_warning_and_both_buttons",
                  LEGACY_WARNING in "\n".join(actual["labels"]) and "是否仍使用历史保存的地址提交重试？" in "\n".join(actual["labels"])
                  and actual["buttonsFullyVisible"] and actual["physicalHit"])
            check(case+"_"+desired+"_default_is_actual_no",
                  actual["default"]=={"yes":"normal","no":"active"} and actual["focus"]==actual["noButton"])
            return actual

        original_parse=engine.job_from_payload
        def observe_parse(payload):
            attempts.append({"source":str(payload.get("sourceUrl") or ""),"title":str(payload.get("displayTitle") or ""),
                "fragments":payload.get("concurrentFragments"),"skipArchive":payload.get("skipPreviouslyDownloaded")})
            return original_parse(payload)

        def exercise_consent(d,key,action,compatibility=False):
            select_history(d,key,legacy=compatibility);settle(.25)
            check(key+"_actual_legacy_warning_fully_visible",wait(lambda:visible_receipt(d,(LEGACY_WARNING,)),3))
            w=button(d,action)
            check(key+"_legacy_action_visible_enabled",str(w.cget("state"))!="disabled" and reach(w))
            if key=="smart":
                check("smart_has_independent_legacy_standard_label",reach(button(d,"旧地址重试")))
            shot(key+"-warning")
            before=len(queue());count=len(attempts)
            modal_choice(w,"no",key);settle(.85)
            check(key+"_no_actual_admission_or_parser",len(queue())==before and len(attempts)==count)
            # Re-resolve after actual 750ms refresh, never carry stale row.
            select_history(d,key,legacy=compatibility)
            modal_choice(button(d,action),"yes",key)
            check(key+"_accepted_actual_queue_and_local_receipt",
                  wait(lambda:len(queue())==before+1 and accepted_visible(d),6))
            settle(.85)
            rows=queue();observations[key]={"queued":rows,"attempts":attempts[count:],"visible":visible_text(d)}
            expected_title=("智能重试 · " if key=="smart" else "")+TITLES[key]
            check(key+"_only_one_exact_saved_source_not_display",
                  len(attempts)==count+1 and attempts[-1]["source"]==OWNED_URL and
                  attempts[-1]["title"]==expected_title and attempts[-1]["skipArchive"] is False and
                  len(rows)==before+1 and rows[-1]["source"]==OWNED_URL and rows[-1]["source"]!=DISPLAY_URL)
            shot(key+"-accepted")
            app.clear_queued_jobs();assert wait(lambda:not queue())

        def exercise_blocked(d,name,compatibility=False):
            select_history(d,"blocked",legacy=compatibility);settle(.25)
            check(name+"_actual_blocked_warning_fully_visible",wait(lambda:visible_receipt(d,(BLOCKED_WARNING,)),3))
            labels=("重新下载",) if compatibility else ("原参数重试","智能重试")
            old_attempts=len(attempts);old_queue=len(queue());states={}
            for label in labels:
                w=button(d,label,allow_hidden=True)
                state=str(w.cget("state"));mapped=bool(w.winfo_ismapped())
                states[label]={"state":state,"mapped":mapped,"takefocus":str(w.cget("takefocus")),"physical":reach(w) if mapped else False}
                check(name+"_"+label+"_disabled_and_not_clickable",
                      state=="disabled" and (states[label]["physical"] if mapped else str(w.cget("takefocus")) in ("0","false")))
                if mapped and state=="disabled":click(w,enabled=False)
            settle(.8)
            check(name+"_blocked_no_actual_admission",len(attempts)==old_attempts and len(queue())==old_queue)
            observations[name]=states;shot(name)

        def forbidden_network(*_args,**_kwargs):
            unexpected.append("Network/process boundary did not permit an operation")
            raise AssertionError("No actual network or subprocess in this native UI fixture")

        def scenario():
            try:
                settle(.2);history_path,raw=seed()
                check("current_sidebar_history_is_task_center",registered_desktop_presenter(type(app),"history")=="task-center")
                toggle=app._compact_workbench_switch
                if toggle.winfo_viewable() and not app._compact_workbench_queue.winfo_viewable():click(toggle)
                click(app._queue_pause_button);assert wait(lambda:app.bridge_status()["queuePaused"])
                engine.job_from_payload=observe_parse
                d=open_center()
                exercise_consent(d,"standard","旧地址重试")
                exercise_consent(d,"smart","智能重试")
                exercise_blocked(d,"task-center-blocked")
                close_center()
                d=open_legacy_component()
                exercise_consent(d,"compat","旧地址重试",compatibility=True)
                exercise_blocked(d,"compatibility-blocked",compatibility=True)
                close_legacy(d)
                check("actual_raw_history_unchanged",history_path.read_bytes()==raw)
                check("exactly_three_explicit_yes_admissions_and_no_worker",
                      len(attempts)==3 and all(x["source"]==OWNED_URL for x in attempts) and
                      not queue() and app.bridge_status()["queuePaused"] and not media_worker_slot_busy(app) and not unexpected)
                check("no_callback_errors",not errors)
            except BaseException as exc:
                report["exception"]=repr(exc);report["traceback"]=traceback.format_exc();print(report["traceback"],flush=True)
                try:shot("exception")
                except Exception:pass
            finally:app.after(25,app.quit)

        try:
            # Startup/import/Pointer precede this guard, as in prior XTest
            # tests. The scenario permits no DNS/TCP/UDP or process launch.
            with patch.object(engine,"YoutubeDL",ForbiddenTransfer),patch.object(engine,"external_ytdlp_path",return_value=None),               patch.object(engine,"_validated_source_url",side_effect=validate),patch.object(socket.socket,"connect",side_effect=forbidden_network),               patch.object(socket.socket,"connect_ex",side_effect=forbidden_network),patch.object(socket.socket,"sendto",side_effect=forbidden_network),               patch.object(socket,"getaddrinfo",side_effect=forbidden_network),patch.object(subprocess,"Popen",side_effect=forbidden_network):
                app.after(120,scenario);app.mainloop()
        finally:
            engine.job_from_payload=original_parse
            pointer.close()
            if app.winfo_exists():app.destroy()
            tk.Tk.__init__=real_tk_init
    report["source_after"]=fingerprint();check("source_unchanged",report["source_after"]==before)
    report["passed"]=bool(report["checks"]) and all(report["checks"].values()) and not errors and not unexpected and "exception" not in report
    (out/"report.json").write_text(json.dumps(report,ensure_ascii=False,indent=2))
    print(json.dumps({"checks":len(report["checks"]),"passed":sum(report["checks"].values()),"exception":report.get("exception"),"errors":errors},ensure_ascii=False))
    return 0 if report["passed"] else 1

if __name__=="__main__":raise SystemExit(main())
