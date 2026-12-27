"""Actual native CBZ title/toolbar/keyboard smoke on ten self-authored images."""
from __future__ import annotations
import argparse,io,json,os,re,runpy,sys,tempfile,time,tkinter as tk,tkinter.font as tf,zipfile
from pathlib import Path
from tkinter import ttk
from PIL import Image,ImageDraw,ImageGrab
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/"scripts"),str(ROOT/"local-engine")]
from native_test_runtime import isolated_runtime

def run(args):
    args.out.mkdir(parents=True,exist_ok=False)
    tmp=tempfile.TemporaryDirectory()
    root=Path(tmp.name)
    os.environ.update(isolated_runtime(root/"runtime"))
    from desktop_appearance import save_mode
    save_mode(args.theme)
    orig=tk.Tk.__init__
    def scaled(w,*a,**kw):
        orig(w,*a,**kw);w.tk.call("tk","scaling",args.scale)
    tk.Tk.__init__=scaled
    import entrypoint
    from desktop_cbz_reader import show_cbz_reader
    from reader_workspace import import_book,get_book
    app=entrypoint.engine.EngineWindow(None)
    app.geometry("790x550+0+0")
    pointer=runpy.run_path(str(ROOT/"scripts/test-native-media-cleanup-batch-ui.py"))["Pointer"]()
    checks={};metrics={};errors=[];failure=[]
    app.report_callback_exception=lambda *exc:errors.append(str(exc[1]))
    def settle(n=.10):
        end=time.monotonic()+n
        while time.monotonic()<end:app.update();time.sleep(.008)
    def wait_for(predicate,timeout=2.5):
        end=time.monotonic()+timeout
        while time.monotonic()<end:
            app.update()
            if predicate():return True
            time.sleep(.012)
        return False
    def descend(w):
        for c in w.winfo_children():
            if not isinstance(c,tk.Toplevel):yield c;yield from descend(c)
    def label(w):
        if "textvariable" in w.keys() and w.cget("textvariable"):
            try:return str(w.getvar(w.cget("textvariable")))
            except tk.TclError:pass
        return str(w.cget("text")) if "text" in w.keys() else ""
    def act(w,text):
        return next((c for c in descend(w) if isinstance(c,(tk.Button,ttk.Button,tk.Checkbutton)) and label(c)==text),None)
    def bounds(w):
        return (w.winfo_rootx(),w.winfo_rooty(),w.winfo_rootx()+w.winfo_width(),w.winfo_rooty()+w.winfo_height())
    def visible(w,top):
        if w is None or not w.winfo_viewable():return False
        x,y,r,b=bounds(w);p=w.master
        while p is not None:
            a,c,d,e=bounds(p)
            if x<a or y<c or r>d or b>e:return False
            if p is top:break
            p=p.master
        return x>=0 and y>=0 and r<=app.winfo_screenwidth() and b<=app.winfo_screenheight()
    def hit(w,top):
        return visible(w,top) and app.winfo_containing(w.winfo_rootx()+w.winfo_width()//2,w.winfo_rooty()+w.winfo_height()//2) is w
    def click(w,top):
        if not hit(w,top):return False
        pointer.click(w);settle(.13);return True
    def key(k):
        pointer.key(k);settle(.13)
    def shot(n):
        settle()
        ImageGrab.grab(xdisplay=os.environ["DISPLAY"]).save(args.out/(n+".png"))
    def choose(combo,value,viewer):
        if not hit(combo,viewer):return False
        x,y,r,b=bounds(combo)
        pointer.xtst.XTestFakeMotionEvent(pointer.d,-1,r-8,(y+b)//2,0)
        pointer.xtst.XTestFakeButtonEvent(pointer.d,1,1,0);pointer.xtst.XTestFakeButtonEvent(pointer.d,1,0,0)
        pointer.x11.XSync(pointer.d,0);settle(.10)
        pop=combo.tk.call("ttk::combobox::PopdownWindow",str(combo))
        if not int(combo.tk.call("winfo","viewable",pop)):return False
        def walk(parent):
            for child in combo.tk.splitlist(combo.tk.call("winfo","children",parent)):
                yield child;yield from walk(child)
        lst=next(c for c in walk(pop) if combo.tk.call("winfo","class",c)=="Listbox")
        idx=tuple(combo.cget("values")).index(value)
        combo.tk.call(lst,"see",idx);settle(.06)
        u,v,width,height=map(int,combo.tk.splitlist(combo.tk.call(lst,"bbox",idx)))
        px=int(combo.tk.call("winfo","rootx",lst))+u+max(2,min(width//2,20))
        py=int(combo.tk.call("winfo","rooty",lst))+v+height//2
        pointer.xtst.XTestFakeMotionEvent(pointer.d,-1,px,py,0)
        pointer.xtst.XTestFakeButtonEvent(pointer.d,1,1,0);pointer.xtst.XTestFakeButtonEvent(pointer.d,1,0,0)
        pointer.x11.XSync(pointer.d,0);settle(.15)
        return combo.get()==value
    def screen_fits(w):
        x,y,r,b=bounds(w)
        return x>=0 and y>=0 and r<=app.winfo_screenwidth() and b<=app.winfo_screenheight()
    archive=root/"owned-reader.cbz"
    with zipfile.ZipFile(archive,"w",compression=zipfile.ZIP_DEFLATED) as z:
        for n in range(1,11):
            image=Image.new("RGB",(480,720),"#ffffff");draw=ImageDraw.Draw(image)
            draw.rectangle((25,25,455,695),outline="#617186",width=3)
            draw.text((50,64),f"SELF AUTHORED PAGE {n:02d}",fill="#243143")
            stream=io.BytesIO();image.save(stream,"PNG")
            z.writestr(f"{n:02d}.png",stream.getvalue())
    long_title="自有阅读内容 · "+"很长的展示标题 Example "*12+"尾标"
    book=import_book(entrypoint.engine,archive,title=long_title)
    def locator():return get_book(entrypoint.engine,book["id"]).get("locator")
    def open_reader(value):
        prior={str(w) for w in app.winfo_children() if isinstance(w,tk.Toplevel)}
        ret=show_cbz_reader(app,entrypoint.engine,value)
        viewer=ret or next(w for w in app.winfo_children() if isinstance(w,tk.Toplevel) and str(w) not in prior)
        settle(.25)
        return viewer
    def close_reader(viewer):
        if viewer.winfo_exists():viewer.tk.call(viewer.protocol("WM_DELETE_WINDOW"));settle()
    def sequence():
        try:
            viewer=open_reader(book)
            canvas=next(w for w in descend(viewer) if isinstance(w,tk.Canvas))
            checks["initial_window_fits_physical_screen"]=screen_fits(viewer)
            checks["original_wm_title_exact"]=viewer.title()==book["title"]+" · CBZ Reader"
            shot("01-default")
            viewer.geometry(args.geometry+"+0+0");settle(.25)
            checks["user_smaller_window_fits_physical_screen"]=screen_fits(viewer)
            checks["real_images_visible"]=any(canvas.type(i)=="image" for i in canvas.find_all())
            prev=act(viewer,"上一页");nxt=act(viewer,"下一页");focus=act(viewer,"Focus");detail_button=act(viewer,"完整书名")
            mode,direction=[w for w in descend(viewer) if isinstance(w,ttk.Combobox)]
            actions=(prev,nxt,mode,direction,focus)
            complete=all(hit(w,viewer) for w in actions)
            checks["all_core_long_title_controls_reachable"]=complete
            checks["core_controls_at_least_44px"]=all(visible(w,viewer) and min(w.winfo_height(),w.winfo_width())>=44 for w in actions)
            rects=[bounds(w) for w in actions if visible(w,viewer)]
            checks["toolbar_groups_do_not_overlap"]=len(rects)==len(actions) and all(max(x[0],y[0])>=min(x[2],y[2]) or max(x[1],y[1])>=min(x[3],y[3]) for n,x in enumerate(rects) for y in rects[n+1:])
            title_label=next((w for w in descend(viewer) if isinstance(w,tk.Label) and "自有阅读内容" in label(w)),None)
            display=label(title_label) if title_label else ""
            text_font=tf.Font(root=app,font=title_label.cget("font")) if title_label else None
            checks["visible_long_title_keeps_both_ends"]=bool(title_label and "…" in display and display.endswith("尾标") and text_font.measure(display)<=title_label.winfo_width()-4)
            checks["detail_button_only_when_long_title_truncated"]=hit(detail_button,viewer)
            metrics["compact_layout"]={"screen":[app.winfo_screenwidth(),app.winfo_screenheight()],"window":bounds(viewer),"canvas":bounds(canvas),"actions":[[label(w),bounds(w),w.winfo_ismapped()] for w in actions],"projected_title":display}
            minimum_height=180 if args.scale>1.8 else 320
            checks["useful_reading_canvas_without_focus_mode"]=canvas.winfo_height()>=minimum_height and visible(canvas,viewer)
            hints=next((w for w in descend(viewer) if isinstance(w,tk.Label) and "PgUp/PgDn" in label(w)),None)
            checks["keyboard_help_visible_and_readable"]=hints is not None and visible(hints,viewer) and hints.winfo_height()>=hints.winfo_reqheight()
            shot("02-long-title")
            if hit(detail_button,viewer):
                click(detail_button,viewer)
                detail=next(w for w in viewer.winfo_children() if isinstance(w,tk.Toplevel) and w.title().startswith("完整书名"))
                text=next(w for w in descend(detail) if isinstance(w,tk.Text))
                checks["complete_title_detail_exact"]=text.get("1.0","end-1c")==book["title"] and visible(text,detail) and app.focus_get() is text
                shot("03-full-title")
                key("Escape")
                checks["detail_escape_only_closes_detail"]=viewer.winfo_exists() and not detail.winfo_exists() and app.focus_get() is detail_button
                metrics["detail_escape"]={"readerExists":bool(viewer.winfo_exists()),"detailExists":bool(detail.winfo_exists()),"focus":str(app.focus_get()),"expected":str(detail_button)}
                shot("03b-detail-escape")
            else:
                checks["complete_title_detail_exact"]=False
                checks["detail_escape_only_closes_detail"]=False
            if complete and click(nxt,viewer):
                checks["real_next_vertical_advances"]=wait_for(lambda:locator()=="cbz-page:5")
                checks["real_previous_vertical_returns"]=click(prev,viewer) and wait_for(lambda:locator()=="cbz-page:1")
            else:
                checks["real_next_vertical_advances"]=False
                checks["real_previous_vertical_returns"]=False
            canvas.focus_force();settle();key("Home");key("Next")
            checks["native_pagedown_vertical_advances"]=wait_for(lambda:locator()=="cbz-page:5",.7)
            key("Prior")
            checks["native_pageup_vertical_returns"]=wait_for(lambda:locator()=="cbz-page:1",.7)
            if complete and choose(mode,"single",viewer):
                canvas.focus_force();settle();key("Home")
                checks["single_next_page_actual_button"]=click(nxt,viewer) and wait_for(lambda:locator()=="cbz-page:2")
                checks["single_previous_page_actual_button"]=click(prev,viewer) and wait_for(lambda:locator()=="cbz-page:1")
                canvas.focus_force();settle();key("Right")
                checks["ltr_right_advances_actual_page"]=wait_for(lambda:locator()=="cbz-page:2")
                key("Left")
                checks["ltr_left_returns_actual_page"]=wait_for(lambda:locator()=="cbz-page:1")
                checks["rtl_selected_with_native_popup"]=choose(direction,"rtl",viewer)
                canvas.focus_force();settle();key("Left")
                checks["rtl_left_advances_actual_page"]=wait_for(lambda:locator()=="cbz-page:2")
                key("Right")
                checks["rtl_right_returns_actual_page"]=wait_for(lambda:locator()=="cbz-page:1")
                checks["double_mode_native_selection"]=choose(mode,"double",viewer)
                canvas.focus_force();settle();key("Home")
                checks["double_next_advances_two_pages"]=click(nxt,viewer) and wait_for(lambda:locator()=="cbz-page:3")
                checks["fit_width_native_selection"]=choose(mode,"fit-width",viewer)
                canvas.focus_force();settle();key("Home")
                checks["fit_width_next_advances_page"]=click(nxt,viewer) and wait_for(lambda:locator()=="cbz-page:2")
                checks["direction_can_restore_ltr"]=choose(direction,"ltr",viewer)
                checks["vertical_mode_restores"]=choose(mode,"vertical",viewer)
                canvas.focus_force();settle();key("Home")
                shot("04-actual-modes")
                old_height=canvas.winfo_height()
                checks["focus_click_hides_chrome_and_focuses_canvas"]=click(focus,viewer) and not nxt.winfo_ismapped() and app.focus_get() is canvas
                checks["focus_mode_enlarges_reading_surface"]=canvas.winfo_height()>old_height and visible(canvas,viewer)
                shot("05-focus")
                key("Right")
                checks["focus_mode_real_keyboard_page"]=wait_for(lambda:locator()=="cbz-page:5")
                key("Escape")
                checks["escape_restores_controls_and_canvas_focus"]=viewer.winfo_exists() and all(hit(w,viewer) for w in actions) and app.focus_get() is canvas
                shot("06-escape-restored")
                key("f")
                checks["keyboard_focus_mode_toggle"]=not nxt.winfo_ismapped() and app.focus_get() is canvas
                key("f")
                checks["keyboard_focus_mode_restores"]=all(hit(w,viewer) for w in actions) and app.focus_get() is canvas
                key("Home")
                nxt.focus_force();settle();seen=[];fully=True
                for _ in range(25):
                    w=app.focus_get()
                    if w is None or w in seen or w.winfo_toplevel()!=viewer:break
                    seen.append(w);fully=fully and visible(w,viewer);key("Tab")
                checks["real_tab_cycle_all_visible_actions"]=fully and all(w in seen for w in (nxt,mode,direction,focus,canvas))
            else:
                for name in ("single_next_page_actual_button","single_previous_page_actual_button","ltr_right_advances_actual_page","ltr_left_returns_actual_page","rtl_selected_with_native_popup","rtl_left_advances_actual_page","rtl_right_returns_actual_page","double_mode_native_selection","double_next_advances_two_pages","fit_width_native_selection","fit_width_next_advances_page","direction_can_restore_ltr","vertical_mode_restores","focus_click_hides_chrome_and_focuses_canvas","focus_mode_enlarges_reading_surface","focus_mode_real_keyboard_page","escape_restores_controls_and_canvas_focus","keyboard_focus_mode_toggle","keyboard_focus_mode_restores","real_tab_cycle_all_visible_actions"):
                    checks[name]=False
            close_reader(viewer)
            latest=get_book(entrypoint.engine,book["id"])
            short=dict(latest,title="自有短书名")
            another=open_reader(short);another.geometry(args.geometry+"+0+0");settle(.20)
            short_next=act(another,"下一页")
            short_detail=act(another,"完整书名")
            checks["short_title_has_no_redundant_detail_action"]=short_detail is None or not short_detail.winfo_ismapped()
            checks["short_title_next_action_reachable"]=hit(short_next,another)
            checks["short_wm_title_exact"]=another.title()=="自有短书名 · CBZ Reader"
            shot("07-short-title")
            close_reader(another)
            checks["no_callback_errors"]=not errors
        except BaseException as exc:
            failure.append(repr(exc));print("HARNESS",repr(exc),flush=True)
        finally:
            (args.out/"result.json").write_text(json.dumps({"theme":args.theme,"scale":args.scale,"geometry":args.geometry,
                "checks":checks,"metrics":metrics,"errors":errors,"harnessFailure":failure},ensure_ascii=False,indent=2),encoding="utf-8")
            app.after(10,app.quit)
    try:
        app.after(120,sequence);app.mainloop()
    finally:
        pointer.close();app.destroy();tmp.cleanup()
    print(json.dumps(checks),flush=True)
    assert not failure and checks and all(checks.values()),(checks,failure)
if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--theme",required=True,choices=("dark","light"))
    p.add_argument("--scale",type=float,required=True)
    p.add_argument("--geometry",required=True)
    p.add_argument("--out",type=Path,required=True)
    run(p.parse_args())
