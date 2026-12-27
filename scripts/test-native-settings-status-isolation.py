"""Synthetic transfer status + actual native settings save/restore XTest.

No task, worker, download, external URL, media file or user settings is used.
The production status setter/progress hook establish controlled presentation
states. All preferences are saved through real UI controls into the isolated
runtime; the main/bridge task state must remain identical after each action.
"""
from __future__ import annotations
import argparse
import json
import os
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import time
import tkinter as tk
from PIL import ImageGrab


def run(a):
    src = a.source.resolve() if a.source else Path(__file__).resolve().parents[1]
    sha, tree = subprocess.check_output(['git','rev-parse','HEAD','HEAD^{tree}'], cwd=src, text=True).splitlines()
    if a.expect_commit:
        assert sha == a.expect_commit, (sha, a.expect_commit)
    assert not subprocess.check_output(['git','status','--porcelain','--untracked-files=no'],cwd=src,text=True).strip()
    a.out.mkdir(parents=True,exist_ok=False)
    sys.path[:0] = [str(src/'scripts'),str(src/'local-engine')]
    from native_test_runtime import isolated_runtime
    checks, observations, errors = {}, {}, []
    def check(k,v): checks[k] = bool(v)
    with tempfile.TemporaryDirectory(prefix='owned-setting-status-') as td:
        home=Path(td)
        os.environ.update(isolated_runtime(home/'runtime'))
        from desktop_appearance import save_mode
        save_mode(a.theme)
        original = tk.Tk.__init__
        def scaled(w,*ar,**kw):
            original(w,*ar,**kw)
            w.tk.call('tk','scaling',a.scale)
        tk.Tk.__init__=scaled
        import entrypoint
        from media_policy import load_preferences, DEFAULT_PREFERENCES
        from workspace_policy import load_workspace_preferences
        engine = entrypoint.engine
        Input=runpy.run_path(str(src/'scripts/test-native-media-library-stable-filters.py'))['Input']
        helper=runpy.run_path(str(src/'scripts/test-native-transfer-presentation.py'))
        descendants, reveal = helper['descendants'],helper['reveal']
        app=engine.EngineWindow(None)
        app.geometry(a.geometry+'+4+4')
        presenter=app._galaxy_transfer_presentation
        inp=Input()
        app.report_callback_exception=lambda *exc:errors.append(str(exc[1]))
        app.tk.createcommand('bgerror',lambda msg:errors.append(str(msg)))
        fields=('state','status','detail','busy','progress','progressScope','progressDeterminate',
                'speed','eta','downloaded','outputOutcome','verifiedOutputCount')
        physical=[app.winfo_screenwidth(),app.winfo_screenheight()]
        report={}
        def pump(seconds=.12):
            end=time.monotonic()+seconds
            while time.monotonic()<end:
                app.update();time.sleep(.004)
        def wait(pred, seconds=5):
            end=time.monotonic()+seconds
            while time.monotonic()<end:
                pump(.025)
                if pred(): return
            raise AssertionError('timed out waiting for native state')
        def bounds(w):
            x,y=w.winfo_rootx(),w.winfo_rooty()
            return x,y,x+w.winfo_width(),y+w.winfo_height()
        def within(w):
            if not w.winfo_viewable(): return False
            x,y,r,b=bounds(w)
            if not (0<=x<r<=physical[0] and 0<=y<b<=physical[1]): return False
            top=w.winfo_toplevel()
            parent=w.master
            while parent is not None:
                l,t,q,s=bounds(parent)
                if not(l<=x and t<=y and q>=r and s>=b): return False
                if parent is top: break
                parent=parent.master
            return True
        def hit(w):
            x,y,r,b=bounds(w)
            return within(w) and app.winfo_containing((x+r)//2,(y+b)//2) is w
        def expose(w):
            if w.winfo_toplevel() is app:
                reveal(app,w)
            else:
                # Settings has its own viewport, not the main pane's canvas.
                parent=w.master
                while parent is not None and parent is not w.winfo_toplevel():
                    if isinstance(parent,tk.Canvas):
                        area=parent.bbox('all')
                        if area and area[3]>area[1]:
                            offset=parent.canvasy(w.winfo_rooty()-parent.winfo_rooty())
                            parent.yview_moveto((offset-area[1]-max(0,(parent.winfo_height()-w.winfo_height())//2))/(area[3]-area[1]))
                            app.update_idletasks()
                    parent=parent.master
            pump(.08)
            assert hit(w),('unreachable target',str(w),bounds(w),str(app.focus_get()))
        def click(w,key=None):
            expose(w)
            if key:
                w.focus_force();pump(.04)
                assert app.focus_displayof() is w
                inp.key(key)
            else:
                x,y,r,b=bounds(w)
                inp.click((x+r)//2,(y+b)//2)
            pump(.15)
        def button(top,txt):
            found=[w for w in descendants(top) if isinstance(w,tk.Button) and str(w.cget('text'))==txt]
            assert len(found)==1,(txt,len(found))
            return found[0]
        def label_text(widget):
            var=widget.cget('textvariable')
            return str(widget.getvar(var)) if var else str(widget.cget('text'))
        def feedback(top,text):
            matches=[w for w in descendants(top) if isinstance(w,tk.Label) and text in label_text(w)]
            assert len(matches)==1,(text,[label_text(w) for w in matches])
            expose(matches[0]);return label_text(matches[0])
        def shot(name):
            app.update_idletasks();pump(.04)
            ImageGrab.grab().save(a.out/(name+'.png'))
        def snapshot():
            with app._state_lock:
                return {k:app._bridge_snapshot.get(k) for k in fields}
        def view():
            return {'snapshot':snapshot(),'rawTitle':app.status_var.get(),'rawDetail':app.detail_var.get(),
                'visibleTitle':app._galaxy_status_display_var.get(),'visibleDetail':app._galaxy_detail_display_var.get(),
                'actualDetail':str(presenter.detail.cget('text')),'progressLabel':app._percent_text_var.get(),
                'progressMapped':bool(presenter.progress.winfo_ismapped()),'barValue':float(app._galaxy_progress_bar.cget('value')),
                'barMode':str(app._galaxy_progress_bar.cget('mode')),
                'metrics':{key:variable.get() for key,cell,variable,_ in presenter.cells if cell.winfo_ismapped() and variable.get()},
                'rawPercent':float(app.percent_var.get()),'rawSpeed':app.speed_var.get(),'rawETA':app.eta_var.get(),
                'rawDownloaded':app.size_var.get()}
        def set_state(state):
            # Synthetic bridge fields only. No completion evidence / output
            # files are fabricated; real file admission isn't under test.
            app.running=state=='downloading'
            app._update_bridge(outputOutcome=None,verifiedOutputCount=0,progress=0.0,progressScope='job',
                               progressDeterminate=False,speed='—',eta='—',downloaded='—')
            app.percent_var.set(0);app.speed_var.set('—');app.eta_var.set('—');app.size_var.set('—')
            if state=='failed':
                title='Download failed';detail='OWNED E-TEST-IO：自造读取失败 · 日本語 エラー · 한국어 오류'
                app.set_status(title,detail)
            elif state=='completed':
                title='Completed';detail='已确认 OWNED synthetic terminal completion presentation'
                app.set_status(title,detail)
            elif state=='downloading':
                title='Downloading';detail='Owned_合成状态_한국어_LongName.mp4'
                app.progress_hook({'status':'downloading','filename':str(home/detail),'downloaded_bytes':375000,
                    'total_bytes':1000000,'speed':25000,'eta':25})
            else: raise AssertionError(state)
            wait(lambda:snapshot()['state']==state and app.status_var.get()==title
                 and app.detail_var.get()==detail and app._galaxy_detail_display_var.get()==detail)
            expose(presenter.state)
            pump(.24)
            if state=='downloading':
                assert snapshot()['progressScope']=='file' and snapshot()['progressDeterminate'] and snapshot()['progress']==37.5
            assert not app._galaxy_worker_in_flight
            return title,detail
        def compare(name,before,after):
            check(name+'_bridge_all_fields',after['snapshot']==before['snapshot'])
            check(name+'_raw_title_detail',all(after[k]==before[k] for k in ('rawTitle','rawDetail')))
            check(name+'_visible_title_detail',all(after[k]==before[k] for k in ('visibleTitle','visibleDetail','actualDetail')))
            check(name+'_progress_metrics',all(after[k]==before[k] for k in ('progressLabel','progressMapped','barValue','barMode','metrics','rawPercent','rawSpeed','rawETA','rawDownloaded')))
        def type_number(w,value):
            click(w);w.focus_force();pump(.04)
            assert app.focus_displayof() is w
            inp.key('Home');pump(.03)
            for _ in range(len(w.get())):inp.key('Delete')
            for letter in value:inp.key(letter)
            pump(.08)
            assert w.get()==value,(w.get(),value)
        def open_settings():
            click(button(app,'设置'))
            dialog=app._settings_window
            wait(lambda:dialog is not None and dialog.winfo_viewable())
            w=min(round(760*max(1,a.scale/(96/72))),physical[0]-40)
            h=min(720,physical[1]-90)
            dialog.geometry(f'{w}x{h}+10+10');dialog.lift();pump(.22)
            return dialog
        def close_settings(dialog):
            dialog.tk.call(dialog.protocol('WM_DELETE_WINDOW'));pump(.14)
            assert not dialog.winfo_exists()
            app.lift();pump(.08)
        def sequence():
            nonlocal report
            try:
                pump(.35)
                check('owned_runtime_initially_idle',not app.running and not app._galaxy_worker_in_flight and engine.state_dir().is_relative_to(home))
                for i,state in enumerate(('failed','completed','downloading'),1):
                    # Set a nondefault numeric setting through actual text
                    # entry then save and reset it using real buttons.
                    set_state(state)
                    if not app._advanced_panel.winfo_ismapped():click(app._advanced_toggle_button)
                    panel=app._advanced_panel
                    field=next(w for w in descendants(panel) if isinstance(w,tk.Entry)
                              and str(w.cget('textvariable'))==str(app._media_pref_vars['segmentStart']))
                    save=button(panel,'保存默认设置');reset=button(panel,'恢复默认')
                    value=str(i+1)
                    type_number(field,value)
                    name=f'{i:02}-{state}-advanced-save'
                    expose(presenter.state);before=view();shot(name+'-before-task')
                    click(save,'space' if state=='downloading' else None)
                    receipt=feedback(panel,'已保存。新任务');shot(name+'-receipt')
                    check(name+'_real_local_feedback','已保存。新任务' in receipt)
                    check(name+'_persisted_pref',load_preferences(engine)['segmentStart']==value)
                    expose(presenter.state);pump(.25);after=view();shot(name+'-after-task')
                    compare(name,before,after);observations[name]={'before':before,'after':after,'receipt':receipt,'persisted':load_preferences(engine)}
                    # Reset state independently after the old code's red.
                    # This prevents one defect cascading into the next case.
                    set_state(state)
                    name=f'{i:02}-{state}-advanced-reset'
                    before=view();shot(name+'-before-task')
                    click(reset,'space')
                    receipt=feedback(panel,'已恢复并保存标准默认设置');shot(name+'-receipt')
                    check(name+'_real_local_feedback','已恢复并保存标准默认设置' in receipt)
                    check(name+'_persisted_defaults',load_preferences(engine)==DEFAULT_PREFERENCES)
                    expose(presenter.state);pump(.25);after=view();shot(name+'-after-task')
                    compare(name,before,after);observations[name]={'before':before,'after':after,'receipt':receipt,'persisted':load_preferences(engine)}
                    # Workbench Settings has its own receipt and save path.
                    click(app._advanced_toggle_button)
                    set_state(state)
                    name=f'{i:02}-{state}-workspace-save'
                    before=view();shot(name+'-before-task')
                    old=load_workspace_preferences(engine)
                    dialog=open_settings()
                    control=next(w for w in descendants(dialog) if isinstance(w,tk.Checkbutton)
                                 and str(w.cget('text')).startswith('按来源解析器'))
                    click(control)
                    expected=dict(old);expected['organizeBySource']=not bool(old['organizeBySource'])
                    click(button(dialog,'保存设置'),'space' if state=='completed' else None)
                    receipt=feedback(dialog,'设置已保存 · 下载规则下项生效');shot(name+'-receipt')
                    check(name+'_real_local_feedback','设置已保存' in receipt)
                    check(name+'_persisted_11_fields',load_workspace_preferences(engine)==expected)
                    close_settings(dialog)
                    expose(presenter.state);pump(.25);after=view();shot(name+'-after-task')
                    compare(name,before,after);observations[name]={'before':before,'after':after,'receipt':receipt,'persisted':load_workspace_preferences(engine)}
                check('no_worker_started_or_downloaded_media',not app._galaxy_worker_in_flight and not list(engine.default_download_dir().iterdir()))
                check('zero_tk_errors',not errors)
            except BaseException as exc:
                checks['harness_exception']=False;observations['exception']=repr(exc)
                shot('harness-exception')
            finally:
                report={'sourceCommit':sha,'sourceTree':tree,'physicalScreen':physical,'theme':a.theme,'geometry':a.geometry,'scale':a.scale,
                    'checks':checks,'observations':observations,'errors':errors,'passed':bool(checks) and all(checks.values()) and not errors}
                (a.out/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2))
                print(json.dumps({'passed':report['passed'],'checks':checks,'errors':errors,'exception':observations.get('exception')},ensure_ascii=False),flush=True)
                app.after(10,app.quit)
        try:
            app.after(150,sequence);app.mainloop()
        finally:
            app.running=False;inp.close();app.destroy()
    return 0 if report.get('passed') else 1

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--source',type=Path)
    p.add_argument('--expect-commit')
    p.add_argument('--out',required=True,type=Path)
    p.add_argument('--theme',choices=('dark','light'),required=True)
    p.add_argument('--scale',type=float,required=True)
    p.add_argument('--geometry',required=True)
    raise SystemExit(run(p.parse_args()))
