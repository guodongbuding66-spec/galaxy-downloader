"""Real X11 Transcript window, search/filter/export/close lifecycle.

All source media are self-authored silent fixtures and SRT text. Native file
save selection and file manager launch are controlled test harness boundaries;
real Tk input, index, search, and six on-disk exporters are exercised.
"""
from __future__ import annotations
import argparse
import csv
import hashlib
import json
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import threading
import time
import tkinter as tk
from tkinter import ttk
import traceback
from unittest.mock import patch
from PIL import ImageGrab

SOURCE=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(SOURCE/"local-engine"))
import desktop_transcript as tr
import desktop_hooks
from media_library import sync_media_library,list_media_items
from ai_workspace import transcript_path
# Reuse the exact XTest mouse/keyboard helper already in the native AI test.
_native=runpy.run_path(str(SOURCE/"scripts/test-native-desktop-ai-tasks.py"))
Input=_native["Input"];desc=_native["desc"];button=_native["button"];rect=_native["rect"]

def digest(path):return hashlib.sha256(path.read_bytes()).hexdigest()

def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--screens",type=Path,required=True)
    ap.add_argument("--tk-scale",type=float,default=1.333)
    args=ap.parse_args()
    out=args.screens.resolve();out.mkdir(parents=True,exist_ok=True)
    fixture=out/"owned";fixture.mkdir(exist_ok=False)
    for name in ("state","data","downloads","exports"):(fixture/name).mkdir()
    class Root(tk.Tk):pass
    class Engine:
        APP_NAME="Galaxy";EngineWindow=Root
        app_dir=staticmethod(lambda:fixture)
        state_dir=staticmethod(lambda:fixture/"state")
        data_dir=staticmethod(lambda:fixture/"data")
        default_download_dir=staticmethod(lambda:fixture/"downloads")
    names=("r34-one","r34-two","r34-no-transcript")
    paths=[fixture/"downloads"/(name+".mp4") for name in names]
    ffmpeg=shutil.which("ffmpeg");assert ffmpeg
    subprocess.run([ffmpeg,"-hide_banner","-loglevel","error","-f","lavfi","-i","color=c=blue:s=64x48:d=2:r=4","-an","-c:v","libx264","-pix_fmt","yuv420p",str(paths[0])],check=True)
    for path in paths[1:]:shutil.copyfile(paths[0],path)
    records=[{"state":"completed","filePath":str(path),"fileName":path.name,"label":name,
              "durationSeconds":2,"finishedAt":f"2026-01-0{3-i}T00:00:00Z"}
             for i,(name,path) in enumerate(zip(names,paths))]
    assert sync_media_library(Engine,records)==3
    rows={row["title"]:row for row in list_media_items(Engine)}
    authored={
        names[0]:"1\n00:00:00,000 --> 00:00:00,500\nSpeaker 1: alpha fixture\n\n2\n00:00:00,600 --> 00:00:01,400\nSpeaker 2: beta fixture\n",
        names[1]:"1\n00:00:00,000 --> 00:00:01,800\nSpeaker A: different fixture\n",
    }
    srts={}
    for name,value in authored.items():
        path=transcript_path(Engine,rows[name]["id"]);path.write_text(value,encoding="utf-8")
        srts[name]=path
    originals={str(path):digest(path) for path in (*paths,*srts.values())}
    root=Root();root.tk.call("tk","scaling",args.tk_scale);root.geometry("900x660+20+20")
    # The real EngineWindow uses this native style initializer. Exercise its
    # fonts, combobox padding and named scrollbar palette in the fixture.
    import desktop_native_v17 as native
    import desktop_ui as ui
    native.ui=ui
    native._configure_styles(root)
    panel=tk.Frame(root);panel.pack(fill="x");root._queue_clear_button=tk.Button(panel,text="Queue");root._queue_clear_button.pack(side="left")
    tr.install_desktop_transcript(Engine);desktop_hooks.run_after_build_ui_hooks(root)
    inp=Input();errors=[];thread_errors=[]
    root.report_callback_exception=lambda *a:errors.append("".join(traceback.format_exception(*a)))
    root.tk.createcommand("bgerror",lambda msg:errors.append(str(msg)))
    old_thread=threading.excepthook
    threading.excepthook=lambda a:thread_errors.append("".join(traceback.format_exception(a.exc_type,a.exc_value,a.exc_traceback)))
    report={"commit":subprocess.check_output(["git","rev-parse","HEAD"],cwd=SOURCE,text=True).strip(),
            "tree":subprocess.check_output(["git","rev-parse","HEAD^{tree}"],cwd=SOURCE,text=True).strip(),
            "tkScale":float(root.tk.call("tk","scaling")),"checks":[],"errors":errors,"threadErrors":thread_errors,"outputs":[],"originals":originals}
    def shot(label):ImageGrab.grab(xdisplay=os.environ["DISPLAY"]).save(out/(label+".png"))
    def pump(seconds=.1):
        end=time.monotonic()+seconds
        while time.monotonic()<end:
            root.update();time.sleep(.01)
    def wait(predicate,label,seconds=7):
        end=time.monotonic()+seconds
        while time.monotonic()<end:
            pump(.08)
            if predicate():return
        raise AssertionError("timeout: "+label)
    def check(label,condition,detail=None):
        assert condition,(label,detail)
        report["checks"].append(label)
    def hit(w):
        x0,y0,x1,y1=rect(w)
        return w.winfo_ismapped() and x1>x0+2 and y1>y0+2 and w.winfo_containing((x0+x1)//2,(y0+y1)//2)==w
    def full(w):
        box=rect(w)
        if not hit(w) or box[0]<0 or box[1]<0 or box[2]>root.winfo_screenwidth() or box[3]>root.winfo_screenheight():return False
        p=w.master
        while p is not None:
            b=rect(p)
            if not (b[0]<=box[0] and b[1]<=box[1] and b[2]>=box[2] and b[3]>=box[3]):return False
            if isinstance(p,(tk.Toplevel,tk.Tk)):break
            p=p.master
        return True
    def reveal(w):
        if not full(w):
            w.focus_force();pump(.2)
        assert full(w),("control not fully reachable",str(w),rect(w))
    def click(w):
        reveal(w);x0,y0,x1,y1=rect(w);inp.click((x0+x1)//2,(y0+y1)//2);pump()
    def choose(combo,value):
        values=list(combo.cget("values"));index=values.index(value)
        reveal(combo);combo.focus_force();pump()
        a,b,c,d=rect(combo);inp.click(c-8,(b+d)//2);pump()
        pop=str(root.tk.call("ttk::combobox::PopdownWindow",str(combo)));assert int(root.tk.call("winfo","ismapped",pop))
        listing=pop+".f.l";root.tk.call(listing,"see",index);pump()
        x,y,w,h=map(int,root.tk.call(listing,"bbox",index))
        inp.click(int(root.tk.call("winfo","rootx",listing))+x+w//2,int(root.tk.call("winfo","rooty",listing))+y+h//2);pump()
        assert combo.get()==value,(combo.get(),value)
    def text_set(w,value):w.delete(0,"end");w.insert(0,value);pump(.03)
    def selected(tree,name):
        iid=next(i for i in tree.get_children() if tree.item(i,"values")[-1]==name)
        reveal(tree);tree.see(iid);pump()
        x,y,w,h=tree.bbox(iid);ax=tree.winfo_rootx()+x+min(w//2,100);ay=tree.winfo_rooty()+y+h//2
        assert tree.winfo_containing(ax,ay)==tree,(ax,ay)
        inp.click(ax,ay);pump()
        assert tree.selection()==(iid,),tree.selection()
    def open_workbench():
        click(button(root,"字幕文稿"))
        d=root._transcript_workspace_window;pump()
        assert d.winfo_exists()
        tree=next(w for w in desc(d) if isinstance(w,ttk.Treeview))
        check("three owned media listed",len(tree.get_children())==3)
        s=ttk.Style(d)
        check("named scrollbar palette registered",bool(s.configure("Galaxy.Vertical.TScrollbar")))
        check("localized window and column",d.title().startswith("字幕工作台") and tree.heading("transcript","text")=="字幕状态")
        import tkinter.font as tkfont
        heading=tkfont.Font(root=root,font=s.lookup("Galaxy.Transcript.Treeview.Heading","font"))
        check("localized subtitle-status heading fits",int(tree.column("transcript","width"))>=heading.measure("字幕状态")+16)
        check("media list compact for three real items",int(tree.cget("height"))==3)
        q,speaker,start,end,name=[w for w in desc(d) if isinstance(w,tk.Entry) and not isinstance(w,ttk.Combobox)]
        fmt=next(w for w in desc(d) if isinstance(w,ttk.Combobox))
        inc=next(w for w in desc(d) if isinstance(w,tk.Checkbutton))
        result=next(w for w in desc(d) if isinstance(w,tk.Text))
        return d,tree,q,speaker,start,end,name,fmt,inc,result
    def label_text(d):return " ".join(str(w.cget("text")) for w in desc(d) if isinstance(w,tk.Label))
    def btn(d,label):return button(d,label)
    def enabled(w):return str(w.cget("state"))!="disabled"
    def close_with_child(d,child):
        reveal(child);child.focus_force();inp.key("Escape");pump(.2)
        assert not d.winfo_exists() and root._transcript_workspace_window is None
    def save(d,fmt,name_field,format_name,target,expected_name):
        choose(fmt,tr.FORMAT_LABELS[format_name])
        check("suggested extension matches "+format_name,name_field.get().endswith("."+format_name))
        if expected_name:
            text_set(name_field,"custom.wrong")
        with patch.object(tr.filedialog,"asksaveasfilename",return_value=str(target)) as chooser:
            click(btn(d,"导出为…"))
        check("Save As requested correct extension",chooser.call_count==1 and chooser.call_args.kwargs["defaultextension"]=="."+format_name and chooser.call_args.kwargs["initialfile"].endswith("."+format_name))
        if expected_name:check("manual requested name preserved with correct extension",chooser.call_args.kwargs["initialfile"]=="custom."+format_name)
        wait(lambda:target.is_file() and enabled(btn(d,"导出为…")),"actual "+format_name+" export")
        value=target.read_text(encoding="utf-8")
        check("actual "+format_name+" output contains both authored segments","alpha fixture" in value and "beta fixture" in value)
        return value
    def exercise():
        release1=threading.Event();release2=threading.Event();release3=threading.Event()
        try:
            root.focus_force();pump();d,tree,q,speaker,start,end,name,fmt,inc,result=open_workbench()
            shot("01-workbench-open")
            selected(tree,names[0])
            controls=[q,speaker,start,end,fmt,name,inc,btn(d,"搜索"),btn(d,"清除筛选"),btn(d,"刷新"),btn(d,"导出为…")]
            for w in controls:
                reveal(w)
                check("full physical control "+str(w),full(w),rect(w))
            check("sticky open-last initially visible and disabled",full(btn(d,"打开上次导出")) and not enabled(btn(d,"打开上次导出")))
            shot("02-all-controls-available")
            # Controlled latency wraps actual local index. Clear invalidates
            # output but must release the button once that exact worker ends.
            started1=threading.Event();calls=[]
            original_index=tr.index_transcript
            def held_index(*a):
                calls.append(a[1]);started1.set();release1.wait(8);return original_index(*a)
            text_set(q,"alpha")
            with patch.object(tr,"index_transcript",side_effect=held_index):
                click(btn(d,"搜索"));wait(started1.is_set,"first search started")
                check("search busy disables button",not enabled(btn(d,"搜索")))
                reveal(q);q.focus_force();inp.key("Return");inp.key("Return");pump(.15)
                click(btn(d,"清除筛选"));check("Clear resets all filters while busy",not any(w.get() for w in (q,speaker,start,end)))
                release1.set();wait(lambda:enabled(btn(d,"搜索")),"Clear worker released admission")
                check("duplicate Enter ignored, cleared stale results",len(calls)==1 and not result.get("1.0","end").strip(),calls)
            shot("03-clear-recovered")
            text_set(q,"beta");text_set(speaker,"Speaker 2");text_set(start,"00:00.5");text_set(end,"1.5")
            click(btn(d,"搜索"))
            wait(lambda:"beta fixture" in result.get("1.0","end") and enabled(btn(d,"搜索")),"filtered actual search")
            check("speaker/time/fulltext match and highlight", "alpha fixture" not in result.get("1.0","end") and len(result.tag_ranges("match"))==2)
            reveal(result);shot("04-actual-filter-result")
            text_set(start,"nan")
            invalid_calls=[]
            with patch.object(tr,"index_transcript",side_effect=lambda *a:invalid_calls.append(1) or original_index(*a)):
                click(btn(d,"搜索"));pump()
            check("non-finite time refused before index","时间必须是有限数字" in label_text(d) and not invalid_calls and enabled(btn(d,"搜索")))
            text_set(start,"2")
            click(btn(d,"搜索"))
            check("reverse start/end refused","结束时间不能早于开始时间" in label_text(d))
            click(btn(d,"清除筛选"))
            selected(tree,names[2])
            check("missing transcript disables search and export",not enabled(btn(d,"搜索")) and not enabled(btn(d,"导出为…")))
            selected(tree,names[1]);text_set(q,"different");click(btn(d,"搜索"))
            wait(lambda:"different fixture" in result.get("1.0","end") and enabled(btn(d,"搜索")),"other media search")
            check("search stays scoped to selected media","alpha fixture" not in result.get("1.0","end"))
            selected(tree,names[0]);click(btn(d,"刷新"))
            check("refresh keeps selected media and source count",tree.item(tree.selection()[0],"values")[-1]==names[0] and len(tree.get_children())==3)
            # Cancel the actual Save As chooser (controlled fixture response)
            # and ensure it doesn't lock the export button.
            with patch.object(tr.filedialog,"asksaveasfilename",return_value="") as cancel:
                click(btn(d,"导出为…"))
            check("cancel Save As releases export admission",cancel.call_count==1 and enabled(btn(d,"导出为…")))
            for format_name in ("txt","md","srt","vtt","json","csv"):
                if format_name=="json":
                    click(inc)
                    check("Speaker inclusion toggle off",not root.tk.getboolean(root.getvar(inc.cget("variable"))))
                target=fixture/"exports"/("r34."+format_name)
                value=save(d,fmt,name,format_name,target,format_name=="md")
                if format_name=="json":
                    data=json.loads(value)
                    check("JSON has exact segments/times and no speakers",data["segmentCount"]==2 and data["segments"][1]["startSeconds"]==.6 and all(row["speaker"]=="" for row in data["segments"]))
                    click(inc)
                elif format_name=="csv":
                    data=list(csv.DictReader(value.splitlines()))
                    check("CSV exact two rows and speakers",len(data)==2 and data[0]["speaker"].lower()=="speaker 1" and data[1]["text"]=="beta fixture")
                else:check("Speaker preserved in "+format_name,"Speaker 1" in value and "Speaker 2" in value)
                if format_name=="srt":check("SRT precise clock","00:00:00,600 --> 00:00:01,400" in value)
                if format_name=="vtt":check("VTT precise clock",value.startswith("WEBVTT") and "00:00:00.600 --> 00:00:01.400" in value)
                report["outputs"].append({"file":target.name,"sha256":digest(target),"bytes":target.stat().st_size})
            opened=[]
            with patch.object(tr.extras,"_open_path",side_effect=lambda path:opened.append(Path(path))):
                click(btn(d,"打开上次导出"))
            check("Open last export uses actual CSV path",opened==[fixture/"exports"/"r34.csv"])
            shot("05-six-real-exports")
            # Export remains single-admission when selection changes and
            # when the original window closes while the real write is held.
            choose(fmt,"TXT");selected(tree,names[0])
            held_target=fixture/"exports"/"closed-window.txt"
            started2=threading.Event();writes=[]
            original_export=tr.export_transcript_to_path
            def held_export(*aa,**kw):
                writes.append((aa[1],str(aa[2])));started2.set();release2.wait(10);return original_export(*aa,**kw)
            with patch.object(tr,"export_transcript_to_path",side_effect=held_export),patch.object(tr.filedialog,"asksaveasfilename",return_value=str(held_target)) as choose_file:
                click(btn(d,"导出为…"));wait(started2.is_set,"export write began")
                selected(tree,names[1])
                check("switching selected media does not unlock active export",not enabled(btn(d,"导出为…")))
                click(btn(d,"导出为…"));check("disabled repeat never opens second chooser",choose_file.call_count==1)
                close_with_child(d,q)
                d,tree,q,speaker,start,end,name,fmt,inc,result=open_workbench();selected(tree,names[0])
                check("reopen keeps export gated until previous write finishes",not enabled(btn(d,"导出为…")))
                release2.set()
                wait(lambda:held_target.is_file() and enabled(btn(d,"导出为…")),"closed-window export completes")
                check("one exact captured export after reopen",len(writes)==1 and writes[0][0]==rows[names[0]]["id"] and "alpha fixture" in held_target.read_text() and "different fixture" not in held_target.read_text(),writes)
            report["outputs"].append({"file":held_target.name,"sha256":digest(held_target),"bytes":held_target.stat().st_size})
            shot("06-reopen-export-recovered")
            # A search finishing after Escape/close must not update the
            # replacement window or register a Tcl command on a dead dialog.
            text_set(q,"alpha");started3=threading.Event();search_calls=[]
            def delayed_old(*a):
                search_calls.append(a[1])
                if len(search_calls)==1:started3.set();release3.wait(8)
                return original_index(*a)
            with patch.object(tr,"index_transcript",side_effect=delayed_old):
                click(btn(d,"搜索"));wait(started3.is_set,"old search worker running")
                close_with_child(d,q)
                d,tree,q,speaker,start,end,name,fmt,inc,result=open_workbench();selected(tree,names[1]);text_set(q,"different")
                click(btn(d,"搜索"));wait(lambda:"different fixture" in result.get("1.0","end") and enabled(btn(d,"搜索")),"fresh window result")
                release3.set();pump(.7)
                check("late old result never overwrites new window","different fixture" in result.get("1.0","end") and "alpha fixture" not in result.get("1.0","end") and len(search_calls)==2)
            reveal(result);shot("07-late-old-result-ignored")
            close_with_child(d,q);pump(.5)
            check("no Tcl/Python/worker callbacks after close",not errors and not thread_errors,(errors,thread_errors))
            check("all self-authored media/SRT source hashes unchanged",all(digest(Path(p))==sha for p,sha in originals.items()))
            report["status"]="PASS"
        except Exception as exc:
            shot("FAIL")
            report.update(status="FAIL",error=str(exc),traceback=traceback.format_exc())
        finally:
            release1.set();release2.set();release3.set()
            pump(.3)
            root.destroy()
    root.after(100,exercise)
    try:root.mainloop()
    finally:
        inp.close();threading.excepthook=old_thread
        if errors or thread_errors:report["status"]="FAIL"
        (out/"report.json").write_text(json.dumps(report,ensure_ascii=False,indent=2))
        print(json.dumps(report,ensure_ascii=False),flush=True)
    if report.get("status")!="PASS":raise SystemExit(1)
if __name__=="__main__":main()
