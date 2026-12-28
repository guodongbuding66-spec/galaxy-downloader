"""EPUB ordinary reader viewport and interaction audit with two self-written chapters."""
from __future__ import annotations

import argparse
import ctypes
import html
import json
import os
from pathlib import Path
import runpy
import sys
import tempfile
import time
import tkinter as tk
import tkinter.font as tkfont
from tkinter import ttk
import zipfile

from PIL import ImageGrab

SOURCE = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(SOURCE / "scripts"), str(SOURCE / "local-engine")]
from native_test_runtime import isolated_runtime

parser = argparse.ArgumentParser()
parser.add_argument("--out", type=Path, required=True)
parser.add_argument("--theme", choices=["light", "dark"], required=True)
parser.add_argument("--scale", type=float, required=True)
parser.add_argument("--reduced", choices=["0", "1"], required=True)
parser.add_argument("--title", choices=["long", "short"], required=True)
args = parser.parse_args()
args.out.mkdir(parents=True, exist_ok=True)

temp = tempfile.TemporaryDirectory()
folder = Path(temp.name)
os.environ.update(isolated_runtime(folder / "runtime"))
os.environ["GALAXY_REDUCE_MOTION"] = args.reduced
from desktop_appearance import save_mode
save_mode(args.theme)

orig = tk.Tk.__init__
def scaled(w, *a, **k):
    orig(w, *a, **k)
    w.tk.call("tk", "scaling", args.scale)
tk.Tk.__init__ = scaled

import entrypoint
from desktop_epub_reader import show_epub_reader
from reader_workspace import import_book, list_books, list_bookmarks, list_annotations
from reader_epub import epub_document, epub_chapter

for d in ("data", "state"):
    (folder / d).mkdir()
class Engine:
    APP_NAME = "Synthetic EPUB UI"
    app_dir = staticmethod(lambda: folder)
    data_dir = staticmethod(lambda: folder / "data")
    state_dir = staticmethod(lambda: folder / "state")

long_title = "第一章 · 阅读工坊的真实布局测试：Every paragraph and every visible control ought to remain readable at a narrow viewport"
title1 = long_title if args.title == "long" else "第一章 · 阅读工坊"
title2 = "第二章 · Quiet garden reading"
book_title = "自写阅读测试 · Layout practice · " + (title1 if args.title == "long" else "Two chapters")
fixture = folder / "synthetic-reader.epub"
intro = ["Unique first chapter marker. The notebook is quiet and the lamp is warm."]
later = ["Unique second chapter marker. amberfixture occurs exactly once. A little paper boat floats beside a quiet garden."]
for i in range(1, 20):
    intro.append(f"Paragraph {i}: Our imaginary workshop studies text wrapping, comfortable line lengths, and thoughtful reading.")
    later.append(f"Paragraph {i}: The garden path leads to a wooden bench, where a reader can return to the previous chapter.")
def xhtml(title, paras):
    body = "".join(f"<p>{html.escape(p)}</p>" for p in paras)
    return f"<html xmlns='http://www.w3.org/1999/xhtml'><head><title>{html.escape(title)}</title></head><body><h1>{html.escape(title)}</h1>{body}</body></html>"
with zipfile.ZipFile(fixture, "w") as z:
    z.writestr("mimetype", "application/epub+zip")
    z.writestr("META-INF/container.xml","<container xmlns='urn:oasis:names:tc:opendocument:xmlns:container' version='1.0'><rootfiles><rootfile full-path='OPS/content.opf'/></rootfiles></container>")
    z.writestr("OPS/content.opf","<package xmlns='http://www.idpf.org/2007/opf' version='3.0'><manifest><item id='nav' href='nav.xhtml' media-type='application/xhtml+xml' properties='nav'/><item id='a' href='a.xhtml' media-type='application/xhtml+xml'/><item id='b' href='b.xhtml' media-type='application/xhtml+xml'/></manifest><spine><itemref idref='a'/><itemref idref='b'/></spine></package>")
    z.writestr("OPS/nav.xhtml",f"<html xmlns='http://www.w3.org/1999/xhtml' xmlns:epub='http://www.idpf.org/2007/ops'><body><nav epub:type='toc'><ol><li><a href='a.xhtml'>{html.escape(title1)}</a></li><li><a href='b.xhtml'>{html.escape(title2)}</a></li></ol></nav></body></html>")
    z.writestr("OPS/a.xhtml", xhtml(title1,intro))
    z.writestr("OPS/b.xhtml", xhtml(title2,later))

