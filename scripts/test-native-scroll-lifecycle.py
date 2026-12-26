"""Actual native X11 scroll-surface focus and destruction regressions."""
from __future__ import annotations
import argparse
import ctypes
from ctypes.util import find_library
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import tkinter as tk
import traceback
from PIL import ImageGrab
SOURCE=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(SOURCE/"local-engine"))
from desktop_native_v17 import _scroll_surface

class Input:
    def __init__(self):
        self.x11=ctypes.CDLL(find_library("X11") or "libX11.so.6")
        self.xtst=ctypes.CDLL(find_library("Xtst") or "libXtst.so.6")
        self.x11.XOpenDisplay.argtypes=[ctypes.c_char_p];self.x11.XOpenDisplay.restype=ctypes.c_void_p
        self.x11.XSync.argtypes=[ctypes.c_void_p,ctypes.c_int];self.x11.XCloseDisplay.argtypes=[ctypes.c_void_p]
        self.x11.XStringToKeysym.argtypes=[ctypes.c_char_p];self.x11.XStringToKeysym.restype=ctypes.c_ulong
        self.x11.XKeysymToKeycode.argtypes=[ctypes.c_void_p,ctypes.c_ulong];self.x11.XKeysymToKeycode.restype=ctypes.c_uint
        self.xtst.XTestFakeKeyEvent.argtypes=[ctypes.c_void_p,ctypes.c_uint,ctypes.c_int,ctypes.c_ulong]
        self.xtst.XTestFakeMotionEvent.argtypes=[ctypes.c_void_p,ctypes.c_int,ctypes.c_int,ctypes.c_int,ctypes.c_ulong]
        self.xtst.XTestFakeButtonEvent.argtypes=[ctypes.c_void_p,ctypes.c_uint,ctypes.c_int,ctypes.c_ulong]
        self.d=self.x11.XOpenDisplay(None);assert self.d
    def key(self,name):
        code=self.x11.XKeysymToKeycode(self.d,self.x11.XStringToKeysym(name.encode("ascii")));assert code
        assert self.xtst.XTestFakeKeyEvent(self.d,code,1,0)
        assert self.xtst.XTestFakeKeyEvent(self.d,code,0,0);self.x11.XSync(self.d,0)
    def wheel(self,x,y,down=True):
        assert self.xtst.XTestFakeMotionEvent(self.d,-1,x,y,0)
        button=5 if down else 4
        assert self.xtst.XTestFakeButtonEvent(self.d,button,1,0)
        assert self.xtst.XTestFakeButtonEvent(self.d,button,0,0);self.x11.XSync(self.d,0)
    def close(self):self.x11.XCloseDisplay(self.d)

def pump(root,seconds=.09):
    end=time.monotonic()+seconds
    while time.monotonic()<end:
        root.update();time.sleep(.008)
def populate(parent,name):
    outer,inner=_scroll_surface(parent,bg="#e5e8ed",padding=6)
    canvas=next(w for w in outer.winfo_children() if isinstance(w,tk.Canvas))
    entries=[]
    for i in range(16):
        label=tk.Label(inner,text=f"{name} field {i+1}",bg="#e5e8ed")
        label.pack(anchor="w")
        e=tk.Entry(inner);e.insert(0,f"Keyboard target {i+1}");e.pack(fill="x",pady=(0,5))
        entries.append(e)
    return outer,inner,canvas,entries
def visible(w,canvas):
    return (w.winfo_ismapped() and canvas.winfo_rooty()<=w.winfo_rooty() and
            w.winfo_rooty()+w.winfo_height()<=canvas.winfo_rooty()+canvas.winfo_height())

def burst(ctx):
    root,inp=ctx["root"],ctx["input"]
    top=tk.Toplevel(root);top.geometry("360x260+450+40")
    outer,_,canvas,entries=populate(top,"Burst")
    outer.pack(fill="both",expand=True)
    calls=[]
    # An ordinary dialog-owned Escape handler runs before idle. The helper
    # must not leave any callbacks targeting the destroyed transient canvas.
    def close(_event):
        calls.append("close")
        top.destroy()
        return "break"
    top.bind("<Escape>",close)
    pump(root)
    top.focus_force();pump(root)
    ctx["shot"]("before-burst")
    entries[-1].focus_force()
    inp.key("Escape")
    pump(root,.3)
    assert calls==["close"] and not top.winfo_exists(),calls
    assert not ctx["errors"],ctx["errors"]

