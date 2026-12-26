"""Actual Linux/X11 AI Queue workbench: registered entry, local HTTP-only request,
text + owned transcript, waiting cancellation, window lifecycle, history detail.
No external accounts/models/API keys; deterministic local Ollama-shaped fixture.
"""
from __future__ import annotations
import argparse
import ctypes
from ctypes.util import find_library
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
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
import desktop_ai_tasks as ai
import desktop_hooks
from ai_provider_registry import save_ai_provider
from prompt_library import save_prompt
from media_library import sync_media_library,list_media_items
from ai_workspace import transcript_path
from ai_history import list_ai_runs,get_ai_run

def desc(w):
    for x in w.winfo_children():
        yield x
        yield from desc(x)
def button(w,label):
    return next(x for x in desc(w) if isinstance(x,tk.Button) and x.cget("text")==label)
def rect(w):
    x,y=w.winfo_rootx(),w.winfo_rooty()
    return x,y,x+w.winfo_width(),y+w.winfo_height()

class Input:
    def __init__(self):
        self.x11=ctypes.CDLL(find_library("X11") or "libX11.so.6")
        self.xtst=ctypes.CDLL(find_library("Xtst") or "libXtst.so.6")
        self.x11.XOpenDisplay.argtypes=[ctypes.c_char_p];self.x11.XOpenDisplay.restype=ctypes.c_void_p
        self.x11.XSync.argtypes=[ctypes.c_void_p,ctypes.c_int];self.x11.XCloseDisplay.argtypes=[ctypes.c_void_p]
        self.x11.XStringToKeysym.argtypes=[ctypes.c_char_p];self.x11.XStringToKeysym.restype=ctypes.c_ulong
        self.x11.XKeysymToKeycode.argtypes=[ctypes.c_void_p,ctypes.c_ulong];self.x11.XKeysymToKeycode.restype=ctypes.c_uint
        self.xtst.XTestFakeMotionEvent.argtypes=[ctypes.c_void_p,ctypes.c_int,ctypes.c_int,ctypes.c_int,ctypes.c_ulong]
        self.xtst.XTestFakeButtonEvent.argtypes=[ctypes.c_void_p,ctypes.c_uint,ctypes.c_int,ctypes.c_ulong]
        self.xtst.XTestFakeKeyEvent.argtypes=[ctypes.c_void_p,ctypes.c_uint,ctypes.c_int,ctypes.c_ulong]
        self.display=self.x11.XOpenDisplay(None);assert self.display
    def click(self,x,y):
        assert self.xtst.XTestFakeMotionEvent(self.display,-1,x,y,0)
        assert self.xtst.XTestFakeButtonEvent(self.display,1,1,0)
        assert self.xtst.XTestFakeButtonEvent(self.display,1,0,0)
        self.x11.XSync(self.display,0)
    def key(self,name):
        code=self.x11.XKeysymToKeycode(self.display,self.x11.XStringToKeysym(name.encode("ascii")))
        assert code
        assert self.xtst.XTestFakeKeyEvent(self.display,code,1,0)
        assert self.xtst.XTestFakeKeyEvent(self.display,code,0,0)
        self.x11.XSync(self.display,0)
    def close(self):self.x11.XCloseDisplay(self.display)

