"""Actual native library/history path-alias action audit.

Production EngineWindow, style, entry buttons and Tk/XTest actions; real
isolated history JSON and media SQLite. Two self-authored silent WAVs share
a basename in distinct directories. Replace only one test path after it is
visibly selected, then use the real Open/Locate controls. The OS handoff
function is intercepted (no player/file-manager launch); native message
boxes are observed and dismissed with real XTest. urllib3's one exact
initial ::1/port-zero IPv6 capability bind (not a connection or listener)
is recorded separately. No downloads, external network, actual
cleanup/deletion, user files or player/preview claim.
"""
from __future__ import annotations
import argparse, hashlib, json, os, runpy, socket, subprocess, sys, tempfile, time, tkinter as tk, wave
from pathlib import Path
from tkinter import ttk
from unittest.mock import patch
from PIL import ImageGrab


def fingerprint(path):
    def git(*args):
        return subprocess.check_output(["git","-C",str(path),*args],text=True).strip()
    return {"commit":git("rev-parse","HEAD"),"tree":git("rev-parse","HEAD^{tree}"),
            "clean":not bool(git("status","--porcelain"))}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--source",type=Path,required=True)
    p.add_argument("--expect-commit",required=True)
    p.add_argument("--expect-tree",required=True)
    p.add_argument("--out",type=Path,required=True)
    p.add_argument("--surface",choices=("library","history"),required=True)
    p.add_argument("--theme",choices=("light","dark"),default="light")
    p.add_argument("--scale",type=float,default=1.3333)
    p.add_argument("--geometry",default="1280x820")
    a=p.parse_args()
    source=a.source.resolve();before=fingerprint(source)
    assert (before["commit"],before["tree"],before["clean"])==(a.expect_commit,a.expect_tree,True)
    assert Path(__file__).resolve().is_relative_to(source)
    out=a.out.resolve();out.mkdir(parents=True,exist_ok=False)
    report={"scope":__doc__,"surface":a.surface,"theme":a.theme,"sourceBefore":before,
            "checks":{},"observations":{},"opens":[],"modals":[],"screenshots":[],"forbiddenCalls":[],
            "setupProbes":[],"errors":[],"callbackErrors":[],"passed":False}
    def check(name,actual,expected=True):
        assert name not in report["checks"],name
        report["checks"][name]={"actual":actual,"expected":expected,"pass":actual==expected}
        print("PASS" if actual==expected else "FAIL",name,flush=True)
    phase={"name":"fixture/startup"}
    def safe_argument(value):
        # Record exact command/destination arguments, not environment values,
        # socket object internals, credentials or arbitrary object repr.
        if isinstance(value,(str,int,float,bool)) or value is None:return value
        if isinstance(value,Path):return str(value)
        if isinstance(value,(list,tuple)):return [safe_argument(item) for item in value]
        if isinstance(value,bytes):return {"type":"bytes","size":len(value)}
        return {"type":type(value).__name__}
    def blocked(kind):
        def forbidden(*args,**kwargs):
            import traceback
            selected={k:safe_argument(kwargs[k]) for k in ("args","cwd","shell","executable","host","port") if k in kwargs}
            report["forbiddenCalls"].append({"kind":kind,"phase":phase["name"],"arguments":[safe_argument(v) for v in args],
                "kwargs":selected,"stack":[{"file":x.filename,"line":x.lineno,"function":x.name}
                    for x in traceback.extract_stack(limit=16)[:-1]]})
            raise AssertionError("No actual external handoff or network in this run: "+kind)
        return forbidden
    real_bind=socket.socket.bind
    def guarded_bind(sock,address,*args,**kwargs):
        # urllib3 initializes HAS_IPV6 by creating an AF_INET6 stream
        # socket, binding ::1:0 and immediately closing it. The original
        # instrumented report proved that exact dependency callsite.
        # Never permit a second bind, a listener, any other address, or use
        # during native actions. This is not an external network operation.
        caller=sys._getframe(1)
        if (phase["name"]=="import-production-entrypoint" and
                caller.f_globals.get("__name__")=="urllib3.util.connection" and
                caller.f_code.co_name=="_has_ipv6" and
                Path(caller.f_code.co_filename).name=="connection.py" and
                sock.family==socket.AF_INET6 and sock.type==socket.SOCK_STREAM and
                type(address) is tuple and address==("::1",0) and not args and not kwargs and
                not report["setupProbes"]):
            observation={"kind":"urllib3 IPv6 capability bind","phase":phase["name"],
                         "module":caller.f_globals["__name__"],"function":caller.f_code.co_name,
                         "source":caller.f_code.co_filename,"line":caller.f_lineno,
                         "family":str(sock.family.name),"socketType":str(sock.type.name),
                         "address":list(address)}
            report["setupProbes"].append(observation)
            try:
                result=real_bind(sock,address)
                observation["result"]="bound-loopback-ephemeral"
                observation["boundAddress"]=list(sock.getsockname())
                return result
            except OSError as exc:
                observation["result"]="ipv6-unavailable"
                observation["errno"]=exc.errno
                raise
        return blocked("socket.socket.bind")(sock,address,*args,**kwargs)
    def identity(path):
        stat=path.stat()
        return {"sha256":hashlib.sha256(path.read_bytes()).hexdigest(),"size":stat.st_size,
                "inode":stat.st_ino,"device":stat.st_dev,"mtimeNs":stat.st_mtime_ns}
    sys.path[:0]=[str(source/"scripts"),str(source/"local-engine")]
    app=pointer=None;modal_after=None;original_init=tk.Tk.__init__
    try:
        with tempfile.TemporaryDirectory(prefix="r129-owned-native-alias-") as tmp:
            base=Path(tmp)
            from native_test_runtime import isolated_runtime, task_center_model_values
            os.environ.update(isolated_runtime(base/"runtime"))
            for key,name in (("HOME","home"),("XDG_CONFIG_HOME","config"),("XDG_CACHE_HOME","cache"),
                             ("XDG_DATA_HOME","data-home"),("XDG_STATE_HOME","state-home"),("TMPDIR","tmp")):
                directory=base/name;directory.mkdir();os.environ[key]=str(directory)
            os.environ.update({k:"http://127.0.0.1:9" for k in ("HTTP_PROXY","HTTPS_PROXY","ALL_PROXY",
                                                                "http_proxy","https_proxy","all_proxy")})
            os.environ.update(NO_PROXY="127.0.0.1,localhost",no_proxy="127.0.0.1,localhost")
            os.environ["GALAXY_REDUCE_MOTION"]="1"
            from desktop_appearance import save_mode
            save_mode(a.theme)
            def scaled(w,*args,**kw):
                original_init(w,*args,**kw);w.tk.call("tk","scaling",a.scale)
            tk.Tk.__init__=scaled
            with (patch.object(socket,"getaddrinfo",blocked("socket.getaddrinfo")),
                  patch.object(socket,"create_connection",blocked("socket.create_connection")),
                  patch.object(socket.socket,"connect",blocked("socket.socket.connect")),
                  patch.object(socket.socket,"connect_ex",blocked("socket.socket.connect_ex")),
                  patch.object(socket.socket,"listen",blocked("socket.socket.listen")),
                  patch.object(socket.socket,"sendto",blocked("socket.socket.sendto")),
                  patch.object(socket.socket,"bind",guarded_bind)):
                phase["name"]="import-production-entrypoint"
                import entrypoint, desktop_extras as extras
                from job_history import append_history,load_history,_history_path
                from media_library import list_media_items,resolve_media_item_path,media_library_summary
                from desktop_design_tokens import THEME_MODE
                engine=entrypoint.engine
                downloads=engine.default_download_dir()
                assert downloads.resolve().is_relative_to(base.resolve()),downloads
                dirs={key:downloads/("owned-"+key) for key in ("alpha","beta")}
                for directory in dirs.values():directory.mkdir()
                files={k:p/"same.wav" for k,p in dirs.items()}
                for key,nframes in (("alpha",8000),("beta",4000)):
                    with wave.open(str(files[key]),"wb") as w:
                        w.setnchannels(1);w.setsampwidth(2);w.setframerate(8000);w.writeframes(bytes(nframes*2))
                    with wave.open(str(files[key]),"rb") as w:
                        assert (w.getnchannels(),w.getsampwidth(),w.getframerate(),w.getnframes())==(1,2,8000,nframes)
                        assert w.readframes(nframes)==bytes(nframes*2)
                ids={"alpha":"a"*32,"beta":"b"*32}
                titles={"alpha":"Owned Alpha same-name audio","beta":"Owned Beta same-name audio"}
                hosts={k:k+".owned.example.invalid" for k in files}
                original={k:identity(v) for k,v in files.items()}
                check("owned_silent_same_basename_distinct_real_identity",
                      files["alpha"].name==files["beta"].name and files["alpha"].parent!=files["beta"].parent
                      and original["alpha"]["sha256"]!=original["beta"]["sha256"])
                phase["name"]="write-owned-fixture-history"
                for index,k in enumerate(("alpha","beta")):
                    row={"id":ids[k],"state":"completed","label":titles[k],"fileName":files[k].name,
                         "filePath":str(files[k]),"sourceUrl":"https://"+hosts[k]+"/owned",
                         "sourceHost":hosts[k],"finishedAt":f"2026-12-27T00:00:0{index}Z",
                         "durationSeconds":1 if k=="alpha" else .5,"videoQuality":"audio","collectionMode":"single"}
                    assert append_history(engine,row) is not None
                history=_history_path(engine)
                assert history.resolve().is_relative_to(base.resolve())
                history_original=history.read_bytes()
                check("actual_history_two_original_distinct_complete_paths",
                      {row["id"]:row["filePath"] for row in load_history(engine)},
                      {ids[k]:str(files[k]) for k in files})
                report["observations"]["fixtures"]={k:{"path":str(files[k]),"identity":original[k],
                                                     "historyId":ids[k],"title":titles[k],"sourceHost":hosts[k]} for k in files}
                # No service is needed for the local, production native UI.
                # Isolate only its socket boundary; actual widgets, presenters,
                # selection, refresh, history and path resolvers remain intact.
                phase["name"]="actual-native-window-construction"
                with patch.object(engine.LocalBridge,"start",return_value=None) as no_bridge:
                    app=engine.EngineWindow(None)
                check("production_native_window_without_bridge_socket",
                      no_bridge.call_count==1 and app.bridge._server is None and THEME_MODE==a.theme)
                app.report_callback_exception=lambda *exc:report["callbackErrors"].append(str(exc[1]))
                app.tk.createcommand("bgerror",lambda msg:report["callbackErrors"].append(str(msg)))
                helper=runpy.run_path(str(source/"scripts/test-native-media-cleanup-batch-ui.py"))
                chrome_helper=runpy.run_path(str(source/"scripts/test-native-visual-quality.py"))
                pointer=helper["Pointer"]()
                descendants,bounds,fully_visible=helper["descendants"],helper["bounds"],helper["fully_visible"]
                reveal=chrome_helper["reveal"]
                sw,sh=app.winfo_screenwidth(),app.winfo_screenheight()
                report["observations"]["screen"]=[sw,sh]
                app.geometry(f"{min(1440,sw-20)}x{min(940,sh-20)}+0+0")
                def settle(seconds=.15):
                    until=time.monotonic()+seconds
                    while time.monotonic()<until:
                        app.update();time.sleep(.004)
                def physical(w,top):
                    l,t,r,b=bounds(w)
                    return 0<=l<r<=sw and 0<=t<b<=sh and fully_visible(w,top)
                def raw_click(x,y):
                    assert 0<=x<sw and 0<=y<sh,(x,y)
                    assert pointer.xtst.XTestFakeMotionEvent(pointer.d,-1,int(x),int(y),0)
                    assert pointer.xtst.XTestFakeButtonEvent(pointer.d,1,1,0)
                    assert pointer.xtst.XTestFakeButtonEvent(pointer.d,1,0,0)
                    pointer.x11.XSync(pointer.d,0)
                def click(w,top):
                    assert physical(w,top),("unreachable",str(w),bounds(w))
                    action=begin_modal_action(str(w.cget("text")) if "text" in w.keys() else str(w))
                    l,t,r,b=bounds(w);raw_click((l+r)//2,(t+b)//2);settle(.22)
                    finish_modal_action(action)
                    return action
                def shot(name):
                    filename=name+".png";ImageGrab.grab(xdisplay=os.environ["DISPLAY"]).save(out/filename)
                    report["screenshots"].append(filename)
                def tdesc(path):
                    for node in app.tk.splitlist(app.tk.call("winfo","children",path)):
                        yield str(node);yield from tdesc(node)
                def metric(path,key):
                    return int(app.tk.call("winfo",key,path))
                modal_seen={}
                modal_generation=0
                modal_action=None
                modal_runs=[]
                report["observations"]["modalActionGenerations"]=modal_runs
                def visible_messageboxes():
                    return [node for node in tdesc(".") if node.endswith("__tk__messagebox")
                            and metric(node,"viewable") and metric(node,"width")>=2]
                def begin_modal_action(label):
                    nonlocal modal_generation,modal_action
                    # A Tk messagebox commonly reuses exactly the same Tcl
                    # pathname on consecutive actions. Do not carry a "seen"
                    # or dismissed receipt from the previous actual click.
                    assert not visible_messageboxes(),("previous native modal still visible",label)
                    modal_generation+=1
                    modal_seen.clear()
                    modal_action={"generation":modal_generation,"phase":phase["name"],"button":label,
                                  "start":time.monotonic(),"firstNoticeIndex":len(report["modals"])}
                    modal_runs.append(modal_action)
                    return modal_action
                def finish_modal_action(action):
                    remaining=visible_messageboxes()
                    action["remainingVisibleNativeModals"]=remaining
                    action["noticeIndexes"]=list(range(action["firstNoticeIndex"],len(report["modals"])))
                    action["closed"]=not remaining
                    for index in action["noticeIndexes"]:
                        record=report["modals"][index]
                        record["closedAfterAction"]=not remaining
                        assert record["generation"]==action["generation"],(record,action)
                    action["elapsedMs"]=round((time.monotonic()-action["start"])*1000,2)
                    assert not remaining,("native modal did not close after actual OK",remaining)
                def observe_modal():
                    nonlocal modal_after
                    modal_after=None
                    active=set()
                    try:
                        for modal in visible_messageboxes():
                            key=(modal_generation,modal)
                            active.add(key)
                            now=time.monotonic()
                            state=modal_seen.setdefault(key,{"first":now,"record":None,"lastAttempt":0.0})
                            if now-state["first"]<.10:continue
                            record=state["record"]
                            if record is not None and now-state["lastAttempt"]<.40:continue
                            texts=[];ok=None
                            for child in tdesc(modal):
                                cls=str(app.tk.call("winfo","class",child))
                                if "Label" in cls:
                                    try:
                                        value=str(app.tk.call(child,"cget","-text"))
                                        if value:texts.append(value)
                                    except tk.TclError:pass
                                if cls in ("Button","TButton"):
                                    if child.endswith(".ok") or str(app.tk.call(child,"cget","-text")) in ("OK","确定"):
                                        ok=child
                            if ok is None and now-state["first"]<.8:continue
                            x,y,w,h=(metric(modal,k) for k in ("rootx","rooty","width","height"))
                            if record is None:
                                record={"generation":modal_generation,"phase":phase["name"],
                                        "trigger":modal_action["button"] if modal_action else "unassociated",
                                        "nativePath":modal,"text":"\n".join(texts),"bounds":[x,y,x+w,y+h],
                                        "physical":0<=x and 0<=y and x+w<=sw and y+h<=sh,
                                        "okPhysical":False,"actualOkClicks":[],"fallbackEscape":False,
                                        "closedAfterAction":False}
                                report["modals"].append(record);state["record"]=record
                                shot("actual-native-notice-"+str(len(report["modals"])))
                            if ok is not None:
                                ox,oy,ow,oh=(metric(ok,k) for k in ("rootx","rooty","width","height"))
                                px,py=ox+ow//2,oy+oh//2
                                hit=str(app.tk.call("winfo","containing",px,py))
                                physical_ok=(0<=ox and 0<=oy and ox+ow<=sw and oy+oh<=sh and hit==ok)
                                record["okPhysical"]=physical_ok
                                record["okBounds"]=[ox,oy,ox+ow,oy+oh]
                                if physical_ok and len(record["actualOkClicks"])<3:
                                    raw_click(px,py)
                                    record["actualOkClicks"].append({"point":[px,py],"nativeHit":hit,
                                        "nativeButton":str(ok),"time":now})
                                    state["lastAttempt"]=now
                                    continue
                            # A broken/unreachable native modal is a RED
                            # diagnostic, never a successful acknowledgement.
                            # Real Escape is solely a failure recovery gesture;
                            # the gate below rejects any Escape fallback.
                            record["fallbackEscape"]=True
                            state["lastAttempt"]=now
                            pointer.key("Escape")
                    except Exception as exc:
                        report["callbackErrors"].append("native modal observer: "+repr(exc))
                    finally:
                        for stale in set(modal_seen)-active:modal_seen.pop(stale,None)
                        modal_after=app.after(30,observe_modal)
                def capture_open(path,*,select_file=False):
                    requested=Path(path)
                    # Record the attempted handoff before any validation.
                    # A caught fixture assertion must never masquerade as
                    # an absence of an attempted launch.
                    record={"requested":str(requested),"selectFile":bool(select_file)}
                    report["opens"].append(record)
                    resolved=requested.resolve(strict=True)
                    record["resolved"]=str(resolved)
                    assert requested.is_relative_to(downloads) and resolved.is_relative_to(downloads),requested
                    assert resolved in files.values(),resolved
                    # This is the final production OS boundary; no process
                    # or actual playback/preview/cleanup occurs.
                    record.update(effectiveLinuxTarget=str(resolved.parent if select_file else resolved),
                                  identity=identity(resolved))
                    return None
                with (patch.object(extras,"_open_path",side_effect=capture_open),
                      patch.object(subprocess,"Popen",blocked("subprocess.Popen"))):
                    phase["name"]="native-root-idle-and-entry"
                    app.focus_force();settle(.28)
                    modal_after=app.after(30,observe_modal)
                    if a.surface=="library":
                        opener=app._media_library_button
                        if not opener.winfo_viewable() and getattr(app,"_compact_workbench_switch",None) is not None:
                            switch=app._compact_workbench_switch
                            reveal(app,switch);settle(.08)
                            click(switch,app)
                        reveal(app,opener);settle(.10)
                        check("actual_native_library_entry_hit",physical(opener,app))
                        click(opener,app);dialog=app._media_library_window
                        check("actual_native_library_presenter_open",dialog is not None and "媒体库" in dialog.title())
                    else:
                        opener=app._history_button
                        reveal(app,opener);settle(.10)
                        check("actual_native_history_entry_hit",physical(opener,app))
                        click(opener,app);dialog=app._task_center_window
                        check("actual_production_task_center_history_route",dialog is not None and "任务中心" in dialog.title())
                    dialog.geometry(a.geometry+"+0+0");dialog.focus_force();settle(.30)
                    tree=next(w for w in descendants(dialog) if isinstance(w,ttk.Treeview))
                    buttons={str(w.cget("text")):w for w in descendants(dialog) if isinstance(w,tk.Button)}
                    opens_btn=buttons["打开文件"];locate_btn=buttons["定位文件"]
                    report["observations"]["actualButtons"]=[{"text":text,"bounds":list(bounds(w)),"mapped":bool(w.winfo_viewable())}
                                                            for text,w in buttons.items()]
                    report["observations"]["previewAndCleanupScope"]={"previewButtonPresent":any("预览" in s for s in buttons),
                        "cleanupButtonPresent":any("清理" in s for s in buttons),
                        "note":"No cleanup, preview or actual OS handoff is executed by this action audit."}
                    def row_label(iid):
                        return tree.set(iid,"raw_title") if a.surface=="library" else task_center_model_values(tree,iid)[1]
                    def matches(k):
                        expected=titles[k] if a.surface=="library" else hosts[k]
                        return [iid for iid in tree.get_children() if row_label(iid)==expected]
                    def select(k):
                        rows=matches(k);assert len(rows)==1,(k,rows)
                        iid=rows[0];x,y,w,h=map(int,tree.bbox(iid))
                        px=tree.winfo_rootx()+x+min(18,w//2);py=tree.winfo_rooty()+y+h//2
                        assert tree.winfo_containing(px,py) is tree and tree.identify_row(py-tree.winfo_rooty())==iid
                        raw_click(px,py);settle(.14)
                        assert tree.selection()==(iid,) and tree.focus()==iid,(tree.selection(),tree.focus(),iid)
                        return iid
                    def observe_rows():
                        return [{"iid":iid,"identityLabel":row_label(iid),"values":list(map(str,tree.item(iid,"values")))}
                                for iid in tree.get_children()]
                    if a.surface=="library":
                        items=list_media_items(engine,limit=500)
                        item_ids={k:next(row["id"] for row in items if row["title"]==titles[k]) for k in files}
                        check("real_distinct_library_ids_same_basename",
                              len(items)==2 and len(set(item_ids.values()))==2 and all(
                                  resolve_media_item_path(engine,item_ids[k])==files[k] for k in files))
                    check("both_legal_same_name_rows_are_real_and_distinct",
                          len(tree.get_children())==2 and all(len(matches(k))==1 for k in files))
                    control_before=[]
                    for key in ("alpha","beta"):
                        phase["name"]="legal-"+key+"-actual-actions"
                        iid=select(key)
                        check(key+"_legal_original_controls_physically_enabled",all(physical(b,dialog) and str(b.cget("state"))!="disabled"
                                                                                    for b in (opens_btn,locate_btn)))
                        control_before.append({"key":key,"selected":list(tree.selection()),"rawIdentity":row_label(iid),
                                               "row":list(map(str,tree.item(iid,"values")))})
                        start=len(report["opens"]);click(opens_btn,dialog);click(locate_btn,dialog)
                        check(key+"_legal_same_name_exact_two_handoffs",
                              [(o["requested"],o["resolved"],o["selectFile"],o["identity"]) for o in report["opens"][start:]],
                              [(str(files[key]),str(files[key]),False,original[key]),
                               (str(files[key]),str(files[key]),True,original[key])])
                    report["observations"]["legalSelections"]=control_before
                    iid=select("alpha")
                    shot("before-alias-actual-alpha-selection")
                    before_alias={"selection":list(tree.selection()),"row":row_label(iid),"rows":observe_rows(),
                                  "openState":str(opens_btn.cget("state")),"locateState":str(locate_btn.cget("state"))}
                    phase["name"]="actual-selected-alpha-alias-replacement"
                    moved=base/"owned-alpha-original-preserved.wav"
                    files["alpha"].rename(moved)
                    files["alpha"].symlink_to(files["beta"])
                    alias_created=time.monotonic()
                    check("real_alias_replacement_after_original_row_was_visible",
                          files["alpha"].is_symlink() and files["alpha"].resolve(strict=True)==files["beta"]
                          and identity(moved)==original["alpha"] and identity(files["beta"])==original["beta"])
                    if a.surface=="history":
                        # Deliberately do not settle/update or reselect between
                        # replacing the file and this explicit XTest click.
                        # Record the still-enabled, actually selected original
                        # action before the asynchronous history timer pumps.
                        phase["name"]="history-immediate-click-before-test-event-pump"
                        immediate={"selected":list(tree.selection()),"row":row_label(iid),
                                   "enabled":str(opens_btn.cget("state"))!="disabled",
                                   "physical":physical(opens_btn,dialog)}
                        report["observations"]["historyImmediateBeforeClick"]=immediate
                        check("history_immediate_attempt_observes_old_enabled_alpha_selection",
                              immediate["selected"]==[iid] and immediate["row"]==hosts["alpha"]
                              and immediate["enabled"] and immediate["physical"])
                        prior=len(report["opens"])
                        immediate["elapsedBeforeRealClickMs"]=round((time.monotonic()-alias_created)*1000,3)
                        action_run=click(opens_btn,dialog)
                        immediate["actionGeneration"]=action_run["generation"]
                        immediate["stateAfterClick"]=str(opens_btn.cget("state"))
                        check("history_immediate_replaced_alpha_open_never_handoffs",report["opens"][prior:],[])
                        # Let the genuine 750ms task-center timer repaint its
                        # historical paths. A stale-action comparison alone
                        # must not merely defer an alias handoff to next click.
                        settle(1.10)
                        if not (len(matches("alpha"))==1 and tree.selection()==tuple(matches("alpha"))):
                            select("alpha")
                    else:
                        # No re-sync yet: stale visible row, actual click
                        # must revalidate its own SQLite path by exact item ID.
                        settle(.10)
                    after_alias={"selection":list(tree.selection()),"rows":observe_rows(),
                                 "openState":str(opens_btn.cget("state")),"locateState":str(locate_btn.cget("state"))}
                    report["observations"]["beforeAlias"]=before_alias
                    report["observations"]["afterAliasBeforeActions"]=after_alias
                    check("alpha_identity_still_the_actual_selected_row",
                          bool(tree.selection()) and row_label(tree.selection()[0])==(titles["alpha"] if a.surface=="library" else hosts["alpha"]))
                    shot("after-alias-real-selected-alpha")
                    start=len(report["opens"]);modal_start=len(report["modals"])
                    for action,control in (("open",opens_btn),("locate",locate_btn)):
                        phase["name"]="alias-alpha-actual-"+action
                        prior=len(report["opens"])
                        enabled=str(control.cget("state"))!="disabled"
                        target=physical(control,dialog)
                        report["observations"]["alias_"+action+"_control"]={"physical":target,"enabled":enabled,"bounds":list(bounds(control))}
                        # A disabled original action must not launch even if
                        # it is still physically present. Do not click another
                        # widget where an unavailable action used to be.
                        action_run=None
                        if target:action_run=click(control,dialog)
                        else:assert not enabled,("enabled alias action invisible",action)
                        check("replaced_alpha_"+action+"_never_handoffs_to_beta_or_alias",report["opens"][prior:],[])
                        if a.surface=="library":
                            notices=[report["modals"][i] for i in action_run["noticeIndexes"]] if action_run else []
                            # A stale enabled library action must provide a
                            # genuine retryable unavailability notice; a
                            # genuinely disabled control needs no modal.
                            check("replaced_alpha_"+action+"_native_unavailable_feedback_or_disabled",
                                  (not enabled and not notices) or (enabled and len(notices)==1
                                   and "媒体文件已不可用" in notices[0]["text"]
                                   and notices[0]["generation"]==action_run["generation"]
                                   and notices[0]["physical"] and notices[0]["okPhysical"]
                                   and bool(notices[0]["actualOkClicks"]) and notices[0]["closedAfterAction"]
                                   and not notices[0]["fallbackEscape"]))
                    check("all_explicit_alias_handoffs_blocked",report["opens"][start:],[])
                    report["observations"]["aliasNativeNotices"]=report["modals"][modal_start:]
                    shot("after-real-alias-action-attempts")
                    check("alias_attempts_never_modify_either_owned_media",
                          identity(moved)==original["alpha"] and identity(files["beta"])==original["beta"] and files["alpha"].is_symlink())
                    # The legitimate, separately indexed Beta must still
                    # work. Same-basename alone is never an access block.
                    phase["name"]="unrelated-beta-actual-open"
                    select("beta");prior=len(report["opens"]);click(opens_btn,dialog)
                    check("unrelated_legitimate_beta_still_opens_exact_own_path",
                          [(o["resolved"],o["identity"]) for o in report["opens"][prior:]],[(str(files["beta"]),original["beta"])])
                    if a.surface=="library":
                        phase["name"]="actual-library-sync-after-alias"
                        sync_btn=buttons["重新同步"];click(sync_btn,dialog)
                        settled=observe_rows();report["observations"]["afterActualLibraryResync"]=settled
                        check("actual_resync_no_phantom_or_relabelled_row",
                              sorted(row_label(x) for x in tree.get_children()),sorted(titles.values()))
                        alpha_rows=matches("alpha")
                        check("actual_resync_marks_original_alpha_missing",
                              len(alpha_rows)==1 and tree.set(alpha_rows[0],"state")=="缺失")
                        check("actual_resync_keeps_beta_available",
                              len(matches("beta"))==1 and tree.set(matches("beta")[0],"state")=="可用")
                        shot("after-actual-library-sync-with-alias")
                    # Restore by moving only the controlled alias out of the
                    # fixture's display location; no delete or cleanup action.
                    phase["name"]="restore-owned-original-and-actual-open"
                    parked=base/"parked-test-alias"
                    files["alpha"].rename(parked);moved.rename(files["alpha"])
                    check("exact_original_alpha_restored_and_beta_unchanged",
                          identity(files["alpha"])==original["alpha"] and identity(files["beta"])==original["beta"] and parked.is_symlink())
                    if a.surface=="library":click(sync_btn,dialog)
                    else:settle(1.10)
                    check("restored_actual_both_distinct_rows_once",
                          len(tree.get_children())==2 and all(len(matches(k))==1 for k in files))
                    if len(matches("alpha"))==1:
                        select("alpha")
                        prior=len(report["opens"])
                        if physical(opens_btn,dialog) and str(opens_btn.cget("state"))!="disabled":click(opens_btn,dialog)
                        check("restored_alpha_actual_open_returns_exact_original_identity",
                              [(o["resolved"],o["identity"]) for o in report["opens"][prior:]],[(str(files["alpha"]),original["alpha"])])
                    else:
                        check("restored_alpha_actual_open_returns_exact_original_identity",False)
                    shot("restored-original-alpha-after-actual-refresh")
                    check("historical_json_preserved_without_action_rewrites",history.read_bytes()==history_original)
                    check("no_download_admitted",not app.running)
    except Exception as exc:
        import traceback
        report["errors"].append(repr(exc));report["errors"].append(traceback.format_exc())
        print(traceback.format_exc(),flush=True)
        if app is not None:
            try:
                ImageGrab.grab(xdisplay=os.environ["DISPLAY"]).save(out/"exception.png")
                report["screenshots"].append("exception.png")
            except Exception:pass
    finally:
        tk.Tk.__init__=original_init
        if app is not None:
            if modal_after is not None:
                try:app.after_cancel(modal_after)
                except tk.TclError:pass
            try:app.destroy()
            except tk.TclError:pass
        if pointer is not None:pointer.close()
        after=fingerprint(source);report["sourceAfter"]=after
        check("exact_source_unchanged",after,before)
        check("zero_uncontrolled_tk_callback_errors",report["callbackErrors"],[])
        check("all_actual_native_notices_acknowledged_by_physical_ok_and_closed",
              all(rec["physical"] and rec["okPhysical"] and rec["actualOkClicks"]
                  and rec["closedAfterAction"] and not rec["fallbackEscape"]
                  for rec in report["modals"]))
        check("exact_single_dependency_ipv6_setup_probe",
              [(rec["phase"],rec["module"],rec["function"],rec["family"],rec["socketType"],rec["address"])
               for rec in report["setupProbes"]],
              [("import-production-entrypoint","urllib3.util.connection","_has_ipv6","AF_INET6","SOCK_STREAM",["::1",0])])
        # No external request, listener, action network or other unapproved
        # operation. The one local-only setup bind is disclosed above.
        check("zero_external_or_network_operations",report["forbiddenCalls"],[])
        check("no_fixture_exception",report["errors"],[])
        report["passed"]=bool(report["checks"]) and all(x["pass"] for x in report["checks"].values())
        (out/"report.json").write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf-8")
        print(json.dumps({"passed":sum(x["pass"] for x in report["checks"].values()),"total":len(report["checks"]),
                          "failed":[key for key,x in report["checks"].items() if not x["pass"]]},ensure_ascii=False))
    return int(not report["passed"])


if __name__=="__main__":
    raise SystemExit(main())
