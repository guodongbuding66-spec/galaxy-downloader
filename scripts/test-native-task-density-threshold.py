"""R125 test-only native density threshold audit; actual Tk/XTest, owned
isolated history and display-only recovery/provider/pending fixtures. No real
task execution, download, network, user file or new product code."""
from __future__ import annotations
import argparse, hashlib, json, os, runpy, subprocess, sys, tempfile, time, traceback
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import tkinter as tk
from tkinter import ttk
import tkinter.font as tkfont
from PIL import ImageGrab

FIELDS=("task_center.py","desktop_ui.py","_desktop_ui_impl.py","desktop_design_tokens.py",
        "desktop_manager.py","desktop_hooks.py","desktop_task_identity.py","job_history.py","pause_resume_policy.py")
COMMON="OWNED-R125 FAILED PAIR"
TITLE_A=COMMON+" ALPHA unique true title"
TITLE_B=COMMON+" BETA unique true title"
EXPECTED_PAIR_ACTIONS={"完成后暂停","原参数重试","智能重试","复制来源"}

def fingerprint(source):
    commit,tree=subprocess.check_output(["git","-C",str(source),"rev-parse","HEAD","HEAD^{tree}"],text=True).splitlines()
    return {"commit":commit,"tree":tree,"clean":not subprocess.check_output(["git","-C",str(source),"status","--porcelain"]),
            "files":{f:hashlib.sha256((source/"local-engine"/f).read_bytes()).hexdigest() for f in FIELDS}}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--source",required=True,type=Path);p.add_argument("--expect-commit",required=True);p.add_argument("--expect-tree",required=True)
    p.add_argument("--screens",required=True,type=Path);p.add_argument("--theme",required=True,choices=("light","dark"));p.add_argument("--scale",type=float,default=2.6667)
    p.add_argument("--matrix",choices=("full","extra","horizontal","800"),default="full")
    a=p.parse_args();source=a.source.resolve();out=a.screens.resolve();out.mkdir(parents=True,exist_ok=False)
    original=fingerprint(source);assert (original["commit"],original["tree"],original["clean"])==(a.expect_commit,a.expect_tree,True)
    sys.path[:0]=[str(source/"scripts"),str(source/"local-engine")]
    from native_test_runtime import isolated_runtime
    report={"scope":__doc__,"source_before":original,"theme":a.theme,"matrix":a.matrix,"checks":{},"observations":{},"errors":[],"unexpectedActions":[]}
    checks=report["checks"];obs=report["observations"];errors=report["errors"];attempted=report["unexpectedActions"]
    def check(k,v):checks[k]=bool(v);print("PASS" if v else "FAIL",k,flush=True)
    def forbidden(*_a,**_k):attempted.append("unexpected native operation");raise AssertionError("R125 is read-only")
    with tempfile.TemporaryDirectory(prefix="r125-owned-threshold-") as tmp:
        base=Path(tmp);os.environ.update(isolated_runtime(base/"runtime"))
        for k,v in (("HOME","home"),("XDG_CONFIG_HOME","config"),("XDG_CACHE_HOME","cache"),("XDG_DATA_HOME","data"),("XDG_STATE_HOME","state"),("TMPDIR","tmp")):
            folder=base/v;folder.mkdir(exist_ok=True);os.environ[k]=str(folder)
        os.environ.update(HTTP_PROXY="http://127.0.0.1:9",HTTPS_PROXY="http://127.0.0.1:9",ALL_PROXY="http://127.0.0.1:9",http_proxy="http://127.0.0.1:9",https_proxy="http://127.0.0.1:9",all_proxy="http://127.0.0.1:9",NO_PROXY="127.0.0.1,localhost",no_proxy="127.0.0.1,localhost")
        os.environ.setdefault("GALAXY_LOCAL_BRIDGE_PORT","19825")
        from desktop_appearance import save_mode
        save_mode(a.theme);orig=tk.Tk.__init__
        def scale(widget,*args,**kw):orig(widget,*args,**kw);widget.tk.call("tk","scaling",a.scale)
        tk.Tk.__init__=scale
        import entrypoint,task_center,job_history,desktop_manager
        from desktop_hooks import show_desktop_presenter
        from desktop_design_tokens import THEME_MODE
        from workspace_policy import save_workspace_preferences
        from pause_resume_policy import RECOVERY_READ_WARNING,RECOVERY_STORAGE_WARNING
        from aria2_transfer import Aria2TransferSnapshot,Aria2Progress
        from aria2_task_provider import register_aria2_session
        assert THEME_MODE==a.theme and Path(task_center.__file__).resolve().is_relative_to(source)
        helpers=runpy.run_path(str(source/"scripts/test-native-media-cleanup-batch-ui.py"))
        pointer=helpers["Pointer"]();desc=helpers["descendants"];bounds=helpers["bounds"];visible=helpers["fully_visible"]
        engine=entrypoint.engine;app=dialog=None
        def settle(s=.14):
            stop=time.monotonic()+s
            while time.monotonic()<stop:app.update();time.sleep(.004)
        def point(x,y,button=1,delay=.08):
            assert pointer.xtst.XTestFakeMotionEvent(pointer.d,-1,int(x),int(y),0)
            assert pointer.xtst.XTestFakeButtonEvent(pointer.d,button,1,0);assert pointer.xtst.XTestFakeButtonEvent(pointer.d,button,0,0)
            pointer.x11.XSync(pointer.d,0);settle(delay)
        def chord(mods,k,delay=.065):
            codes=[pointer.x11.XKeysymToKeycode(pointer.d,pointer.x11.XStringToKeysym(m.encode("ascii"))) for m in mods]
            for n in codes:assert pointer.xtst.XTestFakeKeyEvent(pointer.d,n,1,0)
            pointer.key(k)
            for n in reversed(codes):assert pointer.xtst.XTestFakeKeyEvent(pointer.d,n,0,0)
            pointer.x11.XSync(pointer.d,0);settle(delay)
        def shot(name):ImageGrab.grab(xdisplay=os.environ["DISPLAY"]).save(out/(name+".png"))
        try:
            with patch.object(engine.EngineWindow,"_run_job",forbidden):app=engine.EngineWindow(None)
            app._run_job=app.start_job=app.submit_bridge_job=forbidden
            app._submit_history_retry_job=app._submit_media_job=forbidden
            app.resume_job=app.discard_resume_job=app.pause_active_job=forbidden
            task_center.perform_local_task_action=forbidden;task_center.extras._open_path=forbidden
            app.report_callback_exception=lambda *e:errors.append(str(e[1]));app.tk.createcommand("bgerror",lambda msg:errors.append(str(msg)))
            sw,sh=app.winfo_screenwidth(),app.winfo_screenheight()
            assert (sw,sh)==((1024,768) if a.matrix in ("full","extra","horizontal") else (800,600)),(sw,sh)
            report["physicalScreen"]=[sw,sh];report["actualScale"]=float(app.tk.call("tk","scaling"))
            app.geometry(f"{min(sw-30,900)}x{min(sh-80,650)}+5+5");settle(.10)
            main_geometry=app.geometry()
            save_workspace_preferences(engine,{"historyEnabled":True,"historyLimit":300})
            cases={}
            for ident,title in (("a",TITLE_A),("b",TITLE_B)):
                record=job_history.append_history(engine,{"id":"r125-owned-"+ident,"state":"failed","fileName":title,
                        "sourceUrl":"https://owned-r125.invalid/"+ident+"?private=OWNED-R125-SECRET","videoQuality":"1080p",
                        "finishedAt":"2026-12-27T00:00:00Z","detail":"HTTP Error 503: Service Unavailable · "+("Owned actual diagnostic fragment "*6)+" R125-TECH-END-"+ident.upper(),
                        "retryPayload":{"sourceUrl":"https://owned-r125.invalid/"+ident,"videoQuality":"1080p","browser":"none"}})
                assert record and record["failureAdvice"] and record["failureLabel"] and record["retryable"] and record["smartRetryable"],record
                cases[ident]=record
            for i in range(14):
                assert job_history.append_history(engine,{"id":f"r125-filler-{i}","state":"completed","fileName":f"OWNED-R125 completed filler {i}",
                    "sourceUrl":"https://owned-r125.invalid/filler","videoQuality":"720p","finishedAt":"2026-12-27T00:00:00Z","detail":"Owned filler"})
            # One distinct native resume + real provider projection; this is
            # local presentation-only, with all mutating actions disallowed.
            original_resume=app.get_resume_state_snapshot
            resume_fixture={"id":"r125-resume","state":"interrupted","label":"OWNED-R125 Native Recovery Unique",
                            "sourceHost":"resume-owned-r125.invalid","videoQuality":"best","progress":42,"resumeMode":"restart"}
            modes={"blocked":False,"retained":False,"pending":False}
            def snapshot():
                copied=dict(resume_fixture)
                if modes["retained"]:copied["recoveryStorageWarning"]=RECOVERY_STORAGE_WARNING
                return [copied],modes["blocked"]
            app.get_resume_state_snapshot=snapshot
            checkpoint=base/"owned-checkpoint";checkpoint.mkdir()
            class OwnedSession:
                options=SimpleNamespace(source="https://owned-r125.invalid/aria2",file_name="OWNED-R125 Aria Integrity Unique")
                def snapshot(self):return Aria2TransferSnapshot("paused",1,3,Aria2Progress(12,"1MiB","5s",1),checkpoint,direct_without_sha=True,restart_required=True,checkpoint_directory=checkpoint)
                def local_output_location(self):return checkpoint
                pause=resume=cancel=retry=forbidden
            provider=OwnedSession();provider.task_id=register_aria2_session(provider,title="OWNED-R125 Aria Integrity Unique")
            original_retry_status=desktop_manager._history_retry_status
            def pending_status(window,item):
                if modes["pending"] and window is app and item and item.get("id")==cases["a"]["id"]:
                    return True,desktop_manager._HISTORY_RETRY_PENDING_TEXT
                return original_retry_status(window,item)
            desktop_manager._history_retry_status=pending_status
            report["fixtureScope"]="actual isolated persisted history; display-only resume/provider/pending metadata, no real task started"
            with patch("socket.getaddrinfo",side_effect=forbidden),patch("socket.create_connection",side_effect=forbidden):
                start_size="900x580" if a.matrix in ("full","extra","horizontal") else "770x520"
                show_desktop_presenter(app,"history");dialog=app._task_center_window;dialog.geometry(start_size+"+5+5");settle(.45)
                tree=next(w for w in desc(dialog) if isinstance(w,ttk.Treeview));detail=next(w for w in desc(dialog) if isinstance(w,tk.Text))
                search=next(w for w in desc(dialog) if isinstance(w,tk.Entry));buttons=[w for w in desc(dialog) if isinstance(w,tk.Button)];assert len(buttons)==14
                style=ttk.Style(dialog);font=tkfont.Font(master=detail,font=detail.cget("font"))
                initial_font=font.actual()
                initial_body_font=tkfont.Font(master=tree,font=style.lookup(str(tree.cget("style")),"font")).actual()
                main_geometry=app.geometry() # measure stable existing parent before all native window changes
                def hit(w):
                    l,t,r,b=bounds(w)
                    return bool(w.winfo_viewable() and 0<=l<r<=sw and 0<=t<b<=sh and visible(w,dialog) and app.winfo_containing((l+r)//2,(t+b)//2) is w)
                def query(text):
                    assert hit(search);l,t,r,b=bounds(search);point((l+r)//2,(t+b)//2)
                    chord(["Control_L"],"a");chord([],"BackSpace")
                    if search.get(): # native X11 Entry selection via actual Home/Shift+End
                        chord([],"Home");chord(["Shift_L"],"End");chord([],"BackSpace")
                    if text:app.clipboard_clear();app.clipboard_append(text);chord(["Control_L"],"v")
                    assert search.get()==text,(search.get(),text);settle(.15)
                def model():
                    q=search.get().strip().lower()
                    return [r for r in task_center._task_rows(app,engine) if task_center._matches_filter(r,"",q)]
                def complete_rows():
                    result=[]
                    for iid in tree.get_children():
                        b=tree.bbox(iid,"state")
                        if b:
                            x,y,w,h=b;px=tree.winfo_rootx()+x+min(w//2,12);py=tree.winfo_rooty()+y+h//2
                            rowheight=int(style.lookup(str(tree.cget("style")),"rowheight"))
                            full=0<=y and y+h<=tree.winfo_height() and h>=rowheight and 0<=px<sw and 0<=py<sh and app.winfo_containing(px,py) is tree and tree.identify_row(y+h//2)==iid
                            result.append({"iid":iid,"bbox":b,"full":bool(full)})
                    return result
                def choose_exact(title):
                    rows=model();children=tuple(tree.get_children())
                    assert len(rows)==len(children), (len(rows),len(children),search.get())
                    match=[(i,r) for i,r in zip(children,rows) if str(r.get("labelDetail") or r.get("label"))==title]
                    assert len(match)==1,(title,match)
                    iid,row=match[0];tree.see(iid);settle(.12)
                    b=tree.bbox(iid,"state")
                    if not b or not any(p["iid"]==iid and p["full"] for p in complete_rows()):return None,row
                    x,y,w,h=b;point(tree.winfo_rootx()+x+min(w//2,12),tree.winfo_rooty()+y+h//2)
                    selected=tree.selection()==(iid,) and tree.focus()==iid and dialog.focus_displayof() is tree
                    # Independent actual content confirms correct physical row,
                    # not just model/iid zip or a clipped title fragment.
                    return (iid if selected and title in detail.get("1.0","end-1c") else None),row
                def advice_geometry(expected):
                    raw=detail.get("1.0","end-1c");start=detail.search(expected,"1.0",stopindex="end",exact=True)
                    if not start:return {"full":False,"found":False}
                    n=sum(2 if ord(c)>0xffff else 1 for c in expected);end=detail.index(start+f"+{n}c")
                    assert detail.get(start,end)==expected
                    last=detail.index(end+"-1c")
                    inset_x=sum(detail.winfo_pixels(detail.cget(k)) for k in ("borderwidth","highlightthickness","padx"))
                    inset_y=sum(detail.winfo_pixels(detail.cget(k)) for k in ("borderwidth","highlightthickness","pady"))
                    linespace=tkfont.Font(master=detail,font=detail.cget("font")).metrics("linespace")
                    def full(b):return bool(b and b[3]>=linespace and b[0]>=inset_x and b[0]+b[2]<=detail.winfo_width()-inset_x and b[1]>=inset_y and b[1]+b[3]<=detail.winfo_height()-inset_y)
                    lines=[];cur=detail.index(start+" display linestart")
                    while len(lines)<160 and detail.compare(cur,"<=",last):
                        box=detail.dlineinfo(cur);lines.append({"index":cur,"bbox":box,"full":full(box)})
                        nxt=detail.index(cur+"+1 display lines display linestart")
                        if not detail.compare(nxt,">",cur):break
                        cur=nxt
                    runs=list(map(str,detail.tag_ranges("advice")))
                    tagged=any(detail.compare(x,"<=",start) and detail.compare(y,">=",end) for x,y in zip(runs[::2],runs[1::2]))
                    boxes=[detail.bbox(start),detail.bbox(last)]
                    coverage=bool(lines and lines[-1]["index"]==detail.index(last+" display linestart"))
                    return {"found":True,"full":bool(coverage and tagged and all(l["full"] for l in lines) and all(full(b) for b in boxes) and detail.yview()[0]<=.001),
                            "completeTag":tagged,"allLinesCovered":coverage,"lines":lines,"glyphs":boxes,"linespace":linespace,"yview":detail.yview(),"rect":bounds(detail),
                            "originalAdviceExact":expected in raw}
                def snapshot_ui():
                    count_text=task_center._summary_text(task_center._task_rows(app,engine))
                    def label_text(w):
                        var=str(w.cget("textvariable") or "")
                        return str(w.getvar(var)) if var else str(w.cget("text") or "")
                    summary=[w for w in desc(dialog) if isinstance(w,tk.Label) and label_text(w)==count_text]
                    return {"dialog":bounds(dialog),"tree":bounds(tree),"detail":bounds(detail),"rows":complete_rows(),"xview":tree.xview(),"yview":tree.yview(),
                            "children":tree.get_children(),"selection":tree.selection(),"cursor":tree.focus(),"focus":str(dialog.focus_displayof()),"detailText":detail.get("1.0","end-1c"),
                            "summary":{"exact":len(summary)==1,"text":count_text,"visible":bool(summary and summary[0].winfo_viewable() and summary[0].winfo_width()>=summary[0].winfo_reqwidth() and summary[0].winfo_height()>=summary[0].winfo_reqheight() and visible(summary[0],dialog))},
                            "actions":[{"label":str(w.cget("text")),"path":str(w),"enabled":str(w.cget("state"))!="disabled","mapped":bool(w.winfo_ismapped()),
                                        "hit":hit(w),"width":w.winfo_width(),"requiredWidth":w.winfo_reqwidth(),"height":w.winfo_height(),"rect":bounds(w)} for w in buttons]}
                def audit(name,minimum,expected_actions=None,advice=None,expected_title=None,expected_iid=None,expect_dense=None):
                    g=snapshot_ui();obs[name]=g
                    active=[x for x in g["actions"] if x["enabled"]];mapped=[x for x in g["actions"] if x["mapped"]]
                    rowset=[r["iid"] for r in g["rows"] if r["full"]]
                    check(name+"_physical_dialog",0<=g["dialog"][0]<g["dialog"][2]<=sw and 0<=g["dialog"][1]<g["dialog"][3]<=sh)
                    check(name+"_actual_full_table_rows",len(rowset)>=minimum)
                    check(name+"_all_eligible_buttons_native_44_hit",bool(active) and all(x["mapped"] and x["hit"] and x["height"]>=44 and x["width"]>=x["requiredWidth"] for x in active))
                    check(name+"_complete_summary",g["summary"]["exact"] and g["summary"]["visible"])
                    check(name+"_font_and_main_geometry_unchanged",tkfont.Font(master=detail,font=detail.cget("font")).actual()==initial_font
                          and tkfont.Font(master=tree,font=style.lookup(str(tree.cget("style")),"font")).actual()==initial_body_font and app.geometry()==main_geometry)
                    if expected_actions is not None:check(name+"_original_expected_actions",{v["label"] for v in active}==expected_actions)
                    if expect_dense is not None:
                        if expect_dense:check(name+"_existing_dense_action_surface",all(v["enabled"] or v["label"]==desktop_manager._HISTORY_RETRY_PENDING_BUTTON for v in mapped))
                        else:check(name+"_normal_all14_controls",len(mapped)==14)
                    if expected_iid is not None:
                        check(name+"_same_visible_selected_cursor",g["selection"]==(expected_iid,) and g["cursor"]==expected_iid and expected_iid in rowset and dialog.focus_displayof() is tree)
                    if expected_title is not None:check(name+"_exact_full_title",expected_title in g["detailText"])
                    if advice is not None:
                        g["advice"]=advice_geometry(advice);check(name+"_entire_native_advice_first_screen",g["advice"]["full"])
                    if minimum==2 and len(g["children"])==2:check(name+"_both_filtered_rows_physically_viewable",g["yview"]==(0.0,1.0) and rowset==list(g["children"]))
                    return g
                query(COMMON);assert len(model())==2 and len(tree.get_children())==2
                iid,row=choose_exact(TITLE_A)
                assert iid is not None,"Initial physical pair selection is a fixture prerequisite"
                advice=cases["a"]["failureLabel"]+"："+cases["a"]["failureAdvice"]
                normal=audit("00-initial-pair",2,EXPECTED_PAIR_ACTIONS,advice,TITLE_A,iid,a.matrix=="800");shot("00-initial-pair")
                original_children=tree.get_children();original_text=detail.get("1.0","end-1c")
                original_sizes=[("01-770x580","770x580"),("02-770x570","770x570"),("03-770x600","770x600"),("04-770x649","770x649"),
                       ("05-770x650","770x650"),("06-770x700","770x700"),("07-820x580","820x580"),
                       ("08-874x580","874x580"),("09-875x580","875x580")]
                edge_sizes=[("E01-889x580","889x580"),("E02-899x580","899x580"),("E03-900x580","900x580"),("E04-901x580","901x580"),
                       ("E05-900x570","900x570"),("E06-900x550","900x550"),("E07-900x520","900x520"),
                       ("E08-901x520","901x520"),("E09-920x520","920x520"),("E10-920x550","920x550"),
                       ("E11-940x520","940x520"),("E12-940x580","940x580")]
                sizes=((original_sizes if a.matrix=="full" else [])+edge_sizes+[("10-900x580-restored","900x580")]) if a.matrix in ("full","extra") else []
                for name,geom in sizes:
                    dialog.geometry(geom+"+5+5");settle(.40)
                    actual=dialog.geometry().split("+")[0]
                    check(name+"_exact_native_geometry",actual==geom)
                    # These modes reflect actual baseline capacity, not
                    # an assumed width threshold. 889/899px previously
                    # fit two complete rows/advice and must retain all 14.
                    # At 770x700 baseline summary was clipped; either mode
                    # is acceptable only with physically full summary,
                    # rows, suggestion and all enabled actions.
                    expect_dense=(None if geom=="770x700" else geom in {
                        "770x580","770x570","770x600","770x649","770x650","820x580","874x580","875x580",
                        "900x550","900x520","901x520","920x520","920x550","940x520"})
                    g=audit(name,2,EXPECTED_PAIR_ACTIONS,advice,TITLE_A,iid,expect_dense)
                    check(name+"_same_iids_and_exact_technical_content",tree.get_children()==original_children and g["detailText"]==original_text)
                    if name.endswith("restored"):
                        check(name+"_original_viewports_restored",g["xview"]==normal["xview"] and g["yview"]==normal["yview"])
                    shot(name)
                if a.matrix in ("full","horizontal"):
                    from native_test_runtime import task_center_model_values
                    dialog.geometry("900x570+5+5");settle(.35)
                    pre=audit("H00-before-real-column-drag",2,EXPECTED_PAIR_ACTIONS,advice,TITLE_A,iid,False)
                    old_source_width=int(tree.column("source","width"));old_children=tree.get_children()
                    hbar=next(w for w in tree.master.winfo_children() if isinstance(w,ttk.Scrollbar) and str(w.cget("orient"))=="horizontal")
                    check("H00-native-horizontal_initially_absent",not hbar.winfo_ismapped() and tree.xview()==(0.0,1.0))
                    def header_separator():
                        b=tree.bbox(iid,"source");assert b,b
                        x,y,w,h=b;target=x+w
                        hits=[(abs(px-target),px,py) for py in range(1,y) for px in range(max(1,target-8),min(tree.winfo_width()-1,target+9))
                              if tree.identify_region(px,py)=="separator"]
                        assert hits,("no native column divider",target,y)
                        _,px,_=min(hits);ys=[row[2] for row in hits if row[1]==px];py=ys[len(ys)//2]
                        return tree.winfo_rootx()+px,tree.winfo_rooty()+py
                    def move_header(delta):
                        x,y=header_separator();assert app.winfo_containing(x,y) is tree
                        assert pointer.xtst.XTestFakeMotionEvent(pointer.d,-1,int(x),int(y),0)
                        assert pointer.xtst.XTestFakeButtonEvent(pointer.d,1,1,0)
                        pointer.x11.XSync(pointer.d,0);settle(.035)
                        for step in range(1,7):
                            assert pointer.xtst.XTestFakeMotionEvent(pointer.d,-1,int(x+round(delta*step/6)),int(y),0)
                            pointer.x11.XSync(pointer.d,0);app.update()
                        return
                    def release_header():
                        assert pointer.xtst.XTestFakeButtonEvent(pointer.d,1,0,0)
                        pointer.x11.XSync(pointer.d,0);app.update();settle(.28)
                    move_header(120)
                    # R124 requirement: projection verified on actual visible
                    # rows with mouse still held, not after offscreen drain.
                    held_rows=[r["iid"] for r in complete_rows() if r["full"]]
                    all(task_center_model_values(tree,x) for x in held_rows)
                    check("H01-while-held_real_visible_projection",bool(held_rows))
                    width_held=int(tree.column("source","width"))
                    check("H01-while-held_real_width_change",width_held>old_source_width)
                    shot("H01-held-actual-drag")
                    release_header()
                    g=audit("H02-actual-horizontal-overflow",2,EXPECTED_PAIR_ACTIONS,advice,TITLE_A,iid)
                    check("H02-real_horizontal_visible_and_width_preserved",hbar.winfo_ismapped() and tree.xview()[1]<1 and int(tree.column("source","width"))==width_held)
                    shot("H02-real-horizontal-overflow")
                    move_header(old_source_width-int(tree.column("source","width")));release_header()
                    restore=audit("H03-column-restored",2,EXPECTED_PAIR_ACTIONS,advice,TITLE_A,iid,False)
                    check("H03-real_column_width_and_xview_restored",int(tree.column("source","width"))==old_source_width and not hbar.winfo_ismapped() and tree.xview()==pre["xview"] and tree.get_children()==old_children)
                    shot("H03-column-restored")
                if a.matrix not in ("extra","horizontal"):
                    # Actual baseline 770×580 zero-row should not amnesically abort
                    # other geometry evidence. Further operations use the narrow
                    # state only after verifying actual row hit.
                    narrow="770x580" if a.matrix=="full" else "770x520"
                    dialog.geometry(narrow+"+5+5");settle(.4)
                    usable=any(r["iid"]==iid and r["full"] for r in complete_rows())
                    check("narrow_selected_row_physical_precondition",usable)
                    if usable:
                        def tab_cycle(reverse=False):
                            l,t,r,b=bounds(search);point((l+r)//2,(t+b)//2)
                            expected=[w for w in buttons if str(w.cget("state"))!="disabled"];seen=[]
                            for _ in range(60):
                                chord(["Shift_L"] if reverse else [],"Tab",.025);w=dialog.focus_displayof()
                                if w is search:break
                                if w in buttons:seen.append(w)
                            return dialog.focus_displayof() is search and seen==(list(reversed(expected)) if reverse else expected) and all(hit(w) for w in seen),[str(w.cget("text")) for w in seen]
                        f,forward=tab_cycle();r,reverse=tab_cycle(True);check("narrow_actual_forward_reverse_tab",f and r);obs["tab"]={"forward":forward,"reverse":reverse}
                        # Explicit physical focus of Text: native full content copy.
                        l,t,r,b=bounds(detail);point(l+8,t+8);check("narrow_readonly_detail_focused",dialog.focus_displayof() is detail)
                        chord(["Control_L"],"Home");chord(["Control_L","Shift_L"],"End");ranges=detail.tag_ranges("sel")
                        selected=detail.get(*ranges) if len(ranges)==2 else "";chord(["Control_L"],"c")
                        try:clipboard=app.clipboard_get()
                        except tk.TclError:clipboard=""
                        check("narrow_exact_full_original_detail_copy",selected.rstrip("\n")==original_text.rstrip("\n") and clipboard.rstrip("\n")==original_text.rstrip("\n") and detail.get("1.0","end-1c")==original_text)
                        shot("11-full-copy")
                        # Re-select by actual physical input, then real 2-row
                        # keyboard multi-select. No action submitted.
                        selected_iid,_=choose_exact(TITLE_A);assert selected_iid==iid
                        if iid==tree.get_children()[0]:chord(["Shift_L"],"Down")
                        else:chord(["Shift_L"],"Up")
                        check("narrow_two_history_rows_real_multiselect",set(tree.selection())==set(tree.get_children()))
                        audit("12-multiselect",2,{"完成后暂停"},expect_dense=True);shot("12-multiselect")
                        selected_iid,_=choose_exact(TITLE_A);assert selected_iid==iid
                        modes["pending"]=True;settle(.84)
                        pstate=audit("13-controlled-pending",2,{"完成后暂停","复制来源"},advice,TITLE_A,iid,True)
                        pending_button=[w for w in buttons if str(w.cget("text"))==desktop_manager._HISTORY_RETRY_PENDING_BUTTON]
                        check("pending_ack_visible_disabled_preserves_eligibility",len(pending_button)==1 and str(pending_button[0].cget("state"))=="disabled" and hit(pending_button[0]) and pending_button[0].winfo_height()>=44)
                        shot("13-controlled-pending");modes["pending"]=False;settle(.84)
                        restored=audit("14-pending-cleared",2,EXPECTED_PAIR_ACTIONS,advice,TITLE_A,iid,True);shot("14-pending-cleared")
                        stable=snapshot_ui();settle(1.62);check("narrow_two_real_refreshes_no_layout_or_focus_jitter",snapshot_ui()==stable)
                        if a.matrix=="full":
                            # Existing enabled button really takes focus by Tab.
                            # Alternating the measured viable/unviable normal
                            # chrome must not recreate it or steal focus.
                            copy_button=next(w for w in buttons if str(w.cget("text"))=="复制来源")
                            for _ in range(45):
                                if dialog.focus_displayof() is copy_button:break
                                chord([],"Tab",delay=.025)
                            check("density_roundtrip_actual_Tab_focus_copy",dialog.focus_displayof() is copy_button and hit(copy_button))
                            transitions=[]
                            for cycle in range(3):
                                for geom,expect_dense in (("900x570",False),("900x550",True),("889x580",False),("874x580",True)):
                                    dialog.geometry(geom+"+5+5");settle(.26);g=snapshot_ui()
                                    rowset=[r["iid"] for r in g["rows"] if r["full"]]
                                    mapped=[x for x in g["actions"] if x["mapped"]]
                                    ready=(tree.selection()==(iid,) and tree.focus()==iid and iid in rowset and len(rowset)==2
                                           and dialog.focus_displayof() is copy_button and hit(copy_button)
                                           and all(x["hit"] and x["height"]>=44 and x["width"]>=x["requiredWidth"] for x in mapped if x["enabled"])
                                           and advice_geometry(advice)["full"] and g["summary"]["visible"]
                                           and (all(x["enabled"] for x in mapped) if expect_dense else len(mapped)==14)
                                           and g["detailText"]==original_text)
                                    check(f"density_roundtrip_{cycle}_{geom}_same_real_focus_and_layout",ready)
                                    transitions.append({"geometry":geom,"dense":expect_dense,"snapshot":g})
                            obs["densityRepeatedActualTransitions"]=transitions
                            repeat_before=snapshot_ui();settle(3.1);repeat_after=snapshot_ui()
                            check("density_threshold_four_real_ticks_no_layout_or_focus_jitter",repeat_after==repeat_before and dialog.focus_displayof() is copy_button)
                            chord([],"space")
                            try:actual_copy=app.clipboard_get()
                            except tk.TclError:actual_copy=""
                            check("density_roundtrip_actual_space_copy_same_original_source",actual_copy==cases["a"]["sourceUrl"] and tree.selection()==(iid,))
                            shot("14b-focused-copy-after-real-density-roundtrips")
                            # Pending also appears in the narrow but viable
                            # normal layout, not only the already dense case.
                            dialog.geometry("900x570+5+5");settle(.3)
                            pending_iid,_=choose_exact(TITLE_A);assert pending_iid==iid
                            modes["pending"]=True;settle(.84)
                            audit("14b2-viable-normal-pending",2,{"完成后暂停","复制来源"},advice,TITLE_A,iid,False)
                            pending_exact=[w for w in buttons if str(w.cget("text"))==desktop_manager._HISTORY_RETRY_PENDING_BUTTON]
                            check("normal_pending_ack_real_disabled_visible",len(pending_exact)==1 and hit(pending_exact[0]) and str(pending_exact[0].cget("state"))=="disabled")
                            shot("14b2-viable-normal-pending")
                            modes["pending"]=False;settle(.84)
                            audit("14b3-viable-normal-pending-cleared",2,EXPECTED_PAIR_ACTIONS,advice,TITLE_A,iid,False)
                            # Real selected bottom-of-viewport row must stay
                            # physically visible if the normal surface reclaims
                            # more space for actions. No see() after transition.
                            dialog.geometry("770x580+5+5");settle(.3)
                            query("OWNED-R125 completed filler")
                            candidates=[r["iid"] for r in complete_rows() if r["full"]]
                            check("anchor_dense_many_owned_rows_precondition",len(candidates)>2)
                            if len(candidates)>2:
                                ordered=model();target=candidates[-1];title=str(ordered[int(target)].get("labelDetail") or ordered[int(target)].get("label"))
                                actual_iid,_=choose_exact(title)
                                pre=snapshot_ui();visible_pre=[r["iid"] for r in pre["rows"] if r["full"]]
                                check("anchor_real_old_bottom_row_selected_precondition",actual_iid==target and target==visible_pre[-1] and dialog.focus_displayof() is tree)
                                shot("14c-anchor-dense-bottom-selected")
                                dialog.geometry("900x580+5+5");settle(.35);post=snapshot_ui()
                                check("anchor_normal_real_shrink_keeps_previous_fully_visible_row",
                                      target in [r["iid"] for r in post["rows"] if r["full"]] and tree.selection()==(target,)
                                      and tree.focus()==target and dialog.focus_displayof() is tree and title in post["detailText"])
                                obs["anchorActualDensityShrink"]={"before":pre,"after":post,"target":target,"originalTitle":title}
                                shot("14d-anchor-after-normal-footer-expands")
                                # The inverse is equally important. After an
                                # actual wheel gesture intentionally places that
                                # selected task offscreen, a density resize must
                                # not drag it back or move logical focus.
                                dialog.geometry("770x580+5+5");settle(.32)
                                px=tree.winfo_rootx()+max(20,tree.winfo_width()//2)
                                py=tree.winfo_rooty()+max(60,tree.winfo_height()//2)
                                for _ in range(20):point(px,py,button=4,delay=.022)
                                off_before=snapshot_ui()
                                check("anchor_user_real_scroll_offscreen_precondition",off_before["yview"][0]==0.0
                                      and not tree.bbox(target) and tree.selection()==(target,)
                                      and tree.focus()==target and dialog.focus_displayof() is tree)
                                shot("14d2-user-scrolls-selected-row-away")
                                dialog.geometry("900x580+5+5");settle(.39)
                                off_after=snapshot_ui()
                                check("anchor_density_change_does_not_reveal_user_offscreen_selection",
                                      off_after["yview"][0]==off_before["yview"][0]==0.0
                                      and not tree.bbox(target) and tree.selection()==(target,)
                                      and tree.focus()==target and dialog.focus_displayof() is tree
                                      and title in off_after["detailText"])
                                obs["anchorIntentionalOffscreenDensityChange"]={"before":off_before,"after":off_after,"target":target}
                                shot("14d3-density-change-leaves-user-offscreen-selection")
                            # Increase actual legal isolated history to 300 while
                            # the same physical width/height and exact filtered
                            # pair selection are held. Larger counts can wrap
                            # the normal header without a dialog Configure.
                            dialog.geometry("889x580+5+5");settle(.3);query(COMMON)
                            pair_iid,_=choose_exact(TITLE_A);assert pair_iid is not None
                            old_records=job_history.load_history(engine);assert len(old_records)<300
                            pre=audit("14e-count-normal-before",2,EXPECTED_PAIR_ACTIONS,advice,TITLE_A,pair_iid,False);shot("14e-count-normal-before")
                            extra=[]
                            for index in range(300-len(old_records)):
                                state=("completed","failed","cancelled")[index%3]
                                item=job_history._clean_item(engine,{"id":f"r125-owned-density-count-{index}","state":state,
                                    "fileName":f"OWNED plain count filler {index}","sourceUrl":"https://owned-r125.invalid/count",
                                    "videoQuality":"720p","finishedAt":"2026-12-27T00:00:00Z","detail":"Owned local UI count fixture"})
                                assert item;extra.append(item)
                            job_history._write_history(engine,list(old_records)+extra)
                            check("count_dynamic_actual_legal_300_records",len(job_history.load_history(engine))==300)
                            settle(.92)
                            expanded=audit("14f-count-300-same_geometry",2,EXPECTED_PAIR_ACTIONS,advice,TITLE_A,pair_iid)
                            check("count_dynamic_exact_same_geometry",expanded["dialog"]==pre["dialog"])
                            shot("14f-count-300-same-geometry")
                            count_stable=snapshot_ui();settle(3.1)
                            check("count_dynamic_four_ticks_no_density_jitter",snapshot_ui()==count_stable)
                            job_history._write_history(engine,old_records);settle(.92)
                            audit("14g-count-restored-normal",2,EXPECTED_PAIR_ACTIONS,advice,TITLE_A,pair_iid,False);shot("14g-count-restored-normal")
                            dialog.geometry(narrow+"+5+5");settle(.3)
                    else:
                        check("narrow_actual_forward_reverse_tab",False);check("narrow_exact_full_original_detail_copy",False)
                    # Empty state remains reachable even on baseline; underlying
                    # full data is untouched, zero rows appropriate only here.
                    query("no-match-owned-r125");check("empty_filter_real",not tree.get_children())
                    audit("15-empty",0,{"完成后暂停"},expect_dense=True);shot("15-empty")
                    # Separate native recovery safety states and aria2 integrity.
                    query("OWNED-R125 Native Recovery Unique")
                    rid,resume_row=choose_exact("OWNED-R125 Native Recovery Unique")
                    check("native_resume_physical_selection",rid is not None)
                    if rid is not None:
                        exact=str(resume_row["recoveryLabel"])+"："+str(resume_row["advice"])
                        audit("16-native-recovery",1,advice=exact,expected_title=resume_row["label"],expected_iid=rid,expect_dense=True);shot("16-native-recovery")
                        modes["blocked"]=True;settle(.84)
                        bstate=audit("17-blocked-read",1,advice=RECOVERY_READ_WARNING,expected_title=resume_row["label"],expected_iid=rid,expect_dense=True)
                        check("blocked_recovery_actions_remain_ineligible",not any(x["enabled"] and x["label"] in ("继续任务","重新开始","放弃恢复") for x in bstate["actions"]))
                        shot("17-blocked-read");modes["blocked"]=False;modes["retained"]=True;settle(.84)
                        audit("18-retained",1,advice=RECOVERY_STORAGE_WARNING,expected_title=resume_row["label"],expected_iid=rid,expect_dense=True);shot("18-retained");modes["retained"]=False
                    query("OWNED-R125 Aria Integrity Unique")
                    aid,arow=choose_exact("OWNED-R125 Aria Integrity Unique");check("aria2_physical_selection",aid is not None)
                    if aid is not None:
                        failure=str(arow.get("failureLabel") or "").strip();exact=(failure+"：" if failure else "")+str(arow.get("advice") or "").strip()
                        audit("19-aria2-safety",1,advice=exact,expected_title=arow["label"],expected_iid=aid,expect_dense=True);check("aria2_safety_starts_original_content",detail.get("1.0","end-1c").startswith(exact));shot("19-aria2-safety")
                check("source_secret_not_exposed",all("OWNED-R125-SECRET" not in v.get("detailText","") for v in obs.values() if isinstance(v,dict)) and "OWNED-R125-SECRET" not in detail.get("1.0","end-1c"))
                check("no_actual_job_network_or_callback",not attempted and not errors)
        except BaseException as exc:
            report["exception"]=repr(exc);report["traceback"]=traceback.format_exc();print(report["traceback"],flush=True)
            if app is not None:
                try:shot("exception")
                except Exception:pass
        finally:
            if app is not None:
                try:app.destroy()
                except Exception:pass
            pointer.close();tk.Tk.__init__=orig
    report["source_after"]=fingerprint(source);check("source_unchanged",report["source_before"]==report["source_after"])
    report["passed"]=bool(checks) and all(checks.values()) and not errors and not attempted and "exception" not in report
    (out/"report.json").write_text(json.dumps(report,ensure_ascii=False,indent=2))
    print(json.dumps({"checks":len(checks),"passed":sum(checks.values()),"exception":report.get("exception")},ensure_ascii=False))
    raise SystemExit(0 if report["passed"] else 1)
if __name__=="__main__":main()
