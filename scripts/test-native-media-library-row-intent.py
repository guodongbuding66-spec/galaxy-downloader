"""Actual media-library row activation and readable title on owned local data.

Real SQLite/history, Tk/XTest and path resolution. Only the final OS file
opener and message-box presentation are observed; no download, external site,
user file or credential is accessed.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import os
import runpy
import sys
import tempfile
import time
import tkinter as tk
from pathlib import Path
from tkinter import font as tkfont, ttk
from unittest.mock import patch

from PIL import Image, ImageDraw, ImageGrab

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "local-engine"), str(ROOT / "scripts")]
from native_test_runtime import isolated_runtime


def run(args):
    out = args.screens.resolve()
    out.mkdir(parents=True, exist_ok=False)
    checks, errors, screens, opens, notices = {}, [], [], [], []
    report = {"theme": args.theme, "geometry": args.geometry, "tkScale": args.tk_scale,
              "sourceSHA256": hashlib.sha256((ROOT/"local-engine/desktop_library.py").read_bytes()).hexdigest(),
              "checks": checks, "errors": errors, "screens": screens, "opens": opens, "messages": notices}
    with tempfile.TemporaryDirectory(prefix="owned-library-intent-", dir=out.parent) as tmp:
        runtime = Path(tmp)
        os.environ.update(isolated_runtime(runtime/"runtime"))
        from desktop_appearance import read_mode, save_mode
        if args.theme == "light":
            save_mode("light")
        assert read_mode() == args.theme
        old_init = tk.Tk.__init__

        def scaled(w, *a, **kw):
            old_init(w, *a, **kw)
            w.tk.call("tk", "scaling", args.tk_scale)
        tk.Tk.__init__ = scaled

        import entrypoint
        import desktop_library as desktop
        from job_history import append_history, load_history
        from media_library import list_media_items, media_library_path, media_library_summary
        engine = entrypoint.engine
        app = engine.EngineWindow(None)
        app.geometry(("1020x720" if args.tk_scale > 2 else "1366x900") + "+10+10")
        helper = runpy.run_path(str(ROOT/"scripts/test-native-media-cleanup-batch-ui.py"))
        Pointer, descendants, bounds, fully_visible = (helper[k] for k in ("Pointer","descendants","bounds","fully_visible"))
        pointer = Pointer()
        app.report_callback_exception = lambda *exc: errors.append(str(exc[1]))
        app.tk.createcommand("bgerror", lambda msg: errors.append(str(msg)))
        downloads = engine.default_download_dir()
        downloads.mkdir(parents=True, exist_ok=True)
        alpha_title = "Owned alpha " + ("多语言真实标题与文件识别 / long title " * 7).strip()
        assert len(alpha_title) <= 220
        beta_title = "Owned beta image"
        missing_title = "Owned missing image"
        files = {alpha_title: downloads/"owned-alpha.png", beta_title: downloads/"owned-beta.png"}
        for index, file in enumerate(files.values()):
            image = Image.new("RGB", (40, 28), (20+index*70, 90, 180))
            ImageDraw.Draw(image).rectangle((6,6,30,20), fill=(210,235,250))
            image.save(file)
        hashes = {key:hashlib.sha256(value.read_bytes()).hexdigest() for key,value in files.items()}
        missing_path = downloads/"owned-missing.png"
        assert not missing_path.exists()

        def settle(seconds=.08):
            end = time.monotonic()+seconds
            while time.monotonic()<end:
                app.update()
                time.sleep(.008)

        def wait(pred, timeout=6):
            end=time.monotonic()+timeout
            while time.monotonic()<end:
                settle(.025)
                if pred():
                    return
            raise AssertionError("expected actual UI state not reached")

        def reveal(w):
            p=w.master
            while p is not None and p is not w.winfo_toplevel():
                if isinstance(p, tk.Canvas):
                    region=p.bbox("all")
                    if region and region[3]>region[1]:
                        top=p.canvasy(w.winfo_rooty()-p.winfo_rooty())
                        p.yview_moveto((top-region[1]-(p.winfo_height()-w.winfo_height())/2)/(region[3]-region[1]))
                        settle(.06)
                p=p.master

        def click(w):
            reveal(w)
            assert fully_visible(w,w.winfo_toplevel()),(str(w),bounds(w))
            w.focus_force()
            settle(.045)
            pointer.click(w)
            settle(.10)

        def point_click(widget,x,y,double=False):
            gx=widget.winfo_rootx()+x;gy=widget.winfo_rooty()+y
            assert app.winfo_containing(gx,gy) is widget,(str(widget),gx,gy)
            pointer.xtst.XTestFakeMotionEvent(pointer.d,-1,gx,gy,0)
            for _ in range(2 if double else 1):
                pointer.xtst.XTestFakeButtonEvent(pointer.d,1,1,0)
                pointer.xtst.XTestFakeButtonEvent(pointer.d,1,0,0)
                pointer.x11.XSync(pointer.d,0)
                settle(.05)
            settle(.13)

        def shot(name,target=None):
            settle(.08)
            w=target or dialog
            p=out/(name+".png")
            ImageGrab.grab(xdisplay=os.environ["DISPLAY"],bbox=bounds(w)).save(p)
            screens.append(p.name)

        def button(label,parent=None):
            parent=parent or dialog
            return next((w for w in descendants(parent) if isinstance(w,tk.Button) and w.cget("text")==label),None)

        def open_library():
            toggle=getattr(app,"_compact_workbench_switch",None)
            if toggle is not None and toggle.winfo_viewable() and not app._compact_workbench_queue.winfo_viewable():
                click(toggle)
            click(app._media_library_button)
            d=app._media_library_window
            assert d.winfo_viewable()
            d.geometry(args.geometry+"+20+20")
            settle(.19)
            return d

        def row(title):
            return next((i for i in tree.get_children() if tree.item(i,"values")[-1]==title),None)

        def row_point(iid):
            tree.see(iid)
            tree.xview_moveto(0)
            settle(.08)
            x,y,width,height=tree.bbox(iid,"#1")
            px=x+min(max(width//2,5),tree.winfo_width()-x-5)
            py=y+height//2
            assert tree.identify_row(py)==iid and tree.identify_region(px,py)=="cell", (iid,px,py)
            return px,py

        def select(title):
            iid=row(title)
            assert iid is not None,title
            # An intentional single row pick must not be interpreted as the
            # third click of the immediately preceding double-click sequence.
            settle(.55)
            point_click(tree,*row_point(iid))
            assert tree.selection()==(iid,),tree.selection()
            return iid

        def entry_text(value):
            search.focus_force()
            settle(.03)
            search.delete(0,"end")
            search.insert(0,value)
            settle(.10)

        def count(n):
            assert len(tree.get_children())==n
            assert any(isinstance(w,tk.Label) and w.winfo_viewable() and w.cget("text")==f"{n} 项" for w in descendants(dialog))

        def text_visible(fragment):
            return any(isinstance(w,tk.Label) and w.winfo_viewable() and fragment in str(w.cget("text")) for w in descendants(dialog))

        def first_screen(title):
            iid=select(title)
            xlimit=tree.winfo_width()
            result={}
            for key in ("title","state","type"):
                cell=tree.bbox(iid,key)
                result[key]={"width":int(tree.column(key,"width")), "bbox":list(cell),
                             "visiblePixels":max(0,min(xlimit,cell[0]+cell[2])-max(0,cell[0])) if cell else 0}
            style=ttk.Style(dialog)
            f=tkfont.Font(master=dialog,font=style.lookup(tree.cget("style"),"font"))
            result["titleMeasuredPixels"]=f.measure(title)
            result["titleChars"]=len(title)
            result["displayColumns"]=list(tree.cget("displaycolumns"))
            result["viewportWidth"]=xlimit
            return result

        def observe_open(path,select_file=False):
            assert Path(path).resolve().is_relative_to(downloads.resolve()),"unowned OS open attempt"
            opens.append({"file":Path(path).name,"selectFile":bool(select_file)})

        popup_title="完整标题 · Galaxy Local Engine"
        db_backup=None
        dialog=None
        try:
            with (patch.object(desktop.extras,"_open_path",side_effect=observe_open),
                  patch.object(desktop.messagebox,"showinfo",side_effect=lambda *a,**kw:notices.append(str(a[1]))),
                  patch.object(desktop.messagebox,"showwarning",side_effect=lambda *a,**kw:notices.append(str(a[1]))),
                  patch.object(desktop.messagebox,"showerror",side_effect=lambda *a,**kw:notices.append(str(a[1])))):
                # Genuine empty library before adding any fixture receipt.
                dialog=open_library()
                tree=next(w for w in descendants(dialog) if isinstance(w,ttk.Treeview))
                search,tags=[w for w in descendants(dialog) if isinstance(w,tk.Entry) and not isinstance(w,ttk.Combobox)]
                count(0)
                horizontal=next(w for w in descendants(dialog) if isinstance(w,ttk.Scrollbar) and str(w.cget("orient"))=="horizontal")
                checks["emptyLibraryDoesNotShowIdleHorizontalScrollbar"]=not horizontal.winfo_viewable()
                checks["emptyLibraryExplainsNextAction"]=text_visible("暂无媒体")
                checks["emptyFileActionsDisabled"]=all(str(button(label).cget("state"))=="disabled" for label in ("打开文件","定位文件","复制来源","保存标签"))
                shot("01-empty-library")
                records=[(alpha_title,files[alpha_title]),(beta_title,files[beta_title]),(missing_title,missing_path)]
                for i,(title,file) in enumerate(records):
                    assert append_history(engine,{"id":f"owned-library-intent-{i}","state":"completed","label":title,
                        "fileName":file.name,"filePath":str(file),"sourceUrl":f"https://127.0.0.1/owned-fixture-{i}",
                        "finishedAt":f"2026-12-26T00:0{i}:00Z"})
                assert append_history(engine,{"id":"owned-failed-intent","state":"failed","label":"Owned failed record"})
                click(button("重新同步"))
                count(3)
                checks["trueLocalIndexAndMissingRecord"]=media_library_summary(engine).total==3 and media_library_summary(engine).missing==1
                measured=first_screen(alpha_title)
                report["firstScreen"]=measured
                # Visual priority at the scroll origin: the real title starts
                # within the first viewport and state is fully visible.
                checks["titleAndFileStateFirstScreen"]=(
                    measured["title"]["visiblePixels"]>=max(220,measured["title"]["width"]-4)
                    and measured["state"]["visiblePixels"]>=measured["state"]["width"]-4
                    and measured["title"]["bbox"] and measured["title"]["bbox"][0]<10)
                shot("02-indexed-title-first-screen")
                if tree.xview()[1]<.999:
                    assert horizontal.winfo_viewable()
                    original_view=tree.xview()
                    # Drag the actual thumb, chosen from Tk's themed
                    # hit-test regions, all the way to the last field.
                    pybar=horizontal.winfo_height()//2
                    thumbs=[x for x in range(horizontal.winfo_width())
                            if str(horizontal.identify(x,pybar)) in {"thumb","slider"}]
                    assert thumbs, "horizontal scrollbar has no actual thumb"
                    px=thumbs[len(thumbs)//2]
                    gx=horizontal.winfo_rootx()+px
                    gy=horizontal.winfo_rooty()+pybar
                    assert app.winfo_containing(gx,gy) is horizontal
                    pointer.xtst.XTestFakeMotionEvent(pointer.d,-1,gx,gy,0)
                    pointer.xtst.XTestFakeButtonEvent(pointer.d,1,1,0)
                    pointer.x11.XSync(pointer.d,0);settle(.07)
                    pointer.xtst.XTestFakeMotionEvent(pointer.d,-1,horizontal.winfo_rootx()+horizontal.winfo_width()-2,gy,0)
                    pointer.x11.XSync(pointer.d,0);settle(.14)
                    pointer.xtst.XTestFakeButtonEvent(pointer.d,1,0,0)
                    pointer.x11.XSync(pointer.d,0);settle(.15)
                    report["horizontalBeforeAfter"]=[list(original_view),list(tree.xview())]
                    checks["secondaryMetadataActualHorizontalScroll"]=tree.xview()[0]>original_view[0] and tree.xview()[1]>=.999
                    shot("02b-secondary-metadata")
                    tree.xview_moveto(0);settle(.09)
                else:
                    checks["secondaryMetadataActualHorizontalScroll"]=True

                # Actual heading double-click while a valid prior row is selected.
                iid=row(alpha_title)
                px=min(40,tree.winfo_width()-4)
                heading_y=[y for y in range(tree.winfo_height()) if tree.identify_region(px,y)=="heading"]
                assert heading_y, "no physically visible heading"
                py=heading_y[len(heading_y)//2]
                assert tree.identify_region(px,py)=="heading"
                previous=len(opens)
                settle(.55)
                point_click(tree,px,py,double=True)
                checks["headerDoubleClickDoesNotOpenPreviousItem"]=len(opens)==previous
                shot("03-header-double-click")
                separator=next((sx for sx in range(max(4, measured["title"]["bbox"][0]+measured["title"]["width"]-5),
                    min(tree.winfo_width()-4,measured["title"]["bbox"][0]+measured["title"]["width"]+6))
                    if tree.identify_region(sx,py)=="separator"),None)
                assert separator is not None, "no physically accessible title separator"
                previous=len(opens);settle(.55);point_click(tree,separator,py,double=True)
                checks["columnSeparatorDoubleClickNeverOpensFile"]=len(opens)==previous

                # Search leaves one actual row, so can safely click the
                # physical blank space in the same Treeview.
                entry_text("Owned alpha")
                count(1)
                iid=select(alpha_title)
                cell=tree.bbox(iid,"#1")
                blank_y=cell[1]+cell[3]+6
                if blank_y<tree.winfo_height()-3 and tree.identify_row(blank_y)=="":
                    previous=len(opens)
                    settle(.55)
                    point_click(tree,min(30,tree.winfo_width()-4),blank_y,double=True)
                    checks["blankDoubleClickDoesNotOpenPreviousItem"]=len(opens)==previous
                    shot("04-blank-double-click")
                else:
                    report["blankNotExposedAtThisHeight"]=True
                    # Use an actual normal-height resize to expose a blank
                    # region rather than claiming a skipped case.
                    dialog.geometry("1120x690+20+20");settle(.16)
                    cell=tree.bbox(iid,"#1")
                    blank_y=cell[1]+cell[3]+6
                    assert blank_y<tree.winfo_height()-3 and tree.identify_row(blank_y)==""
                    previous=len(opens);settle(.55)
                    point_click(tree,min(30,tree.winfo_width()-4),blank_y,double=True)
                    checks["blankDoubleClickDoesNotOpenPreviousItem"]=len(opens)==previous
                    dialog.geometry(args.geometry+"+20+20");settle(.15)
                # Rebuild the filtered view and check focus identity, not
                # just selection. Enter belongs to the actual focused row.
                entry_text("")
                select(alpha_title)
                entry_text("Owned alpha")
                count(1)
                selected=tree.selection()
                checks["refreshSynchronizesFocusedRowAndSelection"]=bool(selected) and tree.focus()==selected[0]
                previous=len(opens)
                assert dialog.focus_get() is search
                pointer.key("Return");settle(.10)
                checks["searchEnterNeverOpensUnfocusedTreeRow"]=len(opens)==previous
                tree.focus_force();settle(.05)
                previous=len(opens)
                pointer.key("Return");settle(.12)
                checks["keyboardEnterOpensOnlyFocusedActualRow"]=len(opens)==previous+1 and opens[-1]["file"]==files[alpha_title].name

                entry_text("")
                select(alpha_title)
                target=row(beta_title)
                previous=len(opens)
                settle(.55)
                point_click(tree,*row_point(target),double=True)
                checks["doubleClickUsesActuallyClickedRowNotOldSelection"]=len(opens)==previous+1 and opens[-1]["file"]==files[beta_title].name
                missing_iid=select(missing_title)
                previous=len(opens);message_count=len(notices)
                settle(.55)
                point_click(tree,*row_point(missing_iid),double=True)
                checks["missingDoubleClickNeverLaunchesFile"]=len(opens)==previous and len(notices)>message_count
                checks["missingFileActionsStayDisabled"]=all(str(button(label).cget("state"))=="disabled" for label in ("打开文件","定位文件"))
                shot("05-missing-row")

                select(alpha_title)
                detail=button("标题详情")
                if detail is None:
                    checks["fullTitleExplicitReadableAndCopyable"]=False
                else:
                    assert str(detail.cget("state"))!="disabled" and detail.winfo_height()>=44
                    click(detail)
                    pop=next(w for w in dialog.winfo_children() if isinstance(w,tk.Toplevel) and w.title()==popup_title)
                    detail_view=next(w for w in descendants(pop) if isinstance(w,tk.Text))
                    raw=detail_view.get("1.0","end-1c")
                    copy=button("复制标题",pop)
                    checks["fullTitleExplicitReadableAndCopyable"]=(
                        alpha_title in raw and files[alpha_title].name in raw and fully_visible(copy,pop) and copy.winfo_height()>=44)
                    click(copy)
                    checks["fullTitleClipboardExact"]=app.clipboard_get()==alpha_title
                    shot("06-full-title",pop)
                    # Actual native keyboard or scrollbar input can expose
                    # the last line (not just the full raw clipboard value).
                    detail_view.focus_force();settle(.05)
                    pointer.key("Next");settle(.08)
                    bar=next(w for w in descendants(pop) if isinstance(w,ttk.Scrollbar))
                    for _ in range(18):
                        if detail_view.yview()[1]>=.999:
                            break
                        point_click(bar,bar.winfo_width()//2,bar.winfo_height()-5)
                    checks["fullTitleAndFileStateActuallyScrollableToEnd"]=(detail_view.yview()[1]>=.999 and detail_view.bbox("end-1c") is not None)
                    shot("06b-full-title-bottom",pop)
                    detail_view.focus_force();settle(.05);pointer.key("Escape");settle(.15)
                    checks["fullTitleEscapeRestoresLibrary"]=bool(not pop.winfo_exists() and dialog.winfo_viewable() and dialog.focus_get() is detail)
                entry_text("no-matching-owned-record")
                count(0)
                checks["emptyFilterExplainsNoMatches"]=text_visible("没有符合")
                checks["emptyFilterDisablesFileAndTagActions"]=all(str(button(label).cget("state"))=="disabled" for label in ("打开文件","定位文件","保存标签","复制来源"))
                shot("07-empty-filter")
                entry_text("")
                count(3)

                # Real temporary SQLite failure by replacing only the
                # isolated fixture DB path with a directory; restore it.
                database=media_library_path(engine)
                assert database.is_file() and database.resolve().is_relative_to(runtime.resolve())
                db_backup=database.with_name(database.name+".owned-backup")
                database.rename(db_backup)
                database.mkdir()
                try:
                    click(button("重新同步"))
                    count(0)
                    summary=next(w for w in descendants(dialog) if isinstance(w,tk.Text))
                    checks["realDatabaseErrorNotClaimedAsEmptySuccess"]="媒体库不可用" in summary.get("1.0","end-1c") and text_visible("媒体库暂时不可用")
                    checks["databaseFailureDisablesOpenAndTagActions"]=all(str(button(label).cget("state"))=="disabled" for label in ("打开文件","定位文件","保存标签"))
                    shot("08-real-database-failure")
                finally:
                    database.rmdir()
                    db_backup.rename(database)
                    db_backup=None
                click(button("重新同步"))
                count(3)
                checks["realDatabaseRecoveryRetainsLibraryExactly"]=set(i["title"] for i in list_media_items(engine))==set(k for k,_ in records)
                checks["allOwnedSourceBytesAndHistoryUntouched"]=all(hashlib.sha256(path.read_bytes()).hexdigest()==hashes[title] for title,path in files.items()) and len(load_history(engine))==4 and not missing_path.exists()
                shot("09-recovered-library")
        except BaseException as exc:
            import traceback
            report["failure"]=repr(exc)
            report["traceback"]=traceback.format_exc()
            if dialog is not None:
                try:shot("failure")
                except Exception:pass
        finally:
            pointer.close()
            app.destroy()
        report["result"]="PASS" if checks and all(checks.values()) and not errors and not report.get("failure") else "FAIL"
        (out/"report.json").write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf8")
        print(json.dumps(checks,ensure_ascii=False),flush=True)
        assert report["result"]=="PASS",(checks,errors,report.get("failure"))


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--screens",type=Path,required=True)
    p.add_argument("--geometry",default="880x520")
    p.add_argument("--tk-scale",type=float,required=True)
    p.add_argument("--theme",choices=("light","dark"),required=True)
    run(p.parse_args())
