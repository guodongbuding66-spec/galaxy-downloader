"""R122 actual legacy native history fallback audit; no production writes.

Uses the actual legacy presenter (not the currently registered Task Center
sidebar), actual history store with only fresh owned synthetic records, a
real Tk physical screen and XTest keys/pointer. OS file-open is a recording
boundary (not an external launch). No user file, downloader or network.
Pair with R121 receipt test's real legacy-component case for pending/ack
ownership. This script deliberately does not set the dialog geometry.
"""
from __future__ import annotations
import argparse,hashlib,json,os,runpy,subprocess,sys,tempfile,time,traceback
from pathlib import Path
from unittest.mock import patch

FILES=("desktop_manager.py","task_center.py","desktop_hooks.py","desktop_ui.py",
       "_desktop_ui_impl.py","desktop_dpi.py","desktop_design_tokens.py",
       "job_history.py","job_queue.py","job_scheduler.py","entrypoint.py")
URL="https://owned-r122.invalid/synthetic-local-history"
ACTIONS=("清空历史","复制来源","定位文件","打开文件","重新下载")

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--source",type=Path,required=True);p.add_argument("--expect-commit",required=True);p.add_argument("--expect-tree",required=True)
    p.add_argument("--out",type=Path,required=True);p.add_argument("--geometry",default="770x520");p.add_argument("--tk-scale",type=float,required=True)
    p.add_argument("--theme",choices=("light","dark"),required=True);p.add_argument("--roundtrip",action="store_true")
    a=p.parse_args();source=a.source.resolve();out=a.out.resolve();out.mkdir(parents=True,exist_ok=False)
    def fingerprint():
        c,t=subprocess.check_output(["git","-C",str(source),"rev-parse","HEAD","HEAD^{tree}"],text=True).splitlines()
        return {"commit":c,"tree":t,"clean":not subprocess.check_output(["git","-C",str(source),"diff","HEAD","--",*[f"local-engine/{f}" for f in FILES]]),
                "sha256":{f:hashlib.sha256((source/"local-engine"/f).read_bytes()).hexdigest() for f in FILES}}
    before=fingerprint();assert (before["commit"],before["tree"],before["clean"])==(a.expect_commit,a.expect_tree,True)
    sys.path[:0]=[str(source/"local-engine"),str(source/"scripts")]
    import tkinter as tk
    from tkinter import ttk
    import tkinter.font as tkfont
    from PIL import ImageGrab
    from native_test_runtime import isolated_runtime
    report={"scope":__doc__,"source_before":before,"checks":{},"observations":{},"screens":[],"errors":[],"unexpectedTransfers":[],"fileOpenBoundary":[],"modals":[]}
    checks=report["checks"];obs=report["observations"];errors=report["errors"];calls=report["fileOpenBoundary"]
    def check(name,ok):checks[name]=bool(ok);print("PASS" if ok else "FAIL",name,flush=True)
    with tempfile.TemporaryDirectory(prefix="galaxy-owned-r122-legacy-") as temp:
        root=Path(temp);os.environ.update(isolated_runtime(root/"runtime"));os.environ["REDUCE_MOTION"]="1"
        from desktop_appearance import save_mode
        save_mode(a.theme)
        orig_tk=tk.Tk.__init__
        def scaled(w,*args,**kwargs):orig_tk(w,*args,**kwargs);w.tk.call("tk","scaling",a.tk_scale)
        tk.Tk.__init__=scaled
        import entrypoint,desktop_manager,job_history
        from desktop_hooks import registered_desktop_presenter
        from desktop_design_tokens import THEME_MODE,font
        from job_scheduler import media_worker_slot_busy
        engine=entrypoint.engine;app=engine.EngineWindow(None);app.geometry(a.geometry+"+10+10");app.update()
        sw,sh=app.winfo_screenwidth(),app.winfo_screenheight()
        report["physicalScreen"]=[sw,sh];report["actualTkScale"]=float(app.tk.call("tk","scaling"));report["theme"]=THEME_MODE
        assert THEME_MODE==a.theme
        app.report_callback_exception=lambda *exc:errors.append(str(exc[1]));app.tk.createcommand("bgerror",lambda msg:errors.append(str(msg)))
        helpers=runpy.run_path(str(source/"scripts/test-native-media-cleanup-batch-ui.py"))
        Pointer,descendants,bounds,fully_visible=(helpers[k] for k in ("Pointer","descendants","bounds","fully_visible"));pointer=Pointer()
        def shot(name):
            app.update_idletasks();p=out/(name+".png");ImageGrab.grab(xdisplay=os.environ["DISPLAY"]).save(p);report["screens"].append(p.name)
        def settle(seconds=.10):
            end=time.monotonic()+seconds
            while time.monotonic()<end:app.update();time.sleep(.008)
        def wait(pred,seconds=3):
            end=time.monotonic()+seconds
            while time.monotonic()<end:
                settle(.04)
                if pred():return True
            return bool(pred())
        def clickxy(x,y):
            assert 0<=x<sw and 0<=y<sh,(x,y,sw,sh)
            pointer.xtst.XTestFakeMotionEvent(pointer.d,-1,x,y,0);pointer.xtst.XTestFakeButtonEvent(pointer.d,1,1,0)
            pointer.xtst.XTestFakeButtonEvent(pointer.d,1,0,0);pointer.x11.XSync(pointer.d,0)
        def wheel(w,num,amount=1):
            x0,y0,x1,y1=bounds(w);x=(x0+x1)//2;y=(y0+y1)//2
            assert 0<=x<sw and 0<=y<sh and app.winfo_containing(x,y) is w,("wheel target offscreen",bounds(w))
            pointer.xtst.XTestFakeMotionEvent(pointer.d,-1,x,y,0)
            for _ in range(amount):pointer.xtst.XTestFakeButtonEvent(pointer.d,num,1,0);pointer.xtst.XTestFakeButtonEvent(pointer.d,num,0,0)
            pointer.x11.XSync(pointer.d,0);settle(.15)
        def visible(w):
            l,t,r,b=bounds(w)
            return bool(w.winfo_viewable() and 0<=l<r<=sw and 0<=t<b<=sh and fully_visible(w,w.winfo_toplevel()))
        def click(w):
            if not visible(w):return False
            pointer.click(w);settle(.12);return True
        def key(name,shift=False):
            if shift:
                c=pointer.x11.XKeysymToKeycode(pointer.d,pointer.x11.XStringToKeysym(b"Shift_L"));pointer.xtst.XTestFakeKeyEvent(pointer.d,c,1,0)
            pointer.key(name)
            if shift:pointer.xtst.XTestFakeKeyEvent(pointer.d,c,0,0);pointer.x11.XSync(pointer.d,0)
            settle(.035)
        def text(w):
            try:
                var=str(w.cget("textvariable") or "")
                return str(w.getvar(var)) if var else str(w.cget("text") or "")
            except tk.TclError:
                try:return str(w.cget("text") or "")
                except tk.TclError:return ""
        # All records are newly created by this fixture within the isolated
        # runtime. No downloaded payload or external service is involved.
        download_root=engine.default_download_dir().resolve();download_root.mkdir(parents=True,exist_ok=True)
        assert download_root.is_relative_to(root) or download_root.is_relative_to(Path(os.environ["HOME"])),download_root
        sentinel=download_root/"r122-owned-history.txt";assert not sentinel.exists()
        sentinel.write_bytes(b"R122 original synthetic local file; no media")
        sentinel_digest=hashlib.sha256(sentinel.read_bytes()).hexdigest()
        items=[("target-completed","Owned target completed 2026 — preserved local file","completed",str(sentinel)),
               ("retry-a","Owned retry alpha","failed",""),("retry-b","Owned retry beta","failed","")]
        for index in range(27):items.append((f"row-{index:02}",f"Owned scroll row {index:02}",("cancelled","failed","completed")[index%3],""))
        for ident,title,state,path in items:
            result=job_history.append_history(engine,{"id":ident,"state":state,"label":title,"fileName":title,"filePath":path,"sourceUrl":URL,
                "detail":"HTTP Error 503: Service Unavailable" if state=="failed" else "Owned metadata only.",
                "finishedAt":"2026-12-27T00:00:00Z","durationSeconds":22.3,"videoQuality":"best",
                "retryPayload":{"sourceUrl":URL,"includeAudio":False,"browser":"none","concurrentFragments":4}})
            assert result and result["id"]==ident
        initial=job_history.load_history(engine);assert len(initial)==30
        assert next(row for row in initial if row["id"]=="target-completed")["filePath"]==str(sentinel)
        # Current production sidebar still uses Task Center. Directly invoke
        # registered fallback component for compatibility coverage only.
        check("actual_sidebar_remains_task_center",registered_desktop_presenter(type(app),"history")=="task-center")
        forbidden=[]
        class NoTransfer:
            def __init__(self,*_args,**_kwargs):forbidden.append("unexpected worker");raise AssertionError("no transfer permitted")
        def record_open(path,select_file=False):
            assert Path(path).resolve()==sentinel and sentinel.exists()
            calls.append({"file":sentinel.name,"select_file":bool(select_file)})
        def locate_single(d,cls):
            found=[w for w in descendants(d) if isinstance(w,cls) and (cls is not tk.Entry or not isinstance(w,ttk.Combobox))];assert len(found)==1,(cls,len(found));return found[0]
        desired_modal=[None];modal_deadline=[0.]
        def raw_children(path):
            for child in app.tk.splitlist(app.tk.call("winfo","children",path)):
                yield child;yield from raw_children(child)
        def poll():
            if desired_modal[0] is None:return
            direction=desired_modal[0]
            if time.monotonic()>modal_deadline[0]:
                report["modals"].append({"desired":direction,"fixtureTimeout":True,"fullyOnScreen":False});desired_modal[0]=None;pointer.key("Escape");return
            names={"yes":("yes","是"),"no":("no","否"),"ok":("ok","确定")}[direction]
            for child in raw_children("."):
                if "__tk__messagebox" not in child or str(app.tk.call("winfo","class",child)) not in ("Button","TButton"):continue
                if str(app.tk.call(child,"cget","-text")).casefold() not in names or not int(app.tk.call("winfo","ismapped",child)):continue
                modal=str(app.tk.call("winfo","toplevel",child))
                labels=[str(app.tk.call(w,"cget","-text")) for w in raw_children(modal) if str(app.tk.call("winfo","class",w)) in ("Label","TLabel")]
                xywh=[int(app.tk.call("winfo",k,child)) for k in ("rootx","rooty","width","height")]
                x,y,w,h=xywh;inside=0<=x<x+w<=sw and 0<=y<y+h<=sh
                report["modals"].append({"desired":direction,"labels":labels,"button":xywh,"fullyOnScreen":inside})
                shot("modal-"+direction+"-"+str(len(report["modals"])))
                desired_modal[0]=None
                if inside:clickxy(x+w//2,y+h//2)
                else:pointer.key("Escape")
                return
            app.after(40,poll)
        def modal_click(w,direction):
            if not visible(w):return False
            desired_modal[0]=direction;modal_deadline[0]=time.monotonic()+3;app.after(40,poll);click(w)
            return desired_modal[0] is None and bool(report["modals"][-1]["fullyOnScreen"])
        try:
            with patch.object(engine,"YoutubeDL",NoTransfer),patch.object(engine,"_validated_source_url",side_effect=AssertionError("no network-admission path permitted")),patch.object(desktop_manager.extras,"_open_path",record_open):
                desktop_manager._show_history_manager(app,engine);d=app._history_window;d.focus_force();settle(.45)
                main_before=app.geometry();tree=locate_single(d,ttk.Treeview);search=locate_single(d,tk.Entry);combo=locate_single(d,ttk.Combobox)
                buttons={name:next((w for w in descendants(d) if isinstance(w,tk.Button) and text(w)==name),None) for name in ACTIONS}
                assert all(buttons.values()),[(name,str(w)) for name,w in buttons.items()]
                def controls(tag):
                    data={name:{"rect":list(bounds(w)),"mapped":bool(w.winfo_ismapped()),"hit":visible(w),"requested":[w.winfo_reqwidth(),w.winfo_reqheight()],
                                "actual":[w.winfo_width(),w.winfo_height()],"state":str(w.cget("state")),"fontLine":tkfont.Font(master=d,font=w.cget("font")).metrics("linespace")} for name,w in buttons.items()}
                    l,t,r,b=bounds(d);obs[tag]={"dialog":list(bounds(d)),"tree":list(bounds(tree)),"minimum":list(d.minsize()),"search":list(bounds(search)),
                        "filter":list(bounds(combo)),"buttons":data,"columns":[{"key":col,"width":tree.column(col,"width"),"heading":tree.heading(col,"text")} for col in tree["columns"]],
                        "xview":tree.xview(),"yview":tree.yview()}
                    check(tag+"_physical_window",0<=l<r<=sw and 0<=t<b<=sh)
                    check(tag+"_five_original_footer_actions_full_hit",all(x["hit"] and x["actual"][0]>=x["requested"][0] and x["actual"][1]>=44 for x in data.values()))
                    check(tag+"_footer_no_overlap",all(max(x["rect"][0],y["rect"][0])>=min(x["rect"][2],y["rect"][2]) or max(x["rect"][1],y["rect"][1])>=min(x["rect"][3],y["rect"][3]) for i,x in enumerate(data.values()) for y in list(data.values())[i+1:]))
                    check(tag+"_desktop_font_preserved",all(x["fontLine"]>=tkfont.Font(master=d,font=font("body_sm",bold=True)).metrics("linespace") for x in data.values()))
                    check(tag+"_search_filter_physically_available",visible(search) and visible(combo))
                    check(tag+"_table_reachable",visible(tree) and tree.winfo_height()>=60)
                    heading_style=str(tree.cget("style"))+".Heading";heading_font=ttk.Style(d).lookup(heading_style,"font") or ("Segoe UI",8,"bold")
                    for col in tree["columns"]:check(tag+"_header_"+str(col)+"_readable",tree.column(col,"width")>=tkfont.Font(master=d,font=heading_font).measure(tree.heading(col,"text")))
                    row_metrics=[];treefont=ttk.Style(d).lookup(str(tree.cget("style")),"font") or "TkDefaultFont"
                    body_line=tkfont.Font(master=d,font=treefont).metrics("linespace")
                    for iid in tree.get_children():
                        b=tree.bbox(iid)
                        if not b:continue
                        x,y,w,h=b;px=tree.winfo_rootx()+min(max(7,x+8),tree.winfo_width()-7);py=tree.winfo_rooty()+y+h//2
                        complete=0<=y and y+h<=tree.winfo_height() and 0<=px<sw and 0<=py<sh and tree.identify_row(y+h//2)==iid and app.winfo_containing(px,py) is tree
                        # Tk may return a partially visible bbox: compare
                        # to the configured regular rowheight and font line.
                        normal=int(ttk.Style(d).lookup(str(tree.cget("style")),"rowheight") or h)
                        complete=complete and h>=normal and h>=body_line
                        row_metrics.append({"id":iid,"bbox":list(b),"configuredHeight":normal,"fontLine":body_line,"complete":bool(complete)})
                    obs[tag]["rows"]=row_metrics
                    if tree.get_children():check(tag+"_two_complete_physical_rows",sum(r["complete"] for r in row_metrics)>=2)
                    shot(tag)
                controls("01-opening")
                check("all_30_original_history_records_visible_in_inventory",len(tree.get_children())==30)
                observed_times=[str(tree.set(iid,"time")) for iid in tree.get_children()]
                obs["timestamp"]={"original":"2026-12-27T00:00:00Z","display":sorted(set(observed_times))}
                check("complete_utc_timestamp_not_truncated",len(observed_times)==30 and all(value=="2026-12-27 00:00:00 UTC" for value in observed_times))
                source_values=[str(tree.set(iid,"source")) for iid in tree.get_children()]
                check("original_source_host_values_exact",len(source_values)==30 and all(v=="owned-r122.invalid" for v in source_values))
                if report["actualTkScale"]>1.8:
                    metrics=tkfont.Font(master=d,font=ttk.Style(d).lookup(str(tree.cget("style")),"font"))
                    width=int(tree.column("source","width"));minimum=max(metrics.measure(x) for x in ("example.invalid","media.example.net"))+16
                    first_source=tree.bbox(tree.get_children()[0],"source")
                    full_host=bool(first_source) and first_source[0]>=0 and first_source[0]+first_source[2]<=tree.winfo_width()-2
                    obs["high_dpi_source"]={"columnWidth":width,"commonHostsRequired":minimum,"fixtureHostWidth":metrics.measure(source_values[0]),"sourceCell":list(first_source),"fullyOnViewport":full_host}
                    check("high_dpi_source_font_and_full_host_visually_fit",width>=minimum and width>=metrics.measure(source_values[0])+4 and full_host)
                # Physical table scroll reads the oldest visible content
                # without forcing the selected row into view.
                first_y=tree.yview()
                if visible(tree) and first_y[1]<1:
                    wheel(tree,5,35);first_b=tree.yview()
                    last=tree.get_children()[-1];b=tree.bbox(last)
                    check("wheel_reaches_last_history_row",first_b[0]>first_y[0] and first_b[1]>=.999 and bool(b) and b[1]+b[3]<=tree.winfo_height())
                    wheel(tree,4,35);check("wheel_returns_to_first_row",tree.yview()[0]<=.001)
                else:check("wheel_reaches_last_history_row",first_y==(0.,1.) and all(tree.bbox(iid) for iid in tree.get_children()));check("wheel_returns_to_first_row",first_y[0]==0)
                # All columns must be reachable by standard actual horizontal
                # scrollbar when wider than the viewport; no secretly hidden columns.
                horizontal=[w for w in descendants(d) if isinstance(w,ttk.Scrollbar) and str(w.cget("orient"))=="horizontal"]
                initial_x=tree.xview();obs["horizontal"]={"initial":initial_x,"widgets":len(horizontal)}
                if initial_x[1]<.999 and horizontal and visible(horizontal[0]):
                    bar=horizontal[0];l,t,r,b=bounds(bar)
                    def thumb_drag(right):
                        width,height=bar.winfo_width(),bar.winfo_height();y=height//2
                        thumb=[x for x in range(1,width-1) if "thumb" in str(bar.identify(x,y)).lower()]
                        elements=sorted(set(str(bar.identify(x,y)) for x in range(1,width-1)))
                        if not thumb:return {"elements":elements,"dragged":False}
                        px=l+thumb[len(thumb)//2];py=t+y;dest=r-2 if right else l+1
                        pointer.xtst.XTestFakeMotionEvent(pointer.d,-1,px,py,0);pointer.xtst.XTestFakeButtonEvent(pointer.d,1,1,0)
                        pointer.x11.XSync(pointer.d,0);settle(.04)
                        for step in range(1,9):
                            xx=px+(dest-px)*step//8;pointer.xtst.XTestFakeMotionEvent(pointer.d,-1,xx,py,0);pointer.x11.XSync(pointer.d,0);settle(.015)
                        pointer.xtst.XTestFakeButtonEvent(pointer.d,1,0,0);pointer.x11.XSync(pointer.d,0);settle(.12)
                        return {"elements":elements,"dragged":True,"xview":list(tree.xview())}
                    moved=thumb_drag(True);right=tree.xview();obs["horizontal"]["right"]=right;obs["horizontal"]["rightDrag"]=moved
                    check("full_right_columns_reachable_by_real_scroll",moved["dragged"] and right[1]>=.999)
                    returned=thumb_drag(False);obs["horizontal"]["leftDrag"]=returned
                    check("horizontal_returns_left",returned["dragged"] and tree.xview()[0]<=.001)
                else:
                    check("full_right_columns_reachable_by_real_scroll",initial_x[1]>=.999)
                    check("horizontal_returns_left",initial_x[0]<=.001)
                # On the originally fitting wide/true-small profiles, use the
                # real header separator to create horizontal overflow and
                # restore the original width. This also proves the scrollbar
                # keyboard stop follows the actual overflow, not the profile.
                if initial_x==(0.,1.) and horizontal:
                    bar=horizontal[0];before_width=int(tree.column("source","width"));before_selection=tuple(tree.selection())
                    before_values={iid:tuple(tree.item(iid,"values")) for iid in tree.get_children()}
                    before_store=job_history.load_history(engine)
                    def source_divider_drag(delta):
                        first=tree.get_children()[0];cell=tree.bbox(first,"source")
                        assert cell and cell[1]>2,cell
                        boundary=cell[0]+cell[2];y=cell[1]//2
                        candidates=[boundary+offset for offset in (0,-1,1,-2,2,-3,3,-4,4)
                                    if 0<boundary+offset<tree.winfo_width()-1 and tree.identify_region(boundary+offset,y)=="separator"
                                    and tree.identify_column(boundary+offset)=="#3"]
                        assert candidates,("source separator unavailable",cell,boundary,y)
                        x=candidates[0];sx=tree.winfo_rootx()+x;sy=tree.winfo_rooty()+y;end=sx+delta
                        assert 0<=sx<sw and 0<=end<sw and 0<=sy<sh and app.winfo_containing(sx,sy) is tree
                        pointer.xtst.XTestFakeMotionEvent(pointer.d,-1,sx,sy,0);pointer.xtst.XTestFakeButtonEvent(pointer.d,1,1,0)
                        pointer.x11.XSync(pointer.d,0);settle(.04)
                        for step in range(1,9):
                            pointer.xtst.XTestFakeMotionEvent(pointer.d,-1,sx+delta*step//8,sy,0);pointer.x11.XSync(pointer.d,0);settle(.015)
                        pointer.xtst.XTestFakeButtonEvent(pointer.d,1,0,0);pointer.x11.XSync(pointer.d,0);settle(.15)
                        return {"from":[sx,sy],"to":[end,sy],"width":int(tree.column("source","width")),"xview":list(tree.xview())}
                    def traverse_bar(reverse):
                        assert click(search)
                        visited=[];seen=set();returned=False
                        for _ in range(45):
                            key("Tab",shift=reverse);focused=d.focus_displayof()
                            if focused is search:returned=True;break
                            if focused in seen:break
                            seen.add(focused);visited.append(focused)
                        return returned,bar in visited,[str(w) for w in visited]
                    growth=source_divider_drag(36);grown=int(tree.column("source","width"));actual_overflow=tree.xview()[1]<1 and visible(bar)
                    f=traverse_bar(False);r=traverse_bar(True)
                    check("manual_source_divider_creates_real_overflow",grown>before_width and actual_overflow and f[0] and f[1] and r[0] and r[1])
                    restore=[]
                    # Use the measured native column width, not a direct
                    # tree.column assignment. Small WM rounding differences
                    # are corrected with actual separator motion only.
                    for _ in range(3):
                        delta=before_width-int(tree.column("source","width"))
                        if delta==0:break
                        restore.append(source_divider_drag(delta))
                    f2=traverse_bar(False);r2=traverse_bar(True)
                    check("manual_source_restore_removes_real_overflow_tab_stop",int(tree.column("source","width"))==before_width
                          and tree.xview()==(0.,1.) and not bar.winfo_ismapped() and f2[0] and not f2[1] and r2[0] and not r2[1])
                    check("manual_divider_preserves_selected_history_and_raw_values",tuple(tree.selection())==before_selection
                          and {iid:tuple(tree.item(iid,"values")) for iid in tree.get_children()}==before_values and job_history.load_history(engine)==before_store)
                    obs["manual_source_divider"]={"originalWidth":before_width,"growth":growth,"restore":restore,
                            "overflowForward":f[2],"overflowReverse":r[2],"fittingForward":f2[2],"fittingReverse":r2[2],
                            "finalWidth":int(tree.column("source","width")),"finalXview":list(tree.xview())}
                    shot("02-source-divider-restored")
                # Genuine keyboard typing and state dropdown selection.
                if click(search):
                    for char in "target":key(char)
                    check("actual_search_exact_target",len(tree.get_children())==1 and "Owned target completed" in str(tree.item(tree.get_children()[0],"values")))
                    for _ in "target":key("BackSpace")
                    check("search_clear_returns_all",len(tree.get_children())==30)
                else:check("actual_search_exact_target",False);check("search_clear_returns_all",False)
                def choose_filter(value):
                    if not visible(combo):return False
                    l,t,r,b=bounds(combo);clickxy(r-9,(t+b)//2);settle(.12)
                    pop=str(combo.tk.call("ttk::combobox::PopdownWindow",str(combo)))
                    lbs=[child for child in raw_children(pop) if str(combo.tk.call("winfo","class",child))=="Listbox"]
                    if len(lbs)!=1:return False
                    lb=lbs[0];i=tuple(combo["values"]).index(value)
                    box=combo.tk.splitlist(combo.tk.call(lb,"bbox",i))
                    if len(box)!=4:return False
                    x,y,w,h=map(int,box);px=int(combo.tk.call("winfo","rootx",lb))+x+w//2;py=int(combo.tk.call("winfo","rooty",lb))+y+h//2
                    if not(0<=px<sw and 0<=py<sh):key("Escape");return False
                    clickxy(px,py);settle(.15);return combo.get()==value
                first_filter=choose_filter("失败")
                check("status_filter_actual_failed",first_filter and len(tree.get_children())==11 and all(tree.set(i,"state")=="失败" for i in tree.get_children()))
                second_filter=choose_filter("全部")
                check("status_filter_actual_all",second_filter and len(tree.get_children())==30)
                obs["filterAfterActual"]={"first":first_filter,"second":second_filter,"value":combo.get(),"rows":len(tree.get_children())}
                def select(title_prefix):
                    matches=[i for i in tree.get_children() if str(tree.set(i,"file")).startswith(title_prefix)]
                    if len(matches)!=1:return False
                    iid=matches[0];tree.see(iid);settle(.1)
                    box=tree.bbox(iid)
                    if not box:return False
                    x,y,w,h=box;px=tree.winfo_rootx()+max(7,min(tree.winfo_width()-7,x+10));py=tree.winfo_rooty()+y+h//2
                    if not(0<=px<sw and 0<=py<sh and app.winfo_containing(px,py) is tree and tree.identify_row(y+h//2)==iid):return False
                    clickxy(px,py);settle(.1);return tree.selection()==(iid,)
                target=select("Owned target completed")
                check("exact_owned_target_actual_selected",target)
                if target and click(buttons["复制来源"]):check("copy_source_actual_exact",d.clipboard_get()==URL)
                else:check("copy_source_actual_exact",False)
                opened=target and click(buttons["打开文件"]);revealed=target and click(buttons["定位文件"])
                check("actual_open_reveal_correct_stub_boundary",opened and revealed and calls==[{"file":sentinel.name,"select_file":False},{"file":sentinel.name,"select_file":True}])
                # Disabled vs enabled keyboard routes are verified as real
                # native Tab stops; no fake invoke or focus_force except
                # initial window activation.
                selected=select("Owned retry alpha");check("retry_row_real_selection",selected and buttons["重新下载"].cget("state")!="disabled")
                expected=[w for w in (search,combo,tree,*buttons.values()) if not isinstance(w,tk.Button) or w.cget("state")!="disabled"]
                def tabs(reverse):
                    if not click(search):return False,[]
                    walked=[];seen=set()
                    for _ in range(45):
                        key("Tab",shift=reverse);w=d.focus_displayof()
                        if w==search:break
                        if w in seen:break
                        seen.add(w);walked.append(w)
                    target_set=set(expected)-{search};actual=set(walked)
                    descriptions=[]
                    for w in walked:
                        if w is None:descriptions.append(None)
                        else:descriptions.append({"name":text(w) or str(w),"hit":visible(w)})
                    return target_set<=actual and all(visible(w) for w in walked if w is not None) and d.focus_displayof()==search,descriptions
                f,fv=tabs(False);r,rv=tabs(True)
                obs["tabs"]={"forward":fv,"backward":rv};check("forward_tab_all_actual_enabled_targets",f);check("reverse_tab_all_actual_enabled_targets",r)
                # A non-overflow horizontal bar need not be in the tab order;
                # an overflow bar must offer a genuine reachable keyboard stop.
                if horizontal:
                    hbar=horizontal[0];hname=str(hbar)
                    in_f=any(isinstance(info,dict) and info.get("name")==hname for info in fv)
                    in_r=any(isinstance(info,dict) and info.get("name")==hname for info in rv)
                    if initial_x[1]<.999:
                        check("overflow_horizontal_bar_has_forward_reverse_tab",in_f and in_r and visible(hbar))
                    else:
                        check("no_overflow_horizontal_no_useless_keyboard_stop",not in_f and not in_r)
                    obs["horizontal"]["forwardTab"]=in_f;obs["horizontal"]["reverseTab"]=in_r
                # Clear is destructive only to the fixture; real confirmation
                # dialog No then Yes must preserve owned local file.
                saved=job_history.load_history(engine)
                cancelled=modal_click(buttons["清空历史"],"no")
                check("clear_actual_cancel_preserves_all",cancelled and job_history.load_history(engine)==saved)
                confirmed=modal_click(buttons["清空历史"],"yes")
                check("clear_actual_confirm_empty_history",confirmed and not job_history.load_history(engine) and not tree.get_children())
                check("clear_history_never_deletes_local_file",sentinel.exists() and hashlib.sha256(sentinel.read_bytes()).hexdigest()==sentinel_digest)
                check("empty_history_retry_disabled",confirmed and buttons["重新下载"].cget("state")=="disabled")
                shot("09-after-clear")
                if a.roundtrip:
                    # Resize only after initial untouched-default test.
                    origin=d.geometry()
                    for tag,size in (("10-small-resize",a.geometry),("11-original-restored",origin.split("+",1)[0])):
                        d.geometry(size+"+5+5");settle(.5);controls(tag)
                    check("main_window_unchanged",app.geometry()==main_before)
                check("no_real_worker_or_network",not forbidden and not media_worker_slot_busy(app) and not calls[2:])
                check("no_callback_exceptions",not errors)
                d.tk.call(d.protocol("WM_DELETE_WINDOW"));settle(.1);check("legacy_close_clears_reference",getattr(app,"_history_window",None) is None)
        except BaseException as exc:
            report["exception"]=repr(exc);report["traceback"]=traceback.format_exc();print(report["traceback"],flush=True)
            try:shot("exception")
            except Exception:pass
        finally:
            report["unexpectedTransfers"]=forbidden;pointer.close();app.destroy();tk.Tk.__init__=orig_tk
    report["source_after"]=fingerprint();check("source_unchanged",before==report["source_after"])
    report["passed"]=all(checks.values()) and not errors and not report["unexpectedTransfers"] and "exception" not in report
    (out/"report.json").write_text(json.dumps(report,ensure_ascii=False,indent=2));print(json.dumps({"total":len(checks),"passed":sum(checks.values()),"exception":report.get("exception")},ensure_ascii=False))
    raise SystemExit(0 if report["passed"] else 1)
if __name__=="__main__":main()
