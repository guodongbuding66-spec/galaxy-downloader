"""Actual media-library OS handoff failure feedback; silent local fixture, no playback claim."""
from __future__ import annotations
import argparse,ctypes,hashlib,json,os,runpy,shutil,subprocess,sys,tempfile,time,tkinter as tk
from pathlib import Path
from tkinter import ttk
from PIL import ImageGrab

SOURCE=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(SOURCE/"scripts"),str(SOURCE/"local-engine")]
from native_test_runtime import isolated_runtime
p=argparse.ArgumentParser()
p.add_argument("--out",type=Path,required=True)
p.add_argument("--theme",required=True)
p.add_argument("--scale",type=float,required=True)
p.add_argument("--reduced",required=True)
p.add_argument("--mode",choices=("actual","fixture"),required=True)
args=p.parse_args();args.out.mkdir(parents=True,exist_ok=True)
temp=tempfile.TemporaryDirectory();base=Path(temp.name)
os.environ.update(isolated_runtime(base/"runtime"));os.environ["GALAXY_REDUCE_MOTION"]=args.reduced
from desktop_appearance import save_mode
save_mode(args.theme)
orig=tk.Tk.__init__
def scaled(w,*a,**k):orig(w,*a,**k);w.tk.call("tk","scaling",args.scale)
tk.Tk.__init__=scaled
import entrypoint
import desktop_extras
from job_history import append_history
from media_library import list_media_items,resolve_media_item_path
from desktop_design_tokens import THEME_MODE
app=entrypoint.engine.EngineWindow(None)
errors=[]
app.report_callback_exception=lambda *e:errors.append(str(e[1]))
app.tk.createcommand("bgerror",lambda s:errors.append(str(s)))
ref=runpy.run_path(str(SOURCE/"scripts/test-native-visual-quality.py"))
bounds,ancestors,reveal,walk=map(ref.get,("bounds","ancestors","reveal","descendants"))
kbd=runpy.run_path(str(SOURCE/"scripts/test-native-dialog-accessibility.py"))["Keyboard"]()
kbd.xtst.XTestFakeMotionEvent.argtypes=[ctypes.c_void_p,ctypes.c_int,ctypes.c_int,ctypes.c_int,ctypes.c_ulong]
kbd.xtst.XTestFakeButtonEvent.argtypes=[ctypes.c_void_p,ctypes.c_uint,ctypes.c_int,ctypes.c_ulong]
SW,SH=app.winfo_screenwidth(),app.winfo_screenheight()
out={"screen":[SW,SH],"scale":args.scale,"theme":THEME_MODE,"mode":args.mode,"checks":{},"controls":[],"osHandoff":[],"modals":[],"fixtureCases":[]}

def pump(seconds=.08):
    until=time.monotonic()+seconds
    while time.monotonic()<until:app.update();time.sleep(.004)
def shot(tag):
    pump();ImageGrab.grab(xdisplay=os.environ["DISPLAY"]).save(args.out/(tag+".png"))
def on_screen(w):
    x,y,r,b=bounds(w);return w.winfo_viewable() and 0<=x<r<=SW and 0<=y<b<=SH
def name(w):
    if "text" in w.keys() and str(w.cget("text")):return str(w.cget("text"))
    if "textvariable" in w.keys() and str(w.cget("textvariable")):
        try:return str(w.getvar(w.cget("textvariable")))
        except tk.TclError:pass
    return str(w)
