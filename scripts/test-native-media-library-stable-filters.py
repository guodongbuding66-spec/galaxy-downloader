"""Actual Tk filter IDs and message tone, using only four synthetic metadata rows."""
from __future__ import annotations
import argparse, ctypes, copy, json, os, sys, tempfile, time, tkinter as tk
from ctypes.util import find_library
from pathlib import Path
from types import SimpleNamespace
from tkinter import ttk
from PIL import ImageGrab
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/'scripts'),str(ROOT/'local-engine')]
from native_test_runtime import isolated_runtime

class Input:
    def __init__(self):
        self.x11=ctypes.CDLL(find_library('X11') or 'libX11.so.6')
        self.xtst=ctypes.CDLL(find_library('Xtst') or 'libXtst.so.6')
        self.x11.XOpenDisplay.argtypes=[ctypes.c_char_p];self.x11.XOpenDisplay.restype=ctypes.c_void_p
        self.x11.XKeysymToKeycode.argtypes=[ctypes.c_void_p,ctypes.c_ulong];self.x11.XKeysymToKeycode.restype=ctypes.c_uint
        self.x11.XStringToKeysym.argtypes=[ctypes.c_char_p];self.x11.XStringToKeysym.restype=ctypes.c_ulong
        self.x11.XSync.argtypes=[ctypes.c_void_p,ctypes.c_int];self.x11.XCloseDisplay.argtypes=[ctypes.c_void_p]
        self.xtst.XTestFakeMotionEvent.argtypes=[ctypes.c_void_p,ctypes.c_int,ctypes.c_int,ctypes.c_int,ctypes.c_ulong]
        self.xtst.XTestFakeButtonEvent.argtypes=[ctypes.c_void_p,ctypes.c_uint,ctypes.c_int,ctypes.c_ulong]
        self.xtst.XTestFakeKeyEvent.argtypes=[ctypes.c_void_p,ctypes.c_uint,ctypes.c_int,ctypes.c_ulong]
        self.d=self.x11.XOpenDisplay(None);assert self.d
    def click(self,x,y):
        self.xtst.XTestFakeMotionEvent(self.d,-1,x,y,0);self.xtst.XTestFakeButtonEvent(self.d,1,1,0);self.xtst.XTestFakeButtonEvent(self.d,1,0,0);self.x11.XSync(self.d,0)
    def key(self,name):
        c=self.x11.XKeysymToKeycode(self.d,self.x11.XStringToKeysym(name.encode('ascii')));assert c,name
        self.xtst.XTestFakeKeyEvent(self.d,c,1,0);self.xtst.XTestFakeKeyEvent(self.d,c,0,0);self.x11.XSync(self.d,0)
    def close(self):self.x11.XCloseDisplay(self.d)

