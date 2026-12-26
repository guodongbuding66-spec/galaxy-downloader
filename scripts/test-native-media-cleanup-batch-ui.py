"""Real Tk/X11 batch-parameter UI from actual buttons to actual local FFmpeg.

Only file selection, error message observation and explorer handoff are
controlled adapters. All widgets, clicks, validation, queue and processing are
product code; loopback-free self-authored PNGs, no external media.
"""
from __future__ import annotations
import argparse
import ctypes
from ctypes.util import find_library
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
import tkinter as tk
from tkinter import ttk
from types import SimpleNamespace
from unittest.mock import patch
import traceback
from PIL import Image, ImageDraw, ImageGrab

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "local-engine"))
import desktop_hooks
import media_cleanup_batch_ui as batch_ui
from media_cleanup_batch import SUCCEEDED

def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def settle(root, seconds=.12):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        root.update()
        time.sleep(.01)

def descendants(widget):
    for child in widget.winfo_children():
        yield child
        yield from descendants(child)

def button(widget, text):
    return next(w for w in descendants(widget) if isinstance(w, tk.Button) and w.cget("text") == text)

def bounds(widget):
    x, y = widget.winfo_rootx(), widget.winfo_rooty()
    return x,y,x+widget.winfo_width(),y+widget.winfo_height()

def fully_visible(widget, top):
    box = bounds(widget)
    if not widget.winfo_ismapped() or box[2] <= box[0]+1 or box[3] <= box[1]+1:
        return False
    parent = widget.master
    while parent is not None:
        outer = bounds(parent)
        if not (outer[0] <= box[0] and outer[1] <= box[1] and outer[2] >= box[2] and outer[3] >= box[3]):
            return False
        if parent == top:
            break
        parent = parent.master
    x, y = (box[0]+box[2])//2, (box[1]+box[3])//2
    return widget.winfo_containing(x,y) == widget

