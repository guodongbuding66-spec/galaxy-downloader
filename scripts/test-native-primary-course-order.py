"""Real SQLite/API and native main Course tab authoritative order contract.

Reuses the exact nine owned document identities and provider/insertion order
from test-native-course-navigation-order.py. Also exercises a real manual
course with no public ordinal, preserving its original stored order. Only
fixture UUID generation is controlled, never the read API or the widgets.
"""
from __future__ import annotations

import argparse
import copy
import json
import os
from pathlib import Path
import runpy
import socket
import sys
import tempfile
import time
import tkinter as tk
from tkinter import ttk
from types import SimpleNamespace
from unittest.mock import patch
from uuid import UUID
from PIL import ImageGrab


def run(args):
    source=args.source.resolve();sys.path[:0]=[str(source/'scripts'),str(source/'local-engine')]
    fixture=runpy.run_path(str(source/'scripts/test-native-course-navigation-order.py'))
    INSERTION,GROUPS,POSITION,ID,ORDER=[fixture[n] for n in ('INSERTION','GROUPS','POSITION','ID','ORDER')]
    source_identity=fixture['source_identity'];before=source_identity(source)
    assert before['clean'] and before['commit']==args.expect_commit and before['tree']==args.expect_tree
    out=args.out.resolve();out.mkdir(parents=True,exist_ok=False)
    report={'scope':__doc__,'sourceBefore':before,'geometry':args.geometry,'theme':args.theme,'scale':args.scale,
            'contractOnly':args.contract_only,'expectedOrder':ORDER,'checks':{},'observations':{},'screenshots':[],
            'physicalRowClicks':[],'callbackErrors':[],'forbiddenCalls':[],'passed':False}
    def check(name,value):
        report['checks'][name]=bool(value);print('PASS' if value else 'FAIL',name,flush=True)
    def forbidden(*aa,**kw):
        report['forbiddenCalls'].append('unexpected network/browser');raise AssertionError('Owned local course fixture only')
    root=pointer=None
    try:
        with tempfile.TemporaryDirectory(prefix='owned-primary-course-order-') as tmp:
            base=Path(tmp)
            from native_test_runtime import isolated_runtime
            os.environ.update(isolated_runtime(base/'runtime'))
            for key,name in (('HOME','home'),('XDG_CONFIG_HOME','config'),('XDG_CACHE_HOME','cache'),
                             ('XDG_DATA_HOME','data-home'),('XDG_STATE_HOME','state-home')):
                p=base/name;p.mkdir();os.environ[key]=str(p)
            os.environ.update({key:'http://127.0.0.1:9' for key in ('HTTP_PROXY','HTTPS_PROXY','ALL_PROXY','http_proxy','https_proxy','all_proxy')})
            os.environ.update(NO_PROXY='127.0.0.1,localhost',no_proxy='127.0.0.1,localhost')
            from desktop_appearance import save_mode
            save_mode(args.theme)
            import desktop_learning,desktop_course_resume,course_workspace
            from media_library import sync_media_library,list_media_items,resolve_media_item_path
            from course_structure import upsert_course_section,set_course_item_metadata
            downloads=base/'downloads';downloads.mkdir()
            api=desktop_learning._api(SimpleNamespace(default_download_dir=lambda:downloads));ctx=api.context
            assert all(p.resolve().is_relative_to(base) for p in (ctx.data_dir(),ctx.state_dir(),ctx.default_download_dir()))
            with (patch.object(desktop_course_resume.webbrowser,'open_new_tab',forbidden),
                  patch.object(socket,'getaddrinfo',forbidden),patch.object(socket,'create_connection',forbidden),
                  patch.object(socket.socket,'connect',forbidden),patch.object(socket.socket,'connect_ex',forbidden)):
                files={n:downloads/f'owned-{n}.txt' for n in INSERTION}
                for n,p in files.items():p.write_text(f'Owned local lesson document {n}\n',encoding='utf-8')
                count=sync_media_library(ctx,[{'state':'completed','filePath':str(p),'fileName':p.name,'label':f'Owned lesson {n}'} for n,p in files.items()])
                media={r['fileName']:r['id'] for r in list_media_items(ctx)}
                check('nine_actual_owned_files_indexed',count==len(files)==len(media)==9 and all(
                      resolve_media_item_path(ctx,media[p.name])==p.resolve() for p in files.values()))
                course=api.create_course({'name':'Owned Provider Order'})['course'];course_id=course['id']
                sections={letter:upsert_course_section(ctx,course_id,provider_section_id=f'owned:{letter}',
                         title=f'Owned Chapter {letter}',position=i)['id'] for letter,i in (('B',20),('A',10))}
                progress={n:i+1 for i,n in enumerate(ORDER)}
                for n in INSERTION:
                    with patch.object(course_workspace,'uuid',SimpleNamespace(uuid4=lambda:UUID(hex=ID[n]))):
                        item=api.add_item(course_id,{'mediaId':media[files[n].name]})['item']
                    assert item['id']==ID[n]
                    set_course_item_metadata(ctx,ID[n],section_id=sections.get(n[0],''),
                                             provider_item_id='owned:'+n,provider_position=POSITION[n])
                    api.set_progress(ID[n],{'progressSeconds':progress[n],'completed':False})
                legacy=api.create_course({'name':'Owned Legacy Manual Order'})['course'];legacy_id=legacy['id']
                legacy_names=('A3','A1','A2');legacy_ids=('e4'+'0'*30,'24'+'0'*30,'84'+'0'*30)
                for n,ident in zip(legacy_names,legacy_ids):
                    with patch.object(course_workspace,'uuid',SimpleNamespace(uuid4=lambda:UUID(hex=ident))):
                        item=api.add_item(legacy_id,{'mediaId':media[files[n].name]})['item']
                    assert item['id']==ident
                assert course_workspace.course_database_path(ctx).is_file()
                payload=api.items(course_id,limit=5000);legacy_payload=api.items(legacy_id,limit=5000)
                model={r['id']:r for r in payload['items']}
                expected_roots=['section:'+sections['A'],'section:'+sections['B'],'section:unsectioned']
                expected_by_root={key:['item:'+ID[n] for n in names] for key,names in zip(expected_roots,GROUPS.values())}
                expected_titles={key:[f'Owned lesson {n}' for n in names] for key,names in zip(expected_roots,GROUPS.values())}
                legacy_rows=['item:'+i for i in legacy_ids]
                check('actual_api_ordinal_chain_and_storage_order_independent',
                      [r['id'] for r in payload['items']]==[ID[n] for n in INSERTION]
                      and [model[ID[n]]['courseItemIndex'] for n in ORDER]==list(range(1,10))
                      and [r['id'] for r in payload['sections']]==[sections['A'],sections['B']]
                      and all(model[ID[n]]['previousItemId']==(ID[ORDER[i-1]] if i else '')
                              and model[ID[n]]['nextItemId']==(ID[ORDER[i+1]] if i+1<len(ORDER) else '')
                              and model[ID[n]]['progressSeconds']==progress[n] for i,n in enumerate(ORDER)))
                check('actual_legacy_course_has_no_ordinal_and_preserves_stored_order',legacy_payload['sections']==[]
                      and [r['id'] for r in legacy_payload['items']]==list(legacy_ids)
                      and sorted(legacy_ids)!=list(legacy_ids)
                      and all('courseItemIndex' not in r for r in legacy_payload['items']))
                copied=copy.deepcopy(payload);legacy_copied=copy.deepcopy(legacy_payload)
                built=desktop_learning.build_course_tree_rows(payload['sections'],payload['items'])
                legacy_built=desktop_learning.build_course_tree_rows(legacy_payload['sections'],legacy_payload['items'])
                report['observations']['actualApiRows']=payload['items']
                report['observations']['actualPrimaryModel']=[{k:r[k] for k in ('kind','key','parent','title')} for r in built]
                check('actual_primary_model_section_order',[r['key'] for r in built if r['kind']=='section']==expected_roots)
                for group,key in zip(GROUPS,expected_roots):
                    rows=[r for r in built if r['kind']=='item' and r['parent']==key]
                    check('actual_primary_model_exact_group_'+group,[r['key'] for r in rows]==expected_by_root[key]
                          and [r['title'] for r in rows]==expected_titles[key])
                check('actual_primary_model_legacy_original_order',[r['key'] for r in legacy_built if r['kind']=='item']==legacy_rows)
                check('actual_primary_model_does_not_mutate_api_payload',payload==copied and legacy_payload==legacy_copied)
                if not args.contract_only:
                    h=runpy.run_path(str(source/'scripts/test-native-media-cleanup-batch-ui.py'))
                    descendants,bounds=h['descendants'],h['bounds']
                    root=tk.Tk();root.tk.call('tk','scaling',args.scale)
                    sw,sh=root.winfo_screenwidth(),root.winfo_screenheight();root.geometry(f'{min(1200,sw-10)}x{min(800,sh-10)}+0+0')
                    root.report_callback_exception=lambda *exc:report['callbackErrors'].append(str(exc[1]))
                    root.tk.createcommand('bgerror',lambda msg:report['callbackErrors'].append(str(msg)))
                    import desktop_native_v17 as native,desktop_ui
                    native.ui=desktop_ui;root.configure(bg=desktop_ui.BG);root.option_add('*Font','{Segoe UI} 11');native._configure_styles(root)
                    root._advanced_panel=tk.Frame(root,bg=desktop_ui.BG);root._advanced_panel.pack(fill='x',padx=18,pady=16)
                    desktop_learning._add_learning_entry(root,ctx);pointer=h['Pointer']()
                    def settle(seconds=.12):
                        until=time.monotonic()+seconds
                        while time.monotonic()<until:root.update();time.sleep(.005)
                    def click_xy(x,y):
                        assert 0<=x<sw and 0<=y<sh
                        assert pointer.xtst.XTestFakeMotionEvent(pointer.d,-1,int(x),int(y),0)
                        assert pointer.xtst.XTestFakeButtonEvent(pointer.d,1,1,0)
                        assert pointer.xtst.XTestFakeButtonEvent(pointer.d,1,0,0)
                        pointer.x11.XSync(pointer.d,0);settle(.14)
                    root.focus_force();settle(.2)
                    entry=next(w for w in descendants(root._advanced_panel) if isinstance(w,tk.Button) and w.cget('text')=='打开学习中心')
                    pointer.click(entry);settle(.2)
                    dialog=root._learning_workspace_window;assert dialog.winfo_viewable()
                    dialog.geometry(args.geometry+'+5+5');dialog.focus_force();settle(.3)
                    notebook=next(w for w in descendants(dialog) if isinstance(w,ttk.Notebook))
                    tab_id=next(t for t in notebook.tabs() if notebook.tab(t,'text')=='课程');tab=dialog.nametowidget(tab_id)
                    tab_index=notebook.index(tab_id);candidates=[]
                    for y in range(2,min(notebook.winfo_height(),75),3):
                        xs=[]
                        for x in range(2,notebook.winfo_width()-2,4):
                            try:
                                if notebook.index(f'@{x},{y}')==tab_index:xs.append(x)
                            except tk.TclError:pass
                        if xs:candidates.append((len(xs),y,xs))
                    assert candidates
                    _,y,xs=max(candidates);click_xy(notebook.winfo_rootx()+xs[len(xs)//2],notebook.winfo_rooty()+y)
                    course_list=next(w for w in descendants(tab) if isinstance(w,tk.Listbox))
                    tree=next(w for w in descendants(tab) if isinstance(w,ttk.Treeview) and tuple(w['columns'])==('progress',))
                    edit=next(w.master for w in descendants(tab) if isinstance(w,tk.Label) and w.cget('text')=='进度(s)')
                    progress_field=next(w for w in edit.winfo_children() if isinstance(w,tk.Entry))
                    check('actual_course_tab_and_owned_table',notebook.select()==tab_id and tab.winfo_viewable()
                          and tree.winfo_toplevel() is dialog and tree.winfo_viewable()
                          and str(tree).startswith(str(tab)+'.'))
                    def choose_course(record):
                        entries=list(course_list.get(0,'end'));idx=next(i for i,v in enumerate(entries) if v.startswith(record['name']+' · '))
                        course_list.see(idx);settle(.06);x,y,w,h=course_list.bbox(idx)
                        px=course_list.winfo_rootx()+min(x+16,course_list.winfo_width()-5);py=course_list.winfo_rooty()+y+h//2
                        assert course_list.nearest(y+h//2)==idx and root.winfo_containing(px,py) is course_list
                        click_xy(px,py);assert course_list.curselection()==(idx,)
                        return idx
                    def snapshot():
                        return {'roots':list(tree.get_children()),'groups':[{ 'root':sec,'title':tree.item(sec,'text'),
                            'rows':[{'id':row,'title':tree.item(row,'text'),'position':tree.index(row),'bbox':list(tree.bbox(row,'#0'))}
                                    for row in tree.get_children(sec)]}for sec in tree.get_children()],
                            'selection':list(tree.selection()),'cursor':str(tree.focus()),'progress':progress_field.get(),
                            'courseSelection':list(course_list.curselection())}
                    def shot(name):
                        box=bounds(dialog);assert 0<=box[0]<box[2]<=sw and 0<=box[1]<box[3]<=sh
                        ImageGrab.grab(xdisplay=os.environ['DISPLAY'],bbox=box).save(out/(name+'.png'));report['screenshots'].append(name+'.png')
                    click_events=[]
                    report['observations']['rowClickEvents']=click_events
                    report['observations']['nativeTreeviewClickBindings']={pattern:tree.bind_class('Treeview',pattern)
                        for pattern in ('<Button-1>','<Double-Button-1>','<ButtonRelease-1>')}
                    def observe_row_event(kind,event):
                        # Read-only widget-tag observer. Never return 'break'
                        # or change the existing native Treeview class action.
                        click_events.append({'kind':kind,'time':event.time,'serial':event.serial,
                            'x':event.x,'y':event.y,'rootX':event.x_root,'rootY':event.y_root,
                            'sendEvent':bool(event.send_event),'row':tree.identify_row(event.y),
                            'selectionBeforeClass':list(tree.selection())})
                    for pattern,kind in (('<Button-1>','single-press'),('<Double-Button-1>','double-press'),
                                         ('<Triple-Button-1>','triple-press'),('<ButtonRelease-1>','release')):
                        tree.bind(pattern,lambda event,kind=kind:observe_row_event(kind,event),add='+')
                    last_click_at=None
                    last_press_time=None
                    # Compact view scrolling can put consecutive *different*
                    # logical lessons at exactly the same physical pixel.
                    # Isolate real user single clicks beyond Tk's multi-click
                    # interval instead of accidentally testing a double/triple
                    # click on a leaf, whose stock action is only expansion.
                    minimum_single_click_gap=1.15
                    report['observations']['minimumIndependentClickGapSeconds']=minimum_single_click_gap
                    def click_lesson(name):
                        nonlocal last_click_at,last_press_time
                        if last_click_at is not None:
                            remaining=minimum_single_click_gap-(time.monotonic()-last_click_at)
                            if remaining>0:settle(remaining)
                        iid='item:'+ID[name];tree.see(iid);settle(.08);box=tree.bbox(iid,'#0');assert box
                        x,y,w,h=box;px=tree.winfo_rootx()+x+min(w-2,44);py=tree.winfo_rooty()+y+h//2
                        hit=(w>2 and h>2 and 0<=y<y+h<=tree.winfo_height() and tree.identify_row(y+1)==iid
                             and tree.identify_row(y+h-2)==iid and root.winfo_containing(px,py) is tree
                             and tree.identify_row(y+h//2)==iid)
                        assert hit,(iid,box,tree.winfo_height())
                        event_start=len(click_events)
                        click_at=time.monotonic()
                        wall_gap=None if last_click_at is None else click_at-last_click_at
                        last_click_at=click_at
                        click_xy(px,py)
                        actual_events=click_events[event_start:]
                        press_events=[e for e in actual_events if e['kind'].endswith('-press')]
                        tk_gap=None
                        if len(press_events)==1 and isinstance(press_events[0]['time'],int):
                            press_time=press_events[0]['time']
                            tk_gap=None if last_press_time is None else (press_time-last_press_time)%(2**32)
                            last_press_time=press_time
                        independent=(len(actual_events)==2 and [e['kind'] for e in actual_events]==['single-press','release']
                                     and all(e['row']==iid and e['rootX']==px and e['rootY']==py and not e['sendEvent']
                                             for e in actual_events)
                                     and isinstance(actual_events[0]['time'],int)
                                     and (wall_gap is None or (wall_gap>=minimum_single_click_gap and tk_gap is not None
                                                              and tk_gap>=1000)))
                        observed={'lesson':name,'id':iid,'parent':tree.parent(iid),'index':tree.index(iid),'bbox':list(box),
                                  'hit':hit,'physicalPoint':[px,py],'realEvents':actual_events,
                                  'wallGapSeconds':wall_gap,'tkGapMilliseconds':tk_gap,'independentSingleClick':independent,
                                  'selection':list(tree.selection()),'cursor':str(tree.focus()),'progress':progress_field.get()}
                        report['physicalRowClicks'].append(observed)
                        check('actual_physical_lesson_click_identity_'+name,independent and observed['selection']==[iid]
                              and observed['cursor']==iid and observed['progress']==str(progress[name]))
                    choose_course(course);initial=snapshot();report['observations']['initial']=initial
                    check('actual_primary_visible_section_order',initial['roots']==expected_roots)
                    for group,key,record in zip(GROUPS,expected_roots,initial['groups']):
                        check('actual_primary_visible_group_order_'+group,record['root']==key
                              and [r['id'] for r in record['rows']]==expected_by_root[key]
                              and [r['title'] for r in record['rows']]==expected_titles[key]
                              and [r['position'] for r in record['rows']]==list(range(3)))
                    check('actual_primary_initial_selection_ordinal_one',initial['selection']==['item:'+ID[ORDER[0]]]
                          and initial['progress']==str(progress[ORDER[0]]))
                    shot('01-actual-primary-initial')
                    for group,names in GROUPS.items():
                        for n in names:click_lesson(n)
                        # Capture actual group at its provider-defined end; no
                        # fabricated widget rows or programmatic selection.
                        shot('02-primary-'+group)
                    choose_course(legacy);legacy_actual=snapshot();report['observations']['legacyActual']=legacy_actual
                    check('actual_primary_real_legacy_switch_and_original_order',legacy_actual['roots']==['section:unsectioned']
                          and [r['id'] for r in legacy_actual['groups'][0]['rows']]==legacy_rows
                          and [r['title'] for r in legacy_actual['groups'][0]['rows']]==[f'Owned lesson {n}' for n in legacy_names]
                          and legacy_actual['selection']==[legacy_rows[0]] and not any(tree.exists('item:'+i) for i in ID.values()))
                    shot('03-real-legacy-course')
                    choose_course(course);returned=snapshot();report['observations']['returned']=returned
                    check('actual_primary_switch_back_keeps_full_authoritative_order_and_identity',returned['roots']==expected_roots
                          and [r['id'] for g in returned['groups'] for r in g['rows']]==['item:'+ID[n] for n in ORDER]
                          and returned['selection']==['item:'+ID[ORDER[0]]] and not any(tree.exists(i) for i in legacy_rows))
                    shot('04-returned-primary-course')
                    pointer.close();pointer=None;root.destroy();root=None
                check('real_database_readback_unchanged_by_order_and_selection',api.items(course_id,limit=5000)==copied
                      and api.items(legacy_id,limit=5000)==legacy_copied
                      and all(not api.notes(ident)['notes'] for ident in (*ID.values(),*legacy_ids)))
        report['sourceAfter']=source_identity(source);check('source_unchanged',report['sourceAfter']==before)
        check('no_network_browser_or_callback_errors',not report['forbiddenCalls'] and not report['callbackErrors'])
        report['passed']=all(report['checks'].values())
    except BaseException:
        import traceback
        report['exception']=traceback.format_exc()
        if root is not None:
            try:ImageGrab.grab(xdisplay=os.environ['DISPLAY']).save(out/'99-exception.png')
            except Exception:pass
        raise
    finally:
        if pointer is not None:pointer.close()
        if root is not None:root.destroy()
        (out/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
        print(json.dumps({'passed':report['passed'],'checks':len(report['checks']),
                          'failed':[k for k,v in report['checks'].items() if not v]},ensure_ascii=False))
    return 0 if report['passed'] else 1


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--source',type=Path,default=Path(__file__).resolve().parents[1]);p.add_argument('--expect-commit',required=True);p.add_argument('--expect-tree',required=True)
    p.add_argument('--out',type=Path,required=True);p.add_argument('--theme',choices=('light','dark'),default='light');p.add_argument('--scale',type=float,default=1.3333)
    p.add_argument('--geometry',default='1120x760');p.add_argument('--contract-only',action='store_true');raise SystemExit(run(p.parse_args()))