def sibling_surfaces(ctx):
    root,inp=ctx["root"],ctx["input"]
    left,_,lc,le=populate(root,"Left");right,_,rc,re=populate(root,"Right")
    left.pack(side="left",fill="both",expand=True);right.pack(side="right",fill="both",expand=True)
    pump(root)
    le[-1].focus_force();pump(root)
    assert lc.yview()[0]>0 and rc.yview()[0]==0 and visible(le[-1],lc),(lc.yview(),rc.yview())
    prior_left=lc.yview()
    re[-1].focus_force();pump(root)
    assert rc.yview()[0]>0 and lc.yview()==prior_left and visible(re[-1],rc)
    ctx["shot"]("independent-focus-reveal")
    # Destroy one live scroll surface while the top-level stays alive.
    # Its additive bindings must not accumulate or remove the sibling's.
    old_focus=root.bind("<FocusIn>")
    old_wheel=root.bind("<Button-5>")
    left.destroy();pump(root)
    new_focus=root.bind("<FocusIn>")
    new_wheel=root.bind("<Button-5>")
    assert len(new_focus.splitlines())<len(old_focus.splitlines()),("stale focus binding",old_focus,new_focus)
    assert len(new_wheel.splitlines())<len(old_wheel.splitlines()),("stale wheel binding",old_wheel,new_wheel)
    assert new_focus and new_wheel
    previous=rc.yview()[0]
    re[0].focus_force();pump(root)
    # Reveal the focused control with the existing minimal-scroll
    # semantics; its preceding label need not force a jump to absolute 0.
    assert visible(re[0],rc) and rc.yview()[0]<previous,(rc.yview(),previous)
    # Actual mouse wheel on a visible non-Text control still moves the
    # surviving independent pane.
    x=rc.winfo_rootx()+rc.winfo_width()//2;y=rc.winfo_rooty()+20
    previous=rc.yview()[0]
    inp.wheel(x,y);pump(root)
    assert rc.yview()[0]>previous,(rc.yview(),previous)
    assert not ctx["errors"],ctx["errors"]
    ctx["shot"]("surviving-pane-wheel")

def same_path_replacement(ctx):
    root=ctx["root"]
    host=tk.Frame(root,name="reuse");host.pack(side="left",fill="both",expand=True)
    old,_,old_canvas,oe=populate(host,"Old");old.pack(fill="both",expand=True)
    peer,_,peer_canvas,pe=populate(root,"Peer");peer.pack(side="right",fill="both",expand=True)
    pump(root)
    created=[]
    def destroy_during_focus(event):
        if event.widget is not oe[-1] or created:
            return
        host.destroy()
        replacement=tk.Frame(root,name="reuse");replacement.pack(side="left",fill="both",expand=True)
        surface,_,canvas,entries=populate(replacement,"New");surface.pack(fill="both",expand=True)
        created.append((canvas,entries))
        pe[0].focus_force()
    # Registered after the helper's FocusIn: the pending reveal is created,
    # then the old widget tree is destroyed and recreated before idle.
    root.bind("<FocusIn>",destroy_during_focus,add="+")
    oe[-1].focus_force();pump(root,.3)
    assert created, "focus-triggered replacement did not execute"
    new_canvas,entries=created[0]
    assert str(new_canvas)==str(old_canvas), (str(new_canvas),str(old_canvas))
    assert new_canvas.yview()[0]==0 and root.focus_get()==pe[0],(new_canvas.yview(),root.focus_get())
    assert not ctx["errors"],ctx["errors"]
    entries[-1].focus_force();pump(root)
    assert visible(entries[-1],new_canvas) and new_canvas.yview()[0]>0
    assert peer_canvas.yview()[0]==0
    ctx["shot"]("same-path-new-pane")

CASES=(burst,sibling_surfaces,same_path_replacement)
def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--screens",type=Path,required=True)
    args=parser.parse_args();args.screens.mkdir(parents=True,exist_ok=True)
    inp=Input();results=[]
    try:
        for case in CASES:
            root=tk.Tk();root.geometry("800x420+20+20")
            errors=[]
            root.report_callback_exception=lambda *args:errors.append("".join(traceback.format_exception(*args)))
            root.tk.createcommand("bgerror",lambda msg:errors.append(str(msg)))
            def shot(suffix):
                ImageGrab.grab(xdisplay=os.environ["DISPLAY"]).save(args.screens/f"{case.__name__}-{suffix}.png")
            pump(root)
            try:
                case({"root":root,"input":inp,"errors":errors,"shot":shot})
                assert not errors,errors
                shot("pass");result={"case":case.__name__,"status":"PASS","errors":errors}
            except Exception as exc:
                shot("fail");result={"case":case.__name__,"status":"FAIL","error":str(exc),"traceback":traceback.format_exc(),"errors":errors}
            finally:
                root.destroy()
            results.append(result);print(json.dumps(result),flush=True)
    finally:inp.close()
    report={"commit":subprocess.check_output(["git","rev-parse","HEAD"],cwd=SOURCE,text=True).strip(),
            "tree":subprocess.check_output(["git","rev-parse","HEAD^{tree}"],cwd=SOURCE,text=True).strip(),"cases":results}
    (args.screens/"report.json").write_text(json.dumps(report,indent=2))
    if any(r["status"]!="PASS" for r in results):raise SystemExit(1)
if __name__=="__main__":main()