def full_hit(w):
    if not on_screen(w):return False
    x,y,r,b=bounds(w)
    return r-x>7 and b-y>7 and all(app.winfo_containing(xx,yy)==w for xx,yy in (((x+r)//2,(y+b)//2),(x+3,(y+b)//2),(r-4,(y+b)//2),((x+r)//2,y+3),((x+r)//2,b-4)))
def raw_click_at(x,y):
    assert 0<=x<SW and 0<=y<SH,(x,y)
    kbd.xtst.XTestFakeMotionEvent(kbd.display,-1,x,y,0)
    kbd.xtst.XTestFakeButtonEvent(kbd.display,1,1,0)
    kbd.xtst.XTestFakeButtonEvent(kbd.display,1,0,0)
    kbd.x11.XSync(kbd.display,0)
def click_at(x,y):
    raw_click_at(x,y);pump(.14)
def click(w):
    assert full_hit(w),(name(w),bounds(w))
    x,y,r,b=bounds(w);click_at((x+r)//2,(y+b)//2)

real_popen=subprocess.Popen
original_open=desktop_extras._open_path
owned_launchers=[]
modal_after=None
previous_modals=set()
modal_seen_at={}

def tchildren(path):
    try:return tuple(app.tk.splitlist(app.tk.call("winfo","children",path)))
    except tk.TclError:return ()
def tdescendants(path):
    for child in tchildren(path):
        yield str(child)
        yield from tdescendants(child)
def tval(path,key):
    return int(app.tk.call("winfo",key,path))

def modal_pulse():
    """Observe and dismiss the actual native Tk error box, not a mock."""
    global modal_after,previous_modals
    modal_after=None
    present=set()
    for path in tdescendants("."):
        if "__tk__messagebox" not in path or not path.endswith("__tk__messagebox"):
            continue
        try:
            if not tval(path,"viewable") or tval(path,"width")<=1 or tval(path,"height")<=1:continue
            present.add(path)
            first_seen=modal_seen_at.setdefault(path,time.monotonic())
            if path in previous_modals or time.monotonic()-first_seen<.14:
                continue
            texts=[];ok=None
            for child in tdescendants(path):
                cls=str(app.tk.call("winfo","class",child))
                if "Label" in cls:
                    try:
                        text=str(app.tk.call(child,"cget","-text"))
                        if text:texts.append(text)
                    except tk.TclError:pass
                if cls in ("Button","TButton"):
                    try:caption=str(app.tk.call(child,"cget","-text"))
                    except tk.TclError:caption=""
                    if child.endswith(".ok") or caption in ("OK","确定"):
                        ok=child
            x,y,w,h=(tval(path,key) for key in ("rootx","rooty","width","height"))
            text="\n".join(texts)
            if (not text or ok is None) and time.monotonic()-first_seen<.8:
                continue
            rec={"text":text,"bounds":[x,y,x+w,y+h],"physical":0<=x and 0<=y and x+w<=SW and y+h<=SH,"timestamp":time.monotonic()}
            if ok is not None:
                ox,oy,ow,oh=(tval(ok,key) for key in ("rootx","rooty","width","height"))
                rec["okBounds"]=[ox,oy,ox+ow,oy+oh]
                rec["okPhysical"]=0<=ox and 0<=oy and ox+ow<=SW and oy+oh<=SH and str(app.tk.call("winfo","containing",ox+ow//2,oy+oh//2))==ok
            else:rec["okPhysical"]=False
            out["modals"].append(rec)
            previous_modals.add(path)
            ImageGrab.grab(xdisplay=os.environ["DISPLAY"]).save(args.out/f"modal-{len(out['modals']):02d}.png")
            if rec["okPhysical"]:raw_click_at(ox+ow//2,oy+oh//2)
            else:
                # Do not send a second click into the underlying Open File
                # button before the native message box owns the keyboard.
                focused=str(app.tk.call("focus"))
                if focused.startswith(path+".") or focused==path:kbd.press("Escape")
        except tk.TclError as exc:
            errors.append(str(exc))
    previous_modals.intersection_update(present)
    for stale in set(modal_seen_at)-present:
        modal_seen_at.pop(stale,None)
    modal_after=app.after(20,modal_pulse)

def launch_modal_monitor():
    global modal_after
    if modal_after is None:modal_after=app.after(20,modal_pulse)

def modal_ok(rec,code=None):
    msg=rec["text"]
    return bool(rec["physical"] and rec["okPhysical"] and "无法打开文件" in msg and "默认" in msg and "定位文件" in msg
                and (code is None or f"退出码 {code}" in msg)
                and "private-marker" not in msg and str(base) not in msg and "xdg-open" not in msg)

class FixtureHandle:
    """Controlled exit receipt only. Never spawns or plays any external media."""
    def __init__(self,code,delay=0.,uncertain=False):
        self.code=code;self.delay=delay;self.uncertain=uncertain;self.started=None;self.poll_times=[]
    def poll(self):
        stamp=time.monotonic()
        self.poll_times.append(stamp)
        if self.uncertain:raise OSError("private-marker")
        return self.code if stamp-self.started>=self.delay else None
    def record(self):
        return {"code":self.code,"delay":self.delay,"pollCount":len(self.poll_times),"lastPollMs":round((self.poll_times[-1]-self.started)*1000,1) if self.poll_times else None}

def fixture_launch(handles,calls):
    def open_path(path,select_file=False):
        assert Path(path).resolve()==video.resolve()
        calls.append({"name":Path(path).name,"selectFile":select_file})
        assert handles,"unexpected automatic retry/external call"
        handle=handles.pop(0)
        if isinstance(handle,Exception):raise handle
        if handle is not None:handle.started=time.monotonic()
        return handle
    return open_path

try:
    pump(.15)
    downloads=entrypoint.engine.default_download_dir()
    video=downloads/"Synthetic-four-second-silent.mp4"
    ffmpeg=shutil.which("ffmpeg");ffprobe=shutil.which("ffprobe")
    assert ffmpeg and ffprobe,"fixture-generation tools absent"
    subprocess.run([ffmpeg,"-hide_banner","-loglevel","error","-f","lavfi","-i","testsrc2=size=160x96:rate=20:duration=4","-an","-c:v","libx264","-pix_fmt","yuv420p","-threads","1",str(video)],check=True,timeout=20)
    probe=json.loads(subprocess.check_output([ffprobe,"-v","error","-show_streams","-show_format","-of","json",str(video)],timeout=20))
    stream=probe["streams"]
    digest=hashlib.sha256(video.read_bytes()).hexdigest()
    out["fixture"]={"name":video.name,"bytes":video.stat().st_size,"sha256":digest,"duration":float(probe["format"]["duration"]),"streams":[{k:r.get(k) for k in ("codec_type","codec_name","width","height","r_frame_rate")} for r in stream]}
    out["checks"]["selfAuthoredSilentVideoVerified"]=len(stream)==1 and stream[0]["codec_type"]=="video" and abs(out["fixture"]["duration"]-4)<.01
    assert append_history(entrypoint.engine,{"id":"synthetic-playback-fixture","state":"completed","label":"Self-authored silent clip — 4 seconds","fileName":video.name,"filePath":str(video),"sourceUrl":"","finishedAt":"2026-12-27T00:00:00Z","durationSeconds":4,"videoQuality":"96p","collectionMode":"single"})
    switch=app._compact_workbench_switch
    if switch.winfo_viewable() and not app._media_library_button.winfo_viewable():
        click(switch)
    reveal(app,app._media_library_button);pump()
    click(app._media_library_button)
    dialog=app._media_library_window
    assert dialog and dialog.winfo_viewable()
    pump(.20)
    out["checks"]["nativeLibraryWindowFits"]=on_screen(dialog)
    item=next(i for i in list_media_items(entrypoint.engine) if i.get("title")=="Self-authored silent clip — 4 seconds")
    out["checks"]["actualIndexedVideo"]=bool(item.get("available")) and item.get("mediaType")=="video" and resolve_media_item_path(entrypoint.engine,item["id"])==video.resolve()
    tree=next(w for w in walk(dialog) if isinstance(w,ttk.Treeview))
    iid=tree.get_children()[0];x,y,r,b=bounds(tree);box=tree.bbox(iid,"#1")
    assert box,(iid,tree.get_children())
    click_at(x+box[0]+min(16,box[2]//2),y+box[1]+box[3]//2)
    out["checks"]["actualSelectedVideo"]=tree.selection()==(iid,)
    for widget in walk(dialog):
        if not widget.winfo_viewable():continue
        if isinstance(widget,(tk.Button,ttk.Button,tk.Scale,ttk.Scale,ttk.Combobox,ttk.Entry,tk.Label,ttk.Label,tk.Canvas,ttk.Treeview,tk.Text)):
            out["controls"].append(dict(name=name(widget),className=widget.winfo_class(),bounds=bounds(widget),physical=on_screen(widget),fullHit=full_hit(widget),state=str(widget.cget("state")) if "state" in widget.keys() else ""))
    labels=[r["name"] for r in out["controls"] if r["className"] in ("Button","TButton")]
    out["PlaybackCapability"]={"nativeTransportImplemented":False,"visibleActionLabels":labels,"seekSliderCount":sum(r["className"] in ("Scale","TScale") for r in out["controls"]),
        "playPause":"NOT_PRESENT","timelineSeek":"NOT_PRESENT","volume":"NOT_PRESENT","fullscreen":"NOT_PRESENT","status":"FEATURE_GAP_NOT_IMPLEMENTED",
        "actualExternalPlayVerification":"NOT_CLAIMED"}
    shot("01-native-library-with-synthetic-video")
    btn=next(w for w in walk(dialog) if isinstance(w,tk.Button) and name(w)=="打开文件")
    out["checks"]["existingOpenFilePhysicallyReachable"]=full_hit(btn)
    launch_modal_monitor()
    if args.mode=="actual":
        # Actual launcher and actual result, only for our own silent file.
        # Preserve executable/argv, capture stdout/stderr for evidence.
        def observed_popen(command,*a,**kw):
            if isinstance(command,list) and len(command)==2 and command[0]=="xdg-open" and Path(command[1]).resolve()==video.resolve():
                kw.update(stdout=subprocess.PIPE,stderr=subprocess.PIPE)
                process=real_popen(command,*a,**kw)
                owned_launchers.append(process)
                out["osHandoff"].append({"argv":[command[0],video.name],"pid":process.pid})
                return process
            return real_popen(command,*a,**kw)
        desktop_extras.subprocess.Popen=observed_popen
        try:
            click(btn)
            pump(1.4)
        finally:
            desktop_extras.subprocess.Popen=real_popen
        out["checks"]["nativeButtonIssuedRealOSLauncher"]=len(owned_launchers)==1
        for proc,rec in zip(owned_launchers,out["osHandoff"]):
            try:
                stdout,stderr=proc.communicate(timeout=4)
                rec.update(exitCode=proc.returncode,stdout=stdout.decode("utf-8","replace")[:1000].replace(str(base),"<isolated>"),
                           stderr=stderr.decode("utf-8","replace")[:1000].replace(str(base),"<isolated>"))
            except subprocess.TimeoutExpired:
                rec["exitCode"]=None
                rec["status"]="OS launcher still running; playback not claimed"
                proc.terminate()
                try:proc.communicate(timeout=2)
                except subprocess.TimeoutExpired:proc.kill();proc.communicate()
        pump(1.2)
        code=out["osHandoff"][0].get("exitCode") if owned_launchers else None
        out["checks"]["actualNonzeroFeedback"]=len(out["modals"])==1 and modal_ok(out["modals"][0],code) if isinstance(code,int) and code!=0 else not out["modals"]
        out["checks"]["actualFeedbackNoNativePlaybackClaim"]=all("播放成功" not in r["text"] for r in out["modals"])
        shot("02-after-actual-os-handoff")
    else:
        def do_case(label,handle,expected,action=None,wait=.45):
            count=len(out["modals"]);calls=[]
            queue=[handle]
            desktop_extras._open_path=fixture_launch(queue,calls)
            (action or (lambda:click(btn)))()
            pump(wait)
            got=out["modals"][count:]
            record={"case":label,"calls":calls,"modals":got,"receipt":handle.record() if isinstance(handle,FixtureHandle) else None}
            out["fixtureCases"].append(record)
            out["checks"][label]=len(calls)==1 and not queue and (
                len(got)==0 if expected is None else len(got)==1 and modal_ok(got[0],expected if isinstance(expected,int) else None))
            return got
        zero=FixtureHandle(0)
        do_case("fixtureExit0NoPrompt",zero,None)
        out["checks"]["fixtureExit0WasObserved"]=bool(zero.poll_times)
        do_case("fixtureExit7ActualPrompt",FixtureHandle(7),7)
        do_case("fixtureSyncLaunchErrorSanitized",OSError("private-marker /private/not-shared"),"exception")
        do_case("fixtureNoReceiptNoPrompt",None,None)
        do_case("fixtureUncertainPollNoClaim",FixtureHandle(None,uncertain=True),None)
        # Delay permits real event-loop work before the error receipt.
        before=len(out["modals"]);calls=[];delayed=FixtureHandle(12,.40)
        desktop_extras._open_path=fixture_launch([delayed],calls)
        beats=[]
        app.after(110,lambda:beats.append(time.monotonic()))
        click(btn)
        delta=beats[0]-delayed.started if beats else None
        out["checks"]["fixtureDelayedLaunchNonblocking"]=delta is not None and 0<=delta<.40 and len(out["modals"])==before
        pump(.55)
        got=out["modals"][before:]
        out["checks"]["fixtureDelayedNonzeroPrompt"]=len(calls)==1 and len(got)==1 and modal_ok(got[0],12)
        out["fixtureCases"].append({"case":"delayed","receipt":delayed.record(),"calls":calls,"modals":got,"uiHeartbeatAfterLaunchMs":round(delta*1000,1) if delta is not None else None})
        # Bounded observation: a receipt well after 2.5s does not generate
        # a stale handoff failure for a process that may already have played.
        late=FixtureHandle(17,3.10);before=len(out["modals"]);calls=[]
        desktop_extras._open_path=fixture_launch([late],calls);click(btn);pump(2.65)
        n=len(late.poll_times);pump(.65)
        out["checks"]["fixtureFiniteObservationNoLatePrompt"]=n>0 and len(late.poll_times)==n and len(out["modals"])==before and len(calls)==1 and late.poll_times[-1]-late.started<2.65
        out["fixtureCases"].append({"case":"late","receipt":late.record(),"calls":calls})
        # Two explicit requests in a burst remain two (existing behavior),
        # but only the latest observation may generate a modal.
        first,second=FixtureHandle(41,.60),FixtureHandle(42,.35);calls=[];before=len(out["modals"])
        desktop_extras._open_path=fixture_launch([first,second],calls)
        click(btn);click(btn);old_polls=len(first.poll_times);pump(.75)
        got=out["modals"][before:]
        out["checks"]["fixtureRepeatedLatestPromptOnly"]=len(calls)==2 and len(first.poll_times)==old_polls and len(got)==1 and modal_ok(got[0],42)
        out["fixtureCases"].append({"case":"repeat","first":first.record(),"second":second.record(),"calls":calls,"modals":got})
        # Existing row activation and Locate File still target the identical
        # selected fixture. Only Open File gets the new observation.
        def row_enter():
            tree.focus_force();pump();kbd.press("Return");pump(.15)
        do_case("fixtureRowEnterPrompt",FixtureHandle(21),21,action=row_enter)
        locate=next(w for w in walk(dialog) if isinstance(w,tk.Button) and name(w)=="定位文件")
        reveal_handle=FixtureHandle(22);calls=[];before=len(out["modals"])
        desktop_extras._open_path=fixture_launch([reveal_handle],calls);click(locate);pump(.4)
        out["checks"]["fixtureLocateFileUnchanged"]=len(calls)==1 and calls[0]["selectFile"] and not reveal_handle.poll_times and len(out["modals"])==before
        out["fixtureCases"].append({"case":"locate","receipt":reveal_handle.record(),"calls":calls})
        close_handle=FixtureHandle(23,.65);before=len(out["modals"]);calls=[]
        desktop_extras._open_path=fixture_launch([close_handle],calls);click(btn)
        dialog.focus_force();pump();kbd.press("Escape");pump(.16)
        n=len(close_handle.poll_times);pump(.80)
        out["checks"]["fixtureClosureCancelsObservation"]=not dialog.winfo_exists() and len(out["modals"])==before and n==len(close_handle.poll_times) and len(calls)==1
        out["fixtureCases"].append({"case":"close","receipt":close_handle.record(),"calls":calls})
        # Reopen actual library and destroy its owned top-level directly,
        # exercising the Destroy hook independently of WM_DELETE.
        reveal(app,app._media_library_button);click(app._media_library_button)
        dialog=app._media_library_window
        btn=next(w for w in walk(dialog) if isinstance(w,tk.Button) and name(w)=="打开文件")
        tree=next(w for w in walk(dialog) if isinstance(w,ttk.Treeview))
        assert tree.get_children()
        tree.focus_force();pump()
        stale=FixtureHandle(24,.65);before=len(out["modals"]);calls=[]
        desktop_extras._open_path=fixture_launch([stale],calls)
        click(btn);dialog.destroy();pump(.16);n=len(stale.poll_times);pump(.80)
        out["checks"]["fixtureDestroyCancelsObservation"]=not dialog.winfo_exists() and len(out["modals"])==before and len(stale.poll_times)==n and len(calls)==1
        out["fixtureCases"].append({"case":"destroy","receipt":stale.record(),"calls":calls})
        desktop_extras._open_path=original_open
        reveal(app,app._media_library_button);click(app._media_library_button)
        dialog=app._media_library_window;pump()
        out["checks"]["fixtureReopenNoOrphanPrompt"]=bool(dialog.winfo_viewable()) and len(out["modals"])==before
        shot("02-reopened-after-fixture-tests")

    out["checks"]["syntheticFileUnchanged"]=hashlib.sha256(video.read_bytes()).hexdigest()==digest
    out["checks"]["noNativePlayerWindowOnHandoff"]=not any(isinstance(w,tk.Toplevel) and w.winfo_viewable() and w is not dialog for w in app.winfo_children())
    dialog.focus_force();pump();kbd.press("Escape");pump(.16)
    out["checks"]["libraryEscapeCloses"]=not dialog.winfo_exists()
    out["checks"]["libraryReturnsVisibleFocus"]=app.focus_get() is not None and bool(app.focus_get().winfo_viewable())
    shot("03-return-to-native-shell")
    if args.mode=="fixture":
        # Pure platform-adapter checks. No OS launch other than the explicit
        # actual-mode Linux exercise is claimed or executed.
        from unittest.mock import patch
        token=object()
        outcomes=[]
        for platform,commands in (("linux",(["xdg-open",str(video)],["xdg-open",str(video.parent)])),
                                  ("darwin",(["open",str(video)],["open",str(video.parent)]))):
            with patch.object(desktop_extras.sys,"platform",platform),patch.object(desktop_extras.subprocess,"Popen",return_value=token) as launch:
                value1=original_open(video)
                value2=original_open(video,select_file=True)
                outcomes.append(value1 is token and value2 is token and [c.args[0] for c in launch.call_args_list]==list(commands))
        with patch.object(desktop_extras.sys,"platform","win32"),patch.object(desktop_extras.os,"startfile",create=True) as start,patch.object(desktop_extras.subprocess,"Popen",return_value=token) as launch:
            direct=original_open(video)
            reveal_receipt=original_open(video,select_file=True)
            outcomes.append(direct is None and reveal_receipt is token and start.call_count==1 and start.call_args.args==(str(video),) and launch.call_count==1 and launch.call_args.args[0]==["explorer","/select,",str(video)])
        out["checks"]["fixtureLinuxDarwinWindowsAdapterCallsUnchanged"]=all(outcomes)
finally:
    desktop_extras.subprocess.Popen=real_popen
    desktop_extras._open_path=original_open
    if modal_after is not None:
        try:app.after_cancel(modal_after)
        except tk.TclError:pass
    out["errors"]=errors
    (args.out/"audit.json").write_text(json.dumps(out,ensure_ascii=False,indent=2))
    kbd.close();app.destroy();temp.cleanup()
print(out["checks"],out["osHandoff"],flush=True)
if errors or not all(out["checks"].values()):raise AssertionError({"failed":[k for k,v in out["checks"].items() if not v],"errors":errors})