def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--screens",type=Path,required=True)
    ap.add_argument("--tk-scale",type=float,default=1.333)
    ap.add_argument("--escape-close",action="store_true",help="exercise combined R23 focused-child Escape")
    options=ap.parse_args()
    out=options.screens.resolve();out.mkdir(parents=True,exist_ok=True)
    data=out/"owned-fixture";data.mkdir(exist_ok=False)
    # Never inherit an API credential or external proxy route. The only
    # HTTP destination permitted by this fixture is the explicit loopback.
    keep={k:v for k,v in os.environ.items() if k in {"DISPLAY","XAUTHORITY","HOME","PATH","LD_LIBRARY_PATH","PYTHONPATH","LANG","LC_ALL","PYTHONDONTWRITEBYTECODE","TMPDIR"}}
    os.environ.clear();os.environ.update(keep)
    os.environ.update({"HTTP_PROXY":"http://127.0.0.1:9","HTTPS_PROXY":"http://127.0.0.1:9","ALL_PROXY":"http://127.0.0.1:9","NO_PROXY":"127.0.0.1,localhost","http_proxy":"http://127.0.0.1:9","https_proxy":"http://127.0.0.1:9","no_proxy":"127.0.0.1,localhost"})
    for name in ("state","data","downloads"):(data/name).mkdir()
    requests=[];release=threading.Event()
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            payload=json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            assert self.path=="/api/chat" and payload["model"]=="r27-fixture"
            assert not self.headers.get("Authorization")
            requests.append(payload)
            content=payload["messages"][-1]["content"]
            if "r27 block" in content:release.wait(30)
            result=("r27 transcript result" if "self-authored transcript" in content else "r27 text result")
            body=json.dumps({"message":{"content":result}}).encode()
            self.send_response(200);self.send_header("Content-Type","application/json");self.send_header("Content-Length",str(len(body)));self.end_headers()
            self.wfile.write(body)
        def log_message(self,*_args):pass
    server=ThreadingHTTPServer(("127.0.0.1",0),Handler)
    threading.Thread(target=server.serve_forever,daemon=True).start()
    class Root(tk.Tk):
        def close_app(self):self.destroy()
    class Engine:
        EngineWindow=Root;APP_NAME="Galaxy local QA"
        app_dir=staticmethod(lambda:data);state_dir=staticmethod(lambda:data/"state")
        data_dir=staticmethod(lambda:data/"data");default_download_dir=staticmethod(lambda:data/"downloads")
    save_ai_provider(Engine,provider_id="ollama",name="R27 Loopback",protocol="ollama",
                     base_url=f"http://127.0.0.1:{server.server_port}/api/chat",model="r27-fixture",allow_local=True)
    save_prompt(Engine,prompt_id="r27-fixture",title="R27 local prompt",instructions="R27 test instructions")
    # The referenced Media Library object is a real self-generated silent
    # MP4; the transcript is self-authored text and not scraped audio.
    video=data/"downloads"/"self-authored-silent.mp4"
    ffmpeg=shutil.which("ffmpeg");assert ffmpeg
    subprocess.run([ffmpeg,"-hide_banner","-loglevel","error","-f","lavfi","-i","color=c=blue:s=64x48:d=1:r=4","-an","-c:v","libx264","-pix_fmt","yuv420p",str(video)],check=True)
    assert sync_media_library(Engine,[{"state":"completed","filePath":str(video),"fileName":video.name,"label":"R27 self-authored silent fixture","durationSeconds":1}])==1
    media_id=list_media_items(Engine)[0]["id"]
    srt=transcript_path(Engine,media_id)
    srt.write_text("1\n00:00:00,000 --> 00:00:01,000\nself-authored transcript\n",encoding="utf-8")
    root=Root();root.tk.call("tk","scaling",options.tk_scale);root.geometry("900x680+20+20")
    root._advanced_panel=tk.Frame(root);root._advanced_panel.pack(fill="both",expand=True)
    errors=[];thread_errors=[]
    root.report_callback_exception=lambda *args:errors.append("".join(traceback.format_exception(*args)))
    root.tk.createcommand("bgerror",lambda msg:errors.append(str(msg)))
    oldthread=threading.excepthook
    threading.excepthook=lambda args:thread_errors.append("".join(traceback.format_exception(args.exc_type,args.exc_value,args.exc_traceback)))
    ai.install_desktop_ai_tasks(Engine)
    desktop_hooks.run_after_build_ui_hooks(root)
    inp=Input()
    report={"commit":subprocess.check_output(["git","rev-parse","HEAD"],cwd=SOURCE,text=True).strip(),
            "tree":subprocess.check_output(["git","rev-parse","HEAD^{tree}"],cwd=SOURCE,text=True).strip(),
            "tkScaling":float(root.tk.call("tk","scaling")),"checks":[],"errors":errors,"threadErrors":thread_errors,"requests":requests,"escapeClose":options.escape_close}
    def shot(label):
        ImageGrab.grab(xdisplay=os.environ["DISPLAY"]).save(out/(label+".png"))
    def pump(seconds=.12):
        end=time.monotonic()+seconds
        while time.monotonic()<end:
            root.update();time.sleep(.01)
    def wait(predicate,name,seconds=8):
        end=time.monotonic()+seconds
        while time.monotonic()<end:
            pump(.09)
            if predicate():return
        raise AssertionError("timeout: "+name)
    def check(name,value,detail=None):
        assert value,(name,detail)
        report["checks"].append(name)
    def hittest(w):
        x0,y0,x1,y1=rect(w)
        return w.winfo_ismapped() and x1>x0+2 and y1>y0+2 and w.winfo_containing((x0+x1)//2,(y0+y1)//2)==w
    def fully_visible(w):
        box=rect(w)
        if not hittest(w) or box[0]<0 or box[1]<0 or box[2]>root.winfo_screenwidth() or box[3]>root.winfo_screenheight():
            return False
        parent=w.master
        while parent is not None:
            outer=rect(parent)
            if not (outer[0]<=box[0] and outer[1]<=box[1] and outer[2]>=box[2] and outer[3]>=box[3]):
                return False
            if isinstance(parent,(tk.Toplevel,tk.Tk)):
                break
            parent=parent.master
        return True
    def reveal(w):
        # Large Treeview rows have their own scrollbars, but every small
        # control and the history detail must be fully visible, not merely
        # have a clickable center in a clipped bottom strip.
        visible=hittest if isinstance(w,ttk.Treeview) else fully_visible
        if not visible(w):
            w.focus_force();pump(.2)
        assert visible(w),("not fully hit-testable after focus reveal",str(w),rect(w))
    def click(w):
        reveal(w);x0,y0,x1,y1=rect(w);inp.click((x0+x1)//2,(y0+y1)//2);pump()
    def choose(combo,match):
        choices=list(combo.cget("values"));index=next(i for i,x in enumerate(choices) if match(x))
        reveal(combo);combo.focus_force();pump()
        x0,y0,x1,y1=rect(combo)
        inp.click(x1-8,(y0+y1)//2);pump()
        pop=str(root.tk.call("ttk::combobox::PopdownWindow",str(combo)))
        assert int(root.tk.call("winfo","ismapped",pop)),pop
        listing=pop+".f.l"
        root.tk.call(listing,"see",index)
        pump(.1)
        x,y,w,h=map(int,root.tk.call(listing,"bbox",index))
        inp.click(int(root.tk.call("winfo","rootx",listing))+x+w//2,
                  int(root.tk.call("winfo","rooty",listing))+y+h//2)
        pump()
        check("real dropdown selected "+choices[index],combo.get()==choices[index],combo.get())
    def row_click(tree,iid):
        reveal(tree);tree.see(iid);pump(.12)
        xywh=tree.bbox(iid);assert xywh,(iid,rect(tree))
        x,y,w,h=xywh
        ax,ay=tree.winfo_rootx()+x+min(w//2,100),tree.winfo_rooty()+y+h//2
        assert tree.winfo_containing(ax,ay)==tree,(ax,ay,tree.winfo_containing(ax,ay))
        inp.click(ax,ay);pump()
        assert tree.selection()==(iid,),tree.selection()
    def configure_dialog():
        click(button(root,"打开 AI Queue"))
        dialog=root._ai_tasks_window
        pump(.2);shot("01-queue-open")
        check("AI Queue opens without callback exception",not errors,errors)
        combos=[w for w in desc(dialog) if isinstance(w,ttk.Combobox)]
        check("all four comboboxes built",len(combos)==4,len(combos))
        provider,prompt,mode,transcript=combos
        wait(lambda:provider.cget("values") and prompt.cget("values") and transcript.cget("values"),"sources")
        choose(provider,lambda x:x.endswith(" · ollama") and x.startswith("R27"))
        choose(prompt,lambda x:x.endswith(" · r27-fixture"))
        return dialog,provider,prompt,mode,transcript
    def widgets(dialog):
        text=next(w for w in desc(dialog) if isinstance(w,tk.Text) and str(w.cget("state"))=="normal")
        detail=next(w for w in desc(dialog) if isinstance(w,tk.Text) and str(w.cget("state"))=="disabled")
        entries=[w for w in desc(dialog) if isinstance(w,tk.Entry) and not isinstance(w,ttk.Combobox)]
        queue=next(w for w in desc(dialog) if isinstance(w,ttk.Treeview) and "state" in w.cget("columns"))
        history=next(w for w in desc(dialog) if isinstance(w,ttk.Treeview) and "status" in w.cget("columns"))
        assert len(entries)==2
        return text,detail,entries,queue,history
    def fill_text(dialog,text,entries,content,label):
        text.focus_force();pump(.2);text.delete("1.0","end");text.insert("1.0",content);inp.key("End");pump()
        for w,value in zip(entries,(label,"R27 extra instruction")):
            w.delete(0,"end");w.insert(0,value)
        add=button(dialog,"Add to Queue")
        check("valid text enables submit",str(add.cget("state"))=="normal",add.cget("state"))
        click(add)
    def native_confirm(dialog,button_label,yes):
        path=str(dialog)+".__tk__messagebox";observed=[]
        deadline=time.monotonic()+4
        def observe():
            exists=int(root.tk.call("winfo","exists",path))
            if not exists or not int(root.tk.call("winfo","viewable",path)):
                if time.monotonic()<deadline:
                    root.after(50,observe)
                else:
                    errors.append("native confirmation was not visible before deadline")
                    if exists:root.tk.call("destroy",path)
                return
            observed.append(str(root.tk.call("grab","current",path)))
            shot("confirm-"+button_label.replace(" ","-")+("-yes" if yes else "-escape"))
            if not yes:
                inp.key("Escape")
            else:
                b=path+".yes"
                x=int(root.tk.call("winfo","rootx",b))+int(root.tk.call("winfo","width",b))//2
                y=int(root.tk.call("winfo","rooty",b))+int(root.tk.call("winfo","height",b))//2
                inp.click(x,y)
        root.after(100,observe)
        click(button(dialog,button_label))
        check("native confirmation observed and parent retained",observed==[path] and dialog.winfo_exists(),observed)
    def exercise():
        try:
            root.focus_force();pump()
            dialog,provider,prompt,mode,transcript=configure_dialog()
            text,detail,entries,queue,history=widgets(dialog)
            add=button(dialog,"Add to Queue")
            check("empty Text disables submit",str(add.cget("state"))=="disabled")
            choose(mode,lambda x:x=="Transcript")
            check("Transcript visible, Text row hidden",transcript.winfo_ismapped() and not text.winfo_ismapped())
            choose(transcript,lambda x:"R27 self-authored" in x)
            check("owned transcript enables submit",str(add.cget("state"))=="normal")
            shot("02-transcript-mode")
            choose(mode,lambda x:x=="Text")
            check("Text visible, Transcript row hidden",text.winfo_ismapped() and not transcript.winfo_ismapped())
            check("mode switch reenforces text requirement",str(add.cget("state"))=="disabled")
            # Real refresh button must be fully visible even at 200% fonts.
            refresh=button(dialog,"Refresh Sources")
            reveal(refresh)
            check("refresh Sources button has full requested width",refresh.winfo_width()>=refresh.winfo_reqwidth(),rect(refresh))
            reveal(add)
            check("Add to Queue button has full requested width",add.winfo_width()>=add.winfo_reqwidth(),rect(add))
            text.focus_force();pump();text.insert("1.0","r27 should not submit while refreshing");inp.key("End");pump()
            check("draft text enables pre-refresh submission",str(add.cget("state"))=="normal")
            source_release=threading.Event();source_started=threading.Event();source_calls=[]
            original_status=ai.provider_public_status
            def slow_sources(engine):
                source_calls.append(1);source_started.set();source_release.wait(10)
                return original_status(engine)
            with patch.object(ai,"provider_public_status",side_effect=slow_sources):
                try:
                    click(refresh)
                    wait(source_started.is_set,"controlled sources refresh")
                    check("refresh immediately disables submission",str(add.cget("state"))=="disabled")
                    click(add);click(refresh)
                    check("disabled submit and repeated refresh made no HTTP request",not requests and len(source_calls)==1,source_calls)
                    source_release.set()
                    wait(lambda:str(add.cget("state"))=="normal","refresh restores eligible submit")
                finally:
                    source_release.set()
            shot("02b-refresh-and-submit-controls")
            fill_text(dialog,text,entries,"r27 block","R27 active")
            wait(lambda:len(requests)==1,"real loopback first request")
            wait(lambda:str(add.cget("state"))=="disabled" and text.get("1.0","end-1c")=="","form reset")
            fill_text(dialog,text,entries,"r27 cancelled before request","R27 waiting")
            wait(lambda:len(queue.get_children())==2,"active and waiting visible")
            queued=next(i for i in queue.get_children() if queue.item(i,"values")[1]=="R27 waiting")
            row_click(queue,queued)
            cancel=button(dialog,"Cancel selected")
            check("selected waiting enables cancel",str(cancel.cget("state"))=="normal")
            shot("03-live-queue")
            click(cancel)
            wait(lambda:len(list_ai_runs(Engine,status="cancelled"))==1,"cancelled history")
            check("cancelled waiting task made no HTTP request",len(requests)==1,len(requests))
            if options.escape_close:
                # Keyboard focus and Escape in the same event burst also
                # exercises pending scroll/focus callbacks during teardown.
                text.focus_force();inp.key("Escape");pump()
            else:
                dialog.tk.eval(dialog.protocol("WM_DELETE_WINDOW"))
            check("AI window closes while worker remains alive",not dialog.winfo_exists() and root._ai_tasks_window is None and root._desktop_ai_task_service.snapshot()["activeCount"]==1)
            release.set()
            wait(lambda:len(list_ai_runs(Engine,status="succeeded"))==1,"finish while window closed")
            pump(1.1)
            check("closed refresh timer causes no callback error",not errors and not thread_errors,(errors,thread_errors))
            dialog,provider,prompt,mode,transcript=configure_dialog()
            text,detail,entries,queue,history=widgets(dialog)
            wait(lambda:len(history.get_children())==2,"history survives reopen")
            succeeded=next(i for i in history.get_children() if history.item(i,"values")[0].lower() in {"succeeded","completed"})
            row_click(history,succeeded)
            wait(lambda:"r27 text result" in detail.get("1.0","end"),"actual result detail")
            reveal(detail)
            check("result detail physically visible",fully_visible(detail),rect(detail))
            shot("04-history-detail")
            # Native confirmation Escape is cancel, not a window close.
            native_confirm(dialog,"Delete selected",False)
            check("Escape leaves all local fixture history intact",len(list_ai_runs(Engine))==2)
            # Run a real Transcript job and verify actual HTTP body.
            choose(mode,lambda x:x=="Transcript")
            choose(transcript,lambda x:"R27 self-authored" in x)
            entries[1].delete(0,"end");entries[1].insert(0,"R27 transcript extra")
            click(button(dialog,"Add to Queue"))
            wait(lambda:len(list_ai_runs(Engine,status="succeeded"))==2,"real transcript success")
            check("exact two HTTP requests; transcript body was own text",len(requests)==2 and "self-authored transcript" in requests[1]["messages"][-1]["content"] and "R27 transcript extra" in requests[1]["messages"][0]["content"],requests)
            histories=list_ai_runs(Engine)
            transcript_row=next(row for row in histories if row.get("mediaId")==media_id)
            check("persisted transcript and prompt hashes",len(transcript_row.get("transcriptHash") or "")==64 and len(transcript_row.get("promptHash") or "")==64,transcript_row)
            wait(lambda:len(history.get_children())==3,"three history rows")
            report["historyBeforeDelete"]=[get_ai_run(Engine,row["id"]) for row in histories]
            row_click(history,transcript_row["id"])
            wait(lambda:"r27 transcript result" in detail.get("1.0","end"),"transcript detail")
            reveal(detail);shot("05-transcript-history")
            native_confirm(dialog,"Delete selected",True)
            wait(lambda:len(list_ai_runs(Engine))==2,"actual delete history")
            check("delete did not destroy source video or transcript",video.is_file() and srt.is_file())
            native_confirm(dialog,"Clear History",True)
            wait(lambda:len(list_ai_runs(Engine))==0,"actual clear history")
            check("clear history retains media fixture",video.is_file() and srt.is_file() and len(list_media_items(Engine))==1)
            shot("06-history-cleared")
            dialog.tk.eval(dialog.protocol("WM_DELETE_WINDOW"));pump(1.1)
            check("multiple reopen/close no callback/worker error",not errors and not thread_errors,(errors,thread_errors))
            report["status"]="PASS"
        except Exception as exc:
            shot("FAIL")
            report.update(status="FAIL",error=str(exc),traceback=traceback.format_exc())
        finally:
            release.set()
            try:
                d=getattr(root,"_ai_tasks_window",None)
                if d is not None and d.winfo_exists():
                    command=d.protocol("WM_DELETE_WINDOW")
                    if command:d.tk.eval(command)
                    else:d.destroy()
                ai._shutdown_service(root)
                pump(.2);root.destroy()
            except Exception as exc:errors.append(str(exc))
    root.after(100,exercise)
    try:root.mainloop()
    finally:
        release.set();server.shutdown();server.server_close();inp.close();threading.excepthook=oldthread
        if errors or thread_errors:report["status"]="FAIL"
        (out/"report.json").write_text(json.dumps(report,ensure_ascii=False,indent=2))
        print(json.dumps(report,ensure_ascii=False),flush=True)
    if report.get("status")!="PASS":raise SystemExit(1)
if __name__=="__main__":
    main()
