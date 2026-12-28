"""Native X11 Tools layout and keyboard regression; synthetic inventory, no update actions."""
import argparse
import json
import runpy
import sys
import tkinter as tk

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
opts.add_argument("--geometry",default="900x760")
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
import desktop_native_v17 as native
native.ui=ui
native._configure_styles(app)
tools.install_desktop_tools(SimpleNamespace(EngineWindow=App,APP_NAME="Galaxy"))
a11y.install_desktop_accessibility(app)
kbd=Keyboard()
out={"mode":args.mode,"geometry":args.geometry,"tkScaling":float(app.tk.call("tk","scaling")),"cycles":[],"checks":{},"visual":{}}
flags={"managed":False,"missing":False}
buttons=[]
def run():
    opener=ui.ActionButton(app,text="工具管理",command=lambda: hooks.show_desktop_presenter(app,"tools"))
    opener.pack(padx=25,pady=20)
    pump(app);opener.focus_force();pump(app)
    kbd.press("space");pump(app,.17)
    dialog=app._tools_window;dialog.geometry(args.geometry+"+60+30")
    pump(app)
    buttons.extend(b for b in descendants(dialog) if isinstance(b,ui.ActionButton))
    by_text={b.cget("text"):b for b in buttons}
    assert len(buttons)==10,len(buttons)
    def shot(name):
        pump(app)
        x,y=dialog.winfo_rootx(),dialog.winfo_rooty()
        ImageGrab.grab(xdisplay=None).crop((x,y,x+dialog.winfo_width(),y+dialog.winfo_height())).save(args.evidence/(name+".png"))
    def visible(button):
        x,y=button.winfo_rootx(),button.winfo_rooty()
        w,h=button.winfo_width(),button.winfo_height()
        # All corners inside the visible Tk control, not merely mapped beneath a canvas.
        return all(app.winfo_containing(x+dx,y+dy)==button for dx,dy in ((w//2,h//2),(3,3),(w-4,h-4)))
    def labels():
        return [w for w in descendants(dialog) if isinstance(w,tk.Label) and w.winfo_ismapped()]
    def state_text(w):
        var=w.cget("textvariable")
        return str(w.getvar(var) if var else w.cget("text"))
    out["visual"]["initialFullyVisibleButtons"]=[w.cget("text") for w in buttons if visible(w)]
    out["visual"]["initialFullyVisibleEnabled"]=[w.cget("text") for w in buttons if visible(w) and w.cget("state")!="disabled"]
    out["checks"]["atLeast44pxTargets"]=all(w.winfo_height()>=44 for w in buttons)
    # The first actual tool headings precede the technical notes. Locate them
    # by screen position (details duplicate the same literal tool names).
    yt=min((w for w in labels() if w.cget("text")=="yt-dlp"),key=lambda w:w.winfo_rooty())
    ff=min((w for w in labels() if w.cget("text")=="FFmpeg"),key=lambda w:w.winfo_rooty())
    def scroller(w):
        while w is not None:
            if isinstance(w, tk.Canvas):return w
            w=w.master
        return None
    yt_actions=[w for w in buttons if "yt-dlp" in w.cget("text")]
    out["checks"]["ytActionsBelongToYtRow"]=all(scroller(w)==scroller(yt) and scroller(w) is not None and
        yt.winfo_rooty()<w.winfo_rooty() and w.winfo_rooty()+w.winfo_height()<=ff.winfo_rooty() for w in yt_actions)
    out["visual"]["ytActionsFullyVisibleBesideOwner"]=sum(visible(w) and scroller(w)==scroller(yt) for w in yt_actions)
    out["checks"]["initialOwnerActionsVisible"]=out["visual"]["ytActionsFullyVisibleBesideOwner"]==2
    if args.geometry=="900x760" and args.scale<=1.34:
        out["checks"]["allTenActionsOnFirstScreen"]=len(out["visual"]["initialFullyVisibleButtons"])==10
    out["checks"]["onePrimaryForCurrentInventory"]=sum(w._kind=="primary" and w.cget("state")!="disabled" for w in buttons)==1
    shot("01-initial")
    canvas=next(w for w in descendants(dialog) if isinstance(w,tk.Canvas))
    out["initialContentPixels"] = canvas.bbox("all")[3]
    out["viewportPixels"] = canvas.winfo_height()
    out["visual"]["scrollRegionPixels"]=canvas.bbox("all")[3]
    out["visual"]["visibleFraction"]=canvas.yview()[1]-canvas.yview()[0]
    # Real XTest pointer click only on harmless local refresh; no tool operations.
    ptr=runpy.run_path(str(BASE/"scripts/test-native-media-cleanup-batch-ui.py"))["Pointer"]()
    # Move to every button through focus, confirm full native hit target even
    # at this fixed compact geometry. Mouse feedback on the safe local refresh.
    def audit_controls():
        results=[]
        for button in buttons:
            state=str(button.cget("state"))
            if state=="disabled":continue
            button.focus_force();pump(app,.06)
            results.append(visible(button))
        return all(results)
    out["checks"]["enabledTargetsFullyHitAtThisSize"]=audit_controls()
    # Check all text (including notes at the end) has both horizontal width
    # and vertical pixels for native rendered content.
    out["checks"]["allLabelsFitTheirNativeBoxes"]=all(w.winfo_reqwidth()<=w.winfo_width() and w.winfo_reqheight()<=w.winfo_height() for w in labels() if state_text(w))
    out["visual"]["textLabels"]=sum(bool(state_text(w)) for w in labels())
    canvas.focus_force();canvas.yview_moveto(1.0);pump(app);shot("02-lower")
    canvas.yview_moveto(0.0);pump(app)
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
            safe_refresh=by_text["刷新本地状态"]
            safe_refresh.focus_force();pump(app)
            rect=lambda w:(w.winfo_rootx(),w.winfo_rooty(),w.winfo_width(),w.winfo_height())
            x,y,w,h=rect(safe_refresh)
            assert ptr.xtst.XTestFakeMotionEvent(ptr.d,-1,x+w//2,y+h//2,0)
            ptr.x11.XSync(ptr.d,0);pump(app)
            out["checks"]["hoverUsesNativeCue"]=safe_refresh.cget("bg")==safe_refresh._hover
            assert ptr.xtst.XTestFakeButtonEvent(ptr.d,1,1,0)
            ptr.x11.XSync(ptr.d,0);pump(app,.06)
            out["checks"]["pressedCueWithoutLayoutShift"]=(safe_refresh.cget("relief")=="sunken" and rect(safe_refresh)==(x,y,w,h))
            assert ptr.xtst.XTestFakeButtonEvent(ptr.d,1,0,0)
            ptr.x11.XSync(ptr.d,0);pump(app,.18)
            out["checks"]["releaseDoesNotMoveOrLoseFocus"]=rect(safe_refresh)==(x,y,w,h) and safe_refresh.cget("relief")=="flat" and app.focus_get()==safe_refresh
        assert str(by_text["恢复随包 yt-dlp"].cget("state"))==("normal" if flags["managed"] else "disabled")
        out["checks"][phase+"PrimaryMatchesInventory"]= [
            w.cget("text") for w in buttons if w._kind=="primary" and w.cget("state")!="disabled"
        ]==(["刷新本地状态"] if flags["managed"] else ["安装 gallery-dl"])
        traverse(phase,False);traverse(phase,True)
        shot(phase+"-refresh")
    flags.update(managed=False,missing=True)
    refresh=by_text["刷新本地状态"]
    refresh.focus_force();pump(app);kbd.press("space");pump(app,.18)
    out["checks"]["missingFfmpegTakesPrimary"]=[
        w.cget("text") for w in buttons if w._kind=="primary" and str(w.cget("state"))!="disabled"
    ]==["在线安装 / 更新 FFmpeg"]
    ffmpeg=by_text["在线安装 / 更新 FFmpeg"]
    ffmpeg.focus_force();pump(app);shot("04-required-tool")
    out["checks"]["missingFfmpegInstallReachableWithoutActivation"]=visible(ffmpeg)
    out["checks"]["recoveredAvailabilityStatusIsNotStale"]= (
        "尚未检查在线 FFmpeg 更新。" in [state_text(w) for w in labels()] and
        "当前平台尚未配置经过审核的 FFmpeg 在线构建源。" not in [state_text(w) for w in labels()])
    flags.update(managed=True,missing=False)
    refresh.focus_force();pump(app);kbd.press("space");pump(app,.18)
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
    out["checks"]["enabledTargetsFullyHitAfterResize"]=audit_controls()
    shot("03-resized")
    ptr.close()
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
    return dict(ytDlpSource="managed" if flags["managed"] else "bundled",ytDlpVersion="2026.12.01 · 本地测试库存",
        ffmpegSource="unavailable" if flags["missing"] else ("managed" if flags["managed"] else "bundled"),ffmpegVersion="" if flags["missing"] else "ffmpeg version 8.0.1 · 本地测试库存",
        galleryDlReady=flags["managed"],galleryDlSource="managed" if flags["managed"] else "unavailable", galleryDlVersion="0.9.1 · 本地测试库存" if flags["managed"] else "",
        managedYtDlpReady=flags["managed"])
try:
    with (patch.object(tools,"tool_inventory",side_effect=inv) as inventory,
          patch.object(tools,"existing_managed_ffmpeg",side_effect=lambda _: 1 if flags["managed"] else None),
          patch.object(tools,"trusted_ffmpeg_source_available",side_effect=lambda: flags["managed"] or flags["missing"]),
          patch.object(tools,"perform_managed_tool_action",side_effect=AssertionError("unexpected tool operation")) as operation):
        run()
        out["checks"].update(exactlyFourInventoryReads=inventory.call_count==4,noUpdateInstallRemove=operation.call_count==0)
    out["passed"]=all(out["checks"].values()) and all(not c["disabledStops"] and c["allEnabledReached"] for c in out["cycles"])
    (args.evidence/"results.json").write_text(json.dumps(out,ensure_ascii=False,indent=2))
    print(out["passed"],out["checks"],[(c["phase"],c["reverse"],len(c["enabled"]),c["disabledStops"]) for c in out["cycles"]])
    if not out["passed"]:sys.exit(1)
finally:
    kbd.close();app.destroy()