class Pointer:
    def __init__(self):
        self.x11 = ctypes.CDLL(find_library("X11") or "libX11.so.6")
        self.xtst = ctypes.CDLL(find_library("Xtst") or "libXtst.so.6")
        self.x11.XOpenDisplay.argtypes=[ctypes.c_char_p]
        self.x11.XOpenDisplay.restype=ctypes.c_void_p
        self.x11.XSync.argtypes=[ctypes.c_void_p,ctypes.c_int]
        self.x11.XStringToKeysym.argtypes=[ctypes.c_char_p]
        self.x11.XStringToKeysym.restype=ctypes.c_ulong
        self.x11.XKeysymToKeycode.argtypes=[ctypes.c_void_p,ctypes.c_ulong]
        self.x11.XKeysymToKeycode.restype=ctypes.c_uint
        self.x11.XCloseDisplay.argtypes=[ctypes.c_void_p]
        self.xtst.XTestFakeMotionEvent.argtypes=[ctypes.c_void_p,ctypes.c_int,ctypes.c_int,ctypes.c_int,ctypes.c_ulong]
        self.xtst.XTestFakeButtonEvent.argtypes=[ctypes.c_void_p,ctypes.c_uint,ctypes.c_int,ctypes.c_ulong]
        self.xtst.XTestFakeKeyEvent.argtypes=[ctypes.c_void_p,ctypes.c_uint,ctypes.c_int,ctypes.c_ulong]
        self.d=self.x11.XOpenDisplay(None)
        assert self.d
    def click(self, widget):
        assert fully_visible(widget,widget.winfo_toplevel()), ("not physically hit-testable",str(widget),bounds(widget))
        x0,y0,x1,y1=bounds(widget)
        assert self.xtst.XTestFakeMotionEvent(self.d,-1,(x0+x1)//2,(y0+y1)//2,0)
        assert self.xtst.XTestFakeButtonEvent(self.d,1,1,0)
        assert self.xtst.XTestFakeButtonEvent(self.d,1,0,0)
        self.x11.XSync(self.d,0)
    def key(self, name):
        code=self.x11.XKeysymToKeycode(self.d,self.x11.XStringToKeysym(name.encode("ascii")))
        assert code
        assert self.xtst.XTestFakeKeyEvent(self.d,code,1,0)
        assert self.xtst.XTestFakeKeyEvent(self.d,code,0,0)
        self.x11.XSync(self.d,0)
    def close(self):
        self.x11.XCloseDisplay(self.d)

def make_picture(path, tone):
    image=Image.new("RGB",(320,240),(tone,110,160))
    draw=ImageDraw.Draw(image)
    for y in range(240):
        draw.line((0,y,319,y),fill=(tone,min(255,80+y//3),160))
    draw.rectangle((40,40,79,69),fill=(245,20,32))
    image.save(path)

def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--screens",type=Path,required=True)
    ap.add_argument("--tk-scale",type=float,default=1.333)
    ap.add_argument("--ffmpeg-dir",type=Path,default=None)
    ap.add_argument("--compact-form",action="store_true",help="resize parameter modal to a constrained 360px height")
    options=ap.parse_args()
    out=options.screens.resolve(); out.mkdir(parents=True,exist_ok=True)
    fixture=out/"owned-inputs"; fixture.mkdir(exist_ok=False)  # refuse old/unknown files
    sources=[fixture/"self-authored-a.png",fixture/"self-authored-b.png"]
    for path,tone in zip(sources,(40,76)):
        make_picture(path,tone)
    original=[digest(p) for p in sources]
    ffmpeg_path=shutil.which("ffmpeg")
    assert options.ffmpeg_dir is not None or ffmpeg_path, "actual FFmpeg required"
    ffmpeg=options.ffmpeg_dir or Path(ffmpeg_path).parent
    assert (ffmpeg/"ffprobe").is_file() or (ffmpeg/"ffprobe.exe").is_file()
    root=tk.Tk()
    root.tk.call("tk","scaling",options.tk_scale)
    root.geometry("410x160+10+10")
    tk.Label(root,text="Galaxy Native · batch parameters QA").pack()
    errors=[]
    root.report_callback_exception=lambda *args:errors.append("".join(traceback.format_exception(*args)))
    root.tk.createcommand("bgerror",lambda msg:errors.append(str(msg)))
    desktop_hooks.run_after_build_ui_hooks(root)
    pointer=Pointer()
    report={"commit":subprocess.check_output(["git","rev-parse","HEAD"],cwd=ROOT,text=True).strip(),
            "tree":subprocess.check_output(["git","rev-parse","HEAD^{tree}"],cwd=ROOT,text=True).strip(),
            "tkScaling":float(root.tk.call("tk","scaling")),"compactForm":options.compact_form,"checks":[],"errors":errors,
            "sourceSha256":original,"outputFiles":[]}
    def shot(name):
        ImageGrab.grab(xdisplay=os.environ["DISPLAY"]).save(out/(name+".png"))
    def click(widget):
        pointer.click(widget);settle(root)
    def check(name, condition, detail=None):
        assert condition, (name,detail)
        report["checks"].append(name)

    try:
        batch_ui._show_batch_center(root,SimpleNamespace(APP_NAME="Galaxy",ffmpeg_dir=lambda:ffmpeg))
        center=root._galaxy_media_cleanup_batch_center
        dialog=root._media_cleanup_batch_window
        dialog.geometry("1040x700+20+20")
        settle(root)
        dialog.focus_force();settle(root)
        shot("01-batch-center")
        add=button(dialog,"添加批处理")
        with patch.object(batch_ui.filedialog,"askopenfilenames",return_value=()):
            click(add)
        check("cancel file chooser creates no modal",not any(isinstance(w,tk.Toplevel) for w in dialog.winfo_children()))
        opened_forms=0
        def open_form():
            nonlocal opened_forms
            opened_forms+=1
            with patch.object(batch_ui.filedialog,"askopenfilenames",return_value=tuple(map(str,sources))):
                click(add)
            forms=[w for w in dialog.winfo_children() if isinstance(w,tk.Toplevel)]
            assert len(forms)==1, forms
            form=forms[0]
            # Position only: preserve actual product requested size.
            form.geometry(f"+{max(0,(root.winfo_screenwidth()-form.winfo_width())//2)}+{max(0,(root.winfo_screenheight()-form.winfo_height())//2)}")
            settle(root)
            shot(f"02-parameters-{opened_forms}")
            check("add button constructed parameter form without Tcl error",not errors,errors)
            check("form owns modal grab",root.grab_current()==form)
            combos=[w for w in descendants(form) if isinstance(w,ttk.Combobox)]
            entries=[w for w in descendants(form) if isinstance(w,tk.Entry) and not isinstance(w,ttk.Combobox)]
            check("one mode, five numeric fields",len(combos)==1 and len(entries)==5,(len(combos),len(entries)))
            actions=[button(form,"取消"),button(form,"加入队列")]
            if options.compact_form:
                form.geometry(f"{form.winfo_width()}x360")
                settle(root)
                check("sticky footer stays visible in compact form",all(fully_visible(w,form) for w in actions))
                check("compact viewport really requires scrolling",not all(fully_visible(w,form) for w in (*combos,*entries)))
                shot(f"02-compact-viewport-{opened_forms}")
            controls=set((*combos,*entries,*actions))
            combos[0].focus_force();settle(root)
            seen=set()
            for _ in range(25):
                current=root.focus_get()
                if current in controls:
                    check("keyboard reached visible target "+str(current),fully_visible(current,form),bounds(current))
                    seen.add(current)
                if seen==controls:
                    break
                pointer.key("Tab");settle(root)
            check("actual XTest Tab reaches all eight form targets",seen==controls,[str(w) for w in controls-seen])
            if not options.compact_form:
                for widget in controls:
                    check("visible hit target "+str(widget),fully_visible(widget,form),bounds(widget))
            else:
                shot(f"02-compact-after-keyboard-scroll-{opened_forms}")
            check("form contained in display",0<=bounds(form)[0] and 0<=bounds(form)[1] and bounds(form)[2]<=root.winfo_screenwidth() and bounds(form)[3]<=root.winfo_screenheight(),bounds(form))
            return form,combos[0],entries,actions
        form,combo,entries,actions=open_form()
        click(actions[0])
        check("cancel releases grab without submitting",not form.winfo_exists() and root.grab_current() is None and center.waiting_count==0 and center.active_count==0)
        form,combo,entries,actions=open_form()
        messages=[]
        entries[0].delete(0,"end");entries[0].insert(0,"invalid")
        with patch.object(batch_ui.messagebox,"showerror",side_effect=lambda title,msg,**kwargs:messages.append(str(msg))):
            click(actions[1])
        check("invalid X rejected, modal retained and zero tasks",form.winfo_exists() and len(messages)==1 and "X" in messages[0] and center.waiting_count==0 and center.active_count==0,messages)
        shot("03-invalid-input-retained")
        combo.focus_force();settle(root)
        pointer.key("Down");settle(root)
        pointer.key("Home");settle(root)
        pointer.key("Down");settle(root)
        pointer.key("Return");settle(root)
        check("actual native dropdown selected fixed region mode",combo.get()=="固定区域",combo.get())
        for widget,value in zip(entries,("38","38","44","34","0")):
            widget.delete(0,"end");widget.insert(0,value)
        shot("04-valid-two-owned-images")
        click(actions[1])
        check("valid submit closes modal and releases grab",not form.winfo_exists() and root.grab_current() is None)
        deadline=time.monotonic()+25
        while time.monotonic()<deadline:
            settle(root,.2)
            snapshot=center.snapshot()
            if len(snapshot["completed"])==2:
                break
        check("two actual tasks completed",len(snapshot["completed"])==2,snapshot)
        check("two actual FFmpeg successes",all(row["state"]==SUCCEEDED for row in snapshot["completed"]),snapshot)
        for row in snapshot["completed"]:
            result=center.result_path(row["id"])
            source=sources[[p.name for p in sources].index(row["inputName"])]
            check("original unchanged",digest(source)==original[sources.index(source)])
            with Image.open(result) as generated,Image.open(source) as orig:
                generated.load(); orig.load()
                check("output decoded 320x240 and overlay changed",generated.size==orig.size==(320,240) and generated.convert("RGB").getpixel((55,55))!=orig.convert("RGB").getpixel((55,55)))
            report["outputFiles"].append({"input":source.name,"output":result.name,"bytes":result.stat().st_size,"sha256":digest(result)})
        settle(root,.6)
        tree=next(w for w in descendants(dialog) if isinstance(w,ttk.Treeview))
        items=tree.get_children()
        check("visible task rows match completed files",len(items)==2 and all(tree.item(i,"values")[0]=="完成" and tree.item(i,"values")[4]=="100%" for i in items))
        tree.selection_set(items[0])
        opened=[]
        with patch.object(batch_ui.extras,"_open_path",side_effect=lambda path,**kw:opened.append((path,kw))):
            click(button(dialog,"打开结果"))
        check("open result selects actual completed output",len(opened)==1 and opened[0][0].is_file() and opened[0][1].get("select_file") is True,opened)
        shot("05-two-real-completed")
        click(button(dialog,"清空等待"))
        check("clear waiting preserves completed results",len(center.snapshot()["completed"])==2)
        check("no Python or Tcl callback error",not errors,errors)
        report["status"]="PASS"
    except Exception as exc:
        shot("FAIL")
        report["status"]="FAIL";report["error"]=str(exc);report["traceback"]=traceback.format_exc()
    finally:
        # Run the actual shutdown hook; close the dialog via its cleanup path
        # before destroying the main root (no pending poll callback).
        try:
            if getattr(root,"_media_cleanup_batch_window",None):
                current=root._media_cleanup_batch_window
                current.tk.eval(current.protocol("WM_DELETE_WINDOW"))
            desktop_hooks.run_before_close_hooks(root)
            root.destroy()
        except Exception as exc:
            errors.append(str(exc))
        pointer.close()
        if errors:
            report["status"]="FAIL"
        (out/"report.json").write_text(json.dumps(report,ensure_ascii=False,indent=2))
        print(json.dumps(report,ensure_ascii=False),flush=True)
    if report.get("status")!="PASS" or errors:
        raise SystemExit(1)
if __name__=="__main__":
    main()
