"""Native workbench hierarchy, real Tk hit targets and truthful phase feedback.
Parser/submission adapters are explicitly fixture-only; no remote media or
successful download is claimed. Existing native receipt gates cover transfer.
"""
from __future__ import annotations
import argparse, hashlib, json, os, runpy, sys, tempfile, threading, time, tkinter as tk
from pathlib import Path
from types import SimpleNamespace
from tkinter import font as tkfont, ttk
from unittest.mock import patch
from PIL import ImageGrab
ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT/'local-engine'),str(ROOT/'scripts')]
from native_test_runtime import isolated_runtime
from native_workbench_test_views import ensure_target_view


def run(args):
 out=args.screens.resolve();out.mkdir(parents=True,exist_ok=False)
 with tempfile.TemporaryDirectory(prefix='owned-main-polish-',dir=out.parent) as tmp:
  home=Path(tmp);os.environ.update(isolated_runtime(home/'runtime'));os.environ['GALAXY_REDUCE_MOTION']='1' if args.reduce else '0';os.environ['REDUCE_MOTION']='1' if args.reduce else '0'
  from desktop_appearance import save_mode,read_mode
  if args.theme=='light':save_mode('light')
  assert read_mode()==args.theme
  original=tk.Tk.__init__
  def scaled(w,*a,**kw):original(w,*a,**kw);w.tk.call('tk','scaling',args.tk_scale)
  tk.Tk.__init__=scaled
  import entrypoint, desktop_ui as ui, desktop_download_workbench as workbench, bridge
  from desktop_design_tokens import COLOR
  engine=entrypoint.engine
  app=engine.EngineWindow(None);app.geometry(args.geometry+'+10+10')
  helper=runpy.run_path(str(ROOT/'scripts/test-native-media-cleanup-batch-ui.py'));Pointer,descendants,bounds,fully_visible=(helper[k] for k in ('Pointer','descendants','bounds','fully_visible'))
  pointer=Pointer();errors=[];app.report_callback_exception=lambda *exc:errors.append(str(exc[1]));app.tk.createcommand('bgerror',lambda msg:errors.append(str(msg)))
  report={'theme':args.theme,'tkScale':args.tk_scale,'geometry':args.geometry,'reduceMotion':args.reduce,'checks':{},'errors':errors,'screens':[],'sourceSHA256':hashlib.sha256((ROOT/'local-engine/desktop_native_v17.py').read_bytes()).hexdigest()}
  checks=report['checks'];fixture_url='http://127.0.0.1:12391/owned-preview';bad_url='http://127.0.0.1:12391/owned-unavailable';short_url='http://127.0.0.1:12391/owned-short';extreme_url='http://127.0.0.1:12391/owned-extreme';allowed={fixture_url,bad_url,short_url,extreme_url};parse_calls=[];submission=[];event=threading.Event()
  title='自有本地视觉测试长标题'+' · '.join(['多个语言及尺寸控件全部应完整可见']*12)
  short_title='自有测试短标题';extreme_title='自有超长标题边界'+('自有文字'*600)
  response={'success':True,'data':{'title':title,'platform':'owned-fixture','duration':2,'textContent':'Self-authored QA test caption','formatCatalog':{'videoOptions':[{'id':'video:owned-mux','formatId':'owned-mux','label':'320p · AVC · MP4（内含静音）','streamType':'muxed','height':320,'filesize':2400},{'id':'video:owned-separate','formatId':'owned-separate','label':'720p · AVC · MP4（仅视频）','streamType':'video-only','height':720,'filesize':3500}],'audioOptions':[{'id':'audio:owned-silence','formatId':'owned-silence','label':'M4A · AAC · 静音测试轨道','audioBitrate':96,'filesize':640}],'defaultVideoId':'video:owned-mux','defaultAudioId':'audio:owned-silence'}}}
  def mocked_parse(url,browser,*,cancel_event=None):
   assert url in allowed and browser=='none';parse_calls.append((url,browser))
   if url==bad_url:return {'success':False,'code':'QA_UNAVAILABLE','error':'自有测试：没有可用格式'}
   if url in (short_url,extreme_url):return {'success':True,'data':{**response['data'],'title':short_title if url==short_url else extreme_title}}
   assert event.wait(8);return response
  def mocked_submit(payload):
   assert payload['sourceUrl']==fixture_url;submission.append(dict(payload));return SimpleNamespace(accepted=False,code='QA_STOP',message='自有视觉测试在提交边界停止，无下载')
  def settle(seconds=.08):
   end=time.monotonic()+seconds
   while time.monotonic()<end:app.update();time.sleep(.008)
  def wait(pred,timeout=10):
   end=time.monotonic()+timeout
   while time.monotonic()<end:
    app.update();time.sleep(.02)
    if pred():return
   raise AssertionError(('state timeout',app._quick_state_var.get()))
  def reveal(w):
   ensure_target_view(app,w)
   parent=w.master;canvases=[]
   while parent is not None and parent is not w.winfo_toplevel():
    if isinstance(parent,tk.Canvas):canvases.append(parent)
    parent=parent.master
   for canvas in canvases:
    region=canvas.bbox('all')
    if region and region[3]>region[1]:
     top=canvas.canvasy(w.winfo_rooty()-canvas.winfo_rooty());canvas.yview_moveto((top-region[1]-(canvas.winfo_height()-w.winfo_height())/2)/(region[3]-region[1]));settle(.06)
  def hit(w):reveal(w);settle(.05);return fully_visible(w,w.winfo_toplevel())
  def click(w):assert hit(w),(str(w),bounds(w));w.focus_force();settle(.05);pointer.click(w);settle(.10)
  def shot(name):settle(.06);p=out/(name+'.png');ImageGrab.grab(xdisplay=os.environ['DISPLAY'],bbox=bounds(app)).save(p);report['screens'].append(p.name)
  def label_var(top,var):return next(w for w in descendants(top) if isinstance(w,tk.Label) and str(w.cget('textvariable'))==str(var))
  def text(w):
   if 'textvariable' in w.keys() and w.cget('textvariable'):
    return str(w.getvar(w.cget('textvariable')))
   return str(w.cget('text')) if 'text' in w.keys() else ''
  def size(w):f=tkfont.Font(master=app,font=w.cget('font'));return int(f.actual('size')),int(f.metrics('linespace'))
  def record(w):
   ensure_target_view(app,w)
   mapped=bool(w.winfo_ismapped());visible=hit(w) if mapped else False
   return {'text':text(w),'width':w.winfo_width(),'height':w.winfo_height(),'reqWidth':w.winfo_reqwidth(),'reqHeight':w.winfo_reqheight(),'visible':visible,'mapped':mapped,'rect':bounds(w),'font':size(w) if 'font' in w.keys() else None}
  def ancestors(w):
   while w.master is not None and w is not app:w=w.master;yield w
  def top_of_surface(w):
   ensure_target_view(app,w)
   for p in ancestors(w):
    if isinstance(p,tk.Canvas):p.yview_moveto(0);settle(.06)
  def popup_select(w,index):
   assert hit(w);w.focus_force();settle(.05);x,y,r,b=bounds(w);pointer.xtst.XTestFakeMotionEvent(pointer.d,-1,r-8,(y+b)//2,0);pointer.xtst.XTestFakeButtonEvent(pointer.d,1,1,0);pointer.xtst.XTestFakeButtonEvent(pointer.d,1,0,0);pointer.x11.XSync(pointer.d,0);settle(.09)
   pop=w.tk.call('ttk::combobox::PopdownWindow',str(w));assert int(w.tk.call('winfo','viewable',pop))
   def walk(p):
    for c in w.tk.splitlist(w.tk.call('winfo','children',p)):yield c;yield from walk(c)
   box=next(c for c in walk(pop) if w.tk.call('winfo','class',c)=='Listbox');w.tk.call(box,'see',index);settle(.03);a,b,c,d=map(int,w.tk.splitlist(w.tk.call(box,'bbox',index)));px=int(w.tk.call('winfo','rootx',box))+a+max(2,min(c-1,20));py=int(w.tk.call('winfo','rooty',box))+b+d//2;assert str(w.tk.call('winfo','containing',px,py))==str(box)
   pointer.xtst.XTestFakeMotionEvent(pointer.d,-1,px,py,0);pointer.xtst.XTestFakeButtonEvent(pointer.d,1,1,0);pointer.xtst.XTestFakeButtonEvent(pointer.d,1,0,0);pointer.x11.XSync(pointer.d,0);settle(.10);assert w.current()==index
  def phase_active(phase):
   labels=app._workbench_phase_widgets
   return str(labels[phase-1].cget('bg'))==ui.PANEL_3 and all(str(w.cget('bg'))==ui.PANEL_2 for i,w in enumerate(labels,1) if i!=phase)
  def phase_geometry():return [(w.winfo_x(),w.winfo_y(),w.winfo_width(),w.winfo_height()) for w in app._workbench_phase_widgets]
  def status_wrap(label,panel):
   # The pending-only cancel button reserves its own measured slot; judge
   # the status against the actual allocated label and its full text.
   return int(label.cget('wraplength'))>=label.winfo_width()-4 and label.winfo_width()+8+app._quick_parse_cancel_button.winfo_reqwidth()<=label.master.winfo_width()+2
  def contrast(a,b):
   def lum(c):
    v=[x/65535 for x in app.winfo_rgb(c)];return sum(k*(x/12.92 if x<=.04045 else ((x+.055)/1.055)**2.4) for k,x in zip((.2126,.7152,.0722),v))
   lo,hi=sorted((lum(a),lum(b)));return (hi+.05)/(lo+.05)
  def inspect():
   panel=app._quick_download_panel;entry=app._quick_url_entry;description=next(w for w in descendants(panel) if isinstance(w,tk.Label) and '本机解析真实' in text(w));status=label_var(panel,app._quick_state_var)
   phase=app._workbench_phase_widgets;original_head=next(w for w in descendants(app._original_images_strip) if isinstance(w,tk.Label) and text(w)=='网页原图 / 商品图集')
   original_desc=next(w for w in descendants(app._original_images_strip) if isinstance(w,tk.Label) and 'Home Depot' in text(w))
   clip_hint=label_var(panel,app._clipboard_status_var);advanced_hint=label_var(app,app._advanced_summary_var)
   pause=app._queue_pause_button
   reveal(pause);pause_width,pause_req,pause_parent=pause.winfo_width(),pause.winfo_reqwidth(),pause.master.winfo_width()
   top_of_surface(entry);settle(.10);report['primaryTopOffset']=entry.winfo_rooty()-panel.winfo_rooty();report['primaryTopFromRoot']=entry.winfo_rooty()-app.winfo_rooty();report['panelWidth']=panel.winfo_width();report['firstScreenInputAndParse']=fully_visible(entry,app) and fully_visible(app._quick_parse_button,app);shot('initial-top')
   report['hierarchy']={'inputBeforeDescription':entry.winfo_rooty()<description.winfo_rooty(),'inputBeforePhase':entry.winfo_rooty()<phase[0].winfo_rooty(),'border':str(panel.cget('highlightbackground')),'inputBorder':str(entry.cget('highlightbackground')),'inputFont':size(entry),'bodyFont':size(description),'clipHintFont':size(clip_hint),'clipHintAnchor':str(clip_hint.cget('anchor')),'advancedFont':size(advanced_hint),'pauseWidth':pause_width,'pauseReqWidth':pause_req,'pauseParentWidth':pause_parent,'statusWrap':int(status.cget('wraplength'))}
   metrics={k:record(w) for k,w in {'description':description,'status':status,'originalHeading':original_head,'originalDescription':original_desc,'clipboardHint':clip_hint,'advancedHint':advanced_hint,'entry':entry,'pause':pause,**{f'phase{i}':w for i,w in enumerate(phase,1)}}.items()};report['metrics']=metrics
   checks['primaryInputLeadsGuidance']=report['hierarchy']['inputBeforeDescription'] and report['hierarchy']['inputBeforePhase']
   checks['mainBodyTypography']=size(entry)[0]>=11 and size(description)[0]>=10 and size(clip_hint)[0]>=10 and size(advanced_hint)[0]>=10
   report['contrast']={'inputBoundary':contrast(entry.cget('highlightbackground'),entry.cget('bg')),'inputFocus':contrast(entry.cget('highlightcolor'),entry.cget('bg')),'inputText':contrast(entry.cget('fg'),entry.cget('bg')),'bodyText':contrast(description.cget('fg'),description.cget('bg')),'clipboardText':contrast(clip_hint.cget('fg'),clip_hint.cget('bg')),'statusText':contrast(status.cget('fg'),status.cget('bg'))}
   checks['QuietCardAndInputContrast']=str(panel.cget('highlightbackground'))==ui.BORDER_SOFT and report['contrast']['inputBoundary']>=3 and report['contrast']['inputFocus']>=3 and all(report['contrast'][k]>=4.5 for k in ('inputText','bodyText','clipboardText','statusText'))
   checks['allGuidanceLabelsFullyReadable']=all(m['visible'] and m['width']>=m['reqWidth']-2 and m['height']>=m['reqHeight']-2 for k,m in metrics.items() if k!='entry' and k!='pause')
   checks['firstScreenInputAndParse']=report['firstScreenInputAndParse']
   checks['secondaryPauseNaturalWidth']=metrics['pause']['visible'] and metrics['pause']['width']<=metrics['pause']['reqWidth']+4 and metrics['pause']['height']>=44
   checks['statusUsesMeasuredWidth']=status_wrap(status,panel)
   checks['clipboardStatusLeftAligned']=str(clip_hint.cget('anchor'))=='w'
   reveal(original_head);shot('secondary-original-tools');reveal(pause);shot('queue-rail')
  def run_sequence():
   try:
    settle(.18);inspect()
    if args.baseline:
     report['baselineDefects']=[k for k,v in checks.items() if not v];assert report['baselineDefects'];return
    entry=app._quick_url_entry;parse=app._quick_parse_button
    # The explicit Paste action uses only this self-provided test clipboard.
    app.clipboard_clear();app.clipboard_append(fixture_url);app.update();paste=next(w for w in descendants(app._quick_download_panel) if isinstance(w,tk.Button) and text(w)=='粘贴')
    assert hit(paste);paste.focus_force();settle(.04);pointer.click(paste);app.update()
    # Phase 2 follows the user's explicit link action; no parser call yet.
    timer=getattr(app,'_workbench_phase_timer',None);motion_start=str(app._workbench_phase_widgets[1].cget('bg'))
    settle(.035);motion_mid=str(app._workbench_phase_widgets[1].cget('bg'));settle(.15)
    checks['pasteNoAutomaticNetworkAndPhase2']=app._quick_url_var.get()==fixture_url and not parse_calls and phase_active(2)
    checks['motionHonorsPreference']=((timer is None and motion_start==ui.PANEL_3) if args.reduce else (timer is not None and motion_start!=ui.PANEL_3)) and getattr(app,'_workbench_phase_timer',None) is None
    report['motion']={'afterPasteTimerInitially':timer is not None,'startColor':motion_start,'sampleAt35ms':motion_mid,'finalColor':str(app._workbench_phase_widgets[1].cget('bg'))}
    # Real hover and pressed feedback, no moving targets. Release dispatches
    # the actual async preview command once to the controlled fixture adapter.
    assert hit(parse);parse.focus_force();settle(.05);x,y,r,b=bounds(parse);before=bounds(parse);pointer.xtst.XTestFakeMotionEvent(pointer.d,-1,(x+r)//2,(y+b)//2,0);pointer.x11.XSync(pointer.d,0);settle(.06);hover=str(parse.cget('bg'));pointer.xtst.XTestFakeButtonEvent(pointer.d,1,1,0);pointer.x11.XSync(pointer.d,0);settle(.05);pressed=(str(parse.cget('bg')),str(parse.cget('relief')),bounds(parse));shot('parse-pressed');pointer.xtst.XTestFakeButtonEvent(pointer.d,1,0,0);pointer.x11.XSync(pointer.d,0);wait(lambda:len(parse_calls)==1)
    checks['primaryHoverPressStable']=hover==parse._hover and pressed[0]==parse._hover and pressed[1]=='sunken' and pressed[2]==before
    checks['pendingParseDisabledNoRestart']=str(parse.cget('state'))=='disabled' and getattr(app,'_workbench_phase_timer',None) is None
    # A second real click on the disabled target must not start a second worker.
    assert hit(parse);pointer.click(parse);settle(.08);checks['disabledClickNoDuplicateParse']=len(parse_calls)==1
    shot('parse-pending');before_phase=phase_geometry();event.set();wait(lambda:app._quick_preview is not None and str(parse.cget('state'))!='disabled');settle(.17)
    preview=app._quick_preview_panel;assert preview.winfo_ismapped();title_label=app._quick_title_label;summary=label_var(preview,app._workbench_format_summary_var);audio_hint=label_var(preview,app._workbench_audio_hint_var)
    pv={name:record(w) for name,w in {'title':title_label,'summary':summary,'audioHint':audio_hint,'video':app._quick_video_combo,'audio':app._quick_audio_combo,'download':app._quick_download_button}.items()};report['previewMetrics']=pv
    raw=app._quick_title_var.get();toggle=app._quick_title_toggle
    checks['previewLongTitleAndControlsReadable']=raw==title and len(raw)>140 and app._quick_preview.title==title and all(r['visible'] and r['height']>=r['reqHeight']-2 for r in pv.values()) and all(r['width']>=r['reqWidth']-2 for r in pv.values()) and all(pv[k]['height']>=44 for k in ('video','audio','download'))
    if toggle.winfo_ismapped():
     assert text(title_label).endswith('…') and raw!=text(title_label) and pv['title']['height']<=3*size(title_label)[1]
     reveal(title_label);shot('preview-title-collapsed')
     assert hit(toggle);toggle.focus_force();settle(.08);pointer.key('space');settle(.13)
     expanded_identity=(app._quick_title_var.get()==raw and text(title_label)==raw and str(toggle.cget('text')).startswith('收起') and app.focus_get() is toggle and fully_visible(toggle,app))
     # The expanded label may exceed one viewport on a compact high-DPI
     # screen. Prove both complete edges via the existing single canvas.
     canvas=next(p for p in ancestors(title_label) if isinstance(p,tk.Canvas));region=canvas.bbox('all');absolute_top=canvas.canvasy(title_label.winfo_rooty()-canvas.winfo_rooty());absolute_bottom=absolute_top+title_label.winfo_height()
     canvas.yview_moveto((absolute_top-region[1])/(region[3]-region[1]));settle(.10);top_read=(canvas.winfo_rooty()-3<=title_label.winfo_rooty()<canvas.winfo_rooty()+canvas.winfo_height());shot('preview-title-expanded-start')
     canvas.yview_moveto((absolute_bottom-canvas.winfo_height()-region[1])/(region[3]-region[1]));settle(.10);bottom=title_label.winfo_rooty()+title_label.winfo_height();bottom_read=(canvas.winfo_rooty()<bottom<=canvas.winfo_rooty()+canvas.winfo_height()+3);shot('preview-title-expanded-end')
     expanded_height=title_label.winfo_height();expanded_horizontal=title_label.winfo_width()>=title_label.winfo_reqwidth()-2 and title_label.winfo_height()>=title_label.winfo_reqheight()-2
     assert hit(toggle);toggle.focus_force();settle(.07);pointer.key('space');settle(.13)
     checks['titleDisclosureFullDataAndFocus']=expanded_identity and top_read and bottom_read and expanded_horizontal and app._quick_title_var.get()==raw and text(title_label).endswith('…') and title_label.winfo_height()<expanded_height and app.focus_get() is toggle and fully_visible(toggle,app)
     report['titleDisclosure']={'needed':True,'expandedHeight':expanded_height,'collapsedHeight':title_label.winfo_height(),'allTextExact':expanded_identity,'startReadable':top_read,'endReadable':bottom_read}
     shot('preview-title-recollapsed')
    else:
     checks['titleDisclosureFullDataAndFocus']=text(title_label)==raw and not toggle.winfo_ismapped()
     report['titleDisclosure']={'needed':False,'fullTitleHeight':title_label.winfo_height(),'allTextExact':text(title_label)==raw}
    checks['phase3AndStableFlow']=phase_active(3) and phase_geometry()==before_phase and getattr(app,'_workbench_phase_timer',None) is None
    checks['muxedAudioDisabled']=str(app._quick_audio_combo.cget('state'))=='disabled';reveal(title_label);shot('preview-long-title')
    popup_select(app._quick_video_combo,1);checks['separateAudioEnabled']=str(app._quick_audio_combo.cget('state'))=='readonly';popup_select(app._quick_audio_combo,0);reveal(summary);shot('preview-separate-audio')
    click(app._quick_download_button);wait(lambda:len(submission)==1 and '提交失败' in app._quick_state_var.get());settle(.15)
    p=submission[0];checks['actualSubmitPreservesExactFormatIDs']=p['videoFormatId']=='owned-separate' and p['audioFormatId']=='owned-silence' and p['browser']=='none' and p['sourceUrl']==fixture_url and not p['selectedVideoHasAudio']
    checks['controlledSubmissionFailureNotSuccess']='QA_STOP' in app._quick_state_var.get() and phase_active(4) and not app.running and str(label_var(app._quick_download_panel,app._quick_state_var).cget('fg'))==ui.DANGER;reveal(label_var(app._quick_download_panel,app._quick_state_var));shot('fixture-submit-denied')
    # Actual failed preview: no download button can masquerade as available.
    reveal(entry);entry.focus_force();entry.delete(0,'end');entry.insert(0,bad_url);settle(.07);click(parse);wait(lambda:'QA_UNAVAILABLE' in app._quick_state_var.get());settle(.15)
    checks['failureKeepsNoPreviewOrDownload']=not preview.winfo_ismapped() and str(app._quick_download_button.cget('state'))=='disabled' and len(parse_calls)==2 and str(label_var(app._quick_download_panel,app._quick_state_var).cget('fg'))==ui.DANGER;reveal(label_var(app._quick_download_panel,app._quick_state_var));shot('fixture-parse-failure')
    # Real short and exceptional metadata from the fixture boundary:
    # ordinary titles have no redundant disclosure; extremely long source
    # data stays intact in QuickPreview and the UI announces its safe cap.
    reveal(entry);entry.focus_force();entry.delete(0,'end');entry.insert(0,short_url);settle(.07);click(parse);wait(lambda:app._quick_preview is not None and app._quick_preview.source_url==short_url);settle(.17)
    checks['shortTitleNoRedundantDisclosure']=app._quick_title_var.get()==short_title and text(title_label)==short_title and not toggle.winfo_ismapped();reveal(title_label);shot('preview-short-title')
    reveal(entry);entry.focus_force();entry.delete(0,'end');entry.insert(0,extreme_url);settle(.07);click(parse);wait(lambda:app._quick_preview is not None and app._quick_preview.source_url==extreme_url);settle(.17)
    checks['extremeTitleCapExplicitRawPreserved']=len(extreme_title)>2000 and app._quick_preview.title==extreme_title and app._quick_title_var.get()==extreme_title[:2000] and toggle.winfo_ismapped() and '2000' in text(toggle) and '完整' not in text(toggle) and len(text(title_label))<250 and hit(toggle)
    shot('preview-extreme-cap')
    # Controlled rapid phase state changes exercise cancellation/cleanup;
    # no new backend call. Geometry must remain constant, no hidden timers.
    phase_before=phase_geometry();ids=[]
    for v in ('等待链接','正在后台校验公网链接','解析完成 · 视频 2 个格式','正在提交到本机下载队列','等待链接'):
     app._quick_state_var.set(v);ids.append(getattr(app,'_workbench_phase_timer',None));app.update()
    settle(.18);checks['rapidPhaseChangesStableNoResidualTimer']=phase_active(1) and phase_geometry()==phase_before and getattr(app,'_workbench_phase_timer',None) is None and len(parse_calls)==4
    report['rapidMotionTimers']=[bool(i) for i in ids]
    app._quick_state_var.set('正在后台校验公网链接');app.update();pending=getattr(app,'_workbench_phase_timer',None);flow=app._workbench_phase_widgets[0].master;flow.destroy();settle(.18)
    checks['destroyedFlowCancelsTimerAndNoTkErrors']=getattr(app,'_workbench_phase_timer',None) is None and (pending is None if args.reduce else pending is not None) and not errors
    report['parseCalls']=[{'ownedFixture':url in allowed,'browser':browser} for url,browser in parse_calls];report['submitReceipt']={k:v for k,v in p.items() if k!='sourceUrl'};checks['noUnownedRequests']=len(parse_calls)==4 and all(url in allowed and browser=='none' for url,browser in parse_calls) and len(submission)==1 and not app.running
   except BaseException as exc:
    report['failure']=repr(exc);print('HARNESS',repr(exc),flush=True)
    try:shot('failure')
    except Exception:pass
   finally:
    event.set();report['result']='PASS' if all(v is True for v in checks.values()) and not errors and not report.get('failure') else 'FAIL';(out/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf8');app.after(20,app.quit)
  real_validate=engine._validated_source_url
  try:
   with patch.object(engine,'_validated_source_url',side_effect=lambda url:url if url in allowed else real_validate(url)),patch.object(bridge,'parse_with_bundled_ytdlp',side_effect=mocked_parse),patch.object(app,'submit_bridge_job',side_effect=mocked_submit):
    app.after(150,run_sequence);app.mainloop()
  finally:
   pointer.close();app.destroy()
  print('CHECKS',json.dumps(checks,ensure_ascii=False),flush=True)
  assert report['result']=='PASS',(checks,report.get('failure'),errors)
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('--screens',type=Path,required=True);p.add_argument('--tk-scale',type=float,required=True);p.add_argument('--geometry',required=True);p.add_argument('--theme',choices=('light','dark'),required=True);p.add_argument('--reduce',action='store_true');p.add_argument('--baseline',action='store_true');run(p.parse_args())
