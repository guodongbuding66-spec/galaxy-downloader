"""Actual Reader context isolation and format entry; all content self-authored.
No production changes; native file chooser is the only adapted UI control.
"""
from __future__ import annotations
import argparse, hashlib, io, json, os, runpy, sys, tempfile, time, tkinter as tk, zipfile
from pathlib import Path
from tkinter import ttk
from tkinter.scrolledtext import ScrolledText
from PIL import Image, ImageGrab
from native_test_runtime import isolated_runtime
ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT/'local-engine'),str(ROOT/'scripts')]

def run(args):
 out=args.screens.resolve();out.mkdir(parents=True,exist_ok=False)
 with tempfile.TemporaryDirectory(prefix='owned-reader-cross-',dir=out.parent) as temp:
  home=Path(temp);os.environ.update(isolated_runtime(home/'runtime'))
  from desktop_appearance import save_mode
  save_mode(args.appearance)
  original=tk.Tk.__init__
  def scaled(w,*a,**kw):original(w,*a,**kw);w.tk.call('tk','scaling',args.tk_scale)
  tk.Tk.__init__=scaled
  import entrypoint, desktop_reader as reader
  from reader_workspace import list_books, list_annotations, book_file_path
  engine=entrypoint.engine
  a=home/'owned-alpha.txt';b=home/'owned-beta.txt';a.write_text('Own alpha study note, not a common title.\n'*10);b.write_text('Own beta study note, different author.\n'*10)
  pdf=home/'owned-pdf.pdf';epub=home/'owned-epub.epub';cbz=home/'owned-cbz.cbz'
  runpy.run_path(str(ROOT/'scripts/test-local-desktop-pdf-reader.py'))['_write_pdf'](pdf)
  runpy.run_path(str(ROOT/'scripts/test-local-desktop-epub-reader.py'))['_write_epub'](epub)
  with zipfile.ZipFile(cbz,'w',compression=zipfile.ZIP_DEFLATED) as z:
   for i,color in enumerate(('#4488cc','#cc8844'),1):
    im=Image.new('RGB',(80,110),color);buf=io.BytesIO();im.save(buf,'PNG');z.writestr(f'{i:03}.png',buf.getvalue())
  chooser=[];chosen=[None];reader.filedialog.askopenfilename=lambda **kw:chooser.append(chosen[0].name) or str(chosen[0])
  app=engine.EngineWindow(None);app.geometry(('1366x900' if args.tk_scale<2 else '1020x720')+'+10+10')
  helper=runpy.run_path(str(ROOT/'scripts/test-native-media-cleanup-batch-ui.py'));P=helper['Pointer'];pointer=P();errors=[]
  app.report_callback_exception=lambda *exc:errors.append(str(exc[1]));app.tk.createcommand('bgerror',lambda msg:errors.append(str(msg)))
  report={'geometry':args.geometry,'tkScale':args.tk_scale,'appearance':args.appearance,'productSHA256':hashlib.sha256((ROOT/'local-engine/desktop_reader.py').read_bytes()).hexdigest(),'checks':{},'defects':{},'screens':[],'errors':errors,'formats':[],'chooser':chooser,'importReceipts':[]}
  checks=report['checks'];defects=report['defects']
  def settle(seconds=.10):
   end=time.monotonic()+seconds
   while time.monotonic()<end:app.update();time.sleep(.009)
  def wait(pred,timeout=12):
   end=time.monotonic()+timeout
   while time.monotonic()<end:
    settle(.06)
    if pred():return True
   return False
  def descend(w):
   for child in w.winfo_children():
    if isinstance(child,tk.Toplevel):continue
    yield child;yield from descend(child)
  def bounds(w):return w.winfo_rootx(),w.winfo_rooty(),w.winfo_rootx()+w.winfo_width(),w.winfo_rooty()+w.winfo_height()
  def reveal(w):
   parent=w.master;canvases=[]
   while parent is not None and parent is not w.winfo_toplevel():
    if isinstance(parent,tk.Canvas):canvases.append(parent)
    parent=parent.master
   for canvas in canvases:
    region=canvas.bbox('all')
    if region and region[3]>region[1]:
     top=canvas.canvasy(w.winfo_rooty()-canvas.winfo_rooty());canvas.yview_moveto((top-region[1]-(canvas.winfo_height()-w.winfo_height())/2)/(region[3]-region[1]));settle(.09)
  def click(w):
   reveal(w);w.focus_force();settle(.07);x,y,r,bot=bounds(w);assert w.winfo_containing((x+r)//2,(y+bot)//2) is w,('hit',str(w),bounds(w))
   pointer.click(w);settle(.16)
  def coord_click(w,x,y):
   assert pointer.xtst.XTestFakeMotionEvent(pointer.d,-1,w.winfo_rootx()+x,w.winfo_rooty()+y,0)
   pointer.x11.XSync(pointer.d,0);settle(.04)
   assert pointer.xtst.XTestFakeButtonEvent(pointer.d,1,1,0);assert pointer.xtst.XTestFakeButtonEvent(pointer.d,1,0,0);pointer.x11.XSync(pointer.d,0);settle(.16)
  def shot(name,w=None):
   settle(.1);p=out/(name+'.png');ImageGrab.grab(xdisplay=os.environ['DISPLAY'],bbox=bounds(w or dialog)).save(p);report['screens'].append(p.name)
  def actual_book(title):return next(x for x in list_books(engine) if x['title']==title)
  def selected_name():
   s=books.curselection();return books.get(s[0]).split(' · ')[0] if s else None
  def select(title):
   i=next(i for i,row in enumerate(books.get(0,'end')) if row.split(' · ')[0]==title)
   books.see(i);settle(.06);x,y,w,h=books.bbox(i);coord_click(books,max(2,min(w-1,20)),y+h//2);assert selected_name()==title,(selected_name(),title)
  def active(w):
   p=w
   while p.master is not None and p is not dialog:
    if p.master is notebook and str(p)!=str(notebook.select()):return False
    p=p.master
   return True
  def button(label,top=None):
   top=top or dialog
   return next(w for w in descend(top) if isinstance(w,(tk.Button,ttk.Button)) and str(w.cget('text'))==label and (top is not dialog or active(w)))
  def tab(i):
   notebook.focus_force();settle(.04)
   if notebook.index(notebook.select())!=i:
    direction='Right' if notebook.index(notebook.select())<i else 'Left'
    while notebook.index(notebook.select())!=i:
     old=notebook.index(notebook.select());pointer.key(direction);settle(.09);assert old!=notebook.index(notebook.select())
  def set_entry(w,v):reveal(w);w.focus_force();settle(.06);w.delete(0,'end');w.insert(0,v);settle(.08)
  def text_editors():return [w for w in descend(dialog) if isinstance(w,ScrolledText) and active(w)]
  dialog=notebook=books=query=None
  def sequence():
   nonlocal dialog,notebook,books,query
   try:
    settle(.15)
    toggle=next(w for w in descend(app) if isinstance(w,tk.Button) and str(w.cget('textvariable'))==str(app._advanced_toggle_var))
    if not app._advanced_open:click(toggle)
    click(next(w for w in descend(app) if isinstance(w,tk.Button) and w.cget('text')=='打开 Reader'))
    dialog=app._reader_workspace_window;dialog.geometry(args.geometry+'+10+10');settle(.25)
    notebook=next(w for w in descend(dialog) if isinstance(w,ttk.Notebook))
    books=next(w for w in descend(dialog) if isinstance(w,tk.Listbox) and active(w))
    query=next(w for w in descend(dialog) if isinstance(w,tk.Entry) and w.master==button('导入').master)
    # Five actual UI imports with original file content checked.
    for fixture in (a,b,pdf,epub,cbz):
     if fixture is cbz:
      # Real import from an empty filtered shelf still opens its explicit new ID.
      set_entry(query,'absentimport');click(button('搜索/刷新'));assert books.size()==0
     chosen[0]=fixture;click(button('导入'));row=actual_book(fixture.stem)
     managed=book_file_path(engine,row['id']);source_hash=hashlib.sha256(fixture.read_bytes()).hexdigest();managed_hash=hashlib.sha256(managed.read_bytes()).hexdigest()
     assert source_hash==managed_hash and managed.is_relative_to(home)
     report['importReceipts'].append({'name':fixture.name,'bytes':fixture.stat().st_size,'sourceSHA256':source_hash,'managedSHA256':managed_hash})
    checks['fiveActualImports']=len(list_books(engine))==5 and chooser==[f.name for f in (a,b,pdf,epub,cbz)]
    checks['importFromFilterSelectsExplicitBook']=selected_name()==cbz.stem and query.get()=='' and books.size()==5
    # Matching viewer controls and actual Toplevel entry. Prove PDF page
    # navigation writes real DB but also compare pre/post listbox presentation.
    tab(0)
    visual_buttons={label:label.upper() for label in ('pdf','epub','cbz')}
    for fmt,path in [('pdf',pdf),('epub',epub),('cbz',cbz)]:
     select(path.stem)
     labels={kind:button('打开 '+caps+' 阅读器') for kind,caps in visual_buttons.items()}
     states={kind:str(w.cget('state')) for kind,w in labels.items()};assert all((state!='disabled')==(kind==fmt) for kind,state in states.items()),states
     before={str(w) for w in dialog.winfo_children() if isinstance(w,tk.Toplevel)}
     click(labels[fmt]);assert wait(lambda:any(isinstance(w,tk.Toplevel) and str(w) not in before and w.winfo_ismapped() for w in dialog.winfo_children()))
     viewer=next(w for w in dialog.winfo_children() if isinstance(w,tk.Toplevel) and str(w) not in before and w.winfo_ismapped());shot(fmt+'-actual-viewer',viewer)
     result={'format':fmt,'states':states,'title':viewer.title(),'actualViewer':True}
     if fmt=='pdf':
      assert wait(lambda:float(actual_book(path.stem)['progressPercent'])>0),actual_book(path.stem)
      # Navigate the PDF while a different book remains selected in the
      # nonmodal workspace with an unsaved position. The callback may update
      # only the PDF row, not alpha's draft or selected identity.
      dialog.lift();settle(.12);select(a.stem)
      other_fields=[w for w in descend(dialog) if isinstance(w,tk.Entry) and w is not query and active(w) and not isinstance(w,ttk.Combobox)]
      assert len(other_fields)==2
      set_entry(other_fields[0],'19.5');set_entry(other_fields[1],'owned-alpha-unsaved-position')
      viewer.lift();settle(.12);click(button('下一页',viewer));assert wait(lambda:actual_book(path.stem)['locator']=='pdf-page:2'),actual_book(path.stem)
      dialog.lift();settle(.12)
      checks['foreignViewerKeepsSelectionAndDraft']=(selected_name()==a.stem and [w.get() for w in other_fields]==['19.5','owned-alpha-unsaved-position'])
      result['otherSelectedAfterPageTurn']=selected_name();result['otherDraftAfterPageTurn']=[w.get() for w in other_fields];shot('pdf-turn-other-draft')
      result['actualDBProgress']=actual_book(path.stem)['progressPercent'];result['actualDBLocator']=actual_book(path.stem)['locator']
     viewer.tk.call(viewer.protocol('WM_DELETE_WINDOW'));settle(.19);assert not viewer.winfo_exists()
     if fmt=='pdf':
      dialog.lift();settle(.08)
      row=next(x for x in books.get(0,'end') if x.split(' · ')[0]==path.stem)
      result['workspaceListRowAfterClose']=row
      defects['pdfListStaleAfterActualNavigation']=not row.endswith(f"{result['actualDBProgress']:.1f}%")
      shot('pdf-closed-workspace')
     report['formats'].append(result)
    checks['threeFormatSpecificActualViewers']=len(report['formats'])==3 and all(x['actualViewer'] for x in report['formats'])
    # Manual refresh of same unfiltered list must preserve a user's chosen
    # book. Existing refresh unconditionally selects first.
    candidate=books.get(1).split(' · ')[0];select(candidate);shot('refresh-selected-before');click(button('搜索/刷新'))
    report['refreshSelection']={'before':candidate,'after':selected_name()};defects['refreshUnrelatedBookSelected']=selected_name()!=candidate;shot('refresh-selected-after')
    # Two real TXT books, old inspected annotation appears in new book form;
    # clicking visible add writes it to beta's DB without any new text entry.
    select(a.stem);tab(2)
    editors=text_editors();assert len(editors)==2
    for w,value in zip(editors,['Owned alpha selected text','Owned alpha only note']):reveal(w);w.delete('1.0','end');w.insert('1.0',value)
    click(button('添加标注'));alpha=actual_book(a.stem);beta=actual_book(b.stem)
    assert len(list_annotations(engine,alpha['id']))==1 and not list_annotations(engine,beta['id'])
    ann=next(w for w in descend(dialog) if isinstance(w,tk.Listbox) and w is not books and active(w));reveal(ann);ann.see(0);settle(.07);x,y,w,h=ann.bbox(0);coord_click(ann,max(2,min(w-1,20)),y+h//2)
    observed_a=[w.get('1.0','end-1c') for w in editors];assert observed_a==['Owned alpha selected text','Owned alpha only note'],observed_a
    shot('alpha-inspected-annotation')
    select(b.stem);observed_b=[w.get('1.0','end-1c') for w in editors]
    assert not list_annotations(engine,beta['id']);defects['foreignAnnotationTextStillInBeta']=observed_b==observed_a
    report['annotationTextBeforeAfterSelection']={'alpha':observed_a,'beta':observed_b};shot('beta-stale-annotation-form')
    if observed_b:
     click(button('添加标注'));rows=list_annotations(engine,beta['id']);defects['crossBookAnnotationWrite']=any(x['selectedText']=='Owned alpha selected text' and x['note']=='Owned alpha only note' for x in rows);report['betaRowsAfterNoNewInput']=rows;shot('beta-actual-cross-write')
    else:defects['crossBookAnnotationWrite']=False
    # Controlled notification-delay boundary: programmatic Tk list selection
    # changes the visible selected ID without a virtual selection event, then
    # the user actually presses the still-visible command with XTest. This
    # is not a claim of naturally observed timing; it tests admission itself.
    def stale_selection_to_beta():
     select(a.stem)
     ann.see(0);reveal(ann);settle(.08);x,y,w,h=ann.bbox(0);coord_click(ann,max(2,min(w-1,20)),y+h//2)
     assert [w.get('1.0','end-1c') for w in editors]==observed_a
     i=next(i for i,row in enumerate(books.get(0,'end')) if row.split(' · ')[0]==b.stem)
     books.selection_clear(0,'end');books.selection_set(i);books.activate(i)
     assert selected_name()==b.stem and [w.get('1.0','end-1c') for w in editors]==observed_a
    prior_beta=list_annotations(engine,beta['id']);prior_alpha=list_annotations(engine,alpha['id'])
    stale_selection_to_beta();click(button('添加标注'))
    checks['delayedSelectionAddGuard']=list_annotations(engine,beta['id'])==prior_beta and list_annotations(engine,alpha['id'])==prior_alpha and any(w.get('1.0','end-1c')=='书籍已切换，请确认当前内容后再保存' for w in descend(dialog) if isinstance(w,tk.Text) and str(w.cget('state'))=='disabled');shot('guard-delayed-selection-add')
    prior_beta=list_annotations(engine,beta['id']);prior_alpha=list_annotations(engine,alpha['id'])
    stale_selection_to_beta();click(button('删除所选'))
    checks['delayedSelectionDeleteGuard']=list_annotations(engine,beta['id'])==prior_beta and list_annotations(engine,alpha['id'])==prior_alpha and any(w.get('1.0','end-1c')=='书籍已切换，请确认当前内容后再保存' for w in descend(dialog) if isinstance(w,tk.Text) and str(w.cget('state'))=='disabled');shot('guard-delayed-selection-delete')
    # Ensure a real selected beta context before entering its new draft.
    select(a.stem);select(b.stem)
    # A new unsaved draft is scoped to beta, can be revisited there, and
    # must not be saved to either database simply by switching/refreshing.
    beta_before=list_annotations(engine,beta['id'])
    draft=['Owned beta unsaved text','Owned beta private draft']
    for w,value in zip(editors,draft):reveal(w);w.delete('1.0','end');w.insert('1.0',value)
    select(a.stem)
    checks['betaDraftNeverAppearsInAlpha']=all(w.get('1.0','end-1c')!=value for w,value in zip(editors,draft));shot('alpha-after-beta-draft')
    select(b.stem)
    checks['betaOwnDraftRestored']=[w.get('1.0','end-1c') for w in editors]==draft;shot('beta-own-draft-restored')
    click(button('搜索/刷新'))
    checks['sameBookRefreshKeepsDraft']=selected_name()==b.stem and [w.get('1.0','end-1c') for w in editors]==draft
    checks['draftSwitchNoDatabaseWrite']=list_annotations(engine,beta['id'])==beta_before and len(list_annotations(engine,alpha['id']))==1
    # Empty search has no book; controls should not look enabled with stale
    # book values. Record UI/guard without categorizing data loss.
    tab(0)
    target=next(row.split(' · ')[0] for row in books.get(1,'end') if row.split(' · ')[0] in (a.stem,b.stem))
    select(target);fields=[w for w in descend(dialog) if isinstance(w,tk.Entry) and w is not query and active(w) and not isinstance(w,ttk.Combobox)];assert len(fields)==2
    set_entry(fields[0],'27');set_entry(fields[1],'owned-selected-locator');click(button('保存进度'));assert actual_book(target)['progressPercent']==27
    checks['saveNonFirstKeepsBook']=selected_name()==target
    select(target);set_entry(query,'absentxyz');click(button('搜索/刷新'));assert books.size()==0
    report['emptyProgressFields']=[w.get() for w in fields];report['emptySaveState']=str(button('保存进度').cget('state'));defects['emptyShelfStaleProgress']=report['emptyProgressFields']==['27.0','owned-selected-locator'];shot('empty-search-stale-progress')
    state={}
    for label in ('保存进度','添加书签','打开 PDF 阅读器','打开 EPUB 阅读器','打开 CBZ 阅读器'):
     state[label]=str(button(label).cget('state'))
    state['progressFields']=[str(w.cget('state')) for w in fields]
    # Actual disabled click (old baseline may only guard it in the command).
    before_progress=actual_book(target)['progressPercent'];w=button('保存进度');reveal(w);pointer.click(w);settle(.13)
    checks['emptyClickNeverWrites']=actual_book(target)['progressPercent']==before_progress
    tab(1);state['保存阅读设置']=str(button('保存阅读设置').cget('state'));shot('empty-settings-disabled')
    tab(2)
    for label in ('添加标注','删除所选'):state[label]=str(button(label).cget('state'))
    state['annotationEditors']=[str(w.cget('state')) for w in editors]
    state['annotationFormText']=[w.get('1.0','end-1c') for w in editors];shot('empty-annotation-disabled')
    report['emptyStates']=state
    checks['emptyShelfAllContextActionsDisabled']=(report['emptyProgressFields']==['0','start'] and all(state[label]=='disabled' for label in ('保存进度','添加书签','打开 PDF 阅读器','打开 EPUB 阅读器','打开 CBZ 阅读器','保存阅读设置','添加标注','删除所选')) and state['progressFields']==['disabled','disabled'] and state['annotationEditors']==['disabled','disabled'] and state['annotationFormText']==['',''])
    checks['emptyShelfImportSearchStillAvailable']=all(str(button(label).cget('state'))!='disabled' for label in ('导入','搜索/刷新'))
    # Clearing a filter restores its prior book by ID. Reopen verifies only
    # explicitly saved alpha annotation and persisted selected position.
    set_entry(query,'');click(button('搜索/刷新'));checks['clearFilterRestoresBook']=selected_name()==target
    dialog.tk.call(dialog.protocol('WM_DELETE_WINDOW'));settle(.15);assert not dialog.winfo_exists()
    click(next(w for w in descend(app) if isinstance(w,tk.Button) and w.cget('text')=='打开 Reader'))
    dialog=app._reader_workspace_window;dialog.geometry(args.geometry+'+10+10');settle(.18)
    notebook=next(w for w in descend(dialog) if isinstance(w,ttk.Notebook));books=next(w for w in descend(dialog) if isinstance(w,tk.Listbox) and active(w));query=next(w for w in descend(dialog) if isinstance(w,tk.Entry) and w.master==button('导入').master)
    checks['reopenFiveFilesAndLegitimateData']=(len(list_books(engine))==5 and actual_book(target)['progressPercent']==27 and actual_book(pdf.stem)['locator']=='pdf-page:2' and len(list_annotations(engine,alpha['id']))==1 and not list_annotations(engine,beta['id']))
    select(b.stem);tab(2);checks['unsavedDraftNotPersistedOnReopen']=all(not w.get('1.0','end-1c') for w in text_editors());shot('beta-reopened-no-unsaved-data')
    checks['reopenAllManagedBytesMatch']=all(hashlib.sha256(book_file_path(engine,actual_book(f.stem)['id']).read_bytes()).hexdigest()==hashlib.sha256(f.read_bytes()).hexdigest() for f in (a,b,pdf,epub,cbz));checks['noCallbackErrors']=not errors
   except BaseException as exc:
    report['harnessException']=repr(exc);print('HARNESS',repr(exc),flush=True)
    try:shot('failure')
    except Exception:pass
   finally:
    (out/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf8');app.after(20,app.quit)
  try:
   app.after(200,sequence);app.mainloop()
  finally:
   pointer.close();app.destroy()
  assert 'harnessException' not in report,report
  print('CHECKS',json.dumps(checks,ensure_ascii=False),'DEFECTS',json.dumps(defects,ensure_ascii=False),flush=True)
  assert not errors
  assert all(v is True for v in checks.values()) and not any(defects.values()),(checks,defects)
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('--screens',type=Path,required=True);p.add_argument('--tk-scale',type=float,default=1.333);p.add_argument('--geometry',default='1120x760');p.add_argument('--appearance',choices=('light','dark'),default='light');run(p.parse_args())
