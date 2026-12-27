"""Real X11 ActionButton activation and lifecycle regression.

The installed workbench navigation/primary buttons have inert command counters.
No URL is entered, no real job is ever started. Extra dialogs are synthetic.
The virtual event probe exercises Tk's programmatic UI activation, not a claim
of testing every real assistive-technology implementation.
"""
from __future__ import annotations
import argparse,ctypes,json,os,runpy,sys,tempfile,time,tkinter as tk
from pathlib import Path
from PIL import ImageGrab,ImageChops
from tkinter import ttk
SRC=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(SRC/"scripts"),str(SRC/"local-engine")]
from native_test_runtime import isolated_runtime
p=argparse.ArgumentParser();p.add_argument('--out',type=Path,required=True);p.add_argument('--theme',required=True);p.add_argument('--scale',type=float,required=True);p.add_argument('--geometry',required=True);p.add_argument('--reduced',required=True)
args=p.parse_args();args.out.mkdir(parents=True,exist_ok=True)
tmp=tempfile.TemporaryDirectory();os.environ.update(isolated_runtime(Path(tmp.name)/'runtime'));os.environ['GALAXY_REDUCE_MOTION']=args.reduced
from desktop_appearance import save_mode
save_mode(args.theme)
orig=tk.Tk.__init__
def scaled(w,*a,**k):orig(w,*a,**k);w.tk.call('tk','scaling',args.scale)
tk.Tk.__init__=scaled
import entrypoint,desktop_ui as ui
ref=runpy.run_path(str(SRC/'scripts/test-native-visual-quality.py'));reveal,bounds,descendants=map(ref.get,('reveal','bounds','descendants'))
Keyboard=runpy.run_path(str(SRC/'scripts/test-native-dialog-accessibility.py'))['Keyboard'];kbd=Keyboard()
kbd.xtst.XTestFakeMotionEvent.argtypes=[ctypes.c_void_p,ctypes.c_int,ctypes.c_int,ctypes.c_int,ctypes.c_ulong]
kbd.xtst.XTestFakeButtonEvent.argtypes=[ctypes.c_void_p,ctypes.c_uint,ctypes.c_int,ctypes.c_ulong]
app=entrypoint.engine.EngineWindow(None);app.geometry(args.geometry+'+10+10')
result={'theme':args.theme,'geometry':args.geometry,'scale':args.scale,'reducedMotion':args.reduced,'checks':{},'controls':[]}
result['tkVersion']=str(app.tk.call('info','patchlevel'))
result['windowSystem']=str(app.tk.call('tk','windowingsystem'))
result['nativeButtonSpaceClassBinding']=str(app.tk.call('bind','Button','<space>')).strip()
result['nativeButtonReturnClassBinding']=str(app.tk.call('bind','Button','<Return>')).strip()
errors=[];app.report_callback_exception=lambda exc,e,tb:errors.append(str(e));app.tk.createcommand("bgerror",lambda msg:errors.append(str(msg)))
def settle(seconds=.08):
    end=time.monotonic()+seconds
    while time.monotonic()<end:app.update();time.sleep(.003)
def pointer(x,y):
    assert kbd.xtst.XTestFakeMotionEvent(kbd.display,-1,int(x),int(y),0);kbd.x11.XSync(kbd.display,0)
def mouse(down):
    assert kbd.xtst.XTestFakeButtonEvent(kbd.display,1,int(down),0);kbd.x11.XSync(kbd.display,0)
def center(w):
    a,b,c,d=bounds(w);return (a+c)//2,(b+d)//2
def move(w):pointer(*center(w));settle(.025)
def away():
    pointer(app.winfo_rootx()+app.winfo_width()+4,app.winfo_rooty()+app.winfo_height()+4);settle(.025)
def click(w):
    move(w);assert app.winfo_containing(*center(w))==w,(w,center(w));mouse(True);mouse(False);settle(.04)
def force(w):
    reveal(app,w);w.focus_force();settle(.03);assert app.focus_get()==w,(app.focus_get(),w)
def shot(name,w=None):
    app.update()
    image=ImageGrab.grab(xdisplay=os.environ['DISPLAY'])
    if w is not None:
        image=image.crop(bounds(w))
    image.save(args.out/(name+'.png'));return image
def record(w):
    return dict(state=w.cget('state'),relief=w.cget('relief'),bg=w.cget('bg'),box=bounds(w),
                focus=str(app.tk.call('focus')),focusRing=w.cget('highlightbackground'))
def delta(im1,im2):
    im=ImageChops.difference(im1.convert('RGB'),im2.convert('RGB')).convert('L')
    return sum(n for n in im.histogram()[1:])
