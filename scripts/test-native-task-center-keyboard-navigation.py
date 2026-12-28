"""Real native Task Center keyboard range/boundary/navigation, owned synthetic rows only."""
import argparse,json,os,runpy,sys,tempfile,time,traceback,tkinter as tk
from pathlib import Path
from tkinter import ttk,font as tkfont
from PIL import ImageGrab
P=argparse.ArgumentParser();P.add_argument("--base-source",type=Path,help="Exact unchanged source modules for a sparse QA checkout");P.add_argument("--out",type=Path,required=True);P.add_argument("--theme",required=True);P.add_argument("--scale",type=float,required=True);P.add_argument("--geometry",required=True)
P.add_argument("--expect-full-table",action="store_true",help="Require all rows visible; PageDown must not change selection or viewport")
a=P.parse_args();root=Path(__file__).resolve().parents[1];source=(a.base_source or root).resolve();a.out.mkdir(parents=True,exist_ok=False)
# Sparse QA replaces only task_center.py; every other module is the exact
# unchanged base. In a normal checkout root==source and no overlay is needed.
sys.path[:0]=[str(root/"local-engine"),str(source/"scripts"),str(source/"local-engine")]
from native_test_runtime import isolated_runtime, task_center_model_values
tmp=tempfile.TemporaryDirectory();os.environ.update(isolated_runtime(Path(tmp.name)/"runtime"))
from desktop_appearance import save_mode
save_mode(a.theme);orig=tk.Tk.__init__
def scaled(w,*args,**kw):orig(w,*args,**kw);w.tk.call("tk","scaling",a.scale)
tk.Tk.__init__=scaled
# entrypoint adds its own module directory to sys.path. Intercept just
# the changed module at normal import time when using the sparse QA tree,
# rather than changing product modules or import order.
if root != source:
    import importlib.abc, importlib.util
    class TaskCenterOverlay(importlib.abc.MetaPathFinder):
        def find_spec(self, fullname, path=None, target=None):
            if fullname == "task_center":
                return importlib.util.spec_from_file_location(fullname, root/"local-engine"/"task_center.py")
    finder=TaskCenterOverlay()
    sys.meta_path.insert(0,finder)
import entrypoint,task_center
if root != source:
    sys.meta_path.remove(finder)
assert Path(task_center.__file__).resolve()==(root/"local-engine"/"task_center.py").resolve()
from desktop_hooks import show_desktop_presenter
# Realistic bounded ordinary history detail; no existing user files.
long_source="https://example.invalid/owned-clipboard-source/"+("manual-segment-"*18)+"source-end"
long_label="Owned historical label "+("precision text segment "*7)+"TITLE-END"
long_detail=("Synthetic historical detail: one can recover all information with the keyboard. "*4)+"DETAIL-END"
long_advice=("Synthetic ordinary UI advice, no external command. "*6)+"ADVICE-END"
rows=[]
for i in range(14):
    rows.append({"kind":"history","key":f"h:owned-{i}","state":"failed" if i%2==0 else "completed",
                 "sourceHost":"example.invalid","sourceUrl":long_source if i==0 else "https://example.invalid/owned-"+str(i),
                 "videoQuality":"720p","when":"12:34 UTC","whenDetail":"12:34 UTC","label":long_label if i==0 else f"Owned historical item {i:02}",
                 "labelDetail":long_label if i==0 else f"Owned historical item {i:02}","detail":long_detail if i==0 else "Synthetic ordinary detail.",
                 "advice":long_advice if i==0 else "Synthetic ordinary advice.","failureLabel":"测试信息" if i==0 else "",
                 "item":{"id":f"owned-{i}","state":"failed" if i%2==0 else "completed","retryable":False,"smartRetryable":False}})
# Keep the production filter and Task Center row identity logic, using
# only local synthetic presentation models. Never start a real task.
def presentation(*_):return [dict(x,**({"item":dict(x["item"])} if "item" in x else {})) for x in rows]
task_center._task_rows=presentation
task_center.extras._sync_history_button=lambda *_a,**_kw:None
app=entrypoint.engine.EngineWindow(None)
app.geometry(a.geometry+"+0+0")
errors=[];checks={};metrics={};failure=[];actions=[]
app.report_callback_exception=lambda *x:errors.append(repr(x[1]))
app.tk.createcommand("bgerror",lambda s:errors.append(str(s)))
def forbidden(*_a,**_k):actions.append("unexpected job");raise AssertionError("no job may start")
app.start_job=forbidden
ptr=runpy.run_path(str(source/"scripts/test-native-media-cleanup-batch-ui.py"))["Pointer"]()
def settle(s=.09):
    end=time.monotonic()+s
    while time.monotonic()<end:app.update();time.sleep(.008)
