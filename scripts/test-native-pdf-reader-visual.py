"""Physical-screen PDF reader visual audit using a self-made two-page PDF."""
from pathlib import Path
import json, os, sys, tempfile, time, tkinter as tk, runpy, traceback
from tkinter import ttk
from PIL import ImageGrab
import argparse
SOURCE=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(SOURCE/'scripts'),str(SOURCE/'local-engine')]
parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument("--screens",type=Path,required=True)
parser.add_argument("--appearance",choices=("light","dark"),required=True)
parser.add_argument("--tk-scale",type=float,required=True)
args=parser.parse_args()
theme,scale=args.appearance,args.tk_scale
tag=f"{theme}-{scale}"
out=args.screens.resolve();out.mkdir(exist_ok=True,parents=True)
src=SOURCE
from native_test_runtime import isolated_runtime
tmp=tempfile.TemporaryDirectory(prefix='galaxy-pdf-visual-')
workspace=Path(tmp.name);os.environ.update(isolated_runtime(workspace/'runtime'))
from desktop_appearance import save_mode
save_mode(theme)
old_init=tk.Tk.__init__
def scaled(w,*a,**kw):old_init(w,*a,**kw);w.tk.call("tk","scaling",scale)
tk.Tk.__init__=scaled
import entrypoint
from desktop_pdf_reader import show_pdf_reader
from reader_workspace import import_book
def make_pdf(path):
 # Self-authored two pages, with readable pagination and basic color shapes.
 def page(num,color):
  return (f"q {color} rg 52 650 508 88 re f Q\n"
          f"BT /F1 25 Tf 76 696 Td 1 1 1 rg (Synthetic PDF - Page {num}) Tj ET\n"
          f"BT /F1 15 Tf 76 606 Td 0.13 0.19 0.28 rg (Self-made two-page visual fixture) Tj ET\n"
          f"0.65 0.7 0.77 RG 76 560 m 535 560 l S 76 530 m 535 530 l S\n"
          f"BT /F1 13 Tf 76 485 Td 0.13 0.19 0.28 rg (Used only for native paging and zoom.) Tj ET").encode('ascii')
 def stream(data):return f"<< /Length {len(data)} >>\nstream\n".encode()+data+b"\nendstream"
 objs={1:b"<< /Type /Catalog /Pages 2 0 R >>",2:b"<< /Type /Pages /Kids [3 0 R 5 0 R] /Count 2 >>",
       3:b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 7 0 R >> >> /Contents 4 0 R >>",
       4:stream(page(1,"0.16 0.35 0.73")),5:b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 7 0 R >> >> /Contents 6 0 R >>",
       6:stream(page(2,"0.16 0.48 0.32")),7:b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"}
 raw=bytearray(b"%PDF-1.4\n");offsets=[0]
 for i in range(1,8):
  offsets.append(len(raw));raw.extend(f"{i} 0 obj\n".encode());raw.extend(objs[i]);raw.extend(b"\nendobj\n")
 xref=len(raw);raw.extend(b"xref\n0 8\n0000000000 65535 f \n")
 for off in offsets[1:]:raw.extend(f"{off:010d} 00000 n \n".encode())
 raw.extend(f"trailer\n<< /Size 8 /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode());path.write_bytes(raw)
pdf=workspace/'synthetic-two-pages.pdf';make_pdf(pdf)
app=entrypoint.engine.EngineWindow(None)
screen=(app.winfo_screenwidth(),app.winfo_screenheight());app.geometry(f"{min(screen[0],1366)}x{min(screen[1],900)}+0+0")
app.update()
pointer=runpy.run_path(str(src/'scripts/test-native-media-cleanup-batch-ui.py'))['Pointer']()
book=import_book(entrypoint.engine,pdf,title="Synthetic PDF / Two pages")
errors=[];app.report_callback_exception=lambda *exc:errors.append("".join(traceback.format_exception(*exc)))
r={'tag':tag,'theme':theme,'scale':scale,'actualScreen':list(screen),'errors':errors,'checks':{}}
window=None
def settle(seconds=.08):
 end=time.monotonic()+seconds
 while time.monotonic()<end:app.update();time.sleep(.008)
def wait_for(predicate,description):
 end=time.monotonic()+12
 while time.monotonic()<end:
  settle(.035)
  if predicate():return
 raise AssertionError(description)
def descendants(w):
 for c in w.winfo_children():yield c;yield from descendants(c)
def box(w):
 x,y=w.winfo_rootx(),w.winfo_rooty();return [x,y,x+w.winfo_width(),y+w.winfo_height()]
def clip_rect(*rects):
 l,t=max(x[0] for x in rects),max(x[1] for x in rects)
 rr,b=min(x[2] for x in rects),min(x[3] for x in rects)
 return [l,t,max(l,rr),max(t,b)]
def size(rect):return [max(0,rect[2]-rect[0]),max(0,rect[3]-rect[1])]
physical=[0,0,*screen]
def txt(w):
 try:
  val=str(w.cget("text"))
  if "textvariable" in w.keys() and w.cget("textvariable"):val=str(w.getvar(w.cget("textvariable")))
  return val
 except tk.TclError:return ""
def hit(w):
 b=box(w);v=clip_rect(b,physical,box(window));cx,cy=(b[0]+b[2])//2,(b[1]+b[3])//2
 return bool(w.winfo_ismapped()) and size(v)==size(b) and app.winfo_containing(cx,cy) is w
def metric(w):
 b=box(w);visible=clip_rect(b,physical,box(window));sz=size(b);vis=size(visible)
 return {'path':str(w),'text':txt(w),'class':w.winfo_class(),'bounds':b,'size':sz,'visiblePhysical':vis if w.winfo_ismapped() else [0,0],
         'request':[w.winfo_reqwidth(),w.winfo_reqheight()],'mapped':bool(w.winfo_ismapped()),'physicallyHit':hit(w) if min(sz)>0 else False}
def shot(name):
 settle();bbox=clip_rect(box(window),physical)
 if min(size(bbox))>0:ImageGrab.grab(xdisplay=os.environ['DISPLAY'],bbox=tuple(bbox)).save(out/(name+'.png'))
def sequence():
 global window
 try:
  window=show_pdf_reader(entrypoint.engine,book,parent=app)
  window.update_idletasks();r['initialGeometry']=window.geometry();r['hardMinSize']=list(window.minsize())
  requested=f"{min(1280,screen[0]-20)}x{min(840,screen[1]-20)}"
  window.geometry(requested+"+0+0");window.lift();window.focus_force();settle(.2)
  r['requestedWithinScreen']=requested;r['actualGeometryAfterRequest']=window.geometry()
  widgets=list(descendants(window))
  canvas=next(w for w in widgets if isinstance(w,tk.Canvas))
  notebook=next(w for w in widgets if isinstance(w,ttk.Notebook))
  def btn(text):return next(w for w in widgets if isinstance(w,ttk.Button) and txt(w)==text)
  previous,next_page,plus,minus,fit=(btn(x) for x in ("上一页","下一页","+","−","适合页面"))
  header=previous.master;sidebar=notebook.master
  focus=next(w for w in widgets if isinstance(w,ttk.Checkbutton) and txt(w)=="Focus")
  # Status and zoom are identified through their ordinary UI variables.
  status=next(w for w in widgets if isinstance(w,ttk.Label) and (txt(w).startswith("正在") or txt(w).startswith("第 ")))
  page_entry=next(w for w in header.winfo_children() if isinstance(w,ttk.Entry))
  zoom=next(w for w in header.winfo_children() if isinstance(w,ttk.Label) and '%' in txt(w))
  def image_present():
   return any(canvas.type(i)=="image" for i in canvas.find_all())
  wait_for(lambda:image_present() and txt(status).startswith("第 1 / 2 页"),"real synthetic PDF page did not render")
  def layout():
   return {'window':metric(window),'header':metric(header),'sidebar':metric(sidebar),'canvas':metric(canvas),
    'controls':[metric(w) for w in header.winfo_children() if isinstance(w,(ttk.Button,ttk.Entry,ttk.Checkbutton,ttk.Label))],
    'pageImageBounds':[list(canvas.bbox(i)) for i in canvas.find_all() if canvas.type(i)=="image"],
    'status':txt(status),'page':page_entry.get(),'zoom':txt(zoom)}
  r['initial']=layout();shot("01-default")
  before_resize_page, before_resize_zoom = page_entry.get(), txt(zoom)
  wanted_width,wanted_height=map(int,requested.split('x'))
  window.geometry(f"{screen[0]+200}x{screen[1]+100}+0+0");settle(.18)
  r['maxGeometryProbe']=window.geometry();r['checks']['maximumWithinScreen']=window.winfo_width()<=screen[0] and window.winfo_height()<=screen[1]
  window.geometry(requested+"+0+0");settle(.18)
  r['checks']['pageZoomSurviveResize']=(page_entry.get(),txt(zoom))==(before_resize_page,before_resize_zoom)
  def act(control,key):
   if hit(control):
    x,y,right,b=box(control);pointer.xtst.XTestFakeMotionEvent(pointer.d,-1,(x+right)//2,(y+b)//2,0)
    pointer.xtst.XTestFakeButtonEvent(pointer.d,1,1,0);pointer.xtst.XTestFakeButtonEvent(pointer.d,1,0,0);pointer.x11.XSync(pointer.d,0)
    method="actual mouse"
   else:
    canvas.focus_force();settle();pointer.key(key);method="keyboard fallback"
   settle();return method
  # Only ordinary visual paging and zoom, not search/annotations/import policy.
  r['paginationMethod']=act(next_page,"Right")
  wait_for(lambda:page_entry.get()=="2" and txt(status).startswith("第 2 / 2 页"),"second page not displayed")
  r['checks']['page2Rendered']=image_present();shot("02-page2")
  canvas.focus_force();settle();pointer.key("Left")
  wait_for(lambda:page_entry.get()=="1" and txt(status).startswith("第 1 / 2 页"),"keyboard page navigation failed")
  canvas.focus_force();settle();pointer.key("Right")
  wait_for(lambda:page_entry.get()=="2" and txt(status).startswith("第 2 / 2 页"),"keyboard page forward failed")
  r['checks']['pageKeyboardBothDirections']=True
  before_zoom=txt(zoom);r['zoomMethod']=act(plus,"equal")
  wait_for(lambda:txt(zoom)!=before_zoom and txt(status).startswith("第 2 / 2 页"),"zoom did not update")
  r['checks']['zoomChanged']=txt(zoom)!=before_zoom;r['zoomAfter']=txt(zoom);shot("03-zoom")
  r['zoomOutMethod']=act(minus,"minus")
  wait_for(lambda:txt(zoom)==before_zoom and txt(status).startswith("第 2 / 2 页"),"zoom out did not restore value")
  r['checks']['actualZoomOut']=r['zoomOutMethod']=="actual mouse"
  def shortcut(key, modifier=None):
   if modifier:
    code=pointer.x11.XKeysymToKeycode(pointer.d,pointer.x11.XStringToKeysym(modifier.encode("ascii")))
    pointer.xtst.XTestFakeKeyEvent(pointer.d,code,1,0)
   pointer.key(key)
   if modifier:
    pointer.xtst.XTestFakeKeyEvent(pointer.d,code,0,0);pointer.x11.XSync(pointer.d,0)
   settle()
  canvas.focus_force();settle();shortcut("equal")
  wait_for(lambda:txt(zoom)==r['zoomAfter'] and txt(status).startswith("第 2 / 2 页"),"keyboard zoom failed")
  shortcut("minus")
  wait_for(lambda:txt(zoom)==before_zoom and txt(status).startswith("第 2 / 2 页"),"literal minus did not restore zoom")
  shortcut("equal", "Shift_L")
  wait_for(lambda:txt(zoom)==r['zoomAfter'] and txt(status).startswith("第 2 / 2 页"),"physical plus failed")
  shortcut("0","Control_L")
  wait_for(lambda:txt(zoom)=="100%" and txt(status).startswith("第 2 / 2 页"),"Ctrl+0 did not reset zoom")
  shortcut("equal")
  wait_for(lambda:txt(zoom)==r['zoomAfter'] and txt(status).startswith("第 2 / 2 页"),"zoom restore failed")
  r['checks']['keyboardZoom']=True
  r['backMethod']=act(previous,"Left")
  wait_for(lambda:page_entry.get()=="1" and txt(status).startswith("第 1 / 2 页"),"return to page1 failed")
  r['checks']['page1Rendered']=image_present()
  def focus_tour(reverse=False):
   previous.focus_force();settle();visited={previous};stops=[metric(previous)]
   shift=pointer.x11.XKeysymToKeycode(pointer.d,pointer.x11.XStringToKeysym(b"Shift_L"))
   for _ in range(40):
    if reverse:pointer.xtst.XTestFakeKeyEvent(pointer.d,shift,1,0)
    pointer.key("Tab")
    if reverse:pointer.xtst.XTestFakeKeyEvent(pointer.d,shift,0,0);pointer.x11.XSync(pointer.d,0)
    settle(.04);w=window.focus_get()
    if w is previous:return stops
    assert w and w not in visited and w.winfo_toplevel() is window
    visited.add(w);stops.append(metric(w))
   raise AssertionError("reader Tab traversal did not return")
  r['focusStops']=focus_tour()
  r['reverseFocusStops']=focus_tour(True)
  r['focusOffscreen']=[v for v in r['focusStops']+r['reverseFocusStops'] if v['visiblePhysical']!=v['size']]
  r['checks']['bothFocusDirectionsWrap']=True
  header_actions={str(w) for w in header.winfo_children() if isinstance(w,(ttk.Button,ttk.Entry,ttk.Checkbutton))}
  r['checks']['allHeaderKeyboardStops']=all(header_actions.issubset({v['path'] for v in tour}) for tour in (r['focusStops'],r['reverseFocusStops']))
  side_button=next(w for w in header.winfo_children() if isinstance(w,ttk.Button) and "侧栏" in txt(w))
  initial_sidebar=bool(sidebar.winfo_ismapped())
  pre_panel_page,pre_panel_zoom=page_entry.get(),txt(zoom)
  canvas.yview_moveto(.25);settle()
  pre_panel_y=canvas.yview()[0]
  r['verticalPositionBeforeFocus']=pre_panel_y
  if not initial_sidebar:
   assert hit(side_button);act(side_button,"f");wait_for(lambda:sidebar.winfo_ismapped(),"compact sidebar could not open")
   r['compactSidebarOpened']=layout();shot("04-sidebar-open")
  # Tab selection only: prove all native navigation panes are present and
  # physically reachable without invoking search, deletion or annotations.
  def select_sidebar_tab(index):
   x0,y0,rr,bb=box(notebook)
   points=[]
   for y in range(2,min(90,bb-y0),3):
    for x in range(2,rr-x0,3):
     try:
      if notebook.index(f"@{x},{y}")==index:points.append((x,y))
     except tk.TclError:pass
   assert points,("tab not physically present",index)
   xx,yy=points[len(points)//2];click_x=x0+xx;click_y=y0+yy
   assert 0<=click_x<screen[0] and 0<=click_y<screen[1]
   pointer.xtst.XTestFakeMotionEvent(pointer.d,-1,click_x,click_y,0)
   pointer.xtst.XTestFakeButtonEvent(pointer.d,1,1,0);pointer.xtst.XTestFakeButtonEvent(pointer.d,1,0,0);pointer.x11.XSync(pointer.d,0);settle()
   assert notebook.index(notebook.select())==index
   tab=notebook.nametowidget(notebook.select())
   return [metric(w) for w in descendants(tab) if w.winfo_ismapped() and isinstance(w,(ttk.Button,ttk.Entry,tk.Listbox))]
  r["sidebarPanels"]=[select_sidebar_tab(i) for i in (1,2,0)]
  r['checks']['allThreeSidebarTabsReachable']=all(items and all(v['visiblePhysical']==v['size'] for v in items) for items in r['sidebarPanels'])
  assert hit(focus)
  r['focusModeMethod']=act(focus,"f");wait_for(lambda:not sidebar.winfo_ismapped(),"focus mode did not hide sidebar")
  r['focusMode']=layout();shot("05-focus-mode")
  focused_stops=focus_tour()
  r['checks']['focusModeTabStaysOnScreen']=all(v['visiblePhysical']==v['size'] for v in focused_stops) and not any('侧栏' in v['text'] for v in focused_stops)
  # Use the original keyboard shortcut to leave Focus after an actual click.
  canvas.focus_force();settle();pointer.key("f");settle()
  wait_for(lambda:sidebar.winfo_ismapped(),"focus mode did not restore sidebar")
  r['restored']=layout();shot("06-restored")
  r['checks']['focusModeRoundtrip']=bool(sidebar.winfo_ismapped())
  r['checks']['sidebarFocusPreservesPageZoom']=(page_entry.get(),txt(zoom))==(pre_panel_page,pre_panel_zoom)
  r['verticalPositionAfterFocus']=canvas.yview()[0]
  r['checks']['focusKeepsVerticalReadingPosition']=abs(canvas.yview()[0]-pre_panel_y)<=.02
  # Independently verify Ctrl+F exposes the existing search entry from the
  # compact closed state; don't run a search or alter document content.
  if not initial_sidebar:
   act(side_button,"f");wait_for(lambda:not sidebar.winfo_ismapped(),"sidebar could not close")
   canvas.focus_force();settle()
   ctrl=pointer.x11.XKeysymToKeycode(pointer.d,pointer.x11.XStringToKeysym(b"Control_L"))
   pointer.xtst.XTestFakeKeyEvent(pointer.d,ctrl,1,0);pointer.key("f");pointer.xtst.XTestFakeKeyEvent(pointer.d,ctrl,0,0);pointer.x11.XSync(pointer.d,0);settle()
   wait_for(lambda:sidebar.winfo_ismapped(),"Ctrl+F did not expose sidebar")
   sidebar_entry=next(w for w in descendants(notebook) if isinstance(w,ttk.Entry))
   r['checks']['ctrlFVisibleSearchFocus']=window.focus_get() is sidebar_entry and hit(sidebar_entry)
   shot("07-search-focus")
   act(side_button,"f");wait_for(lambda:not sidebar.winfo_ismapped(),"sidebar could not close after search focus")
  helper=next((w for w in descendants(window) if isinstance(w,ttk.Button) and txt(w)=="快捷键" and w.winfo_ismapped()),None)
  if helper is not None:
   assert hit(helper);act(helper,"f");settle(.12)
   legend=next(w for w in descendants(window) if isinstance(w,ttk.Label) and txt(w).startswith("拖拽框选"))
   r['checks']['helpExpandedVisible']=legend.winfo_ismapped() and metric(legend)['visiblePhysical']==metric(legend)['size']
   shot("08-shortcuts")
   act(helper,"f");settle()
   r['checks']['helpCanClose']=not legend.winfo_ismapped() and hit(helper) and txt(helper)=="快捷键"
  before_edit_zoom,before_edit_page=txt(zoom),page_entry.get()
  page_entry.focus_force();settle()
  for key in ("Left","Right","Home","End"):pointer.key(key)
  settle();r['checks']['pageEntryCaretDoesNotNavigate']=(page_entry.get(),txt(zoom))==(before_edit_page,before_edit_zoom)
  shortcut("f","Control_L")
  sidebar_entry=next(w for w in descendants(notebook) if isinstance(w,ttk.Entry))
  wait_for(lambda:sidebar.winfo_ismapped() and window.focus_get() is sidebar_entry,"Ctrl+F did not focus search from entry")
  sidebar_entry.delete(0,"end")
  for key in ("equal","minus","f","Left","Right"):pointer.key(key)
  settle()
  r['checks']['searchEditorKeysDoNotNavigateOrZoom']=(page_entry.get(),txt(zoom))==(before_edit_page,before_edit_zoom) and "=-f" in sidebar_entry.get() and bool(sidebar.winfo_ismapped())
  sidebar_entry.delete(0,"end")
  if not initial_sidebar:act(side_button,"f")
  r['finalPresentation']=layout();shot("09-final")
  r['fitButtonPhysicallyHit']=hit(fit)
  if hit(fit):
   before_fit=txt(zoom)
   act(fit,"f");settle(.3)
   wait_for(lambda:txt(zoom)!=before_fit and txt(status).startswith("第 1 / 2 页"),"fit page did not finish")
   r['fitZoom']=txt(zoom);r['checks']['fitActuallyRescaled']=txt(zoom)!=before_fit;shot("06-fit")
  rectangles=[v['bounds'] for v in r['initial']['controls'] if v['mapped']]
  from desktop_design_tokens import COLOR
  import tkinter.font as tkfont
  import desktop_ui as ui
  theme_style=ttk.Style(window)
  actual_font=tkfont.Font(master=window,font=theme_style.lookup("Galaxy.Pdf.TButton","font"))
  default_font=tkfont.nametofont("TkDefaultFont",root=window)
  r['fontMetrics']={'actual':actual_font.actual(),'default':default_font.actual()}
  r['checks']['noSmallerFunctionalFont']=abs(int(actual_font.actual("size")))>=abs(int(default_font.actual("size")))
  r['checks']['sharedThemeApplied']=(theme_style.lookup("Galaxy.Pdf.TFrame","background")==ui.PANEL and theme_style.lookup("Galaxy.Pdf.TLabel","foreground")==ui.TEXT and canvas.cget("bg")==ui.PANEL_2)
  r['checks']['canvasVisibleNoClipping']=r['initial']['canvas']['visiblePhysical']==r['initial']['canvas']['size']
  if screen[0]<=800:r['checks']['compactReaderUsesMostWidth']=r['initial']['canvas']['visiblePhysical'][0]>=.8*r['initial']['window']['visiblePhysical'][0]
  r['checks']['headerControlsNeverOverlap']=all(max(a[0],b[0])>=min(a[2],b[2]) or max(a[1],b[1])>=min(a[3],b[3]) for i,a in enumerate(rectangles) for b in rectangles[i+1:])
  r['checks']['allHeaderControlsOnPhysicalScreen']=all(v['visiblePhysical']==v['size'] and min(v['size'])>=1 and (v['physicallyHit'] if v['class'] in ('TButton','TEntry','TCheckbutton') else True) for v in r['initial']['controls'])
  r['checks']['minimum44Targets']=all(v['size'][0]>=44 and v['size'][1]>=44 for v in r['initial']['controls'] if v['class'] in ('TButton','TEntry','TCheckbutton'))
  r['checks']['basicsAccessibleByMouse']=all(r[k]=='actual mouse' for k in ('paginationMethod','zoomMethod','backMethod')) and r['fitButtonPhysicallyHit']
  r['checks']['noOffscreenFocus']=not r['focusOffscreen']
  r['checks']['windowWithinPhysicalScreen']=size(clip_rect(box(window),physical))==size(box(window))
  r['checks']['noCallbackErrors']=not errors
 except BaseException as exc:
  r['failure']=repr(exc);r['traceback']=traceback.format_exc()
 finally:
  r['passed']=not r.get('failure') and not errors and bool(r['checks']) and all(r['checks'].values())
  (out/'report.json').write_text(json.dumps(r,ensure_ascii=False,indent=1))
  print(tag,screen, r.get('actualGeometryAfterRequest'),r.get('initial',{}).get('canvas'),r.get('paginationMethod'),r.get('zoomMethod'),'offscreen focus',len(r.get('focusOffscreen',[])),r.get('checks'),r.get('failure'),flush=True)
  if window is not None and window.winfo_exists():window.tk.call(window.protocol("WM_DELETE_WINDOW"))
  app.after(30,app.quit)
app.after(120,sequence);app.mainloop();pointer.close();app.destroy()
assert r['passed'],r
