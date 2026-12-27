"""Real native media library layout, indexing, filters, tags and safe open routing.

All input files are self-authored local fixtures. Use the real history storage,
library SQLite sync, filters, tags, resolution and Tk/X11 actions. Only the OS
opener/message-box presentation is adapted (no launching or changing user files).
History records are fixture receipts, not claims of third-party downloads.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import tempfile
import time
import traceback
import tkinter as tk
import tkinter.font as tkfont
from tkinter import ttk
import wave

from PIL import Image, ImageDraw, ImageGrab
from native_test_runtime import isolated_runtime

SOURCE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SOURCE / "local-engine"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--screens", type=Path, required=True)
    parser.add_argument("--geometry", default="1120x690")
    parser.add_argument("--tk-scale", type=float, default=1.333)
    parser.add_argument("--appearance", choices=("light", "dark"), default="light")
    args = parser.parse_args()
    output = args.screens.resolve()
    output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="galaxy-media-library-qa-") as tmp:
        root = Path(tmp)
        os.environ.update(isolated_runtime(root / "runtime"))
        from desktop_appearance import save_mode
        save_mode(args.appearance)
        old_init = tk.Tk.__init__
        def scaled(widget, *a, **k):
            old_init(widget, *a, **k)
            widget.tk.call("tk", "scaling", args.tk_scale)
        tk.Tk.__init__ = scaled
        import entrypoint
        import desktop_library as desktop
        from desktop_design_tokens import THEME_MODE
        from job_history import append_history, load_history
        from media_library import list_media_items, media_library_summary, resolve_media_item_path
        assert THEME_MODE == args.appearance
        pointer_cls = runpy.run_path(str(SOURCE / "scripts/test-native-media-cleanup-batch-ui.py"))["Pointer"]
        app = entrypoint.engine.EngineWindow(None)
        app.geometry(("1366x900" if args.tk_scale < 2 else "1020x720") + "+10+10")
        errors, checks, open_calls, notices = [], [], [], []
        app.report_callback_exception = lambda *exc: errors.append("".join(traceback.format_exception(*exc)))
        app.tk.createcommand("bgerror", lambda message: errors.append(str(message)))
        app.update()
        pointer = pointer_cls()

        def settle(seconds=.08):
            end = time.monotonic() + seconds
            while time.monotonic() < end:
                app.update()
                time.sleep(.008)
        def descendants(widget):
            for child in widget.winfo_children():
                if isinstance(child, tk.Toplevel):continue
                yield child
                yield from descendants(child)
        def bounds(widget):
            x,y=widget.winfo_rootx(),widget.winfo_rooty()
            return x,y,x+widget.winfo_width(),y+widget.winfo_height()
        def reveal(widget):
            parent=widget.master
            while parent is not None and parent is not widget.winfo_toplevel():
                if isinstance(parent,tk.Canvas):
                    region=parent.bbox("all")
                    if region and region[3]>region[1]:
                        top=parent.canvasy(widget.winfo_rooty()-parent.winfo_rooty())
                        parent.yview_moveto((top-region[1]-(parent.winfo_height()-widget.winfo_height())/2)/(region[3]-region[1]))
                        settle(.05)
                parent=parent.master
        def click_widget(widget):
            assert str(widget.cget("state"))!="disabled",(str(widget),"disabled")
            reveal(widget)
            widget.focus_force()
            settle()
            pointer.click(widget)
            settle(.12)
            assert not errors,errors
        def open_workspace():
            toggle=getattr(app,"_compact_workbench_switch",None)
            if toggle is not None and toggle.winfo_viewable() and not app._compact_workbench_queue.winfo_viewable():
                click_widget(toggle)
            click_widget(app._media_library_button)
            dialog=app._media_library_window
            assert dialog.winfo_exists() and dialog.winfo_ismapped()
            dialog.geometry(args.geometry+"+10+10")
            settle(.2)
            return dialog
        def buttons():
            return {str(w.cget("text")):w for w in descendants(dialog) if isinstance(w,tk.Button)}
        def click(label):
            click_widget(buttons()[label])
            checks.append(label)
        def shot(name):
            settle()
            ImageGrab.grab(xdisplay=os.environ["DISPLAY"],bbox=bounds(dialog)).save(output/(name+".png"))
        def count(expected):
            assert any(isinstance(w,tk.Label) and w.winfo_ismapped() and w.cget("text")==f"{expected} 项" for w in descendants(dialog)),expected
        def audit():
            result=[]
            assert len(buttons())==6,buttons()
            compact=dialog.winfo_height()<620 and float(dialog.tk.call("tk","scaling"))>1.8
            populated=bool(tree.get_children())
            for label,w in buttons().items():
                if compact and not populated and label!="重新同步":
                    assert not w.winfo_ismapped() and str(w.cget("state"))=="disabled",(label,"compact empty action")
                    continue
                x,y,r,b=bounds(w)
                assert w.winfo_ismapped() and w.winfo_height()>=44 and w.winfo_width()>=w.winfo_reqwidth(),(label,bounds(w))
                parent=w.master
                while parent is not None:
                    a,c,d,e=bounds(parent)
                    assert a<=x and c<=y and d>=r and e>=b,(label,"clipped",parent)
                    if parent is dialog:break
                    parent=parent.master
                assert all(app.winfo_containing(px,(y+b)//2) is w for px in (x+4,(x+r)//2,r-5)),(label,"hit")
                result.append({"label":label,"state":str(w.cget("state")),"bounds":bounds(w),"requiredWidth":w.winfo_reqwidth()})
            for i, first in enumerate(result):
                a=first["bounds"]
                for second in result[i+1:]:
                    b=second["bounds"]
                    assert max(a[0],b[0])>=min(a[2],b[2]) or max(a[1],b[1])>=min(a[3],b[3]),("overlap",first,second)
            for label in (w for w in descendants(dialog) if isinstance(w,tk.Label) and str(w.cget("text") or "").strip()):
                text=str(label.cget("text"))
                hidden=compact and ((populated and text.startswith("仅索引本机下载目录")) or
                                    (not populated and (text=="标签" or text.startswith("逗号分隔"))))
                if hidden:
                    assert not label.winfo_ismapped(),("compact hidden guidance",text)
                    continue
                assert label.winfo_ismapped() and label.winfo_width()>=label.winfo_reqwidth() and label.winfo_height()>=label.winfo_reqheight(),("label clipped",text)
            # Both filters and the tag editor are physical, not just variables.
            for w in (search,type_combo,availability_combo,tags_entry):
                if compact and not populated and w is tags_entry:
                    assert not w.winfo_ismapped() and str(w.cget("state"))=="disabled",("compact empty tag editor",str(w))
                    continue
                x,y,r,b=bounds(w)
                assert w.winfo_ismapped() and w.winfo_width()>=w.winfo_reqwidth() and app.winfo_containing((x+r)//2,(y+b)//2) is w,(str(w),bounds(w))
            return result
        def select(title):
            iid=next(i for i in tree.get_children() if tree.item(i,"values")[-1]==title)
            tree.see(iid)
            tree.xview_moveto(0)
            settle()
            x,y,width,height=tree.bbox(iid,"#1")
            assert y>=0 and y+height<=tree.winfo_height(),(title,tree.bbox(iid),tree.winfo_height())
            px=tree.winfo_rootx()+x+width//2;py=tree.winfo_rooty()+y+height//2
            assert tree.identify_row(y+height//2)==iid and app.winfo_containing(px,py) is tree
            pointer.xtst.XTestFakeMotionEvent(pointer.d,-1,px,py,0)
            pointer.xtst.XTestFakeButtonEvent(pointer.d,1,1,0)
            pointer.xtst.XTestFakeButtonEvent(pointer.d,1,0,0)
            pointer.x11.XSync(pointer.d,0)
            settle()
            assert tree.selection()==(iid,)
            return iid
        def set_entry(entry,text):
            assert str(entry.cget("state"))!="disabled"
            entry.focus_force()
            settle(.04)
            entry.delete(0,"end")
            entry.insert(0,text)
            settle(.06)
        def choose(combo,value):
            # A physical selection is made through the native combobox popup
            # and keyboard, not setting the backing filter variable.
            click_widget(combo)
            values=tuple(combo.cget("values"))
            index=values.index(value)
            # Native ttk owns its dropdown in Tcl. Locate the physical option
            # row by its actual Listbox geometry rather than assuming where
            # Home/Down starts when a previous value is selected.
            popup=str(combo.tk.call("ttk::combobox::PopdownWindow",str(combo)))
            def tcl_children(path):
                for child in combo.tk.splitlist(combo.tk.call("winfo","children",path)):
                    yield str(child)
                    yield from tcl_children(child)
            listbox=next(child for child in tcl_children(popup) if str(combo.tk.call("winfo","class",child))=="Listbox")
            assert int(combo.tk.call("winfo","ismapped",listbox))
            combo.tk.call(listbox,"see",index)
            settle(.05)
            x,y,width,height=map(int,combo.tk.splitlist(combo.tk.call(listbox,"bbox",index)))
            px=int(combo.tk.call("winfo","rootx",listbox))+x+max(2,width//2)
            py=int(combo.tk.call("winfo","rooty",listbox))+y+height//2
            assert str(combo.tk.call("winfo","containing",px,py))==listbox
            pointer.xtst.XTestFakeMotionEvent(pointer.d,-1,px,py,0)
            pointer.xtst.XTestFakeButtonEvent(pointer.d,1,1,0)
            pointer.xtst.XTestFakeButtonEvent(pointer.d,1,0,0)
            pointer.x11.XSync(pointer.d,0)
            settle(.12)
            assert combo.get()==value,(combo.get(),value)
        def traverse(reverse=False):
            search.focus_force()
            settle(.04)
            expected={w for w in buttons().values() if str(w.cget("state"))!="disabled"}
            visited=set()
            shift=pointer.x11.XKeysymToKeycode(pointer.d,pointer.x11.XStringToKeysym(b"Shift_L"))
            tab=pointer.x11.XKeysymToKeycode(pointer.d,pointer.x11.XStringToKeysym(b"Tab"))
            for _ in range(50):
                if reverse:pointer.xtst.XTestFakeKeyEvent(pointer.d,shift,1,0)
                pointer.xtst.XTestFakeKeyEvent(pointer.d,tab,1,0)
                pointer.xtst.XTestFakeKeyEvent(pointer.d,tab,0,0)
                if reverse:pointer.xtst.XTestFakeKeyEvent(pointer.d,shift,0,0)
                pointer.x11.XSync(pointer.d,0)
                settle(.035)
                focused=dialog.focus_get()
                if focused is search:break
                assert focused is not None and focused.winfo_toplevel() is dialog and focused not in visited,("focus",focused)
                visited.add(focused)
                if focused in expected:
                    x,y,r,b=bounds(focused)
                    assert app.winfo_containing((x+r)//2,(y+b)//2) is focused
            else:raise AssertionError("Tab did not cycle")
            assert expected.issubset(visited),[w.cget("text") for w in expected-visited]
            return {"focusStops":len(visited),"enabledActions":len(expected)}
        def item_for(title):
            return next(item for item in list_media_items(entrypoint.engine) if item["title"]==title)

        # At the OS boundary, record the actual path already checked by the
        # product. The existing missing-file dialog is also observed.
        desktop.extras._open_path=lambda path,select_file=False:open_calls.append([str(path),bool(select_file)])
        desktop.messagebox.showinfo=lambda *a,**k:notices.append(str(a[1]))
        desktop.messagebox.showwarning=lambda *a,**k:notices.append(str(a[1]))
        desktop.messagebox.showerror=lambda *a,**k:notices.append(str(a[1]))
        report={"geometry":args.geometry,"scale":args.tk_scale,"appearance":args.appearance,"checks":checks,
                "errors":errors,"osOpenCalls":open_calls,"messages":notices}
        try:
            dialog=open_workspace()
            shot("empty")
            initial=buttons()
            report["firstUse"]={label:{"mapped":bool(w.winfo_ismapped()),"bounds":bounds(w),"reqWidth":w.winfo_reqwidth()} for label,w in initial.items()}
            compact_empty=dialog.winfo_height()<620 and float(dialog.tk.call("tk","scaling"))>1.8
            assert len(initial)==6
            for label,w in initial.items():
                if compact_empty and label!="重新同步":
                    assert not w.winfo_ismapped() and str(w.cget("state"))=="disabled",("compact empty action",label)
                else:
                    assert w.winfo_ismapped() and w.winfo_height()>=44 and w.winfo_width()>=w.winfo_reqwidth(),("empty library action unreachable",label,report["firstUse"])
            tree=next(w for w in descendants(dialog) if isinstance(w,ttk.Treeview))
            entries=[w for w in descendants(dialog) if isinstance(w,tk.Entry) and not isinstance(w,ttk.Combobox)]
            assert len(entries)==2
            search,tags_entry=entries
            type_combo,availability_combo=[w for w in descendants(dialog) if isinstance(w,ttk.Combobox)]
            count(0)
            audit()
            assert str(tags_entry.cget("state"))=="disabled"
            assert all(str(initial[label].cget("state"))=="disabled" for label in ("保存标签","标题详情","复制来源","定位文件","打开文件"))
            click("重新同步")
            assert media_library_summary(entrypoint.engine).total==0

            downloads=entrypoint.engine.default_download_dir()
            title_alpha="Owned alpha "+("long title "*16).strip()
            title_beta="Owned beta silent audio"
            title_gamma="Owned gamma original image"
            video=downloads/"owned-alpha.mp4"
            audio=downloads/"owned-beta.wav"
            image=downloads/"owned-gamma.png"
            ffmpeg=shutil.which("ffmpeg")
            assert ffmpeg,"real FFmpeg required for self-authored silent video"
            subprocess.run([ffmpeg,"-hide_banner","-loglevel","error","-f","lavfi","-i","color=c=blue:s=96x64:d=1","-an","-c:v","libx264","-pix_fmt","yuv420p",str(video)],check=True,timeout=20)
            with wave.open(str(audio),"wb") as wav:
                wav.setnchannels(1);wav.setsampwidth(2);wav.setframerate(8000);wav.writeframes(bytes(16000))
            canvas=Image.new("RGB",(96,64),(240,248,255))
            ImageDraw.Draw(canvas).rectangle((10,10,80,50),fill=(30,91,193))
            canvas.save(image)
            failed=downloads/"owned-failed.txt";failed.write_bytes(b"owned failed test fixture")
            outside=root/"owned-outside.txt";outside.write_bytes(b"owned outside download directory")
            files={title_alpha:video,title_beta:audio,title_gamma:image}
            hashes={title:hashlib.sha256(path.read_bytes()).hexdigest() for title,path in files.items()}
            records=[]
            for i,(title,path) in enumerate(files.items()):
                record={"id":f"owned-library-{i}","state":"completed","label":title,"fileName":path.name,"filePath":str(path),
                        "sourceUrl":f"https://127.0.0.1/owned-media-{i}","finishedAt":f"2026-12-26T00:0{i}:00Z",
                        "durationSeconds":1 if i<2 else 0,"videoQuality":"96p" if i==0 else "","collectionMode":"single"}
                assert append_history(entrypoint.engine,record)
                records.append(record)
            for record in (
                {"id":"owned-failed","state":"failed","filePath":str(failed),"label":"Outside failure"},
                {"id":"owned-outside","state":"completed","filePath":str(outside),"label":"Outside download root"},
            ):
                assert append_history(entrypoint.engine,record)
            click("重新同步")
            count(3)
            summary=media_library_summary(entrypoint.engine)
            assert (summary.total,summary.available,summary.video,summary.audio,summary.image)==(3,3,1,1,1)
            summary_view=next(w for w in descendants(dialog) if isinstance(w,tk.Text))
            assert summary_view.get("1.0","end-1c")=="共 3 · 可用 3 · 缺失 0 · 视频 1 · 音频 1"
            assert {item["title"] for item in list_media_items(entrypoint.engine)}==set(files)
            for title,path in files.items():
                assert resolve_media_item_path(entrypoint.engine,item_for(title)["id"])==path.resolve()
            report["populated"]=audit()
            heading_font=tkfont.Font(master=dialog,font=ttk.Style(dialog).lookup(tree.cget("style")+".Heading","font"))
            report["columns"]=[]
            for column in tree.cget("columns"):
                title=tree.heading(column,"text");actual=int(tree.column(column,"width"));required=heading_font.measure(title)+16
                assert actual>=required,(title,actual,required)
                report["columns"].append({"title":title,"width":actual,"required":required})
            # The title/state now lead the visual ordering. On compact DPI
            # secondary columns remain inspectable by the real scrollbar.
            assert tuple(tree.cget("displaycolumns"))[:3]==("title","state","type")
            first_iid=tree.get_children()[0]
            tree.see(first_iid);tree.xview_moveto(0);settle()
            for column in ("title","state"):
                x,y,width,height=tree.bbox(first_iid,column)
                assert 0<=x and x+width<=tree.winfo_width(),(column,x,width,tree.winfo_width())
            if tree.xview()[1]<1:
                bar=next(w for w in descendants(dialog) if isinstance(w,ttk.Scrollbar) and str(w.cget("orient"))=="horizontal")
                assert bar.winfo_viewable()
                tree.xview_moveto(1);settle();assert tree.xview()[1]==1
                shot("indexed-secondary-metadata")
                tree.xview_moveto(0);settle()
            shot("indexed")

            select(title_alpha)
            report["keyboard"]={"forward":traverse(),"reverse":traverse(True)}
            click("复制来源")
            assert app.clipboard_get()==item_for(title_alpha)["sourceUrl"]=="https://127.0.0.1/owned-media-0"
            set_entry(tags_entry,"alpha,qa,alpha，owned")
            click("保存标签")
            assert item_for(title_alpha)["tags"]==["alpha","qa","owned"]
            # Actual tags limit remains bounded.
            tags=[f"tag-{i:02}" for i in range(25)]
            set_entry(tags_entry,", ".join(tags))
            click("保存标签")
            assert item_for(title_alpha)["tags"]==tags[:20]
            set_entry(tags_entry,"alpha,qa,owned")
            click("保存标签")
            click("打开文件")
            assert open_calls[-1]==[str(video.resolve()),False]
            click("定位文件")
            assert open_calls[-1]==[str(video.resolve()),True]
            shot("available-selected")

            # Real search input/clear and native filter controls.
            search.focus_force();settle(.04)
            for key in "alpha":pointer.key(key)
            settle()
            count(1)
            assert tree.item(tree.get_children()[0],"values")[-1]==title_alpha
            set_entry(search,"qa")
            count(1)
            set_entry(search,"")
            count(3)
            choose(type_combo,"音频")
            count(1)
            assert tree.item(tree.get_children()[0],"values")[-1]==title_beta
            choose(type_combo,"图片")
            count(1)
            assert tree.item(tree.get_children()[0],"values")[-1]==title_gamma
            choose(type_combo,"视频")
            count(1)
            assert tree.item(tree.get_children()[0],"values")[-1]==title_alpha
            choose(type_combo,"全部")
            count(3)
            checks.append("实际搜索与类型筛选")

            # The physical source can be removed outside the app. Do this
            # only to an owned temporary fixture, then verify stale open
            # fails safely and a sync retains the missing media record.
            select(title_beta)
            previous_calls=len(open_calls)
            audio.unlink()
            click("打开文件")
            assert len(open_calls)==previous_calls and "不可用" in notices[-1]
            click("定位文件")
            assert len(open_calls)==previous_calls and "不可用" in notices[-1]
            click("重新同步")
            missing=media_library_summary(entrypoint.engine)
            assert (missing.total,missing.available,missing.missing)==(3,2,1)
            assert summary_view.get("1.0","end-1c")=="共 3 · 可用 2 · 缺失 1 · 视频 1 · 音频 1"
            select(title_beta)
            assert not item_for(title_beta)["available"]
            assert str(buttons()["打开文件"].cget("state"))=="disabled" and str(buttons()["定位文件"].cget("state"))=="disabled"
            assert all(str(buttons()[label].cget("state"))!="disabled" for label in ("保存标签","复制来源","标题详情"))
            set_entry(tags_entry,"missing-owned")
            click("保存标签")
            assert item_for(title_beta)["tags"]==["missing-owned"]
            click("复制来源")
            assert app.clipboard_get()=="https://127.0.0.1/owned-media-1"
            choose(availability_combo,"文件缺失")
            count(1)
            assert tree.item(tree.get_children()[0],"values")[-1]==title_beta
            shot("missing-filter")
            choose(availability_combo,"本地可用")
            count(2)
            choose(availability_combo,"全部文件")
            count(3)
            checks.append("实际可用/缺失筛选")

            # An explicitly widened column must expose a working horizontal
            # scrollbar; users can inspect full long titles without guessing.
            initial_width=tree.column("title","width")
            tree.column("title",width=max(1300,initial_width+500))
            settle()
            bar=next(w for w in descendants(dialog) if isinstance(w,ttk.Scrollbar) and str(w.cget("orient"))=="horizontal")
            assert bar.winfo_ismapped() and tree.xview()[1]<1
            tree.xview_moveto(1);settle()
            assert tree.xview()[1]==1
            shot("horizontal-end")
            tree.column("title",width=initial_width)
            tree.xview_moveto(0);settle()
            report["finalLayout"]=audit()

            # Actual close/reopen retains tags and missing records; no user
            # file, history row or outside/failed fixture is removed.
            before=load_history(entrypoint.engine)
            dialog.tk.call(dialog.protocol("WM_DELETE_WINDOW"));settle()
            assert not dialog.winfo_exists()
            dialog=open_workspace()
            tree=next(w for w in descendants(dialog) if isinstance(w,ttk.Treeview))
            entries=[w for w in descendants(dialog) if isinstance(w,tk.Entry) and not isinstance(w,ttk.Combobox)]
            search,tags_entry=entries
            type_combo,availability_combo=[w for w in descendants(dialog) if isinstance(w,ttk.Combobox)]
            count(3)
            assert item_for(title_alpha)["tags"]==["alpha","qa","owned"] and item_for(title_beta)["tags"]==["missing-owned"]
            assert not item_for(title_beta)["available"] and load_history(entrypoint.engine)==before
            assert hashlib.sha256(video.read_bytes()).hexdigest()==hashes[title_alpha] and hashlib.sha256(image.read_bytes()).hexdigest()==hashes[title_gamma]
            assert not audio.exists() and failed.read_bytes()==b"owned failed test fixture" and outside.read_bytes()==b"owned outside download directory"
            report["ownedSHA256"]=hashes
            report["outsideAndFailedUnchanged"]=True
            report["reopenPersisted"]=True
            shot("reopened")
            assert not errors,errors
        finally:
            # Keep evidence useful without exposing absolute runtime paths.
            report["osOpenCalls"]=[{"file":Path(path).name, "selectFile":select_file,
                                    "withinOwnedDownloads":Path(path).is_relative_to(root/"runtime"/"downloads")}
                                   for path,select_file in open_calls]
            (output/"report.json").write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf-8")
            pointer.close()
            app.destroy()


if __name__=="__main__":
    main()