def elapsed(t):return round((time.monotonic()-t)*1000,1)
try:
    settle(.2);shot('01-workbench')
    for control,w in (('navigation-settings',app._settings_button),('quick-parse',app._quick_parse_button)):
        # Actual installed widget; replace only the command with inert counter,
        # never run the settings or parsing operation from this probe.
        original=w.cget('command');calls=[];started=time.monotonic()
        w.configure(command=lambda:calls.append(elapsed(started)))
        w.state(['!disabled']);force(w);away()
        row={'name':control,'baseline':record(w)}
        base=shot(control+'-normal',w)
        move(w);row['hover']=record(w);hover=shot(control+'-hover',w)
        mouse(True);settle(.03);row['mousePressed']=record(w);pressed=shot(control+'-mouse-pressed',w)
        away();row['mouseDragOutside']=record(w);mouse(False);settle(.14)
        row['mouseCancelled']=record(w);row['dragOutsideCommandCalls']=len(calls)
        row['hoverDeltaPixels']=delta(base,hover);row['pressedDeltaPixels']=delta(hover,pressed)
        row['geometryStable']=all(row[k]['box']==row['baseline']['box'] for k in ('hover','mousePressed','mouseDragOutside','mouseCancelled'))
        calls.clear();away();force(w);away()
        # Space quick tap uses actual XTest key edges and native bindings.
        started=time.monotonic();kbd.key('space',True);kbd.x11.XSync(kbd.display,0);settle(.018);row['keyDown']={'ms':elapsed(started),**record(w)}
        kbd.key('space',False);kbd.x11.XSync(kbd.display,0);settle(.02);row['keyUp']={'ms':elapsed(started),**record(w)}
        settle(.19);row['keySettled']={'ms':elapsed(started),**record(w)};row['keyCallsMs']=calls[:]
        keyimg=shot(control+'-after-space',w);row['afterKeyDeltaPixelsFromBaseline']=delta(base,keyimg)
        row['spaceReturnsNeutral']=w.cget('relief')==row['baseline']['relief'] and str(w.cget('state'))!='active'
        result['controls'].append(row)
        # reset only the visual state for independent experiment, not source.
        w.configure(relief='flat');w.state(['!disabled']);away();force(w);away();calls.clear()
        # Synthetic state update during the native key's delayed feedback.
        started=time.monotonic();kbd.key('space',True);kbd.x11.XSync(kbd.display,0);settle(.02);kbd.key('space',False);kbd.x11.XSync(kbd.display,0)
        w.state(['disabled']);row['raceDisabled']={'ms':elapsed(started),**record(w)}
        shot(control+'-race-disabled',w);settle(.25);row['raceSettled']={'ms':elapsed(started),**record(w)}
        row['raceCallsMs']=calls[:];row['keepsDisabledAndNoLateInvoke']=str(w.cget('state'))=='disabled' and not calls
        shot(control+'-race-settled',w)
        # Re-enable, then real mouse click and genuine Space held-repeat.
        w.state(['!disabled']);force(w);calls.clear();click(w);settle(.12)
        row['mouseAfterReenableOnce']=len(calls)==1 and w.cget('relief')=='flat'
        force(w);away();calls.clear()
        started=time.monotonic();kbd.key('space',True);kbd.x11.XSync(kbd.display,0);settle(.85)
        row['heldBeforeRelease']={'calls':calls[:],'relief':w.cget('relief'),'ms':elapsed(started)}
        kbd.key('space',False);kbd.x11.XSync(kbd.display,0);settle(.16)
        row['heldAfterRelease']={'calls':calls[:],'relief':w.cget('relief'),'ms':elapsed(started)}
        row['holdSingleActivation']=not row['heldBeforeRelease']['calls'] and len(calls)==1 and w.cget('relief')=='flat'
        force(w);away();calls.clear();kbd.key('space',True);kbd.x11.XSync(kbd.display,0);settle(.02)
        kbd.press('Tab');settle(.04)
        kbd.key('space',False);kbd.x11.XSync(kbd.display,0);settle(.16)
        row['focusMoveCancelsArmed']=app.focus_get()!=w and not calls and w.cget('relief')=='flat'
        force(w);away();calls.clear();kbd.key('space',True);kbd.x11.XSync(kbd.display,0);settle(.02)
        w.configure(state='disabled');settle(.03)
        kbd.key('space',False);kbd.x11.XSync(kbd.display,0);settle(.16)
        row['directDisableWhileHeld']=str(w.cget('state'))=='disabled' and not calls and w.cget('relief')=='flat' and app.focus_get()!=w
        w.state(['!disabled']);force(w);away();calls.clear()
        kbd.press('Return');settle(.16)
        row['returnInvocations']=len(calls)
        calls.clear();w.event_generate('<<Invoke>>');settle(.16)
        row['virtualInvokeOnce']=len(calls)==1 and w.cget('relief')=='flat'
        calls.clear();kbd.press('Tab');settle(.04);w.event_generate('<<Invoke>>');settle(.16)
        row['visibleUnfocusedVirtualOnce']=len(calls)==1 and app.focus_get()!=w
        force(w);away();calls.clear();kbd.key('space',True);kbd.x11.XSync(kbd.display,0);settle(.02)
        w.event_generate('<<Invoke>>');settle(.03)
        kbd.key('space',False);kbd.x11.XSync(kbd.display,0);settle(.16)
        row['virtualAndHeldSpaceDoNotDuplicate']=len(calls)==1 and w.cget('relief')=='flat'
        modal=tk.Toplevel(app);modal.geometry('300x120+30+30');entry=tk.Entry(modal);entry.pack();settle(.05);modal.grab_set();entry.focus_force();settle(.035)
        calls.clear();w.event_generate('<<Invoke>>');settle(.18)
        row['virtualUnderDifferentModalIgnored']=not calls and app.focus_get()==entry
        modal.grab_release();modal.destroy();settle(.04)
        w.state(['disabled']);calls.clear();w.event_generate('<<Invoke>>');settle(.16)
        row['disabledVirtualIgnored']=not calls and str(w.cget('state'))=='disabled'
        w.state(['!disabled']);force(w);away();calls.clear()
        for _ in range(6):
            kbd.press('space');settle(.03)
        settle(.2);row['sixRapidTapsExactlySix']=len(calls)==6 and w.cget('relief')=='flat'
        w.configure(command=original,relief='flat');w.state(['!disabled']);settle(.06)
    calls=[]
    dialog=tk.Toplevel(app);dialog.geometry('330x180+80+70');btn=ui.ActionButton(dialog,text='普通测试按钮',command=lambda:calls.append('clicked'));btn.pack(pady=20)
    settle(.08);force(btn);away();kbd.key('space',True);kbd.x11.XSync(kbd.display,0);settle(.03);dialog.withdraw();settle(.03)
    kbd.key('space',False);kbd.x11.XSync(kbd.display,0);settle(.16)
    result['checks']['withdrawCancelsArmed']=not calls and btn.cget('relief')=='flat'
    btn.event_generate('<<Invoke>>');settle(.18)
    result['checks']['withdrawnVirtualIgnored']=not calls
    dialog.deiconify();settle(.08);force(btn);away();kbd.press('space');settle(.16)
    result['checks']['reopenActivatesExactlyOnce']=calls==['clicked'] and btn.cget('relief')=='flat'
    calls.clear();force(btn);away();kbd.key('space',True);kbd.x11.XSync(kbd.display,0);settle(.03);dialog.destroy()
    kbd.key('space',False);kbd.x11.XSync(kbd.display,0);settle(.16)
    result['checks']['destroyWhileArmedNoInvoke']=not calls and bool(app.winfo_exists())
    dialog2=tk.Toplevel(app);dialog2.geometry('330x180+80+70');b2=ui.ActionButton(dialog2,text='关闭测试窗口',command=lambda:(calls.append('close'),dialog2.destroy()));b2.pack(pady=20)
    settle(.08);force(b2);away();kbd.press('space');settle(.18)
    result['checks']['callbackCanDestroyOwnDialog']=calls==['close'] and not dialog2.winfo_exists()
    for row in result["controls"]:
        row["checks"] = {
            key: value for key, value in row.items() if isinstance(value, bool)
        }
        row["checks"].update(
            keyboardSingleActivation=len(row["keyCallsMs"]) == 1,
            mouseDragCancel=row["dragOutsideCommandCalls"] == 0,
            renderedHoverAndPressAreDistinct=min(row["hoverDeltaPixels"], row["pressedDeltaPixels"]) > 0,
            renderedKeyReleaseRestoresPixels=row["afterKeyDeltaPixelsFromBaseline"] == 0,
            # Existing X11 native Button has no Return binding. Do not replace
            # it or change unrelated entry/accelerator key behavior.
            nativeReturnUnchanged=not result["nativeButtonReturnClassBinding"] and row["returnInvocations"] == 0,
        )
    result["checks"]["reducedMotionPreferencePreserved"] = bool(app._galaxy_reduced_motion) == (args.reduced == "1")
    result["passed"] = (all(result["checks"].values()) and
                        all(all(row["checks"].values()) for row in result["controls"]) and
                        not errors)
finally:
    result['errors']=errors;(args.out/'audit.json').write_text(json.dumps(result,ensure_ascii=False,indent=2));kbd.close();app.destroy();tmp.cleanup()
print(json.dumps(result,ensure_ascii=False))
if not result.get("passed"):
    sys.exit(1)
