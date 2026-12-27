"""Actual queue collision visibility and exact identity on self-authored paused jobs.

No network, real downloads, customer files or raw credentials. The baseline
can be RED; failed visual assertions do not skip original identity checks.
"""
from __future__ import annotations
import argparse,json,os,re,runpy,subprocess,sys,tempfile,threading,time,tkinter as tk
from pathlib import Path
from tkinter import ttk,font as tkfont
from unittest.mock import patch
from PIL import ImageGrab

# Proposed visible collision-only code syntax. The product may place it in
# an existing title/source/badge label without creating another UI layer.
TOKEN=re.compile(r'(?<![A-Z0-9])Q-[A-Z0-9]{8,64}(?![A-Z0-9])',re.IGNORECASE)


def run(args):
    root=args.source.resolve()
    commit,tree_sha=subprocess.check_output(['git','rev-parse','HEAD','HEAD^{tree}'],cwd=root,text=True).splitlines()
    if args.expect_commit:assert commit==args.expect_commit
    sys.path[:0]=[str(root/'scripts'),str(root/'local-engine')]
    args.out.mkdir(parents=True,exist_ok=False)
    from native_test_runtime import isolated_runtime
    with tempfile.TemporaryDirectory(prefix='owned-queue-collision-audit-') as td:
        os.environ.update(isolated_runtime(Path(td)/'runtime'))
        from desktop_appearance import save_mode
        save_mode(args.theme)
        original=tk.Tk.__init__
        def scaled(widget,*a,**kw):original(widget,*a,**kw);widget.tk.call('tk','scaling',args.scale)
        tk.Tk.__init__=scaled
        import entrypoint
        engine=entrypoint.engine
        helper=runpy.run_path(str(root/'scripts/test-native-media-cleanup-batch-ui.py'))
        pointer=helper['Pointer']();descendants=helper['descendants'];visible=helper['fully_visible']
        app=engine.EngineWindow(None);app.geometry(args.geometry+'+5+5')
        report,checks,errors,measurements,dispatches={},{},[],{},[]
        app.report_callback_exception=lambda *e:errors.append(str(e[1]))
        app.tk.createcommand('bgerror',lambda msg:errors.append(str(msg)))
        head='OWNED same-head multilingual 项目_'+('PREFIX-'*3)
        tail='_'+('SAME-END-'*3)+'final.mp4'
        duplicate='Owned duplicate 42.mp4'
        labels={'A':head+'VARIANT-RED'+tail,'B':head+'VARIANT-BLUE'+tail,
                'E':duplicate,'F':duplicate,'G':'Owned Q-DEADBEEF.mp4','H':duplicate}
        assert [len(labels[k]) for k in 'AB']==[101,102]
        assert labels['A'][:40]==labels['B'][:40] and labels['A'][-36:]==labels['B'][-36:]
        # E/F are deliberately identical source and name. They are distinct
        # queue admissions, not different content or URL fingerprints.
        source={k:'https://example.invalid/r116-owned-fixture/'+k+'?synthetic_query=OWNED-PRIVATE-MARKER' for k in labels}
        source['F']=source['E'];source['H']='https://other.invalid/r116-owned-fixture/H?synthetic_query=OWNED-PRIVATE-MARKER'
        owns=set(source.values());ids={};active_keys=[]
        class ForbiddenTransfer:
            def __init__(self,*a,**kw):dispatches.append('unexpected real worker');raise AssertionError('No actual download')
        paint_observer=[None]
        def check(name,value):checks[name]=bool(value)
        def settle(seconds=.08):
            end=time.monotonic()+seconds
            while time.monotonic()<end:
                app.update()
                if paint_observer[0] is not None:paint_observer[0]()
                time.sleep(.004)
        def wait(pred,seconds=6):
            end=time.monotonic()+seconds
            while time.monotonic()<end:
                settle(.025)
                if pred():return True
            return False
        def snap():return app.bridge_status()
        def order():return [i['id'] for i in snap()['queuedJobs']]
        def expected(keys):return [ids[k] for k in keys]
        def painted_rows():
            # The rail owns at most eight actual task rows. Include *all*
            # extant ID-bearing children, not just whichever expected rows
            # still match. A removed last row can remain between ticks.
            return [w for w in app._queue_panel.winfo_children() if getattr(w,'_galaxy_queue_job_id',None)]
        def painted_snapshot():
            rows=painted_rows()
            with app._queue_lock:
                pending=[item.job_id for item in app.pending_jobs]
            mapped=sorted((w.winfo_rooty(),w._galaxy_queue_job_id) for w in rows if w.winfo_ismapped())
            return {'pendingIds':pending,'panelIds':[w._galaxy_queue_job_id for w in rows],
                    'mappedIds':[i for _y,i in mapped],'mappedY':[y for y,_i in mapped]}
        def rendered_order(keys):
            want=expected(keys)[:8];actual=painted_snapshot()
            # An ordered expected *subset* is not a completed paint. Require
            # no stale, missing, extra or duplicate widget, and actual mapping
            # and vertical order of the complete rail.
            return (actual['panelIds']==want and actual['mappedIds']==want
                    and len(set(actual['mappedY']))==len(actual['mappedY']))
        def projection_complete():
            for r in painted_rows():
                frame=getattr(r,'_galaxy_queue_text_frame',None)
                entries=getattr(r,'_galaxy_queue_projection_labels',None)
                if frame is None or not entries:return False
                width=max(1,frame.winfo_width()-2)
                if any(getattr(e[0],'_galaxy_queue_base_projection',(None,None,None,None))[2]!=width for e in entries):
                    return False
            return True
        def await_order(keys):
            # Scheduler commit precedes native row destruction/rebuild. The
            # original test could falsely accept an old extra J and inspect
            # I before any new rail paint. Require complete real IDs/order
            # and actual native projection/focus completion in one predicate.
            # No delay or wait on the expected title or height is added.
            return wait(lambda:order()==expected(keys) and rendered_order(keys)
                        and getattr(app,'_galaxy_queue_focus_timer',None) is None
                        and getattr(app,'_galaxy_queue_collision_timer',None) is None
                        and projection_complete())
        def row(k):return next((w for w in app._queue_panel.winfo_children() if getattr(w,'_galaxy_queue_job_id',None)==ids.get(k)),None)
        def action(k,key):return row(k)._galaxy_queue_action_buttons[key]
        def labels_in_row(k):return [w for w in descendants(row(k)) if isinstance(w,tk.Label) and w.winfo_ismapped()]
        def title_source(k):
            # Existing row hierarchy: badge, text frame, actions. A code may
            # be placed in any existing visible row label, not the action.
            r=row(k);frames=[w for w in r.winfo_children() if isinstance(w,tk.Frame)]
            text_frame=frames[1];return [w for w in text_frame.winfo_children() if isinstance(w,tk.Label) and w.winfo_ismapped()]
        def texts(k):return [str(w.cget('text')) for w in title_source(k)]
        def visible_strings(k):return [str(w.cget('text')) for w in labels_in_row(k)]
        def token(k):
            joined=' '.join(visible_strings(k)); found=set(m.group(0).upper() for m in TOKEN.finditer(joined)) if '同名' in joined else set()
            return next(iter(found)) if len(found)==1 else None
        def focus_owner():return str(app.tk.call('focus'))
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
        def reach(widgets,max_steps=90):
            canvas=canvas_for(widgets[0]);
            if canvas is not None:canvas.yview_moveto(0);settle(.10)
            for i in range(max_steps+1):
                if all(visible(w,app) for w in widgets):return i
                if canvas is None or i==max_steps:break
                before=canvas.yview();wheel(canvas)
                if canvas.yview()==before:break
            return None
        def click(w):
            if reach([w]) is None:return False
            pointer.click(w);settle(.12);return True
        def key(w,sym):
            if reach([w]) is None:return False
            w.focus_force();settle(.04);pointer.key(sym);settle(.12);return True
        def submit(k):
            replies=[]
            t=threading.Thread(target=lambda:replies.append(app.submit_bridge_job({'sourceUrl':source[k],
                    'displayTitle':labels[k],'includeAudio':False,'browser':'none'})))
            t.start();assert wait(lambda:replies);t.join(1)
            assert replies[0].accepted and replies[0].code=='QUEUED',replies[0]
            item=snap()['queuedJobs'][-1];ids[k]=item['id'];active_keys.append(k)
            assert item['label']==labels[k] and wait(lambda:row(k) is not None)
            assert wait(lambda:bool(title_source(k)) and texts(k)[0] not in ('','…'))
            settle(.16)
        def record(k,name=None):
            r=row(k);widgets=labels_in_row(k);buttons=[action(k,a) for a in ('up','down','remove') if a in r._galaxy_queue_action_buttons]
            co=reach(widgets+buttons)
            if co is None:reach(title_source(k)[:1])
            data={'taskId':ids[k],'originalTitle':labels[k],'rowRect':rect(r),'columnSource':snap()['queuedJobs'][order().index(ids[k])]['sourceHost'],
                  'sameAnchorWheel':co,'titleSource':texts(k),'allVisibleLabels':visible_strings(k),'token':token(k),
                  'labels':[],'actions':[],'sharedRects':[rect(w) for w in widgets+buttons]}
            for w in widgets:
                font=tkfont.Font(master=app,font=w.cget('font'))
                data['labels'].append({'text':str(w.cget('text')),'actual':rect(w),'requested':[w.winfo_reqwidth(),w.winfo_reqheight()],
                    'lineHeight':font.metrics('linespace'),'padding':2*sum(w.winfo_pixels(w.cget(n)) for n in ('padx','borderwidth','highlightthickness')),
                    'visible':bool(visible(w,app)),'isTitle':w is title_source(k)[0]})
            shot(name or ('row-'+k))
            for w in buttons:
                steps=reach([w]);data['actions'].append({'text':str(w.cget('text')),'actual':rect(w),'state':str(w.cget('state')),
                                                       'hit':steps is not None,'wheel':steps})
            return data
        def disjoint(m):
            rx,ry,rw,rh=m['rowRect'];parts=m['sharedRects']
            for index,(x,y,w,h) in enumerate(parts):
                if not (rx<=x<x+w<=rx+rw and ry<=y<y+h<=ry+rh):return False
                for ax,ay,aw,ah in parts[index+1:]:
                    if max(x,ax)<min(x+w,ax+aw) and max(y,ay)<min(y+h,ay+ah):return False
            return True
        def real_title_select(tree,iid):
            tree.see(iid);settle(.07)
            x,y,w,h=tree.bbox(iid,'state');px=tree.winfo_rootx()+x+w//2;py=tree.winfo_rooty()+y+h//2
            if app.winfo_containing(px,py) is not tree:return False
            pointer.xtst.XTestFakeMotionEvent(pointer.d,-1,px,py,0);pointer.xtst.XTestFakeButtonEvent(pointer.d,1,1,0)
            pointer.xtst.XTestFakeButtonEvent(pointer.d,1,0,0);pointer.x11.XSync(pointer.d,0);settle(.09)
            return tree.selection()==(iid,)
        def task_center_test(codes):
            if not click(app._queue_manager_button):check('task_center_entry_actual_reachable',False);return
            check('task_center_entry_actual_reachable',True)
            assert wait(lambda:getattr(app,'_task_center_window',None) is not None)
            dialog=app._task_center_window;settle(.14)
            tree=next(w for w in descendants(dialog) if isinstance(w,ttk.Treeview))
            search=next(w for w in descendants(dialog) if isinstance(w,tk.Entry))
            detail=next(w for w in descendants(dialog) if isinstance(w,tk.Text))
            copy=next(w for w in descendants(dialog) if isinstance(w,tk.Button) and w.cget('text')=='复制来源')
            dialog.focus_force();settle(.03)
            def type_search(query):
                pointer.click(search);search.delete(0,'end')
                for char in query.lower():pointer.key('minus' if char=='-' else char)
                settle(.18)
                return tree.get_children()
            for k,query in (('A','variant-red'),('B','variant-blue')):
                matches=type_search(query)
                ok=len(matches)==1 and real_title_select(tree,matches[0])
                selected=detail.get('1.0','end-1c')
                check(k+'_full_middle_word_search_exact',ok and labels[k] in selected)
                check(k+'_original_redacted_source_unchanged',ok and source[k].split('?')[0] in selected and 'OWNED-PRIVATE-MARKER' not in selected)
                shot('task-center-middle-'+k)
            for k in 'EF':
                code=codes[k]
                if code:
                    matches=type_search(code)
                    ok=len(matches)==1 and real_title_select(tree,matches[0])
                    selected=detail.get('1.0','end-1c')
                    check(k+'_same_short_code_search_and_real_selection',ok and labels[k] in selected and code.casefold() in selected.casefold())
                    check(k+'_same_code_does_not_change_source_copy',ok and visible(copy,dialog) and str(copy.cget('state'))!='disabled')
                    if ok and visible(copy,dialog) and str(copy.cget('state'))!='disabled':
                        pointer.click(copy);settle(.09)
                        check(k+'_existing_copy_exact_redacted_URL',app.clipboard_get()==source[k].split('?')[0])
                    shot('task-center-code-'+k)
                else:
                    check(k+'_same_short_code_search_and_real_selection',False)
            # A normal raw filename that looks like a code remains
            # searchable when no such extant code has been issued.
            matches=type_search('q-deadbeef')
            ok=len(matches)==1 and real_title_select(tree,matches[0])
            check('ordinary_code_shaped_filename_search_remains_unchanged',ok and labels['G'] in detail.get('1.0','end-1c'))
            shot('task-center-ordinary-code-shaped-filename')
            # Preserve baseline same-name access even when codes are absent.
            matches=type_search('duplicate')
            check('task_center_original_duplicate_names_remain_three_records',len(matches)==3)
            if matches:
                real_title_select(tree,matches[0]);check('task_center_original_full_duplicate_name_preserved',duplicate in detail.get('1.0','end-1c'))
            shot('task-center-duplicate-original-names')
            cb=dialog.protocol('WM_DELETE_WINDOW');dialog.tk.call(cb);settle(.08)
        def resolved_code_lookup(code,retired_code):
            if not code:
                check('resolved_issued_code_still_exact_pending_lookup',False);return
            if not click(app._queue_manager_button):
                check('resolved_issued_code_still_exact_pending_lookup',False);return
            assert wait(lambda:getattr(app,'_task_center_window',None) is not None)
            dialog=app._task_center_window;settle(.12)
            tree=next(w for w in descendants(dialog) if isinstance(w,ttk.Treeview))
            search=next(w for w in descendants(dialog) if isinstance(w,tk.Entry))
            detail=next(w for w in descendants(dialog) if isinstance(w,tk.Text))
            dialog.focus_force();settle(.03);pointer.click(search);search.delete(0,'end')
            for ch in code.lower():pointer.key('minus' if ch=='-' else ch)
            settle(.16);matches=tree.get_children()
            ok=len(matches)==1 and real_title_select(tree,matches[0]);selected=detail.get('1.0','end-1c')
            check('resolved_issued_code_still_exact_pending_lookup',ok and code.casefold() in selected.casefold()
                  and labels['E'] in selected and source['E'].split('?')[0] in selected and 'OWNED-PRIVATE-MARKER' not in selected)
            shot('resolved-E-issued-code-exact-lookup')
            if retired_code:
                pointer.click(search);search.delete(0,'end')
                for ch in retired_code.lower():pointer.key('minus' if ch=='-' else ch)
                settle(.16)
                check('retired_F_code_never_maps_to_an_extant_task',not tree.get_children()
                      and retired_code in getattr(app,'_galaxy_queue_retired_codes',set())
                      and retired_code not in getattr(app,'_galaxy_queue_issued_codes',{}).values())
                shot('retired-F-code-no-match')
            cb=dialog.protocol('WM_DELETE_WINDOW');dialog.tk.call(cb);settle(.08)

        def short_collision_test():
            # Extremely short duplicate title/host can permit inline
            # actions before a collision code is needed. Exercise exactly
            # that boundary at the physical compact screen rather than a
            # fabricated column width.
            labels.update({'I':'X','J':'X'})
            source['I']=source['J']='https://a.co/r116-owned-fixture/short?synthetic_query=OWNED-PRIVATE-MARKER'
            owns.add(source['I']);submit('I');measurements['short_solo_I']=record('I','short-solo-I-no-code')
            submit('J');assert await_order('AEGHIJ')
            short_codes={k:token(k) for k in 'IJ'}
            for k in 'IJ':measurements['short_'+k]=record(k,'short-identical-'+k)
            check('very_short_same_name_complete_codes_are_visible',bool(short_codes['I'] and short_codes['J']
                  and short_codes['I']!=short_codes['J'] and all('同名' in ' '.join(visible_strings(k)) for k in 'IJ')))
            check('very_short_same_name_actions_still_reachable_and_disjoint',all(
                  measurements['short_'+k]['sameAnchorWheel'] is not None and disjoint(measurements['short_'+k])
                  and all(a['hit'] and min(a['actual'][2:])>=44 for a in measurements['short_'+k]['actions']) for k in 'IJ'))
            if args.scale>=2 and args.geometry=='790x570':
                target=action('J','remove');original_row=row('J');assert reach([target]) is not None
                target.focus_force();settle(.05)
                observations=[]
                for geo in ('770x550','650x550',args.geometry):
                    app.geometry(geo+'+5+5');settle(.24)
                    observation={'requestedGeometry':geo,'actualWindow':[app.winfo_width(),app.winfo_height()],
                                 'text':{k:visible_strings(k) for k in 'IJ'},'codes':{k:token(k) for k in 'IJ'},
                                 'focusSame':app.focus_get() is target,'rowSame':row('J') is original_row,
                                 'buttonSame':action('J','remove') is target,'visible':reach([target]) is not None}
                    observations.append(observation);shot('short-duplicate-resize-'+geo)
                measurements['short_duplicate_resizes']=observations
                check('short_duplicate_full_code_stable_supported_compact_widths',bool(short_codes['I'] and short_codes['J']) and all(
                      o['codes']==short_codes and o['focusSame'] and o['rowSame'] and o['buttonSame'] and o['visible'] for o in observations))
            check('short_duplicate_raw_names_and_source_still_original',all(i['label']=='X' and i['sourceHost']=='a.co' for i in snap()['queuedJobs'] if i['id'] in (ids['I'],ids['J'])))
            first_exact={}
            def observe_first_exact():
                if first_exact:return
                actual=painted_snapshot()
                if actual['pendingIds']!=expected('AEGHI') or not rendered_order('AEGHI'):return
                first_exact.update(actual,titleSource=texts('I'),token=token('I'),rowRect=rect(row('I')),
                                   removedRowExists=row('J') is not None,
                                   focusTimer=str(getattr(app,'_galaxy_queue_focus_timer',None)),
                                   collisionTimer=str(getattr(app,'_galaxy_queue_collision_timer',None)))
                # At this point app.update() has just returned. Do not flush
                # another idle/Configure pass before the first exact photo.
                capture_kwargs={'xdisplay':os.environ['DISPLAY']} if sys.platform.startswith('linux') else {}
                ImageGrab.grab(**capture_kwargs).save(args.out/'short-resolution-first-exact-paint.png')
            paint_observer[0]=observe_first_exact
            try:
                check('short_duplicate_real_remove_only_J',key(action('J','remove'),'space') and await_order('AEGHI'))
            finally:
                paint_observer[0]=None
            check('short_duplicate_resolution_returns_short_original',texts('I')==['X','a.co'] and token('I') is None)
            check('short_duplicate_resolution_restores_original_row_height',
                  row('I').winfo_height()==measurements['short_solo_I']['rowRect'][3])
            measurements['short_resolution_first_exact_paint']=first_exact
            measurements['short_resolution_at_original_assertions']={
                **painted_snapshot(),'titleSource':texts('I'),'token':token('I'),'rowRect':rect(row('I')),
                'removedRowExists':row('J') is not None,
            }
            check('short_duplicate_first_exact_paint_has_no_stale_J',bool(first_exact)
                  and not first_exact['removedRowExists'] and first_exact['panelIds']==expected('AEGHI')
                  and first_exact['mappedIds']==expected('AEGHI'))
            check('short_duplicate_first_exact_paint_restores_original_title_and_height',bool(first_exact)
                  and first_exact['titleSource']==['X','a.co'] and first_exact['token'] is None
                  and first_exact['rowRect'][3]==measurements['short_solo_I']['rowRect'][3])

        def different_unreliable_middle_collision_test():
            # Same short head/tail, two genuinely different complete
            # pictographs. If this Tk can paint them reliably, exact
            # distinct titles suffice; otherwise a full code must remain
            # visible despite the fallback omission.
            labels.update({'K':'X 👩\u200d💻 tail.mp4','L':'X 👨\u200d💻 tail.mp4'})
            source['K']=source['L']='https://a.co/r116-owned-fixture/glyph?synthetic_query=OWNED-PRIVATE-MARKER'
            owns.add(source['K']);submit('K');base=texts('K')
            submit('L');assert await_order('AEGHIKL')
            for k in 'KL':measurements['glyph_'+k]=record(k,'different-glyph-'+k)
            ktitle,ltitle=texts('K')[0],texts('L')[0]
            codes={k:token(k) for k in 'KL'}
            exact_visual=(ktitle==labels['K'] and ltitle==labels['L'])
            distinguishable=(ktitle!=ltitle and 'tail.mp4' in ktitle and 'tail.mp4' in ltitle)
            marked_codes=bool(codes['K'] and codes['L'] and codes['K']!=codes['L']
                          and all('同名' in ' '.join(visible_strings(k)) for k in 'KL'))
            check('different_raw_unreliable_glyphs_visible_or_full_collision_codes',exact_visual or distinguishable or marked_codes)
            check('different_raw_glyphs_raw_names_preserved',all(i['label']==labels[k]
                  for k in 'KL' for i in snap()['queuedJobs'] if i['id']==ids[k]))
            check('different_raw_glyphs_all_actual_actions_and_geometry',all(measurements['glyph_'+k]['sameAnchorWheel'] is not None
                  and disjoint(measurements['glyph_'+k]) and all(a['hit'] and min(a['actual'][2:])>=44 for a in measurements['glyph_'+k]['actions'])
                  and all(l['requested'][0]>l['padding'] and l['requested'][0]<=l['actual'][2]+2
                          for l in measurements['glyph_'+k]['labels']) for k in 'KL'))
            check('different_raw_glyphs_real_remove_only_L',key(action('L','remove'),'space') and await_order('AEGHIK'))
            check('different_raw_glyphs_collision_clears_original_base',texts('K')==base and token('K') is None)

        def sequence():
            try:
                settle(.35)
                toggle=app._compact_workbench_switch
                if toggle.winfo_viewable() and not app._compact_workbench_queue.winfo_viewable():assert click(toggle)
                assert app._compact_workbench_queue.winfo_viewable()
                assert click(app._queue_pause_button) and wait(lambda:snap()['queuePaused'])
                submit('A');base_A=texts('A');base_A_width=title_source('A')[0].winfo_width();measurements['solo_A']=record('A','solo-A-original-projection')
                submit('B');submit('E');base_E=texts('E');base_E_width=title_source('E')[0].winfo_width();measurements['solo_E']=record('E','solo-E-no-ambiguity')
                submit('F');submit('G');submit('H')
                assert order()==expected('ABEFGH') and ids['E']!=ids['F'] and source['E']==source['F']
                c=canvas_for(row('A'));c.yview_moveto(0);settle(.18);shot('collision-queue-anchor')
                # At wide layout both A/B must be visible together. At tiny
                # physical DPI we record individual actual co-visibility and
                # do not demand impossible simultaneous full rows.
                pair_steps=reach(title_source('A')+title_source('B'))
                measurements['AB_pair_title_wheel']=pair_steps
                if pair_steps is not None:shot('same-pane-AB-compared')
                ef_steps=reach(title_source('E')+title_source('F'))
                measurements['EF_pair_title_wheel']=ef_steps
                if ef_steps is not None:shot('same-pane-EF-compared')
                if args.scale<2 and args.geometry=='1366x900':
                    check('wide_actual_pair_titles_co_visible',pair_steps is not None and ef_steps is not None)
                for k in labels:measurements[k]=record(k)
                a,b=texts('A')[0],texts('B')[0]
                check('different_middle_is_visually_distinct',a!=b and 'RED' in a and 'BLUE' in b)
                check('different_middle_keeps_meaningful_tail_and_omission',a.endswith('final.mp4') and b.endswith('final.mp4') and '…' in a and '…' in b)
                codes={k:token(k) for k in labels}
                measurements['short_codes_before_actions']=codes.copy()
                check('exact_duplicate_names_explicitly_marked',all('同名' in ' '.join(visible_strings(k)) for k in 'EF'))
                check('same_name_same_URL_separate_stable_codes',bool(codes['E'] and codes['F'] and codes['E']!=codes['F']))
                issued=getattr(app,'_galaxy_queue_issued_codes',{})
                check('actual_codes_come_only_from_generated_queue_ids_and_all_pending_unique',
                      len(issued)==len(ids) and len(set(issued.values()))==len(ids)
                      and all(code=='Q-'+job_id.upper()[:len(code)-2] for job_id,code in issued.items())
                      and all(codes[k]==issued.get(ids[k]) for k in 'EF'))
                check('no_new_code_fields_in_original_bridge_queue_records',all(not any(key in i for key in ('queueDisplayCode','queueSearchCode','displayCode')) for i in snap()['queuedJobs']))
                check('normal_short_unrelated_label_exact',texts('G')[0]==labels['G'] and not codes['G'] and '同名' not in ' '.join(visible_strings('G')))
                check('already_distinguishable_other_host_not_decorated',texts('H')[0]==labels['H'] and 'other.invalid' in ' '.join(texts('H'))
                      and not codes['H'] and '同名' not in ' '.join(visible_strings('H')))
                check('rail_never_reveals_original_URL_query_path',all(not any(s in ' '.join(visible_strings(k)) for s in ('https://','r116-owned-fixture','OWNED-PRIVATE-MARKER','synthetic_query')) for k in labels))
                check('all_original_queue_labels_and_exact_ids_preserved',[(i['id'],i['label']) for i in snap()['queuedJobs']]==[(ids[k],labels[k]) for k in labels])
                check('all_actual_row_title_native_positive_and_two_lines',all(m['labels'] and all(l['requested'][0]>l['padding'] and l['requested'][0]<=l['actual'][2]+2 and (not l['isTitle'] or l['actual'][3]<=2*l['lineHeight']+8) for l in m['labels']) for k,m in measurements.items() if k in labels))
                check('all_actual_actions_44px_and_reachable',all(w['hit'] and min(w['actual'][2:])>=44 for k,m in measurements.items() if k in labels for w in m['actions']))
                check('all_titles_source_actions_co_visible_no_overlap',all(measurements[k]['sameAnchorWheel'] is not None and disjoint(measurements[k]) for k in labels))
                # Unchanged queue ticks neither rebuild rows nor remeasure
                # queue labels. Probe method observation is read-only.
                settle(.18)
                projectors=getattr(app,'_galaxy_queue_label_projectors',{})
                before={k:(row(k),tuple(labels_in_row(k)),tuple(visible_strings(k))) for k in labels}
                originals={p:p.probe.configure for p in projectors.values()};calls=[]
                try:
                    for p,method in originals.items():
                        def observe(*a,_method=method,**kw):calls.append(1);return _method(*a,**kw)
                        p.probe.configure=observe
                    settle(1.1)
                finally:
                    for p,method in originals.items():p.probe.configure=method
                check('stable_queue_no_probe_work_no_row_rebuild',not calls and all(before[k]==(row(k),tuple(labels_in_row(k)),tuple(visible_strings(k))) for k in labels))
                if args.scale<2 and args.geometry=='1366x900':
                    target=action('F','remove');previous=row('F');assert reach([target]) is not None
                    target.focus_force();settle(.06);events=[]
                    target.bind('<Unmap>',lambda e:events.append('unmap') if e.widget is target else None,add='+')
                    target.bind('<FocusOut>',lambda e:events.append('focusout') if e.widget is target else None,add='+')
                    app.geometry('1020x720+5+5');settle(.22)
                    check('compact_resize_keeps_exact_row_button_focus',row('F') is previous and action('F','remove') is target and app.focus_get() is target and reach([target]) is not None)
                    check('compact_resize_retains_middle_and_duplicate_codes','RED' in texts('A')[0] and 'BLUE' in texts('B')[0] and bool(codes['E'] and codes['F']) and token('E')==codes['E'] and token('F')==codes['F'])
                    shot('compact-resize-collision-identity')
                    app.geometry(args.geometry+'+5+5');settle(.22)
                    check('wide_restore_same_row_button_focus_no_events',row('F') is previous and action('F','remove') is target and app.focus_get() is target and reach([target]) is not None and not events)
                    check('wide_restore_exact_duplicate_codes',bool(codes['E'] and codes['F']) and token('E')==codes['E'] and token('F')==codes['F'])
                    measurements['resize_events']=list(events);shot('wide-restored-collision-identity')
                task_center_test(codes)
                # B/F operations exercise actual exact IDs even on first RED.
                moved=click(action('B','up')) and await_order('BAEFGH')
                check('real_mouse_reorders_only_B',moved)
                if moved:
                    back=key(action('B','down'),'space') and await_order('ABEFGH')
                    check('real_keyboard_reorders_B_back',back)
                moved_F=key(action('F','up'),'space') and await_order('ABFEGH')
                check('real_keyboard_reorders_exact_identical_F',moved_F)
                if moved_F:
                    wait(lambda:getattr(app,'_galaxy_queue_focus_timer',None) is None)
                    check('duplicate_short_code_stable_after_exact_reorder',bool(codes['E'] and codes['F']) and token('E')==codes['E'] and token('F')==codes['F'])
                    check('reorder_focus_keeps_exact_F_action',app.focus_get() is action('F','up'))
                    removed_F=key(action('F','remove'),'space') and await_order('ABEGH') and row('F') is None
                    check('real_keyboard_remove_only_F_not_identical_E',removed_F)
                    if removed_F:
                        settle(.18)
                        current_width=title_source('E')[0].winfo_width()
                        measurements['resolved_E_width']={'solo':base_E_width,'current':current_width,'shown':texts('E')}
                        check('resolved_duplicate_returns_exact_original_E_display',
                              (texts('E')==base_E if current_width==base_E_width else texts('E')[0]==labels['E'])
                              and not token('E') and '同名' not in ' '.join(visible_strings('E')))
                        shot('duplicate-resolved-original-E')
                removed_B=click(action('B','remove')) and await_order('AEGH') and row('B') is None
                check('real_mouse_remove_only_B_not_A',removed_B)
                if removed_B:
                    settle(.18)
                    current_width=title_source('A')[0].winfo_width()
                    measurements['resolved_A_width']={'solo':base_A_width,'current':current_width,'shown':texts('A')}
                    # The vertical scrollbar can change the actual text column
                    # after admissions/removal. Compare exact pre-collision
                    # display only at the same width; otherwise verify against
                    # actual native-font R115 base projection at this column.
                    if current_width==base_A_width:
                        restored_base=(texts('A')==base_A)
                    else:
                        from _desktop_ui_impl import _queue_display_projection
                        w=title_source('A')[0];font=tkfont.Font(master=app,font=w.cget('font'))
                        width=max(1,current_width-2-2*sum(w.winfo_pixels(w.cget(n)) for n in ('padx','borderwidth','highlightthickness'))-2)
                        base,_=_queue_display_projection(labels['A'],width,font.measure,2,lambda _:False)
                        restored_base=(texts('A')[0]==base)
                    check('resolved_middle_collision_returns_exact_original_A_display',restored_base and not token('A'))
                    shot('middle-collision-resolved-A')
                check('original_task_ids_after_real_operations',order()==expected('AEGH'))
                resolved_code_lookup(codes['E'],codes['F'])
                short_collision_test()
                different_unreliable_middle_collision_test()
                check('no_actual_worker_or_network',not dispatches and not app.running and snap()['queuePaused'])
                check('zero_tk_callback_errors',not errors)
            except BaseException as exc:
                report['exception']=repr(exc);shot('exception')
            finally:app.after(10,app.quit)
        try:
            with patch.object(engine,'YoutubeDL',ForbiddenTransfer),patch.object(engine,'external_ytdlp_path',return_value=None),patch.object(engine,'_validated_source_url',side_effect=lambda u:u if u in owns else (_ for _ in ()).throw(AssertionError('unowned'))):
                app.after(120,sequence);app.mainloop()
        finally:pointer.close();app.cancel_event.set();app.destroy()
        report.update(sourceCommit=commit,sourceTree=tree_sha,theme=args.theme,scale=args.scale,geometry=args.geometry,
                      checks=checks,measurements=measurements,errors=errors,dispatches=dispatches,
                      passed=bool(checks) and all(checks.values()) and not errors and not dispatches and 'exception' not in report)
        (args.out/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2))
        print(json.dumps({'checks':checks,'errors':errors,'exception':report.get('exception'),'passed':report['passed']},ensure_ascii=False));return 0 if report['passed'] else 1

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source',type=Path,default=Path(__file__).resolve().parents[1]);parser.add_argument('--expect-commit');parser.add_argument('--out',type=Path,required=True)
    parser.add_argument('--theme',choices=('light','dark'),required=True);parser.add_argument('--scale',type=float,required=True);parser.add_argument('--geometry',required=True)
    raise SystemExit(run(parser.parse_args()))
