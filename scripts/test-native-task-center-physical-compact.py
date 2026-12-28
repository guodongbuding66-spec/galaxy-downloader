"""Physical 800x600 task center, selectable rows and applicable actions; synthetic UI only."""
from __future__ import annotations
import argparse, json, os, runpy, sys, tempfile, time, traceback, tkinter as tk
from pathlib import Path
from tkinter import ttk
from PIL import ImageGrab
ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT/'scripts'),str(ROOT/'local-engine')]
from native_test_runtime import isolated_runtime, task_center_model_values


def run(a):
    a.screens.mkdir(parents=True,exist_ok=False);temp=tempfile.TemporaryDirectory(prefix='galaxy-physical-compact-');os.environ.update(isolated_runtime(Path(temp.name)/'runtime'))
    from desktop_appearance import save_mode
    save_mode(a.appearance);orig=tk.Tk.__init__
    def scaled(w,*args,**kw):orig(w,*args,**kw);w.tk.call('tk','scaling',a.tk_scale)
    tk.Tk.__init__=scaled
    import entrypoint,task_center
    from desktop_hooks import show_desktop_presenter
    # Pure presentation rows. No URL/file is opened, no task action or network
    # is executed. A single exact active token remains stable across ticks.
    active={'kind':'active','key':'active','state':'active','label':'Synthetic current task — complete title','sourceHost':'local-test','videoQuality':'1080p','when':'33.3%','transferMetrics':('12.3 MiB/s','00:42','512 MiB / 1.2 GiB'),'detail':'Self-authored UI detail only.','job':object(),'uiRunToken':object(),'advice':'Synthetic state display only.'}
    q1={'kind':'queued','key':'q:a','state':'queued','jobId':'a','label':'Synthetic waiting A','sourceHost':'local-test','sourceUrl':'https://example.invalid/test-a','videoQuality':'720p','when':'#1','detail':'Synthetic waiting.'}
    q2=dict(q1,key='q:b',jobId='b',label='Synthetic waiting B',when='#2')
    paused={'kind':'provider','key':'p:fixture','state':'paused','providerName':'aria2','providerTaskId':'fixture','providerActions':('resume','cancel'),'label':'Synthetic paused item','sourceHost':'local-test','videoQuality':'—','when':'20%','detail':'Synthetic display only.','advice':'Synthetic explanatory text; no actual task action.','recoveryLabel':'示例恢复判断'}
    # New safe-source presentation fixture; real legacy consent has its own gate.
    failed={'kind':'history','key':'h:failed','state':'failed','label':'Synthetic failed item','sourceHost':'local-test','videoQuality':'720p','when':'12:01 UTC','detail':'Synthetic failure text only.','advice':'Synthetic explanatory text.','item':{'id':'failed','state':'failed','retryable':True,'smartRetryable':True,'retrySourceStatus':'safe-source'}}
    finished={'kind':'history','key':'h:done','state':'completed','label':'Synthetic completed item','sourceHost':'local-test','videoQuality':'1080p','when':'12:00 UTC','item':{'id':'done','state':'completed'}}
    rows=[active,q1,q2,paused,failed,finished]
    task_center._task_rows=lambda *_:[dict(row) for row in rows];task_center.extras._sync_history_button=lambda *_args,**_kwargs:None
    app=entrypoint.engine.EngineWindow(None);sw,sh=app.winfo_screenwidth(),app.winfo_screenheight();app.geometry(f'{min(sw-30,770)}x{min(sh-80,520)}+0+0');app.update();errors=[];app.report_callback_exception=lambda *e:errors.append(str(e[1]));app.tk.createcommand('bgerror',lambda s:errors.append(str(s)))
    show_desktop_presenter(app,'history');dialog=app._task_center_window;dialog.geometry(a.geometry+'+5+5');inp=runpy.run_path(str(ROOT/'scripts/test-native-media-library-stable-filters.py'))['Input']();checks={};obs={}
    def settle(s=.15):
        end=time.monotonic()+s
        while time.monotonic()<end:app.update();time.sleep(.005)
    def walk(w):
        for c in w.winfo_children():yield c;yield from walk(c)
    def check(name,value):checks[name]=bool(value)
    def rect(w):return [w.winfo_rootx(),w.winfo_rooty(),w.winfo_rootx()+w.winfo_width(),w.winfo_rooty()+w.winfo_height()]
    def on(w):
        if not w.winfo_viewable():return False
        x,y,r,b=rect(w);l,t,rr,bb=rect(dialog)
        return l<=x<r<=rr and t<=y<b<=bb and 0<=x<r<=sw and 0<=y<b<=sh and w.winfo_containing((x+r)//2,(y+b)//2)==w
    def label(w):
        try:return str(w.cget('text'))
        except tk.TclError:return ''
    def shot(name):ImageGrab.grab().save(a.screens/(name+'.png'))
    settle(.65);tree=next(w for w in walk(dialog) if isinstance(w,ttk.Treeview));detail=next(w for w in walk(dialog) if isinstance(w,tk.Text));search=next(w for w in walk(dialog) if isinstance(w,tk.Entry));combo=next(w for w in walk(dialog) if isinstance(w,ttk.Combobox));buttons=[w for w in walk(dialog) if isinstance(w,tk.Button) and label(w)];check('same_14_action_widgets',len(buttons)==14)
    def rowsnap():
        out=[]
        for i in tree.get_children():
            b=tree.bbox(i);full=False;pixels=0
            if b:
                x,y,w,h=b;pixels=max(0,min(y+h,tree.winfo_height())-max(0,y));px=tree.winfo_rootx()+min(x+12,tree.winfo_width()-2);py=tree.winfo_rooty()+y+h//2
                full=pixels>=h and tree.identify_row(py-tree.winfo_rooty())==i and tree.winfo_containing(px,py)==tree
            out.append({'iid':i,'name':str(task_center_model_values(tree,i)[4]),'bbox':list(b),'visible_name':str(tree.item(i,'values')[4]),'visible_height':pixels,'full':full})
        return out
    def chosen():return [str(task_center_model_values(tree,i)[4]) for i in tree.selection()]
    def footer_state():return [{'label':label(w),'enabled':str(w.cget('state'))!='disabled','mapped':bool(w.winfo_ismapped()),'rect':rect(w),'required':[w.winfo_reqwidth(),w.winfo_reqheight()],'hit':on(w)} for w in buttons]
    def audit(name,minrows=1,expect_dense=True):
        data=footer_state();enabled=[x for x in data if x['enabled']];mapped=[x for x in data if x['mapped']];rr=rowsnap();
        check(name+'_all_enabled_hit',all(x['mapped'] and x['hit'] and x['rect'][3]-x['rect'][1]>=44 and x['rect'][2]-x['rect'][0]>=x['required'][0] for x in enabled))
        if expect_dense and a.tk_scale<=1.8:
            from desktop_design_tokens import font
            import tkinter.font as tkfont
            nominal=tkfont.Font(master=dialog,font=font('body_sm',bold=True)).metrics('linespace')
            check(name+'_low_dpi_font_not_shrunk',all(tkfont.Font(master=dialog,font=b.cget('font')).metrics('linespace')>=nominal for b in buttons if b.cget('state')!='disabled'))
        check(name+'_disabled_presentation',all(not x['mapped'] for x in data if not x['enabled']) if expect_dense else len(mapped)==14)
        check(name+'_no_overlap',all(max(a0['rect'][0],b0['rect'][0])>=min(a0['rect'][2],b0['rect'][2]) or max(a0['rect'][1],b0['rect'][1])>=min(a0['rect'][3],b0['rect'][3]) for i,a0 in enumerate(mapped) for b0 in mapped[i+1:]))
        check(name+'_complete_rows',sum(r['full'] for r in rr)>=minrows)
        if len(chosen())==1:check(name+'_selected_row_fully_visible',any(r['full'] and r['name']==chosen()[0] for r in rr))
        obs[name]={'dialog':rect(dialog),'tree':rect(tree),'detail':rect(detail),'selected':chosen(),'rows':rr,'actions':data,'detail_text':detail.get('1.0','end-1c')};shot(name)
    def click(x,y,ctrl=False,wheel=None):
        if ctrl:
            c=inp.x11.XKeysymToKeycode(inp.d,inp.x11.XStringToKeysym(b'Control_L'));inp.xtst.XTestFakeKeyEvent(inp.d,c,1,0);inp.x11.XSync(inp.d,0);settle(.05)
        if wheel:
            inp.xtst.XTestFakeMotionEvent(inp.d,-1,x,y,0);inp.xtst.XTestFakeButtonEvent(inp.d,wheel,1,0);inp.xtst.XTestFakeButtonEvent(inp.d,wheel,0,0);inp.x11.XSync(inp.d,0)
        else:inp.click(x,y)
        if ctrl:
            settle(.06);inp.xtst.XTestFakeKeyEvent(inp.d,c,0,0);inp.x11.XSync(inp.d,0)
        settle(.12)
    def select(name,ctrl=False):
        i=next(x for x in tree.get_children() if str(task_center_model_values(tree,x)[4])==name);tree.focus_force();tree.see(i);settle(.10);r=next(x for x in rowsnap() if x['iid']==i);assert r['full'],r
        x,y,w,h=r['bbox'];click(tree.winfo_rootx()+min(x+12,tree.winfo_width()-2),tree.winfo_rooty()+y+h//2,ctrl);assert name in chosen(),chosen()
    def choose_filter(value):
        click(combo.winfo_rootx()+combo.winfo_width()-9,combo.winfo_rooty()+combo.winfo_height()//2);pop=str(combo.tk.call('ttk::combobox::PopdownWindow',str(combo)))
        def paths(path):
            for c in combo.tk.splitlist(combo.tk.call('winfo','children',path)):yield str(c);yield from paths(c)
        lb=next(c for c in paths(pop) if str(combo.tk.call('winfo','class',c))=='Listbox');i=tuple(combo['values']).index(value);combo.tk.call(lb,'see',i);settle(.04);x,y,w,h=map(int,combo.tk.splitlist(combo.tk.call(lb,'bbox',i)));click(int(combo.tk.call('winfo','rootx',lb))+x+w//2,int(combo.tk.call('winfo','rooty',lb))+y+h//2);assert combo.get()==value
    def token_visible(token):
        start=detail.search(token,'1.0','end');end=detail.index(f'{start}+{len(token)-1}c') if start else '';return bool(start and detail.bbox(start) and detail.bbox(end))
    def tab_pass(reverse=False):
        search.focus_force();settle(.04);expected=[w for w in buttons if w.cget('state')!='disabled'];visited=[];seen=set()
        for _ in range(55):
            if reverse:
                mod=inp.x11.XKeysymToKeycode(inp.d,inp.x11.XStringToKeysym(b'Shift_L'));inp.xtst.XTestFakeKeyEvent(inp.d,mod,1,0)
            inp.key('Tab')
            if reverse:inp.xtst.XTestFakeKeyEvent(inp.d,mod,0,0);inp.x11.XSync(inp.d,0)
            settle(.035);w=dialog.focus_displayof()
            if w==search:break
            if w in buttons:
                if w in seen:break
                seen.add(w);visited.append(w)
        return (visited==list(reversed(expected)) if reverse else visited==expected) and all(on(w) for w in visited),[label(w) for w in visited]
    try:
        assert not a.expect_dense or (sw>=640 and sh>=480)
        audit('01-default',2,a.expect_dense);check('default_hint_visible',not a.expect_dense or any(isinstance(w,tk.Label) and label(w)=='选择任务后显示可用操作' and on(w) for w in walk(dialog)))
        select(active['label']);audit('02-current-selected',2,a.expect_dense);check('selected_current_focus',chosen()==[active['label']] and str(task_center_model_values(tree,tree.focus())[4])==active['label'])
        if a.expect_dense:
            check('all_current_metrics_physical_complete',all(token_visible(x) for x in ('12.3 MiB/s','00:42','512 MiB / 1.2 GiB')))
        else:check('all_current_metrics_in_details',all(x in detail.get('1.0','end') for x in active['transferMetrics']))
        # Read full title with actual wheel even though the compact panel
        # prioritizes current metrics; no duplicate task view is created.
        for _ in range(5):
            if token_visible('Synthetic current task'):break
            click(detail.winfo_rootx()+detail.winfo_width()//2,detail.winfo_rooty()+detail.winfo_height()//2,wheel=5)
        check('full_title_detail_scroll_reachable',token_visible('Synthetic current task') and active['label'] in detail.get('1.0','end'));shot('03-full-title-read')
        for _ in range(4):click(detail.winfo_rootx()+detail.winfo_width()//2,detail.winfo_rooty()+detail.winfo_height()//2,wheel=4)
        layout_before=(rect(tree),rect(detail),[(x['label'],x['rect']) for x in footer_state() if x['mapped']]);active['when']='47.8%';active['transferMetrics']=('8.7 MiB/s','01:16','680 MiB / 1.2 GiB');settle(.85)
        check('same_state_no_layout_jitter',layout_before==(rect(tree),rect(detail),[(x['label'],x['rect']) for x in footer_state() if x['mapped']]) and chosen()==[active['label']]);check('metrics_refresh_live',all(x in detail.get('1.0','end') for x in active['transferMetrics']));audit('04-live-refresh',2,a.expect_dense)
        select(q1['label']);audit('05-waiting-selected',1,a.expect_dense);names=[x['label'] for x in footer_state() if x['enabled']];check('waiting_actions_immediate',all(x in names for x in ('移到顶部','上移','下移','移除等待','复制来源')))
        f,fv=tab_pass();r,rv=tab_pass(True);check('waiting_forward_tab_exact_enabled_order',f);check('waiting_reverse_tab_exact_enabled_order',r);obs['keyboard']={'forward':fv,'reverse':rv}
        select(q2['label'],True);audit('06-multi-waiting',1,a.expect_dense);check('multi_selection_retained',set(chosen())=={q1['label'],q2['label']})
        select(paused['label']);audit('07-paused-selected',1,a.expect_dense);check('paused_actions_immediate',all(x in [z['label'] for z in footer_state() if z['enabled']] for x in ('继续任务','取消任务')))
        resume=next(w for w in buttons if label(w)=='继续任务');resume.focus_force();settle(.06);paused.update(state='failed',providerActions=('retry',),recoveryLabel='示例重试判断');settle(.85);audit('08-provider-state-change',1,a.expect_dense);check('state_change_preserves_selection',chosen()==[paused['label']]);check('state_change_hidden_disabled_focus_recovery',dialog.focus_displayof()==tree and resume.cget('state')=='disabled' and (not a.expect_dense or not resume.winfo_ismapped()))
        if a.offscreen_anchor:
            # Deliberately scroll an exactly selected row out of view, then
            # grow its detail by one line. A genuine layout shrink must not
            # bring that intentionally offscreen selection back into view.
            paused['advice'] = ''
            extra_rows = [dict(q1, key='q:extra-'+str(i), jobId='extra-'+str(i), label='Synthetic scroll item '+str(i)) for i in range(12)]
            rows[3:3] = extra_rows
            settle(.85)
            px,py=tree.winfo_rootx()+tree.winfo_width()//2,tree.winfo_rooty()+tree.winfo_height()//2
            for _ in range(20):
                inp.xtst.XTestFakeMotionEvent(inp.d,-1,px,py,0);inp.xtst.XTestFakeButtonEvent(inp.d,4,1,0);inp.xtst.XTestFakeButtonEvent(inp.d,4,0,0)
            inp.x11.XSync(inp.d,0);settle(.20)
            iid=tree.selection()[0];old_height=tree.winfo_height();old_first=tree.yview()[0]
            check('user_scrolled_selected_row_offscreen',chosen()==[paused['label']] and not tree.bbox(iid) and old_first==0.0)
            paused['advice']='Synthetic explanatory text; no actual task action.';settle(.90)
            check('offscreen_selection_not_pulled_on_actual_shrink',tree.winfo_height()<old_height and tree.yview()[0]==old_first and chosen()==[paused['label']] and not tree.bbox(tree.selection()[0]))
            shot('08b-offscreen-shrink-no-auto-pull');del rows[3:3+len(extra_rows)];settle(.84)
        select(failed['label']);audit('09-failed-selected',1,a.expect_dense);check('failed_retry_controls_immediate',all(x in [z['label'] for z in footer_state() if z['enabled']] for x in ('原参数重试','智能重试')))
        select(finished['label']);audit('10-completed-selected',1,a.expect_dense);check('completed_no_active_metrics','速度 ' not in detail.get('1.0','end'))
        check('selected_no_other_actions_hint_accurate',not a.expect_dense or sum(x['enabled'] for x in footer_state())!=1 or any(isinstance(w,tk.Label) and label(w)=='当前选择暂无其他可用操作' and on(w) for w in walk(dialog)))
        choose_filter('取消');settle(.20);check('empty_filter_hint_not_overlay_rows',not tree.get_children() and any(isinstance(w,tk.Label) and label(w)=='没有匹配的任务' and w.winfo_ismapped() for w in walk(dialog)));audit('11-empty-filter',0,a.expect_dense);choose_filter('全部');check('rows_recovered_after_filter',len(tree.get_children())==len(rows));audit('12-restored-all',2,a.expect_dense)
        if a.roundtrip:
            select(q1['label']);main_before=app.geometry()
            dialog.geometry('900x580+5+5');settle(.50);audit('13-normal-restored',2,False)
            check('resize_preserves_selection_focus',chosen()==[q1['label']] and bool(tree.focus()) and str(task_center_model_values(tree,tree.focus())[4])==q1['label'])
            dialog.geometry(a.geometry+'+5+5');settle(.50);audit('14-dense-restored',1,True)
            check('resize_roundtrip_preserves_selection_focus',chosen()==[q1['label']] and bool(tree.focus()) and str(task_center_model_values(tree,tree.focus())[4])==q1['label'])
            check('main_window_geometry_unmodified',app.geometry()==main_before)
        check('no_extra_task_windows',sum(isinstance(w,tk.Toplevel) for w in app.winfo_children() if w.winfo_ismapped())==1);check('no_callbacks',not errors)
    except Exception as exc:checks['unhandled_test_exception']=False;obs['exception']=repr(exc);obs['traceback']=traceback.format_exc();shot('test-exception')
    finally:
        j={'physicalScreen':[sw,sh],'geometry':a.geometry,'scale':a.tk_scale,'appearance':a.appearance,'checks':checks,'observations':obs,'errors':errors,'passed':bool(checks) and all(checks.values()) and not errors};(a.screens/'report.json').write_text(json.dumps(j,ensure_ascii=False,indent=2));print(json.dumps({'checks':checks,'errors':errors,'passed':j['passed']},ensure_ascii=False));inp.close();app.destroy();temp.cleanup()
    return 0 if j['passed'] else 1

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--geometry',required=True);p.add_argument('--tk-scale',type=float,required=True);p.add_argument('--appearance',choices=('light','dark'),required=True);p.add_argument('--screens',type=Path,required=True);p.add_argument('--expect-dense',action=argparse.BooleanOptionalAction,default=True);p.add_argument('--roundtrip',action='store_true');p.add_argument('--offscreen-anchor',action='store_true');raise SystemExit(run(p.parse_args()))
