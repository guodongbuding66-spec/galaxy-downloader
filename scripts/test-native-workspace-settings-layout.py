"""Actual Tk/XTest settings controls and persisted preferences on owned runtime.
No downloads, login, network or user settings/logs; controlled save IO failure.
"""
from __future__ import annotations
import argparse, hashlib, json, os, runpy, sys, tempfile, time, tkinter as tk
from pathlib import Path
from tkinter import ttk
from unittest.mock import patch
from PIL import ImageGrab
ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT/'local-engine'),str(ROOT/'scripts')]
from native_test_runtime import isolated_runtime


def run(args):
 out=args.screens.resolve();out.mkdir(parents=True,exist_ok=False)
 with tempfile.TemporaryDirectory(prefix='owned-settings-',dir=out.parent) as tmp:
  home=Path(tmp);os.environ.update(isolated_runtime(home/'runtime'))
  from desktop_appearance import save_mode,read_mode
  if args.theme=='light':save_mode('light')
  assert read_mode()==args.theme
  original=tk.Tk.__init__
  def scaled(w,*a,**kw):original(w,*a,**kw);w.tk.call('tk','scaling',args.tk_scale)
  tk.Tk.__init__=scaled
  import entrypoint, desktop_runtime as runtime, desktop_manager as manager
  from workspace_policy import load_workspace_preferences, DEFAULT_WORKSPACE_PREFERENCES, PREFERENCES_FILENAME
  from runtime_health import diagnostic_log_path, append_diagnostic_event, load_diagnostic_log
  engine=entrypoint.engine;defaults=dict(DEFAULT_WORKSPACE_PREFERENCES)
  app=engine.EngineWindow(None);app.geometry(('1366x900' if args.tk_scale<2 else '1020x720')+'+10+10')
  helper=runpy.run_path(str(ROOT/'scripts/test-native-media-cleanup-batch-ui.py'));Pointer,descendants,bounds,fully_visible=(helper[x] for x in ('Pointer','descendants','bounds','fully_visible'));pointer=Pointer()
  errors=[];app.report_callback_exception=lambda *exc:errors.append(str(exc[1]));app.tk.createcommand('bgerror',lambda msg:errors.append(str(msg)))
  prefs=engine.state_dir()/PREFERENCES_FILENAME;assert prefs.is_relative_to(home)
  report={'theme':args.theme,'scale':args.tk_scale,'layout':args.layout,'sourceSHA256':hashlib.sha256((ROOT/'local-engine/desktop_runtime.py').read_bytes()).hexdigest(),'checks':{},'screens':[],'errors':errors,'popupSelections':[]}
  checks=report['checks'];dialog=None
  def settle(seconds=.08):
   end=time.monotonic()+seconds
   while time.monotonic()<end:app.update();time.sleep(.009)
  def reveal(w):
   current=w.master;canvases=[]
   while current is not None and current is not w.winfo_toplevel():
    if isinstance(current,tk.Canvas):canvases.append(current)
    current=current.master
   for canvas in canvases:
    area=canvas.bbox('all')
    if area and area[3]>area[1]:
     top=canvas.canvasy(w.winfo_rooty()-canvas.winfo_rooty());canvas.yview_moveto((top-area[1]-(canvas.winfo_height()-w.winfo_height())/2)/(area[3]-area[1]));settle(.06)
  def hit(w):reveal(w);settle(.06);return fully_visible(w,w.winfo_toplevel())
  def click(w):
   assert hit(w),(str(w),bounds(w));w.focus_force();settle(.07);pointer.click(w);settle(.12)
  def shot(name,w=None):
   w=w or dialog;settle(.06);p=out/(name+'.png');ImageGrab.grab(xdisplay=os.environ['DISPLAY'],bbox=bounds(w)).save(p);report['screens'].append(p.name)
  def btn(top,label):return next(w for w in descendants(top) if isinstance(w,tk.Button) and str(w.cget('text'))==label)
  def opening():
   w=next(w for w in descendants(app) if isinstance(w,tk.Button) and str(w.cget('text'))=='设置' and w.winfo_ismapped())
   click(w);window=app._settings_window;assert window and window.winfo_exists() and window.winfo_ismapped()
   geometry='680x460' if args.layout=='compact' else ('1400x720' if args.tk_scale>2 else '760x720')
   window.geometry(geometry+'+10+10');settle(.22);return window
  def close(w):w.tk.call(w.protocol('WM_DELETE_WINDOW'));settle(.14);assert not w.winfo_exists()
  def label(w):
   txt=str(w.cget('text') or '')
   if 'textvariable' in w.keys() and w.cget('textvariable'):
    try:return str(w.getvar(w.cget('textvariable')))
    except tk.TclError:pass
   return txt
  def clip(w,horizontal=False):
   x,y,r,b=bounds(w);p=w.master
   while p is not None:
    a,c,d,e=bounds(p)
    if x<a or r>d or (not horizontal and (y<c or b>e)):return str(p)
    if p is dialog:break
    p=p.master
   return None
  def metrics(w):
   mapped=bool(w.winfo_ismapped());visible=hit(w) if mapped else False
   return {'name':str(w),'text':label(w) if 'text' in w.keys() else str(w.get()) if isinstance(w,ttk.Combobox) else '',
      'mapped':mapped,'hit':visible,'bounds':bounds(w),'width':w.winfo_width(),'height':w.winfo_height(),'requestWidth':w.winfo_reqwidth(),'requestHeight':w.winfo_reqheight(),'clip':clip(w) if mapped else 'unmapped'}
  def combo(values):return next(w for w in descendants(dialog) if isinstance(w,ttk.Combobox) and tuple(str(x) for x in w.cget('values'))==tuple(values))
  def controls():
   combos={'outputNameStyle':combo(tuple(manager.STYLE_KEYS)),'historyLimit':combo(('20','50','80','150','300')),'networkRetryProfile':combo(tuple(runtime.RETRY_KEYS)),'concurrentFragments':combo(('1','2','4','8','16')),'rateLimitMbps':combo(tuple(runtime.RATE_KEYS)),'diagnosticLogLimitKb':combo(('128','256','512','1024','2048')),'lowDiskWarningGb':combo(('0','1','2','5','10','20','50'))}
   toggles={}
   for key,start in {'organizeBySource':'按来源解析器','historyEnabled':'记录历史','completionAlert':'任务完成/失败','diagnosticLogEnabled':'启用本机诊断日志'}.items():
    toggles[key]=next(w for w in descendants(dialog) if isinstance(w,tk.Checkbutton) and str(w.cget('text')).startswith(start))
   return combos,toggles
  def state_of(combos,toggles):
   values={k:w.get() for k,w in combos.items()};values['outputNameStyle']=manager.STYLE_KEYS[values['outputNameStyle']];values['networkRetryProfile']=runtime.RETRY_KEYS[values['networkRetryProfile']];values['rateLimitMbps']=runtime.RATE_KEYS[values['rateLimitMbps']]
   for key in ('historyLimit','concurrentFragments','diagnosticLogLimitKb','lowDiskWarningGb'):values[key]=int(values[key])
   values.update({k:bool(int(w.getvar(w.cget('variable')))) for k,w in toggles.items()});return values
  def select_combo(w,choice):
   assert hit(w);w.focus_force();settle(.05);x,y,r,b=bounds(w)
   assert pointer.xtst.XTestFakeMotionEvent(pointer.d,-1,r-9,(y+b)//2,0)
   assert pointer.xtst.XTestFakeButtonEvent(pointer.d,1,1,0);assert pointer.xtst.XTestFakeButtonEvent(pointer.d,1,0,0);pointer.x11.XSync(pointer.d,0);settle(.1)
   # Discover the actual already-open native dropdown listbox, then click
   # its visible item. No variable or .current assignment. Merely pressing
   # Home is not a reliable cross-platform popup selection operation.
   popup=w.tk.call('ttk::combobox::PopdownWindow',str(w))
   assert int(w.tk.call('winfo','viewable',popup))
   def tcl_descend(path):
    for child in w.tk.splitlist(w.tk.call('winfo','children',path)):
     yield child;yield from tcl_descend(child)
   listbox=next(child for child in tcl_descend(popup) if w.tk.call('winfo','class',child)=='Listbox')
   index=tuple(str(x) for x in w.cget('values')).index(choice)
   w.tk.call(listbox,'see',index);settle(.04)
   bx,by,bw,bh=map(int,w.tk.splitlist(w.tk.call(listbox,'bbox',index)))
   px=int(w.tk.call('winfo','rootx',listbox))+bx+max(2,min(bw-1,20));py=int(w.tk.call('winfo','rooty',listbox))+by+bh//2
   assert str(w.tk.call('winfo','containing',px,py))==str(listbox)
   assert pointer.xtst.XTestFakeMotionEvent(pointer.d,-1,px,py,0)
   assert pointer.xtst.XTestFakeButtonEvent(pointer.d,1,1,0);assert pointer.xtst.XTestFakeButtonEvent(pointer.d,1,0,0);pointer.x11.XSync(pointer.d,0);settle(.12)
   assert w.get()==choice,(w.get(),choice)
   report['popupSelections'].append({'control':str(w),'value':choice,'actualListboxHit':True})
  def set_ui(combos,toggles,values):
   vals=dict(values);vals['outputNameStyle']=manager.STYLE_LABELS[vals['outputNameStyle']];vals['networkRetryProfile']=runtime.RETRY_LABELS[vals['networkRetryProfile']];vals['rateLimitMbps']=runtime.RATE_LABELS[vals['rateLimitMbps']]
   for k,w in combos.items():select_combo(w,str(vals[k]))
   for k,w in toggles.items():
    if bool(int(w.getvar(w.cget('variable'))))!=bool(vals[k]):click(w)
   assert state_of(combos,toggles)==values
  def status_contains(text):return any(isinstance(w,tk.Label) and text in label(w) and w.winfo_ismapped() and fully_visible(w,dialog) for w in descendants(dialog))
  def audit(combos,toggles):
   result={k:metrics(w) for k,w in {**combos,**toggles,**{f'button:{name}':btn(dialog,name) for name in ('外观','恢复默认','查看诊断日志','保存设置')}}.items()}
   labels=[]
   for w in descendants(dialog):
    if isinstance(w,tk.Label) and w.winfo_manager() and label(w).strip():
     mapped=bool(w.winfo_ismapped());visible=hit(w) if mapped else False
     labels.append({'text':label(w),'mapped':mapped,'visible':visible,'width':w.winfo_width(),'reqWidth':w.winfo_reqwidth(),'height':w.winfo_height(),'reqHeight':w.winfo_reqheight(),'horizontalClip':clip(w,True) if mapped else 'unmapped'})
   report['controlMetrics']=result;report['labelMetrics']=labels;report['actualGeometry']=[dialog.winfo_width(),dialog.winfo_height()]
   checks['all15ControlTargets']=len(result)==15 and all(m['mapped'] and m['hit'] and not m['clip'] and m['width']>=m['requestWidth']-2 and m['height']>=max(44,m['requestHeight']-2) for m in result.values())
   checks['allLabelsFitHorizontally']=all(m['mapped'] and m['visible'] and m['horizontalClip'] is None and m['width']>=m['reqWidth']-2 and m['height']>=m['reqHeight']-2 for m in labels)
   canvases=[w for w in descendants(dialog) if isinstance(w,tk.Canvas)]
   assert len(canvases)==1,len(canvases)
   canvas=canvases[0];fixed=[btn(dialog,n) for n in ('外观','恢复默认','查看诊断日志','保存设置')]
   canvas.yview_moveto(0);settle();before=[bounds(w) for w in fixed];shot('settings-top')
   canvas.yview_moveto(1);settle();checks['fixedActionsStableOnScroll']=before==[bounds(w) for w in fixed] and all(fully_visible(w,dialog) for w in fixed);shot('settings-bottom')
   report['bodyViewportHeight']=canvas.winfo_height();report['bodyViewportWidth']=canvas.winfo_width()
  def keyboard_pass(all_controls,reverse=False):
   first=btn(dialog,'外观');first.focus_force();settle(.06);visited=set();shift=pointer.x11.XKeysymToKeycode(pointer.d,pointer.x11.XStringToKeysym(b'Shift_L'));tab=pointer.x11.XKeysymToKeycode(pointer.d,pointer.x11.XStringToKeysym(b'Tab'))
   for _ in range(60):
    if reverse:pointer.xtst.XTestFakeKeyEvent(pointer.d,shift,1,0)
    pointer.xtst.XTestFakeKeyEvent(pointer.d,tab,1,0);pointer.xtst.XTestFakeKeyEvent(pointer.d,tab,0,0)
    if reverse:pointer.xtst.XTestFakeKeyEvent(pointer.d,shift,0,0)
    pointer.x11.XSync(pointer.d,0);settle(.045)
    w=dialog.focus_get()
    if w is first:break
    assert w is not None and w.winfo_toplevel() is dialog and w not in visited,('focus cycle',str(w))
    if w in all_controls:assert fully_visible(w,dialog),('focused control clipped',str(w),bounds(w))
    visited.add(w)
   else:raise AssertionError('keyboard traversal did not cycle')
   assert set(all_controls)-{first}<=visited,('controls skipped',[str(w) for w in set(all_controls)-{first}-visited])
   return len(visited)+1
  try:
   settle(.15);assert load_workspace_preferences(engine)==defaults and not prefs.exists()
   dialog=opening();combos,toggles=controls();assert state_of(combos,toggles)==defaults;audit(combos,toggles)
   if args.baseline:
    report['baselineDefects']=[k for k,v in checks.items() if not v];assert report['baselineDefects'];return False
   all_controls=[*combos.values(),*toggles.values(),*[btn(dialog,n) for n in ('外观','恢复默认','查看诊断日志','保存设置')]]
   original_geometry=f"{dialog.winfo_width()}x{dialog.winfo_height()}"
   alternate='680x460' if args.layout=='normal' else ('1400x720' if args.tk_scale>2 else '760x720')
   report['resizeControls']=[]
   for geometry in (alternate,original_geometry):
    dialog.geometry(geometry+'+10+10');settle(.17)
    reached={str(w):hit(w) and w.winfo_width()>=w.winfo_reqwidth()-2 and w.winfo_height()>=44 for w in all_controls}
    report['resizeControls'].append({'geometry':[dialog.winfo_width(),dialog.winfo_height()],'reachable':reached})
   checks['bothResizeTransitionsKeepAllControls']=all(all(x['reachable'].values()) for x in report['resizeControls'])
   report['keyboard']={'forward':keyboard_pass(all_controls),'reverse':keyboard_pass(all_controls,True)};checks['all15KeyboardBothDirections']=all(n>=15 for n in report['keyboard'].values())
   # Existing child dialogs remain physically reachable and no opt-in data
   # is written by opening them. No system directory handoff occurs.
   click(btn(dialog,'外观'));appearance=dialog._appearance_window;assert appearance.winfo_exists();shot('appearance-actual',appearance);click(btn(appearance,'关闭'));checks['appearanceOpenedWithoutChanging']=not appearance.winfo_exists() and read_mode()==args.theme and not prefs.exists()
   click(btn(dialog,'查看诊断日志'));log=app._diagnostic_log_window;assert log.winfo_exists();shot('diagnostic-actual',log);close(log);checks['defaultDiagnosticOff']=not diagnostic_log_path(engine).exists() and not load_workspace_preferences(engine)['diagnosticLogEnabled'] and not append_diagnostic_event(engine,'INFO','OWNED-default-off') and not diagnostic_log_path(engine).exists()
   custom={'outputNameStyle':'id-title','organizeBySource':True,'historyEnabled':False,'historyLimit':150,'networkRetryProfile':'resilient','rateLimitMbps':5,'concurrentFragments':8,'completionAlert':True,'diagnosticLogEnabled':True,'diagnosticLogLimitKb':1024,'lowDiskWarningGb':10}
   set_ui(combos,toggles,custom);checks['all11DraftOnly']=load_workspace_preferences(engine)==defaults and not prefs.exists() and status_contains('尚未保存') and not append_diagnostic_event(engine,'INFO','OWNED-draft-off') and not diagnostic_log_path(engine).exists()
   preview=next(w for w in descendants(dialog) if isinstance(w,tk.Label) and 'downloads/YouTube/abc123' in label(w));reveal(preview);settle();checks['actualPreviewMatchesOptions']='8 分片' in label(preview) and '5 Mbps' in label(preview) and '重试 20 / 分片 20' in label(preview);shot('draft-preview')
   click(btn(dialog,'恢复默认'));checks['resetStagedNotPersisted']=state_of(combos,toggles)==defaults and not prefs.exists() and status_contains('尚未保存')
   set_ui(combos,toggles,custom);click(btn(dialog,'保存设置'));checks['all11PersistedExactly']=load_workspace_preferences(engine)==custom and json.loads(prefs.read_text())==custom and status_contains('已保存');shot('saved-custom')
   checks['explicitDiagnosticOptInActualWrite']=append_diagnostic_event(engine,'INFO','OWNED-settings-opt-in','self-authored event') and any('OWNED-settings-opt-in' in x for x in load_diagnostic_log(engine))
   original_hash=hashlib.sha256(prefs.read_bytes()).hexdigest();close(dialog);dialog=opening();combos,toggles=controls();checks['reopenAll11Values']=state_of(combos,toggles)==custom
   click(btn(dialog,'恢复默认'));checks['resetDoesNotOverwriteSaved']=state_of(combos,toggles)==defaults and hashlib.sha256(prefs.read_bytes()).hexdigest()==original_hash;close(dialog);dialog=opening();combos,toggles=controls();checks['closeUnsavedLeavesPriorValues']=state_of(combos,toggles)==custom
   click(btn(dialog,'恢复默认'))
   with patch.object(runtime,'save_workspace_preferences',side_effect=OSError('owned test write failure')):click(btn(dialog,'保存设置'))
   checks['saveFailurePreservesPriorAndShowsError']=hashlib.sha256(prefs.read_bytes()).hexdigest()==original_hash and status_contains('保存失败') and not errors;shot('save-failure')
   click(btn(dialog,'保存设置'));checks['explicitResetSaveRestoresSafeDefaults']=load_workspace_preferences(engine)==defaults and json.loads(prefs.read_text())==defaults and status_contains('已保存');shot('saved-defaults');close(dialog);dialog=opening();combos,toggles=controls();checks['defaultsReopenAll11']=state_of(combos,toggles)==defaults
   # New diagnostic entries remain disabled after a default save; old
   # user-approved local entries remain untouched, never automatically deleted.
   log_path=diagnostic_log_path(engine);before_log=hashlib.sha256(log_path.read_bytes()).hexdigest()
   checks['defaultAgainStopsNewLogWrites']=not append_diagnostic_event(engine,'INFO','OWNED-after-off') and hashlib.sha256(log_path.read_bytes()).hexdigest()==before_log and any('OWNED-settings-opt-in' in x for x in load_diagnostic_log(engine))
   checks['ownedSettingsAndLogPaths']=prefs.is_relative_to(home) and log_path.is_relative_to(home);checks['noCallbackErrors']=not errors
   report['persistedDefaults']=json.loads(prefs.read_text());shot('reopened-defaults')
  except BaseException as exc:
   report['failure']=repr(exc);print('HARNESS',repr(exc),flush=True)
   if dialog and dialog.winfo_exists():
    try:shot('failure')
    except Exception:pass
   raise
  finally:
   report['result']='PASS' if all(v is True for v in checks.values()) and not errors and not report.get('failure') else 'FAIL'
   (out/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf8');pointer.close();app.destroy()
  print('CHECKS',json.dumps(checks,ensure_ascii=False),flush=True);assert report['result']=='PASS',(checks,errors)
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('--screens',type=Path,required=True);p.add_argument('--tk-scale',type=float,required=True);p.add_argument('--theme',choices=('light','dark'),required=True);p.add_argument('--layout',choices=('normal','compact'),required=True);p.add_argument('--baseline',action='store_true');result=run(p.parse_args());sys.exit(1 if result is False else 0)