book = import_book(Engine, fixture, title=book_title)
chapters=epub_document(Engine,book["id"])["chapters"]
expected_titles=[str(row["title"]) for row in chapters]
expected_texts=[epub_chapter(Engine,book["id"],str(row["id"]))["text"] for row in chapters]
root = entrypoint.engine.EngineWindow(None)
errors = []
root.report_callback_exception = lambda *e:errors.append(str(e[1]))
root.tk.createcommand("bgerror",lambda s:errors.append(str(s)))
# Activate the actual parent control, without executing it, to verify
# the reader's genuine close-to-opener focus semantics.
opener=root._settings_button
root.update();opener.focus_force();root.update()
changes=[]
dialog=show_epub_reader(Engine,book,parent=root,on_change=lambda:changes.append("changed"))

keyboard = runpy.run_path(str(SOURCE/"scripts/test-native-dialog-accessibility.py"))["Keyboard"]()
keyboard.xtst.XTestFakeMotionEvent.argtypes=[ctypes.c_void_p,ctypes.c_int,ctypes.c_int,ctypes.c_int,ctypes.c_ulong]
keyboard.xtst.XTestFakeButtonEvent.argtypes=[ctypes.c_void_p,ctypes.c_uint,ctypes.c_int,ctypes.c_ulong]
refs=runpy.run_path(str(SOURCE/"scripts/test-native-visual-quality.py"))
bounds,ancestors,walk=map(refs.get,("bounds","ancestors","descendants"))
SW,SH=root.winfo_screenwidth(),root.winfo_screenheight()
out={"screen":[SW,SH],"theme":args.theme,"scale":args.scale,"titleCase":args.title,"expectedTitles":expected_titles,"checks":{},"snapshots":{},"interactions":{}}

def pump(seconds=.10):
    until=time.monotonic()+seconds
    while time.monotonic()<until:
        root.update();time.sleep(.005)

def on_screen(w):
    x,y,r,b=bounds(w)
    return 0<=x<r<=SW and 0<=y<b<=SH
def on_dialog(w):
    x,y,r,b=bounds(w)
    return all(l<=x and t<=y and r<=rr and b<=bb for l,t,rr,bb in map(bounds,ancestors(w)) if (l,t,rr,bb)!=bounds(root))
