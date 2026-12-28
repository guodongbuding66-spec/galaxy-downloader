"""Native appearance keyboard continuity and typography with actual XTest input."""
import argparse
import json
import os
from pathlib import Path
import runpy
import sys
import tempfile
import time
import tkinter as tk
import tkinter.font as tkfont
from PIL import ImageGrab
from native_test_runtime import isolated_runtime

SOURCE = Path(__file__).resolve().parents[1]
p = argparse.ArgumentParser()
p.add_argument("--theme", choices=["dark", "light"], required=True)
p.add_argument("--scale", type=float, required=True)
p.add_argument("--out", type=Path, required=True)
args = p.parse_args()
args.out.mkdir(parents=True, exist_ok=True)
tmp = tempfile.TemporaryDirectory()
os.environ.update(isolated_runtime(Path(tmp.name) / "runtime"))
from desktop_appearance import read_mode, save_mode
save_mode(args.theme)
original = tk.Tk.__init__
def scaled(widget, *a, **kw):
    original(widget, *a, **kw)
    widget.tk.call("tk", "scaling", args.scale)
tk.Tk.__init__ = scaled
import entrypoint
import desktop_ui as ui
app = entrypoint.engine.EngineWindow(None)
app.geometry("790x550+0+0")
def settle():
    app.update()
    time.sleep(.10)
    app.update()
def controls(w):
    for c in w.winfo_children():
        if not isinstance(c, tk.Toplevel):
            yield c
            yield from controls(c)
def control(w, text):
    return next(c for c in controls(w) if isinstance(c,(tk.Button,tk.Radiobutton)) and c.cget("text")==text)
def name(w):
    return w.cget("text") if w and "text" in w.keys() else (w.winfo_class() if w else "none")
def rect(w):
    return [w.winfo_rootx(),w.winfo_rooty(),w.winfo_width(),w.winfo_height()]
def contrast(w):
    def lum(c):
        rgb=[n/65535 for n in w.winfo_rgb(c)]
        return sum(a*(x/12.92 if x<=.04045 else ((x+.055)/1.055)**2.4) for x,a in zip(rgb,(.2126,.7152,.0722)))
    a,b=sorted([lum(w.cget("fg")),lum(w.cget("bg"))])
    return round((b+.05)/(a+.05),2)
pointer = runpy.run_path(str(SOURCE/"scripts/test-native-media-cleanup-batch-ui.py"))["Pointer"]()
def key(k):
    pointer.key(k)
    settle()
def shot(name):
    ImageGrab.grab(xdisplay=os.environ["DISPLAY"]).save(args.out/(name+".png"))
