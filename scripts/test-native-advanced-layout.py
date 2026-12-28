"""Native advanced disclosures/layout audit. Isolated runtime, only local UI, no save or download."""
from __future__ import annotations
import argparse, ctypes, json, os, runpy, sys, tempfile, time, tkinter as tk
from pathlib import Path
from tkinter import ttk
import tkinter.font as tkfont
from PIL import ImageGrab,ImageChops
SRC=Path(__file__).resolve().parents[1];sys.path[:0]=[str(SRC/"scripts"),str(SRC/"local-engine")]
from native_test_runtime import isolated_runtime
p=argparse.ArgumentParser()
p.add_argument('--out',type=Path,required=True);p.add_argument('--theme',required=True);p.add_argument('--geometry',required=True);p.add_argument('--scale',type=float,required=True);p.add_argument('--reduced',required=True)
args=p.parse_args();args.out.mkdir(parents=True,exist_ok=True)
tmp=tempfile.TemporaryDirectory();os.environ.update(isolated_runtime(Path(tmp.name)/'runtime'));os.environ['GALAXY_REDUCE_MOTION']=args.reduced
from desktop_appearance import save_mode
save_mode(args.theme)
old_init=tk.Tk.__init__
def scaled(w,*a,**k):old_init(w,*a,**k);w.tk.call('tk','scaling',args.scale)
tk.Tk.__init__=scaled
import entrypoint
from desktop_hooks import show_desktop_presenter
ref=runpy.run_path(str(SRC/'scripts/test-native-visual-quality.py'))
bounds,ancestors,reveal,walk=map(ref.get,('bounds','ancestors','reveal','descendants'))
Keyboard=runpy.run_path(str(SRC/'scripts/test-native-dialog-accessibility.py'))['Keyboard']
kbd=Keyboard();kbd.xtst.XTestFakeMotionEvent.argtypes=[ctypes.c_void_p,ctypes.c_int,ctypes.c_int,ctypes.c_int,ctypes.c_ulong];kbd.xtst.XTestFakeButtonEvent.argtypes=[ctypes.c_void_p,ctypes.c_uint,ctypes.c_int,ctypes.c_ulong]
app=entrypoint.engine.EngineWindow(None);app.geometry(args.geometry+('+0+0' if app.winfo_screenwidth()<=640 else '+10+10'))
errors=[];app.report_callback_exception=lambda *_e:errors.append(str(_e[1]));app.tk.createcommand("bgerror",lambda msg:errors.append(str(msg)))
out={'screen':[app.winfo_screenwidth(),app.winfo_screenheight()],'theme':args.theme,'geometry':args.geometry,'scale':args.scale,'reduced':args.reduced,'controls':[],'labels':[],'cycles':[],'checks':{}}
def pump(seconds=.065):
    until=time.monotonic()+seconds
    while time.monotonic()<until:app.update();time.sleep(.004)
def move(x,y):
    assert kbd.xtst.XTestFakeMotionEvent(kbd.display,-1,int(x),int(y),0);kbd.x11.XSync(kbd.display,0);pump(.025)
def mouse(down):
    assert kbd.xtst.XTestFakeButtonEvent(kbd.display,1,int(down),0);kbd.x11.XSync(kbd.display,0)
def center(w):
    x,y,r,b=bounds(w);return (x+r)//2,(y+b)//2
def click(w):
    move(*center(w));assert app.winfo_containing(*center(w))==w,("not hit",str(w),center(w))
    mouse(True);mouse(False);pump(.08)
def force(w):
    reveal(app,w);w.focus_force();pump();assert app.focus_get()==w
def shot(name,w=None):
    app.update();img=ImageGrab.grab(xdisplay=os.environ['DISPLAY'])
    if w is not None:img=img.crop(bounds(w))
    img.save(args.out/(name+'.png'));return img
def name(w):
    var=str(w.cget('textvariable')) if 'textvariable' in w.keys() else str(w.cget('variable')) if 'variable' in w.keys() else ''
    varname=next((k for k,v in app._media_pref_vars.items() if str(v)==var),None)
    caption=str(w.cget('text')) if 'text' in w.keys() else ''
    if varname:return varname+(' · '+caption if caption else '')
    if caption:return caption
    if var:
        try:return str(w.getvar(var))
        except tk.TclError:pass
    return str(w)