def run(a):
    a.screens.mkdir(parents=True,exist_ok=False)
    temp=tempfile.TemporaryDirectory(prefix='galaxy-library-stable-filter-');os.environ.update(isolated_runtime(Path(temp.name)/'runtime'))
    from desktop_appearance import save_mode
    save_mode(a.appearance)
    orig=tk.Tk.__init__
    def scaled(w,*aa,**kw):orig(w,*aa,**kw);w.tk.call('tk','scaling',a.tk_scale)
    tk.Tk.__init__=scaled
    import entrypoint, desktop_library as library, desktop_ui as ui
    from desktop_hooks import show_desktop_presenter
    # No media, path, source URL, real sync or external content. Only synthetic UI metadata.
    rows=[{'id':'a','title':'Alpha','mediaType':'video','available':True},
          {'id':'b','title':'Beta','mediaType':'video','available':False},
          {'id':'c','title':'Gamma','mediaType':'audio','available':True},
          {'id':'d','title':'Delta','mediaType':'image','available':False}]
    original_rows=copy.deepcopy(rows);calls=[];state={'error':False};sync_calls=[]
    def subset(media_type,available):
        return [dict(row) for row in rows
                if (media_type is None or row['mediaType']==media_type)
                and (available is None or row['available'] is available)]
    def list_stub(_engine,*,limit=500,media_type=None,available=None):
        calls.append(('list',media_type,available));return subset(media_type,available)[:limit]
    def search_stub(_engine,query,*,limit=500,media_type=None,available=None):
        calls.append(('search',query,media_type,available));return [
            row for row in subset(media_type,available) if query.casefold() in row['title'].casefold()
        ][:limit]
    def summary_stub(_engine):
        if state['error']:raise RuntimeError('Synthetic summary display failure')
        return SimpleNamespace(total=4,available=2,missing=2,video=2,audio=1)
    library.list_media_items=list_stub;library.search_media_items=search_stub;library.media_library_summary=summary_stub;library.sync_media_library=lambda *_:sync_calls.append('synthetic-no-op')
    app=entrypoint.engine.EngineWindow(None);app.geometry(('1366x900' if a.tk_scale<2 else '790x550')+'+0+0');app.update()
    errors=[];app.report_callback_exception=lambda *e:errors.append(str(e[1]));app.tk.createcommand('bgerror',lambda s:errors.append(str(s)))
    show_desktop_presenter(app,'library');dialog=app._media_library_window;dialog.geometry(a.geometry+'+4+4')
    inp=Input();checks={};observations={}
    def settle(seconds=.10):
        until=time.monotonic()+seconds
        while time.monotonic()<until:app.update();time.sleep(.005)
    def walk(w):
        for c in w.winfo_children():yield c;yield from walk(c)
    def check(name,truth):checks[name]=bool(truth)
    def shot(name):ImageGrab.grab().save(a.screens/(name+'.png'))
    def hit(w,x=None,y=None):
        x=w.winfo_rootx()+w.winfo_width()//2 if x is None else x;y=w.winfo_rooty()+w.winfo_height()//2 if y is None else y
        assert w.winfo_viewable() and w.winfo_containing(x,y)==w,(str(w),x,y)
        inp.click(x,y);settle()
    def choose(combo,value):
        hit(combo,combo.winfo_rootx()+combo.winfo_width()-9,combo.winfo_rooty()+combo.winfo_height()//2)
        index=tuple(combo.cget('values')).index(value);popup=str(combo.tk.call('ttk::combobox::PopdownWindow',str(combo)))
        def paths(path):
            for child in combo.tk.splitlist(combo.tk.call('winfo','children',path)):
                yield str(child);yield from paths(child)
        lb=next(p for p in paths(popup) if str(combo.tk.call('winfo','class',p))=='Listbox')
        assert int(combo.tk.call('winfo','ismapped',lb));combo.tk.call(lb,'see',index);settle(.06)
        x,y,w,h=map(int,combo.tk.splitlist(combo.tk.call(lb,'bbox',index)));px=int(combo.tk.call('winfo','rootx',lb))+x+w//2;py=int(combo.tk.call('winfo','rooty',lb))+y+h//2
        assert str(combo.tk.call('winfo','containing',px,py))==lb,(value,px,py)
        inp.click(px,py);settle(.16);assert combo.get()==value,(combo.get(),value)
    try:
        settle(.45);combos=[w for w in walk(dialog) if isinstance(w,ttk.Combobox)];typ,availability=combos
        zh_type=('全部','视频','音频','图片','其他');zh_available=('全部文件','本地可用','文件缺失')
        check('unchanged_chinese_options',tuple(typ['values'])==zh_type and tuple(availability['values'])==zh_available)
        tree=next(w for w in walk(dialog) if isinstance(w,ttk.Treeview));search=next(w for w in walk(dialog) if isinstance(w,tk.Entry) and w.winfo_ismapped() and w.cget('state')!='disabled')
        def titles():return [str(tree.item(i,'values')[-1]) for i in tree.get_children()]
        def record(name,expected):
            actual=titles();check(name,actual==expected);observations[name]={'titles':actual,'type':typ.get(),'availability':availability.get(),'last_query':calls[-1] if calls else None}
        def write(combo,value):dialog.setvar(combo['textvariable'],value);settle(.14)
        record('default_all',['Alpha','Beta','Gamma','Delta']);check('normal_initial_canonical',calls[-1]==('list',None,None));shot('01-zh-all')
        choose(typ,'视频');record('physical_video',['Alpha','Beta']);check('video_canonical',calls[-1]==('list','video',None))
        choose(availability,'文件缺失');record('physical_missing_video',['Beta'])
        # Select the only visible row by actual mouse, then reject unknown
        # display values without re-querying, changing selection or widening.
        iid=tree.get_children()[0];x,y,w,h=tree.bbox(iid);hit(tree,tree.winfo_rootx()+x+min(20,w//2),tree.winfo_rooty()+y+h//2);before_sel=tree.selection();before_calls=len(calls)
        write(typ,'Video');record('unknown_type_no_broadening',['Beta']);check('unknown_type_restores_display',typ.get()=='视频' and tree.selection()==before_sel and len(calls)==before_calls)
        write(availability,'Available locally');record('unknown_availability_no_broadening',['Beta']);check('unknown_availability_restores_display',availability.get()=='文件缺失' and tree.selection()==before_sel and len(calls)==before_calls);shot('02-reject-unknown-zh')
        choose(typ,'全部');record('accepted_type_selection_preserved',['Beta','Delta']);check('same_selected_identity',bool(tree.selection()) and str(tree.item(tree.selection()[0],'values')[-1])=='Beta')
        choose(availability,'全部文件');choose(typ,'音频');record('physical_audio',['Gamma']);check('audio_canonical',calls[-1]==('list','audio',None))
        choose(typ,'图片');record('physical_image',['Delta']);check('image_canonical',calls[-1]==('list','image',None))
        choose(typ,'其他');record('physical_other_empty',[]);check('other_canonical',calls[-1]==('list','other',None))
        # Actual keyboard changes a readonly combobox option, rather than
        # writing a variable directly. Keep the previous mouse gates too.
        choose(typ,'全部');typ.focus_force();settle(.04);inp.key('Down');settle(.12)
        popup=str(typ.tk.call('ttk::combobox::PopdownWindow',str(typ)))
        # Native Down may post the popup rather than immediately commit an
        # option. Use its genuine keyboard navigation and confirmation.
        if int(typ.tk.call('winfo','ismapped',popup)):
            inp.key('Home');settle(.04);inp.key('Down');settle(.04);inp.key('Return');settle(.16)
        record('keyboard_video',['Alpha','Beta']);check('keyboard_value_canonical',typ.get()=='视频' and calls[-1]==('list','video',None))
        # Search intersection, empty result, and actual keyboard input.
        choose(availability,'本地可用');record('physical_available_video',['Alpha']);search.focus_force();settle(.05)
        for ch in 'gamma':inp.key(ch);settle(.03)
        record('search_intersection_empty',[]);check('search_called',calls[-1]==('search','gamma','video',True))
        for _ in range(5):inp.key('BackSpace');settle(.03)
        record('clear_search_keeps_filters',['Alpha']);shot('03-zh-filter-intersection')
        # Fixture-only alternate labels in the same canonical order. No
        # language setting or English product UI is introduced.
        en_type=('All','Video','Audio','Image','Other');en_available=('All files','Available locally','Missing files')
        typ.configure(values=en_type);availability.configure(values=en_available)
        choose(typ,'Video');choose(availability,'Missing files');record('fixture_en_video_missing',['Beta']);check('en_video_canonical',calls[-1]==('list','video',False));shot('04-en-fixture-only')
        choose(typ,'Image');record('fixture_en_image_missing',['Delta']);check('en_image_canonical',calls[-1]==('list','image',False))
        choose(availability,'Available locally');record('fixture_en_image_no_local',[])
        choose(typ,'Audio');record('fixture_en_audio_available',['Gamma']);check('en_audio_canonical',calls[-1]==('list','audio',True))
        before_calls=len(calls);write(typ,'Bogus type');write(availability,'Bogus availability');record('fixture_unknown_no_broadening',['Gamma']);check('fixture_unknown_restores_display',typ.get()=='Audio' and availability.get()=='Available locally' and len(calls)==before_calls)
        typ.configure(values=('All','Audio','Audio','Image','Other'));write(typ,'Audio');record('fixture_duplicate_labels_rejected',['Gamma']);check('fixture_duplicate_projection_restored',tuple(typ['values'])==en_type and typ.get()=='Audio' and len(calls)==before_calls)
        availability.configure(values=('All files',));write(availability,'All files');record('fixture_short_projection_rejected',['Gamma']);check('fixture_short_projection_restored',tuple(availability['values'])==en_available and availability.get()=='Available locally' and len(calls)==before_calls);shot('05-en-invalid-projection')
        # Restore original projection (not a real user locale change), then
        # test actual synthetic error and read-only string projection tone.
        typ.configure(values=zh_type);availability.configure(values=zh_available);choose(typ,'全部');choose(availability,'全部文件');record('original_projection_restored',['Alpha','Beta','Gamma','Delta'])
        state['error']=True;write(typ,'视频');exact='媒体库不可用 · 无法读取本地记录';summary=next(w for w in walk(dialog) if isinstance(w,tk.Text) and w.get('1.0','end').strip()==exact)
        def tone():return str(summary.cget('fg'))
        check('actual_error_danger',tone()==ui.DANGER);shot('06-zh-error-tone')
        # Identify just this exact self-generated status variable; nothing
        # user-supplied is read. The hypothetical translation changes text only.
        status=next(str(v) for v in dialog.tk.splitlist(dialog.tk.call('info','globals','PY_VAR*')) if dialog.getvar(str(v))==exact)
        dialog.setvar(status,'Media library unavailable · Could not read local records');settle(.12);check('fixture_error_tone_invariant',tone()==ui.DANGER);observations['english_error_tone']=tone();shot('07-en-error-tone')
        state['error']=False;write(typ,'全部');check('actual_success_restores_normal_tone',tone()==ui.CYAN);record('error_recovery_all',['Alpha','Beta','Gamma','Delta'])
        dialog.setvar(status,'界面说明：不可用字样不是本次失败状态');settle(.12);check('normal_tone_not_text_heuristic',tone()==ui.CYAN);shot('08-normal-tone')
        check('unchanged_synthetic_records',rows==original_rows);check('only_synthetic_initial_sync',sync_calls==['synthetic-no-op']);check('no_callback_errors',not errors)
    except Exception as exc:
        checks['unhandled_test_exception']=False;observations['exception']=repr(exc);shot('test-exception')
    finally:
        report={'geometry':a.geometry,'appearance':a.appearance,'scale':a.tk_scale,'checks':checks,'observations':observations,'errors':errors,'passed':bool(checks) and all(checks.values()) and not errors}
        (a.screens/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2));print(json.dumps({'checks':checks,'errors':errors,'passed':report['passed']},ensure_ascii=False));inp.close();app.destroy();temp.cleanup()
    return 0 if report['passed'] else 1

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--geometry',required=True);p.add_argument('--tk-scale',type=float,required=True);p.add_argument('--appearance',choices=('light','dark'),required=True);p.add_argument('--screens',type=Path,required=True);raise SystemExit(run(p.parse_args()))
