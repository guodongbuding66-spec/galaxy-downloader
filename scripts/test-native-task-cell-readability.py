"""R124 test-only real native Task Center truncated-cell disclosure audit.

Baseline and candidate use the same visible-field assertions. Real Tk/XTest,
actual owned isolated history and actual native widgets; no real provider,
download, external open, network or user file. --stress 300 uses legal actual
disk history; --stress 1000 is synthetic display pressure only. These modes
measure a real UI, not a device or download-capacity claim.
"""
from __future__ import annotations
import argparse,hashlib,json,os,runpy,subprocess,sys,tempfile,time,traceback,unicodedata
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import tkinter as tk
from tkinter import ttk
import tkinter.font as tkfont
from PIL import ImageGrab

FIELDS=("source","task","recovery")
FILES=("task_center.py","desktop_ui.py","_desktop_ui_impl.py","desktop_design_tokens.py","desktop_manager.py",
       "desktop_hooks.py","desktop_task_identity.py","job_history.py","failure_policy.py","pause_resume_policy.py","job_queue.py")
QUERY_SECRET="OWNED-R124-QUERY-SECRET"
PAIR="owned-r124pair"

def fingerprint(root):
    c,t=subprocess.check_output(["git","-C",str(root),"rev-parse","HEAD","HEAD^{tree}"],text=True).splitlines()
    return {"commit":c,"tree":t,"clean":not subprocess.check_output(["git","-C",str(root),"status","--porcelain","--untracked-files=no"]),
            "sha256":{f:hashlib.sha256((root/"local-engine"/f).read_bytes()).hexdigest() for f in FILES}}

def safe_boundary(value,index):
    """Test explicit owned combining/variation/ZWJ/regional-pair fixtures."""
    if index==0 or index==len(value):return True
    left,right=value[index-1],value[index]
    if left=="\u200d" or right=="\u200d":return False
    if unicodedata.category(right).startswith("M") or 0xfe00<=ord(right)<=0xfe0f or 0x1f3fb<=ord(right)<=0x1f3ff:return False
    if 0x1f1e6<=ord(left)<=0x1f1ff and 0x1f1e6<=ord(right)<=0x1f1ff:
        i=index-1
        while i>=0 and 0x1f1e6<=ord(value[i])<=0x1f1ff:i-=1
        if (index-i-1)%2:return False
    return True