def in_panel(w):
    return w is not None and (w==panel or panel in tuple(ancestors(w)))
def horizontal(w):
    l,_,r,_=bounds(w)
    return all(bounds(a)[0]<=l<=r<=bounds(a)[2] for a in ancestors(w))
def physical(w):
    if not w.winfo_ismapped():return False
    l,t,r,b=bounds(w)
    if r-l<8 or b-t<8:return False
    return all(app.winfo_containing(x,y)==w for x,y in (((l+r)//2,(t+b)//2),(l+3,(t+b)//2),(r-4,(t+b)//2),((l+r)//2,t+3),((l+r)//2,b-4)))
def geom(w):
    return dict(name=name(w),type=w.winfo_class(),mapped=bool(w.winfo_ismapped()),bounds=bounds(w),allocated=[w.winfo_width(),w.winfo_height()],requested=[w.winfo_reqwidth(),w.winfo_reqheight()],horizontalFit=horizontal(w),state=str(w.cget('state')) if 'state' in w.keys() else '',fullHit=physical(w))
try:
    pump(.18)
    panel=app._advanced_panel
    out['initialVariableNames']={k:str(v) for k,v in app._media_pref_vars.items()}
    out['initialPreferenceValues']={k:v.get() for k,v in app._media_pref_vars.items()}
    out['checks']['physicalScreenFit']=bounds(app)[2]<=app.winfo_screenwidth() and bounds(app)[3]<=app.winfo_screenheight()
    toggle=next(w for w in walk(app) if isinstance(w,tk.Button) and str(w.cget('textvariable'))==str(app._advanced_toggle_var))
    canvas=next(a for a in ancestors(toggle) if isinstance(a,tk.Canvas))
    force(toggle);baseline=geom(toggle)
    shot('01-closed')
    # Real mouse press feedback and geometry of the disclosure.
    pointer_out=(app.winfo_rootx()+app.winfo_width()+3,app.winfo_rooty()+app.winfo_height()+3)
    move(*pointer_out);normal=shot('title-normal',toggle)
    move(*center(toggle));hover=shot('title-hover',toggle)
    mouse(True);pump(.025);pressed=shot('title-pressed',toggle)
    mouse(False);pump(.13)
    out['title']={'before':baseline,'opened':geom(toggle)}
    out['checks']['titleWidthStableOnOpen']=out['title']['before']['allocated'][0]==out['title']['opened']['allocated'][0]
    def diff(a,b):return sum(ImageChops.difference(a.convert('RGB'),b.convert('RGB')).convert('L').histogram()[1:])
    out['title']['hoverPixels']=diff(normal,hover);out['title']['pressPixels']=diff(hover,pressed)
    out['checks']['titleHoverPressDistinct']=min(out['title']['hoverPixels'],out['title']['pressPixels'])>0
    assert panel.winfo_viewable(), 'advanced did not open'
    shot('02-open-top')
    controls=[w for w in walk(panel) if isinstance(w,(tk.Button,tk.Entry,tk.Checkbutton,ttk.Combobox))]
    labels=[w for w in walk(panel) if isinstance(w,tk.Label)]
    for w in controls:
        reveal(app,w);pump(.025)
        entry=geom(w);out['controls'].append(entry)
        landmark = {"segmentEnd":"06-time-fields","subtitleLanguages":"07-language-fields",
                    "自我推广":"08-check-fields","aria2c 多连接加速（yt-dlp 仍负责解析）":"09-disabled-check",
                    "管理 Providers":"10-feature-entry","恢复默认":"11-settings-actions"}
        if entry['name'] in landmark:
            shot(landmark[entry['name']])
        if not entry['fullHit'] or not entry['horizontalFit'] or not entry['mapped']:
            # Real viewport, including any clipping or obscured fields.
            safe=str(len(out['controls'])).zfill(2);shot('control-clipped-'+safe)
    for w in labels:
        reveal(app,w);pump(.02);entry=geom(w)
        viewport=canvas.winfo_height();region=canvas.bbox("all")
        h=w.winfo_height();line=tkfont.Font(master=app,font=w.cget("font")).metrics("linespace")
        hits=[]
        for offset in (min(h-1,line//2),max(0,h-line//2-1)):
            content_y=canvas.canvasy(w.winfo_rooty()+offset-canvas.winfo_rooty())
            canvas.yview_moveto((content_y-viewport/2-region[1])/(region[3]-region[1]))
            pump(.02)
            hits.append(app.winfo_containing(w.winfo_rootx()+w.winfo_width()//2,w.winfo_rooty()+offset)==w)
        entry['firstLastLinesReachable']=all(hits)
        if not entry['horizontalFit'] or entry['allocated'][0]<entry['requested'][0]:
            entry['ancestry']=[dict(path=str(a),bounds=bounds(a),request=[a.winfo_reqwidth(),a.winfo_reqheight()],pack=str(a.pack_info()) if a.winfo_manager()=="pack" else "",adaptivePair=bool(getattr(a,"_galaxy_advanced_pair",False))) for a in ancestors(w)]
            entry['wraplength']=str(w.cget("wraplength"))
            shot("label-clipped-"+str(len(out["labels"])+1))
        out['labels'].append(entry)
    # Evaluate actual full geometry not only Tk mapped: labels or controls
    # can extend into sibling columns or be truncated inside their frame.
    out['checks']['allControlsHorizontallyFit']=all(r['horizontalFit'] and r['mapped'] and r['allocated'][0]>=r['requested'][0] for r in out['controls'])
    out['checks']['allControlsFullyHit']=all(r['fullHit'] for r in out['controls'])
    out['checks']['allLabelsHorizontallyFit']=all(r['horizontalFit'] and r['mapped'] and r['allocated'][0]>=r['requested'][0] and r['allocated'][1]>=r['requested'][1] and r['firstLastLinesReachable'] for r in out['labels'])
    # Real Tab into the expanded controls; capture physically clipped focus
    # even when Tab itself reaches the hidden/clipped widget.
    force(toggle)
    visited=[]
    for _ in range(80):
        kbd.press('Tab');pump(.04);w=app.focus_get()
        if not in_panel(w):
            if visited:break
            # Summary labels may not have a focus stop.
            continue
        if w in visited:break
        visited.append(w);entry=geom(w);out['cycles'].append(entry)
        if not entry['fullHit'] or not entry['horizontalFit']:
            shot('tab-clipped-'+str(len(visited)).zfill(2))
    expected={w for w in controls if str(w.cget('state'))!='disabled'}
    out['checks']['tabAllEnabledAdvanced']=expected.issubset(set(visited))
    out['checks']['tabAllFocusVisible']=all(r['fullHit'] and r['horizontalFit'] for r in out['cycles'])
    out['missedEnabledNames']=[name(w) for w in expected if w not in visited]
    out['disabledFocusStops']=[name(w) for w in visited if str(w.cget('state'))=='disabled']
    out['checks']['tabSkipsDisabled']=not out['disabledFocusStops']
    # Traverse backwards from the last real reachable focus stop without
    # invoking any of the feature entry actions.
    if visited:
        force(visited[-1]);reverse=[visited[-1]]
        kbd.key('Shift_L',True)
        try:
            for _ in range(80):
                kbd.press('Tab');pump(.04);w=app.focus_get()
                if not in_panel(w) or w in reverse:break
                reverse.append(w)
        finally:
            kbd.key('Shift_L',False);kbd.x11.XSync(kbd.display,0)
        out['reverseCycle']=[name(w) for w in reverse]
        out['checks']['reverseTabAllEnabled']=expected.issubset(set(reverse))
        out['checks']['reverseTabSkipsDisabled']=all(str(w.cget('state'))!='disabled' for w in reverse)
    else:
        out['checks']['reverseTabAllEnabled']=False
        out['checks']['reverseTabSkipsDisabled']=False
    # Verify the previously inaccessible second field by a real hit-tested
    # native click and synthetic digits, without invoking any save action.
    end_field=next(w for w in controls if isinstance(w,tk.Entry) and str(w.cget('textvariable'))==str(app._media_pref_vars['segmentEnd']))
    reveal(app,end_field);pump()
    if physical(end_field):
        click(end_field);kbd.press('2');pump(.05)
        out['checks']['segmentEndRealTyping']=app._media_pref_vars['segmentEnd'].get()=='2'
    else:
        out['checks']['segmentEndRealTyping']=False
    # Choose one field (no real save) to determine whether mouse-collapse
    # leaves focus on an unmapped descendant. Real keyboard text is synthetic.
    field=next(w for w in controls if isinstance(w,tk.Entry) and str(w.cget('textvariable'))==str(app._media_pref_vars['segmentStart']))
    reveal(app,field);pump()
    if physical(field):
        click(field);kbd.press('1');pump(.05);out['syntheticFieldTyped']=app._media_pref_vars['segmentStart'].get()
    else:
        # Focus using real Tab path if field has no mouse access: no typing.
        force(field);out['syntheticFieldTyped']="not typed: no full mouse target"
    assert app.focus_get()==field,(app.focus_get(),field)
    # Real geometry change, then stationary screenshots once settled. Never
    # animate a layout or focus a different control just to pass the check.
    orig_geometry=app.geometry()
    before_value=app._media_pref_vars['segmentStart'].get()
    expanded_geometry="1020x720+10+10" if app.winfo_width()>1100 else ("1366x900+10+10" if app.winfo_screenwidth()>1366 else "640x600+0+0")
    app.geometry(expanded_geometry);pump(.30)
    focused_after_resize=app.focus_get() is field
    first_layout=[bounds(w) for w in controls]
    pump(.25)
    out['checks']['resizeSettlesWithoutReflowLoop']=first_layout==[bounds(w) for w in controls]
    out['resizeFocusVisible']=physical(field)
    out['checks']['resizeKeepsFocusPhysicallyReachable']=out['resizeFocusVisible']
    out['checks']['resizeRetainsInputFocusAndValue']=focused_after_resize and app._media_pref_vars['segmentStart'].get()==before_value
    shot('resize-open')
    app.geometry(orig_geometry);pump(.30)
    out['checks']['resizeBackRetainsFocus']=app.focus_get() is field
    out['checks']['resizeBackRetainsValue']=app._media_pref_vars['segmentStart'].get()==before_value
    reveal(app,toggle);pump(.05);shot('03-before-collapse')
    out['beforeCollapseFocus']=str(app.tk.call('focus'))
    click(toggle);pump(.12)
    out['title']['closedAgain']=geom(toggle);out['afterCollapseFocus']=str(app.tk.call('focus'))
    owner=app.focus_get();out['checks']['collapseKeepsVisibleFocus']=owner is not None and bool(owner.winfo_viewable()) and not in_panel(owner)
    out['checks']['sameTitleAfterCycle']=out['title']['before']['name']==out['title']['closedAgain']['name']
    out['checks']['sameGeometryAfterCycle']=out['title']['before']['bounds']==out['title']['closedAgain']['bounds']
    # A hidden field must not continue accepting real keyboard input. Only
    # synthetic values in the isolated runtime are changed, never saved.
    hidden_before=app._media_pref_vars['segmentStart'].get()
    kbd.press('2');pump(.05)
    out['hiddenFieldAfterCollapse']=[hidden_before,app._media_pref_vars['segmentStart'].get()]
    out['checks']['hiddenFieldCannotReceiveInput']=out['hiddenFieldAfterCollapse'][0]==out['hiddenFieldAfterCollapse'][1]
    shot('04-after-collapse')
    kbd.press('Tab');pump(.09);owner=app.focus_get()
    out['afterCollapsedTab']=str(owner)
    out['checks']['collapsedTabTargetReachable']=owner is not None and bool(owner.winfo_viewable()) and not in_panel(owner)
    # One genuine keyboard disclosure cycle, no other action.
    force(toggle);kbd.press('space');pump(.24);out['checks']['keyboardOpen']=bool(panel.winfo_ismapped())
    out['checks']['reopenRetainsFieldValue']=app._media_pref_vars['segmentStart'].get()==before_value
    out['checks']['sameLiveVariablesAfterReflow']={k:str(v) for k,v in app._media_pref_vars.items()}==out['initialVariableNames']
    kbd.press('space');pump(.24);out['checks']['keyboardClose']=not bool(panel.winfo_ismapped())
    shot('05-keyboard-close')
finally:
    out['errors']=errors;(args.out/'audit.json').write_text(json.dumps(out,ensure_ascii=False,indent=2))
    kbd.close();app.destroy();tmp.cleanup()
print(json.dumps(out["checks"],ensure_ascii=False),flush=True)
if not all(out["checks"].values()) or out["errors"]:
    sys.exit(1)
