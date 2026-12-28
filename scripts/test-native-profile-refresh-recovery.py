"""R128 real Download Profiles manager: failed-read feedback, draft identity, layout.

Actual production style and advanced-panel entry button; native Tk/XTest
selection, editing, preview, refresh and save. The two profiles are real
records in a new isolated runtime; corrupting/restoring only that temporary
JSON reproduces a real core read failure. No network, download, user files,
or scripts execution. No direct invocation of UI actions or variables.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import runpy
import socket
import subprocess
import sys
import tempfile
import time
import tkinter as tk
from tkinter import ttk
from types import SimpleNamespace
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
    p.add_argument("--theme",choices=("light","dark"),default="light")
    p.add_argument("--tk-scale",type=float,default=1.3333)
    p.add_argument("--geometry",default="1400x1000")
    p.add_argument("--scenario",choices=("read-failure","layout"),default="read-failure")
    a=p.parse_args()
    source=a.source.resolve()
    before=fingerprint(source)
    assert (before["commit"],before["tree"],before["clean"])==(a.expect_commit,a.expect_tree,True)
    assert Path(__file__).resolve().is_relative_to(source)
    out=a.out.resolve(); out.mkdir(parents=True,exist_ok=False)
    report={"scope":__doc__,"sourceBefore":before,"theme":a.theme,"requestedGeometry":a.geometry,
            "scenario":a.scenario,"checks":{},"observations":{},"screenshots":[],
            "callbackErrors":[],"forbiddenCalls":[],"errors":[],"passed":False}
    def check(name,actual,expected=True):
        report["checks"][name]={"actual":actual,"expected":expected,"pass":actual==expected}
        print("PASS" if actual==expected else "FAIL",name,flush=True)
    def forbidden(*_args,**_kwargs):
        report["forbiddenCalls"].append("forbidden network, external program or dialog")
        raise AssertionError("Only synthetic local profile data and actual Tk operations")
    def sha(data):return hashlib.sha256(data).hexdigest()

    sys.path[:0]=[str(source/"scripts"),str(source/"local-engine")]
    pointer=root=None
    dialog=None
    try:
        with tempfile.TemporaryDirectory(prefix="r128-owned-profile-manager-") as temp:
            base=Path(temp)
            from native_test_runtime import isolated_runtime
            os.environ.update(isolated_runtime(base/"runtime"))
            for key,name in (("HOME","home"),("XDG_CONFIG_HOME","config"),("XDG_CACHE_HOME","cache"),
                             ("XDG_DATA_HOME","data-home"),("XDG_STATE_HOME","state-home"),("TMPDIR","tmp")):
                directory=base/name;directory.mkdir();os.environ[key]=str(directory)
            os.environ.update({key:"http://127.0.0.1:9" for key in
                               ("HTTP_PROXY","HTTPS_PROXY","ALL_PROXY","http_proxy","https_proxy","all_proxy")})
            os.environ.update(NO_PROXY="127.0.0.1,localhost",no_proxy="127.0.0.1,localhost")
            from desktop_appearance import save_mode
            save_mode(a.theme)
            import desktop_profile_manager as pm
            from download_profiles import create_profile,list_profiles,profile_state_path,DownloadProfileError
            program=base/"program";program.mkdir()
            ctx=SimpleNamespace(APP_NAME="Galaxy Local Engine",app_dir=lambda:program)
            first=create_profile(ctx,"Owned Profile Alpha",settings={"video":"720p","directory":"Alpha"},
                                 patterns=["alpha.example.invalid/*"])
            second=create_profile(ctx,"Owned Profile Beta",settings={"video":"1080p","directory":"Beta",
                                  "filename":"%(title)s","script":{"enabled":False,"postDownload":"owned-preserve-disabled-text"}},
                                  patterns=["beta.example.invalid/*"])
            state=profile_state_path(ctx)
            assert state.resolve().is_relative_to(base.resolve())
            saved=state.read_bytes()
            initial=list_profiles(ctx)
            check("actual_isolated_profile_store_two_distinct_ids",initial==[first,second] and state.is_file())
            report["observations"]["originalStore"]={"sha256":sha(saved),"initialRows":initial}
            fixture=runpy.run_path(str(source/"scripts/test-native-media-cleanup-batch-ui.py"))
            descendants,bounds,fully_visible=fixture["descendants"],fixture["bounds"],fixture["fully_visible"]
            with (patch.object(socket,"getaddrinfo",forbidden),
                  patch.object(socket,"create_connection",forbidden),
                  patch.object(socket.socket,"connect",forbidden),
                  patch.object(socket.socket,"connect_ex",forbidden),
                  patch.object(pm.filedialog,"askopenfilename",forbidden),
                  patch.object(pm.filedialog,"asksaveasfilename",forbidden),
                  patch.object(pm.messagebox,"askyesno",forbidden)):
                root=tk.Tk()
                root.tk.call("tk","scaling",a.tk_scale)
                sw,sh=root.winfo_screenwidth(),root.winfo_screenheight()
                report["observations"]["screen"]=[sw,sh]
                report["observations"]["actualTkScaling"]=float(root.tk.call("tk","scaling"))
                root.geometry(f"{min(1200,sw-10)}x{min(800,sh-10)}+0+0")
                root.report_callback_exception=lambda *exc:report["callbackErrors"].append(str(exc[1]))
                root.tk.createcommand("bgerror",lambda message:report["callbackErrors"].append(str(message)))
                import desktop_native_v17 as native,desktop_ui
                native.ui=desktop_ui
                root.configure(bg=desktop_ui.BG)
                root.option_add("*Font","{Segoe UI} 11")
                native._configure_styles(root)
                check("actual_production_theme_and_font",native.THEME_MODE==a.theme and bool(root.option_get("font","Font")))
                root._advanced_panel=tk.Frame(root,bg=desktop_ui.BG)
                root._advanced_panel.pack(fill="x",padx=18,pady=16)
                pm._add_profile_entry(root,ctx)
                pointer=fixture["Pointer"]()

                def settle(seconds=.14):
                    end=time.monotonic()+seconds
                    while time.monotonic()<end:
                        root.update()
                        time.sleep(.004)
                def physical(w,top):
                    l,t,r,b=bounds(w)
                    return 0<=l<r<=sw and 0<=t<b<=sh and fully_visible(w,top)
                def click_xy(x,y):
                    assert 0<=x<sw and 0<=y<sh,(x,y,sw,sh)
                    assert pointer.xtst.XTestFakeMotionEvent(pointer.d,-1,int(x),int(y),0)
                    assert pointer.xtst.XTestFakeButtonEvent(pointer.d,1,1,0)
                    assert pointer.xtst.XTestFakeButtonEvent(pointer.d,1,0,0)
                    pointer.x11.XSync(pointer.d,0)
                    settle(.14)
                def key(name,down):
                    code=pointer.x11.XKeysymToKeycode(pointer.d,pointer.x11.XStringToKeysym(name.encode("ascii")))
                    assert code
                    assert pointer.xtst.XTestFakeKeyEvent(pointer.d,code,1 if down else 0,0)
                    pointer.x11.XSync(pointer.d,0)
                def chord(modifier,name):
                    key(modifier,True);pointer.key(name);key(modifier,False);settle(.06)
                def click(w):
                    assert physical(w,dialog or root),("not real hit target",str(w),bounds(w))
                    pointer.click(w);settle(.2)
                def shot(name):
                    filename=name+".png"
                    ImageGrab.grab(xdisplay=os.environ["DISPLAY"]).save(out/filename)
                    report["screenshots"].append(filename)
                def entry_edit(w,text):
                    click(w)
                    assert root.focus_get() is w
                    pointer.key("Home");settle(.03)
                    chord("Shift_L","End")
                    pointer.key("Delete");settle(.03)
                    root.clipboard_clear();root.clipboard_append(text);settle(.04)
                    chord("Control_L","v")
                    assert w.get()==text,(w.get(),text)
                def text_edit(w,text):
                    click(w)
                    assert root.focus_get() is w
                    chord("Control_L","Home")
                    key("Control_L",True);key("Shift_L",True);pointer.key("End");key("Shift_L",False);key("Control_L",False)
                    settle(.03)
                    pointer.key("Delete");settle(.04)
                    root.clipboard_clear();root.clipboard_append(text);settle(.04)
                    chord("Control_L","v")
                    assert w.get("1.0","end-1c")==text,(w.get("1.0","end-1c"),text)
                def choose(combo,value):
                    choices=tuple(combo.cget("values"));index=choices.index(value)
                    assert physical(combo,dialog)
                    l,t,r,b=bounds(combo)
                    assert root.winfo_containing(r-9,(t+b)//2) is combo
                    click_xy(r-9,(t+b)//2)
                    popup=root.tk.call("ttk::combobox::PopdownWindow",str(combo))
                    assert int(root.tk.call("winfo","viewable",popup))
                    def ttchildren(path):
                        for child in root.tk.splitlist(root.tk.call("winfo","children",path)):
                            yield child
                            yield from ttchildren(child)
                    lb=next(c for c in ttchildren(popup) if root.tk.call("winfo","class",c)=="Listbox")
                    assert int(root.tk.call("winfo","viewable",lb))
                    assert str(root.tk.call(lb,"get",index))==value
                    # No scroll/see helpers: this real two-profile popup
                    # already has all three genuine choices.
                    x,y,w,h=map(int,root.tk.splitlist(root.tk.call(lb,"bbox",index)))
                    px=int(root.tk.call("winfo","rootx",lb))+x+min(w-1,20)
                    py=int(root.tk.call("winfo","rooty",lb))+y+h//2
                    assert str(root.tk.call("winfo","containing",px,py))==str(lb)
                    assert int(root.tk.call(lb,"nearest",py-int(root.tk.call("winfo","rooty",lb))))==index
                    click_xy(px,py)
                    assert combo.current()==index and combo.get()==value
                    report["observations"]["manualPopupActual"]={"entry":value,"index":index,"point":[px,py]}

                root.focus_force();settle(.2)
                entry=next(w for w in descendants(root._advanced_panel) if isinstance(w,tk.Button) and w.cget("text")=="管理 Profiles")
                check("actual_advanced_profile_entry_hit_target",physical(entry,root))
                click(entry)
                dialog=root._download_profile_window
                check("actual_profile_entry_opens_production_dialog",isinstance(dialog,tk.Toplevel) and dialog.master is root)
                dialog.geometry(a.geometry+"+0+0")
                dialog.focus_force();settle(.3)
                tree=next(w for w in descendants(dialog) if isinstance(w,ttk.Treeview))
                buttons={str(w.cget("text")):w for w in descendants(dialog) if isinstance(w,tk.Button)}
                wanted_buttons=("Refresh","New Profile","Duplicate","Import JSON","Export JSON","Delete","Save Profile","Preview")
                check("actual_eight_distinct_profile_actions",all(label in buttons for label in wanted_buttons))
                status=next(w for w in descendants(dialog) if isinstance(w,tk.Label) and "2 个 Profile" in str(w.cget("text")))
                all_known=[first["id"],second["id"]]
                check("actual_profile_table_two_distinct_rows",list(tree.get_children())==all_known)
                report["observations"]["geometry"]={"requested":a.geometry,"actual":list(bounds(dialog)),
                    "minimum":list(dialog.minsize()),"buttons":{label:{"bounds":list(bounds(buttons[label])),
                        "viewable":bool(buttons[label].winfo_viewable()),"physical":physical(buttons[label],dialog),
                        "size":[buttons[label].winfo_width(),buttons[label].winfo_height()]}
                        for label in wanted_buttons if label in buttons}}
                shot("initial-profile-workspace")
                if a.scenario=="layout":
                    width,height=map(int,a.geometry.split("x"))
                    check("requested_compact_profile_geometry_honored",dialog.winfo_width()<=width+2 and dialog.winfo_height()<=height+2)
                    l,t,r,b=bounds(dialog)
                    check("profile_dialog_inside_physical_screen",0<=l<r<=sw and 0<=t<b<=sh)
                    footer=wanted_buttons[:-1]
                    check("all_primary_footer_actions_physically_accessible",
                          {label:physical(buttons[label],dialog) for label in footer},{label:True for label in footer})
                    # The initial view must show both actual profile identities;
                    # a scrollable editor may expose lower controls on demand.
                    def complete_row(iid):
                        box=tree.bbox(iid)
                        if not box:return False
                        x,y,w,h=map(int,box)
                        xx,yy=tree.winfo_rootx()+x+min(8,w//2),tree.winfo_rooty()+y+h//2
                        return y+h<=tree.winfo_height() and 0<=xx<sw and 0<=yy<sh and root.winfo_containing(xx,yy) is tree
                    check("two_profile_rows_physically_clickable",all(complete_row(x) for x in all_known))
                    controls=[w for w in descendants(dialog) if isinstance(w,(tk.Entry,ttk.Combobox,tk.Text,tk.Checkbutton))]
                    report["observations"]["editorControls"]=[{"widget":str(w),"class":w.winfo_class(),"bounds":list(bounds(w)),
                        "requiredSize":[w.winfo_reqwidth(),w.winfo_reqheight()],"physical":physical(w,dialog)} for w in controls]
                    # All product controls must be complete, individually
                    # reachable through a real wheel event (no canvas.yview
                    # setters or focus injection), even below the viewport.
                    editor_canvas=None
                    for ancestor in controls:
                        while ancestor is not None:
                            if isinstance(ancestor,tk.Canvas):
                                editor_canvas=ancestor;break
                            ancestor=getattr(ancestor,"master",None)
                        if editor_canvas is not None:break
                    check("real_independent_editor_scroll_surface",editor_canvas is not None)
                    if editor_canvas is not None:
                        l,t,r,b=bounds(editor_canvas)
                        check("actual_editor_viewport_has_physical_space",0<=l<r<=sw and 0<=t<b<=sh and b-t>=80)
                        def wheel(direction,steps=1):
                            l,t,r,b=bounds(editor_canvas)
                            # Scroll the native editor's inner left padding,
                            # away from text/complex controls with their own
                            # dedicated scroll gestures.
                            px,py=l+4,(t+b)//2
                            assert 0<=px<sw and 0<=py<sh
                            node=root.winfo_containing(px,py);owner=node
                            while owner is not None and owner is not editor_canvas:
                                owner=getattr(owner,"master",None)
                            assert owner is editor_canvas,(node,editor_canvas)
                            assert pointer.xtst.XTestFakeMotionEvent(pointer.d,-1,px,py,0)
                            for _ in range(steps):
                                btn=5 if direction>0 else 4
                                assert pointer.xtst.XTestFakeButtonEvent(pointer.d,btn,1,0)
                                assert pointer.xtst.XTestFakeButtonEvent(pointer.d,btn,0,0)
                                pointer.x11.XSync(pointer.d,0)
                                settle(.025)
                        def reach(widget):
                            for _ in range(100):
                                if physical(widget,dialog):return True
                                _,top,_,bottom=bounds(widget)
                                _,view_top,_,view_bottom=bounds(editor_canvas)
                                prior=tuple(editor_canvas.yview())
                                wheel(-1 if top<view_top else 1)
                                if tuple(editor_canvas.yview())==prior:return False
                            return False
                        actual_controls=controls+[buttons["Preview"]]
                        reached={}
                        scroll_samples=[]
                        for w in actual_controls:
                            ok=reach(w)
                            box=list(bounds(w))
                            reached[str(w)]=ok
                            scroll_samples.append({"widget":str(w),"bounds":box,
                                                   "view":list(editor_canvas.yview()),"physical":ok})
                        report["observations"]["actualWheelControlReachability"]=scroll_samples
                        check("all_editor_fields_flags_and_preview_physically_reachable_by_real_wheel",
                              reached,{str(w):True for w in actual_controls})
                        check("real_editor_scroll_position_changed",
                              any(sample["view"][0]>.05 for sample in scroll_samples))
                        shot("compact-editor-scrolled-to-lower-controls")
                        # No artificial selection_set or variable mutation:
                        # actual compact UI can select the second stored ID,
                        # scroll to and edit fields, save the same ID.
                        x,y,w,h=map(int,tree.bbox(second["id"]))
                        px,py=tree.winfo_rootx()+x+min(20,w//2),tree.winfo_rooty()+y+h//2
                        assert root.winfo_containing(px,py) is tree
                        assert tree.identify_row(py-tree.winfo_rooty())==second["id"]
                        click_xy(px,py)
                        check("compact_actual_second_profile_selection",list(tree.selection())==[second["id"]])
                        entries=[w for w in controls if type(w) is tk.Entry]
                        name=next(w for w in entries if w.get()==second["name"])
                        directory=next(w for w in entries if w.get()==second["settings"]["directory"])
                        patterns=next(w for w in controls if isinstance(w,tk.Text))
                        combo=next(w for w in controls if isinstance(w,ttk.Combobox) and pm._AUTO_PROFILE_LABEL in tuple(w["values"]))
                        preview=next(w for w in entries if w.master is combo.master)
                        assert reach(name)
                        entry_edit(name,"Owned Beta compact")
                        assert reach(directory)
                        entry_edit(directory,"Beta/compact")
                        assert reach(patterns)
                        text_edit(patterns,"beta.example.invalid/compact/*")
                        check("compact_actual_scrolled_draft_identity_preserved",
                              (name.get(),directory.get(),patterns.get("1.0","end-1c"),list(tree.selection())),
                              ("Owned Beta compact","Beta/compact","beta.example.invalid/compact/*",[second["id"]]))
                        assert reach(preview)
                        entry_edit(preview,"https://alpha.example.invalid/item")
                        assert reach(combo)
                        manual=next(v for v in combo["values"] if second["name"] in v)
                        choose(combo,manual)
                        assert reach(buttons["Preview"])
                        click(buttons["Preview"])
                        observed=next(w for w in descendants(combo.master) if isinstance(w,tk.Label)
                                      and f"手动指定 · {second['name']}" in str(w.cget("text")))
                        assert reach(observed)
                        check("compact_actual_manual_preview_feedback_physically_reachable",physical(observed,dialog))
                        shot("compact-real-manual-preview")
                        check("compact_save_action_remains_physically_available_after_editor_scroll",
                              physical(buttons["Save Profile"],dialog))
                        click(buttons["Save Profile"])
                        expected_second={**second,"name":"Owned Beta compact","patterns":["beta.example.invalid/compact/*"],
                                         "settings":{**second["settings"],"directory":"Beta/compact"}}
                        check("compact_real_save_writes_only_exact_original_profile_id",list_profiles(ctx),[first,expected_second])
                        check("compact_real_save_status_visible_and_same_selected_id",
                              physical(status,dialog) and "已保存 Owned Beta compact" in str(status.cget("text"))
                              and list(tree.selection())==[second["id"]])
                        check("compact_saved_manual_profile_identity_and_preview_updated",
                              combo.get()==f"Owned Beta compact · {second['id'][:8]}"
                              and "手动指定 · Owned Beta compact" in str(observed.cget("text"))
                              and "Beta/compact" in str(observed.cget("text")))
                        shot("compact-real-save-result")
                else:
                    # A real non-first row, not a scripted selection_set.
                    x,y,w,h=map(int,tree.bbox(second["id"]))
                    px,py=tree.winfo_rootx()+x+min(20,w//2),tree.winfo_rooty()+y+h//2
                    assert root.winfo_containing(px,py) is tree
                    assert tree.identify_row(py-tree.winfo_rooty())==second["id"]
                    click_xy(px,py)
                    check("actual_nonfirst_profile_selection",list(tree.selection())==[second["id"]] and tree.focus()==second["id"])
                    assert list(tree.selection())==[second["id"]]
                    entries=[w for w in descendants(dialog) if type(w) is tk.Entry]
                    name=next(w for w in entries if w.get()==second["name"])
                    directory=next(w for w in entries if w.get()==second["settings"]["directory"])
                    patterns=next(w for w in descendants(dialog) if isinstance(w,tk.Text))
                    combo=next(w for w in descendants(dialog) if isinstance(w,ttk.Combobox) and pm._AUTO_PROFILE_LABEL in tuple(w["values"]))
                    manual=next(v for v in combo["values"] if second["name"] in v)
                    preview=next(w for w in entries if w.master is combo.master)
                    required={"name":name,"directory":directory,"patterns":patterns,"manual":combo,"preview_url":preview,
                              "preview":buttons["Preview"],"refresh":buttons["Refresh"],"save":buttons["Save Profile"]}
                    targets={k:physical(w,dialog) for k,w in required.items()}
                    check("real_read_failure_sequence_controls_physically_accessible",targets,{k:True for k in targets})
                    report["observations"]["realSequenceTargets"]=targets
                    assert all(targets.values()),"read-failure scenario needs all actual controls; use a larger real screen"
                    draft={"name":"Owned Beta draft","directory":"Beta/draft","patterns":"beta.example.invalid/draft/*"}
                    entry_edit(name,draft["name"]);entry_edit(directory,draft["directory"])
                    text_edit(patterns,draft["patterns"])
                    entry_edit(preview,"https://alpha.example.invalid/item")
                    choose(combo,manual)
                    click(buttons["Preview"])
                    preview_label=next(w for w in descendants(combo.master) if isinstance(w,tk.Label)
                                       and f"手动指定 · {second['name']}" in str(w.cget("text")))
                    def view():
                        return {"status":str(status.cget("text")),"statusPhysical":physical(status,dialog),
                                "rows":list(tree.get_children()),"selection":list(tree.selection()),"cursor":tree.focus(),
                                "name":name.get(),"directory":directory.get(),"patterns":patterns.get("1.0","end-1c"),
                                "manual":combo.get(),"preview":str(preview_label.cget("text")),"previewUrl":preview.get()}
                    prior=view()
                    report["observations"]["beforeFailedRefresh"]=prior
                    check("actual_edited_draft_selected_identity_and_preview",
                          {k:prior[k] for k in ("rows","selection","name","directory","patterns","manual")},
                          {"rows":all_known,"selection":[second["id"]],**draft,"manual":manual})
                    check("unsaved_draft_did_not_modify_profile_store",state.read_bytes()==saved)
                    shot("draft-edited")
                    invalid=b'{"version":1,"profiles":[ malformed fixture'
                    state.write_bytes(invalid)
                    error=None
                    try:list_profiles(ctx)
                    except DownloadProfileError as exc:error=str(exc)
                    check("actual_core_returns_read_error_for_corrupt_owned_state",error,"download profile state is invalid")
                    report["observations"]["corruptStore"]={"sha256":sha(invalid),"error":error}
                    click(buttons["Refresh"])
                    settle(.35)
                    failed=view()
                    report["observations"]["afterActualFailedRefresh"]=failed
                    shot("after-real-failed-refresh")
                    check("actual_read_failure_visible_not_false_empty",
                          failed["statusPhysical"] and "读取失败" in failed["status"] and error in failed["status"]
                          and "暂无 Profile" not in failed["status"])
                    check("failed_refresh_preserves_original_rows_and_selected_id",
                          (failed["rows"],failed["selection"],failed["cursor"]),
                          (prior["rows"],prior["selection"],prior["cursor"]))
                    check("failed_refresh_preserves_all_actual_unsaved_editor_fields",
                          {k:failed[k] for k in draft},draft)
                    check("failed_refresh_preserves_manual_preview_identity",
                          {k:failed[k] for k in ("manual","preview","previewUrl")},
                          {k:prior[k] for k in ("manual","preview","previewUrl")})
                    check("failed_refresh_did_not_change_owned_corrupt_bytes",state.read_bytes()==invalid)
                    # Core writes must fail closed against actual corrupt store.
                    # Only a real button click, never direct update_profile.
                    if str(buttons["Save Profile"].cget("state"))!="disabled":
                        click(buttons["Save Profile"]);settle(.2)
                        blocked=view()
                        check("actual_save_on_corrupt_store_fails_visibly",
                              "保存失败" in blocked["status"] and blocked["statusPhysical"])
                        shot("failed-save-on-corrupt-store")
                    else:
                        check("actual_save_on_corrupt_store_fails_visibly",failed["statusPhysical"] and "读取失败" in failed["status"])
                        report["observations"]["saveWhileCorrupt"]="disabled by actual UI; no write attempted"
                    check("corrupt_store_never_overwritten",state.read_bytes()==invalid)
                    state.write_bytes(saved)
                    check("real_store_restored_exact_original_rows",list_profiles(ctx)==initial)
                    # Restart of the file service does not require recreating
                    # the user's draft. Save via the same control without
                    # reselecting/retyping after the read failure.
                    if str(buttons["Save Profile"].cget("state"))=="disabled":
                        click(buttons["Refresh"]);settle(.25)
                    if str(buttons["Save Profile"].cget("state"))!="disabled" and physical(buttons["Save Profile"],dialog):
                        click(buttons["Save Profile"]);settle(.25)
                    final=list_profiles(ctx)
                    expected_second={**second,"name":draft["name"],"patterns":[draft["patterns"]],
                                     "settings":{**second["settings"],"directory":draft["directory"]}}
                    result=view()
                    report["observations"]["afterRestoredStoreActualSave"]={"view":result,"rows":final,"expected":expected_second}
                    shot("after-restored-store-save")
                    check("restored_store_real_save_updates_only_exact_original_profile_id",final,[first,expected_second])
                    check("restored_store_actual_save_feedback_and_same_row",
                          result["statusPhysical"] and "已保存" in result["status"] and draft["name"] in result["status"]
                          and result["selection"]==[second["id"]])
                    check("restored_store_manual_preview_keeps_exact_id_after_rename",
                          result["manual"]==f"{draft['name']} · {second['id'][:8]}"
                          and f"手动指定 · {draft['name']}" in result["preview"]
                          and draft["directory"] in result["preview"])
    except Exception as exc:
        report["errors"].append(repr(exc))
        import traceback
        report["errors"].append(traceback.format_exc())
        print(traceback.format_exc(),flush=True)
        if root is not None:
            try:
                filename="exception-actual-screen.png";ImageGrab.grab(xdisplay=os.environ["DISPLAY"]).save(out/filename)
                report["screenshots"].append(filename)
            except Exception:pass
    finally:
        if pointer is not None:pointer.close()
        if root is not None:
            try:root.destroy()
            except tk.TclError:pass
        after=fingerprint(source)
        report["sourceAfter"]=after
        check("exact_source_unchanged",after,before)
        check("no_uncontrolled_tk_callback_errors",report["callbackErrors"],[])
        check("no_external_network_or_actions",report["forbiddenCalls"],[])
        check("no_fixture_exception",report["errors"],[])
        report["passed"]=bool(report["checks"]) and all(v["pass"] for v in report["checks"].values())
        (out/"report.json").write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf-8")
        print(json.dumps({"passed":sum(v["pass"] for v in report["checks"].values()),"total":len(report["checks"]),
                          "failed":[k for k,v in report["checks"].items() if not v["pass"]]},ensure_ascii=False),flush=True)
    return int(not report["passed"])


if __name__=="__main__":
    raise SystemExit(main())