def full_hit(w):
    if not w.winfo_ismapped() or not on_screen(w):return False
    x,y,r,b=bounds(w)
    return r-x>7 and b-y>7 and all(root.winfo_containing(xx,yy)==w for xx,yy in (((x+r)//2,(y+b)//2),(x+3,(y+b)//2),(r-4,(y+b)//2),((x+r)//2,y+3),((x+r)//2,b-4)))
def value(w):
    if "text" in w.keys() and str(w.cget("text")):return str(w.cget("text"))
    if "textvariable" in w.keys() and str(w.cget("textvariable")):
        try:return str(w.getvar(w.cget("textvariable")))
        except tk.TclError:pass
    return str(w)
def info(w):
    rec=dict(value=value(w),type=w.winfo_class(),bounds=bounds(w),allocated=[w.winfo_width(),w.winfo_height()],requested=[w.winfo_reqwidth(),w.winfo_reqheight()],mapped=bool(w.winfo_ismapped()),insideScreen=on_screen(w),insideDialog=on_dialog(w),fullHit=full_hit(w))
    if 'state' in w.keys():rec["state"]=str(w.cget("state"))
    if isinstance(w,ttk.Label):
        f=tkfont.Font(master=root,font=w.cget("font") or ttk.Style(root).lookup(w.cget("style") or "TLabel","font"))
        rec["fontPixels"]=f.measure(value(w));rec["wraplength"]=str(w.cget("wraplength"))
    return rec

def shot(tag):
    pump(.04);ImageGrab.grab(xdisplay=os.environ["DISPLAY"]).save(args.out/(tag+".png"))
def click_at(x,y,button=1):
    assert 0<=x<SW and 0<=y<SH,(x,y)
    keyboard.xtst.XTestFakeMotionEvent(keyboard.display,-1,x,y,0)
    keyboard.xtst.XTestFakeButtonEvent(keyboard.display,button,1,0)
    keyboard.xtst.XTestFakeButtonEvent(keyboard.display,button,0,0)
    keyboard.x11.XSync(keyboard.display,0);pump(.12)
def click(w):
    if not full_hit(w):return False
    x,y,r,b=bounds(w);click_at((x+r)//2,(y+b)//2);return True
def force(w):
    w.focus_force();pump()
    return root.focus_get()==w
def chord(mod,key):
    keyboard.key(mod,True);keyboard.press(key);keyboard.key(mod,False);keyboard.x11.XSync(keyboard.display,0);pump(.12)
def key(name):
    keyboard.press(name);pump(.065)

try:
    pump(.24)
    reader=next(w for w in walk(dialog) if isinstance(w,tk.Text))
    def find_button(*labels):
        return next((w for w in walk(dialog) if isinstance(w,ttk.Button) and value(w) in labels and w.winfo_toplevel()==dialog),None)
    def panel_access():
        return find_button("目录 · 工具","返回正文")
    def open_panel():
        if not notebook.winfo_viewable():
            toggle=panel_access()
            return toggle is not None and click(toggle) and notebook.winfo_viewable()
        return True
    def select_tab(index):
        if not notebook.winfo_viewable():return False
        x0,y0,_,_=bounds(notebook)
        for y in range(min(90,notebook.winfo_height())):
            for x in range(2,notebook.winfo_width(),3):
                try:actual=notebook.index("@%d,%d"%(x,y))
                except tk.TclError:continue
                if actual==index:
                    if not(0<=x0+x<SW and 0<=y0+y<SH):return False
                    click_at(x0+x,y0+y)
                    return notebook.index(notebook.select())==index
        return False
    def complete_result_row(target,index=0):
        box=target.bbox(index)
        return bool(target.winfo_viewable() and box and box[1]>=0 and
                    box[1]+box[3]<=target.winfo_height()-3)
    def select_result(target,index=0):
        if not full_hit(target) or not complete_result_row(target,index):return False
        box=target.bbox(index)
        x,y,_,_=bounds(target)
        px=x+max(3,min(target.winfo_width()-3,box[0]+min(8,box[2]//2)))
        py=y+box[1]+box[3]//2
        if root.winfo_containing(px,py)!=target:return False
        click_at(px,py)
        return target.curselection()==(index,)
    def list_receipt(target):
        return {"bounds":bounds(target),"rows":target.size(),
                "viewportHeight":target.winfo_height(),
                "rowHeight":target.bbox(0)[3] if target.bbox(0) else None,
                "completeRows":[i for i in range(target.size()) if complete_result_row(target,i)]}
    def scroll_last_result(target):
        if not full_hit(target):return False
        x,y,r,b=bounds(target);last=target.size()-1
        if last<0:return False
        for _ in range(min(target.size()+2,80)):
            if complete_result_row(target,last):return True
            before=target.yview()
            click_at((x+r)//2,(y+b)//2,button=5)
            if target.yview()==before:break
        return complete_result_row(target,last)

    notebook=next(w for w in walk(dialog) if isinstance(w,ttk.Notebook))
    prev=next(w for w in walk(dialog) if isinstance(w,ttk.Button) and value(w)=="上一章")
    nxt=next(w for w in walk(dialog) if isinstance(w,ttk.Button) and value(w)=="下一章")
    focuscheck=next(w for w in walk(dialog) if isinstance(w,ttk.Checkbutton) and value(w)=="Focus")
    searchbar=next(w for w in walk(dialog) if isinstance(w,ttk.Entry) and not isinstance(w,(ttk.Spinbox,ttk.Combobox)))
    searchbtn=next(w for w in walk(dialog) if isinstance(w,ttk.Button) and value(w)=="搜索")
    lists=[w for w in walk(notebook) if isinstance(w,tk.Listbox)]
    toc,search_results,bookmarks,annotations=lists
    def snap(tag):
        widgets=list(walk(dialog))
        relevant=[w for w in widgets if isinstance(w,(ttk.Button,ttk.Spinbox,ttk.Combobox,ttk.Checkbutton,ttk.Entry,ttk.Label,tk.Listbox,ttk.Notebook,tk.Text,ttk.Scrollbar)) and w.winfo_viewable()]
        rows=[info(w) for w in relevant]
        r=info(reader)
        line_h=tkfont.Font(master=root,font=reader.cget("font")).metrics("linespace")
        out["snapshots"][tag]=dict(window=info(dialog),minsize=dialog.minsize(),controls=rows,reader=r,firstVisibleLine=reader.dlineinfo("@0,0"),lastVisibleLine=reader.dlineinfo(f"@{reader.winfo_width()-4},{reader.winfo_height()-4}"),bodyVisibleLines=(reader.winfo_height()-2*int(reader.cget("pady")))//line_h,bodyLineHeight=line_h,paneWidth=reader.winfo_width())
        shot(tag)
        out["checks"][tag+"WindowFits"]=bool(dialog.winfo_viewable()) and on_screen(dialog) and all(a<=b for a,b in zip(dialog.minsize(),(SW,SH)))
        actions=[w for w in relevant if isinstance(w,(ttk.Button,ttk.Spinbox,ttk.Combobox,ttk.Checkbutton,ttk.Entry))]
        out["checks"][tag+"VisibleActionsPhysicallyHit"]=all(full_hit(w) and w.winfo_width()>=min(w.winfo_reqwidth(),44) for w in actions)
        out["checks"][tag+"LabelsInside"]=all(r["insideScreen"] and r["insideDialog"] and r["allocated"][0]+1>=r["requested"][0] and r["allocated"][1]>=r["requested"][1] for r in rows if r["type"]=="TLabel")
        if reader.winfo_viewable():
            out["checks"][tag+"ReaderAvailable"]=on_screen(reader) and on_dialog(reader) and out["snapshots"][tag]["bodyVisibleLines"]>=3
        else:
            visible_lists=[w for w in lists if w.winfo_viewable()]
            out["checks"][tag+"ReaderAvailable"]=bool(notebook.winfo_viewable()) and on_screen(notebook) and on_dialog(notebook) and bool(visible_lists) and all(full_hit(w) for w in visible_lists) and bool(panel_access() and full_hit(panel_access()))
        out["checks"][tag+"VisibleControls44pxHigh"]=all(w.winfo_height()>=44 for w in actions)
    def traverse(tag):
        targets=[w for w in walk(dialog) if w.winfo_viewable() and isinstance(w,(ttk.Button,ttk.Spinbox,ttk.Combobox,ttk.Checkbutton,ttk.Entry,tk.Listbox,ttk.Notebook,tk.Text)) and w.winfo_toplevel()==dialog]
        enabled=[w for w in targets if not isinstance(w,ttk.Button) or str(w.cget("state"))!="disabled"]
        start=next((w for w in enabled if isinstance(w,ttk.Button)),None)
        if start is None:return
        for direction in ("forward","reverse"):
            force(start);seen=set();rows=[];hidden=[]
            for _ in range(80):
                w=root.focus_get()
                if w is None or w in seen:break
                seen.add(w)
                if not w.winfo_viewable() or not on_screen(w):hidden.append(value(w))
                if w in targets:
                    rows.append(info(w))
                if direction=="forward":key("Tab")
                else:chord("Shift_L","Tab")
            out["interactions"][tag+direction]={"sequence":rows,"missed":[value(w) for w in enabled if w not in seen]}
            out["checks"][tag+direction+"TabAllEnabled"]=set(enabled).issubset(seen)
            out["checks"][tag+direction+"TabPhysical"]=all(row["insideScreen"] and row["insideDialog"] for row in rows)
            out["checks"][tag+direction+"TabSkipsDisabled"]=all(row.get("state")!="disabled" or row["type"]=="Text" for row in rows)
            out["checks"][tag+direction+"TabNoHiddenTargets"]=not hidden
            out["interactions"][tag+direction]["hidden"]=hidden
    def check_detail(button,tag,expected):
        if button is None or not button.winfo_viewable() or not click(button):
            out["checks"][tag+"Complete"]=False
            out["checks"][tag+"EscapeFocus"]=False
            return
        detail=next((w for w in dialog.winfo_children() if isinstance(w,tk.Toplevel) and w.winfo_viewable()),None)
        if detail is None:
            out["checks"][tag+"Complete"]=False
            out["checks"][tag+"EscapeFocus"]=False
            return
        text="\n".join(w.get("1.0","end") if isinstance(w,tk.Text) else value(w) for w in walk(detail) if isinstance(w,(ttk.Label,tk.Text)))
        out["checks"][tag+"Complete"]=on_screen(detail) and all(v in text for v in expected)
        out["interactions"][tag]={"completeText":text,"bounds":bounds(detail)}
        shot(tag)
        key("Escape")
        out["checks"][tag+"EscapeFocus"]=not detail.winfo_exists() and root.focus_get()==button
    def set_combo(index,expected):
        combo=next(w for w in walk(dialog) if isinstance(w,ttk.Combobox) and w.winfo_toplevel()==dialog)
        if not click(combo):return False
        # The readonly combobox posts on a pointer click; if not, use the
        # native Alt+Down path. Never change the variable directly.
        popup=dialog.tk.call("ttk::combobox::PopdownWindow",str(combo))
        if not int(dialog.tk.call("winfo","ismapped",popup)):
            chord("Alt_L","Down")
        if not int(dialog.tk.call("winfo","ismapped",popup)):return False
        x,y,w,h=(int(dialog.tk.call("winfo",attr,popup)) for attr in ("rootx","rooty","width","height"))
        fits=x>=0 and y>=0 and x+w<=SW and y+h<=SH
        if index==2:shot("theme-popup")
        # Hit the real native popdown row, not a programmatic selection.
        listpath=popup+".f.l"
        try:
            box=dialog.tk.call(listpath,"bbox",index)
            if not box: return False
            bx,by,bw,bh=map(int,box)
            lx=int(dialog.tk.call("winfo","rootx",listpath));ly=int(dialog.tk.call("winfo","rooty",listpath))
            click_at(lx+bx+min(8,bw//2),ly+by+bh//2)
        except (tk.TclError,ValueError):
            return False
        selected=combo.get()
        out["interactions"]["explicitTheme"+str(index)]={"selected":selected,"pageBackground":str(reader.cget("background")),"popupBounds":[x,y,x+w,y+h]}
        return fits and selected==("system","light","dark","sepia")[index] and str(reader.cget("background")).lower()==expected
    def edit_spin(spin,raw,commit="Return"):
        if not click(spin):return False
        key("Home");chord("Shift_L","End")
        if not spin.selection_present():return False
        if raw=="":
            key("BackSpace")
        else:
            for c in str(raw):key(c)
        key(commit)
        return True
    def set_spin(spin,number):
        return edit_spin(spin,number) and spin.get()==str(number)
    def arrow(spin,up=True):
        if not full_hit(spin):return False
        x=spin.winfo_width()-8
        needle="uparrow" if up else "downarrow"
        ys=[y for y in range(spin.winfo_height()) if needle in spin.identify(x,y).lower()]
        if not ys:return False
        click_at(spin.winfo_rootx()+x,spin.winfo_rooty()+ys[len(ys)//2])
        return True
    def saved():
        return next(row for row in list_books(Engine,limit=20) if row["id"]==book["id"])
    def font_size():
        return int(tkfont.Font(master=root,font=reader.cget("font")).cget("size"))
    def settings_equal(name,value):
        return saved()["settings"].get(name)==value

    snap("01-first")
    traverse("reading")
    check_detail(find_button("完整标题"),"title-detail",[book_title,expected_titles[0]])
    help_btn=find_button("快捷键")
    if help_btn is not None and help_btn.winfo_viewable():
        check_detail(help_btn,"help-detail",["Ctrl+F","Ctrl+B","Ctrl+H","Ctrl+N","Esc"])
    else:
        out["checks"]["helpInlineComplete"]=any("Ctrl+F" in value(w) and "Ctrl+N" in value(w) and full_hit(w) for w in walk(dialog) if isinstance(w,ttk.Label) and w.winfo_viewable())
    from desktop_design_tokens import COLOR
    out["checks"]["systemThemeMatchesApp"]=str(reader.cget("background")).lower()==COLOR["surface"].lower() and str(reader.cget("foreground")).lower()==COLOR["text_primary"].lower()
    for index,background in ((2,"#202124"),(1,"#ffffff"),(3,"#f4ecd8"),(0,COLOR["surface"].lower())):
        out["checks"]["explicitTheme"+str(index)]=set_combo(index,background)
    spins=[w for w in walk(dialog) if isinstance(w,ttk.Spinbox)]
    out["checks"]["actualFontInput"]=set_spin(spins[0],20) and tkfont.Font(master=root,font=reader.cget("font")).cget("size")==20
    set_spin(spins[0],18)
    old_pad=int(reader.cget("padx"))
    out["checks"]["actualWidthInput"]=set_spin(spins[1],320) and int(reader.cget("padx"))>=old_pad
    if out["checks"]["actualWidthInput"]:shot("narrow-reading-width")
    out["checks"]["restoreInputSettings"]=set_spin(spins[1],820) and set_spin(spins[0],18)
    # Verify actual stored values and native arrows, boundary normalization,
    # invalid/incomplete edits and blur. Same-value commits are quiet.
    if full_hit(spins[0]) and full_hit(spins[1]):
        n=len(changes)
        out["checks"]["sameValueQuiet"]=set_spin(spins[0],18) and len(changes)==n
        out["checks"]["fontArrowApplies"]=arrow(spins[0]) and spins[0].get()=="19" and font_size()==19 and settings_equal("fontSize",19)
        out["checks"]["fontArrowDownApplies"]=arrow(spins[0],False) and font_size()==18 and settings_equal("fontSize",18)
        out["checks"]["fontMaxClamped"]=edit_spin(spins[0],"999") and spins[0].get()=="72" and font_size()==72 and settings_equal("fontSize",72)
        out["checks"]["fontMinClamped"]=edit_spin(spins[0],"1") and spins[0].get()=="10" and font_size()==10 and settings_equal("fontSize",10)
        set_spin(spins[0],18)
        out["checks"]["fontInvalidRestores"]=edit_spin(spins[0],"oops") and spins[0].get()=="18" and font_size()==18 and settings_equal("fontSize",18)
        out["checks"]["fontEmptyRestores"]=edit_spin(spins[0],"") and spins[0].get()=="18" and font_size()==18
        original_text=reader.get("1.0","end")
        out["checks"]["fontBlurApplies"]=edit_spin(spins[0],"21","Tab") and font_size()==21 and settings_equal("fontSize",21) and reader.get("1.0","end")==original_text
        set_spin(spins[0],18)
        out["checks"]["widthMinClamped"]=edit_spin(spins[1],"200") and spins[1].get()=="320" and settings_equal("contentWidth",320)
        narrow_pad=int(reader.cget("padx"))
        out["checks"]["widthArrowApplies"]=arrow(spins[1]) and spins[1].get()=="340" and settings_equal("contentWidth",340) and int(reader.cget("padx"))<=narrow_pad
        out["checks"]["widthMaxClamped"]=edit_spin(spins[1],"9999") and spins[1].get()=="1800" and settings_equal("contentWidth",1800)
        set_spin(spins[1],820)
        out["checks"]["widthInvalidRestores"]=edit_spin(spins[1],"oops") and spins[1].get()=="820" and settings_equal("contentWidth",820)
        out["checks"]["widthBlurApplies"]=edit_spin(spins[1],"360","Tab") and spins[1].get()=="360" and settings_equal("contentWidth",360) and reader.get("1.0","end")==original_text
        set_spin(spins[1],820)
    else:
        for check in ("sameValueQuiet","fontArrowApplies","fontArrowDownApplies","fontMaxClamped","fontMinClamped","fontInvalidRestores","fontEmptyRestores","fontBlurApplies","widthMinClamped","widthArrowApplies","widthMaxClamped","widthInvalidRestores","widthBlurApplies"):
            out["checks"][check]=False
    force(reader)
    # Actual mouse wheel and compact pane return without changing the chapter.
    if full_hit(reader):
        x,y,r,b=bounds(reader)
        before=reader.yview();click_at((x+r)//2,(y+b)//2,button=5)
        after=reader.yview()
        out["checks"]["readingWheelMoves"]=after[0]>before[0]
        if panel_access() is not None and panel_access().winfo_viewable():
            before_top=reader.index("@0,0")
            entered=open_panel()
            toggle=panel_access()
            out["checks"]["panelReturnKeepsReadingPosition"]=entered and toggle is not None and click(toggle) and reader.winfo_viewable() and reader.index("@0,0")==before_top
    force(reader)
    # Real mouse chapter navigation, with keyboard fallback solely to gather
    # additional baseline geometry; the missing hit stays a failure.
    real_next=click(nxt)
    if not real_next:
        force(nxt);key("space")
    out["checks"]["nextPointer"]=real_next and "Unique second chapter marker" in reader.get("1.0","end")
    snap("02-second")
    check_detail(find_button("完整标题"),"title-detail-second",[book_title,expected_titles[1]])
    real_prev=click(prev)
    if not real_prev:
        force(prev);key("space")
    out["checks"]["prevPointer"]=real_prev and "Unique first chapter marker" in reader.get("1.0","end")
    force(reader);chord("Control_L","f")
    out["checks"]["findShortcutFocus"]=root.focus_get()==searchbar and searchbar.winfo_viewable()
    if root.focus_get()==searchbar:
        for c in "amberfixture":key(c)
    real_search=click(searchbtn)
    if not real_search:
        force(searchbar);key("Return")
    out["checks"]["searchPointer"]=real_search and search_results.size()==1
    snap("03-search")
    traverse("search")
    out["interactions"]["searchListRows"]=list_receipt(search_results)
    out["checks"]["searchCompletePointerRow"]=search_results.size()==1 and complete_result_row(search_results,0)
    if search_results.size()==1:
        # A fallback may gather subsequent geometry but may never turn a
        # physically unreadable or unclickable result into a passing test.
        selected=select_result(search_results,0)
        out["checks"]["searchResultPointer"]=selected
        if not selected:force(search_results)
        key("Return")
    else:
        out["checks"]["searchResultPointer"]=False
    out["checks"]["searchJump"]=("Unique second chapter marker" in reader.get("1.0","end") and bool(reader.tag_ranges("search_hit")) and bool(reader.winfo_viewable()) and root.focus_get()==reader)
    snap("04-search-result")
    real_focus=click(focuscheck)
    out["checks"]["focusPointer"]=real_focus and not notebook.winfo_ismapped()
    if real_focus:
        out["checks"]["focusNotHidden"]=root.focus_get() is not None and root.focus_get().winfo_viewable()
        snap("05-focus")
        traverse("focus")
        force(reader)
        key("Escape")
        out["checks"]["focusEscReturns"]=bool(dialog.winfo_exists()) and bool(reader.winfo_viewable()) and focuscheck.instate(["!selected"]) and (bool(notebook.winfo_viewable()) or bool(panel_access() and full_hit(panel_access())))
        if dialog.winfo_exists():snap("06-focus-exited")
    else:
        out["checks"]["focusNotHidden"]=False
        out["checks"]["focusEscReturns"]=False
    if dialog.winfo_exists():
        panel_open=open_panel()
        toc_selected=panel_open and select_tab(0)
        if toc_selected and select_result(toc,0):key("Return")
        out["checks"]["tocJump"]=toc_selected and "Unique first chapter marker" in reader.get("1.0","end") and bool(reader.winfo_viewable())
        snap("07-toc")
        # Exercise the existing reading-local bookmark UI on the synthetic book.
        force(reader);chord("Control_L","b")
        out["checks"]["bookmarkShortcutSaved"]=len(list_bookmarks(Engine,book["id"]))==1
        bookmark_open=open_panel() and select_tab(2)
        if bookmark_open:
            snap("08-bookmarks")
        delete_button=find_button("删除")
        # Several tabs own a Delete button; require the one currently visible.
        delete_button=next((w for w in walk(dialog) if isinstance(w,ttk.Button) and value(w)=="删除" and w.winfo_viewable()),None)
        selected=bookmark_open and select_result(bookmarks)
        out["checks"]["bookmarkDeletePointer"]=bool(selected and delete_button and click(delete_button) and len(list_bookmarks(Engine,book["id"]))==0)
        add_button=find_button("添加当前书签")
        out["checks"]["bookmarkAddPointer"]=bool(bookmark_open and add_button and click(add_button) and len(list_bookmarks(Engine,book["id"]))==1)
        if select_result(bookmarks):key("Return")
        out["checks"]["bookmarkReturnsReader"]=bool(reader.winfo_viewable()) and "Unique first chapter marker" in reader.get("1.0","end")
        # A physically small screen can allow a user to shrink below the
        # initial window height. Prove that each tool list still has a full
        # readable row and true mouse/keyboard action at that exact size.
        if SW==800 and SH==600 and args.scale>=2:
            original_geometry=dialog.geometry()
            dialog.geometry("770x520+0+0");pump(.22)
            combo=next(w for w in walk(dialog) if isinstance(w,ttk.Combobox))
            controls=spins+[combo]
            settings_before=[w.get() for w in controls]
            anchor_before=reader.index("@0,0")
            opened=open_panel()
            out["checks"]["minimumToolsPreserveReadingSettings"]=bool(opened and all(not w.winfo_viewable() for w in controls) and panel_access() and value(panel_access())=="返回正文" and full_hit(panel_access()))
            restored=bool(panel_access() and click(panel_access()) and reader.winfo_viewable())
            out["checks"]["minimumReturnRestoresSettingsAndAnchor"]=restored and all(full_hit(w) for w in controls) and [w.get() for w in controls]==settings_before and reader.index("@0,0")==anchor_before
            force(reader);chord("Control_L","f")
            if root.focus_get()==searchbar:
                key("Home");chord("Shift_L","End")
                if searchbar.selection_present():key("BackSpace")
                for c in "paragraph":key(c)
            searched=click(searchbtn)
            out["checks"]["minimumManyActualResults"]=searched and search_results.size()>=20
            out["interactions"]["minimumSearchFirst"]=list_receipt(search_results)
            first=select_result(search_results,0)
            out["checks"]["minimumSearchFirstCompletePointer"]=first
            shot("10-minimum-search-first")
            traverse("minimum-search")
            if first:
                # Traversal moves focus. Re-select with the actual row before
                # using Return so the assertion is tied to the intended row.
                first=select_result(search_results,0)
                if first:key("Return")
            out["checks"]["minimumSearchFirstReturnsReader"]=first and reader.winfo_viewable() and "Unique first chapter marker" in reader.get("1.0","end") and all(full_hit(w) for w in controls) and [w.get() for w in controls]==settings_before
            force(reader);chord("Control_L","f")
            out["checks"]["minimumSearchQueryAndResultsPreserved"]=searchbar.get()=="paragraph" and search_results.size()>=20
            before_scroll=search_results.yview()
            last_visible=scroll_last_result(search_results)
            out["interactions"]["minimumSearchLast"]=list_receipt(search_results)
            last=last_visible and search_results.yview()!=before_scroll and select_result(search_results,search_results.size()-1)
            out["checks"]["minimumSearchLastScrolledAndPointer"]=last
            shot("11-minimum-search-last")
            if last:key("Return")
            out["checks"]["minimumSearchLastReturnsReader"]=last and reader.winfo_viewable() and "Unique second chapter marker" in reader.get("1.0","end") and all(full_hit(w) for w in controls) and [w.get() for w in controls]==settings_before
            if not reader.winfo_viewable() and panel_access():click(panel_access())
            bookmark_open=open_panel() and select_tab(2)
            out["interactions"]["minimumBookmarks"]=list_receipt(bookmarks)
            picked=bookmark_open and select_result(bookmarks,0)
            out["checks"]["minimumBookmarkCompletePointer"]=picked
            shot("12-minimum-bookmarks")
            if picked:key("Return")
            out["checks"]["minimumBookmarkReturnsReader"]=picked and reader.winfo_viewable() and "Unique first chapter marker" in reader.get("1.0","end")
            if not reader.winfo_viewable() and panel_access():click(panel_access())
            # A real drag on the owned, visible page produces a real selection;
            # Ctrl+H makes one annotation. The tools view must expose that row.
            first_box=reader.bbox("1.0")
            if first_box and full_hit(reader):
                x,y,r,b=bounds(reader);lx,ly,lw,lh=first_box
                x1=x+lx+1;x2=min(r-4,x+lx+150);yy=y+ly+lh//2
                if x2>x1 and y+2<=yy<b-2:
                    keyboard.xtst.XTestFakeMotionEvent(keyboard.display,-1,x1,yy,0)
                    keyboard.xtst.XTestFakeButtonEvent(keyboard.display,1,1,0)
                    keyboard.x11.XSync(keyboard.display,0);pump(.04)
                    keyboard.xtst.XTestFakeMotionEvent(keyboard.display,-1,x2,yy,0)
                    keyboard.xtst.XTestFakeButtonEvent(keyboard.display,1,0,0)
                    keyboard.x11.XSync(keyboard.display,0);pump(.10)
            selection=[str(i) for i in reader.tag_ranges("sel")]
            selected_text=reader.get("sel.first","sel.last") if selection else ""
            expected_selected=selected_text.strip()
            expected_end=int(reader.count("1.0",selection[-1],"chars")[0]) if selection else 0
            expected_range=f"@chars:0-{expected_end}"
            out["interactions"]["minimumHighlightSelection"]=selection
            out["checks"]["minimumHighlightStartsAtZero"]=bool(selection and selection[0]=="1.0" and expected_selected)
            if selected_text:chord("Control_L","h")
            saved_highlights=list_annotations(Engine,book["id"])
            out["interactions"]["minimumHighlightReceipt"]={"selectedText":selected_text,"expectedStoredText":expected_selected,"range":expected_range,"saved":saved_highlights}
            out["checks"]["minimumActualHighlight"]=bool(expected_selected and len(saved_highlights)==1 and saved_highlights[0]["selectedText"]==expected_selected and saved_highlights[0]["locator"].endswith(expected_range))
            annotation_open=open_panel() and select_tab(3)
            out["interactions"]["minimumAnnotations"]=list_receipt(annotations)
            picked=annotation_open and select_result(annotations,0)
            out["checks"]["minimumAnnotationCompletePointer"]=picked
            shot("13-minimum-annotations")
            if picked:key("Return")
            out["checks"]["minimumAnnotationReturnsReader"]=bool(picked and reader.winfo_viewable() and reader.tag_ranges("search_hit") and str(reader.tag_ranges("search_hit")[0])=="1.0")
            if not reader.winfo_viewable() and panel_access():click(panel_access())
            dialog.geometry(original_geometry);pump(.22)
        # Re-open the accepted, nondefault visual settings and the same
        # measured reading location. No programmatic preference writes.
        set_spin(spins[0],19);set_spin(spins[1],340);set_combo(3,"#f4ecd8")
        if full_hit(reader):
            x,y,r,b=bounds(reader)
            for _ in range(3):click_at((x+r)//2,(y+b)//2,button=5)
        force(reader)
        before_close_text=reader.get("1.0","end")
        key("Escape")
        out["checks"]["readerEscapeCloses"]=not dialog.winfo_exists()
        out["checks"]["closeReturnsOpener"]=root.focus_get()==opener
        if not dialog.winfo_exists():
            receipt=saved()
            out["interactions"]["persisted"]={"settings":receipt["settings"],"locator":receipt["locator"]}
            reopened=show_epub_reader(Engine,receipt,parent=root)
            pump(.24)
            reopened_text=next(w for w in walk(reopened) if isinstance(w,tk.Text))
            reopened_spins=[w for w in walk(reopened) if isinstance(w,ttk.Spinbox)]
            reopened_theme=next(w for w in walk(reopened) if isinstance(w,ttk.Combobox))
            out["checks"]["reopenSettings"]=(reopened_spins[0].get()=="19" and reopened_spins[1].get()=="340" and reopened_theme.get()=="sepia" and str(reopened_text.cget("background"))=="#f4ecd8" and int(tkfont.Font(master=root,font=reopened_text.cget("font")).cget("size"))==19)
            offset=int(str(receipt["locator"]).split("@char:")[-1])
            wanted=reopened_text.index(f"1.0+{offset}c")
            out["checks"]["reopenReadingLocatorVisible"]=reopened_text.get("1.0","end")==before_close_text and reopened_text.dlineinfo(wanted) is not None
            if SW==800 and SH==600 and args.scale>=2:
                reopened_highlights=list_annotations(Engine,book["id"])
                out["checks"]["minimumZeroHighlightSurvivesReopen"]=bool(len(reopened_highlights)==1 and reopened_highlights[0]["selectedText"]==expected_selected and reopened_highlights[0]["locator"].endswith(expected_range))
            out["interactions"]["reopenPosition"]={"wanted":wanted,"firstVisible":reopened_text.index("@0,0")}
            shot("09-reopened")
            force(reopened_text);key("Escape")
            out["checks"]["reopenClosesReturnsOpener"]=not reopened.winfo_exists() and root.focus_get()==opener
finally:
    out["errors"]=errors
    (args.out/"audit.json").write_text(json.dumps(out,ensure_ascii=False,indent=2))
    keyboard.close()
    root.destroy()
    temp.cleanup()
failed=[k for k,v in out["checks"].items() if not v]
print(out["checks"],flush=True)
if failed or errors:raise AssertionError({"failed":failed,"errors":errors})