try:
    settle()
    app._settings_button.invoke()  # use product settings; keyboard experiment starts on its real appearance trigger
    settle()
    settings=app._settings_window
    shot("00-settings")
    entry=control(settings,"外观")
    entry.focus_force()
    settle()
    assert app.focus_get() is entry
    key("space")
    child=settings._appearance_window
    buttons=[w for w in controls(child) if isinstance(w,(tk.Button,tk.Radiobutton,tk.Label)) and str(w.cget("text")).strip()]
    radio=next(w for w in buttons if isinstance(w,tk.Radiobutton) and w.cget("value")==args.theme)
    sw,sh=app.winfo_screenwidth(),app.winfo_screenheight()
    geom=rect(child)
    cinfo=[dict(text=w.cget("text"),bounds=rect(w),contrast=contrast(w),linespace=tkfont.Font(root=app,font=w.cget("font")).metrics("linespace")) for w in buttons]
    result=dict(theme=args.theme,scale=args.scale,screen=[sw,sh],geometry=geom,widgets=cinfo,language=os.environ.get("LANG"))
    result["pass"]={}
    checks=result["pass"]
    checks["on_screen"]=geom[0]>=0 and geom[1]>=0 and geom[0]+geom[2]<=sw and geom[1]+geom[3]<=sh
    checks["normal_text_contrast"]=all(i["contrast"]>=4.5 for i in cinfo)
    def copy_fits(label):
        face=tkfont.Font(root=app,font=label.cget("font"))
        pad=int(label.cget("padx"))*2
        width=label.winfo_width()-pad
        wrap=int(label.cget("wraplength") or 0)
        if wrap:
            width=min(width,wrap)
        lines=str(label.cget("text")).splitlines()
        return all(face.measure(line)<=width for line in lines) and label.winfo_height()>=label.winfo_reqheight()
    def label_with(window, phrase):
        return next(w for w in controls(window) if isinstance(w,tk.Label) and phrase in str(w.cget("text")))
    status=label_with(child,"重新打开本机工作台后生效")
    heading=label_with(child,"工作台外观")
    current=label_with(child,"当前")
    headline=tkfont.Font(root=app,font=heading.cget("font"))
    radio_font=tkfont.Font(root=app,font=radio.cget("font"))
    caption_font=tkfont.Font(root=app,font=current.cget("font"))
    shell=heading.master
    group=radio.master
    close=control(child,"关闭")
    save=control(child,"保存外观")
    result["visual"]={"width":geom[2],"height":geom[3],"statusCopy":status.cget("text"),
                      "titleWeight":headline.actual("weight"),"radioWeight":radio_font.actual("weight"),
                      "titleSize":headline.actual("size"),"radioSize":radio_font.actual("size"),
                      "currentSize":caption_font.actual("size"),"shellBackground":shell.cget("bg"),
                      "ownerBackground":settings.cget("bg"),
                      "statusLineMeasurements":[tkfont.Font(root=app,font=status.cget("font")).measure(line)
                                                for line in status.cget("text").splitlines()],
                      "statusWrap":int(status.cget("wraplength")),
                      "statusBounds":rect(status),"footerGap":rect(save)[0]-rect(close)[0]-rect(close)[2]}
    checks["status_complete_phrases_without_extra_wrap"]=copy_fits(status)
    checks["current_copy_complete"]=copy_fits(current)
    checks["title_is_single_clear_weight_hierarchy"]=headline.actual("weight")=="bold" and radio_font.actual("weight")=="normal" and headline.actual("size")>radio_font.actual("size")>caption_font.actual("size")
    checks["neutral_surface_distinguishes_window"]=shell.cget("bg")!=settings.cget("bg") and shell.cget("highlightbackground")==shell.cget("highlightcolor")==ui.BORDER_SOFT
    checks["only_selection_has_focus_accent"]=str(group.cget("highlightbackground"))==str(group.cget("highlightcolor"))==ui.BORDER_SOFT
    checks["compact_footer_pair_aligned"]=rect(close)[1]==rect(save)[1] and close.winfo_height()==save.winfo_height() and 0<=result["visual"]["footerGap"]<=12
    checks["all_controls_full_hit_targets"]=all(min(w.winfo_height(),w.winfo_width())>=44
        and app.winfo_containing(w.winfo_rootx()+w.winfo_width()//2,w.winfo_rooty()+w.winfo_height()//2) is w
        for w in buttons if isinstance(w,(tk.Button,tk.Radiobutton)))
    checks["active_theme_explicit"]=str(current.cget("text")).startswith("当前使用：")
    result["openFocus"]=name(app.focus_get())
    checks["initial_focus_selected"]=app.focus_get() is radio
    shot("01-open")
    expected_next=radio.tk_focusNext()
    key("Tab")
    checks["forward_tab_from_selected"]=app.focus_get() is expected_next
    shift = pointer.x11.XKeysymToKeycode(pointer.d, pointer.x11.XStringToKeysym(b"Shift_L"))
    assert pointer.xtst.XTestFakeKeyEvent(pointer.d,shift,1,0)
    pointer.key("Tab")
    assert pointer.xtst.XTestFakeKeyEvent(pointer.d,shift,0,0)
    pointer.x11.XSync(pointer.d,0)
    settle()
    checks["reverse_tab_to_selected"]=app.focus_get() is radio
    # Verify focus ring is visible in screenshot pixels, not just widget metadata.
    def ring(w):
        full=ImageGrab.grab(xdisplay=os.environ["DISPLAY"]).convert("RGB")
        x,y,ww,hh=rect(w)
        rgb=tuple(v//257 for v in w.winfo_rgb(w.cget("highlightcolor")))
        return sum(full.getpixel((x+col,y+row))==rgb for col in range(ww) for row in range(hh)
                   if col<3 or row<3 or col>=ww-3 or row>=hh-3)
    result["initialRadioRingPixels"]=ring(radio)
    checks["selected_ring_visible"]=result["initialRadioRingPixels"]>=20
    # Make a different, unsaved choice and deliberately change owner focus before reopening.
    other=next(w for w in buttons if isinstance(w,tk.Radiobutton) and w is not radio)
    pointer.click(other)
    settle()
    checks["unsaved_choice_changed"]=other.getvar(other.cget("variable"))==other.cget("value")
    checks["pending_choice_explained"]="尚未保存选择" in str(status.cget("text")) and copy_fits(status)
    checks["clicked_radio_focus_matches_selected"]=app.focus_get() is other and ring(other)>=20
    # Reopen the modeless dialog via the *real owner button*, not a new instance.
    entry.focus_force()
    settle()
    key("space")
    checks["same_instance_on_reopen"]=settings._appearance_window is child
    result["reopenFocus"]=name(app.focus_get())
    checks["reopen_focus_selected"]=app.focus_get() is other
    shot("02-reopen")
    key("Escape")
    result["escapeFocus"]=name(app.focus_get())
    checks["escape_returns_trigger"]=app.focus_get() is entry
    result["ownerFocusRingPixels"]=ring(entry)
    checks["owner_ring_visible_after_escape"]=result["ownerFocusRingPixels"]>=20
    # Tab must resume at correct owner's next stop, not reset to the first.
    expected=entry.tk_focusNext()
    key("Tab")
    checks["owner_next_tab"]=app.focus_get() is expected
    # Independent mouse/footer exit. Start with same known keyboard origin.
    entry.focus_force()
    settle()
    key("space")
    child=settings._appearance_window
    close=control(child,"关闭")
    pointer.click(close)
    settle()
    result["footerFocus"]=name(app.focus_get())
    checks["close_returns_trigger"]=app.focus_get() is entry
    shot("03-closed")
    # A second opening by mouse starts on another owner control; focus must return to opener.
    settings.focus_force()
    settle()
    pointer.click(entry)
    settle()
    child=settings._appearance_window
    checks["mouse_entry_focus"]=app.focus_get() is next(w for w in controls(child) if isinstance(w,tk.Radiobutton) and w.cget("value")==args.theme)
    selected=next(w for w in controls(child) if isinstance(w,tk.Radiobutton) and w.cget("value")==args.theme)
    checks["reopen_discards_unsaved"]=selected.getvar(selected.cget("variable"))==args.theme
    save=control(child,"保存外观")
    result["beforeSave"]=[name(app.focus_get()),rect(child),rect(save)]
    pointer.click(save)
    settle()
    status=next(w for w in controls(child) if isinstance(w,tk.Label) and "已保存" in str(w.cget("text")))
    result["savedContrast"]=contrast(status)
    checks["saved_status_contrast"]=result["savedContrast"]>=4.5
    result["afterSave"]=[name(app.focus_get()),rect(child),rect(save)]
    checks["save_window_stable"]=result["beforeSave"][1]==result["afterSave"][1]
    checks["save_button_stable"]=result["beforeSave"][2]==result["afterSave"][2]
    checks["save_focus_stays_in_appearance"]=app.focus_get() is not None and app.focus_get().winfo_toplevel() is child
    shot("04-status")
    key("Escape")
    result["escapedAfterSave"]=[bool(child.winfo_exists()),bool(settings.winfo_exists())]
    checks["escape_closes_only_appearance"]=not child.winfo_exists() and bool(settings.winfo_exists())
    result["mouseEscapeFocus"]=name(app.focus_get())
    checks["mouse_escape_returns_trigger"]=app.focus_get() is entry
    # A user may change their mind after a save, without leaving the dialog.
    # The saved-success label must not describe that new unsaved choice.
    entry.focus_force()
    settle()
    key("space")
    child=settings._appearance_window
    status=label_with(child,"重新打开本机工作台后生效")
    save=control(child,"保存外观")
    pointer.click(save)
    settle()
    other=next(w for w in controls(child) if isinstance(w,tk.Radiobutton) and w.cget("value")!=args.theme)
    pointer.click(other)
    settle()
    checks["unsaved_after_success_not_green"]="尚未保存选择" in str(status.cget("text")) and status.cget("fg")==ui.MUTED
    checks["pending_after_success_copy_complete"]=copy_fits(status)
    checks["clicked_radio_after_save_focus_matches_selected"]=app.focus_get() is other and ring(other)>=20
    shot("05-unsaved-after-save")
    pointer.click(save)
    settle()
    checks["new_choice_persisted_with_complete_feedback"]=read_mode()==other.cget("value") and "已保存" in str(status.cget("text")) and copy_fits(status)
    checks["save_path_does_not_apply_theme_live"]=app.cget("bg")==ui.BG
    shot("06-saved-other")
    key("Escape")
    checks["close_after_changed_save_restores_focus"]=not child.winfo_exists() and app.focus_get() is entry
    key("space")
    child=settings._appearance_window
    checks["reopen_remembers_saved_choice_not_active_mode"]=app.focus_get() is not None and isinstance(app.focus_get(),tk.Radiobutton) and app.focus_get().getvar(app.focus_get().cget("variable"))==read_mode()!=args.theme
    shot("07-reopen-persisted")
    key("Escape")
    (args.out/"result.json").write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps(checks))
    if not all(checks.values()): sys.exit(1)
finally:
    pointer.close()
    app.destroy()
