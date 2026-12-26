"""Actual Tk/XTest diagnostic log layout and actions on owned, isolated data.

No external media, user logs, credentials or file manager are accessed. The
one controlled handoff adapter records the actual Open Folder target. The
clear confirmation is a real native Tk message box, clicked through XTest.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import os
from pathlib import Path
import runpy
import sys
import tempfile
import time
import tkinter as tk
from tkinter import font as tkfont, ttk
from unittest.mock import patch

from PIL import ImageGrab
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'local-engine'))
sys.path.insert(0,str(ROOT/'scripts'))
from native_test_runtime import isolated_runtime

BUTTONS=('清空日志','打开日志目录','刷新','复制当前视图')
PRIVATE_MARKERS=('OWNED-PASSWORD','OWNED-QUERY','OWNED-FRAGMENT','OWNED-COOKIE')


def main(args):
    out=args.screens.resolve();out.mkdir(parents=True,exist_ok=False)
    with tempfile.TemporaryDirectory(prefix='owned-diagnostic-',dir=out.parent) as temporary:
        os.environ.update(isolated_runtime(Path(temporary)/'runtime'))
        from desktop_appearance import save_mode, read_mode
        if args.theme=='light':save_mode('light')
        assert read_mode()==args.theme
        original=tk.Tk.__init__
        def scaled(widget,*a,**kw):
            original(widget,*a,**kw);widget.tk.call('tk','scaling',args.tk_scale)
        tk.Tk.__init__=scaled
        import entrypoint
        import desktop_ui as ui
        import desktop_runtime
        from desktop_design_tokens import COLOR
        from workspace_policy import load_workspace_preferences, save_workspace_preferences
        from runtime_health import append_diagnostic_event, diagnostic_log_path, load_diagnostic_log
        actual=runpy.run_path(str(ROOT/'scripts/test-native-media-cleanup-batch-ui.py'))
        Pointer,descendants,bounds,fully_visible=(actual[k] for k in ('Pointer','descendants','bounds','fully_visible'))
        pointer=Pointer()
        engine=entrypoint.engine
        app=engine.EngineWindow(None)
        app.geometry(('1020x720' if args.tk_scale>2 else '1366x900')+'+10+10')
        errors=[];app.report_callback_exception=lambda *exc:errors.append(str(exc[1]))
        app.tk.createcommand('bgerror',lambda value:errors.append(str(value)))
        def settle(seconds=.15):
            end=time.monotonic()+seconds
            while time.monotonic()<end:app.update();time.sleep(.01)
        def shot(w,name):
            settle();ImageGrab.grab(xdisplay=os.environ['DISPLAY'],bbox=bounds(w)).save(out/(name+'.png'))
        def click(w):
            w.focus_force();settle(.06);pointer.click(w);settle(.17)
        def button(parent,label):
            return next(w for w in descendants(parent) if isinstance(w,tk.Button) and w.cget('text')==label)
        def data(w):
            return {'text':str(w.cget('text')) if 'text' in w.keys() else '',
                    'bounds':bounds(w),'width':w.winfo_width(),'height':w.winfo_height(),
                    'requestWidth':w.winfo_reqwidth(),'requestHeight':w.winfo_reqheight(),
                    'mapped':bool(w.winfo_ismapped()),'hit':fully_visible(w,w.winfo_toplevel())}
        def contrast(a,b):
            def lum(c):
                v=[i/65535 for i in app.winfo_rgb(c)]
                v=[i/12.92 if i<=.04045 else ((i+.055)/1.055)**2.4 for i in v]
                return sum(x*y for x,y in zip(v,(.2126,.7152,.0722)))
            lo,hi=sorted((lum(a),lum(b)));return (hi+.05)/(lo+.05)
        def text_value(text):
            return text.get('1.0','end-1c')
        def raw_click(x,y):
            assert pointer.xtst.XTestFakeMotionEvent(pointer.d,-1,int(x),int(y),0)
            assert pointer.xtst.XTestFakeButtonEvent(pointer.d,1,1,0)
            assert pointer.xtst.XTestFakeButtonEvent(pointer.d,1,0,0)
            pointer.x11.XSync(pointer.d,0)
        def tcl_children(path):
            for child in app.tk.splitlist(app.tk.call('winfo','children',path)):
                yield child
                yield from tcl_children(child)
        def tcl_bounds(path):
            x=int(app.tk.call('winfo','rootx',path));y=int(app.tk.call('winfo','rooty',path))
            return x,y,x+int(app.tk.call('winfo','width',path)),y+int(app.tk.call('winfo','height',path))
        def confirm(real_button,choice):
            evidence={'choice':choice,'hit':False,'text':''};deadline=time.monotonic()+4
            def find_dialog():
                try:
                    matches=[w for w in tcl_children('.') if str(w).endswith('.'+choice)
                             and int(app.tk.call('winfo','viewable',w))]
                    if matches:
                        target=matches[0];top=app.tk.call('winfo','toplevel',target)
                        b=tcl_bounds(target);x=(b[0]+b[2])//2;y=(b[1]+b[3])//2
                        actual_hit=str(app.tk.call('winfo','containing',x,y))==str(target)
                        evidence.update(hit=actual_hit,text=str(app.tk.call(target,'cget','-text')),bounds=b)
                        ImageGrab.grab(xdisplay=os.environ['DISPLAY'],bbox=tcl_bounds(top)).save(out/('confirm-'+choice+'.png'))
                        if actual_hit:raw_click(x,y);return
                except tk.TclError:
                    pass
                if time.monotonic()<deadline:app.after(25,find_dialog)
                else:pointer.key('Escape')
            app.after(35,find_dialog)
            click(real_button)
            return evidence
        report={'theme':args.theme,'tkScale':float(app.tk.call('tk','scaling')),
                'compact':args.compact,'checks':{},'metrics':{},'errors':errors,'screens':[]}
        checks=report['checks'];metrics=report['metrics']
        try:
            settle()
            prefs=save_workspace_preferences(engine,{**load_workspace_preferences(engine),'diagnosticLogEnabled':True})
            assert prefs['diagnosticLogEnabled']
            log=diagnostic_log_path(engine);assert log.resolve().is_relative_to(Path(temporary).resolve())
            # Only test-owned data enters the actual redacting logger.
            assert append_diagnostic_event(engine,'INFO','fixture-alpha',
                'https://owned:OWNED-PASSWORD@fixture.invalid/alpha?token=OWNED-QUERY#OWNED-FRAGMENT cookie=OWNED-COOKIE '+ 'X'*300)
            for i in range(45):
                assert append_diagnostic_event(engine,'INFO',f'fixture-beta-{i:02d}','Owned diagnostic event')
            original_bytes=log.read_bytes()
            checks['selfOwnedRedacted']=all(x.encode() not in original_bytes for x in PRIVATE_MARKERS) and b'https://fixture.invalid/alpha' in original_bytes
            sentinel=engine.default_download_dir()/'owned-keep.txt';sentinel.parent.mkdir(parents=True,exist_ok=True);sentinel.write_text('do not clear',encoding='utf8')
            sentinel_hash=hashlib.sha256(sentinel.read_bytes()).hexdigest()
            generic_style=ttk.Style(app)
            generic_before={name:(generic_style.lookup(name,'background'),generic_style.lookup(name,'troughcolor'))
                            for name in ('Vertical.TScrollbar','Horizontal.TScrollbar')}
            click(app._diagnostic_log_button)
            dialog=app._diagnostic_log_window
            dialog.geometry(('720x460' if args.compact else '920x590')+'+30+30')
            dialog.lift();dialog.focus_force();settle(.24)
            text=next(w for w in descendants(dialog) if isinstance(w,tk.Text))
            entry=next(w for w in descendants(dialog) if isinstance(w,tk.Entry))
            controls={label:button(dialog,label) for label in BUTTONS}
            metrics['dialog']={'width':dialog.winfo_width(),'height':dialog.winfo_height()}
            metrics['text']=data(text);metrics['filter']=data(entry)
            metrics['buttons']={label:data(w) for label,w in controls.items()}
            checks['allFooterTargets']=all(v['mapped'] and v['hit'] and v['height']>=44 and v['width']>=44
                and v['height']>=v['requestHeight']-2 and v['width']>=v['requestWidth']-2 for v in metrics['buttons'].values())
            checks['textUsefulHeight']=text.winfo_height()>=45 and text.winfo_width()>=200
            checks['noFooterOverlap']=all(bounds(text)[3]<=bounds(w)[1] and bounds(w)[3]<=bounds(dialog)[3]
                for w in controls.values() if w.winfo_ismapped())
            checks['filterReachable']=fully_visible(entry,dialog)
            # Measure actual themed scrolling controls and their rendered
            # pixels; don't infer accessibility from a style name alone.
            scrolls=[w for w in descendants(dialog) if isinstance(w,ttk.Scrollbar)]
            style=ttk.Style(app);scroll_metrics=[]
            generic_after={name:(style.lookup(name,'background'),style.lookup(name,'troughcolor'))
                           for name in generic_before}
            checks['scopedStylesOnly']=generic_before==generic_after
            metrics['genericScrollbarStyles']={'before':generic_before,'after':generic_after}
            for w in scrolls:
                base=str(w.cget('style')) or (str(w.cget('orient')).title()+'.TScrollbar')
                bg=style.lookup(base,'background');trough=style.lookup(base,'troughcolor')
                image=ImageGrab.grab(xdisplay=os.environ['DISPLAY'],bbox=bounds(w)).convert('RGB')
                expected=tuple(int(i/257) for i in app.winfo_rgb(COLOR['scroll_thumb']))
                pixels=image.get_flattened_data() if hasattr(image,'get_flattened_data') else image.getdata()
                pixel_fraction=sum(pixel==expected for pixel in pixels)/max(1,image.width*image.height)
                scroll_metrics.append({'orient':str(w.cget('orient')),'style':base,'bg':bg,'trough':trough,
                    'contrast':contrast(bg,trough) if bg and trough else 0,'themePixelFraction':pixel_fraction,'bounds':bounds(w)})
            metrics['scrollbars']=scroll_metrics
            checks['themedScrollbars']=len(scrolls)==2 and all(m['bg']==COLOR['scroll_thumb'] and m['contrast']>=3 and m['themePixelFraction']>.03 for m in scroll_metrics)
            shot(dialog,'initial')
            checks['actualLoadedRows']=len(text_value(text).strip().splitlines())==46
            resolved_font=tkfont.Font(root=app,font=text.cget('font'))
            metrics['logFont']={'family':resolved_font.actual('family'),'size':resolved_font.actual('size'),
                'fixedAscii':resolved_font.measure('iiiiiiii')==resolved_font.measure('WWWWWWWW')}
            checks['readableMonospace']=metrics['logFont']['size']>=10 and metrics['logFont']['fixedAscii']
            def move_scroll(orient):
                w=next(w for w in scrolls if str(w.cget('orient'))==orient)
                view=text.yview if orient=='vertical' else text.xview
                before=tuple(view());box=bounds(w)
                first=before[0]>0.001
                if orient=='vertical':
                    x=(box[0]+box[2])//2;y=box[1]+6 if first else box[3]-6
                else:
                    x=box[0]+6 if first else box[2]-6;y=(box[1]+box[3])//2
                hit=w.winfo_containing(x,y)==w
                if hit:raw_click(x,y);settle(.14)
                after=tuple(view())
                metrics.setdefault('scrollActions',{})[orient]={'before':before,'after':after,'hit':hit}
                return hit and (after[0]<before[0] if first else after[0]>before[0])
            checks['actualVerticalScroll']=move_scroll('vertical')
            # XTest text input uses actual focused entry, not a StringVar write.
            click(entry)
            for key in 'alpha':pointer.key(key);settle(.025)
            filtered=text_value(text)
            checks['realFilter']=entry.get()=='alpha' and len(filtered.strip().splitlines())==1 and 'fixture-alpha' in filtered and 'fixture-beta' not in filtered
            shot(dialog,'filtered')
            checks['actualHorizontalScroll']=move_scroll('horizontal')
            if checks['allFooterTargets']:
                click(controls['复制当前视图'])
                copied=dialog.clipboard_get()
                checks['realCopyFiltered']=copied==filtered and all(x not in copied for x in PRIVATE_MARKERS)
                # Open Directory is an actual button with an isolated,
                # observed handoff; do not start a real file explorer.
                opened=[]
                with patch.object(desktop_runtime.extras,'_open_path',side_effect=lambda p:opened.append(Path(p))):
                    click(controls['打开日志目录'])
                checks['actualDirectoryHandoff']=opened==[log.parent] and opened[0].resolve().is_relative_to(Path(temporary).resolve())
                metrics['directoryHandoffCount']=len(opened)
                click(entry)
                for _ in range(5):pointer.key('BackSpace');settle(.025)
                assert not entry.get()
                assert append_diagnostic_event(engine,'INFO','fixture-refresh','New self-authored entry')
                before=len(text_value(text).strip().splitlines())
                click(controls['刷新'])
                checks['realRefresh']=before==46 and len(text_value(text).strip().splitlines())==47 and 'fixture-refresh' in text_value(text)
                shot(dialog,'refreshed')
                before_clear=log.read_bytes()
                no=confirm(controls['清空日志'],'no')
                checks['realClearCancelled']=no['hit'] and log.read_bytes()==before_clear and len(load_diagnostic_log(engine))==47
                yes=confirm(controls['清空日志'],'yes')
                checks['realClearConfirmed']=yes['hit'] and not log.exists() and text_value(text)=='' and len(load_diagnostic_log(engine))==0
                metrics['confirmations']={'no':no,'yes':yes}
                checks['unrelatedDataPreserved']=sentinel.exists() and hashlib.sha256(sentinel.read_bytes()).hexdigest()==sentinel_hash and load_workspace_preferences(engine)['diagnosticLogEnabled']
                shot(dialog,'cleared')
                # Real resize of the same dialog must preserve all control
                # instances and a usable text area, without a hidden footer.
                resize_metrics=[]
                for size in ('720x460','920x590'):
                    dialog.geometry(size+'+30+30');settle(.22)
                    row={'geometry':size,'textHeight':text.winfo_height(),
                         'buttons':{label:data(w) for label,w in controls.items()}}
                    resize_metrics.append(row)
                metrics['resize']=resize_metrics
                checks['resizeRetainsAllTargets']=all(r['textHeight']>=45 and all(v['hit'] and v['height']>=44 and v['width']>=44 and v['height']>=v['requestHeight']-2 and v['width']>=v['requestWidth']-2 for v in r['buttons'].values()) for r in resize_metrics)
                # Real Escape followed by sidebar reopening retains dialog
                # identity cleanup and the empty owned log state.
                dialog.focus_force();settle(.08);pointer.key('Escape');settle(.16)
                if not dialog.winfo_exists():
                    click(app._diagnostic_log_button)
                    reopened=app._diagnostic_log_window
                    checks['reopenClean']=reopened is not dialog and bool(reopened.winfo_exists())
                    if checks['reopenClean']:
                        reopened.geometry(('720x460' if args.compact else '920x590')+'+30+30')
                        settle(.14);shot(reopened,'reopened');reopened.destroy();settle(.1)
                else:
                    checks['reopenClean']=False
            else:
                for key in ('realCopyFiltered','actualDirectoryHandoff','realRefresh','realClearCancelled','realClearConfirmed','unrelatedDataPreserved','resizeRetainsAllTargets','reopenClean'):
                    checks[key]=False
                metrics['notAttempted']='Footer controls were clipped; do not synthesize or click inaccessible actions.'
            checks['noCallbackErrors']=not errors
            report['screens']=sorted(p.name for p in out.glob('*.png'))
            report['result']='PASS' if all(checks.values()) else 'FAIL'
            (out/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf8')
            print(json.dumps(report,ensure_ascii=False),flush=True)
        finally:
            pointer.close()
            if app.winfo_exists():app.destroy()
        assert report['result']=='PASS',[k for k,v in checks.items() if not v]


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--screens',type=Path,required=True);p.add_argument('--theme',choices=('dark','light'),required=True)
    p.add_argument('--tk-scale',type=float,choices=(1.333,2.666,2.6667),required=True);p.add_argument('--compact',action='store_true')
    main(p.parse_args())
