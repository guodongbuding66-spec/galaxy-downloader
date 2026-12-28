"""Actual Tk media-library compact layout and title focus.

Only displayed fixture records/summary are injected. Nothing is downloaded,
indexed from disk, opened, deleted or modified in the user's library.
"""
from __future__ import annotations
import argparse,json,os,runpy,sys,tempfile,time,tkinter as tk,tkinter.font as tf
from pathlib import Path
from tkinter import ttk
from types import SimpleNamespace
from unittest.mock import patch
from PIL import ImageGrab
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/"scripts"),str(ROOT/"local-engine")]
from native_test_runtime import isolated_runtime
from native_workbench_test_views import select_view

def run(args):
    args.out.mkdir(parents=True,exist_ok=False)
    temp=tempfile.TemporaryDirectory()
    os.environ.update(isolated_runtime(Path(temp.name)/"runtime"))
    from desktop_appearance import save_mode
    save_mode(args.theme)
    orig=tk.Tk.__init__
    def scaled(w,*a,**kw):
        orig(w,*a,**kw);w.tk.call("tk","scaling",args.scale)
    tk.Tk.__init__=scaled
    import entrypoint,desktop_library as library,desktop_ui as ui
    from desktop_hooks import show_desktop_presenter
    app=entrypoint.engine.EngineWindow(None)
    app.geometry(("1366x900" if args.scale<2 else "790x550")+"+0+0")
    pointer=runpy.run_path(str(ROOT/"scripts/test-native-media-cleanup-batch-ui.py"))["Pointer"]()
    checks={}
    metrics={}
    errors=[]
    app.report_callback_exception=lambda *exc:errors.append(str(exc[1]))
    def settle(seconds=.10):
        end=time.monotonic()+seconds
        while time.monotonic()<end:
            app.update();time.sleep(.008)
    def descendants(w):
        for c in w.winfo_children():
            if not isinstance(c,tk.Toplevel):yield c;yield from descendants(c)
    def label(w):
        return str(w.cget("text")) if "text" in w.keys() else ""
    def button(w,text):return next(x for x in descendants(w) if isinstance(x,tk.Button) and label(x)==text)
    def bounds(w):return (w.winfo_rootx(),w.winfo_rooty(),w.winfo_rootx()+w.winfo_width(),w.winfo_rooty()+w.winfo_height())
    def visible(w,top):
        if not w.winfo_viewable():return False
        x,y,r,b=bounds(w)
        p=w.master
        while p is not None:
            xx,yy,rr,bb=bounds(p)
            if x<xx or y<yy or r>rr or b>bb:return False
            if p is top:break
            p=p.master
        return 0<=x and 0<=y and r<=app.winfo_screenwidth() and b<=app.winfo_screenheight()
    def hit(w,top):
        return visible(w,top) and app.winfo_containing(w.winfo_rootx()+w.winfo_width()//2,w.winfo_rooty()+w.winfo_height()//2) is w
    def click(w,top):
        assert hit(w,top),(str(w),bounds(w))
        pointer.click(w);settle()
    def key(k):pointer.key(k);settle(.17)
    def shot(n):
        settle()
        ImageGrab.grab(xdisplay=os.environ["DISPLAY"]).save(args.out/(n+".png"))
    def tab_tour(top,start):
        start.focus_force();settle();seen=[]
        for _ in range(40):
            w=top.focus_get()
            if w is None or w.winfo_toplevel() is not top or w in seen:break
            seen.append(w)
            if not visible(w,top):return False,[str(x) for x in seen]
            key("Tab")
        return bool(seen),[str(x) for x in seen]
    records=[]
    common="自有静音界面样例 — 项目归档｜"+"很长的中文文件名称及英文序列 Example "*7
    fixture=[
        {"id":"a","title":common+"最终版本 A","fileName":"synthetic-only-A.png","mediaType":"image","sourceHost":"fixture.example.invalid","sourceUrl":"https://example.invalid/a","sizeBytes":1024,"available":True,"tags":["素材","2026"],"finishedAt":"2026-12-26T12:34:56Z"},
        {"id":"b","title":common+"最终版本 B","fileName":"synthetic-only-B.png","mediaType":"image","sourceHost":"fixture.example.invalid","sourceUrl":"https://example.invalid/b","sizeBytes":2048,"available":True,"tags":["测试"],"finishedAt":"2026-12-25T13:10:10Z"},
        {"id":"c","title":"自造静音测试片段（仅UI数据）","fileName":"synthetic.mp4","mediaType":"video","sourceHost":"fixture.example.invalid","sourceUrl":"https://example.invalid/c","sizeBytes":4096,"durationSeconds":3,"videoQuality":"1080p","available":False,"tags":[],"finishedAt":"2026-12-24T10:30:00Z"},
    ]
    def subset(media_type,available):
        return [dict(x) for x in records if (not media_type or media_type==x["mediaType"])
                and (available is None or available is x["available"])]
    def fake_list(_engine,limit=500,media_type=None,available=None):return subset(media_type,available)[:limit]
    def fake_search(_engine,query,limit=500,media_type=None,available=None):return [
        x for x in subset(media_type,available)
        if query.casefold() in x["title"].casefold() or query.casefold() in x["fileName"].casefold()
    ][:limit]
    def fake_summary(_engine):return SimpleNamespace(total=len(records),available=sum(x["available"] for x in records),missing=sum(not x["available"] for x in records),video=sum(x["mediaType"]=="video" for x in records),audio=sum(x["mediaType"]=="audio" for x in records))
    try:
        with patch.object(library,"list_media_items",side_effect=fake_list),patch.object(library,"search_media_items",side_effect=fake_search),patch.object(library,"media_library_summary",side_effect=fake_summary),patch.object(library,"sync_media_library",return_value=None):
            settle(.20)
            select_view(app,"queue")
            settle()
            main_opener=app._media_library_button
            # The 800px screen can exceed the main workspace's minimum
            # geometry: use the existing native presenter only if its actual
            # owner button is off screen. Other sizes must click the real one.
            actual_owner=hit(main_opener,app)
            if actual_owner:click(main_opener,app)
            else:show_desktop_presenter(app,"library");settle()
            dialog=app._media_library_window
            dialog.geometry(args.geometry+"+0+0");settle(.21)
            search,tags=[w for w in descendants(dialog) if isinstance(w,tk.Entry) and not isinstance(w,ttk.Combobox)]
            tree=next(w for w in descendants(dialog) if isinstance(w,ttk.Treeview))
            sync=button(dialog,"重新同步")
            title_button=button(dialog,"标题详情")
            actions=[button(dialog,s) for s in ("保存标签","标题详情","复制来源","定位文件","打开文件")]
            compact=args.scale>1.8 and dialog.winfo_height()<620
            intro=next(w for w in descendants(dialog) if isinstance(w,tk.Label) and label(w).startswith("仅索引本机下载目录"))
            metrics["real_owner_clicked"]=actual_owner
            checks["empty_sync_is_primary_and_reachable"]=hit(sync,dialog) and sync.cget("bg")==ui.COLOR["button_primary"]
            checks["empty_unavailable_actions_disabled"]=all(str(w.cget("state"))=="disabled" for w in actions) and str(tags.cget("state"))=="disabled"
            checks["compact_empty_hides_only_unavailable_actions"]=(not compact or (not tags.winfo_ismapped() and all(not w.winfo_ismapped() for w in actions)))
            metrics["empty_tree_height"]=tree.winfo_height()
            shot("00-empty")
            checks["empty_keyboard_reachable"]=tab_tour(dialog,search)[0]
            records.extend(fixture)
            start=time.monotonic();click(sync,dialog);metrics["three_rows_sync_ms"]=round((time.monotonic()-start)*1000,2)
            assert len(tree.get_children())==3
            checks["first_record_restores_all_real_controls"]=tags.winfo_ismapped() and all(hit(w,dialog) and w.winfo_height()>=44 for w in actions)
            tree.yview_moveto(0);settle()
            rows=[tree.bbox(i) for i in tree.get_children()]
            height=tree.winfo_height()
            metrics["populated"]={"tree_height":height,"heading_height":rows[0][1],"row_height":rows[0][3],
                                  "body_height":height-rows[0][1],
                                  "complete_rows":sum(bool(r) and r[1]+r[3]<=height for r in rows)}
            checks["compact_at_least_two_complete_rows"]=not compact or metrics["populated"]["complete_rows"]>=2
            checks["ordinary_explanation_stays_visible"]=not compact and intro.winfo_ismapped() or compact and not intro.winfo_ismapped()
            checks["selected_controls_keyboard_reachable"]=tab_tour(dialog,search)[0]
            font=tf.Font(root=app,font=ttk.Style(dialog).lookup("Galaxy.Library.Treeview","font"))
            def projected(i):return tree.set(i,"title")
            def raw(i):return tree.item(i,"values")[-1]
            def fits(i):return font.measure(projected(i))<=tree.column("title","width")-16
            checks["long_common_prefix_titles_distinguishable"]=projected("0")!=projected("1") and projected("0").endswith("最终版本 A") and projected("1").endswith("最终版本 B") and fits("0") and fits("1")
            checks["complete_raw_titles_unchanged"]=raw("0")==fixture[0]["title"] and raw("1")==fixture[1]["title"]
            metrics["titles"]={"width":tree.column("title","width"),"a":projected("0"),"b":projected("1")}
            shot("01-populated")
            # Real column-separator mouse drag with the native table. The
            # projection must follow the measured column width, not data.
            def drag_title(delta):
                tree.xview_moveto(0);settle()
                x,y,width,_=tree.bbox("0","#1")
                sy=max(2,y//2)
                sep=next((v for v in range(x+width-6,x+width+5) if tree.identify_region(v,sy)=="separator"),None)
                if sep is None:raise AssertionError("title separator is not reachable")
                sx=tree.winfo_rootx()+sep;gy=tree.winfo_rooty()+sy
                pointer.xtst.XTestFakeMotionEvent(pointer.d,-1,sx,gy,0)
                pointer.xtst.XTestFakeButtonEvent(pointer.d,1,1,0)
                pointer.xtst.XTestFakeMotionEvent(pointer.d,-1,sx+delta,gy,0)
                pointer.xtst.XTestFakeButtonEvent(pointer.d,1,0,0)
                pointer.x11.XSync(pointer.d,0);settle(.20)
            old_width=tree.column("title","width");old_projection=projected("0")
            drag_title(-90)
            new_width=tree.column("title","width")
            checks["native_column_drag_reprojects_title"]=new_width<old_width and projected("0")!=old_projection and projected("0").endswith("最终版本 A") and fits("0") and raw("0")==fixture[0]["title"]
            metrics["drag"]={"before":old_width,"after":new_width,"projection":projected("0")}
            shot("02-column-resized")
            narrow_projection=projected("0")
            drag_title(90)
            checks["enlarging_column_restores_more_title"]=tree.column("title","width")>new_width and projected("0")!=narrow_projection and fits("0") and raw("0")==fixture[0]["title"]
            # Search the distinguishing suffix, not the projected preview.
            click(search,dialog);search.delete(0,"end");search.insert(0,"最终版本 B");settle()
            checks["search_uses_complete_title"]=len(tree.get_children())==1 and raw(tree.get_children()[0])==fixture[1]["title"]
            search.delete(0,"end");search.insert(0,"no-match-owned-fixture");settle()
            checks["filter_empty_keeps_real_recovery_controls"]=len(tree.get_children())==0 and hit(search,dialog) and hit(sync,dialog)
            checks["filter_empty_does_not_claim_sync_is_filter_reset"]=sync.cget("bg")!=ui.COLOR["button_primary"]
            shot("03-filter-empty")
            search.delete(0,"end");settle()
            checks["clearing_filter_restores_actions"]=len(tree.get_children())==3 and all(hit(w,dialog) for w in actions)
            # A bounded 500-record display fixture, including many long
            # names. Real timing is UI-only and does not measure indexing.
            for n in range(3,500):
                records.append({"id":str(n),"title":common+f"归档 {n:04d}" if n%5==0 else f"自有媒体 {n:04d}",
                    "fileName":f"fixture-{n:04d}.png","mediaType":"image","sizeBytes":1024,"available":True,"tags":[]})
            start=time.monotonic();click(sync,dialog)
            metrics["500_rows_display_ms"]=round((time.monotonic()-start)*1000,2)
            checks["500_fixture_rows_preserve_full_and_projected_identity"]=len(tree.get_children())==500 and fits("0") and raw("0")==fixture[0]["title"]
            tree.see("0");settle()
            start=time.monotonic();drag_title(-60)
            metrics["500_rows_native_resize_ms"]=round((time.monotonic()-start)*1000,2)
            checks["500_row_column_resize_remains_distinguishable"]=fits("0") and projected("0").endswith("最终版本 A") and projected("1").endswith("最终版本 B")
            shot("03b-500-row-fixture")
            # Restore only the synthetic display list; no real records exist.
            records[:]=fixture
            click(sync,dialog)
            # Inspect a genuinely selected missing fixture row; no file is
            # opened, only the visual enabled/disabled state is checked.
            tree.see("2");settle()
            tree.selection_set("2");tree.focus("2");settle()
            checks["missing_record_retains_title_but_disables_open"]=str(button(dialog,"打开文件").cget("state"))=="disabled" and str(button(dialog,"标题详情").cget("state"))!="disabled"
            shot("04-missing")
            tree.see("0");tree.selection_set("0");tree.focus("0");settle()
            checks["available_record_restores_open_button"]=str(button(dialog,"打开文件").cget("state"))!="disabled"
            click(title_button,dialog)
            detail=dialog._galaxy_title_details
            text=next(w for w in descendants(detail) if isinstance(w,tk.Text))
            checks["full_title_and_filename_readable"]=fixture[0]["title"] in text.get("1.0","end-1c") and fixture[0]["fileName"] in text.get("1.0","end-1c")
            click(button(detail,"复制标题"),detail)
            checks["copy_full_title_is_exact"]=app.clipboard_get()==fixture[0]["title"]
            text.yview_moveto(1);settle()
            checks["full_title_details_reaches_last_line"]=text.yview()[1]>=.999 and text.bbox("end-1c") is not None
            shot("05-full-title-end")
            # Native title detail is modeless. Move it to the top left only
            # if necessary to expose the real owner button, as a user can.
            if not hit(title_button,dialog):
                detail.geometry(f"{detail.winfo_width()}x{detail.winfo_height()}+0+0");settle()
            assert hit(title_button,dialog)
            title_button.focus_force();settle();key("space")
            checks["reopen_same_detail_focuses_readable_text"]=dialog._galaxy_title_details is detail and app.focus_get() is text
            shot("06-reopened-detail")
            key("Escape")
            checks["first_escape_closes_only_detail"]=bool(dialog.winfo_exists()) and not detail.winfo_exists()
            checks["first_escape_restores_title_action"]=bool(dialog.winfo_exists()) and app.focus_get() is title_button
            shot("07-escape-once")
            if dialog.winfo_exists():
                key("Escape")
                checks["second_escape_closes_library"]=not dialog.winfo_exists()
                checks["library_close_restores_real_main_owner"]=(not actual_owner or app.focus_get() is main_opener)
            else:
                checks["second_escape_closes_library"]=False
                checks["library_close_restores_real_main_owner"]=False
            checks["no_callback_errors"]=not errors
    finally:
        (args.out/"result.json").write_text(json.dumps({"theme":args.theme,"scale":args.scale,"geometry":args.geometry,"checks":checks,"metrics":metrics,"errors":errors},ensure_ascii=False,indent=2),encoding="utf-8")
        pointer.close();app.destroy();temp.cleanup()
    print(json.dumps(checks),flush=True)
    assert checks and all(checks.values()),checks

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--theme",choices=("dark","light"),required=True)
    p.add_argument("--scale",type=float,required=True)
    p.add_argument("--geometry",required=True)
    p.add_argument("--out",type=Path,required=True)
    run(p.parse_args())
