"""Actual Tk selected task lifecycle and current metrics; only synthetic UI records."""
from __future__ import annotations
import argparse, ast, ctypes, json, os, runpy, sys, tempfile, threading, time, tkinter as tk
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace
from tkinter import ttk
from PIL import ImageGrab
ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT/'scripts'),str(ROOT/'local-engine')]
from native_test_runtime import isolated_runtime, task_center_model_values
from desktop_task_identity import begin_task_ui_run, invalidate_task_ui_run, mark_task_ui_metrics_ready, task_ui_run, task_ui_metrics_ready

@dataclass(frozen=True)
class FixtureJob:
    source_url: str=''
    video_quality: str='1080p'

class Var:
    def __init__(self,v):self.value=v
    def get(self):return self.value

def run(a):
    a.screens.mkdir(parents=True,exist_ok=False);space=tempfile.TemporaryDirectory(prefix='galaxy-task-lifecycle-');os.environ.update(isolated_runtime(Path(space.name)/'runtime'))
    from desktop_appearance import save_mode
    save_mode(a.appearance);orig=tk.Tk.__init__
    def scaled(w,*args,**kw):orig(w,*args,**kw);w.tk.call('tk','scaling',a.tk_scale)
    tk.Tk.__init__=scaled
    import entrypoint, task_center, job_queue
    from desktop_hooks import show_desktop_presenter
    checks={};obs={};errors=[]
    def check(name,value):checks[name]=bool(value)
    # Actual admitted engine start method on a wholly synthetic stand-in;
    # Thread.start is never allowed to launch a worker, no real task exists.
    engine_source=ROOT/'local-engine/engine.py'
    definition=next(n for n in ast.parse(engine_source.read_text()).body if isinstance(n,ast.ClassDef) and n.name=='EngineWindow')
    start_def=next(n for n in definition.body if isinstance(n,ast.FunctionDef) and n.name=='start_job')
    # Some native policies wrap the actual class method. Compile the unmodified
    # production definition in its original module globals for this no-worker
    # boundary check, without invoking any real wrapper/worker.
    namespace=vars(entrypoint.engine).copy()
    exec(compile(ast.Module(body=[start_def],type_ignores=[]),str(engine_source),'exec'),namespace)
    start_method=namespace['start_job']
    queue_source=ROOT/'local-engine/job_queue.py'
    dispatch_def=next(n for n in ast.walk(ast.parse(queue_source.read_text())) if isinstance(n,ast.FunctionDef) and n.name=='_start_next_queued_job')
    dispatch_namespace=vars(job_queue).copy()
    exec(compile(ast.Module(body=[dispatch_def],type_ignores=[]),str(queue_source),'exec'),dispatch_namespace)
    dispatch_method=dispatch_namespace['_start_next_queued_job']
    class FakeWindow:
        def __init__(self,job):
            self.job=job;self.running=False;self._galaxy_worker_in_flight=False;self._state_lock=threading.Lock();self.cancel_event=SimpleNamespace(clear=lambda:None);self.cancel_button=SimpleNamespace(state=lambda *_:None);self._reset_job_ui=lambda:None;self._update_bridge=lambda **_:None;self.set_status=lambda *_:None
        def _run_owned_job(self):raise AssertionError('Synthetic stand-in must never run a real worker')
    fake_started=[];fail_start={'yes':False};old_thread=threading.Thread
    class FakeThread:
        def __init__(self,target,**_):self.owner=target.__self__
        def start(self):
            link=task_ui_run(self.owner,self.owner.job);fake_started.append((link,task_ui_metrics_ready(self.owner,link)))
            if fail_start['yes']:raise RuntimeError('Synthetic thread start failure')
    try:
        threading.Thread=FakeThread;f=FakeWindow(FixtureJob());start_method(f);first=task_ui_run(f,f.job)
        check('admitted_start_marker_ready',first is not None and len(fake_started)==1 and fake_started[-1][0] is first and fake_started[-1][1]);start_method(f);check('duplicate_running_start_keeps_marker',task_ui_run(f,f.job) is first and len(fake_started)==1)
        f.running=False;f._galaxy_worker_in_flight=False;start_method(f);second=task_ui_run(f,f.job);check('same_object_new_admitted_start_new_token',second is not None and first.token is not second.token and len(fake_started)==2)
        f.running=False;f._galaxy_worker_in_flight=False;fail_start['yes']=True
        try:start_method(f)
        except RuntimeError:pass
        check('failed_start_invalidates_marker',task_ui_run(f,f.job) is None and not f.running and not f._galaxy_worker_in_flight and len(fake_started)==3)
    finally:threading.Thread=old_thread
    # Isolated UI model never modifies actual app running/job/queue fields.
    A=FixtureJob();B=FixtureJob();assert A==B and A is not B
    def queued(job,id,label):return SimpleNamespace(job=job,job_id=id,source_host='Synthetic',label=label)
    qa=queued(A,'fixture-a','Fixture A');qb=queued(B,'fixture-b','Fixture B')
    model=SimpleNamespace(job=None,running=False,pending_jobs=[qa,qb],queue_paused=False,detail_var=Var('Fixture A'),percent_var=Var(0),_state_lock=threading.Lock(),_bridge_snapshot={})
    history=[{'id':'prior','state':'completed','fileName':'Prior sample','finishedAt':'2026-12-27T09:30:00Z'}];actual_moves=[]
    def synthetic_rows(_window,module):
        active=task_center._active_row(model);return ([active] if active is not None else [])+task_center._queued_rows(model)+task_center._history_rows(module)
    task_center._task_rows=synthetic_rows;task_center.load_history=lambda *_:[dict(i) for i in history];task_center.extras._sync_history_button=lambda *_args,**_kwargs:None
    app=entrypoint.engine.EngineWindow(None);app.geometry('1366x900+0+0');app.update();app.report_callback_exception=lambda *e:errors.append(str(e[1]));app.tk.createcommand('bgerror',lambda s:errors.append(str(s)));app.move_queued_jobs=lambda *args:actual_moves.append(args)
    show_desktop_presenter(app,'history');dialog=app._task_center_window;dialog.geometry(a.geometry+'+5+5');inp=runpy.run_path(str(ROOT/'scripts/test-native-media-library-stable-filters.py'))['Input']()
    def settle(seconds=.12):
        until=time.monotonic()+seconds
        while time.monotonic()<until:app.update();time.sleep(.005)
    def walk(w):
        for c in w.winfo_children():yield c;yield from walk(c)
    settle(.35);tree=next(w for w in walk(dialog) if isinstance(w,ttk.Treeview));combo=next(w for w in walk(dialog) if isinstance(w,ttk.Combobox));detail=next(w for w in walk(dialog) if isinstance(w,tk.Text));search=next(w for w in walk(dialog) if isinstance(w,tk.Entry));assert combo.get()=='全部'
    def shot(name):ImageGrab.grab().save(a.screens/(name+'.png'))
    def rows():return [list(task_center_model_values(tree,i)) for i in tree.get_children()]
    def chosen():return [str(task_center_model_values(tree,i)[4]) for i in tree.selection()]
    def focus_name():return str(task_center_model_values(tree,tree.focus())[4]) if tree.focus() else ''
    def text():return detail.get('1.0','end-1c')
    def snap(name):obs[name]={'selected':chosen(),'focus':focus_name(),'detail':text(),'rows':rows(),'filter':combo.get()};shot(name)
    def point(x,y,ctrl=False,wheel=None):
        if ctrl:
            c=inp.x11.XKeysymToKeycode(inp.d,inp.x11.XStringToKeysym(b'Control_L'));inp.xtst.XTestFakeKeyEvent(inp.d,c,1,0)
        if wheel:
            inp.xtst.XTestFakeMotionEvent(inp.d,-1,x,y,0);inp.xtst.XTestFakeButtonEvent(inp.d,wheel,1,0);inp.xtst.XTestFakeButtonEvent(inp.d,wheel,0,0);inp.x11.XSync(inp.d,0)
        else:inp.click(x,y)
        if ctrl:inp.xtst.XTestFakeKeyEvent(inp.d,c,0,0);inp.x11.XSync(inp.d,0)
        settle(.10)
    def click_index(index,ctrl=False):
        iid=tree.get_children()[index];tree.see(iid);settle(.04);x,y,w,h=tree.bbox(iid);px=tree.winfo_rootx()+x+min(w-3,12);py=tree.winfo_rooty()+y+h//2;assert tree.identify_row(py-tree.winfo_rooty())==iid;point(px,py,ctrl);assert iid in tree.selection()
    def choose_filter(value):
        px=combo.winfo_rootx()+combo.winfo_width()-9;py=combo.winfo_rooty()+combo.winfo_height()//2;point(px,py);popup=str(combo.tk.call('ttk::combobox::PopdownWindow',str(combo)))
        def paths(path):
            for c in combo.tk.splitlist(combo.tk.call('winfo','children',path)):yield str(c);yield from paths(c)
        lb=next(p for p in paths(popup) if str(combo.tk.call('winfo','class',p))=='Listbox');i=tuple(combo['values']).index(value);combo.tk.call(lb,'see',i);settle(.04);x,y,w,h=map(int,combo.tk.splitlist(combo.tk.call(lb,'bbox',i)));point(int(combo.tk.call('winfo','rootx',lb))+x+w//2,int(combo.tk.call('winfo','rooty',lb))+y+h//2);assert combo.get()==value
    def waiting(items):
        model.running=False;model.job=None;model.pending_jobs=list(items);model._bridge_snapshot={};model._galaxy_dispatch_reserved=False;model._galaxy_worker_in_flight=False;model.queue_paused=False;settle(.83)
    def activate(job,tail=(),label='Fixture A',marked=True,ready=True,dispatch=False):
        # Where a task genuinely leaves the waiting queue, execute the exact
        # production dispatch method on an isolated scheduler/start stand-in.
        # Its start stub never launches a worker; it captures the actual
        # dispatch metadata through the same admitted-start helper.
        model.detail_var.value=label;model.percent_var.value=33.3
        result=[]
        def start_stub():
            model.running=True
            if marked:
                link=begin_task_ui_run(model,job)
                if ready:mark_task_ui_metrics_ready(model,link)
            else:
                invalidate_task_ui_run(model,task_ui_run(model,job));link=None
            result.append(link)
        if dispatch:
            assert model.pending_jobs and model.pending_jobs[0].job is job
            model._queue_lock=threading.Lock();model.scheduler=SimpleNamespace(waiting=model.pending_jobs,pop_next=lambda:model.pending_jobs.pop(0) if model.pending_jobs else None);model.start_job=start_stub
            dispatch_method(model)
            assert tuple(model.pending_jobs)==tuple(tail) and len(result)==1 and getattr(model,'_galaxy_task_ui_dispatch',None) is None
        else:
            model.pending_jobs=list(tail);model.job=job;start_stub()
        model._bridge_snapshot={'state':'downloading','busy':True,'progressScope':'job','progressDeterminate':True,'progress':33.3,'speed':'12.3 MiB/s','eta':'00:42','downloaded':'512 MiB / 1.2 GiB'}
        return result[0]
    try:
        click_index(0);check('initial_waiting_single_focus',chosen()==['Fixture A'] and focus_name()=='Fixture A');snap('01-queued-selected')
        # Actual click on old enabled queue action, before the changed snapshot
        # is seen by the timer. Wrap only its Tcl command to prove admission
        # handler ran; the move operation itself is a harmless recording stub.
        top=next(w for w in walk(dialog) if isinstance(w,tk.Button) and w.cget('text')=='移到顶部');old_command=str(top.cget('command'));entered=[]
        def observed_command():entered.append('old-queue-click');top.tk.call(old_command)
        top.configure(command=observed_command);assert top.cget('state')!='disabled';run_link=activate(A,[qb],dispatch=True);check('actual_dispatch_captured_exact_queue_id',run_link is not None and run_link.queued_job_id=='fixture-a' and getattr(model,'_galaxy_task_ui_dispatch',None) is None);point(top.winfo_rootx()+top.winfo_width()//2,top.winfo_rooty()+top.winfo_height()//2);settle(.20)
        check('stale_queue_click_reached_handler',bool(entered));check('stale_queue_action_no_move',not actual_moves);check('wait_to_current_same_job_focus',chosen()==['Fixture A'] and focus_name()=='Fixture A' and '进行中' in text());check('old_queue_button_disabled_after_follow',top.cget('state')=='disabled');top.configure(command=old_command);snap('02-current-after-stale-click')
        # Known current metrics are all projected from the same snapshot.
        check('known_speed_eta_bytes',all(v in text() for v in ('12.3 MiB/s','00:42','512 MiB / 1.2 GiB')));snap('03-known-metrics')
        # Metrics are readable through the existing actual Text scroll area.
        metric_index=detail.search('12.3 MiB/s','1.0','end');box=detail.bbox(metric_index) if metric_index else None
        for _ in range(4):
            if box:break
            point(detail.winfo_rootx()+detail.winfo_width()//2,detail.winfo_rooty()+detail.winfo_height()//2,wheel=5);box=detail.bbox(metric_index) if metric_index else None
        check('metric_text_physically_scroll_reachable',bool(box));snap('04-metrics-reachable')
        model.percent_var.value=47.8;model._bridge_snapshot.update(progress=47.8,speed='8.7 MiB/s',eta='01:16',downloaded='680 MiB / 1.2 GiB');settle(.86);check('active_refresh_retains_single_selection',chosen()==['Fixture A'] and '47.8%' in text());check('updated_current_metrics',all(v in text() for v in ('8.7 MiB/s','01:16','680 MiB / 1.2 GiB')))
        model._bridge_snapshot['state']='processing';settle(.84);check('processing_cannot_show_stale_transfer',all(v not in text() for v in ('8.7 MiB/s','01:16','680 MiB / 1.2 GiB')) and '速度 —' in text() and '剩余时间 —' in text() and '当前文件已下载 —' in text());snap('05-processing-unknown-metrics')
        model._bridge_snapshot.update(state='downloading',busy=True,speed='n/a',eta=None,downloaded='—');settle(.84);check('unknown_metrics_dash',all(k in text() for k in ('速度 —','剩余时间 —','当前文件已下载 —')))
        old_link=task_ui_run(model,A);activate(A,[qb],ready=False);settle(.84);new_link=task_ui_run(model,A);check('new_same_object_run_no_old_selection',old_link.token is not new_link.token and not chosen());click_index(0);check('new_run_unready_cannot_show_old_metrics','速度 —' in text() and '12.3 MiB/s' not in text());snap('06-new-run-stale-metrics-rejected')
        # Stage A intentionally has no terminal history relation: no guess.
        model.running=False;model.job=None;history.insert(0,{'id':'fixture-a','state':'completed','fileName':'Fixture A','finishedAt':'2026-12-27T09:33:00Z'});settle(.85);check('terminal_id_not_guessed_stage_a',not chosen() and any(r[0]=='完成' and r[4]=='Fixture A' for r in rows()));history.pop(0)
        # Equal-by-value / repeated titles are not identity. Same presentation
        # title on a DIFFERENT Python Job object must not follow.
        waiting([queued(A,'fixture-a','Duplicate title')]);click_index(0);activate(B,label='Duplicate title');settle(.84);check('different_equal_job_no_follow',A==B and A is not B and not chosen());snap('07-duplicate-title-no-follow')
        # Same object was removed from the queue and started directly between
        # visible ticks. Object identity without a real dispatch ID is NOT proof.
        waiting([qa]);click_index(0);direct=activate(A,label='Fixture A');settle(.84);check('removed_same_object_direct_start_no_follow',direct is not None and direct.queued_job_id is None and not chosen());snap('10-removed-same-object-direct-no-follow')
        waiting([queued(A,'','No ID')]);click_index(0);activate(A,label='No ID',dispatch=True);settle(.84);check('unknown_queue_id_no_follow',not chosen())
        waiting([queued(A,'same-id','One'),queued(B,'same-id','Two')]);click_index(0);activate(A,[model.pending_jobs[1]],label='One',dispatch=True);settle(.84);check('duplicate_queue_id_no_follow',not chosen())
        waiting([queued(A,'fixture-a','One'),queued(A,'fixture-other','Two')]);click_index(0);activate(A,[model.pending_jobs[1]],label='One',dispatch=True);settle(.84);check('duplicate_job_object_no_follow',not chosen())
        waiting([qa]);click_index(0);activate(A,label='Fixture A',marked=False,dispatch=True);settle(.84);check('legacy_unknown_run_no_follow',not chosen());click_index(0);check('legacy_unknown_run_no_stale_metrics','速度 —' in text() and '12.3 MiB/s' not in text())
        waiting([qa,qb]);click_index(0);click_index(1,ctrl=True);check('actual_multi_select_two',set(chosen())=={'Fixture A','Fixture B'});activate(A,[qb],dispatch=True);settle(.84);check('multi_selection_no_auto_expand',chosen()==['Fixture B']);snap('08-multi-no-active-follow')
        waiting([qa,qb]);choose_filter('等待');click_index(0);activate(A,[qb],dispatch=True);settle(.84);check('filter_does_not_switch_or_select',combo.get()=='等待' and not chosen() and all(r[0]=='等待' for r in rows()));choose_filter('全部');check('clearing_filter_no_unasked_selection',not chosen())
        waiting([qa,qb]);search.focus_force();settle(.04)
        for k in 'fixture':inp.key(k);settle(.024)
        click_index(0);activate(A,[qb],dispatch=True);settle(.84);check('search_no_follow_when_narrowed',search.get()=='fixture' and not chosen());snap('09-filter-search-no-auto-follow')
        # The exact dequeued dispatch definition also clears its short-lived
        # metadata when the start stub raises; original requeue/pause remains.
        dispatch_fixture=SimpleNamespace(job=None,running=False,_galaxy_worker_in_flight=False,_galaxy_dispatch_reserved=False,queue_paused=False,_state_lock=threading.Lock(),_queue_lock=threading.Lock())
        wait=[qa];dispatch_fixture.scheduler=SimpleNamespace(waiting=wait,pop_next=lambda:wait.pop(0));dispatch_fixture.start_job=lambda:(_ for _ in ()).throw(RuntimeError('synthetic dispatch start failure'))
        dispatch_method(dispatch_fixture);check('failed_dispatch_clears_metadata_preserves_requeue',getattr(dispatch_fixture,'_galaxy_task_ui_dispatch',None) is None and wait==[qa] and dispatch_fixture.queue_paused and not dispatch_fixture._galaxy_dispatch_reserved)
        direct_after_failure=begin_task_ui_run(dispatch_fixture,A);check('failed_dispatch_cannot_leak_id_to_direct_start',direct_after_failure is not None and direct_after_failure.queued_job_id is None)
        check('no_actual_task_actions',not actual_moves);check('no_callback_errors',not errors)
    except Exception as exc:checks['unhandled_test_exception']=False;obs['exception']=repr(exc);shot('test-exception')
    finally:
        j={'geometry':a.geometry,'scale':a.tk_scale,'appearance':a.appearance,'checks':checks,'observations':obs,'errors':errors,'passed':bool(checks) and all(checks.values()) and not errors};(a.screens/'report.json').write_text(json.dumps(j,ensure_ascii=False,indent=2));print(json.dumps({'checks':checks,'errors':errors,'passed':j['passed']},ensure_ascii=False));inp.close();app.destroy();space.cleanup()
    return 0 if j['passed'] else 1

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--geometry',required=True);p.add_argument('--tk-scale',type=float,required=True);p.add_argument('--appearance',choices=('light','dark'),required=True);p.add_argument('--screens',type=Path,required=True);raise SystemExit(run(p.parse_args()))