def record(k,v):checks[k]=bool(v);print(k,checks[k],flush=True)
def text(w):
    if w is None:return ""
    if "textvariable" in w.keys() and w.cget("textvariable"):
        return str(w.getvar(w.cget("textvariable")))
    return str(w.cget("text")) if "text" in w.keys() else ""
def walk(w):
    for c in w.winfo_children():yield c;yield from walk(c)
def rect(w):return [w.winfo_rootx(),w.winfo_rooty(),w.winfo_rootx()+w.winfo_width(),w.winfo_rooty()+w.winfo_height()]
def hit(w):
    if w is None or not w.winfo_viewable():return False
    a,b,c,d=rect(w);return 0<=a<c<=app.winfo_screenwidth() and 0<=b<d<=app.winfo_screenheight() and app.winfo_containing((a+c)//2,(b+d)//2) is w
def click(x,y,button=1):
    ptr.xtst.XTestFakeMotionEvent(ptr.d,-1,int(x),int(y),0);ptr.xtst.XTestFakeButtonEvent(ptr.d,button,1,0);ptr.xtst.XTestFakeButtonEvent(ptr.d,button,0,0);ptr.x11.XSync(ptr.d,0);settle()
def click_widget(w):
    assert hit(w),(w,rect(w));a,b,c,d=rect(w);click((a+c)//2,(b+d)//2)
def key(k,*mods):
    def C(n):return ptr.x11.XKeysymToKeycode(ptr.d,ptr.x11.XStringToKeysym(n.encode("ascii")))
    for m in mods:ptr.xtst.XTestFakeKeyEvent(ptr.d,C(m),1,0)
    ptr.xtst.XTestFakeKeyEvent(ptr.d,C(k),1,0);ptr.xtst.XTestFakeKeyEvent(ptr.d,C(k),0,0)
    for m in reversed(mods):ptr.xtst.XTestFakeKeyEvent(ptr.d,C(m),0,0)
    ptr.x11.XSync(ptr.d,0);settle()
def shot(n):settle();ImageGrab.grab(xdisplay=os.environ["DISPLAY"]).save(a.out/(n+".png"))
def focus():
    w=app.focus_get();return [str(w),w.winfo_class(),text(w)] if w is not None else []
def case():
    try:
        settle(.25);show_desktop_presenter(app,"history");d=app._task_center_window;d.geometry(a.geometry+"+5+5");d.focus_force();settle(.4)
        tree=next(w for w in walk(d) if isinstance(w,ttk.Treeview));detail=next(w for w in walk(d) if isinstance(w,tk.Text))
        btn=lambda name:next((w for w in walk(d) if isinstance(w,tk.Button) and text(w)==name),None)
        def selected():return [str(task_center_model_values(tree,i)[4]) for i in tree.selection()]
        def select_index(i):
            iid=tree.get_children()[i]
            bounds=tree.bbox(iid)
            assert bounds and bounds[1]+bounds[3]<=tree.winfo_height(),(i,bounds)
            click(tree.winfo_rootx()+min(15,bounds[0]+15),tree.winfo_rooty()+bounds[1]+bounds[3]//2)
        select_index(0);record("actual_select_first_history",tree.selection()==(tree.get_children()[0],) and app.focus_get() is tree)
        record("full_ordinary_details_content_preserved",all(token in detail.get("1.0","end") for token in ("TITLE-END","DETAIL-END","ADVICE-END","source-end")))
        shot("01-history-selected")
        trace=[]
        # Enter read-only details by real keyboard traversal only.
        for _ in range(15):
            trace.append(focus())
            if app.focus_get() is detail:break
            key("Tab")
        metrics["tab_to_detail"]=trace
        record("real_keyboard_reaches_readonly_detail",app.focus_get() is detail)
        if app.focus_get() is detail:
            before=detail.yview();key("Next");p1=detail.yview()
            key("Next");p2=detail.yview()
            record("real_PageDown_moves_detail",p1[0]>before[0] and p2[0]>=p1[0])
            shot("02-detail-pagedown")
            # Advice is now the first actionable block, while the original
            # technical detail remains the final content. Require real full
            # glyph rectangles, not Tk's possible partial-line bbox alone.
            def token_geometry(token):
                first=detail.search(token,"1.0","end",exact=True)
                if not first:return {"full":False,"boxes":[]}
                height=tkfont.Font(master=detail,font=detail.cget("font")).metrics("linespace")
                inset_x=sum(detail.winfo_pixels(detail.cget(k)) for k in ("borderwidth","highlightthickness","padx"))
                inset_y=sum(detail.winfo_pixels(detail.cget(k)) for k in ("borderwidth","highlightthickness","pady"))
                boxes=[detail.bbox(detail.index(first+f"+{offset}c")) for offset in range(len(token))]
                def fully_visible(box):
                    return bool(box and box[2]>0 and box[3]>=height
                                and box[0]>=inset_x and box[0]+box[2]<=detail.winfo_width()-inset_x
                                and box[1]>=inset_y and box[1]+box[3]<=detail.winfo_height()-inset_y)
                return {"full":all(fully_visible(box) for box in boxes),"boxes":boxes,
                        "linespace":height,"insets":[inset_x,inset_y],"yview":detail.yview()}
            key("End","Control_L");end=detail.yview()
            end_token=token_geometry("DETAIL-END")
            record("real_Control_End_reaches_last_actual_content",end[1]>=.999 and end_token["full"])
            shot("03-detail-end")
            key("Home","Control_L");top=detail.yview()
            record("real_Control_Home_reaches_top",top[0]<.001)
            # Locate the now-earlier advice end with real native key presses.
            # No programmatic see(), selection, yview, or insertion movement:
            # Down traverses actual display lines from Ctrl+Home. Inspect the
            # visible result after each press, retaining the original scroll
            # and full-copy contracts and independently proving both ends.
            advice_token=token_geometry("ADVICE-END");advice_steps=[]
            for _ in range(200):
                if advice_token["full"] or app.focus_get() is not detail:break
                prior=(str(detail.index("insert")),detail.yview())
                key("Down")
                current=(str(detail.index("insert")),detail.yview())
                advice_steps.append({"index":current[0],"yview":current[1]})
                advice_token=token_geometry("ADVICE-END")
                if current==prior:break
            record("real_keyboard_reaches_entire_advice_end",app.focus_get() is detail and advice_token["full"])
            shot("03b-advice-end")
            key("Home","Control_L");copy_top=detail.yview()
            record("real_Control_Home_before_full_copy",copy_top[0]<.001)
            metrics["detail_keyboard_scroll"]={"before":before,"page1":p1,"page2":p2,"end":end,"home":top,
                "copy_home":copy_top,"detail_end":end_token,"advice_end":advice_token,"advice_key_steps":advice_steps,
                "content_chars":len(detail.get("1.0","end-1c")), "detail_rect":rect(detail)}
            # Read-only text should support standard keyboard selection/copy
            # without modifying the fixture data. Ctrl+Home, Ctrl+Shift+End
            # are platform-native Text selection shortcuts, not synthetic API.
            app.clipboard_clear();app.clipboard_append("owned pre-copy marker")
            content=detail.get("1.0","end-1c")
            key("End","Control_L","Shift_L");ranges=detail.tag_ranges("sel")
            chosen=detail.get(*ranges) if len(ranges)==2 else ""
            key("c","Control_L")
            try:copied=app.clipboard_get()
            except tk.TclError:copied=""
            record("keyboard_select_copy_entire_readonly_detail",chosen.rstrip("\n")==content.rstrip("\n") and copied.rstrip("\n")==content.rstrip("\n"))
            record("readonly_copy_does_not_modify",detail.get("1.0","end-1c")==content and detail.cget("state")=="disabled")
            metrics["select_copy"]={"selection_ranges":[str(x) for x in ranges],"selected_chars":len(chosen),"copied_chars":len(copied),"expected_chars":len(content),"copy_matches":copied.rstrip("\n")==content.rstrip("\n")}
            shot("04-detail-selection-copy")
            key("Tab");record("detail_keyboard_Tab_exits",app.focus_get() is not detail)
            key("Tab","Shift_L");record("detail_reverse_Tab_returns",app.focus_get() is detail)
        # Real tree focus, keyboard extended selection and actual action state.
        select_index(0)
        children=tuple(tree.get_children())
        key("Down","Shift_L")
        record("real_Shift_Down_multiselect_history",tree.selection()==children[:2] and tree.focus()==children[1])
        record("multi_history_action_unavailable",all(str(btn(n).cget("state"))=="disabled" for n in ("复制来源","打开文件","定位文件","原参数重试","智能重试")))
        key("Down","Shift_L")
        record("successive_shift_down_keeps_original_anchor",tree.selection()==children[:3] and tree.focus()==children[2])
        key("Up","Shift_L")
        record("reverse_shift_up_shrinks_same_range",tree.selection()==children[:2] and tree.focus()==children[1])
        key("Up","Shift_L")
        record("shift_back_to_anchor_single",tree.selection()==(children[0],) and tree.focus()==children[0] and str(btn("复制来源").cget("state"))!="disabled")
        key("End","Shift_L")
        record("shift_end_selects_range_not_hidden_rows",tree.selection()==children and tree.focus()==children[-1])
        record("shift_end_multiselection_blocks_single_actions",str(btn("复制来源").cget("state"))=="disabled")
        shot("05-keyboard-range-end")
        key("Home","Shift_L")
        record("shift_home_returns_original_anchor",tree.selection()==(children[0],) and tree.focus()==children[0])
        # Plain arrows remain native; Home/End explicitly move to the current
        # filtered list boundaries, not an unrelated record.
        key("Down");record("real_Down_collapses_to_one",tree.selection()==(children[1],) and tree.focus()==children[1] and str(btn("复制来源").cget("state"))!="disabled")
        key("End");last=tree.focus()
        cb=tree.bbox(last)
        record("real_End_tree_last_logical_row",last==children[-1] and tree.selection()==(last,) and bool(cb) and cb[1]+cb[3]<=tree.winfo_height())
        metrics["tree_end"]={"focus":last,"selected":selected(),"yview":tree.yview(),"bounds":cb}
        key("Home","Shift_L")
        record("shift_home_from_last_extends_all",tree.selection()==children and tree.focus()==children[0])
        key("Down","Shift_L")
        record("shift_reversal_from_last_anchor",tree.selection()==children[1:] and tree.focus()==children[1])
        key("Home");first=tree.focus()
        cb=tree.bbox(first)
        record("real_Home_tree_first_logical_row",first==children[0] and tree.selection()==(first,) and bool(cb) and cb[1]+cb[3]<=tree.winfo_height())
        metrics["tree_home"]={"focus":first,"selected":selected(),"yview":tree.yview(),"bounds":cb}
        # Native PageDown still scrolls without selecting another task.
        before_sel=tree.selection();before_view=tree.yview();before_focus=tree.focus()
        key("Next");after_view=tree.yview()
        metrics["tree_page_down"]={"before":before_view,"after":after_view,"selectionUnchanged":tree.selection()==before_sel,"focusUnchanged":tree.focus()==before_focus,"expectFullTable":a.expect_full_table}
        # The original overflow profiles remain strict. A separate full-table
        # profile checks that paging a table with no overflow changes nothing.
        if a.expect_full_table:
            record("real_tree_PageDown_full_table_not_reselects",before_view==(0.0,1.0) and after_view==before_view and tree.selection()==before_sel and tree.focus()==before_focus)
        else:
            record("real_tree_PageDown_scrolls_not_reselects",before_view[0]==0.0 and before_view[1]<1.0 and after_view[0]>before_view[0] and tree.selection()==before_sel and tree.focus()==before_focus)
        key("Prior")
        record("real_tree_PageUp_restores_view_and_selection",tree.yview()==before_view and tree.selection()==before_sel and tree.focus()==before_focus)
        key("a","Control_L")
        record("real_Control_A_selects_displayed_rows",tree.selection()==children and tree.focus()==children[0])
        metrics["ctrl_a"]={"count":len(tree.selection()),"visible_rows":len(children),"focus":tree.focus()}
        shot("06-control-a-all-history")
        # An actual mouse selection starts a fresh anchor, including when
        # Ctrl-click left a non-contiguous selection with the old cursor.
        key("Home")
        def modifier_click_index(i,mod):
            iid=tree.get_children()[i];bounds=tree.bbox(iid)
            assert bounds and bounds[1]+bounds[3]<=tree.winfo_height(),(i,bounds)
            code=ptr.x11.XKeysymToKeycode(ptr.d,ptr.x11.XStringToKeysym(mod.encode("ascii")))
            ptr.xtst.XTestFakeKeyEvent(ptr.d,code,1,0);ptr.x11.XSync(ptr.d,0)
            click(tree.winfo_rootx()+min(15,bounds[0]+15),tree.winfo_rooty()+bounds[1]+bounds[3]//2)
            ptr.xtst.XTestFakeKeyEvent(ptr.d,code,0,0);ptr.x11.XSync(ptr.d,0);settle()
        modifier_click_index(1,"Control_L")
        record("mouse_control_multiselect_still_native",set(tree.selection())=={children[0],children[1]})
        # A keyboard navigation after mouse gesture uses current cursor,
        # never an old shift sequence from before the gesture.
        key("Down","Shift_L")
        record("shift_after_mouse_uses_current_focus",tree.focus()==children[1] and tree.selection()==children[:2])
        # True search text typing limits Ctrl+A to the filtered table.
        search=next(w for w in walk(d) if isinstance(w,tk.Entry))
        click_widget(search)
        for k in ("i","t","e","m","space","0"):key(k)
        settle(.15)
        shown=tuple(tree.get_children())
        record("actual_search_limits_displayed_rows",len(shown)==9)
        select_index(0);key("a","Control_L")
        record("control_a_excludes_hidden_rows",tree.selection()==shown)
        shot("07-filtered-control-a")
        before=tuple(tree.selection())
        click_widget(search);key("a","Control_L")
        record("control_a_in_text_does_not_select_table",tree.selection()==before and app.focus_get() is search)
        # Clear through native keyboard text editing, not a product stub.
        key("Home","Control_L");key("End","Control_L","Shift_L");key("BackSpace")
        settle(.20)
        if search.get():
            # X11 Entry uses line-based Home/End; select its actual contents
            # by genuine mouse drag if the platform didn't select with keys.
            x,y,r,b=rect(search)
            ptr.xtst.XTestFakeMotionEvent(ptr.d,-1,r-3,(y+b)//2,0)
            ptr.xtst.XTestFakeButtonEvent(ptr.d,1,1,0)
            ptr.xtst.XTestFakeMotionEvent(ptr.d,-1,x+3,(y+b)//2,0)
            ptr.xtst.XTestFakeButtonEvent(ptr.d,1,0,0);ptr.x11.XSync(ptr.d,0);settle();key("BackSpace")
        settle(.15)
        record("clear_query_restores_without_old_range_anchor",search.get()=="" and len(tree.get_children())==14)
        # Mixed and queue-only selections derive real action states, not
        # merely painted table highlights. No queue command is dispatched.
        q1={"kind":"queued","key":"q:owned-a","state":"queued","jobId":"owned-a","label":"Owned waiting A","sourceUrl":"https://example.invalid/waiting-a","sourceHost":"example.invalid","videoQuality":"720p","when":"#1"}
        q2=dict(q1,key="q:owned-b",jobId="owned-b",label="Owned waiting B",sourceUrl="https://example.invalid/waiting-b",when="#2")
        rows[0:0]=[q1,q2];settle(.85)
        # Existing offscreen selected row is not promoted; Home is explicit.
        tree.focus_force();settle();key("Home")
        record("queue_home_actual_first",selected()==["Owned waiting A"])
        key("Down","Shift_L")
        record("keyboard_queue_multi_eligible_actions",selected()==["Owned waiting A","Owned waiting B"] and str(btn("移到顶部").cget("state"))!="disabled" and str(btn("移除等待").cget("state"))!="disabled" and all(str(btn(n).cget("state"))=="disabled" for n in ("上移","下移","复制来源","打开文件")))
        key("a","Control_L")
        record("mixed_selection_disables_queue_and_single_actions",len(tree.selection())==len(tree.get_children()) and all(str(btn(n).cget("state"))=="disabled" for n in ("移到顶部","移除等待","复制来源","打开文件")))
        key("Home")
        record("queue_plain_home_restores_single_copy",selected()==["Owned waiting A"] and str(btn("复制来源").cget("state"))!="disabled")
        copy=btn("复制来源")
        for _ in range(30):
            if app.focus_get() is copy:break
            key("Tab")
        record("real_Tab_reaches_single_copy",app.focus_get() is copy)
        if app.focus_get() is copy:
            key("space")
            try:clip=app.clipboard_get()
            except tk.TclError:clip=""
            record("real_space_copy_exact_single_row",clip==q1["sourceUrl"])
        shot("08-queue-single-copy")
        record("no_job_or_external_action",not actions)
    except BaseException as e:
        failure.append(repr(e));traceback.print_exc()
        try:shot("failure")
        except Exception:pass
    finally:app.after(10,app.quit)
try:app.after(180,case);app.mainloop()
finally:
    (a.out/"report.json").write_text(json.dumps({"theme":a.theme,"scale":a.scale,"screen":[app.winfo_screenwidth(),app.winfo_screenheight()],"geometry":a.geometry,"checks":checks,"metrics":metrics,"errors":errors,"failure":failure,"actions":actions},ensure_ascii=False,indent=2),encoding="utf8")
    ptr.close();app.destroy();tmp.cleanup()
print(sum(checks.values()),"/",len(checks),errors,failure,flush=True)
assert checks and all(checks.values()) and not errors and not failure
