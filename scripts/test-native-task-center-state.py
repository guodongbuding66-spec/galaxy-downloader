"""Actual Tk Task Center state/summary/recovery and refresh regression.
Controlled local aria2 snapshots, no transfer start, no remote requests or user data.
"""
from __future__ import annotations
import argparse
from dataclasses import replace
import json,os,runpy,sys,tempfile,time,tkinter as tk
from pathlib import Path
from tkinter import ttk
import tkinter.font as tkfont
from types import SimpleNamespace
from PIL import ImageGrab

ROOT=Path(__file__).resolve().parent
SOURCE=ROOT.parent if (ROOT.parent/'local-engine').exists() else ROOT/'source'
sys.path.insert(0,str(SOURCE/'local-engine'))
sys.path.insert(0,str(SOURCE/'scripts'))
from native_test_runtime import isolated_runtime, task_center_model_values


def main():
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('--screens',type=Path,required=True);p.add_argument('--geometry',default='1120x720');p.add_argument('--tk-scale',type=float,default=1.333);p.add_argument('--appearance',choices=('light','dark'),default='light');a=p.parse_args()
 out=a.screens.resolve();out.mkdir(parents=True,exist_ok=False)
 with tempfile.TemporaryDirectory(prefix='galaxy-r60-owned-') as temp:
  root=Path(temp);os.environ.update(isolated_runtime(root/'runtime'))
  from desktop_appearance import save_mode
  save_mode(a.appearance)
  original_init=tk.Tk.__init__
  def scaled(widget,*args,**kwargs):
   original_init(widget,*args,**kwargs);widget.tk.call('tk','scaling',a.tk_scale)
  tk.Tk.__init__=scaled
  import entrypoint,task_center
  from aria2_transfer import Aria2TransferSnapshot,Aria2Progress
  from aria2_task_provider import register_aria2_session,_provider_snapshots
  from desktop_hooks import show_desktop_presenter
  from desktop_design_tokens import THEME_MODE
  assert THEME_MODE==a.appearance
  Pointer=runpy.run_path(str(SOURCE/'scripts/test-native-media-cleanup-batch-ui.py'))['Pointer']
  app=entrypoint.engine.EngineWindow(None);app.geometry('1366x900+10+10');app.update()
  errors=[];calls=[];messages=[];checks={};evidence={};shots=[];admissions=[];boundary=[]
  app.report_callback_exception=lambda *exc:errors.append(str(exc[1]))
  app.tk.createcommand('bgerror',lambda message:errors.append(str(message)))
  pointer=Pointer()
  path=root/'owned-checkpoint';path.mkdir()
  class FixtureSession:
   def __init__(self,title,state,**options):
    self.title=title
    self.available=True
    self.options=SimpleNamespace(source='https://owned.fixture.invalid/only-test',file_name=title)
    self.current=Aria2TransferSnapshot(state,1,3,Aria2Progress(12,'1MiB','5s',1),path,**options)
   def snapshot(self):
    if not self.available:raise RuntimeError("Owned provider fixture removed")
    return self.current
   def local_output_location(self):return path if self.current.checkpoint_directory else None
   def pause(self):calls.append([self.title,'pause']);self.current=replace(self.current,state='paused');return True
   def resume(self):calls.append([self.title,'resume']);self.current=replace(self.current,state='queued');return True
   def cancel(self):calls.append([self.title,'cancel']);self.current=replace(self.current,state='cancelled');return True
   def retry(self):calls.append([self.title,'retry']);self.current=replace(self.current,state='queued');return True
  specs=[
   ('Owned HTTP restart','paused',dict(direct_without_sha=True,restart_required=True,checkpoint_directory=path,retained_checkpoint_directories=(root/'owned-old-A',))),
   ('Owned strong ETag','paused',dict(direct_without_sha=True,strong_etag_verified=True,verified_range_bytes=1048576,verified_range_total=8388608,checkpoint_directory=path)),
   ('Owned publication pending','paused',dict(direct_without_sha=True,publication_pending=True,checkpoint_directory=path)),
   ('Owned SHA checkpoint','paused',dict(checkpoint_directory=path)),
   ('Owned no checkpoint','paused',dict(direct_without_sha=True)),
   ('Owned waiting','queued',dict(direct_without_sha=True)),
   ('Owned active','running',dict(direct_without_sha=True)),
   ('Owned failed restart','failed',dict(direct_without_sha=True,restart_required=True,checkpoint_directory=path,error='Owned fixture incomplete')),
   ('Owned cancelled','cancelled',dict(direct_without_sha=True,restart_required=True,checkpoint_directory=path)),
   ('Owned completed','completed',dict(direct_without_sha=True)),
  ]
  sessions={}
  for title,state,opts in specs:
   obj=FixtureSession(title,state,**opts);sessions[title]=obj;obj.task_id=register_aria2_session(obj,title=title)
  app.get_resume_jobs=lambda:[
   {'id':'r60-native-continue','state':'interrupted','sourceHost':'owned.fixture.invalid','label':'Owned interrupted continue','videoQuality':'best','progress':42,'resumeMode':'continue'},
   {'id':'r60-native-restart','state':'interrupted','sourceHost':'owned.fixture.invalid','label':'Owned interrupted restart','videoQuality':'best','progress':10,'resumeMode':'restart'},
  ]
  # The synthetic records and their complete-read capability share one snapshot.
  app.get_resume_state_snapshot=lambda:(app.get_resume_jobs(),False)
  # New safe-source presentation fixture; keep stale-action checks independent of legacy consent.
  history=dict(id='r60-history',state='failed',sourceHost='owned.fixture.invalid',sourceUrl='https://owned.fixture.invalid/first',videoQuality='best',finishedAt='2026-12-26T00:00:00Z',fileName='Owned history refresh',detail='Owned history first detail',failureAdvice='Owned history first advice',failureLabel='Owned failure',retryable=True,smartRetryable=True,retrySourceStatus='safe-source')
  task_center.load_history=lambda _engine:[dict(history)]
  task_center._standard_retry=lambda _window,_engine,item,_parent:boundary.append(['retry',item['id']])
  task_center._smart_retry=lambda _window,_engine,item,_parent:boundary.append(['smart',item['id']])
  task_center.extras._open_path=lambda path,select_file=False:boundary.append(['open',path.name,select_file])
  original_provider_action=task_center.perform_local_task_action
  def provider_action(provider,task_id,action):
   admissions.append([provider,task_id,action]);return original_provider_action(provider,task_id,action)
  task_center.perform_local_task_action=provider_action
  original_set_status=app.set_status
  def set_status(status,message,*args,**kwargs):
   messages.append(str(message));return original_set_status(status,message,*args,**kwargs)
  app.set_status=set_status
  def settle(seconds=.08):
   end=time.monotonic()+seconds
   while time.monotonic()<end:
    app.update();time.sleep(.008)
  def descendants(widget):
   for child in widget.winfo_children():
    yield child;yield from descendants(child)
  def box(widget):
   return [widget.winfo_rootx(),widget.winfo_rooty(),widget.winfo_width(),widget.winfo_height()]
  def shot(name):
   settle(.05);x,y,w,h=box(dialog);name=name+'.png';ImageGrab.grab(xdisplay=os.environ['DISPLAY'],bbox=(x,y,x+w,y+h)).save(out/name);shots.append(name)
  def labels():
   result=[]
   for widget in descendants(dialog):
    if not isinstance(widget,tk.Label):continue
    var=str(widget.cget('textvariable'))
    text=str(dialog.getvar(var)) if var else str(widget.cget('text'))
    result.append((widget,text))
   return result
  def summary():
   return next(text for _w,text in labels() if text.startswith('当前 '))
  def summary_geometry():
   widget,text=next((w,t) for w,t in labels() if t.startswith('当前 '))
   return {'text':text,'bounds':box(widget),'parent':box(widget.master),'required':[widget.winfo_reqwidth(),widget.winfo_reqheight()],'mapped':bool(widget.winfo_ismapped())}
  def actions():
   return {str(w.cget('text')):w for w in descendants(dialog) if isinstance(w,tk.Button)}
  def enabled(label):
   target=actions().get(label);return bool(target and str(target.cget('state'))!='disabled')
  def button_state():
   return {key:enabled(key) for key in actions()}
  def click(label):
   widget=actions()[label];assert enabled(label),(label,button_state())
   widget.focus_force();settle();pointer.click(widget);settle(.16)
  def click_with_boundary_change(label,mutate):
   # A real pointer click enters the product's Tk callback. Inject the
   # controlled provider/history change at the exact moment before the
   # unmodified registered Tcl callback runs, so no periodic timer can
   # have refreshed the visible button first.
   widget=actions()[label];assert enabled(label),(label,button_state())
   original=str(widget.cget('command'));seen=[]
   def wrapper():
    seen.append({'label':str(widget.cget('text')),'beforeState':str(widget.cget('state'))})
    mutate()
    widget.tk.call(original)
   widget.configure(command=wrapper)
   try:
    widget.focus_force();settle(.04);pointer.click(widget);settle(.12)
   finally:
    widget.configure(command=original)
   assert len(seen)==1 and seen[0]['beforeState'] in {'normal','active'},(label,seen)
   return seen[0]
  def row(label):
   return next((i,tree.item(i,'values')) for i in tree.get_children() if task_center_model_values(tree,i)[4]==label)
  def select(label):
   iid,_=row(label);tree.see(iid);tree.xview_moveto(0);settle()
   settle(.52)
   x,y,w,h=tree.bbox(iid,'state');px=tree.winfo_rootx()+x+w//2;py=tree.winfo_rooty()+y+h//2
   assert app.winfo_containing(px,py) is tree,(label,tree.bbox(iid))
   assert pointer.xtst.XTestFakeMotionEvent(pointer.d,-1,px,py,0)
   assert pointer.xtst.XTestFakeButtonEvent(pointer.d,1,1,0)
   assert pointer.xtst.XTestFakeButtonEvent(pointer.d,1,0,0)
   pointer.x11.XSync(pointer.d,0);settle()
   assert tree.selection()==(iid,),(label,tree.selection())
   return iid
  def details():return detail.get('1.0','end-1c')
  def selected(label,name):
   iid=select(label);value={'iid':iid,'values':list(tree.item(iid,'values')),'details':details(),'actions':button_state()}
   shot(name);return value
  expected_summary='当前 1 · 等待 1 · 暂停 5 · 中断 2 · 完成 1 · 失败 2 · 取消 1'
  expected_labels={
   'Owned HTTP restart':'从头下载','Owned strong ETag':'核验后续传','Owned publication pending':'待核验发布','Owned SHA checkpoint':'核验后继续','Owned no checkpoint':'从零开始','Owned waiting':'—','Owned active':'—','Owned failed restart':'从头重试','Owned cancelled':'不提供恢复','Owned completed':'—','Owned interrupted continue':'重新开始','Owned interrupted restart':'重新开始',
  }
  try:
   show_desktop_presenter(app,'history');settle(.1)
   dialog=app._task_center_window;dialog.geometry(a.geometry+'+10+10');settle(.25)
   tree=next(w for w in descendants(dialog) if isinstance(w,ttk.Treeview))
   detail=next(w for w in descendants(dialog) if isinstance(w,tk.Text))
   combo=next(w for w in descendants(dialog) if isinstance(w,ttk.Combobox))
   evidence['initialRows']=[list(tree.item(i,'values')) for i in tree.get_children()]
   evidence['summary']=summary_geometry();checks['allStatesAccounted']=summary()==expected_summary and len(tree.get_children())==13
   sg=evidence['summary'];x,y,w,h=sg['bounds'];px,py,pw,ph=sg['parent']
   checks['summaryFits']=sg['mapped'] and w>=sg['required'][0] and h>=sg['required'][1] and px<=x and py<=y and x+w<=px+pw and y+h<=py+ph
   actual_labels={label:row(label)[1][5] for label in expected_labels};evidence['recoveryLabels']=actual_labels
   checks['modeLabelsTruthful']=actual_labels==expected_labels
   legacy_rows=task_center._resume_rows(app,SimpleNamespace(_galaxy_native_media_output_guard=False))
   current_rows=task_center._resume_rows(app,entrypoint.engine)
   evidence['legacyPolicy']={'current':[r['recoveryLabel'] for r in current_rows],'unguarded':[r['recoveryLabel'] for r in legacy_rows],'rawModes':[r['resume']['resumeMode'] for r in current_rows]}
   checks['legacyResumeUsesCurrentPolicy']=bool(getattr(entrypoint.engine,'_galaxy_native_media_output_guard',False)) and evidence['legacyPolicy']=={'current':['重新开始','重新开始'],'unguarded':['尝试续传','重新开始'],'rawModes':['continue','restart']}
   style=ttk.Style(dialog);metrics=tkfont.Font(master=dialog,font=style.lookup(tree.cget('style'),'font'))
   column_width=int(tree.column('recovery','width'));required=max(metrics.measure(t) for t in expected_labels.values())+16
   evidence['recoveryGeometry']={'width':column_width,'required':required,'xview':list(tree.xview())}
   checks['recoveryColumnFits']=column_width>=required
   shot('01-all-states')
   # Actual X double-click recognition can occur with two different rows
   # occupying the same screen pixel after a scroll. Observe the real event
   # from a preceding bindtag, never fabricate a Double-1 event.
   double_events=[]
   probe_tag='R60ObservedDouble'
   tree.bind_class(probe_tag,'<Double-1>',lambda event:double_events.append(tree.identify_row(event.y)))
   tree.bindtags((probe_tag,*tree.bindtags()))
   def pointer_at(px,py):
    assert pointer.xtst.XTestFakeMotionEvent(pointer.d,-1,px,py,0)
    assert pointer.xtst.XTestFakeButtonEvent(pointer.d,1,1,0)
    assert pointer.xtst.XTestFakeButtonEvent(pointer.d,1,0,0)
    pointer.x11.XSync(pointer.d,0);app.update()
   restart_iid,_=row('Owned HTTP restart');strong_iid,_=row('Owned strong ETag')
   tree.see(restart_iid);tree.xview_moveto(0);settle(.60)
   x,y,w,h=tree.bbox(restart_iid,'state');local_x=x+w//2;local_y=y+h//2
   px,py=tree.winfo_rootx()+local_x,tree.winfo_rooty()+local_y
   initial_call_count=len(calls);initial_admission_count=len(admissions)
   pointer_at(px,py);assert tree.selection()==(restart_iid,)
   tree.yview_scroll(1,'units');app.update_idletasks()
   assert tree.identify_row(local_y)==strong_iid,(tree.identify_row(local_y),strong_iid)
   pointer_at(px,py)
   cross={'doubleEvents':list(double_events),'first':restart_iid,'second':strong_iid,'selection':list(tree.selection()),'calls':calls[initial_call_count:],'admissions':admissions[initial_admission_count:]}
   checks['doubleClickDifferentRowDoesNotActivate']=cross=={'doubleEvents':[strong_iid],'first':restart_iid,'second':strong_iid,'selection':[strong_iid],'calls':[],'admissions':[]}
   evidence['crossRowDouble']=cross;shot('01b-cross-row-double-safe')
   double_events.clear();tree.see(restart_iid);tree.xview_moveto(0);settle(.60)
   x,y,w,h=tree.bbox(restart_iid,'state');px=tree.winfo_rootx()+x+w//2;py=tree.winfo_rooty()+y+h//2
   pointer_at(px,py);pointer_at(px,py)
   explicit_required={'doubleEvents':list(double_events),'selection':list(tree.selection()),'calls':calls[initial_call_count:],'admissions':admissions[initial_admission_count:]}
   checks['restartDoubleClickRequiresExplicitButton']=explicit_required=={'doubleEvents':[restart_iid],'selection':[restart_iid],'calls':[],'admissions':[]}
   evidence['restartDouble']=explicit_required;shot('01c-restart-double-safe')
   # A legitimate double-click on the same currently resumable row still
   # performs exactly one admitted action on that ID.
   strong_session=sessions['Owned strong ETag'];original_strong=strong_session.current
   double_events.clear();tree.see(strong_iid);tree.xview_moveto(0);settle(.60);messages.clear()
   x,y,w,h=tree.bbox(strong_iid,'state');px=tree.winfo_rootx()+x+w//2;py=tree.winfo_rooty()+y+h//2
   pointer_at(px,py);pointer_at(px,py);settle(.08)
   allowed_double={'doubleEvents':list(double_events),'calls':calls[initial_call_count:],'admissions':admissions[initial_admission_count:],'messages':messages[:],'newState':strong_session.current.state}
   checks['sameVerifiedRowDoubleClickPreserved']=allowed_double['doubleEvents']==[strong_iid] and allowed_double['calls']==[['Owned strong ETag','resume']] and allowed_double['admissions']==[['aria2',strong_session.task_id,'resume']] and allowed_double['newState']=='queued' and any('重新核验' in m for m in allowed_double['messages'])
   evidence['verifiedDouble']=allowed_double;shot('01d-verified-double-allowed')
   # Restore only our controlled fixture for the remaining independent UI cases.
   strong_session.current=original_strong;calls.clear();admissions.clear();messages.clear();settle(.85)
   tree.bindtags(tuple(t for t in tree.bindtags() if t!=probe_tag))
   settle(.60)
   restart=selected('Owned HTTP restart','02-restart-paused')
   strong=selected('Owned strong ETag','03-verified-etag-paused')
   pending=selected('Owned publication pending','04-publication-pending')
   waiting=selected('Owned waiting','05-waiting')
   cancelled=selected('Owned cancelled','06-cancelled')
   failed=selected('Owned failed restart','07-failed-restart')
   evidence['selected']={'restart':restart,'strong':strong,'publication':pending,'waiting':waiting,'cancelled':cancelled,'failed':failed}
   checks['actionAdmissionUnchanged']=all((
    restart['actions'].get('从头下载') is True,restart['actions'].get('取消任务') is True,
    strong['actions'].get('继续任务') is True,strong['actions'].get('取消任务') is True,
    pending['actions'].get('继续任务') is True,
    waiting['actions'].get('取消任务') is True,waiting['actions'].get('继续任务') is False,
    cancelled['actions'].get('移除等待') is False,cancelled['actions'].get('原参数重试') is False,
    failed['actions'].get('从头重试') is True,
   ))
   checks['restartWarningPreserved']='从零重新下载' in restart['details'] and '不拼接不同版本' in restart['details']
   checks['etagWarningPreserved']='继续须重新核验本地字节和服务端强 ETag' in strong['details']
   checks['publicationWarningPreserved']='核验通过并处理目标冲突后' in pending['details']
   combo.current(list(task_center.FILTERS).index('暂停'));settle(.1)
   evidence['filtered']={'summary':summary(),'rows':[list(tree.item(i,'values')) for i in tree.get_children()]};shot('08-filter-paused')
   checks['filterDoesNotChangeGlobalCounts']=summary()==expected_summary and len(tree.get_children())==5
   combo.current(0);settle(.15)
   # Change only detail and advice, same identity, visible state/progress/label.
   selected_id=select('Owned HTTP restart')
   old=details();s=sessions['Owned HTTP restart'];s.current=replace(s.current,progress=replace(s.current.progress,speed='9MiB'))
   settle(1.0);mid=details()
   s.current=replace(s.current,retained_checkpoint_directories=(root/'owned-old-B',))
   settle(1.0);new=details();shot('09-update-without-state-change')
   evidence['refreshDetail']={'old':old,'middle':mid,'new':new,'selected':list(tree.selection()),'iid':selected_id}
   checks['detailRefresh']='速度 9MiB/s' in mid and '速度 1MiB/s' not in mid
   checks['adviceRefresh']='owned-old-B' in new and 'owned-old-A' not in new
   checks['selectionPreserved']=tree.selection()==(selected_id,)
   # Same running row/progress, provider transport proof advances.
   source_iid=select('Owned active');active=sessions['Owned active'];old_active=list(row(active.title)[1])
   old_raw=task_center_model_values(tree,source_iid);old_detail=details()
   active.current=replace(active.current,strong_etag_verified=True,verified_range_bytes=1024,verified_range_total=10240)
   settle(1.0);new_iid,new_active=row(active.title);new_active=list(new_active);shot('10-source-display-refresh')
   new_raw=task_center_model_values(tree,new_iid)
   budget=int(tree.column('source','width'))-16
   def source_visual(raw,shown):
    if metrics.measure(raw)<=budget:
     return shown==raw
    tail_fits=metrics.measure('…'+raw[-1])<=budget
    return ('…' in shown and 0<metrics.measure(shown)<=budget
            and (not tail_fits or shown.endswith(raw[-1])))
   both_tails_fit=all(metrics.measure('…'+v[-1])<=budget for v in (old_raw[1],new_raw[1]))
   # The actual 900x580@200 regression had budget 54 and both tails 48px.
   # Do not let a later width regression silently evade its visual proof.
   expected_distinct_tail=bool(a.tk_scale>1.8 and dialog.winfo_width()>=900)
   checks['sourceRefreshPhysicalTailPrecondition']=not expected_distinct_tail or both_tails_fit
   evidence['sourceRefresh']={'old':old_active,'new':new_active,'oldRaw':old_raw,'newRaw':new_raw,
      'oldDetail':old_detail,'detail':details(),'sameIid':new_iid==source_iid,'budget':budget,
      'tailWidths':[metrics.measure('…'+v[-1]) for v in (old_raw[1],new_raw[1])]}
   checks['sourceColumnRefresh']=(old_raw[1]=='HTTP 单流' and new_raw[1]=='HTTP 核验区间'
      and source_visual(old_raw[1],old_active[1]) and source_visual(new_raw[1],new_active[1])
      and (not both_tails_fit or old_active[1]!=new_active[1]) and new_iid==source_iid
      and tree.selection()==(source_iid,) and old_raw[1] in old_detail and new_raw[1] in details())
   # Same history columns, mutable retry eligibility, source link, detail/advice.
   select('Owned history refresh');hist_before=details();before_buttons=button_state()
   history.update(sourceUrl='https://owned.fixture.invalid/second',detail='Owned history second detail',failureAdvice='Owned history second advice',retryable=False,smartRetryable=False)
   settle(1.0);after_buttons=button_state();hist_after=details()
   click('复制来源');value=app.clipboard_get();shot('11-history-fields-refresh')
   evidence['historyRefresh']={'before':hist_before,'after':hist_after,'beforeButtons':before_buttons,'afterButtons':after_buttons,'clipboard':value}
   checks['historyMetadataAndActionRefresh']='Owned history second detail' in hist_after and 'Owned history second advice' in hist_after and before_buttons.get('原参数重试') is True and after_buttons.get('原参数重试') is False and after_buttons.get('智能重试') is False and value=='https://owned.fixture.invalid/second'
   # Reproduce a changed source/permission *after* the user hits the old
   # enabled action, before the original callback's first instruction.
   history.update(retryable=True,smartRetryable=True);settle(.85);select('Owned history refresh')
   messages.clear();old_count=len(boundary)
   pre_retry=click_with_boundary_change('原参数重试',lambda:history.update(retryable=False))
   stale_retry={'entry':pre_retry,'called':boundary[old_count:],'enabledAfter':enabled('原参数重试'),'messages':messages[:]}
   history.update(retryable=True,smartRetryable=True);settle(.85);select('Owned history refresh')
   messages.clear();old_count=len(boundary)
   pre_smart=click_with_boundary_change('智能重试',lambda:history.update(smartRetryable=False))
   stale_smart={'entry':pre_smart,'called':boundary[old_count:],'enabledAfter':enabled('智能重试'),'messages':messages[:]}
   evidence['staleHistoryActions']={'retry':stale_retry,'smart':stale_smart}
   checks['staleHistoryActionsRejected']=all(not r['called'] and not r['enabledAfter'] and not r['messages'] for r in (stale_retry,stale_smart))
   shot('13-stale-retry-rejected')
   # Stale copy intent cannot copy either the old or the newly changed
   # link. The next explicit click may copy the now-visible current value.
   select('Owned history refresh')
   app.clipboard_clear();app.clipboard_append('owned-clipboard-before');app.update_idletasks()
   pre_copy=click_with_boundary_change('复制来源',lambda:history.update(sourceUrl='https://owned.fixture.invalid/third'))
   retained_clip=app.clipboard_get();fresh_copy_detail=details()
   click('复制来源');fresh_clip=app.clipboard_get()
   evidence['staleCopy']={'entry':pre_copy,'retained':retained_clip,'fresh':fresh_clip,'detail':fresh_copy_detail}
   checks['staleCopyRequiresNewIntent']=retained_clip=='owned-clipboard-before' and fresh_clip=='https://owned.fixture.invalid/third' and 'https://owned.fixture.invalid/third' in fresh_copy_detail
   shot('14-stale-copy-then-new')
   # Owned files only; never execute or open real content.
   file_a=root/'owned-A.txt';file_b=root/'owned-B.txt'
   file_a.write_text('owned A');file_b.write_text('owned B')
   history.update(filePath=str(file_a));settle(.85);select('Owned history refresh')
   old_count=len(boundary)
   pre_open=click_with_boundary_change('打开文件',lambda:history.update(filePath=str(file_b)))
   rejected_open=boundary[old_count:];click('打开文件');new_open=boundary[old_count:]
   evidence['staleOpen']={'entry':pre_open,'oldCalled':rejected_open,'freshCalled':new_open}
   checks['staleOpenRequiresNewIntent']=rejected_open==[] and new_open==[['open','owned-B.txt',False]]
   shot('15-stale-open-then-current')
   # A revoked provider action, a changed recovery mode, and a disappearing
   # ID must not reach even the provider action admission boundary.
   provider_races={}
   def stale_provider(title,label,mutate,name):
    select(title);before_calls=len(calls);before_admission=len(admissions);messages.clear()
    admission=click_with_boundary_change(label,mutate)
    provider_races[name]={'entry':admission,'providerAdmissions':admissions[before_admission:],'calls':calls[before_calls:],'messages':messages[:],'selected':[list(tree.item(i,'values')) for i in tree.selection()]}
    shot('16-'+name)
   etag=sessions['Owned strong ETag']
   stale_provider(etag.title,'继续任务',lambda:setattr(etag,'current',replace(etag.current,state='cancelled')),'provider-revoked')
   pub=sessions['Owned publication pending']
   stale_provider(pub.title,'继续任务',lambda:setattr(pub,'current',replace(pub.current,publication_pending=False,restart_required=True)),'recovery-mode-changed')
   sha=sessions['Owned SHA checkpoint']
   stale_provider(sha.title,'继续任务',lambda:setattr(sha,'available',False),'provider-disappeared')
   failure=sessions['Owned failed restart']
   stale_provider(failure.title,'从头重试',lambda:setattr(failure,'current',replace(failure.current,state='completed',restart_required=False,error='')),'retry-revoked')
   evidence['staleProviderActions']=provider_races
   checks['staleProviderActionsRejected']=all(not r['providerAdmissions'] and not r['calls'] and not r['messages'] for r in provider_races.values())
   checks['disappearedSelectionNotReused']=provider_races['provider-disappeared']['selected']==[] and len(tree.get_children())==12
   # Genuine pointer action through production provider registry, controlled
   # session only. It must not announce fictional resume from a byte offset.
   select('Owned HTTP restart');messages.clear();click('从头下载')
   evidence['restartAction']={'calls':calls[:],'admissions':admissions[:],'messages':messages[:],'newState':sessions['Owned HTTP restart'].current.state}
   checks['restartActionMessageTruthful']=calls==[['Owned HTTP restart','resume']] and admissions==[['aria2',sessions['Owned HTTP restart'].task_id,'resume']] and sessions['Owned HTTP restart'].current.state=='queued' and any('从头' in m and '从断点继续' not in m for m in messages)
   shot('12-restart-action')
   checks['noTkErrors']=not errors
   result={'result':'PASS' if all(checks.values()) else 'FAIL','geometry':a.geometry,'scale':a.tk_scale,'appearance':a.appearance,'checks':checks,'evidence':evidence,'errors':errors,'screens':shots}
   (out/'report.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
   print(json.dumps({'result':result['result'],'checks':checks,'summary':evidence['summary'],'labels':actual_labels},ensure_ascii=False),flush=True)
   return 0 if all(checks.values()) else 1
  except Exception:
   if getattr(app,'_task_center_window',None):
    dialog=app._task_center_window;shot('harness-error')
   raise
  finally:
   try:
    if getattr(app,'_task_center_window',None):app._task_center_window.destroy()
    app.destroy()
   except tk.TclError:pass

if __name__=='__main__':raise SystemExit(main())