def honest_ellipsis(raw,shown):
    if shown==raw:return False
    # A legitimate input may already contain U+2026. A generated marker
    # must still correspond to an actual removed nonempty middle at safe
    # exact original cluster boundaries; do not mistake a literal for it.
    for offset,char in enumerate(shown):
        if char!="…":continue
        left,right=shown[:offset],shown[offset+1:]
        if (raw.startswith(left) and raw.endswith(right) and len(left)+len(right)<len(raw)
                and safe_boundary(raw,len(left)) and safe_boundary(raw,len(raw)-len(right))):
            return True
    return False

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--source",required=True,type=Path);p.add_argument("--expect-commit",required=True);p.add_argument("--expect-tree",required=True)
    p.add_argument("--out",required=True,type=Path);p.add_argument("--geometry",required=True);p.add_argument("--tk-scale",required=True,type=float);p.add_argument("--theme",required=True,choices=("light","dark"))
    p.add_argument("--min-rows",type=int,default=2);p.add_argument("--require-three-overflows",action="store_true");p.add_argument("--baseline-report",type=Path);p.add_argument("--stress",type=int,choices=(300,1000))
    p.add_argument("--small-geometry",help="Native configure on same physical display; optional roundtrip target, not simulated screen")
    a=p.parse_args();source=a.source.resolve();out=a.out.resolve();out.mkdir(parents=True,exist_ok=False)
    before=fingerprint(source);assert (before["commit"],before["tree"],before["clean"])==(a.expect_commit,a.expect_tree,True)
    sys.path[:0]=[str(source/"scripts"),str(source/"local-engine")]
    from native_test_runtime import isolated_runtime
    report={"scope":__doc__,"source_before":before,"requestedGeometry":a.geometry,"stress":a.stress,"theme":a.theme,"checks":{},"observations":{},"errors":[],"unexpectedActions":[],"screens":[],"timings":[]}
    checks=report["checks"];obs=report["observations"];errors=report["errors"];forbidden_actions=report["unexpectedActions"];heartbeats=[]
    def check(name,value):checks[name]=bool(value);print("PASS" if value else "FAIL",name,flush=True)
    def forbid(*args,**kw):forbidden_actions.append("unexpected execution/network/open");raise AssertionError("R124 read-only UI only")
    with tempfile.TemporaryDirectory(prefix="r124-owned-cell-audit-") as temp:
        base=Path(temp);os.environ.update(isolated_runtime(base/"runtime"))
        for k,v in (("HOME","home"),("XDG_CONFIG_HOME","config"),("XDG_CACHE_HOME","cache"),("XDG_DATA_HOME","data"),("XDG_STATE_HOME","state"),("TMPDIR","tmp")):
            folder=base/v;folder.mkdir(exist_ok=True);os.environ[k]=str(folder)
        os.environ.update(HTTP_PROXY="http://127.0.0.1:9",HTTPS_PROXY="http://127.0.0.1:9",ALL_PROXY="http://127.0.0.1:9",NO_PROXY="127.0.0.1,localhost",http_proxy="http://127.0.0.1:9",https_proxy="http://127.0.0.1:9",all_proxy="http://127.0.0.1:9",no_proxy="127.0.0.1,localhost")
        os.environ.setdefault("GALAXY_LOCAL_BRIDGE_PORT","19824")
        from desktop_appearance import save_mode
        save_mode(a.theme);orig_tk=tk.Tk.__init__
        def scaled(widget,*args,**kwargs):orig_tk(widget,*args,**kwargs);widget.tk.call("tk","scaling",a.tk_scale)
        tk.Tk.__init__=scaled
        import entrypoint,task_center,job_history,desktop_manager
        from desktop_hooks import show_desktop_presenter
        from desktop_design_tokens import THEME_MODE,font
        from workspace_policy import save_workspace_preferences
        from job_scheduler import media_worker_slot_busy
        assert THEME_MODE==a.theme and Path(task_center.__file__).resolve().is_relative_to(source)
        h=runpy.run_path(str(source/"scripts/test-native-media-cleanup-batch-ui.py"))
        pointer=h["Pointer"]();desc=h["descendants"];bounds=h["bounds"];visible=h["fully_visible"]
        app=dialog=None;live=[True]
        def settle(seconds=.10):
            end=time.monotonic()+seconds
            while time.monotonic()<end:app.update();time.sleep(.004)
        def wait(pred,seconds=3.):
            end=time.monotonic()+seconds
            while time.monotonic()<end:
                app.update();time.sleep(.005)
                if pred():return True
            return bool(pred())
        def shot(tag):
            app.update_idletasks();name=tag+".png";ImageGrab.grab(xdisplay=os.environ["DISPLAY"]).save(out/name);report["screens"].append(name)
        def move(x,y):
            assert 0<=x<sw and 0<=y<sh,(x,y,sw,sh)
            pointer.xtst.XTestFakeMotionEvent(pointer.d,-1,int(x),int(y),0);pointer.x11.XSync(pointer.d,0)
        def point(x,y,button=1,count=1,delay=.08):
            move(x,y)
            for _ in range(count):
                pointer.xtst.XTestFakeButtonEvent(pointer.d,button,1,0);pointer.xtst.XTestFakeButtonEvent(pointer.d,button,0,0)
            pointer.x11.XSync(pointer.d,0)
            if delay:settle(delay)
        def chord(mods,key,delay=.06):
            nums=[pointer.x11.XKeysymToKeycode(pointer.d,pointer.x11.XStringToKeysym(m.encode("ascii"))) for m in mods]
            for n in nums:pointer.xtst.XTestFakeKeyEvent(pointer.d,n,1,0)
            pointer.key(key)
            for n in reversed(nums):pointer.xtst.XTestFakeKeyEvent(pointer.d,n,0,0)
            pointer.x11.XSync(pointer.d,0)
            if delay:settle(delay)
        def physically_visible(w,top=None):
            l,t,r,b=bounds(w)
            return bool(w.winfo_viewable() and 0<=l<r<=sw and 0<=t<b<=sh and visible(w,top or w.winfo_toplevel()))
        def heartbeat():
            if live[0]:heartbeats.append(time.perf_counter());app.after(10,heartbeat)
        try:
            engine=entrypoint.engine
            with patch.object(engine.EngineWindow,"_run_job",forbid):app=engine.EngineWindow(None)
            app._run_job=forbid;app.start_job=forbid;app.submit_bridge_job=forbid;app._submit_history_retry_job=forbid;app._submit_media_job=forbid
            app.resume_job=forbid;app.discard_resume_job=forbid;app.pause_active_job=forbid
            task_center.perform_local_task_action=forbid;task_center.extras._open_path=forbid
            app.report_callback_exception=lambda *exc:errors.append(str(exc[1]));app.tk.createcommand("bgerror",lambda msg:errors.append(str(msg)))
            sw,sh=app.winfo_screenwidth(),app.winfo_screenheight()
            report["physicalScreen"]=[sw,sh];report["actualTkScale"]=float(app.tk.call("tk","scaling"))
            app.geometry(f"{min(sw-30,900)}x{min(sh-80,650)}+5+5");settle(.10)
            specs=[
                ("pair-a",PAIR+" same prefix Ａ产品规格 " + "Mixed demo words "*5 + "PAIRTAILALPHA", "owned-r124pair-alpha-with-exact-tail.invalid","HTTP Error 503: Service Unavailable"),
                ("pair-b",PAIR+" same prefix Ａ产品规格 " + "Mixed demo words "*5 + "PAIRTAILBETA", "owned-r124pair-beta-with-exact-tail.invalid","HTTP Error 503: Service Unavailable"),
                ("marks","Cafe\u0301 👩\u200d💻 🇨🇳 Ａ 🌿 Owned combining accents and fullwidth QA TAILMARKS","xn--fiqs8s-owned-r124.invalid","HTTP Error 429: Too Many Requests"),
                ("cookie","Owned browser error TAILCOOKIE","cookie-r124.invalid","failed to decrypt browser cookie database"),
                ("auth","Owned auth error TAILAUTH","auth-r124.invalid","Login required"),
                ("short","Owned TAILSHORT","x.io","HTTP Error 503: Service Unavailable"),
                ("empty","Owned missing source TAILEMPTY","", "HTTP Error 503: Service Unavailable"),
            ]
            def raw_record(ident,title,host,detail,state="failed"):
                url=f"https://{host}/owned?private={QUERY_SECRET}" if host else ""
                return {"id":"r124-"+ident,"state":state,"fileName":title,"label":title,"sourceUrl":url,"videoQuality":"1080p",
                        "finishedAt":"2026-12-27T00:00:00Z","detail":detail,"retryPayload":{"sourceUrl":url,"includeAudio":False,"browser":"none"} if url else {}}
            records=[raw_record(*spec) for spec in specs]
            target=a.stress or 21
            for i in range(target-len(records)):
                records.append(raw_record(f"filler-{i:04}",f"Owned R124 common filler long title {i:04} abcdefghijklmnop TAIL{i:04}",
                    f"owned-r124-filler-{i:04}.invalid","Owned synthetic metadata only",state="completed"))
            cleaned=[job_history._clean_item(engine,r) for r in records];assert all(cleaned)
            save_workspace_preferences(engine,{"historyEnabled":True,"historyLimit":300})
            if a.stress==1000:
                # Only this load boundary differs; real Tk and all row projection
                # and actual layout/keyboard/scroll code remain production.
                task_center.load_history=lambda *_:list(cleaned)
                report["stressScope"]="1000 synthetic display pressure, bypasses durable history retention"
            else:
                job_history._write_history(engine,cleaned);loaded=job_history.load_history(engine)
                assert [r["id"] for r in loaded]==[r["id"] for r in cleaned]
                report["stressScope"]="actual isolated persisted history (300 legal limit)" if a.stress else "actual isolated persisted history"
            if not a.stress:
                # Controlled local recovery snapshot consumed by real _resume_rows;
                # no resumed data/actual provider or real job submission.
                resume=[{"id":"r124-resume-owned","state":"interrupted","label":"Owned native recovery TAILRESUME",
                         "sourceHost":"resume-source-r124.invalid","videoQuality":"best","progress":42,"resumeMode":"restart"}]
                app.get_resume_state_snapshot=lambda:(resume,False)
                # Pure display-only controlled queue snapshot, using actual
                # native _queued_rows projection. Never put these objects
                # into the real scheduler or pending_jobs.
                codes={"q-owned-a":"Q-01234567","q-owned-b":"Q-89ABCDEF"}
                fixture_queue=SimpleNamespace(queue_paused=True,_galaxy_queue_active_codes=codes,_galaxy_queue_seen_codes=codes,
                    pending_jobs=[SimpleNamespace(job_id=ident,label="Owned R124 same queued filename with long suffix",
                     source_host="owned-queue-r124.invalid",job=SimpleNamespace(source_url=f"https://owned-queue-r124.invalid/fixture/{ident}?private="+QUERY_SECRET,video_quality="best"))
                     for ident in codes])
                raw_queued_rows=task_center._queued_rows
                fixture_queued=raw_queued_rows(fixture_queue);assert len(fixture_queued)==2
                task_center._queued_rows=lambda window:raw_queued_rows(window)+list(fixture_queued) if window is app else raw_queued_rows(window)
                report["queueCodeFixture"]="controlled row projection only; no real scheduler admission"
            check("all_owned_sources_sanitized_before_ui",QUERY_SECRET not in json.dumps(cleaned,ensure_ascii=False))
            with patch("socket.getaddrinfo",side_effect=forbid),patch("socket.create_connection",side_effect=forbid):
                opening=time.perf_counter();show_desktop_presenter(app,"history");dialog=app._task_center_window;dialog.geometry(a.geometry+"+5+5")
                app.update_idletasks();app.update();report["initialOpenNativeMs"]=(time.perf_counter()-opening)*1000
                settle(.5);report["initialOpenToStableWithSettleMs"]=(time.perf_counter()-opening)*1000
                tree=next(w for w in desc(dialog) if isinstance(w,ttk.Treeview))
                detail=next(w for w in desc(dialog) if isinstance(w,tk.Text))
                search=next(w for w in desc(dialog) if isinstance(w,tk.Entry) and not isinstance(w,ttk.Combobox))
                buttons=[w for w in desc(dialog) if isinstance(w,tk.Button)];assert len(buttons)==14
                style=ttk.Style(dialog);tree_style=str(tree.cget("style"));body_font=style.lookup(tree_style,"font") or "TkDefaultFont"
                metrics=tkfont.Font(master=dialog,font=body_font)
                columns=tuple(tree["columns"]);assert columns==("state","source","quality","when","task","recovery")
                try:item_layout=str(style.layout(tree_style+".Item"))
                except tk.TclError:item_layout="not exposed by theme"
                report["font"]={"font":str(body_font),"actual":metrics.actual(),"linespace":metrics.metrics("linespace"),
                    "stylePadding":str(style.lookup(tree_style,"padding")),"itemLayout":item_layout}
                report["actualDialog"]=bounds(dialog)
                check("physical_window_entirely_visible",0<=bounds(dialog)[0]<bounds(dialog)[2]<=sw and 0<=bounds(dialog)[1]<bounds(dialog)[3]<=sh)
                app.after(10,heartbeat)
                def rows():
                    query=search.get().strip().lower()
                    all_rows=task_center._task_rows(app,engine)
                    code_matches=task_center._queue_code_match_count(all_rows,query,getattr(app,"_galaxy_queue_retired_codes",()))
                    return [r for r in all_rows if task_center._matches_filter(r,"",query,exact_queue_code=code_matches==1)] if code_matches<=1 else []
                def mapping():
                    actual=list(tree.get_children());model=rows()
                    assert len(actual)==len(model),(len(actual),len(model),search.get())
                    return dict(zip(actual,model))
                def row_key(r):return task_center._row_identity(r)
                def selected_key():
                    got=list(tree.selection());m=mapping()
                    return row_key(m[got[0]]) if len(got)==1 and got[0] in m else None
                def set_query(value):
                    l,t,r,b=bounds(search);assert physically_visible(search,dialog)
                    point((l+r)//2,(t+b)//2);chord([],"Home");chord(["Shift_L"],"End");chord([],"BackSpace")
                    if value:
                        app.clipboard_clear();app.clipboard_append(value);app.update_idletasks();chord(["Control_L"],"v")
                    assert search.get()==value,(search.get(),value)
                    settle(.15)
                def raw_cell(row,col):return str(task_center._tree_values(row)[columns.index(col)])
                def find_id(ident):
                    m=mapping();found=[iid for iid,r in m.items() if (r.get("item") or {}).get("id")==ident or r.get("jobId")==ident]
                    assert len(found)==1,(ident,found);return found[0]
                def choose(ident):
                    iid=find_id(ident);tree.see(iid);settle(.11)
                    # Re-resolve after actual refresh; native x/y is not identity.
                    iid=find_id(ident);box=tree.bbox(iid,"state");assert box,(ident,tree.yview())
                    x,y,w,h=box;px=tree.winfo_rootx()+x+min(w//2,12);py=tree.winfo_rooty()+y+h//2
                    assert 0<=y and y+h<=tree.winfo_height() and 0<=px<sw and 0<=py<sh and tree.identify_row(y+h//2)==iid and app.winfo_containing(px,py) is tree
                    point(px,py);iid2=find_id(ident)
                    assert tree.selection()==(iid2,) and tree.focus()==iid2,(ident,tree.selection(),tree.focus(),iid2)
                    row=mapping()[iid2];assert selected_key()==row_key(row)
                    return iid2,row
                def data_geometry():
                    rr=[]
                    for iid in tree.get_children():
                        b=tree.bbox(iid,"state")
                        if not b:continue
                        x,y,w,h=b;px=tree.winfo_rootx()+x+min(w//2,12);py=tree.winfo_rooty()+y+h//2
                        normal=int(style.lookup(tree_style,"rowheight") or h)
                        full=0<=y and y+h<=tree.winfo_height() and h>=normal and h>=metrics.metrics("linespace") and 0<=px<sw and 0<=py<sh and app.winfo_containing(px,py) is tree and tree.identify_row(y+h//2)==iid
                        rr.append({"iid":iid,"bbox":list(b),"full":bool(full)})
                    enabled=[w for w in buttons if str(w.cget("state"))!="disabled"]
                    return {"dialog":bounds(dialog),"tree":bounds(tree),"detail":bounds(detail),"rows":rr,"xview":tree.xview(),"yview":tree.yview(),"selection":tree.selection(),"focus":str(dialog.focus_displayof()),
                            "actions":[{"label":str(w.cget("text")),"rect":bounds(w),"hit":physically_visible(w,dialog),"height":w.winfo_height(),"reqwidth":w.winfo_reqwidth(),"width":w.winfo_width()} for w in enabled],
                            "columns":{key:tree.column(key,"width") for key in columns}}
                def geometry_check(name,min_rows):
                    g=data_geometry();obs[name]=g
                    check(name+"_minimum_complete_rows",sum(r["full"] for r in g["rows"])>=min_rows)
                    check(name+"_enabled_actions_44_hit",all(x["hit"] and x["height"]>=44 and x["width"]>=x["reqwidth"] for x in g["actions"]))
                    if a.baseline_report:
                        b=json.loads(a.baseline_report.read_text()).get("observations",{}).get(name)
                        if b:
                            check(name+"_no_row_or_horizontal_regression",sum(r["full"] for r in g["rows"])>=sum(r["full"] for r in b["rows"])
                                  and g["xview"][1]-g["xview"][0]>=b["xview"][1]-b["xview"][0]-.002)
                    return g
                # Independent test-only native same-font geometry probe. It
                # is never mapped, has no padding and cannot obscure rows.
                # The product's projection/cluster/glyph helpers are not
                # called; actual Tcl measurements are retained in the report.
                width_probe=tk.Label(dialog,font=body_font,padx=0,pady=0,bd=0,
                                     highlightthickness=0,wraplength=0,takefocus=False)
                def native_width(text):
                    linespace=metrics.metrics("linespace")
                    samples=[]
                    # Tk color-font fallback can fluctuate between negative
                    # or huge advances and ordinary values even in one run.
                    for _ in range(3):
                        nominal=int(metrics.measure(text));width_probe.configure(text=text)
                        samples.append((nominal,int(width_probe.winfo_reqwidth()),int(width_probe.winfo_reqheight())))
                    stable=len(set(samples))==1
                    positive=all(n>0 and nw>0 for n,nw,nh in samples)
                    sensible=all(max(n,nw)<=max(64,len(text)*linespace*4) and
                                 max(1,linespace-2)<=nh<=linespace+8 and abs(n-nw)<=2 for n,nw,nh in samples)
                    reliable=bool(text and stable and positive and sensible)
                    return {"reliable":reliable,"samples":samples,"linespace":linespace,
                            "stable":stable,"positive":positive,"sensible":sensible,
                            "pixels":max(max(n,nw) for n,nw,nh in samples) if reliable else None}
                calibration=native_width("M")
                check("independent_same_font_native_probe_calibrated",calibration["reliable"])
                obs["nativeMeasureCalibration"]=calibration
                native_anomalies=[]
                def cell(iid,row,col):
                    raw=raw_cell(row,col);shown=str(tree.set(iid,col));box=tree.bbox(iid,col)
                    width=int(tree.column(col,"width"));bwidth=int(box[2]) if box else width;budget=bwidth-16
                    raw_metric=native_width(raw);shown_metric=native_width(shown)
                    raw_px=raw_metric["samples"][0][0];shown_px=shown_metric["samples"][0][0]
                    overflow=raw_metric["reliable"] and raw_metric["pixels"]>bwidth
                    fits=raw_metric["reliable"] and raw_metric["pixels"]<=budget
                    # Do not convert a broken negative/unstable width into
                    # 'fits'. Unknown native geometry itself requires honest
                    # safe projection, with exact original still disclosed.
                    requires_projection=not fits
                    measured_inside=shown_metric["reliable"] and 0<shown_metric["pixels"]<=budget
                    if not raw_metric["reliable"]:native_anomalies.append({"iid":iid,"col":col,"raw":raw,"measurement":raw_metric})
                    explicit=honest_ellipsis(raw,shown)
                    actual=bool(box and 0<=box[0] and box[0]+box[2]<=tree.winfo_width() and 0<=box[1] and box[1]+box[3]<=tree.winfo_height())
                    return {"raw":raw,"shown":shown,"rawPx":raw_px,"shownPx":shown_px,"columnPx":width,"bbox":box,
                            "nativeRaw":raw_metric,"nativeShown":shown_metric,"safePixelBudget":budget,"requiresProjection":requires_projection,
                            "definiteOverflow":overflow,"definiteFit":fits,"explicitEllipsis":explicit,"fullyInViewport":actual,
                            "displayWithinCell":bool(measured_inside),"markerHonest":explicit if shown!=raw else True}
                def visible_text(w):
                    if not w.winfo_viewable():return ""
                    try:
                        if isinstance(w,tk.Text):return w.get("1.0","end-1c")
                        if isinstance(w,(tk.Entry,ttk.Entry)):return w.get()
                        if isinstance(w,(tk.Label,tk.Message,ttk.Label,tk.Button,ttk.Button)):
                            var=str(w.cget("textvariable") or "");return str(w.getvar(var)) if var else str(w.cget("text") or "")
                    except tk.TclError:return ""
                    return ""
                def snapshot_widgets():
                    return {str(w) for w in desc(app) if w.winfo_viewable()}
                def new_surface(old):
                    values=[];tops=[]
                    for w in desc(app):
                        if not w.winfo_viewable() or str(w) in old:continue
                        if isinstance(w,tk.Toplevel):tops.append(w)
                        text=visible_text(w)
                        if not text:continue
                        rect=bounds(w);inside=0<=rect[0]<rect[2]<=sw and 0<=rect[1]<rect[3]<=sh
                        if isinstance(w,(tk.Label,tk.Message,ttk.Label)):
                            inside=inside and w.winfo_width()>=w.winfo_reqwidth() and w.winfo_height()>=w.winfo_reqheight()
                        # Scrollable Text retains exact full text; actual
                        # full-copy/scroll reach tested explicitly below.
                        all_visible=inside and (not isinstance(w,tk.Text) or (w.yview()[0]<=.001 and w.yview()[1]>=.999))
                        values.append({"path":str(w),"type":type(w).__name__,"text":text,"rect":rect,"inside":bool(inside),"allVisible":bool(all_visible)})
                    return {"values":values,"tops":[{"path":str(t),"rect":bounds(t)} for t in tops]}
                def includes_surface(surface,expected,whole=False):
                    return any(expected in v["text"] and v["inside"] and (not whole or v["allVisible"]) for v in surface["values"])
                def center_cell(iid,col):
                    b=tree.bbox(iid,col)
                    if not b:return None
                    x,y,w,h=b
                    l=max(1,x);r=min(tree.winfo_width()-1,x+w)
                    if r-l<8 or not 0<=y<y+h<=tree.winfo_height():return None
                    px=tree.winfo_rootx()+(l+r)//2;py=tree.winfo_rooty()+y+h//2
                    if not(0<=px<sw and 0<=py<sh and app.winfo_containing(px,py) is tree and tree.identify_row(y+h//2)==iid):return None
                    return px,py
                def hover_probe(name,iid,col,expected):
                    # Move from true non-cell area, wait for actual delayed UI.
                    l,t,r,b=bounds(search);move((l+r)//2,(t+b)//2);settle(.35);old=snapshot_widgets()
                    pt=center_cell(iid,col)
                    if pt is None:
                        obs[name]={"unreachableCell":True};check(name+"_full_value_mouse_hover",False);return
                    focus=dialog.focus_displayof();move(*pt)
                    found=wait(lambda:includes_surface(new_surface(old),expected,whole=True),1.25);data=new_surface(old);obs[name]=data
                    check(name+"_full_value_mouse_hover",found)
                    check(name+"_hover_no_focus_steal",dialog.focus_displayof()==focus)
                    check(name+"_hover_no_secret",QUERY_SECRET not in json.dumps(data,ensure_ascii=False))
                    if col=="source":check(name+"_only_display_host_not_url",not any("https://" in v["text"] or QUERY_SECRET in v["text"] for v in data["values"]))
                    if found:
                        def intersects(x,y):
                            return max(x[0],y[0])<min(x[2],y[2]) and max(x[1],y[1])<min(x[3],y[3])
                        popup_rects=[v["rect"] for v in data["tops"]]
                        action_rects=[bounds(w) for w in buttons if w.winfo_ismapped()]
                        safe_position=bool(popup_rects) and all(
                            0<=rr[0]<rr[2]<=sw and 0<=rr[1]<rr[3]<=sh
                            and not(rr[0]<=pt[0]<rr[2] and rr[1]<=pt[1]<rr[3])
                            and all(not intersects(rr,action) for action in action_rects) for rr in popup_rects)
                        check(name+"_tooltip_inside_no_pointer_or_action_overlap",safe_position and app.winfo_containing(*pt) is tree)
                        settle(.82)
                        steady=new_surface(old)
                        check(name+"_tooltip_stable_through_unchanged_real_poll",includes_surface(steady,expected,whole=True)
                              and steady["tops"]==data["tops"] and dialog.focus_displayof()==focus)
                        obs[name+"_hoverGeometry"]={"tooltipRects":popup_rects,"pointer":pt,"actionRects":action_rects,
                                                       "stableTops":steady["tops"]}
                        shot(name+"-hover")
                        # An actual wheel gesture while pointer stays on the
                        # same cell must dismiss stale information, even if
                        # the currently filtered two rows already fit.
                        point(*pt,button=5,count=1,delay=.07)
                        immediate=new_surface(old)
                        check(name+"_tooltip_cancels_on_real_wheel",not includes_surface(immediate,expected))
                    move((l+r)//2,(t+b)//2);settle(.4);check(name+"_tooltip_closes_on_leave",not includes_surface(new_surface(old),expected))
                if a.stress:
                    # Actual legal/synthetic display performance, measurements
                    # deliberately exclude fixture generation and fixed sleeps.
                    m=mapping();check("stress_inventory_exact",len(m)==a.stress)
                    first_iid=next(iter(m));first=row_key(m[first_iid]);choose("r124-pair-a");g=geometry_check("stress_initial",a.min_rows)
                    original=(tree.selection(),tree.focus(),tuple(tree.get_children()),selected_key(),tree.yview())
                    # Observe native production calls, not merely duration.
                    # No stubbing result, no fake UI. The actual projection
                    # helper may be absent on the original pre-R124 baseline.
                    counts={"projectionCalls":0,"actualFontMeasureCalls":0,"actualCellPaintCalls":0}
                    inside=[0];old_projection=getattr(task_center,"_cell_display",None)
                    old_measure=tkfont.Font.measure;old_item=ttk.Treeview.item
                    def watch_projection(*args,**kwargs):
                        counts["projectionCalls"]+=1;inside[0]+=1
                        try:return old_projection(*args,**kwargs)
                        finally:inside[0]-=1
                    def watch_measure(self,*args,**kwargs):
                        if inside[0]:counts["actualFontMeasureCalls"]+=1
                        return old_measure(self,*args,**kwargs)
                    def watch_item(self,*args,**kwargs):
                        if self is tree and "values" in kwargs:counts["actualCellPaintCalls"]+=1
                        return old_item(self,*args,**kwargs)
                    if old_projection is not None:task_center._cell_display=watch_projection
                    tkfont.Font.measure=watch_measure;ttk.Treeview.item=watch_item
                    full_geometry=dialog.geometry().split("+",1)[0];width,height=map(int,full_geometry.split("x"))
                    shrink=a.small_geometry or f"{max(min(width,770),width-100)}x{height}"
                    for i in range(3):
                        for name,target_geom in (("narrow",shrink),("restore",full_geometry)):
                            # Exclude the preceding fixture/model mapping and
                            # opening work from the measured native event-loop gap.
                            settle(.14)
                            prior_beat=heartbeats[-1];before_counts=dict(counts)
                            before_tick=len(heartbeats);begin=time.perf_counter();dialog.geometry(target_geom+"+5+5")
                            app.update_idletasks();app.update();elapsed=(time.perf_counter()-begin)*1000
                            # Capture actual fresh loop beats BEFORE calling
                            # selected_key()/mapping() (these intentionally
                            # inspect the entire owned history).
                            settle(.20)
                            ticks=[prior_beat,*heartbeats[before_tick:]];gaps=[(q-p0)*1000 for p0,q in zip(ticks,ticks[1:])]
                            ordered=sorted(gaps);p95=ordered[min(len(ordered)-1,max(0,int(len(ordered)*.95)))] if ordered else None
                            row_id=selected_key()
                            report["timings"].append({"case":name,"round":i,"elapsedNativeConfigureMs":elapsed,"actualDialog":bounds(dialog),
                                "preResizeHeartbeatAgeMs":(begin-prior_beat)*1000,"measurementHeartbeatSamples":len(gaps),
                                "heartbeatGapsMs":gaps,"p95HeartbeatGapMs":p95,"maxObservedHeartbeatGapMs":max(gaps,default=None),"rows":len(tree.get_children()),
                                "nativeCallDelta":{k:counts[k]-before_counts[k] for k in counts}})
                            check(f"stress_{i}_{name}_identity_unchanged",row_id==original[3] and tree.selection()==original[0] and tree.focus()==original[1] and tuple(tree.get_children())==original[2])
                            settle(.1)
                    # Assert real new visible rows after explicit native
                    # scroll/navigation; no assumption that offscreen rows
                    # are readable simply because their raw getter is exact.
                    visible_probe=tk.Label(dialog,font=body_font,padx=0,pady=0,bd=0,
                                           highlightthickness=0,wraplength=0,takefocus=False)
                    def independent_width(text):
                        values=[]
                        for _ in range(3):
                            nominal=metrics.measure(text);visible_probe.configure(text=text)
                            values.append((nominal,visible_probe.winfo_reqwidth(),visible_probe.winfo_reqheight()))
                        line=metrics.metrics("linespace")
                        reliable=len(set(values))==1 and all(0<n and 0<w and abs(n-w)<=2 and
                             max(n,w)<=max(64,len(text)*line*4) and line-2<=h<=line+8 for n,w,h in values)
                        visible_probe.configure(text="")
                        return max(values[0][:2]) if reliable else None
                    def visible_projection_check(label):
                        model=mapping();audits=[]
                        for iid,row in model.items():
                            box=tree.bbox(iid,"state")
                            if not box or box[1]<0 or box[1]+box[3]>tree.winfo_height():continue
                            for col in FIELDS:
                                ev=cell(iid,row,col);width=independent_width(ev["raw"]);shown_width=independent_width(ev["shown"]);budget=ev["columnPx"]-16
                                fits=width is not None and 0<width<=budget
                                correct=ev["shown"]==ev["raw"] if fits else ev["explicitEllipsis"] and shown_width is not None and 0<shown_width<=budget
                                audits.append({"iid":iid,"col":col,"correct":correct,"shown":ev["shown"],"raw":ev["raw"],"budget":budget})
                        obs[label]=audits
                        check(label+"_actual_visible_cells_accurate",bool(audits) and all(v["correct"] for v in audits))
                    if old_projection is not None:
                        visible_projection_check("stress_after_cold_roundtrip")
                        # Actual wheel, same selection, then actual End/Home
                        # to newly visible first/last rows, exact raw identity.
                        prior=tree.selection();point(tree.winfo_rootx()+12,tree.winfo_rooty()+tree.winfo_height()//2,button=5,count=8)
                        check("stress_real_wheel_preserves_selected_iid",tree.selection()==prior)
                        visible_projection_check("stress_real_wheel_new_rows")
                        keys=tree.get_children()
                        chord([],"End")
                        check("stress_real_end_selects_exact_last",tree.selection()==(keys[-1],) and tree.focus()==keys[-1])
                        visible_projection_check("stress_real_end_last_rows")
                        chord([],"Home")
                        check("stress_real_home_selects_exact_first",tree.selection()==(keys[0],) and tree.focus()==keys[0])
                        visible_projection_check("stress_real_home_first_rows")
                        # A genuinely *new* width, then actual End before any
                        # settle/batch drain, immediately another width/Home,
                        # and a real query while a prior epoch is pending.
                        # No direct row/column setters or fabricated scroll.
                        cold_width=f"{width-140}x{height}"
                        choose("r124-pair-a")
                        settle(.15)
                        batch_records=[];profile_start={}
                        def observe_batch(frame,event,arg):
                            if frame.f_code.co_name=="project_offscreen" and frame.f_code.co_filename.endswith("task_center.py"):
                                if event=="call":profile_start[id(frame)]=(time.perf_counter(),counts["actualCellPaintCalls"])
                                elif event=="return" and id(frame) in profile_start:
                                    started,painted=profile_start.pop(id(frame))
                                    batch_records.append({"milliseconds":(time.perf_counter()-started)*1000,
                                                          "steps":frame.f_locals.get("steps",0),
                                                          "painted":counts["actualCellPaintCalls"]-painted})
                        sys.setprofile(observe_batch)
                        try:
                            counts_before=dict(counts);start_cold=time.perf_counter()
                            dialog.geometry(cold_width+"+5+5");app.update_idletasks();app.update()
                            immediate_delta={k:counts[k]-counts_before[k] for k in counts}
                            immediate_elapsed=(time.perf_counter()-start_cold)*1000
                            last_iid=tree.get_children()[-1]
                            tail_before=tuple(tree.item(last_iid,"values"))
                            # Process actual keyboard event without a timed
                            # settle; inspect real native visible cells now.
                            chord([],"End",delay=0);app.update()
                            check("stress_dirty_epoch_end_exact_selected",tree.selection()==(last_iid,) and tree.focus()==last_iid)
                            visible_projection_check("stress_dirty_epoch_immediate_end")
                            tail_after=tuple(tree.item(last_iid,"values"))
                            dialog.geometry(full_geometry+"+5+5");app.update_idletasks();app.update()
                            chord([],"Home",delay=0);app.update()
                            check("stress_rapid_restore_home_exact_selected",tree.selection()==(tree.get_children()[0],) and tree.focus()==tree.get_children()[0])
                            visible_projection_check("stress_rapid_restore_immediate_home")
                            # Another new narrow epoch before user changes
                            # filter. Actual mouse + Ctrl+V follows native
                            # query trace; retired numeric iids must not be
                            # overwritten by callbacks from the old epoch.
                            dialog.geometry(cold_width+"+5+5");app.update_idletasks();app.update()
                            l,t,r,b=bounds(search);point((l+r)//2,(t+b)//2,delay=0)
                            app.clipboard_clear();app.clipboard_append("pairtailalpha")
                            chord(["Control_L"],"v",delay=0);app.update()
                            check("stress_dirty_epoch_actual_filter_rebuild_exact",search.get()=="pairtailalpha"
                                  and len(mapping())==1 and next(iter(mapping().values()))["labelDetail"].endswith("PAIRTAILALPHA"))
                            settle(.32)
                            check("stress_retired_epoch_never_writes_reused_iid",len(mapping())==1
                                  and next(iter(mapping().values()))["labelDetail"].endswith("PAIRTAILALPHA"))
                            visible_projection_check("stress_filtered_reused_iid_safe")
                            set_query("");dialog.geometry(full_geometry+"+5+5");app.update_idletasks();app.update()
                            settle(.8)
                            # Audit every final row, including those never
                            # scrolled into view during the reflow.
                            model=mapping();all_count=0;bad=[]
                            raw_cache={}
                            def cached_width(value):
                                if value not in raw_cache:raw_cache[value]=independent_width(value)
                                return raw_cache[value]
                            for iid,row in model.items():
                                for col in FIELDS:
                                    raw=raw_cell(row,col);shown=str(tree.set(iid,col));budget=int(tree.column(col,"width"))-16
                                    rw=cached_width(raw);vw=cached_width(shown);fits=rw is not None and 0<rw<=budget
                                    correct=(raw==shown) if fits else honest_ellipsis(raw,shown) and vw is not None and 0<vw<=budget
                                    all_count+=1
                                    if not correct and len(bad)<8:bad.append({"iid":iid,"col":col,"raw":raw,"shown":shown,"budget":budget})
                            check("stress_final_every_old_offscreen_row_exact_or_honest",len(model)==a.stress and all_count==3*a.stress and not bad)
                            check("stress_cold_first_view_does_not_paint_entire_dataset",immediate_delta["actualCellPaintCalls"]<a.stress//2)
                            obs["dirtyEpochAndDrain"]={"coldWidth":cold_width,"immediateElapsedMs_withProfiler":immediate_elapsed,
                                "immediateNativeCalls":immediate_delta,"tailBeforeActualEnd":tail_before,"tailAfterActualEnd":tail_after,
                                "allFinalCells":all_count,"bad":bad,"batchRecords":batch_records}
                        finally:
                            sys.setprofile(None)
                        check("stress_real_bounded_offscreen_batches_exercised",bool(batch_records)
                              and all(0<=v["steps"]<=64 for v in batch_records))
                    settle(.25)
                    steady_before=dict(counts);steady_view=(tree.selection(),tree.focus(),tree.yview())
                    settle(1.65)  # at least two real 750ms ticks
                    steady_delta={k:counts[k]-steady_before[k] for k in counts}
                    obs["steadyRealTicks"]={"countsBefore":steady_before,"countsAfter":dict(counts),"delta":steady_delta,
                                           "sameView":steady_view==(tree.selection(),tree.focus(),tree.yview())}
                    check("stress_unchanged_real_poll_zero_projection_measure_paint",not any(steady_delta.values()) and obs["steadyRealTicks"]["sameView"])
                    if old_projection is not None:task_center._cell_display=old_projection
                    tkfont.Font.measure=old_measure;ttk.Treeview.item=old_item
                    shot("stress-actual")
                else:
                    geometry_check("initial-all",a.min_rows);shot("00-all-physical")
                    set_query(PAIR);assert len(mapping())==2
                    # Both same-prefix rows must really appear at once. The
                    # original data is exact though the baseline clips text.
                    iid_a,row_a=choose("r124-pair-a");g=geometry_check("initial-pair",min(a.min_rows,2));shot("01-pair-physical")
                    check("canonical_pair_row_a_exact",row_a["sourceHost"]=="owned-r124pair-alpha-with-exact-tail.invalid" and row_a["labelDetail"].endswith("PAIRTAILALPHA"))
                    content=detail.get("1.0","end-1c")
                    check("selected_raw_title_and_source_and_recovery_retained",all(v in content for v in (row_a["labelDetail"],row_a["sourceHost"],row_a["failureLabel"],row_a["advice"])) and QUERY_SECRET not in content)
                    # Reuse actual R123 safety first-view policy: do not undo
                    # its layout to expose long titles. Physical complete
                    # first/last glyph of the actual original advice required.
                    advice=row_a["failureLabel"]+"："+row_a["advice"];start=detail.search(advice,"1.0",stopindex="end",exact=True)
                    end=detail.index(f"{start}+{len(advice)-1}c") if start else ""
                    linefont=tkfont.Font(master=detail,font=detail.cget("font")).metrics("linespace")
                    boxes=[detail.bbox(i) if i else None for i in (start,end)]
                    inset=sum(int(detail.cget(k)) for k in ("borderwidth","highlightthickness","pady"))
                    check("original_recovery_advice_first_screen_complete",bool(start and all(b and b[3]>=linefont and inset<=b[1] and b[1]+b[3]<=detail.winfo_height()-inset for b in boxes) and detail.yview()[0]==0))
                    observed={}
                    for ident in ("r124-pair-a","r124-pair-b"):
                        iid,row=choose(ident)
                        observed[ident]={col:cell(iid,row,col) for col in FIELDS}
                        for col,evidence in observed[ident].items():
                            if evidence["requiresProjection"]:check(f"{ident}_{col}_explicit_measured_ellipsis",evidence["explicitEllipsis"] and evidence["displayWithinCell"])
                            elif evidence["definiteFit"]:check(f"{ident}_{col}_fits_original_exact",evidence["shown"]==evidence["raw"])
                            if evidence["shown"]!=evidence["raw"]:check(f"{ident}_{col}_honest_boundary",evidence["markerHonest"])
                        check(ident+"_exact_detail",row["labelDetail"] in detail.get("1.0","end-1c"))
                    obs["pairCells"]=observed
                    overflow_fields=[col for col in FIELDS if any(record[col]["definiteOverflow"] for record in observed.values())]
                    obs["actualOverflowFields"]=overflow_fields
                    if a.require_three_overflows:check("actual_fixture_has_overflow_all_three_fields",set(overflow_fields)==set(FIELDS))
                    else:check("actual_long_title_fixture_overflows", "task" in overflow_fields)
                    # Explicit keyboard query full tail; same visually similar
                    # rows must remain independently selectable by raw fields.
                    for suffix,ident in (("pairtailalpha","r124-pair-a"),("pairtailbeta","r124-pair-b")):
                        set_query(suffix);exact=len(mapping())==1
                        iid,row=choose(ident);check(ident+"_search_full_hidden_tail_exact",exact and row["labelDetail"].lower().endswith(suffix))
                    # Additional real data and categories use exact model;
                    # short/fitting strings cannot be gratuitously abbreviated.
                    # Test owned grapheme boundaries whenever clipping occurs.
                    extra={}
                    for suffix,ident in (("tailmarks","marks"),("tailcookie","cookie"),("tailauth","auth"),("tailshort","short"),("tailempty","empty"),("tailresume","resume-owned")):
                        set_query(suffix);iid,row=choose("r124-"+ident)
                        extra[ident]={col:cell(iid,row,col) for col in FIELDS}
                        check(ident+"_full_raw_detail",str(row.get("labelDetail") or row.get("label")) in detail.get("1.0","end-1c"))
                        for col,evidence in extra[ident].items():
                            if evidence["requiresProjection"]:check(f"{ident}_{col}_explicit_ellipsis",evidence["explicitEllipsis"] and evidence["displayWithinCell"])
                            elif evidence["definiteFit"]:check(f"{ident}_{col}_exact_unclipped",evidence["shown"]==evidence["raw"])
                            if evidence["shown"]!=evidence["raw"]:check(f"{ident}_{col}_grapheme_boundary",evidence["markerHonest"])
                    obs["extraCells"]=extra
                    check("short_safety_restart_label_unchanged",extra["resume-owned"]["recovery"]["shown"]=="重新开始" and extra["resume-owned"]["recovery"]["raw"]=="重新开始")
                    set_query("tailshort");short_iid,short_row=choose("r124-short")
                    short_ev=cell(short_iid,short_row,"source")
                    l,t,r,b=bounds(search);move((l+r)//2,(t+b)//2);settle(.20);prior_widgets=snapshot_widgets()
                    short_pt=center_cell(short_iid,"source");assert short_pt and short_ev["definiteFit"]
                    move(*short_pt);settle(.65)
                    short_popup=new_surface(prior_widgets)
                    check("fitting_exact_cell_has_no_unnecessary_hover_popup",not short_popup["tops"] and not short_popup["values"])
                    obs["shortFittingCellHover"]={"measurement":short_ev,"newSurface":short_popup}
                    # Explicit full collision code is allowed to drive
                    # exact search only as its original identity. A visible
                    # code fragment must never masquerade as a complete code.
                    code_audits=[]
                    for ident,code in codes.items():
                        set_query(code);iid,queued_row=choose(ident)
                        ev=cell(iid,queued_row,"task");content=detail.get("1.0","end-1c")
                        exact_raw=ev["raw"].startswith(code+" · ") and code in content and queued_row["queueSearchCode"]==code and len(mapping())==1
                        # Independent actual native measurement. Calibrate the
                        # un-mapped same-font probe, not an estimated glyph
                        # count. Bare code fitting is NOT code+ellipsis fitting.
                        qprobe=tk.Label(dialog,font=body_font,padx=0,pady=0,bd=0,highlightthickness=0,wraplength=0,takefocus=False)
                        def q_measure(text):
                            nominal=metrics.measure(text);qprobe.configure(text=text)
                            native=(qprobe.winfo_reqwidth(),qprobe.winfo_reqheight())
                            return {"nominal":nominal,"native":native,
                                    "reliable":bool(nominal>0 and native[0]>0 and abs(native[0]-nominal)<=2
                                        and metrics.metrics("linespace")<=native[1]<=metrics.metrics("linespace")+8)}
                        def q_projection(evidence):
                            text=evidence["shown"];raw=evidence["raw"]
                            values={x:q_measure(v) for x,v in (("code",code),("codeWithMark",code+"…"),
                                    ("raw",raw),("shown",text),("mark","…"),("sentinel","M"))}
                            limit=int(evidence["bbox"][2] if evidence["bbox"] else evidence["columnPx"])-16
                            reliable=all(v["reliable"] for v in values.values())
                            def fits(k):return values[k]["reliable"] and max(values[k]["nominal"],values[k]["native"][0])<=limit
                            raw_fits,code_fits,marked_fits=fits("raw"),fits("code"),fits("codeWithMark")
                            shown_fits=fits("shown")
                            title=raw.removeprefix(code+" · ")
                            if raw_fits:
                                visual=text==raw
                            elif marked_fits:
                                visual=text.startswith(code) and honest_ellipsis(raw,text)
                            else:
                                tail=text[1:] if text.startswith("…") else ""
                                visual=bool(tail and title.endswith(tail) and safe_boundary(title,len(title)-len(tail))
                                            and not text.startswith("Q-") and code not in text and honest_ellipsis(raw,text))
                            return {"codeFits":code_fits,"codeWithMarkFits":marked_fits,"rawFits":raw_fits,
                                    "codeOnlyBoundary":code_fits and not marked_fits and not raw_fits,
                                    "completeCodeMarkedProjection":marked_fits and not raw_fits,
                                    "positivePhysicalProjection":shown_fits,"limit":limit,"measures":values,
                                    "ok":reliable and shown_fits and visual}
                        initial_q=q_projection(ev)
                        check(ident+"_collision_code_raw_identity_exact",exact_raw)
                        check(ident+"_collision_code_display_never_partial",initial_q["ok"])
                        code_audits.append({"id":ident,"code":code,"cell":ev,"exactDetail":exact_raw,"initialMeasured":initial_q})
                        qprobe.destroy()
                        shot(ident+"-measured-code-boundary")
                    obs["controlledQueueCodes"]=code_audits
                    # This physical 200%-DPI profile previously measured the
                    # natural code-only gap (bare Q-A 150px/171px column, but
                    # Q+marker exceeds the 155px text budget). Assert that the
                    # real gap is actually exercised, not merely inferred for
                    # a device whose font metrics might differ.
                    if a.require_three_overflows:
                        check("actual_code_only_not_marked_code_boundary_exercised",
                              any(item["initialMeasured"]["codeOnlyBoundary"] for item in code_audits))
                    set_query(PAIR);iid,row=choose("r124-pair-a")
                    # Probe every truly clipped physical cell; baseline exposes
                    # no independent tooltip and must report red, not skip.
                    for col in FIELDS:
                        evidence=cell(iid,row,col)
                        if evidence["requiresProjection"]:
                            hover_probe("pair-a-"+col,iid,col,evidence["raw"])
                    # Keyboard complete-fields navigation must work, but
                    # do NOT prescribe an extra modal/menu. Re-use the existing
                    # read-only detail surface if it gains actual keyboard focus.
                    # If the product chooses a separate explicit native view,
                    # verify actual new surface and safe exact content instead.
                    iid,row=choose("r124-pair-a");selected_before=selected_key()
                    expected=(row["sourceHost"],row["labelDetail"],row["failureLabel"])
                    def full_existing_detail_by_keys(expected_values):
                        if dialog.focus_displayof() is not detail:return False,{}
                        content=detail.get("1.0","end-1c")
                        if not all(value in content for value in expected_values):return False,{"exact":False}
                        # Exact original raw text remains. Show every native
                        # display line covering each field through actual key
                        # scrolling (no Text.see/yview_moveto or forced focus).
                        requirements={};seen={};textfont=tkfont.Font(master=detail,font=detail.cget("font"))
                        padx=sum(int(detail.cget(k)) for k in ("borderwidth","highlightthickness","padx"))
                        pady=sum(int(detail.cget(k)) for k in ("borderwidth","highlightthickness","pady"))
                        for value in expected_values:
                            start=detail.search(value,"1.0",stopindex="end",exact=True)
                            n=sum(2 if ord(ch)>0xffff else 1 for ch in value)
                            end=detail.index(f"{start}+{n-1}c");cur=detail.index(f"{start} display linestart");lines=[]
                            for _ in range(160):
                                if detail.compare(cur,">",end):break
                                lines.append(cur);nxt=detail.index(f"{cur}+1 display lines display linestart")
                                if not detail.compare(nxt,">",cur):break
                                cur=nxt
                            requirements[value]=lines;seen[value]=set()
                        def observe():
                            for value,lines in requirements.items():
                                for line in lines:
                                    bbox=detail.dlineinfo(line)
                                    if bbox and bbox[3]>=textfont.metrics("linespace") and padx<=bbox[0] and bbox[0]+bbox[2]<=detail.winfo_width()-padx and pady<=bbox[1] and bbox[1]+bbox[3]<=detail.winfo_height()-pady:
                                        seen[value].add(line)
                        # Page navigation from actual current position; use
                        # unit scroll keys as secondary real native action if
                        # a theme doesn't implement PageDown scrolling.
                        observe();chord(["Control_L"],"Home");observe();view_steps=[detail.yview()]
                        for _ in range(80):
                            if all(set(lines)<=seen[value] for value,lines in requirements.items()):break
                            prior=detail.yview();chord([],"Next");observe();new=detail.yview();view_steps.append(new)
                            if new==prior:
                                chord([],"Down");observe();new=detail.yview();view_steps.append(new)
                                if new==prior:break
                        return all(bool(lines) and set(lines)<=seen[value] for value,lines in requirements.items()),{
                            "exact":True,"required":requirements,"physicalLinesSeen":{k:sorted(v) for k,v in seen.items()},"keyViewSteps":view_steps,"focus":str(dialog.focus_displayof())}
                    # Existing mixed-script/emoji fixture: a broken native
                    # width must not become a false exact-fit assertion.
                    # Verify real F2 access and exact copy even if the device
                    # cannot paint one original color-fallback glyph reliably.
                    set_query("tailmarks");marks_iid,marks_row=choose("r124-marks")
                    marks_ev=cell(marks_iid,marks_row,"task")
                    marks_key=selected_key();marks_raw=str(marks_row["labelDetail"])
                    marks_detail=detail.get("1.0","end-1c")
                    check("marks_original_exact_available_despite_native_measurement",
                          marks_raw in marks_detail and
                          (not marks_ev["requiresProjection"] or (marks_ev["explicitEllipsis"] and marks_ev["displayWithinCell"])))
                    chord([],"F2")
                    check("marks_F2_focus_same_existing_detail_and_id",dialog.focus_displayof() is detail and selected_key()==marks_key)
                    chord(["Control_L"],"Home");chord(["Control_L","Shift_L"],"End")
                    rr=detail.tag_ranges("sel");selected_text=detail.get(*rr) if len(rr)==2 else ""
                    chord(["Control_L"],"c")
                    try:copied=app.clipboard_get()
                    except tk.TclError:copied=""
                    check("marks_actual_exact_full_combining_emoji_copy",selected_text.rstrip("\n")==marks_detail.rstrip("\n")
                          and copied.rstrip("\n")==marks_detail.rstrip("\n") and marks_raw in copied and QUERY_SECRET not in copied
                          and detail.get("1.0","end-1c")==marks_detail)
                    shot("mixed-glyphs-F2-original-exact-copy")
                    for _ in range(20):
                        if dialog.focus_displayof() is tree:break
                        chord(["Shift_L"],"Tab",delay=.03)
                    check("marks_F2_returns_same_actual_selected_id",dialog.focus_displayof() is tree and selected_key()==marks_key)
                    obs["mixedGraphemeRawDisclosure"]={"measurement":marks_ev,"selected":selected_text,"copied":copied}
                    # Separately prove each same-title queue identity through
                    # the *actual* F2 read-only Text and existing Copy Source
                    # action. The two owned paths differ, but title/host match.
                    queue_disclosure=[]
                    for ident,code in codes.items():
                        set_query(code);iid,queued_row=choose(ident)
                        raw=raw_cell(queued_row,"task")
                        source_url="https://owned-queue-r124.invalid/fixture/"+ident
                        before_key=selected_key();other_codes=set(codes.values())-{code}
                        actual_before=detail.get("1.0","end-1c")
                        check(ident+"_exact_search_real_selected_content",len(mapping())==1 and
                              raw in actual_before and source_url in actual_before and
                              all(other not in actual_before for other in other_codes))
                        evidence=cell(iid,queued_row,"task")
                        if evidence["requiresProjection"] or evidence["shown"]!=evidence["raw"]:
                            hover_probe(ident+"-actual-full-code-title",iid,"task",raw)
                        # Click actual old task row again before explicit F2.
                        iid,queued_row=choose(ident);chord([],"F2")
                        full_ok,keyboard_geometry=full_existing_detail_by_keys([raw,source_url])
                        check(ident+"_actual_F2_complete_exact_code_title_and_source",full_ok and
                              dialog.focus_displayof() is detail and selected_key()==before_key)
                        shot(ident+"-F2-original")
                        content=detail.get("1.0","end-1c")
                        chord(["Control_L"],"Home");chord(["Control_L","Shift_L"],"End")
                        selected_ranges=detail.tag_ranges("sel")
                        selected=detail.get(*selected_ranges) if len(selected_ranges)==2 else ""
                        chord(["Control_L"],"c")
                        try:full_copy=app.clipboard_get()
                        except tk.TclError:full_copy=""
                        check(ident+"_actual_F2_full_exact_readonly_copy",selected.rstrip("\n")==content.rstrip("\n")
                              and full_copy.rstrip("\n")==content.rstrip("\n")
                              and raw in full_copy and source_url in full_copy and QUERY_SECRET not in full_copy
                              and all(other not in full_copy for other in other_codes)
                              and str(detail.cget("state"))=="disabled" and detail.get("1.0","end-1c")==content)
                        for _ in range(20):
                            if dialog.focus_displayof() is tree:break
                            chord(["Shift_L"],"Tab",delay=.03)
                        check(ident+"_actual_F2_return_same_selected_queue_id",dialog.focus_displayof() is tree and
                              selected_key()==before_key and tree.selection()==(iid,))
                        # Existing safe action, not a mock invocation and no
                        # scheduler admission. Different sanitized paths prove
                        # the same-title row did not silently target the other.
                        copy=next(w for w in buttons if str(w.cget("text"))=="复制来源")
                        reachable=physically_visible(copy,dialog) and str(copy.cget("state"))!="disabled"
                        check(ident+"_actual_existing_copy_action_enabled_hit",reachable)
                        if reachable:
                            l,t,r,b=bounds(copy);point((l+r)//2,(t+b)//2)
                            try:copied_source=app.clipboard_get()
                            except tk.TclError:copied_source=""
                        else:copied_source=""
                        check(ident+"_actual_copy_action_exact_selected_source",copied_source==source_url and selected_key()==before_key
                              and QUERY_SECRET not in copied_source)
                        queue_disclosure.append({"id":ident,"code":code,"originalRaw":raw,"keyboardGeometry":keyboard_geometry,
                                "selection":before_key,"fullCopy":full_copy,"copiedSource":copied_source})
                        shot(ident+"-exact-copy-source")
                    obs["actualQueueCodeDisclosures"]=queue_disclosure
                    # Restore the original history pair test precondition.
                    set_query(PAIR);iid,row=choose("r124-pair-a")
                    selected_before=selected_key()
                    expected=[str(row["sourceHost"]),str(row["labelDetail"]),str(row["failureLabel"])]
                    # Test both standard options if needed. Do not require
                    # both when only one is intentionally implemented.
                    keyboard_result=[]
                    for combo in (("F2",[]),("F10",["Shift_L"])):
                        iid,row=choose("r124-pair-a");old=snapshot_widgets();focus_before=dialog.focus_displayof()
                        chord(combo[1],combo[0]);settle(.16)
                        # Native context menu is optional. If one exists,
                        # discover original visible complete-information label
                        # and activate by actual XTest click, never Menu.invoke.
                        menus=[w for w in desc(app) if isinstance(w,tk.Menu) and w.winfo_viewable()];menu_data=[]
                        for menu in menus:
                            count=menu.index("end")
                            if count is None:continue
                            for index in range(count+1):
                                if menu.type(index) not in ("command","cascade"):continue
                                label=str(menu.entrycget(index,"label"))
                                if "完整" in label or "详情" in label:
                                    menu_data.append({"menu":str(menu),"index":index,"label":label})
                                    x0,y0=menu.winfo_rootx(),menu.winfo_rooty();y=int(menu.yposition(index))
                                    bottom=int(menu.yposition(index+1)) if index<count else menu.winfo_height()
                                    px=x0+menu.winfo_width()//2;py=y0+(y+bottom)//2
                                    if 0<=px<sw and 0<=py<sh:point(px,py)
                                    break
                        if any(m.winfo_viewable() for m in menus):chord([],"Escape")
                        use_existing=dialog.focus_displayof() is detail
                        existing_ok,existing=full_existing_detail_by_keys(expected) if use_existing else (False,{})
                        data=new_surface(old)
                        extra_ok=all(includes_surface(data,value) for value in expected)
                        success=existing_ok or extra_ok
                        # Existing detail already presents redacted URL; it is
                        # not a new exposure. A new overlay may show only
                        # existing full safe host/title/recovery text.
                        private_ok=QUERY_SECRET not in detail.get("1.0","end-1c") and QUERY_SECRET not in json.dumps(data,ensure_ascii=False) and not any("https://" in v["text"] for v in data["values"])
                        if success:
                            shot("03-keyboard-"+combo[0]+"-full-view")
                            if extra_ok:
                                chord([],"Escape");closed=wait(lambda:not any(includes_surface(new_surface(old),v) for v in expected),1.)
                            else:
                                # Re-used existing Text is deliberately not
                                # closed; real Shift+Tab/Tab should allow
                                # return to tree without focus coercion.
                                closed=True
                                for _ in range(20):
                                    if dialog.focus_displayof()==tree:break
                                    chord(["Shift_L"],"Tab",delay=.03)
                            return_ok=closed and dialog.focus_displayof()==tree and selected_key()==selected_before
                        else:return_ok=False
                        keyboard_result.append({"key":"Shift+F10" if combo[1] else combo[0],"usedExistingDetail":use_existing,"existing":existing,"newSurface":data,"menu":menu_data,"success":success,"privacy":private_ok,"returnToSameSelectedTree":return_ok})
                        if success and private_ok and return_ok:break
                    obs["completeKeyboardNavigation"]=keyboard_result
                    check("keyboard_full_exact_three_fields_reachable",any(r["success"] for r in keyboard_result))
                    check("keyboard_no_new_sensitive_source",all(r["privacy"] for r in keyboard_result))
                    check("keyboard_actual_return_to_selected_tree",any(r["success"] and r["returnToSameSelectedTree"] for r in keyboard_result))
                    iid,row=choose("r124-pair-a")
                    other=find_id("r124-pair-b");other_pt=center_cell(other,"state");assert other_pt
                    ctrl=pointer.x11.XKeysymToKeycode(pointer.d,pointer.x11.XStringToKeysym(b"Control_L"))
                    pointer.xtst.XTestFakeKeyEvent(pointer.d,ctrl,1,0);pointer.x11.XSync(pointer.d,0)
                    point(*other_pt)
                    pointer.xtst.XTestFakeKeyEvent(pointer.d,ctrl,0,0);pointer.x11.XSync(pointer.d,0);settle(.07)
                    both=tree.selection();before_multi_text=detail.get("1.0","end-1c")
                    assert set(both)=={iid,other} and dialog.focus_displayof() is tree
                    chord([],"F2")
                    check("F2_does_not_open_or_retarget_multi_selection",tree.selection()==both and dialog.focus_displayof() is tree
                          and detail.get("1.0","end-1c")==before_multi_text)
                    iid,row=choose("r124-pair-a")
                    # Real native geometry Configure roundtrip without a
                    # synthetic screen or widget replacement. Actual pointer
                    # resize of the hosting WM is impossible in bare Xvfb;
                    # separately drag a native column header below.
                    base_geometry=dialog.geometry().split("+",1)[0];ow,oh=map(int,base_geometry.split("x"))
                    target_geom=a.small_geometry or f"{max(min(ow,770),ow-110)}x{oh}"
                    base_iid=iid;key0=selected_key();focus0=tree.focus();x0=tree.xview();y0=tree.yview();before_display={col:str(tree.set(base_iid,col)) for col in FIELDS}
                    for tag,size in (("native-narrow",target_geom),("native-restored",base_geometry)):
                        begin=time.perf_counter();dialog.geometry(size+"+5+5");app.update_idletasks();app.update()
                        elapsed=(time.perf_counter()-begin)*1000;settle(.35)
                        current_iid=find_id("r124-pair-a")
                        check(tag+"_identity_focus_iid_same",selected_key()==key0 and tree.selection()==(base_iid,) and current_iid==base_iid and tree.focus()==focus0)
                        now=geometry_check(tag,min(a.min_rows,2));report["timings"].append({"case":tag,"elapsedNativeConfigureMs":elapsed,"actualDialog":bounds(dialog)})
                        for col in FIELDS:
                            ev=cell(current_iid,mapping()[current_iid],col)
                            if ev["requiresProjection"]:check(tag+"_"+col+"_ellipsis_updated",ev["explicitEllipsis"] and ev["displayWithinCell"])
                            elif ev["definiteFit"]:check(tag+"_"+col+"_full_text_updated",ev["shown"]==ev["raw"])
                        shot(tag)
                    check("window_roundtrip_scroll_restored",tree.yview()==y0 and tree.xview()==x0)
                    check("window_roundtrip_rendered_values_restored",before_display=={col:str(tree.set(base_iid,col)) for col in FIELDS})
                    # Actual XTest drag of native task-column splitter; its
                    # original manual width and logical selection must survive.
                    old_width=int(tree.column("task","width"));box=tree.bbox(base_iid,"task");before_ev=cell(base_iid,mapping()[base_iid],"task")
                    held_drag_audits=[]
                    def splitter_delta(delta):
                        box=tree.bbox(base_iid,"task")
                        if not box:return False
                        x,y,w,h=box;hy=max(3,y//2)
                        positions=[q for q in range(max(1,x+w-6),min(tree.winfo_width()-1,x+w+7)) if tree.identify_region(q,hy)=="separator"]
                        if not positions:return False
                        sx=tree.winfo_rootx()+positions[len(positions)//2];sy=tree.winfo_rooty()+hy;dest=sx+delta
                        if not 0<=dest<sw:return False
                        move(sx,sy);pointer.xtst.XTestFakeButtonEvent(pointer.d,1,1,0);pointer.x11.XSync(pointer.d,0);settle(.045)
                        for step in range(1,8):move(sx+(dest-sx)*step//7,sy);settle(.01)
                        # Actual button is still held: the latest visible
                        # projection must already fit the changed column,
                        # not wait until the release/next 750ms poll.
                        ev=cell(base_iid,mapping()[base_iid],"task")
                        held_drag_audits.append({"delta":delta,"column":int(tree.column("task","width")),
                                                  "measurement":ev,"selected":tree.selection(),"focus":tree.focus()})
                        shot("native-header-held-"+str(len(held_drag_audits)))
                        pointer.xtst.XTestFakeButtonEvent(pointer.d,1,0,0);pointer.x11.XSync(pointer.d,0);settle(.25);return True
                    dragged=splitter_delta(45);raised=int(tree.column("task","width"));ev=cell(base_iid,mapping()[base_iid],"task")
                    restored=splitter_delta(old_width-raised) if dragged and raised!=old_width else False
                    final_width=int(tree.column("task","width"))
                    obs["manualNativeSplitter"]={"before":old_width,"after":raised,"restored":final_width,"displayAfter":ev,"actualDrag":dragged,"actualReturn":restored}
                    check("actual_splitter_does_not_change_identity",selected_key()==key0 and tree.selection()==(base_iid,) and tree.focus()==focus0)
                    check("actual_manual_header_drag_and_restore",dragged and raised>old_width and restored and abs(final_width-old_width)<=2)
                    check("actual_held_header_drag_projection_already_fits",len(held_drag_audits)==2 and all(
                        item["selected"]==(base_iid,) and item["focus"]==focus0
                        and (item["measurement"]["shown"]==item["measurement"]["raw"] if item["measurement"]["definiteFit"]
                             else item["measurement"]["explicitEllipsis"] and item["measurement"]["displayWithinCell"])
                        for item in held_drag_audits))
                    obs["manualNativeSplitter"]["heldAudits"]=held_drag_audits
                    if dragged and raised>old_width:
                        # Owned pair begins narrow ASCII letters, so expanding by
                        # 45px must reveal additional actual text if previously
                        # elided, not just leave the old cached prefix in place.
                        more=ev["shownPx"]>before_ev["shownPx"] if before_ev["explicitEllipsis"] else ev["shown"]==before_ev["shown"] or ev["shownPx"]>=before_ev["shownPx"]
                        check("manual_resize_display_updates",ev["markerHonest"] and more and (not ev["requiresProjection"] or (ev["explicitEllipsis"] and ev["displayWithinCell"])))
                    # Real keyboard tab cycle from search; no forcing hidden
                    # control focus. All currently applicable action controls.
                    def tab_cycle(reverse=False):
                        l,t,r,b=bounds(search);point((l+r)//2,(t+b)//2);visited=[];seen=set()
                        for _ in range(55):
                            chord(["Shift_L"] if reverse else [],"Tab",delay=.035);focus=dialog.focus_displayof()
                            if focus==search:break
                            if focus in seen:break
                            seen.add(focus)
                            if focus in buttons:visited.append(focus)
                        active=[w for w in buttons if str(w.cget("state"))!="disabled"]
                        return dialog.focus_displayof()==search and set(visited)==set(active) and len(visited)==len(active) and all(physically_visible(w,dialog) for w in visited),[str(w.cget("text")) for w in visited]
                    f,fv=tab_cycle();r,rv=tab_cycle(True)
                    check("forward_reverse_tab_original_enabled_actions",f and r and fv==list(reversed(rv)));obs["tab"]={"forward":fv,"reverse":rv}
                    check("final_same_logical_selected_id",selected_key()==key0)
                    check("no_new_sensitive_value_in_table_or_detail",QUERY_SECRET not in str([tree.item(i,"values") for i in tree.get_children()])+detail.get("1.0","end-1c"))
                    shot("05-final")
                obs["actualUnreliableNativeRawMeasurements"]=native_anomalies
                check("no_real_worker_or_network_action",not forbidden_actions and not media_worker_slot_busy(app))
                check("zero_callback_errors",not errors)
        except BaseException as exc:
            report["exception"]=repr(exc);report["traceback"]=traceback.format_exc();print(report["traceback"],flush=True)
            if app is not None:
                try:shot("exception")
                except Exception:pass
        finally:
            live[0]=False
            if app is not None:
                try:app.destroy()
                except Exception:pass
            pointer.close();tk.Tk.__init__=orig_tk
    report["source_after"]=fingerprint(source);check("source_unchanged",report["source_after"]==report["source_before"])
    report["passed"]=bool(checks) and all(checks.values()) and not errors and not forbidden_actions and "exception" not in report
    (out/"report.json").write_text(json.dumps(report,ensure_ascii=False,indent=2));print(json.dumps({"checks":len(checks),"passed":sum(checks.values()),"exception":report.get("exception")},ensure_ascii=False))
    raise SystemExit(0 if report["passed"] else 1)
if __name__=="__main__":main()
