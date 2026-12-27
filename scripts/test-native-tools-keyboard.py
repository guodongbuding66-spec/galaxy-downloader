"""Native X11 keyboard run on the Tools presenter; synthetic inventory, no update actions."""
import argparse
import json
import runpy
import sys
import tkinter as tk
from tkinter import ttk
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from PIL import ImageGrab

BASE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE / "local-engine"))
opts = argparse.ArgumentParser()
opts.add_argument("--evidence", type=Path, required=True)
opts.add_argument("--mode", choices=["light", "dark"], default="light")
opts.add_argument("--scale", type=float, default=1.33)
args = opts.parse_args()
args.evidence.mkdir(parents=True, exist_ok=True)
with patch("desktop_appearance.read_mode", return_value=args.mode):
    import desktop_ui as ui
    import desktop_tools as tools
import desktop_hooks as hooks
import desktop_accessibility as a11y
ref = runpy.run_path(str(BASE / "scripts/test-native-dialog-accessibility.py"))
pump, Keyboard, descendants = (ref[x] for x in ("settle","Keyboard","descendants"))
class App(tk.Tk):
    pass
app=App()
app.geometry("360x130+1045+60")
app.configure(bg=ui.BG)
app.title("Galaxy")
app.tk.call("tk","scaling",args.scale)
style=ttk.Style(app);style.theme_use("clam")
style.configure("Galaxy.Vertical.TScrollbar",background=ui.BORDER,troughcolor=ui.PANEL)
tools.install_desktop_tools(SimpleNamespace(EngineWindow=App,APP_NAME="Galaxy"))
a11y.install_desktop_accessibility(app)
kbd=Keyboard()
out={"mode":args.mode,"tkScaling":float(app.tk.call("tk","scaling")),"cycles":[],"checks":{}}
flags={"managed":False}
buttons=[]
def run():
    opener=ui.ActionButton(app,text="工具管理",command=lambda: hooks.show_desktop_presenter(app,"tools"))
    opener.pack(padx=25,pady=20)
    pump(app);opener.focus_force();pump(app)
    kbd.press("space");pump(app,.17)
    dialog=app._tools_window;dialog.geometry("900x760+60+55")
    pump(app)
    buttons.extend(b for b in descendants(dialog) if isinstance(b,ui.ActionButton))
    by_text={b.cget("text"):b for b in buttons}
    assert len(buttons)==10,len(buttons)
    def shot(name):
        pump(app)
        x,y=dialog.winfo_rootx(),dialog.winfo_rooty()
        ImageGrab.grab(xdisplay=None).crop((x,y,x+dialog.winfo_width(),y+dialog.winfo_height())).save(args.evidence/(name+".png"))
    def traverse(phase,reverse):
        start=by_text["刷新本地状态"]
        start.focus_force();pump(app)
        if reverse:kbd.key("Shift_L",True)
        seen=[]
        try:
            for n in range(32):
                kbd.press("Tab");pump(app,.03)
                w=app.focus_get()
                assert w is not None
                if isinstance(w,ui.ActionButton):
                    name,state=w.cget("text"),str(w.cget("state"))
                    seen.append((name,state))
                    if state=="disabled" and not list(args.evidence.glob("*-disabled.png")):
                        shot(f"{phase}-disabled")
                    if w==start:break
            else:raise AssertionError("keyboard cycle did not wrap")
        finally:
            if reverse:kbd.key("Shift_L",False);kbd.x11.XSync(kbd.display,0)
        enabled={b.cget("text") for b in buttons if str(b.cget("state")) != "disabled"}
        assert len({name for name,_ in seen})==len(seen)
        out["cycles"].append(dict(phase=phase,reverse=reverse,enabled=sorted(enabled),seen=seen,disabledStops=[name for name,state in seen if state=="disabled"],allEnabledReached=enabled=={name for name,state in seen if state!="disabled"}))
    for phase in ("bundled","managed"):
        if phase=="managed":
            flags["managed"]=True
            by_text["刷新本地状态"].focus_force();pump(app);kbd.press("space");pump(app,.18)
        assert str(by_text["恢复随包 yt-dlp"].cget("state"))==("normal" if flags["managed"] else "disabled")
        traverse(phase,False);traverse(phase,True)
        shot(phase+"-refresh")
    current=by_text["刷新本地状态"]
    def owner(): return str(app.tk.call("focus"))
    def start(): current.focus_force();pump(app)
    start()
    current.state(["disabled"]);pump(app)
    dest=app.focus_get()
    out["checks"]["disableFocusedHandsOffLocally"]=dest!=current and dest is not None and dest.winfo_toplevel()==dialog and str(dest.cget("state"))!="disabled"
    current.state(["!disabled"]);pump(app)
    out["checks"]["reenableDoesNotStealFocus"]=app.focus_get()==dest
    start();current.state(["disabled"]);current.state(["!disabled"]);pump(app)
    out["checks"]["transientDisableKeepsReenabledOwner"]=owner()==str(current)
    start();current.state(["disabled"])
    other=by_text["更新 yt-dlp"]
    other.focus_set();pump(app)
    out["checks"]["respectsUserFocusChange"]=app.focus_get()==other
    current.state(["!disabled"])
    start();current.configure(state="disabled");pump(app)
    out["checks"]["directConfigureHandsOff"]=app.focus_get()!=current
    current.configure(state="normal")
    before=app.focus_get();dialog.geometry("820x620+120+75");pump(app)
    out["checks"]["resizeKeepsFocus"]=app.focus_get()==before
    # Disable a whole toolbar in one UI turn: use the settled set of states.
    focused = by_text["更新 yt-dlp"]
    focused.focus_force();pump(app)
    for b in buttons:
        b.state(["disabled"])
    pump(app)
    held = app.focus_get()
    out["checks"]["busyDoesNotParkOnDisabled"] = held is not None and held.winfo_toplevel() == dialog and held not in buttons
    # A different modal, opened before the idle callback, owns the keyboard.
    # Do not run the Tools busy handoff into the background.
    focused.state(["!disabled"]);focused.focus_force();pump(app)
    focused.state(["disabled"])
    modal=tk.Toplevel(dialog)
    modal.transient(dialog)
    modal.grab_set()
    app.update_idletasks()
    interim=app.focus_get()
    out["checks"]["noBackgroundHandoffWhileOtherGrab"] = (interim==focused or
        (interim is not None and interim.winfo_toplevel()==modal))
    entry=tk.Entry(modal);entry.pack()
    entry.focus_set();pump(app)
    out["checks"]["externalModalKeepsOwnership"] = app.focus_get()==entry
    modal.grab_release();modal.destroy();dialog.focus_force();pump(app)
    # Destroying a disabled widget before callback dispatch should be benign.
    errors=[]
    app.report_callback_exception=lambda _kind,value,_tb:errors.append(str(value))
    temp=ui.ActionButton(dialog,text="测试",command=lambda:None);temp.pack()
    pump(app);temp.focus_force();pump(app);temp.state(["disabled"]);temp.destroy();pump(app)
    out["checks"]["destroyBeforeHandoffIsClean"]=not errors
    dialog.focus_force();pump(app)
    kbd.press("Escape");pump(app)
    out["checks"]["escapeClosesOnlyTools"]=not dialog.winfo_exists() and bool(app.winfo_exists())
