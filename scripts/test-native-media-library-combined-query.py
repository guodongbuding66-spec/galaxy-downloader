"""Actual Tk media-library search/filter clicks across 200/201 and 500/501 rows.

Fixtures are own ordinary text files and silent WAV. Real SQLite. No external
download, real viewer launch, customer data, network or product test doubles.
"""
from __future__ import annotations
import argparse
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import time
import traceback
import tkinter as tk
from tkinter import ttk
import wave
from PIL import ImageGrab
from native_test_runtime import isolated_runtime

SOURCE=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(SOURCE/'local-engine'))
Input=runpy.run_path(str(SOURCE/'scripts/test-native-media-library-stable-filters.py'))['Input']

def run(a):
    def git(*args):
        return subprocess.check_output(['git','-C',str(SOURCE),*args],text=True).strip()
    commit,tree_hash=git('rev-parse','HEAD'),git('rev-parse','HEAD^{tree}')
    assert not a.expect_commit or a.expect_commit==commit
    assert not a.expect_tree or a.expect_tree==tree_hash
    assert not git('status','--porcelain')
    a.screens.mkdir(parents=True,exist_ok=False)
    checks={}; observations={}; errors=[]; hashes={}
    report={'sourceCommit':commit,'sourceTree':tree_hash,'geometry':a.geometry,'theme':a.appearance,
            'scale':a.tk_scale,'checks':checks,'observations':observations,'errors':errors,'passed':False}
    with tempfile.TemporaryDirectory(prefix='galaxy-r126-real-library-') as tmp:
        root=Path(tmp)
        os.environ.update(isolated_runtime(root/'runtime'))
        from desktop_appearance import save_mode
        save_mode(a.appearance)
        original=tk.Tk.__init__
        def scaled(widget,*aa,**kw):
            original(widget,*aa,**kw);widget.tk.call('tk','scaling',a.tk_scale)
        tk.Tk.__init__=scaled
        import entrypoint
        from desktop_hooks import show_desktop_presenter
        from media_library import sync_media_library,media_library_summary,resolve_media_item_path,list_media_items
        engine=entrypoint.engine
        app=engine.EngineWindow(None)
        app.geometry(('1366x900' if a.tk_scale<2 else '790x550')+'+0+0')
        app.report_callback_exception=lambda *exc: errors.append(str(exc[1]))
        app.tk.createcommand('bgerror',lambda s:errors.append(str(s)))
        inp=Input()
        dl=Path(engine.default_download_dir())
        dl.mkdir(parents=True,exist_ok=True)
        app.update()
        def settle(seconds=.12):
            until=time.monotonic()+seconds
            while time.monotonic()<until:
                app.update();time.sleep(.005)
        def walk(w):
            for c in w.winfo_children():
                yield c;yield from walk(c)
        def click(w,x=None,y=None):
            if x is None: x=w.winfo_rootx()+w.winfo_width()//2
            if y is None: y=w.winfo_rooty()+w.winfo_height()//2
            assert w.winfo_viewable() and app.winfo_containing(x,y)==w,(str(w),x,y)
            inp.click(x,y);settle()
        def choose(combo,value):
            click(combo,combo.winfo_rootx()+combo.winfo_width()-9,combo.winfo_rooty()+combo.winfo_height()//2)
            popup=str(combo.tk.call('ttk::combobox::PopdownWindow',str(combo)))
            def descend(path):
                for child in combo.tk.splitlist(combo.tk.call('winfo','children',path)):
                    yield str(child);yield from descend(child)
            lb=next(p for p in descend(popup) if str(combo.tk.call('winfo','class',p))=='Listbox')
            assert int(combo.tk.call('winfo','ismapped',lb))
            index=tuple(combo.cget('values')).index(value)
            combo.tk.call(lb,'see',index);settle(.06)
            x,y,w,h=map(int,combo.tk.splitlist(combo.tk.call(lb,'bbox',index)))
            px=int(combo.tk.call('winfo','rootx',lb))+x+w//2
            py=int(combo.tk.call('winfo','rooty',lb))+y+h//2
            assert str(combo.tk.call('winfo','containing',px,py))==lb
            inp.click(px,py);settle(.18)
            assert combo.get()==value
        def shot(name):
            settle(.05)
            ImageGrab.grab(xdisplay=os.environ['DISPLAY']).save(a.screens/(name+'.png'))
        def check(name,ok):
            checks[name]=bool(ok)
        def record(path,label,ts,duration=0):
            hashes[path]=hashlib.sha256(path.read_bytes()).hexdigest()
            return {'state':'completed','filePath':str(path),'fileName':path.name,'label':label,
                    'durationSeconds':duration,'finishedAt':ts}
        def docs(start,stop):
            rows=[]
            for i in range(start,stop):
                name=f'R126 shared document {i:03d}'
                path=dl/(name+'.txt')
                path.write_text(f'Own fixture {i}\n',encoding='utf-8')
                stamp=dt.datetime(2026,12,2,tzinfo=dt.timezone.utc)+dt.timedelta(seconds=i)
                rows.append(record(path,name,stamp.isoformat(timespec='seconds').replace('+00:00','Z')))
            assert sync_media_library(engine,list(reversed(rows)))==stop-start
        def wav(name,ts,n):
            path=dl/(name+'.wav')
            with wave.open(str(path),'wb') as out:
                out.setnchannels(1);out.setsampwidth(2);out.setframerate(8000)
                out.writeframes(bytes(n*2))
            assert sync_media_library(engine,[record(path,name,ts,n/8000)])==1
            return path
        def labels():
            return [str(view.item(i,'values')[-1]) for i in view.get_children()]
        def selected_title():
            picks=view.selection()
            return str(view.item(picks[0],'values')[-1]) if len(picks)==1 else ''
        def real_count_text():
            return [str(dialog.getvar(str(w.cget('textvariable')))) for w in walk(dialog)
                    if isinstance(w,tk.Label) and w.cget('textvariable')
                    and str(dialog.getvar(str(w.cget('textvariable')))).endswith(' 项')]
        def observe(name,expected,total,missing,states=None):
            settle(.3)
            rows=labels()
            view_states=[str(view.item(i,'values')[6]) for i in view.get_children()]
            summary=media_library_summary(engine)
            displayed=summary_widget.get('1.0','end-1c')
            expected_summary=f'共 {total} · 可用 {total-missing} · 缺失 {missing} · 视频 0 · 音频 {summary.audio}'
            counts=real_count_text()
            observations[name]={'rows':rows,'states':view_states,'search':search.get(),
                                 'type':typ.get(),'availability':availability.get(),'selected':selected_title(),
                                 'database':summary.public_payload(),'summary':displayed,'count':counts}
            check(name+'_exact_rows',rows==expected)
            check(name+'_count',counts==[f'{len(expected)} 项'])
            check(name+'_summary',summary.total==total and summary.missing==missing and displayed==expected_summary)
            if states is not None: check(name+'_row_states',view_states==states)
            shot(name)
        def query(text):
            click(search)
            existing=search.get()
            inp.key('End');settle(.03)
            for _ in existing: inp.key('BackSpace');settle(.02)
            for letter in text: inp.key(letter);settle(.02)
            assert search.get()==text,(search.get(),text)
        def sync():
            click(sync_button);settle(.25)
        try:
            settle(.25)
            a_name='R126 shared sound A'; b_name='R126 shared sound B'
            a_path=wav(a_name,'2026-12-01T00:00:00Z',8000)
            docs(0,199)
            show_desktop_presenter(app,'library')
            dialog=app._media_library_window
            dialog.geometry(a.geometry+'+4+4');settle(.4)
            typ,availability=[w for w in walk(dialog) if isinstance(w,ttk.Combobox)]
            view=next(w for w in walk(dialog) if isinstance(w,ttk.Treeview))
            search=next(w for w in walk(dialog) if isinstance(w,tk.Entry) and not isinstance(w,ttk.Combobox))
            sync_button=next(w for w in walk(dialog) if isinstance(w,tk.Button) and w.cget('text')=='重新同步')
            summary_widget=next(w for w in walk(dialog) if isinstance(w,tk.Text))
            open_btn=next(w for w in walk(dialog) if isinstance(w,tk.Button) and w.cget('text')=='打开文件')
            choose(typ,'音频');query('shared')
            observe('01-200-audio-search-boundary',[a_name],200,0,['可用'])
            check('200_selected_audio',selected_title()==a_name)
            docs(199,200);sync()
            observe('02-201-audio-search-remains',[a_name],201,0,['可用'])
            check('201_selection_preserved',selected_title()==a_name)
            b_path=wav(b_name,'2026-12-01T00:00:01Z',4000);sync()
            observe('03-202-two-audio-old-first',[b_name,a_name],202,0,['可用','可用'])
            archive=root/'preserved-sound-A.wav'
            a_path.rename(archive);hashes[archive]=hashes.pop(a_path)
            sync()
            choose(availability,'文件缺失')
            observe('04-202-query-type-missing',[a_name],202,1,['缺失'])
            check('missing_open_disabled',str(open_btn.cget('state'))=='disabled')
            choose(availability,'本地可用')
            observe('05-202-query-type-available',[b_name],202,1,['可用'])
            check('available_open_enabled',str(open_btn.cget('state'))!='disabled')
            choose(availability,'文件缺失')
            choose(typ,'全部')
            observe('06-202-query-missing-alltypes',[a_name],202,1,['缺失'])
            query('')
            docs(200,498);sync()
            observe('07-500-missing-boundary',[a_name],500,1,['缺失'])
            docs(498,499);sync()
            observe('08-501-missing-not-truncated',[a_name],501,1,['缺失'])
            check('501_preserved_selected_identity',selected_title()==a_name)
            check('source_preserved_501',len(hashes)==501 and all(
                p.is_file() and hashlib.sha256(p.read_bytes()).hexdigest()==h for p,h in hashes.items()))
            by_title={i['title']:i['id'] for i in list_media_items(engine,media_type='audio')}
            check('available_path_verified',resolve_media_item_path(engine,by_title[b_name])==b_path.resolve())
            check('missing_path_not_openable',resolve_media_item_path(engine,by_title[a_name]) is None)
            check('no_callback_errors',not errors)
        except Exception as exc:
            report['exception']=repr(exc);report['traceback']=traceback.format_exc()
            checks['test_exception']=False
            try: shot('99-exception')
            except Exception: pass
        finally:
            inp.close()
            app.destroy()
            report['sourceUnchanged']=(git('rev-parse','HEAD')==commit and git('rev-parse','HEAD^{tree}')==tree_hash and not git('status','--porcelain'))
            report['passed']=bool(checks) and all(checks.values()) and not errors and report['sourceUnchanged']
            (a.screens/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
            print(json.dumps({'passed':report['passed'],'checks':len(checks),
                              'failed':[k for k,v in checks.items() if not v],'errors':errors},ensure_ascii=False))
        return int(not report['passed'])

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--geometry',required=True)
    parser.add_argument('--tk-scale',type=float,required=True)
    parser.add_argument('--appearance',choices=('light','dark'),required=True)
    parser.add_argument('--screens',type=Path,required=True)
    parser.add_argument('--expect-commit')
    parser.add_argument('--expect-tree')
    raise SystemExit(run(parser.parse_args()))
