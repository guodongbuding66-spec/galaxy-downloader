"""R127 actual course-page Treeview ownership and usable lesson data.

Real production native styles/entry button, actual Tk dialog and XTest user
actions, real indexed owned silent video fixtures and course SQLite. A
misparented row is never clicked in the underlying main window. Progress/note
writes are attempted only via the correctly owned, physically reachable UI.
No media playback, external data, network, or downloader admission.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import runpy
import shutil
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


def identity(source):
    def git(*args):
        return subprocess.check_output(["git","-C",str(source),*args],text=True).strip()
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
    p.add_argument("--geometry",default="1120x760")
    a=p.parse_args()
    source=a.source.resolve()
    before=identity(source)
    assert Path(__file__).resolve().is_relative_to(source)
    assert (before["commit"],before["tree"],before["clean"])==(a.expect_commit,a.expect_tree,True),before
    out=a.out.resolve()
    out.mkdir(parents=True,exist_ok=False)
    report={"scope":__doc__,"sourceBefore":before,"theme":a.theme,"requestedGeometry":a.geometry,
            "checks":{},"observations":{},"operations":{"status":"not run"},"screenshots":[],
            "errors":[],"callbackErrors":[],"forbiddenCalls":[],"passed":False}
    def check(name,value):
        report["checks"][name]=bool(value)
        print("PASS" if value else "FAIL",name,flush=True)

    def forbidden(*_args,**_kwargs):
        report["forbiddenCalls"].append("forbidden runtime call")
        raise AssertionError("Only owned local course data, no network/open/download")

    sys.path[:0]=[str(source/"scripts"),str(source/"local-engine")]
    root=pointer=None
    try:
        with tempfile.TemporaryDirectory(prefix="r127-owned-course-page-") as tmp:
            base=Path(tmp)
            from native_test_runtime import isolated_runtime
            os.environ.update(isolated_runtime(base/"runtime"))
            for key,name in (("HOME","home"),("XDG_CONFIG_HOME","config"),("XDG_CACHE_HOME","cache"),
                             ("XDG_DATA_HOME","data-home"),("XDG_STATE_HOME","state-home"),("TMPDIR","tmp")):
                directory=base/name
                directory.mkdir()
                os.environ[key]=str(directory)
            os.environ.update({k:"http://127.0.0.1:9" for k in ("HTTP_PROXY","HTTPS_PROXY","ALL_PROXY",
                               "http_proxy","https_proxy","all_proxy")})
            os.environ.update(NO_PROXY="127.0.0.1,localhost",no_proxy="127.0.0.1,localhost")
            from desktop_appearance import save_mode
            save_mode(a.theme)
            import desktop_learning, desktop_course_resume, course_workspace
            from media_library import sync_media_library,list_media_items,resolve_media_item_path
            from course_structure import upsert_course_section,set_course_item_metadata
            downloads=base/"downloads"
            downloads.mkdir()
            api=desktop_learning._api(SimpleNamespace(default_download_dir=lambda:downloads))
            ctx=api.context
            assert all(path.resolve().is_relative_to(base) for path in
                       (ctx.data_dir(),ctx.state_dir(),ctx.default_download_dir()))
            first=downloads/"owned-first.mp4"
            second=downloads/"owned-second.mp4"
            subprocess.run(["ffmpeg","-nostdin","-v","error","-f","lavfi","-i","testsrc2=size=160x96:rate=12",
                            "-t","6","-an","-c:v","libx264","-threads","1","-pix_fmt","yuv420p",
                            "-movflags","+faststart",str(first)],check=True,timeout=30)
            shutil.copyfile(first,second)
            probe=json.loads(subprocess.check_output(["ffprobe","-v","error","-show_streams","-show_format",
                                                       "-of","json",str(first)],text=True))
            check("owned_silent_fixture_no_music_or_audio",len(probe["streams"])==1
                  and probe["streams"][0]["codec_type"]=="video"
                  and abs(float(probe["format"]["duration"])-6)<.05)
            files=(first,second)
            labels=("Owned lesson one","Owned lesson two")
            count=sync_media_library(ctx,[{"state":"completed","filePath":str(f),"fileName":f.name,
                                          "label":label,"durationSeconds":6} for f,label in zip(files,labels)])
            ids={row["fileName"]:row["id"] for row in list_media_items(ctx)}
            check("actual_index_owns_two_lesson_files",count==2 and len(ids)==2
                  and all(resolve_media_item_path(ctx,ids[f.name])==f.resolve() for f in files))
            course=api.create_course({"name":"Owned R127 Course"})["course"]
            section=upsert_course_section(ctx,course["id"],provider_section_id="r127:chapter:1",
                                          title="Owned chapter",position=1)
            items=[api.add_item(course["id"],{"mediaId":ids[f.name]})["item"] for f in files]
            for i,item in enumerate(items,1):
                set_course_item_metadata(ctx,item["id"],section_id=section["id"],
                                         provider_item_id=f"r127:lesson:{i}",provider_position=i)
                api.set_progress(item["id"],{"progressSeconds":i,"completed":False})
            expected={item["id"]:label for item,label in zip(items,labels)}
            # Distinct real course and lesson ID to prove ordinary user
            # course-switch events still rebuild when intentionally chosen.
            other_course=api.create_course({"name":"Owned R127 Other Course"})["course"]
            other_item=api.add_item(other_course["id"],{"mediaId":ids[first.name]})["item"]
            api.set_progress(other_item["id"],{"progressSeconds":3,"completed":False})
            other_initial=api.items(other_course["id"])["items"]
            intended=items[1]["id"]
            untouched=items[0]["id"]
            def course_state():
                state={row["id"]:{"title":row["title"],"progressSeconds":row["progressSeconds"],
                                  "completed":row["completed"]} for row in api.items(course["id"])["items"]}
                return {"items":state,"notes":{item_id:api.notes(item_id)["notes"] for item_id in expected}}
            initial=course_state()
            check("real_course_sqlite_exact_two_distinct_lessons",course_workspace.course_database_path(ctx).is_file()
                  and set(initial["items"])==set(expected)
                  and all(initial["items"][k]["title"]==v for k,v in expected.items())
                  and initial["items"][untouched]["progressSeconds"]==1
                  and initial["items"][intended]["progressSeconds"]==2
                  and not any(initial["notes"].values()))
            fixture=runpy.run_path(str(source/"scripts/test-native-media-cleanup-batch-ui.py"))
            descendants,bounds=fixture["descendants"],fixture["bounds"]

            with (patch.object(desktop_course_resume.webbrowser,"open_new_tab",forbidden),
                  patch.object(socket,"getaddrinfo",forbidden),patch.object(socket,"create_connection",forbidden),
                  patch.object(socket.socket,"connect",forbidden),patch.object(socket.socket,"connect_ex",forbidden)):
                root=tk.Tk()
                root.tk.call("tk","scaling",a.tk_scale)
                sw,sh=root.winfo_screenwidth(),root.winfo_screenheight()
                root.geometry(f"{min(1200,sw-10)}x{min(800,sh-10)}+0+0")
                root.report_callback_exception=lambda *exc:report["callbackErrors"].append(str(exc[1]))
                root.tk.createcommand("bgerror",lambda msg:report["callbackErrors"].append(str(msg)))
                import desktop_native_v17 as native,desktop_ui
                native.ui=desktop_ui
                root.configure(bg=desktop_ui.BG)
                root.option_add("*Font","{Segoe UI} 11")
                native._configure_styles(root)
                style=ttk.Style(root)
                report["productionStyle"]={"mode":str(native.THEME_MODE),"ttkTheme":str(style.theme_use()),
                                           "font":str(root.option_get("font","Font"))}
                check("actual_production_style_initialized",native.THEME_MODE==a.theme and bool(root.option_get("font","Font")))
                root._advanced_panel=tk.Frame(root,bg=desktop_ui.BG)
                root._advanced_panel.pack(fill="x",padx=18,pady=16)
                desktop_learning._add_learning_entry(root,ctx)
                pointer=fixture["Pointer"]()
                def settle(seconds=.15):
                    until=time.monotonic()+seconds
                    while time.monotonic()<until:
                        root.update()
                        time.sleep(.004)
                def click_xy(x,y):
                    assert 0<=x<sw and 0<=y<sh,(x,y,sw,sh)
                    assert pointer.xtst.XTestFakeMotionEvent(pointer.d,-1,int(x),int(y),0)
                    assert pointer.xtst.XTestFakeButtonEvent(pointer.d,1,1,0)
                    assert pointer.xtst.XTestFakeButtonEvent(pointer.d,1,0,0)
                    pointer.x11.XSync(pointer.d,0)
                    settle(.14)
                def mod(key,down):
                    code=pointer.x11.XKeysymToKeycode(pointer.d,pointer.x11.XStringToKeysym(key.encode("ascii")))
                    assert code
                    assert pointer.xtst.XTestFakeKeyEvent(pointer.d,code,1 if down else 0,0)
                    pointer.x11.XSync(pointer.d,0)
                def physical(w,top):
                    box=bounds(w)
                    if not w.winfo_viewable() or not (0<=box[0]<box[2]<=sw and 0<=box[1]<box[3]<=sh):
                        return False
                    l,t,r,b=bounds(top)
                    return l<=box[0]<box[2]<=r and t<=box[1]<box[3]<=b and root.winfo_containing(
                        (box[0]+box[2])//2,(box[1]+box[3])//2) is w
                def shot(name,widget=None):
                    box=None if widget is None else bounds(widget)
                    if box is not None:
                        assert 0<=box[0]<box[2]<=sw and 0<=box[1]<box[3]<=sh
                    filename=name+".png"
                    ImageGrab.grab(xdisplay=os.environ["DISPLAY"],bbox=box).save(out/filename)
                    report["screenshots"].append(filename)

                root.focus_force()
                settle(.25)
                entry=next(w for w in descendants(root._advanced_panel) if isinstance(w,tk.Button)
                           and w.cget("text")=="打开学习中心")
                assert physical(entry,root)
                pointer.click(entry)
                settle(.2)
                dialog=root._learning_workspace_window
                dialog.geometry(a.geometry+"+5+5")
                dialog.focus_force()
                settle(.30)
                notebook=next(w for w in descendants(dialog) if isinstance(w,ttk.Notebook))
                course_tab_id=next(t for t in notebook.tabs() if notebook.tab(t,"text")=="课程")
                tab=dialog.nametowidget(course_tab_id)
                tab_index=notebook.index(course_tab_id)
                candidates=[]
                for y in range(2,min(notebook.winfo_height(),75),3):
                    xs=[]
                    for x in range(2,notebook.winfo_width()-2,4):
                        try:
                            if notebook.index(f"@{x},{y}")==tab_index:xs.append(x)
                        except tk.TclError:
                            pass
                    if xs:candidates.append((len(xs),y,xs))
                assert candidates
                _,y,xs=max(candidates)
                click_xy(notebook.winfo_rootx()+xs[len(xs)//2],notebook.winfo_rooty()+y)
                check("actual_learning_course_tab_entry",notebook.select()==course_tab_id and tab.winfo_viewable())
                course_list=next(w for w in descendants(tab) if isinstance(w,tk.Listbox))
                def choose_course_entry(course_record):
                    values=tuple(str(v) for v in course_list.get(0,"end"))
                    index=next(i for i,v in enumerate(values) if v.startswith(course_record["name"]+" · "))
                    course_list.see(index)
                    settle(.05)
                    x,y,w,h=course_list.bbox(index)
                    px=course_list.winfo_rootx()+min(x+16,course_list.winfo_width()-5)
                    py=course_list.winfo_rooty()+y+h//2
                    assert course_list.nearest(y+h//2)==index and root.winfo_containing(px,py) is course_list
                    click_xy(px,py)
                    assert course_list.curselection()==(index,),(values,course_list.curselection())
                    return index
                original_course_index=choose_course_entry(course)
                # Identify by the real public progress column and owned
                # SQLite item IDs, excluding the separate navigation tree.
                keys=["item:"+item_id for item_id in expected]
                matching=[w for w in descendants(root) if isinstance(w,ttk.Treeview) and tuple(w["columns"])==("progress",)
                          and all(w.exists(key) for key in keys)]
                check("actual_course_tree_contains_owned_item_ids",len(matching)==1)
                assert len(matching)==1,[(str(w),str(w.winfo_toplevel())) for w in matching]
                tree=matching[0]
                owned=tree.winfo_toplevel() is dialog and str(tree).startswith(str(tab)+".")
                course_controls={str(w.cget("text")):w for w in descendants(tab) if isinstance(w,tk.Button)}
                progress_button=course_controls["保存进度"]
                note_button=course_controls["保存笔记"]
                edit_parent=next(w.master for w in descendants(tab) if isinstance(w,tk.Label) and w.cget("text")=="进度(s)")
                fields=[w for w in edit_parent.winfo_children() if isinstance(w,tk.Entry)]
                assert len(fields)==2
                progress_field,note_field=fields
                def widget_state(w):
                    return {"path":str(w),"parent":str(w.winfo_parent()),"toplevel":str(w.winfo_toplevel()),
                            "bounds":list(bounds(w)),"mapped":bool(w.winfo_viewable()),
                            "hitInCourseDialog":physical(w,dialog),"width":w.winfo_width(),"height":w.winfo_height(),
                            "reqWidth":w.winfo_reqwidth(),"reqHeight":w.winfo_reqheight()}
                report["observations"]["actualCourseTree"]={**widget_state(tree),"courseTab":str(tab),
                    "courseDialog":str(dialog),"mainWindow":str(root),"ownedByCourseTab":owned,
                    "rows":[{"iid":key,"title":tree.item(key,"text"),"values":list(tree.item(key,"values")),
                             "bbox":list(tree.bbox(key)) if tree.bbox(key) else []} for key in keys]}
                report["observations"]["criticalControls"]={str(w.cget("text")):widget_state(w)
                    for w in (progress_button,note_button)}
                report["observations"]["editors"]=[widget_state(w) for w in fields]
                check("course_tree_is_owned_by_actual_course_tab",owned)
                check("no_course_data_tree_leaks_to_main_window",tree.winfo_toplevel() is not root)
                check("course_tree_native_rows_are_exact",all(tree.item("item:"+item_id,"text")==title
                                                               for item_id,title in expected.items()))
                course_events=[]
                def observe_course_selection(_event):
                    course_events.append({"selection":list(course_list.curselection()),
                                           "rows":list(tree.get_children()),
                                           "primaryOwner":str(root.tk.call("selection","own","-selection","PRIMARY"))})
                course_list.bind("<<ListboxSelect>>",observe_course_selection,add="+")
                new_course_index=choose_course_entry(other_course)
                other_key="item:"+other_item["id"]
                check("actual_user_course_switch_loads_other_real_lesson",
                      course_list.curselection()==(new_course_index,) and tree.exists(other_key)
                      and not any(tree.exists(key) for key in keys) and tree.item(other_key,"text")==labels[0])
                original_course_index=choose_course_entry(course)
                check("actual_user_course_switch_back_restores_exact_real_lessons",
                      course_list.curselection()==(original_course_index,) and all(tree.exists(key) for key in keys)
                      and not tree.exists(other_key))
                report["observations"]["courseListSelection"]={"exportselection":str(course_list.cget("exportselection")),
                          "originalIndex":original_course_index,"otherIndex":new_course_index,"realEvents":course_events}
                actions_reachable=all(physical(w,dialog) and w.winfo_height()>=44 and w.winfo_width()>=w.winfo_reqwidth()
                                      for w in (progress_button,note_button))
                editors_reachable=all(physical(w,dialog) and w.winfo_reqheight()<=w.winfo_height() for w in fields)
                check("course_save_note_and_progress_actual_targets",actions_reachable)
                check("course_progress_note_editors_reachable",editors_reachable)
                action_names=("下载课程","取消下载","重试同步","创建空课程","保存笔记","标记完成","保存进度")
                all_actions=[course_controls[name] for name in action_names]
                action_boxes=[bounds(w) for w in all_actions]
                check("all_seven_actual_course_action_controls_reachable",
                      all(physical(w,dialog) and w.winfo_height()>=44 and w.winfo_width()>=w.winfo_reqwidth()
                          for w in all_actions) and all(max(box[0],other[0])>=min(box[2],other[2])
                          or max(box[1],other[1])>=min(box[3],other[3])
                          for i,box in enumerate(action_boxes) for other in action_boxes[i+1:]))
                form_parents=[next(w.master for w in descendants(tab) if isinstance(w,tk.Label) and w.cget("text")==text)
                              for text in ("课程 URL","课程名（可选）")]
                form_inputs=[w for par in form_parents for w in par.winfo_children()
                             if isinstance(w,(tk.Entry,ttk.Combobox,ttk.Checkbutton))]
                check("actual_source_and_managed_course_inputs_reachable",
                      len(form_inputs)==5 and all(physical(w,dialog) and w.winfo_height()>=w.winfo_reqheight()
                                                      for w in form_inputs))
                report["observations"]["allCourseButtons"]={str(w.cget("text")):widget_state(w) for w in all_actions}
                report["observations"]["formInputs"]=[widget_state(w) for w in form_inputs]
                shot("course-page-actual-dialog",dialog)
                shot("main-and-course-page-actual-screen")
                def row_point(key):
                    box=tree.bbox(key,"#0")
                    if not box:
                        return None
                    x,y,w,h=box
                    px=tree.winfo_rootx()+x+min(w-2,44)
                    py=tree.winfo_rooty()+y+h//2
                    lx,ly,rx,by=bounds(dialog)
                    return (px,py) if (owned and w>2 and h>2 and 0<=y<y+h<=tree.winfo_height()
                          and lx<=px<rx and ly<=py<by and root.winfo_containing(px,py) is tree
                          and tree.identify_row(y+h//2)==key) else None

                if owned:
                    tree.see("item:"+intended)
                    settle()
                target=row_point("item:"+intended)
                check("selected_real_course_lesson_clickable_in_dialog",target is not None)
                def whole_row(key):
                    box=tree.bbox(key,"#0")
                    return bool(row_point(key) and box and tree.identify_row(box[1]+1)==key
                                and tree.identify_row(box[1]+box[3]-2)==key)
                check("two_owned_course_lesson_rows_complete_and_hit",all(whole_row(key) for key in keys))
                if not (owned and target and actions_reachable and editors_reachable):
                    report["operations"]={"status":"blocked","reason":"course lesson tree or required editor/action not physically reachable in its dialog; no leaked-root or programmatic action used",
                                          "databaseBefore":initial,"databaseAfter":course_state()}
                    check("actual_course_note_and_progress_user_path_completed",False)
                    check("blocked_path_preserved_owned_database",course_state()==initial)
                else:
                    click_xy(*target)
                    assert tree.selection()==("item:"+intended,)
                    check("actual_selected_lesson_id_exact",tree.selection()==("item:"+intended,))
                    check("selected_progress_editor_matches_database",progress_field.get()=="2")
                    edit_evidence=[]
                    report["observations"]["editorSelectionPhases"]=edit_evidence
                    initial_event_count=len(course_events)
                    def edit_phase(w,phase):
                        owner=str(root.tk.call("selection","own","-selection","PRIMARY"))
                        snap={"field":"progress" if w is progress_field else "note","phase":phase,
                              "value":w.get(),"textSelected":bool(w.selection_present()),"primaryOwner":owner,
                              "entryPath":str(w),"courseSelectedIndices":list(course_list.curselection()),
                              "treeSelection":list(tree.selection()),"treeCursor":str(tree.focus()),
                              "exactLessonRows":[key for key in keys if tree.exists(key)],
                              "courseSelectEvents":len(course_events)}
                        snap["intact"]=(course_list.curselection()==(original_course_index,)
                            and tree.selection()==("item:"+intended,) and tree.focus()=="item:"+intended
                            and all(tree.exists(key) for key in keys) and len(course_events)==initial_event_count)
                        edit_evidence.append(snap)
                    def type_entry(w,value):
                        assert physical(w,dialog)
                        pointer.click(w)
                        settle(.05)
                        edit_phase(w,"actual-click")
                        pointer.key("Home")
                        mod("Shift_L",True)
                        try:pointer.key("End")
                        finally:mod("Shift_L",False)
                        settle(.05)
                        edit_phase(w,"actual-shift-end-selection")
                        pointer.key("BackSpace")
                        settle(.05)
                        edit_phase(w,"actual-delete")
                        root.clipboard_clear()
                        root.clipboard_append(value)
                        root.update_idletasks()
                        edit_phase(w,"clipboard-ready")
                        mod("Control_L",True)
                        try:pointer.key("v")
                        finally:mod("Control_L",False)
                        settle(.10)
                        edit_phase(w,"actual-paste")
                        assert w.get()==value,(w.get(),value)
                    note="Owned R127 lesson-two note"
                    type_entry(progress_field,"4")
                    type_entry(note_field,note)
                    shot("course-lesson-two-before-writes",dialog)
                    check("actual_entry_selection_claims_x11_primary_without_course_loss",any(
                          phase["field"]=="progress" and phase["phase"]=="actual-shift-end-selection"
                          and phase["textSelected"] and phase["primaryOwner"]==phase["entryPath"]
                          for phase in edit_evidence))
                    check("actual_editor_selection_paste_keeps_course_and_exact_lesson",
                          bool(edit_evidence) and all(phase["intact"] for phase in edit_evidence))
                    if not all(phase["intact"] for phase in edit_evidence):
                        report["operations"]={"status":"blocked","reason":"real editor selection unexpectedly changed course/lesson identity; no write attempted",
                                               "databaseBefore":initial,"databaseAfter":course_state()}
                    assert tree.selection()==("item:"+intended,)
                    pointer.click(note_button)
                    settle(.25)
                    after_note=course_state()
                    check("real_selected_lesson_note_correct_timestamp",len(after_note["notes"][intended])==1
                          and after_note["notes"][intended][0]["body"]==note
                          and after_note["notes"][intended][0]["timestampSeconds"]==4
                          and after_note["notes"][untouched]==initial["notes"][untouched])
                    check("note_does_not_mutate_progress",after_note["items"]==initial["items"])
                    assert tree.selection()==("item:"+intended,) and progress_field.get()=="4"
                    pointer.click(progress_button)
                    settle(.25)
                    done=course_state()
                    check("real_selected_lesson_progress_saved_only_to_intended_id",
                          done["items"][intended]["progressSeconds"]==4
                          and done["items"][untouched]==initial["items"][untouched]
                          and done["notes"]==after_note["notes"])
                    check("successful_progress_keeps_actual_selected_lesson_identity",
                          tree.selection()==("item:"+intended,) and tree.focus()=="item:"+intended
                          and progress_field.get()=="4")
                    report["operations"]={"status":"real user clicks executed","selectedItem":intended,
                        "otherItem":untouched,"databaseBefore":initial,"databaseAfterNote":after_note,
                        "databaseAfterProgress":done,"postSaveSelection":list(tree.selection()),"postSaveCursor":tree.focus()}
                    shot("course-page-saved-progress-and-note",dialog)
                    # Continue naturally without reselecting the lecture.
                    # A previous successful save must not silently route
                    # the next note to another lesson.
                    if tree.selection()==("item:"+intended,) and progress_field.get()=="4":
                        follow_note="Owned R127 note after saving progress"
                        type_entry(note_field,follow_note)
                        pointer.click(note_button)
                        settle(.20)
                        follow=course_state()
                        check("followup_note_without_reselection_correct_lesson",
                              {n["body"] for n in follow["notes"][intended]}=={note,follow_note}
                              and next(n for n in follow["notes"][intended] if n["body"]==follow_note)["timestampSeconds"]==4
                              and follow["notes"][untouched]==initial["notes"][untouched]
                              and follow["items"]==done["items"])
                        report["operations"]["databaseAfterFollowupNote"]=follow
                        assert tree.selection()==("item:"+intended,)
                        complete_button=course_controls["标记完成"]
                        assert physical(complete_button,dialog)
                        pointer.click(complete_button)
                        settle(.25)
                        completed=course_state()
                        check("mark_completed_updates_only_same_owned_lesson",completed["items"][intended]["completed"]
                              and completed["items"][intended]["progressSeconds"]==4
                              and completed["items"][untouched]==initial["items"][untouched]
                              and completed["notes"]==follow["notes"]
                              and tree.selection()==("item:"+intended,))
                        report["operations"]["databaseAfterCompletion"]=completed
                        shot("course-page-followup-note-completed",dialog)
                    else:
                        check("followup_note_without_reselection_correct_lesson",False)
                        check("mark_completed_updates_only_same_owned_lesson",False)
                        report["operations"]["followupBlocked"]="wrong actual selection, no unintended writes"
                    check("actual_course_note_and_progress_user_path_completed",True)
                check("other_real_course_unchanged_by_editor_and_writes",api.items(other_course["id"])["items"]==other_initial
                      and not api.notes(other_item["id"])["notes"])
                check("no_network_or_unexpected_native_callbacks",not report["forbiddenCalls"] and not report["callbackErrors"])
            pointer.close()
            pointer=None
            root.destroy()
            root=None
    except Exception as exc:
        report["errors"].append(type(exc).__name__+": "+str(exc))
        print(report["errors"][-1],flush=True)
    finally:
        if pointer is not None:pointer.close()
        if root is not None:root.destroy()
        report["sourceAfter"]=identity(source)
        check("source_unchanged",report["sourceAfter"]==before)
        report["passed"]=bool(report["checks"] and all(report["checks"].values()) and not report["errors"])
        (out/"report.json").write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf-8")
    print("RESULT",sum(report["checks"].values()),"/",len(report["checks"]),flush=True)
    return 0 if report["passed"] else 1


if __name__=="__main__":
    raise SystemExit(main())
