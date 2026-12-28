"""Native waiting queue name visibility, identity and geometry, owned fixture only."""
from __future__ import annotations
import argparse,json,os,runpy,subprocess,sys,tempfile,time,threading,tkinter as tk
from pathlib import Path
from tkinter import ttk,font as tkfont
from unittest.mock import patch
from PIL import ImageGrab


def run(args):
    root=args.source.resolve(); commit,tree_sha=subprocess.check_output(['git','rev-parse','HEAD','HEAD^{tree}'],cwd=root,text=True).splitlines()
    if args.expect_commit: assert commit==args.expect_commit
    sys.path[:0]=[str(root/'scripts'),str(root/'local-engine')]
    args.out.mkdir(parents=True,exist_ok=False)
    from native_test_runtime import isolated_runtime
    with tempfile.TemporaryDirectory(prefix='owned-queue-name-audit-') as td:
        os.environ.update(isolated_runtime(Path(td)/'runtime'))
        from desktop_appearance import save_mode
        save_mode(args.theme)
        old=tk.Tk.__init__
        def scaled(w,*a,**kw): old(w,*a,**kw);w.tk.call('tk','scaling',args.scale)
        tk.Tk.__init__=scaled
        import entrypoint
        engine=entrypoint.engine
        helpers=runpy.run_path(str(root/'scripts/test-native-media-cleanup-batch-ui.py'))
        pointer=helpers['Pointer'](); descendants=helpers['descendants']; bounds=helpers['bounds']; visible=helpers['fully_visible']
        app=engine.EngineWindow(None);app.geometry(args.geometry+'+5+5')
        checks,errors,measurements,dispatches={},[],{},[]
        app.report_callback_exception=lambda *e:errors.append(str(e[1]))
        app.tk.createcommand('bgerror',lambda msg: errors.append(str(msg)))
        common='OWNED QA 同前缀生产交接记录_日本語_한국어_العربية_cafe\u0301_'+('shared-segment_'*3)
        labels={'A':common+'A-01.mp4','B':common+'B-02.mkv','C':'Owned short 03.mp4',
                'D':'OWNED 👩\u200d💻 自造异常字体多语界面 ' + 'QA multilingual '*3+'D-04.webm'}
        assert all(len(v)<=120 for v in labels.values()) and labels['A'][:34]==labels['B'][:34]
        long_host='owned-fixture-name-with-common-prefix-segment.qa-tail.invalid'
        source={key:'https://'+(long_host if key in 'AB' else 'example.invalid')+'/owned-queue/'+key+'?synthetic_only=fixture' for key in labels}
        owned=set(source.values());ids={}
        class ForbiddenTransfer:
            def __init__(self,*a,**kw):dispatches.append('unexpected worker');raise AssertionError('No real worker')
        def check(name,value):checks[name]=bool(value)
        def settle(s=.08):
            end=time.monotonic()+s
            while time.monotonic()<end:app.update();time.sleep(.004)
        def wait(pred,s=5):
            end=time.monotonic()+s
            while time.monotonic()<end:
                settle(.025)
                if pred():return True
            return False
        def snap():return app.bridge_status()
        def order():return [i['id'] for i in snap()['queuedJobs']]
        def row(k):return next((w for w in app._queue_panel.winfo_children() if getattr(w,'_galaxy_queue_job_id',None)==ids[k]),None)
        def action(k,key):return row(k)._galaxy_queue_action_buttons[key]
        def text_widgets(k):
            r=row(k)
            frames=[w for w in r.winfo_children() if isinstance(w,tk.Frame)]
            text_frame=frames[1]
            return [w for w in text_frame.winfo_children() if isinstance(w,tk.Label)]
        def rect(w):return [w.winfo_rootx(),w.winfo_rooty(),w.winfo_width(),w.winfo_height()]
        def canvas_for(w):
            p=w.master
            while p is not None:
                if isinstance(p,tk.Canvas):return p
                p=p.master
            return None
        def shot(name):app.update_idletasks();ImageGrab.grab().save(args.out/(name+'.png'))
        def wheel(canvas):
            x,y,w,h=rect(canvas)
            pointer.xtst.XTestFakeMotionEvent(pointer.d,-1,x+w//2,y+h//2,0)
            pointer.xtst.XTestFakeButtonEvent(pointer.d,5,1,0);pointer.xtst.XTestFakeButtonEvent(pointer.d,5,0,0)
            pointer.x11.XSync(pointer.d,0);settle(.035)
        def reach(widgets,max_steps=60):
            canvas=canvas_for(widgets[0]);
            if canvas is not None:canvas.yview_moveto(0);settle(.10)
            for i in range(max_steps+1):
                if all(visible(w,app) for w in widgets):return i
                if canvas is None or i==max_steps:break
                prev=canvas.yview();wheel(canvas)
                if canvas.yview()==prev:break
            return None
        def click(w):
            steps=reach([w]);
            if steps is None:return False
            pointer.click(w);settle(.12);return True
        def key(w,key):
            if reach([w]) is None:return False
            w.focus_force();settle(.04);pointer.key(key);settle(.12);return True
        def submit(k):
            replies=[]
            t=threading.Thread(target=lambda:replies.append(app.submit_bridge_job({'sourceUrl':source[k],'displayTitle':labels[k],'includeAudio':False,'browser':'none'})))
            t.start();assert wait(lambda:replies);t.join(1)
            assert replies[0].accepted and replies[0].code=='QUEUED',replies[0]
            item=snap()['queuedJobs'][-1];ids[k]=item['id'];assert item['label']==labels[k]
        def collect(k):
            r=row(k); widgets=text_widgets(k); btns=[action(k,a) for a in ('up','down','remove')]
            c=canvas_for(r); n=reach(widgets+btns)
            if n is None:reach([widgets[0]])
            data={'id':ids[k],'original':labels[k],'row':rect(r),'canvas':rect(c),'sameScreenWheel':n,'labels':[],'actions':[],
                  'sharedAnchorRects':[rect(w) for w in widgets+btns]}
            for w in widgets:
                f=tkfont.Font(master=app,font=w.cget('font'));shown=str(w.cget('text'))
                data['labels'].append({'text':shown,'actual':rect(w),'requested':[w.winfo_reqwidth(),w.winfo_reqheight()],'lineHeight':f.metrics('linespace'),
                                       'padding':2*sum(w.winfo_pixels(w.cget(n)) for n in ('padx','borderwidth','highlightthickness')),'visible':visible(w,app)})
            shot('row-'+k+'-actual')
            for w in btns:
                steps=reach([w]);data['actions'].append({'text':str(w.cget('text')),'actual':rect(w),'state':str(w.cget('state')),'hit':steps is not None,'wheel':steps})
            return data
        def task_center_test():
            if not click(app._queue_manager_button):check('task_center_entry_reachable',False);return
            check('task_center_entry_reachable',True)
            assert wait(lambda:getattr(app,'_task_center_window',None) is not None)
            dialog=app._task_center_window;settle(.14)
            tree=next(w for w in descendants(dialog) if isinstance(w,ttk.Treeview))
            search=next(w for w in descendants(dialog) if isinstance(w,tk.Entry))
            detail=next(w for w in descendants(dialog) if isinstance(w,tk.Text))
            dialog.focus_force();settle(.03); pointer.click(search)
            for k in ('B','minus','0','2'):pointer.key(k)
            settle(.18)
            check('full_queue_title_suffix_search_distinguishes_one_record',search.get().lower()=='b-02' and len(tree.get_children())==1)
            if len(tree.get_children())==1:
                iid=tree.get_children()[0];tree.see(iid);settle(.07)
                x,y,w,h=tree.bbox(iid,'state');px=tree.winfo_rootx()+x+w//2;py=tree.winfo_rooty()+y+h//2
                if app.winfo_containing(px,py) is tree:
                    pointer.xtst.XTestFakeMotionEvent(pointer.d,-1,px,py,0);pointer.xtst.XTestFakeButtonEvent(pointer.d,1,1,0);pointer.xtst.XTestFakeButtonEvent(pointer.d,1,0,0);pointer.x11.XSync(pointer.d,0);settle(.12)
                selected=detail.get('1.0','end-1c')
                check('selected_queue_detail_contains_exact_full_name',labels['B'] in selected)
                check('selected_queue_source_stays_existing_redacted','synthetic_only' not in selected and source['B'].split('?')[0] in selected)
                copy=next(w for w in descendants(dialog) if isinstance(w,tk.Button) and w.cget('text')=='复制来源')
                if visible(copy,dialog) and copy.cget('state')!='disabled':
                    pointer.click(copy);settle(.1);check('copy_source_redaction_unchanged',app.clipboard_get()==source['B'].split('?')[0])
                else:check('copy_source_redaction_unchanged',False)
            shot('task-center-full-tail-detail')
            # Use the actual WM close callback, no private product command.
            callback=dialog.protocol('WM_DELETE_WINDOW');dialog.tk.call(callback);settle(.1)
        report={}
        def sequence():
            try:
                settle(.35)
                toggle=app._compact_workbench_switch
                if toggle.winfo_viewable() and not app._compact_workbench_queue.winfo_viewable():assert click(toggle)
                assert app._compact_workbench_queue.winfo_viewable()
                assert click(app._queue_pause_button) and wait(lambda:snap()['queuePaused'])
                for k in labels:submit(k)
                assert wait(lambda:all(row(k) is not None for k in labels))
                assert order()==[ids[k] for k in labels]
                c=canvas_for(row('A'));c.yview_moveto(0);settle(.15);shot('queue-first-anchor')
                for k in labels:measurements[k]=collect(k)
                a,b,c,d=[measurements[k]['labels'][0] for k in 'ABCD']
                check('same_prefix_tasks_have_distinct_visible_titles',a['text']!=b['text'] and 'A-01' in a['text'] and 'B-02' in b['text'])
                check('long_titles_explicitly_mark_omission','…' in a['text'] and '…' in b['text'])
                check('short_title_exact',c['text']==labels['C'])
                check('fallback_cluster_title_keeps_distinguishing_tail_and_explicit_omission',
                      'D-04.webm' in d['text'] and ('…' in d['text'] or d['text']==labels['D']))
                host_a,host_b,host_c=[measurements[k]['labels'][1] for k in 'ABC']
                check('long_secondary_hostname_one_line_with_distinguishing_domain_end',
                      host_a['text']==host_b['text'] and '…' in host_a['text'] and host_a['text'].endswith('qa-tail.invalid')
                      and host_a['requested'][0]>host_a['padding'] and host_a['requested'][0]<=host_a['actual'][2]+2
                      and host_a['actual'][3]<=host_a['lineHeight']+8 and host_c['text']=='example.invalid')
                check('all_titles_native_positive_width_and_bounded_geometry',all(v['requested'][0]>v['padding'] and v['requested'][0]<=v['actual'][2]+2 and v['actual'][3]<=2*v['lineHeight']+8 for v in (a,b,c,d)))
                check('all_row_actions_actual_44px_and_reachable',all(w['hit'] and min(w['actual'][2:])>=44 for m in measurements.values() for w in m['actions']))
                check('each_title_and_actions_co_visible',all(m['sameScreenWheel'] is not None for m in measurements.values()))
                def disjoint(m):
                    rx,ry,rw,rh=m['row'];parts=m['sharedAnchorRects']
                    for index,(x,y,w,h) in enumerate(parts):
                        if not (rx<=x<x+w<=rx+rw and ry<=y<y+h<=ry+rh):return False
                        for ax,ay,aw,ah in parts[index+1:]:
                            if max(x,ax)<min(x+w,ax+aw) and max(y,ay)<min(y+h,ay+ah):return False
                    return True
                check('no_title_source_action_overlap_at_the_same_real_anchor',all(disjoint(m) for m in measurements.values()))
                # Unchanged production status/queue refreshes must not
                # rebuild labels or repeat native probe work.
                projectors=getattr(app,'_galaxy_queue_label_projectors',{})
                before={k:(row(k),tuple(text_widgets(k))) for k in labels}
                originals={proj:proj.probe.configure for proj in projectors.values()}
                probe_calls=[]
                try:
                    for proj,method in originals.items():
                        def observe(*a,_method=method,**kw):
                            probe_calls.append(1);return _method(*a,**kw)
                        proj.probe.configure=observe
                    settle(1.05)
                finally:
                    for proj,method in originals.items():proj.probe.configure=method
                check('unchanged_queue_reuses_two_probes_without_refresh_work',
                      len(projectors)==2 and not probe_calls and all(before[k]==(row(k),tuple(text_widgets(k))) for k in labels)
                      and all(not proj.probe.winfo_ismapped() and str(proj.probe.cget('text'))=='' for proj in projectors.values()))
                check('queue_original_labels_and_ids_unchanged',[(i['id'],i['label']) for i in snap()['queuedJobs']]==[(ids[k],labels[k]) for k in labels])
                # Deterministically inject an impossible projection column,
                # not a claim of a physical 1px device. No failed wide text
                # may be left behind, and the original exact queue label
                # must still paint on width recovery.
                from _desktop_ui_impl import _queue_label_projection
                title=text_widgets('B')[0];projector=_queue_label_projection(app,title)
                old_width=title._galaxy_queue_projection_key[1]
                projector.fit(title,labels['B'],1,2)
                check('injected_impossible_width_clears_only_display',str(title.cget('text'))==''
                      and any(i['id']==ids['B'] and i['label']==labels['B'] for i in snap()['queuedJobs']))
                projector.fit(title,labels['B'],old_width,2);settle(.06)
                check('injected_width_recovery_restores_real_distinguishing_tail',
                      'B-02.mkv' in str(title.cget('text')) and title.winfo_reqwidth()>0)
                if args.scale<2 and args.geometry=='1366x900':
                    # The same real B action, not a reconstructed row, must
                    # remain focused through a compact pane and back.
                    previous=row('B');target=action('B','remove');title=text_widgets('B')[0]
                    assert reach([target]) is not None
                    target.focus_force();settle(.06)
                    events=[]
                    target.bind('<Unmap>',lambda e:events.append('unmap') if e.widget is target else None,add='+')
                    target.bind('<FocusOut>',lambda e:events.append('focusout') if e.widget is target else None,add='+')
                    app.geometry('1020x720+5+5');settle(.22)
                    check('real_compact_resize_retains_B_identity_focus_and_suffix',
                          app._compact_workbench_queue.winfo_viewable() and row('B') is previous
                          and action('B','remove') is target and text_widgets('B')[0] is title
                          and app.focus_get() is target and 'B-02.mkv' in str(title.cget('text'))
                          and reach([target]) is not None)
                    shot('B-real-compact-resize')
                    app.geometry(args.geometry+'+5+5');settle(.22)
                    check('real_wide_restore_retains_B_identity_focus_and_suffix',
                          app._compact_workbench_queue.winfo_viewable() and row('B') is previous
                          and action('B','remove') is target and text_widgets('B')[0] is title
                          and app.focus_get() is target and 'B-02.mkv' in str(title.cget('text'))
                          and reach([target]) is not None and not events)
                    measurements['resize_events']=list(events)
                    shot('B-real-wide-restored')
                task_center_test()
                # The original exact-ID control semantics must remain even
                # if the first-red visual labels happen to be ambiguous.
                moved=click(action('B','up')) and wait(lambda:order()==[ids[k] for k in 'BACD'] and row('B').winfo_rooty()<row('A').winfo_rooty())
                check('actual_mouse_moves_only_B',moved)
                if moved:wait(lambda:getattr(app,'_galaxy_queue_focus_timer',None) is None)
                if moved:
                    restored=key(action('B','down'),'space') and wait(lambda:order()==[ids[k] for k in 'ABCD'] and row('B').winfo_rooty()>row('A').winfo_rooty())
                    check('actual_keyboard_restores_same_identity',restored)
                    if restored:
                        wait(lambda:getattr(app,'_galaxy_queue_focus_timer',None) is None)
                        check('keyboard_reorder_focus_remains_same_logical_B_action',app.focus_get() is action('B','down'))
                    if restored:
                        removed=key(action('B','remove'),'space') and wait(lambda:order()==[ids[k] for k in 'ACD'])
                        check('actual_remove_only_B_keeps_A',removed)
                        if removed:
                            wait(lambda:getattr(app,'_galaxy_queue_focus_timer',None) is None)
                            check('keyboard_remove_focus_moves_to_next_real_C_action',app.focus_get() is action('C','remove'))
                shot('after-real-actions')
                check('no_worker_or_external_download',not dispatches and not app.running and snap()['queuePaused'])
                check('zero_tk_errors',not errors)
            except BaseException as exc:
                report['exception']=repr(exc);shot('exception')
            finally:app.after(10,app.quit)
        try:
            with patch.object(engine,'YoutubeDL',ForbiddenTransfer),patch.object(engine,'external_ytdlp_path',return_value=None),patch.object(engine,'_validated_source_url',side_effect=lambda u:u if u in owned else (_ for _ in ()).throw(AssertionError('unowned'))):
                app.after(120,sequence);app.mainloop()
        finally:
            pointer.close(); app.cancel_event.set();app.destroy()
        report.update(sourceCommit=commit,sourceTree=tree_sha,theme=args.theme,scale=args.scale,geometry=args.geometry,checks=checks,measurements=measurements,errors=errors,dispatches=dispatches,passed=bool(checks) and all(checks.values()) and not errors and not dispatches and 'exception' not in report)
        (args.out/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2))
        print(json.dumps(report,ensure_ascii=False));return 0 if report['passed'] else 1
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--source',type=Path,default=Path(__file__).resolve().parents[1]);p.add_argument('--expect-commit');p.add_argument('--out',type=Path,required=True);p.add_argument('--theme',required=True);p.add_argument('--scale',type=float,required=True);p.add_argument('--geometry',required=True);raise SystemExit(run(p.parse_args()))
