"""Root shell physical X11 screen audit, empty synthetic pause-only queue, no real operations."""
from __future__ import annotations
import argparse,ctypes,json,os,runpy,sys,tempfile,time,tkinter as tk
from pathlib import Path
from tkinter import ttk
import tkinter.font as tkfont
from PIL import ImageGrab
SRC=Path(__file__).resolve().parents[1];sys.path[:0]=[str(SRC/"scripts"),str(SRC/"local-engine")]
from native_test_runtime import isolated_runtime
p=argparse.ArgumentParser();p.add_argument('--out',type=Path,required=True);p.add_argument('--theme',required=True);p.add_argument('--scale',type=float,required=True);p.add_argument('--reduced',required=True)
args=p.parse_args();args.out.mkdir(parents=True,exist_ok=True)
tmp=tempfile.TemporaryDirectory();os.environ.update(isolated_runtime(Path(tmp.name)/'runtime'));os.environ['GALAXY_REDUCE_MOTION']=args.reduced
from desktop_appearance import save_mode
save_mode(args.theme)
orig=tk.Tk.__init__
def scaled(w,*a,**k):orig(w,*a,**k);w.tk.call('tk','scaling',args.scale)
tk.Tk.__init__=scaled
import entrypoint
from job_queue import QueuedMediaJob
from types import SimpleNamespace
ref=runpy.run_path(str(SRC/'scripts/test-native-visual-quality.py'));bounds,ancestors,reveal,walk=map(ref.get,('bounds','ancestors','reveal','descendants'))
Keyboard=runpy.run_path(str(SRC/'scripts/test-native-dialog-accessibility.py'))['Keyboard'];kbd=Keyboard()
kbd.xtst.XTestFakeMotionEvent.argtypes=[ctypes.c_void_p,ctypes.c_int,ctypes.c_int,ctypes.c_int,ctypes.c_ulong];kbd.xtst.XTestFakeButtonEvent.argtypes=[ctypes.c_void_p,ctypes.c_uint,ctypes.c_int,ctypes.c_ulong]
app=entrypoint.engine.EngineWindow(None)
errors=[];app.report_callback_exception=lambda *e:errors.append(str(e[1]));app.tk.createcommand('bgerror',lambda s:errors.append(str(s)))
out={'theme':args.theme,'scale':args.scale,'reduced':args.reduced,'screen':[app.winfo_screenwidth(),app.winfo_screenheight()],'checks':{},'surfaces':{},'controls':{},'traversals':{}}
SW,SH=out['screen']
def pump(seconds=.065):
    until=time.monotonic()+seconds
    while time.monotonic()<until:app.update();time.sleep(.004)
def name(w):
    if "text" in w.keys() and str(w.cget("text")):return str(w.cget("text"))
    if "textvariable" in w.keys() and str(w.cget("textvariable")):
        try:return str(w.getvar(w.cget("textvariable")))
        except tk.TclError:pass
    return str(w)
def on_screen(w):
    x,y,r,b=bounds(w)
    return 0<=x<r<=SW and 0<=y<b<=SH
def horizontal(w):
    l,_,r,_=bounds(w)
    return all(bounds(a)[0]<=l<=r<=bounds(a)[2] for a in ancestors(w))
