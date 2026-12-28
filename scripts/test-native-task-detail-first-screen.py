"""R123 test-only native first-screen actionable recovery advice gate.

Actual Tk/XTest/pixel evidence, NOT a mock UI. Owned synthetic history, resume and
provider metadata only. No execution/admission, network, external media or actual
user data. Run exact frozen source under independent Xvfb only once authorized.
Baseline and candidate use identical assertions. A red remains red.
"""
from __future__ import annotations
import argparse
import copy
import hashlib
import json
import os
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import time
import traceback
from types import SimpleNamespace
import tkinter as tk
import tkinter.font as tkfont
from tkinter import ttk
from unittest.mock import patch
from PIL import ImageGrab

FILES=("task_center.py","desktop_design_tokens.py","desktop_ui.py","_desktop_ui_impl.py",
       "job_history.py","failure_policy.py","pause_resume_policy.py","local_task_provider.py",
       "aria2_task_provider.py")

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--source",type=Path,required=True)
    p.add_argument("--expect-commit",required=True)
    p.add_argument("--expect-tree",required=True)
    p.add_argument("--screens",type=Path,required=True)
    p.add_argument("--appearance",choices=("light","dark"),required=True)
    p.add_argument("--geometry",required=True)
    p.add_argument("--tk-scale",type=float,required=True)
    p.add_argument("--roomy",action="store_true",help="Assert stable roomy detail geometry and at least six physically complete rows")
    a=p.parse_args();root=a.source.resolve();out=a.screens.resolve();out.mkdir(parents=True,exist_ok=False)
    sys.path[:0]=[str(root/"scripts"),str(root/"local-engine")]
    from native_test_runtime import isolated_runtime, task_center_model_values
    def fingerprint():
        c,t=subprocess.check_output(["git","-C",str(root),"rev-parse","HEAD","HEAD^{tree}"],text=True).splitlines()
        return {"commit":c,"tree":t,"clean":not subprocess.check_output(["git","-C",str(root),"diff","HEAD","--",*["local-engine/"+f for f in FILES]]),
                "sha256":{f:hashlib.sha256((root/"local-engine"/f).read_bytes()).hexdigest() for f in FILES}}
    before=fingerprint();assert (before["commit"],before["tree"],before["clean"])==(a.expect_commit,a.expect_tree,True)
    report={"scope":"actual Tk/XTest, owned synthetic metadata and ordinary native Text only; no network or download",
            "source_before":before,"appearance":a.appearance,"requestedGeometry":a.geometry,"roomy":a.roomy,
            "checks":{},"observations":{},"errors":[],"unexpectedActions":[]}
    checks=report["checks"];actions=report["unexpectedActions"]
    def check(name,value):
        checks[name]=bool(value);print("PASS" if value else "FAIL",name,flush=True)
    def forbidden(*_args,**_kwargs):
        actions.append("unexpected operation");raise AssertionError("No real task or network allowed")
    with tempfile.TemporaryDirectory(prefix="r123-owned-task-details-") as tmp:
        base=Path(tmp);os.environ.update(isolated_runtime(base/"runtime"))
        for k,v in (("HOME","home"),("XDG_CONFIG_HOME","config"),("XDG_CACHE_HOME","cache"),("XDG_DATA_HOME","data"),("XDG_STATE_HOME","state"),("TMPDIR","tmp")):
            folder=base/v;folder.mkdir(exist_ok=True);os.environ[k]=str(folder)
        os.environ.update(HTTP_PROXY="http://127.0.0.1:9",HTTPS_PROXY="http://127.0.0.1:9",ALL_PROXY="http://127.0.0.1:9",NO_PROXY="127.0.0.1,localhost",http_proxy="http://127.0.0.1:9",https_proxy="http://127.0.0.1:9",all_proxy="http://127.0.0.1:9",no_proxy="127.0.0.1,localhost")
        os.environ.setdefault("GALAXY_LOCAL_BRIDGE_PORT","19743")
        from desktop_appearance import save_mode
        save_mode(a.appearance);orig=tk.Tk.__init__
        def scaled(w,*args,**kwargs):orig(w,*args,**kwargs);w.tk.call("tk","scaling",a.tk_scale)
        tk.Tk.__init__=scaled
        import entrypoint,task_center,job_history
        from desktop_hooks import show_desktop_presenter
        from desktop_design_tokens import font,THEME_MODE
        from pause_resume_policy import RECOVERY_STORAGE_WARNING,RECOVERY_READ_WARNING
        from aria2_transfer import Aria2TransferSnapshot,Aria2Progress
        from aria2_task_provider import register_aria2_session
        assert THEME_MODE==a.appearance
        helper=runpy.run_path(str(root/"scripts/test-native-media-cleanup-batch-ui.py"))
        pointer=helper["Pointer"]();desc=helper["descendants"];bounds=helper["bounds"];visible=helper["fully_visible"]
        engine=entrypoint.engine;app=None;dialog=None
        def settle(seconds=.10):
            end=time.monotonic()+seconds
            while time.monotonic()<end:app.update();time.sleep(.005)
        def wait(predicate,seconds=5):
            end=time.monotonic()+seconds
            while time.monotonic()<end:
                settle(.02)
                if predicate():return True
            return False
        def shot(name):
            settle(.06)
            ImageGrab.grab(xdisplay=os.environ["DISPLAY"],bbox=bounds(dialog)).save(out/(name+".png"))
        def point(x,y,button=1,repeat=1):
            assert pointer.xtst.XTestFakeMotionEvent(pointer.d,-1,int(x),int(y),0)
            for _ in range(repeat):
                assert pointer.xtst.XTestFakeButtonEvent(pointer.d,button,1,0)
                assert pointer.xtst.XTestFakeButtonEvent(pointer.d,button,0,0)
            pointer.x11.XSync(pointer.d,0);settle(.10)
        def chord(mods,key):
            numbers=[pointer.x11.XKeysymToKeycode(pointer.d,pointer.x11.XStringToKeysym(m.encode("ascii"))) for m in mods]
            for number in numbers:assert pointer.xtst.XTestFakeKeyEvent(pointer.d,number,1,0)
            pointer.key(key)
            for number in reversed(numbers):assert pointer.xtst.XTestFakeKeyEvent(pointer.d,number,0,0)
            pointer.x11.XSync(pointer.d,0);settle(.06)
        try:
            # Keep the actual local runtime; forbid any execution or provider action.
            with patch.object(engine.EngineWindow,"_run_job",forbidden):
                app=engine.EngineWindow(None)
            app._run_job=forbidden;app.start_job=forbidden;app.submit_bridge_job=forbidden
            app._submit_history_retry_job=forbidden;app._submit_media_job=forbidden
            app.resume_job=forbidden;app.discard_resume_job=forbidden;app.pause_active_job=forbidden
            task_center.perform_local_task_action=forbidden
            app.report_callback_exception=lambda *exc:report["errors"].append(str(exc[1]))
            app.tk.createcommand("bgerror",lambda message:report["errors"].append(str(message)))
            settle(.10)
            cases={}
            common_error="HTTP Error 503: Service Unavailable · "+("真实自造诊断 QA segment "*8)+" · OWNED-DIAGNOSTIC-END"
            case_specs=[("net-short","OWNED-R123 network short",common_error),
                        ("net-long","OWNED-R123 network long · "+("产品规格 QA segment "*8)+" FINAL-LONG-TAIL",common_error),
                        ("rate","OWNED-R123 rate-limit","HTTP Error 429: Too Many Requests · OWNED-RATE-END"),
                        ("disk","OWNED-R123 disk","OSError: no space left on device · OWNED-DISK-END"),
                        ("auth","OWNED-R123 auth","Login required · OWNED-AUTH-END")]
            for i in range(13):
                assert job_history.append_history(engine,{"id":f"r123-owned-filler-{i}","state":"completed","finishedAt":"2026-12-27T00:00:00Z","label":f"OWNED-R123 filler {i}","sourceUrl":"https://owned-r123.invalid/filler","videoQuality":"720p","detail":"Owned plain fixture."})
            for name,title,detail_value in case_specs:
                item=job_history.append_history(engine,{"id":"r123-owned-"+name,"state":"failed","finishedAt":"2026-12-27T00:00:00Z","fileName":title,"sourceUrl":"https://owned-r123.invalid/fixture?private=OWNED-SOURCE-MARKER","videoQuality":"1080p","detail":detail_value,"retryPayload":{"sourceUrl":"https://owned-r123.invalid/fixture","videoQuality":"1080p","browser":"none"}})
                assert item and item["failureAdvice"] and item["failureLabel"] and item["retryable"]
                cases[name]={"title":item["fileName"],"item":item,"advice":item["failureLabel"]+"："+item["failureAdvice"]}
            store=app._resume_store
            for name,state in (("pause","paused"),("interrupted","interrupted")):
                item=store.upsert({"id":"r123-owned-resume-"+name,"state":state,"payload":{"sourceUrl":"https://owned-r123.invalid/resume"},"label":"OWNED-R123 resume "+name,"videoQuality":"1080p","progress":42.25,"downloaded":"42 MB / 100 MB","resumeMode":"restart"})
                assert item
                row=next(r for r in task_center._resume_rows(app,engine) if r["jobId"]==item["id"])
                cases[name]={"title":row["label"],"row":row,"advice":row["recoveryLabel"]+"："+row["advice"]}
            # Use the actual existing aria2 projection with its controlled owned metadata,
            # exactly analogous to the existing task-center-state native gate.
            checkpoint=base/"owned-checkpoint";checkpoint.mkdir()
            class OwnedSession:
                options=SimpleNamespace(source="https://owned-r123.invalid/aria2",file_name="OWNED-R123 integrity restart")
                def snapshot(self):return Aria2TransferSnapshot("paused",1,3,Aria2Progress(12,"1MiB","5s",1),checkpoint,direct_without_sha=True,restart_required=True,checkpoint_directory=checkpoint)
                def local_output_location(self):return checkpoint
                pause=resume=cancel=retry=forbidden
            owned_provider=OwnedSession();owned_provider.task_id=register_aria2_session(owned_provider,title="OWNED-R123 integrity restart")
            # Read-only fault/capability projection fixtures; actual storage failure is separately tested by R120.
            orig_snapshot=app.get_resume_state_snapshot
            state_mode={"blocked":False,"warning":False}
            def snapshot():
                records,blocked=orig_snapshot();records=list(records)
                if state_mode["warning"]:
                    records=[{**r,"recoveryStorageWarning":RECOVERY_STORAGE_WARNING} if r.get("id")=="r123-owned-resume-interrupted" else r for r in records]
                return records,blocked or state_mode["blocked"]
            app.get_resume_state_snapshot=snapshot
            with patch("socket.getaddrinfo",side_effect=forbidden),patch("socket.create_connection",side_effect=forbidden):
                show_desktop_presenter(app,"history");dialog=app._task_center_window
                dialog.geometry(a.geometry+"+5+5");settle(.40)
                tree=next(w for w in desc(dialog) if isinstance(w,ttk.Treeview));detail=next(w for w in desc(dialog) if isinstance(w,tk.Text));search=next(w for w in desc(dialog) if isinstance(w,tk.Entry));buttons=[w for w in desc(dialog) if isinstance(w,tk.Button)]
                assert len(buttons)==14
                screen=(app.winfo_screenwidth(),app.winfo_screenheight());report["physicalScreen"]=screen;report["actualTkScale"]=float(app.tk.call("tk","scaling"));report["actualDialog"]=bounds(dialog)
                min_rows=6 if a.roomy else 2
                check("dialog_physically_in_screen",0<=bounds(dialog)[0]<bounds(dialog)[2]<=screen[0] and 0<=bounds(dialog)[1]<bounds(dialog)[3]<=screen[1])
                def select(title):
                    matches=[i for i in tree.get_children() if str(task_center_model_values(tree,i)[4])==title]
                    assert len(matches)==1,(title,matches);iid=matches[0];tree.see(iid);settle(.12)
                    x,y,w,h=tree.bbox(iid,"state");px=tree.winfo_rootx()+x+min(w//2,12);py=tree.winfo_rooty()+y+h//2
                    assert y>=0 and y+h<=tree.winfo_height() and app.winfo_containing(px,py) is tree and tree.identify_row(y+h//2)==iid
                    point(px,py);assert tree.selection()==(iid,),tree.selection();return iid
                def body_rows():
                    result=[]
                    for iid in tree.get_children():
                        b=tree.bbox(iid,"state")
                        if b:
                            x,y,w,h=b;px=tree.winfo_rootx()+x+min(w//2,12);py=tree.winfo_rooty()+y+h//2
                            if y>=0 and y+h<=tree.winfo_height() and app.winfo_containing(px,py) is tree and tree.identify_row(y+h//2)==iid:result.append(iid)
                    return result
                def action_rects():
                    return [{"text":str(w.cget("text")),"path":str(w),"enabled":str(w.cget("state"))!="disabled","mapped":bool(w.winfo_ismapped()),"rect":bounds(w),"req":[w.winfo_reqwidth(),w.winfo_reqheight()]} for w in buttons]
                def measure_advice(expected):
                    # Actual Tk display line indexes (UTF-16/surrogate details are
                    # Tk's responsibility), no Python slicing of graphemes.
                    a0=detail.search(expected,"1.0",stopindex="end",exact=True)
                    tag_ranges=list(map(str,detail.tag_ranges("advice")))
                    tagged=[detail.get(a0,b0) for a0,b0 in zip(tag_ranges[::2],tag_ranges[1::2])]
                    if not a0:return {"found":False,"full":False,"tagged":tagged}
                    # Prefer exact tag boundary when available; the tested production advice
                    # strings contain no surrogate pairs. Tk index arithmetic stays native.
                    n=sum(2 if ord(ch)>0xffff else 1 for ch in expected)
                    end=detail.index(f"{a0}+{n}c")
                    assert detail.get(a0,end)==expected,(a0,end,expected)
                    last=detail.index(f"{end}-1c");cur=detail.index(f"{a0} display linestart")
                    inset_y=sum(int(detail.cget(k)) for k in ("borderwidth","highlightthickness","pady"))
                    inset_x=sum(int(detail.cget(k)) for k in ("borderwidth","highlightthickness","padx"))
                    max_y=detail.winfo_height()-inset_y;max_x=detail.winfo_width()-inset_x;lines=[]
                    line_space=tkfont.Font(master=detail,font=detail.cget("font")).metrics("linespace")
                    for _ in range(200):
                        if not detail.compare(cur,"<=",last):break
                        box=detail.dlineinfo(cur);fits=bool(box and box[3]>=line_space and box[1]>=inset_y and box[1]+box[3]<=max_y and box[0]>=inset_x and box[0]+box[2]<=max_x)
                        lines.append({"index":cur,"bbox":box,"full":fits})
                        nxt=detail.index(f"{cur}+1 display lines display linestart")
                        if not detail.compare(nxt,">",cur):break
                        cur=nxt
                    first_box,last_box=detail.bbox(a0),detail.bbox(last)
                    glyphs=all(b and b[3]>=line_space and b[1]>=inset_y and b[1]+b[3]<=max_y and b[0]>=inset_x and b[0]+b[2]<=max_x for b in (first_box,last_box))
                    covered=any(detail.compare(s,"<=",a0) and detail.compare(e,">=",end) for s,e in zip(tag_ranges[::2],tag_ranges[1::2]))
                    all_lines_covered=bool(lines and lines[-1]["index"]==detail.index(f"{last} display linestart"))
                    return {"found":True,"tagged":tagged,"coveredByAdviceTag":covered,"allDisplayLinesCovered":all_lines_covered,"full":bool(all_lines_covered and all(x["full"] for x in lines) and glyphs and covered),"lines":lines,"firstGlyph":first_box,"lastGlyph":last_box,"textRange":[a0,end],"fontLinespace":line_space,"rect":bounds(detail),"yview":detail.yview()}
                def audit(name,case):
                    iid=select(case["title"]);expected=case["advice"];observed=measure_advice(expected);text=detail.get("1.0","end-1c")
                    check(name+"_entire_real_advice_first_screen",observed["full"] and detail.yview()[0]==0.0)
                    check(name+"_advice_exactly_retained",expected in text and case["title"] in text)
                    if "item" in case:
                        item=case["item"];check(name+"_all_original_technical_fields",all(str(item[k]) in text for k in ("detail","videoQuality","sourceUrl","fileName")) and "OWNED-SOURCE-MARKER" not in text)
                    rowset=body_rows();check(name+"_physical_table_rows_retained",len(rowset)>=min_rows and iid in rowset)
                    eligible=[w for w in buttons if str(w.cget("state"))!="disabled"]
                    check(name+"_every_eligible_action_physically_reachable",all(visible(w,dialog) and w.winfo_height()>=44 and w.winfo_width()>=w.winfo_reqwidth() for w in eligible))
                    report["observations"][name]={"actualAdvice":observed,"actualContent":text,"rows":rowset,"actions":action_rects(),"tree":bounds(tree),"selected":iid,"detail":bounds(detail),"focus":str(dialog.focus_displayof())}
                    shot(name)
                    return iid
                for name in ("net-short","net-long","rate","disk","auth","pause","interrupted"):
                    audit(name,cases[name])
                # Storage fault priority must remain exact and visible as a full sentence,
                # not just a cropped first word; this uses only synthetic public metadata.
                state_mode["blocked"]=True;settle(.82)
                audit("blocked-read",{**cases["interrupted"],"advice":RECOVERY_READ_WARNING})
                check("blocked_resume_disposal_not_enabled",not any(str(w.cget("state"))!="disabled" and str(w.cget("text")) in ("继续任务","重新开始","放弃恢复") for w in buttons))
                state_mode["blocked"]=False;state_mode["warning"]=True;settle(.82)
                audit("retained-checkpoint-warning",{**cases["interrupted"],"advice":RECOVERY_STORAGE_WARNING})
                state_mode["warning"]=False;settle(.82)
                provider=next(r for r in task_center._task_rows(app,engine) if r.get("label")=="OWNED-R123 integrity restart")
                failure=str(provider.get("failureLabel") or "").strip();expected=(f"{failure}：" if failure else "")+str(provider.get("advice") or "").strip()
                audit("aria2-integrity",{"title":provider["label"],"advice":expected})
                check("aria2_priority_preserved",detail.get("1.0","end-1c").startswith(expected))
                iid=audit("same-state-long",cases["net-long"])
                before_layout=(bounds(tree),bounds(detail),action_rects(),tree.selection(),str(dialog.focus_displayof()))
                for _ in range(4):settle(.82)
                check("four_real_refreshes_no_layout_focus_jitter",before_layout==(bounds(tree),bounds(detail),action_rects(),tree.selection(),str(dialog.focus_displayof())))
                if a.roomy:
                    prior=detail.winfo_height();select(cases["net-short"]["title"])
                    check("roomy_detail_height_constant_same_window",detail.winfo_height()==prior)
                select(cases["net-long"]["title"])
                x0,y0,x1,y1=bounds(detail);point((x0+x1)//2,(y0+y1)//2,button=5,repeat=45)
                old=detail.yview();reached_bottom=old[1]>=.999;marker="OWNED-DIAGNOSTIC-END";start=detail.search(marker,"1.0",stopindex="end",exact=True)
                marker_end=detail.index(f"{start}+{len(marker)}c") if start else ""
                def marker_boxes():
                    boxes=(detail.bbox(start),detail.bbox(detail.index(f"{marker_end}-1c"))) if start else (None,None)
                    return tuple(b if fully_visible_glyph(b) else None for b in boxes)
                def fully_visible_glyph(b):
                    font_height=tkfont.Font(master=detail,font=detail.cget("font")).metrics("linespace")
                    top=sum(int(detail.cget(k)) for k in ("borderwidth","highlightthickness","pady"))
                    left=sum(int(detail.cget(k)) for k in ("borderwidth","highlightthickness","padx"))
                    return bool(b and b[2]>0 and b[3]>=font_height and top<=b[1]
                                and b[1]+b[3]<=detail.winfo_height()-top and left<=b[0]
                                and b[0]+b[2]<=detail.winfo_width()-left
                                and app.winfo_containing(detail.winfo_rootx()+b[0]+b[2]//2,
                                                         detail.winfo_rooty()+b[1]+b[3]//2) is detail)
                fb,lb=marker_boxes();shot("detail-bottom")
                # The baseline puts advice *after* the technical detail, so a
                # compact one-line Text can reach true bottom without showing
                # the technical marker. Seek it through a physical native
                # scrollbar arrow (unit scroll) or wheel, not yview_moveto/see.
                bar=next(w for w in detail.master.winfo_children() if isinstance(w,ttk.Scrollbar) and str(w.cget("orient"))=="vertical")
                local_x=bar.winfo_width()//2
                def arrow_steps(direction):
                    keys=("uparrow","arrow1") if direction<0 else ("downarrow","arrow2")
                    coords=[y for y in range(bar.winfo_height()) if any(k in str(bar.identify(local_x,y)).lower() for k in keys)]
                    return (bar.winfo_rootx()+local_x,bar.winfo_rooty()+coords[len(coords)//2]) if coords else None
                up=arrow_steps(-1);steps=[]
                for _ in range(80):
                    if fb and lb:break
                    if detail.yview()[0]<=0 and not up:break
                    if up:point(*up)
                    else:point((x0+x1)//2,(y0+y1)//2,button=4)
                    steps.append(detail.yview());fb,lb=marker_boxes()
                    if detail.yview()[0]<=0 and not (fb and lb):break
                check("full_owned_detail_reachable_by_real_wheel_or_scrollbar",reached_bottom and bool(fb and lb))
                report["observations"]["technical_marker_seek"]={"bottom":reached_bottom,"scrollbar_arrow":up,"physicalSteps":steps,"glyphs":[fb,lb]}
                if fb and lb:shot("technical-marker-visible")
                # Read-only native text allows real user selection and copying.
                # Use actual visible diagnostic marker rather than forcing a sel tag;
                # the full original technical data is independently exact above.
                if fb and lb:
                    bx=detail.winfo_rootx();by=detail.winfo_rooty();y=by+fb[1]+fb[3]//2;last_y=by+lb[1]+lb[3]//2
                    assert pointer.xtst.XTestFakeMotionEvent(pointer.d,-1,bx+fb[0],y,0)
                    assert pointer.xtst.XTestFakeButtonEvent(pointer.d,1,1,0)
                    assert pointer.xtst.XTestFakeMotionEvent(pointer.d,-1,bx+lb[0]+lb[2],last_y,0)
                    assert pointer.xtst.XTestFakeButtonEvent(pointer.d,1,0,0)
                    pointer.x11.XSync(pointer.d,0);settle(.07)
                    ranges=list(map(str,detail.tag_ranges("sel")))
                    selected=detail.get(ranges[0],ranges[1]) if len(ranges)==2 else ""
                    chord(["Control_L"],"c")
                    try:copied=app.clipboard_get()
                    except tk.TclError:copied=""
                    check("real_readonly_text_selection_copy_exact",selected==marker and copied==marker)
                    report["observations"]["clipboard"]={"selection":selected,"copied":copied}
                    shot("detail-copy-selected")
                else:
                    # A non-visible marker is not a valid real mouse-selection
                    # precondition; preserve this separate evidence.
                    report["observations"]["clipboard"]={"markerNotFullyVisible":True,"first":fb,"last":lb}
                    check("real_readonly_text_selection_copy_exact",False)
                point((x0+x1)//2,(y0+y1)//2,button=5,repeat=45)
                old=detail.yview()
                reading={"beforeView":old,"beforeSelection":tree.selection(),"beforeSelectedLabels":[task_center_model_values(tree,k)[4] for k in tree.selection()],
                         "beforeFocus":str(dialog.focus_displayof()),"beforeDetailRect":bounds(detail),"beforeMarker":marker_boxes(),"expectedIid":iid}
                check("reading_refresh_real_bottom_precondition",old[1]>=.999)
                if old[1]>=.999:
                    records=job_history.load_history(engine)
                    changed_ids=[]
                    for item in records:
                        if item["id"]==cases["net-long"]["item"]["id"]:
                            changed_ids.append(item["id"]);item["detail"]=item["detail"].replace("OWNED-DIAGNOSTIC-END","OWNED-DIAGNOSTIC-NEXT-END")
                    assert changed_ids==[cases["net-long"]["item"]["id"]],changed_ids
                    t0=time.monotonic()
                    job_history._write_history(engine,records) # owned isolated fixture only; same exact ID
                    settle(.85)
                    view=detail.yview();sel=tree.selection();text_after=detail.get("1.0","end-1c")
                    fresh_marker="OWNED-DIAGNOSTIC-NEXT-END";new_index=detail.search(fresh_marker,"1.0","end",exact=True)
                    new_glyphs=[detail.bbox(new_index),detail.bbox(detail.index(new_index+f"+{len(fresh_marker)-1}c"))] if new_index else []
                    same=sel==(iid,);atbottom=view[1]>=.999;updated=fresh_marker in text_after
                    reading.update({"afterView":view,"afterSelection":sel,"afterSelectedLabels":[task_center_model_values(tree,k)[4] for k in sel],
                         "afterFocus":str(dialog.focus_displayof()),"afterDetailRect":bounds(detail),"changedExactIds":changed_ids,
                         "sameSelection":same,"stillAtBottom":atbottom,"newMarkerPresent":updated,"newMarkerGlyphs":new_glyphs,
                         "elapsedMs":round((time.monotonic()-t0)*1000,2)})
                    check("same_selected_reading_position_and_new_detail",same and atbottom and updated
                          and len(new_glyphs)==2 and all(fully_visible_glyph(b) for b in new_glyphs)
                          and reading["beforeFocus"]==reading["afterFocus"])
                    shot("same-selected-reading-after-refresh")
                else:
                    check("same_selected_reading_position_and_new_detail",False)
                report["observations"]["reading_refresh"]=reading
                # Actual header-divider drag is the user path that adds/removes
                # horizontal chrome. No direct tree.column configuration.
                chosen=select(cases["net-short"]["title"])
                expected=cases["net-short"]["advice"]
                horizontal=next(w for w in tree.master.winfo_children()
                                if isinstance(w,ttk.Scrollbar) and str(w.cget("orient"))=="horizontal")
                source_width=int(tree.column("source","width"))
                original_content=detail.get("1.0","end-1c")
                def drift_snapshot():
                    return {"sourceWidth":int(tree.column("source","width")),"xview":tree.xview(),
                            "barMapped":bool(horizontal.winfo_ismapped()),"treeRect":bounds(tree),
                            "detailRect":bounds(detail),"detailHeight":detail.winfo_height(),
                            "completeRows":body_rows(),"selected":tree.selection(),"cursor":tree.focus(),
                            "focus":str(dialog.focus_displayof()),"contentExact":detail.get("1.0","end-1c")==original_content}
                initial=drift_snapshot()
                check("column_drag_initial_normal_layout",initial["xview"]==(0.0,1.0) and not initial["barMapped"]
                      and initial["selected"]==(chosen,) and initial["cursor"]==chosen
                      and dialog.focus_displayof() is tree and len(initial["completeRows"])>=min_rows)
                def source_divider():
                    x,y,w,h=tree.bbox(chosen,"source")
                    target=x+w
                    # Verify real heading separator hit, not a guessed pixel.
                    candidates=[(abs(local_x-target),local_x,local_y)
                                for local_y in range(1,y)
                                for local_x in range(max(1,target-8),min(tree.winfo_width()-1,target+9))
                                if tree.identify_region(local_x,local_y)=="separator"]
                    assert candidates,("no source separator",target,y)
                    _,local_x,_=min(candidates)
                    ys=[d[2] for d in candidates if d[1]==local_x]
                    local_y=ys[len(ys)//2]
                    return tree.winfo_rootx()+local_x,tree.winfo_rooty()+local_y
                def drag_divider(delta):
                    x,y=source_divider()
                    assert app.winfo_containing(x,y) is tree
                    assert pointer.xtst.XTestFakeMotionEvent(pointer.d,-1,x,y,0)
                    assert pointer.xtst.XTestFakeButtonEvent(pointer.d,1,1,0)
                    pointer.x11.XSync(pointer.d,0);settle(.025)
                    for fraction in (0.25,0.50,0.75,1.0):
                        assert pointer.xtst.XTestFakeMotionEvent(pointer.d,-1,x+round(delta*fraction),y,0)
                        pointer.x11.XSync(pointer.d,0);settle(.03)
                    assert pointer.xtst.XTestFakeButtonEvent(pointer.d,1,0,0)
                    pointer.x11.XSync(pointer.d,0);settle(.2)
                drag_divider(120)
                overflow=drift_snapshot()
                check("real_divider_drag_creates_horizontal_overflow",overflow["sourceWidth"]>source_width
                      and overflow["barMapped"] and overflow["xview"][1]<1.0)
                check("overflow_retains_table_capacity_identity_focus",len(overflow["completeRows"])>=min_rows
                      and chosen in overflow["completeRows"] and overflow["selected"]==initial["selected"]
                      and overflow["cursor"]==initial["cursor"] and overflow["focus"]==initial["focus"]
                      and overflow["contentExact"] and overflow["detailHeight"]<=initial["detailHeight"])
                shot("real-column-overflow")
                # The reduced viewport may legitimately show one advisory
                # line at a time. Physically scroll its actual units; every
                # original display line must be wholly readable, not clipped.
                advice_measure=measure_advice(expected)
                starts=[x["index"] for x in advice_measure.get("lines",[])]
                seen_lines=set();scroll_steps=[]
                vbar=next(w for w in detail.master.winfo_children()
                          if isinstance(w,ttk.Scrollbar) and str(w.cget("orient"))=="vertical")
                lx=vbar.winfo_width()//2
                down_candidates=[y for y in range(vbar.winfo_height())
                                 if any(k in str(vbar.identify(lx,y)).lower() for k in ("downarrow","arrow2"))]
                down_point=(vbar.winfo_rootx()+lx,vbar.winfo_rooty()+down_candidates[len(down_candidates)//2]) if down_candidates else None
                for _ in range(20):
                    observed=measure_advice(expected)
                    seen_lines.update(x["index"] for x in observed["lines"] if x["full"])
                    scroll_steps.append({"yview":detail.yview(),"fullLines":sorted(seen_lines)})
                    if seen_lines==set(starts):break
                    if down_point:point(*down_point)
                    else:
                        x0,y0,x1,y1=bounds(detail);point((x0+x1)//2,(y0+y1)//2,button=5)
                check("overflow_all_advice_lines_reachable_by_real_scroll",bool(starts) and seen_lines==set(starts)
                      and detail.get("1.0","end-1c")==original_content)
                shot("real-overflow-advice-readable")
                # A return drag reinstates the native original width; do not
                # move selection or rely on a programmatic column reset.
                drag_divider(source_width-int(tree.column("source","width")))
                restored=drift_snapshot()
                check("real_divider_restore_reclaims_only_actual_chrome",restored["sourceWidth"]==source_width
                      and restored["xview"]==(0.0,1.0) and not restored["barMapped"]
                      and restored["detailHeight"]==initial["detailHeight"])
                check("restored_table_capacity_identity_focus_and_content",len(restored["completeRows"])>=min_rows
                      and chosen in restored["completeRows"] and restored["selected"]==initial["selected"]
                      and restored["cursor"]==initial["cursor"] and restored["focus"]==initial["focus"]
                      and restored["contentExact"])
                settle(.85);settled=drift_snapshot()
                check("restored_horizontal_budget_no_refresh_jitter",settled==restored)
                report["observations"]["real_column_drag"]={"initial":initial,"overflow":overflow,"restored":restored,
                    "settled":settled,"requiredAdviceLines":starts,"realScrollSteps":scroll_steps}
                shot("real-column-restored")
                def tab_pass(reverse=False):
                    search.focus_force();settle(.05);seen=[];enabled=[w for w in buttons if str(w.cget("state"))!="disabled"]
                    for _ in range(55):
                        if reverse:chord(["Shift_L"],"Tab")
                        else:pointer.key("Tab");settle(.035)
                        w=dialog.focus_displayof()
                        if w==search:break
                        if w in buttons:seen.append(w)
                    return (dialog.focus_displayof() is search and seen==(list(reversed(enabled)) if reverse else enabled)
                            and all(visible(w,dialog) for w in seen)),[str(w.cget("text")) for w in seen]
                f,forward=tab_pass();r,reverse=tab_pass(True)
                check("real_tab_both_directions_same_enabled_actions",f and r);report["tab"]={"forward":forward,"reverse":reverse}
                check("no_real_worker_network_actions",not actions)
                check("zero_callback_errors",not report["errors"])
        except Exception as exc:
            report["exception"]=str(exc);report["traceback"]=traceback.format_exc()
            if dialog:
                try:shot("exception")
                except Exception:pass
        finally:
            if app is not None:
                try:app.destroy()
                except Exception:pass
            pointer.close()
    after=fingerprint();report["source_after"]=after;check("source_unchanged",after==before)
    report["passed"]=bool(checks) and all(checks.values()) and not report.get("exception") and not report["errors"]
    (out/"report.json").write_text(json.dumps(report,ensure_ascii=False,indent=2))
    print(json.dumps({"pass":sum(checks.values()),"checks":len(checks),"failed":[k for k,v in checks.items() if not v],"exception":report.get("exception")},ensure_ascii=False))
    return 0 if report["passed"] else 1

if __name__=="__main__":raise SystemExit(main())