def inv(*_,**__):
    return dict(ytDlpSource="managed" if flags["managed"] else "bundled",ytDlpVersion="fixture A",
        ffmpegSource="managed" if flags["managed"] else "bundled",ffmpegVersion="fixture B",
        galleryDlReady=flags["managed"],galleryDlSource="managed" if flags["managed"] else "unavailable",
        managedYtDlpReady=flags["managed"])
try:
    with (patch.object(tools,"tool_inventory",side_effect=inv) as inventory,
          patch.object(tools,"existing_managed_ffmpeg",side_effect=lambda _: 1 if flags["managed"] else None),
          patch.object(tools,"trusted_ffmpeg_source_available",side_effect=lambda: flags["managed"]),
          patch.object(tools,"perform_managed_tool_action",side_effect=AssertionError("unexpected tool operation")) as operation):
        run()
        out["checks"].update(exactlyTwoInventoryReads=inventory.call_count==2,noUpdateInstallRemove=operation.call_count==0)
    out["passed"]=all(out["checks"].values()) and all(not c["disabledStops"] and c["allEnabledReached"] for c in out["cycles"])
    (args.evidence/"results.json").write_text(json.dumps(out,ensure_ascii=False,indent=2))
    print(out["passed"],out["checks"],[(c["phase"],c["reverse"],len(c["enabled"]),c["disabledStops"]) for c in out["cycles"]])
    if not out["passed"]:sys.exit(1)
finally:
    kbd.close();app.destroy()