def full_hit(w):
    if not w.winfo_ismapped() or not on_screen(w):return False
    l,t,r,b=bounds(w)
    if r-l<7 or b-t<7:return False
    return all(app.winfo_containing(x,y)==w for x,y in (((l+r)//2,(t+b)//2),(l+3,(t+b)//2),(r-4,(t+b)//2),((l+r)//2,t+3),((l+r)//2,b-4)))
def info(w):
    row = dict(name=name(w),type=w.winfo_class(),bounds=bounds(w),allocated=[w.winfo_width(),w.winfo_height()],requested=[w.winfo_reqwidth(),w.winfo_reqheight()],mapped=bool(w.winfo_ismapped()),onPhysicalScreen=on_screen(w),horizontalFit=horizontal(w),fullHit=full_hit(w),state=str(w.cget('state')) if 'state' in w.keys() else '')
    if isinstance(w,ttk.Combobox):
        # Native combo width is a desired character capacity, not a required
        # allocation. Measure the real rendered text element and actual value.
        font=tkfont.Font(master=app,font=w.cget('font') or ttk.Style(app).lookup(w.cget('style') or 'TCombobox','font'))
        spans=[x for x in range(w.winfo_width()) if 'textarea' in str(w.identify(x,w.winfo_height()//2)).lower()]
        row.update(valueText=str(w.get()),valueTextPixels=font.measure(w.get()),
                   textAreaPixels=len(spans),valueFits=bool(spans) and font.measure(w.get())<=len(spans))
    return row
def shot(n):
    app.update();ImageGrab.grab(xdisplay=os.environ['DISPLAY']).save(args.out/(n+'.png'))
def click_at(x,y,button=1):
    assert 0<=x<SW and 0<=y<SH,(x,y)
    kbd.xtst.XTestFakeMotionEvent(kbd.display,-1,x,y,0)
    kbd.xtst.XTestFakeButtonEvent(kbd.display,button,1,0)
    kbd.xtst.XTestFakeButtonEvent(kbd.display,button,0,0)
    kbd.x11.XSync(kbd.display,0);pump(.12)
def click(w):
    assert full_hit(w),(name(w),bounds(w))
    l,t,r,b=bounds(w);click_at((l+r)//2,(t+b)//2)
def scroll_check(bar,canvas):
    if not bar.winfo_ismapped():return True
    if not full_hit(bar):return False
    canvas.yview_moveto(0);pump()
    previous=canvas.yview()
    x=bar.winfo_width()//2
    arrows=[y for y in range(bar.winfo_height()) if 'downarrow' in str(bar.identify(x,y)).lower()]
    if not arrows:return False
    # Actual pointer clicks the real scrollbar arrow; keyboard Page Down/Up
    # uses the actual scroll surface, never the underlying task operations.
    click_at(bar.winfo_rootx()+x,bar.winfo_rooty()+arrows[len(arrows)//2])
    scrolled=canvas.yview()[0]>previous[0]
    canvas.yview_moveto(0);pump();focus(canvas)
    kbd.press('Next');pump(.12)
    page=canvas.yview()[0]>previous[0]
    kbd.press('Prior');pump(.12)
    return scrolled and page and canvas.yview()[0]==previous[0]
def focus(w):
    w.focus_force();pump();assert app.focus_get()==w
def chord(mod,key):
    kbd.key(mod,True);kbd.press(key);kbd.key(mod,False);kbd.x11.XSync(kbd.display,0)
def popup_check(combo,tag):
    reveal(app,combo);focus(combo)
    old=combo.get()
    chord('Alt_L','Down');pump(.12)
    # Inspect the native dropdown geometry without choosing any value.
    path=app.tk.call('ttk::combobox::PopdownWindow',str(combo))
    state=bool(int(app.tk.call('winfo','ismapped',path)))
    x,y,w,h=(int(app.tk.call('winfo',k,path)) for k in ('rootx','rooty','width','height'))
    out.setdefault('popups',{})[tag]={'mapped':state,'bounds':[x,y,x+w,y+h],'selectedUnchanged':old}
    out['checks'][tag+'PopupFits']=state and x>=0 and y>=0 and x+w<=SW and y+h<=SH
    if state:shot(tag+'-popup')
    kbd.press('Escape');pump(.12)
    out['checks'][tag+'EscapeRestores']=not bool(int(app.tk.call('winfo','ismapped',path))) and app.focus_get()==combo and combo.get()==old

try:
    pump(.22)
    main=app._compact_workbench_main;queue=app._compact_workbench_queue;switch=app._compact_workbench_switch;body=main.master
    nav=next(a for a in ancestors(app._settings_button) if isinstance(a,tk.Canvas)).master
    nav_canvas=next(c for c in nav.winfo_children() if isinstance(c,tk.Canvas))
    main_canvas=next(c for c in main.winfo_children() if isinstance(c,tk.Canvas));queue_canvas=next(c for c in queue.winfo_children() if isinstance(c,tk.Canvas))
    footer=switch.master
    out['root']=info(app);out['root']['minsize']=list(app.minsize())
    out['root']['bodyGrid']=[list(body.grid_bbox(i,0)) for i in range(3)]
    out['checks']['windowFitsPhysicalScreen']=on_screen(app)
    out['checks']['minimumDoesNotExceedPhysicalScreen']=all(a<=b for a,b in zip(app.minsize(),(SW,SH)))
    def record_view(view):
        elems={'nav':nav,'navCanvas':nav_canvas,'body':body,'workspace':main,'workspaceCanvas':main_canvas,'queue':queue,'queueCanvas':queue_canvas,'footer':footer,'switch':switch}
        for prefix,shell in (('nav',nav),('workspace',main),('queue',queue)):
            bar=next(w for w in shell.winfo_children() if isinstance(w,ttk.Scrollbar));elems[prefix+'Scrollbar']=bar
        out['surfaces'][view]={k:info(w) for k,w in elems.items()}
        mapped=[r for r in out['surfaces'][view].values() if r['mapped']]
        out['checks'][view+'SurfacesInsideDisplay']=all(r['onPhysicalScreen'] and r['horizontalFit'] for r in mapped)
        scrolled=[]
        for prefix,canvas in (('nav',nav_canvas),('workspace',main_canvas),('queue',queue_canvas)):
            bar=elems[prefix+'Scrollbar']
            if bar.winfo_ismapped():
                scrolled.append({'pane':prefix,'passed':scroll_check(bar,canvas)})
        out.setdefault('scrolling',{})[view]=scrolled
        out['checks'][view+'ScrollbarsRespondToPointerAndKeyboard']=all(r['passed'] for r in scrolled)
        targets=[w for w in walk(app) if isinstance(w,(tk.Button,tk.Entry,ttk.Combobox,tk.Checkbutton,ttk.Checkbutton)) and w.winfo_viewable()]
        # Reveal via the owning real canvas and verify actual physical hit
        # targets. No action except changing the compact work pane is invoked.
        rows=[]
        for i,w in enumerate(targets):
            reveal(app,w);pump(.02)
            rows.append(info(w))
            if not rows[-1]['fullHit'] or not rows[-1].get('valueFits',rows[-1]['allocated'][0]>=44 if rows[-1]['type']=='Entry' else rows[-1]['allocated'][0]>=rows[-1]['requested'][0]):
                shot(view+'-control-clipped-'+str(i+1).zfill(2))
        out['controls'][view]=rows
        out['checks'][view+'AllMappedControlsPhysicallyHit']=all(r['fullHit'] for r in rows)
        out['checks'][view+'AllMappedControlsWidthFit']=all(
            r.get('valueFits',r['allocated'][0]>=44 if r['type']=='Entry' else r['allocated'][0]>=r['requested'][0]) for r in rows)
        # Audit visible static header, count, and queue component labels.
        label_rows=[]
        for w in walk(app):
            if isinstance(w,tk.Label) and w.winfo_viewable() and name(w).strip():
                reveal(app,w);pump(.017);label_rows.append(info(w))
        out.setdefault('labels',{})[view]=label_rows
        # Tk's wrapped Label border rounding can differ by one pixel
        # (including the unchanged, fully readable desktop empty-queue label).
        # Require all ancestors and tolerate only this static-label rounding.
        out['checks'][view+'StaticLabelsFitHorizontally']=all(
            r['horizontalFit'] and r['allocated'][0]+1>=r['requested'][0] for r in label_rows)
        # Real keyboard traversal (native focus reveal).
        expected=[w for w in targets if str(w.cget('state'))!='disabled']
        first=app._settings_button
        for direction in ('Forward','Reverse'):
            reveal(app,first);focus(first)
            seen=set();sequence=[]
            for _ in range(110):
                w=app.focus_get()
                if w is None or w in seen:break
                seen.add(w)
                if w in targets:sequence.append(info(w))
                if direction=='Forward':kbd.press('Tab')
                else:chord('Shift_L','Tab')
                pump(.045)
            out['traversals'][view+direction]=sequence
            out['checks'][view+direction+'AllEnabledTabReached']=set(expected).issubset(seen)
            out['checks'][view+direction+'AllTabPhysicallyVisible']=all(r['fullHit'] for r in sequence)
            out['checks'][view+direction+'TabSkipsDisabled']=all(r['state']!='disabled' for r in sequence)
    shot('01-initial')
    out['checks']['workspaceSwitchPhysicallyVisible']=not switch.winfo_ismapped() or full_hit(switch)
    record_view('workspace')
    for combo,tag in ((app._galaxy_login_combo,'mode'),(app._quick_profile_combo,'profile')):
        popup_check(combo,tag)
    # A real user types a local synthetic string without submitting. Never
    # paste, press Enter, select credentials, or invoke an engine command.
    entry=app._quick_url_entry
    reveal(app,entry)
    if full_hit(entry):
        click(entry)
        for c in 'localfixture':kbd.press(c);pump(.01)
    out['checks']['SyntheticInputRetainedBeforeSwitch']=entry.get()=='localfixture'
    if switch.winfo_ismapped():
        # Three artificial local queue rows, paused before registration; no
        # actual transfer, source URL, or provider endpoint.
        app.queue_paused=True
        with app._queue_lock:
            app.pending_jobs.extend(QueuedMediaJob(k,SimpleNamespace(source_url="",video_quality="best"),"合成任务 "+k,"") for k in "ABC")
        app._galaxy_transfer_presentation.sync_queue_status();pump(.12)
        if full_hit(switch):
            click(switch);out['checks']['mouseSwitchQueue']=queue.winfo_ismapped() and not main.winfo_ismapped()
        else:
            out['checks']['mouseSwitchQueue']=False;focus(switch);kbd.press('space');pump(.12)
        assert queue.winfo_ismapped(), 'could not show queue for audit'
        out['checks']['HiddenEntryFocusCleared']=app.focus_get()!=entry and not entry.winfo_ismapped()
        kbd.press('z');pump(.045)
        out['checks']['HiddenEntryIgnoresInput']=entry.get()=='localfixture'
        shot('02-queue')
        out['checks']['queueSwitchPhysicallyVisible']=full_hit(switch)
        record_view('queue')
        focus(switch);kbd.press('space');pump(.12)
        out['checks']['keyboardSwitchWorkspace']=main.winfo_ismapped() and not queue.winfo_ismapped()
        out['checks']['switchFocusRetained']=app.focus_get()==switch
        out['checks']['ReturnedEntryPreservesInput']=entry.get()=='localfixture'
        out['checks']['FooterRetainedWidth']=out['surfaces']['workspace']['switch']['allocated'][0]==switch.winfo_width()
        shot('03-returned')
        out['checks']['syntheticQueueStillPaused']=app.queue_paused and len(app.pending_jobs)==3 and all(not row.job.source_url for row in app.pending_jobs)
finally:
    out['errors']=errors;(args.out/'audit.json').write_text(json.dumps(out,ensure_ascii=False,indent=2));kbd.close();app.destroy();tmp.cleanup()
print(out['checks'],flush=True)
failed=[k for k,v in out['checks'].items() if not v]
if errors or failed:raise AssertionError({'failed':failed,'tkErrors':errors})

