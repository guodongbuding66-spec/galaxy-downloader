"""Real SQLite course order and native Treeview navigation regression.

Only the UUID source used when creating owned lesson entries is controlled,
so lexical-ID order cannot accidentally equal their independent lesson order.
Uses the production API and XTest controls. No browser, download or network.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import runpy
import socket
import subprocess
import sys
import tempfile
import time
import tkinter as tk
from tkinter import ttk
from types import SimpleNamespace
from unittest.mock import patch
from uuid import UUID
from PIL import ImageGrab

# Intentionally mutually different actual stored order, provider order and
# lexical UUID order. Missing positions and equal positive positions occur
# in real imported courses; equal positions keep stored insertion order.
INSERTION = ('A3','B3','U2','A1','B1','U3','A2','B2','U1')
GROUPS = {'A': ('A1','A2','A3'), 'B': ('B1','B2','B3'), 'U': ('U3','U1','U2')}
POSITION = {'A1':10,'A2':20,'A3':30,'B1':7,'B2':7,'B3':0,'U1':3,'U2':0,'U3':3}
ID = {f'{letter}{n}': digit+str(i)+'0'*30 for i,letter in enumerate('ABU',1)
      for n,digit in ((1,'f'),(2,'1'),(3,'8'))}
ORDER = tuple(name for group in GROUPS.values() for name in group)


def source_identity(source):
    def git(*args):
        return subprocess.check_output(['git','-C',str(source),*args],text=True).strip()
    return {'commit':git('rev-parse','HEAD'),'tree':git('rev-parse','HEAD^{tree}'),
            'clean':not bool(git('status','--porcelain'))}


def run(args):
    source=args.source.resolve(); before=source_identity(source)
    assert before['clean'] and (not args.expect_commit or before['commit']==args.expect_commit)
    assert not args.expect_tree or before['tree']==args.expect_tree
    sys.path[:0]=[str(source/'scripts'),str(source/'local-engine')]
    out=args.out.resolve(); out.mkdir(parents=True,exist_ok=False)
    report={'sourceBefore':before,'scope':__doc__,'contractOnly':args.contract_only,
            'geometry':args.geometry,'theme':args.theme,'scale':args.scale,
            'expectedOrder':ORDER,'expectedIds':ID,'checks':{},'fixture':{},'screenshots':[],
            'actualNavigation':[],'forbiddenCalls':[],'callbackErrors':[],'passed':False}

    def check(name,value):
        report['checks'][name]=bool(value)
        print('PASS' if value else 'FAIL',name,flush=True)
    def forbidden(*aa,**kw):
        report['forbiddenCalls'].append('unexpected network/browser'); raise AssertionError('Only owned local lessons permitted')

    root=pointer=None
    try:
        with tempfile.TemporaryDirectory(prefix='owned-course-order-') as tmp:
            base=Path(tmp)
            from native_test_runtime import isolated_runtime
            os.environ.update(isolated_runtime(base/'runtime'))
            for key,name in (('HOME','home'),('XDG_CONFIG_HOME','config'),('XDG_CACHE_HOME','cache'),
                             ('XDG_DATA_HOME','data-home'),('XDG_STATE_HOME','state-home')):
                path=base/name; path.mkdir(); os.environ[key]=str(path)
            os.environ.update({key:'http://127.0.0.1:9' for key in
                               ('HTTP_PROXY','HTTPS_PROXY','ALL_PROXY','http_proxy','https_proxy','all_proxy')})
            os.environ.update(NO_PROXY='127.0.0.1,localhost',no_proxy='127.0.0.1,localhost')
            from desktop_appearance import save_mode
            save_mode(args.theme)
            import desktop_learning, desktop_course_resume, desktop_learning_navigation, course_workspace
            from media_library import sync_media_library,list_media_items,resolve_media_item_path
            from course_structure import upsert_course_section,set_course_item_metadata
            from headless_learning_resume import resolve_headless_course_resume
            downloads=base/'downloads'; downloads.mkdir()
            api=desktop_learning._api(SimpleNamespace(default_download_dir=lambda:downloads)); ctx=api.context
            assert all(path.resolve().is_relative_to(base) for path in
                       (ctx.data_dir(),ctx.state_dir(),ctx.default_download_dir()))
            files={name:downloads/f'owned-{name}.txt' for name in INSERTION}
            for name,path in files.items():
                path.write_text(f'Owned local lesson document {name}\n',encoding='utf-8')
            with (patch.object(desktop_course_resume.webbrowser,'open_new_tab',forbidden),
                  patch.object(socket,'getaddrinfo',forbidden),patch.object(socket,'create_connection',forbidden),
                  patch.object(socket.socket,'connect',forbidden),patch.object(socket.socket,'connect_ex',forbidden)):
                count=sync_media_library(ctx,[{'state':'completed','filePath':str(path),'fileName':path.name,
                                        'label':f'Owned lesson {name}'} for name,path in files.items()])
                media={row['fileName']:row['id'] for row in list_media_items(ctx)}
                check('nine_actual_owned_files_indexed',count==len(files)==len(media)==9
                      and all(resolve_media_item_path(ctx,media[path.name])==path.resolve() for path in files.values()))
                course=api.create_course({'name':'Owned Provider Order'})['course']; course_id=course['id']
                # B is created before A so creation order cannot masquerade as section order.
                sections={letter:upsert_course_section(ctx,course_id,provider_section_id=f'owned:{letter}',
                          title=f'Owned Chapter {letter}',position=i)['id'] for letter,i in (('B',20),('A',10))}
                for name in INSERTION:
                    # Narrow UUID injection into this module only, during the
                    # real add call; no changes to read API or widgets.
                    with patch.object(course_workspace,'uuid',SimpleNamespace(uuid4=lambda:UUID(hex=ID[name]))):
                        item=api.add_item(course_id,{'mediaId':media[files[name].name]})['item']
                    assert item['id']==ID[name],(name,item['id'])
                    set_course_item_metadata(ctx,ID[name],section_id=sections.get(name[0],''),
                                             provider_item_id='owned:'+name,provider_position=POSITION[name])
                assert course_workspace.course_database_path(ctx).is_file()
                payload=api.items(course_id,limit=5000); model={row['id']:row for row in payload['items']}
                report['fixture']={'storedOrder':[row['id'] for row in payload['items']],
                    'sections':payload['sections'],'modelRows':payload['items'],
                    'lexicalOrders':{group:sorted(ID[name] for name in names) for group,names in GROUPS.items()}}
                check('real_storage_and_provider_order_are_deliberately_distinct',
                      [row['id'] for row in payload['items']]==[ID[name] for name in INSERTION]
                      and [row['position'] for row in payload['items']]==list(range(1,10))
                      and all(sorted(ID[n] for n in names)!=[ID[n] for n in names] for names in GROUPS.values())
                      and all(model[ID[n]]['providerPosition']==POSITION[n] for n in ID))
                check('real_api_section_order_and_counts',
                      [row['id'] for row in payload['sections']]==[sections['A'],sections['B']]
                      and [row['itemCount'] for row in payload['sections']]==[3,3]
                      and payload['sections'][0]['nextSectionId']==sections['B']
                      and payload['sections'][1]['previousSectionId']==sections['A'])
                check('real_api_exact_section_indices_and_local_targets',all(
                      model[ID[name]]['sectionId']==sections[letter]
                      and model[ID[name]]['sectionItemIndex']==i+1
                      and model[ID[name]]['sectionItemCount']==3
                      and model[ID[name]]['previousSectionItemId']==(ID[names[i-1]] if i else '')
                      and model[ID[name]]['nextSectionItemId']==(ID[names[i+1]] if i<2 else '')
                      for letter in ('A','B') for names in (GROUPS[letter],) for i,name in enumerate(names)))
                check('real_api_exact_global_previous_next_chain',all(
                      model[ID[name]]['previousItemId']==(ID[ORDER[i-1]] if i else '')
                      and model[ID[name]]['nextItemId']==(ID[ORDER[i+1]] if i+1<len(ORDER) else '')
                      for i,name in enumerate(ORDER)))
                check('owned_documents_are_not_playback_fixtures',resolve_headless_course_resume(api,course_id)['resume']['state']=='empty')
                report['fixture']['apiHasCourseItemIndex']=any('courseItemIndex' in row for row in payload['items'])
                course_detail=api.course_detail(course_id,item_limit=5000)
                detail_by_id={row['id']:row for row in course_detail['items']}
                check('api_items_and_course_detail_share_contiguous_authoritative_ordinals',
                      [model[ID[n]].get('courseItemIndex') for n in ORDER]==list(range(1,10))
                      and [detail_by_id[ID[n]].get('courseItemIndex') for n in ORDER]==list(range(1,10))
                      and [row['id'] for row in course_detail['items']]==[ID[n] for n in INSERTION]
                      and [row['id'] for row in api.items(course_id,limit=5000)['items']]==[ID[n] for n in INSERTION])
                # Use exactly the product sort used inside the rendered
                # tree. Keep API assertions independent of it above.
                for group,names in GROUPS.items():
                    real_group=[row for row in payload['items'] if row['id'] in {ID[n] for n in names}]
                    observed=[row['id'] for row in sorted(real_group,key=desktop_learning_navigation._item_sort_key)]
                    report['fixture'].setdefault('actualProductSort',{})[group]=observed
                    check('product_sort_matches_api_navigation_group_'+group,observed==[ID[n] for n in names])

                if not args.contract_only:
                    helper=runpy.run_path(str(source/'scripts/test-native-media-cleanup-batch-ui.py'))
                    descendants,bounds=helper['descendants'],helper['bounds']
                    root=tk.Tk(); root.tk.call('tk','scaling',args.scale); root.geometry('1200x800+0+0')
                    root.report_callback_exception=lambda *exc:report['callbackErrors'].append(str(exc[1]))
                    root.tk.createcommand('bgerror',lambda msg:report['callbackErrors'].append(str(msg)))
                    import desktop_native_v17 as native,desktop_ui
                    native.ui=desktop_ui; root.configure(bg=desktop_ui.BG); root.option_add('*Font','{Segoe UI} 11')
                    native._configure_styles(root)
                    root._advanced_panel=tk.Frame(root,bg=desktop_ui.BG); root._advanced_panel.pack(fill='x',padx=18,pady=16)
                    desktop_learning._add_learning_entry(root,ctx); root.update(); pointer=helper['Pointer']()
                    def settle(seconds=.12):
                        until=time.monotonic()+seconds
                        while time.monotonic()<until: root.update(); time.sleep(.005)
                    def click_xy(x,y):
                        assert 0<=x<root.winfo_screenwidth() and 0<=y<root.winfo_screenheight()
                        assert pointer.xtst.XTestFakeMotionEvent(pointer.d,-1,int(x),int(y),0)
                        assert pointer.xtst.XTestFakeButtonEvent(pointer.d,1,1,0)
                        assert pointer.xtst.XTestFakeButtonEvent(pointer.d,1,0,0)
                        pointer.x11.XSync(pointer.d,0); settle(.14)
                    root.focus_force(); settle(.15)
                    entry=next(w for w in descendants(root._advanced_panel) if isinstance(w,tk.Button) and w.cget('text')=='打开学习中心')
                    pointer.click(entry); settle(.2)
                    dialog=root._learning_workspace_window; assert dialog.winfo_viewable()
                    dialog.geometry(args.geometry+'+5+5'); dialog.focus_force(); settle(.3)
                    notebook=next(w for w in descendants(dialog) if isinstance(w,ttk.Notebook))
                    nav_id=next(tab for tab in notebook.tabs() if notebook.tab(tab,'text')=='导航 / 字幕'); nav_index=notebook.index(nav_id)
                    candidates=[]
                    for y in range(2,min(notebook.winfo_height(),75),3):
                        xs=[]
                        for x in range(2,notebook.winfo_width()-2,4):
                            try:
                                if notebook.index(f'@{x},{y}')==nav_index: xs.append(x)
                            except tk.TclError: pass
                        if xs: candidates.append((len(xs),y,xs))
                    assert candidates
                    _,y,xs=max(candidates); click_xy(notebook.winfo_rootx()+xs[len(xs)//2],notebook.winfo_rooty()+y)
                    assert notebook.select()==nav_id
                    tab=dialog.nametowidget(nav_id)
                    course_combo,section_combo=[w for w in descendants(tab) if isinstance(w,ttk.Combobox)]
                    tree=next(w for w in descendants(tab) if isinstance(w,ttk.Treeview))
                    controls={str(w.cget('text')):w for w in descendants(tab) if isinstance(w,tk.Button)}
                    previous,following,refresh=[controls[n] for n in ('← 上一课','下一课 →','刷新')]
                    def iid(name): return 'item:'+ID[name]
                    expected_roots=['section:'+sections['A'],'section:'+sections['B'],'section:unsectioned']
                    expected_flat=[iid(n) for n in ORDER]
                    def displayed(): return [row for sec in tree.get_children() for row in tree.get_children(sec)]
                    def selection(): return list(tree.selection())
                    def snapshot():
                        return {'course':course_combo.get(),'section':section_combo.get(),'rootRows':list(tree.get_children()),
                                'groups':[{ 'section':sec,'title':tree.item(sec,'text'),
                                            'children':[{'iid':row,'title':tree.item(row,'text'),'bbox':list(tree.bbox(row,'#0'))}
                                                        for row in tree.get_children(sec)]} for sec in tree.get_children()],
                                'flat':displayed(),'selection':selection(),'cursor':str(tree.focus()),
                                'previousEnabled':str(previous['state'])!='disabled','nextEnabled':str(following['state'])!='disabled'}
                    def shot(name):
                        box=bounds(dialog); assert 0<=box[0]<box[2]<=root.winfo_screenwidth() and 0<=box[1]<box[3]<=root.winfo_screenheight()
                        path=out/(name+'.png'); ImageGrab.grab(xdisplay=os.environ['DISPLAY'],bbox=box).save(path); report['screenshots'].append(path.name)
                    def click_item(name):
                        row=iid(name); tree.see(row); settle(.07); x,y,w,h=tree.bbox(row,'#0')
                        px,py=tree.winfo_rootx()+x+min(w-2,44),tree.winfo_rooty()+y+h//2
                        assert tree.winfo_containing(px,py) is tree and tree.identify_row(y+h//2)==row
                        click_xy(px,py); assert tree.selection()==(row,) and tree.focus()==row
                    def choose_section(index):
                        choices=tuple(section_combo['values']); target=choices[index]
                        section_combo.focus_force(); settle(.05)
                        l,t,r,b=bounds(section_combo); assert section_combo.winfo_containing(r-9,(t+b)//2) is section_combo
                        click_xy(r-9,(t+b)//2)
                        pop=section_combo.tk.call('ttk::combobox::PopdownWindow',str(section_combo)); assert int(root.tk.call('winfo','viewable',pop))
                        def paths(path):
                            for child in root.tk.splitlist(root.tk.call('winfo','children',path)):
                                yield child; yield from paths(child)
                        lb=next(c for c in paths(pop) if root.tk.call('winfo','class',c)=='Listbox')
                        assert str(root.tk.call(lb,'get',index))==target
                        root.tk.call(lb,'see',index); settle(.05)
                        x,y,w,h=map(int,root.tk.splitlist(root.tk.call(lb,'bbox',index)))
                        px=int(root.tk.call('winfo','rootx',lb))+x+min(w-1,20); py=int(root.tk.call('winfo','rooty',lb))+y+h//2
                        assert str(root.tk.call('winfo','containing',px,py))==str(lb)
                        click_xy(px,py); assert section_combo.get()==target and section_combo.current()==index
                    initial=snapshot(); report['initial']=initial
                    check('native_root_section_order_and_title',initial['rootRows']==expected_roots
                          and initial['groups'][0]['title'].startswith('Owned Chapter A')
                          and initial['groups'][1]['title'].startswith('Owned Chapter B')
                          and initial['groups'][2]['title']=='未分组课时')
                    for i,(group,names) in enumerate(GROUPS.items()):
                        rows=initial['groups'][i]['children']
                        check('native_exact_visible_group_order_'+group,[row['iid'] for row in rows]==[iid(n) for n in names]
                              and [row['title'] for row in rows]==[f'Owned lesson {n}' for n in names])
                    check('native_initial_selection_is_first_provider_lesson',initial['selection']==[iid(ORDER[0])]
                          and initial['cursor']==iid(ORDER[0]) and not initial['previousEnabled'] and initial['nextEnabled'])
                    shot('01-initial')
                    choose_section(1)
                    check('native_section_dropdown_selects_actual_first_b_lesson',tree.selection()==(iid('B1'),) and tree.focus()==iid('B1'))
                    shot('02-chapter-b-dropdown')
                    choose_section(2)
                    check('native_unsectioned_dropdown_selects_actual_first_lesson',tree.selection()==(iid('U3'),) and tree.focus()==iid('U3'))
                    shot('03-unsectioned-dropdown')
                    click_item(ORDER[0]); shot('04-click-first-lesson')
                    for direction,names,button in (('next',ORDER,following),('previous',tuple(reversed(ORDER)),previous)):
                        for old,new in zip(names,names[1:]):
                            # Real physical button plus current displayed
                            # neighbor. A valid API target must also be the
                            # adjoining displayed lesson in that direction.
                            before_sel=selection(); before_flat=displayed(); delta=1 if direction=='next' else -1
                            ix=before_flat.index(iid(old)); j=ix+delta; neighbor=before_flat[j] if 0<=j<len(before_flat) else None
                            assert str(button['state'])!='disabled'
                            pointer.click(button); settle(.13)
                            observed=snapshot(); report['actualNavigation'].append({'direction':direction,'from':old,'expectedTo':new,
                                  'beforeSelection':before_sel,'displayedNeighbor':neighbor,'after':observed})
                            check(f'native_{direction}_{old}_to_{new}_identity',before_sel==[iid(old)]
                                  and observed['selection']==[iid(new)] and observed['cursor']==iid(new))
                            check(f'native_{direction}_{old}_to_{new}_display_neighbor',neighbor==iid(new))
                            if old[0]!=new[0]: shot(f'{direction}-{old}-{new}-cross-section')
                        end=names[-1]; end_state=snapshot()
                        check(f'native_{direction}_endpoint_state',end_state['selection']==[iid(end)]
                              and not end_state['nextEnabled' if direction=='next' else 'previousEnabled'])
                    pointer.click(refresh); settle(.2)
                    refreshed=snapshot(); report['refreshed']=refreshed
                    check('native_refresh_stable_full_order_and_first_identity',refreshed['flat']==expected_flat
                          and refreshed['selection']==[iid(ORDER[0])] and refreshed['cursor']==iid(ORDER[0]))
                    shot('05-after-refresh')
                    pointer.close(); pointer=None; root.destroy(); root=None
        report['sourceAfter']=source_identity(source)
        check('source_unchanged',report['sourceAfter']==report['sourceBefore'])
        check('no_network_browser_or_callback_errors',not report['forbiddenCalls'] and not report['callbackErrors'])
        report['passed']=bool(report['checks']) and all(report['checks'].values())
    except BaseException:
        import traceback
        report['exception']=traceback.format_exc()
        if root is not None:
            try: ImageGrab.grab(xdisplay=os.environ['DISPLAY']).save(out/'99-exception.png')
            except Exception: pass
        raise
    finally:
        if pointer is not None: pointer.close()
        if root is not None: root.destroy()
        (out/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
        print(json.dumps({'passed':report['passed'],'checks':len(report['checks']),
                          'failed':[k for k,v in report['checks'].items() if not v],
                          'forbiddenCalls':report['forbiddenCalls']},ensure_ascii=False))
    return 0 if report['passed'] else 1


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--source',type=Path,default=Path(__file__).resolve().parents[1]); p.add_argument('--expect-commit'); p.add_argument('--expect-tree')
    p.add_argument('--out',type=Path,required=True); p.add_argument('--geometry',default='1120x760'); p.add_argument('--scale',type=float,default=1.3333)
    p.add_argument('--theme',choices=('light','dark'),default='light'); p.add_argument('--contract-only',action='store_true')
    raise SystemExit(run(p.parse_args()))
