"""Actual Tk/X11 layout and local cleanup of self-authored geometric media.

No outside media, network, provenance-marker removal or third-party work.
Only the file chooser, message-box display, OS file-manager handoff and a
worker synchronization barrier for cancellation are controlled. The real
FFmpeg preview, local suggestions, inpainting, comparison, video processing,
coordinate mapping, output audit records and filesystem operations run.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import tkinter as tk
import tkinter.font as tkfont
from tkinter import filedialog, messagebox, ttk

from PIL import Image, ImageChops, ImageDraw, ImageGrab
from native_test_runtime import isolated_runtime

SOURCE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SOURCE / "local-engine"))


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--screens", type=Path, required=True)
    parser.add_argument("--geometry", default="1080x840")
    parser.add_argument("--tk-scale", type=float, default=1.333)
    parser.add_argument("--appearance", choices=("light", "dark"), default="light")
    args = parser.parse_args()
    output = args.screens.resolve()
    output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="galaxy-cleanup-workbench-qa-") as tmp:
        root = Path(tmp)
        os.environ.update(isolated_runtime(root / "runtime"))
        from desktop_appearance import save_mode
        save_mode(args.appearance)
        old_init = tk.Tk.__init__
        def scaled(widget, *a, **k):
            old_init(widget, *a, **k)
            widget.tk.call("tk", "scaling", args.tk_scale)
        tk.Tk.__init__ = scaled

        import entrypoint
        import desktop_extras as extras
        import media_cleanup_workbench_v2 as desktop
        from desktop_design_tokens import THEME_MODE
        assert THEME_MODE == args.appearance
        engine = entrypoint.engine
        ffmpeg = Path(shutil.which("ffmpeg") or "").resolve()
        ffprobe = Path(shutil.which("ffprobe") or "").resolve()
        assert ffmpeg.is_file() and ffprobe.is_file() and ffmpeg.parent == ffprobe.parent
        # Source CI has system FFmpeg rather than the packaged bin directory.
        # Use the actual installed executables, never a fake processing result.
        if engine.ffmpeg_dir() is None:
            engine.ffmpeg_dir = lambda: ffmpeg.parent
        native = runpy.run_path(str(SOURCE / "scripts/test-native-media-cleanup-batch-ui.py"))
        pointer = native["Pointer"]()
        visible = native["fully_visible"]
        app = engine.EngineWindow(None)
        app.geometry(("1366x900" if args.tk_scale < 2 else "1020x720") + "+10+10")
        errors, checks, notices, open_calls = [], [], [], []
        app.report_callback_exception = lambda *exc: errors.append("".join(traceback.format_exception(*exc)))
        app.tk.createcommand("bgerror", lambda message: errors.append(str(message)))
        app.update()

        owned = root / "owned-inputs"
        owned.mkdir()
        image_path = owned / "owned-geometric-image.png"
        canvas_image = Image.new("RGB", (1280, 720), (48, 132, 196))
        draw = ImageDraw.Draw(canvas_image)
        draw.rectangle((100, 100, 230, 190), fill=(255, 210, 60))
        draw.rectangle((1010, 580, 1190, 670), fill=(210, 55, 80))
        canvas_image.save(image_path)
        guard = owned / "owned-geometric-image.inpainted.png"
        Image.new("RGB", (32, 32), (17, 33, 61)).save(guard)
        video_path = owned / "owned-silent-video.mp4"
        subprocess.run([str(ffmpeg), "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i",
                        "color=c=blue:s=320x180:r=12:d=2", "-vf", "drawbox=x=80:y=40:w=64:h=32:color=yellow:t=fill",
                        "-an", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(video_path)], check=True, timeout=30)
        originals = {path.name: sha(path) for path in (image_path, guard, video_path)}
        picker = {"value": ""}
        filedialog.askopenfilename = lambda **_kw: picker["value"]
        messagebox.showerror = lambda _title, text, **_kw: notices.append({"kind": "error", "text": str(text)})
        # Output path is observed but only the fixture basename is reported.
        messagebox.showinfo = lambda _title, text, **_kw: notices.append({"kind": "info", "text": str(text).replace(str(owned), "<owned>")})
        extras._open_path = lambda path, select_file=False: open_calls.append({"ownedFolder": Path(path).resolve() == owned.resolve(), "selectFile": bool(select_file)})

        original_execute = desktop.execute_workbench_cleanup
        cancellation = {"arm": False}
        started, release = threading.Event(), threading.Event()

        def synchronized_execute(*a, **kw):
            if cancellation["arm"]:
                original_progress = kw["progress_callback"]
                def progress(percent, text):
                    original_progress(percent, text)
                    if percent >= 5 and not started.is_set():
                        started.set()
                        assert release.wait(5), "test synchronization release timed out"
                kw["progress_callback"] = progress
            return original_execute(*a, **kw)
        desktop.execute_workbench_cleanup = synchronized_execute

        report = {"geometry": args.geometry, "scale": args.tk_scale, "appearance": args.appearance,
                  "checks": checks, "errors": errors, "controlledMessages": notices, "osOpenCalls": open_calls,
                  "originals": originals, "artifacts": []}
        dialog = None

        def settle(seconds=.08):
            deadline = time.monotonic() + seconds
            while time.monotonic() < deadline:
                app.update()
                time.sleep(.008)

        def until(predicate, timeout=12):
            end = time.monotonic() + timeout
            while not predicate() and time.monotonic() < end:
                settle(.04)
            assert predicate(), "condition timed out"

        def descendants(widget):
            for child in widget.winfo_children():
                if isinstance(child, tk.Toplevel):
                    continue
                yield child
                yield from descendants(child)

        def shot(window, name):
            settle(.08)
            x,y=window.winfo_rootx(),window.winfo_rooty()
            ImageGrab.grab(bbox=(x,y,x+window.winfo_width(),y+window.winfo_height())).save(output/(name+".png"))

        def buttons():
            return {str(w.cget("text")): w for w in descendants(dialog) if isinstance(w,tk.Button)}

        def enabled(widget):
            return str(widget.cget("state")) != "disabled"

        def hit(widget):
            assert visible(widget, widget.winfo_toplevel()), ("not reachable", str(widget), widget.winfo_geometry())

        def click_widget(widget, focus=True):
            assert enabled(widget), ("disabled", str(widget))
            if focus:
                widget.focus_force()
                settle(.05)
            hit(widget)
            pointer.click(widget)
            settle(.07)
            assert not errors, errors

        def click(label):
            click_widget(buttons()[label])

        def verify(label, condition):
            assert condition, label
            checks.append(label)

        def feedback():
            text=next(w for w in descendants(dialog) if isinstance(w,tk.Text))
            return text.get("1.0","end-1c")

        def preview():
            return next(w for w in descendants(dialog) if isinstance(w,tk.Canvas))

        def rects():
            viewport=preview()
            return [item for item in viewport.find_all() if viewport.type(item)=="rectangle"]

        def audit():
            actual=buttons()
            expected={"选择文件","自动建议","采用建议","忽略建议","撤销区域","清空区域","打开输出目录","处理前 / 后","取消","开始清理"}
            assert set(actual)==expected
            rows={}
            details=[]
            for label,w in actual.items():
                x,y=w.winfo_rootx(),w.winfo_rooty()
                width,height=w.winfo_width(),w.winfo_height()
                assert w.winfo_ismapped() and height>=44 and width>=w.winfo_reqwidth(),(label,w.winfo_geometry(),w.winfo_reqwidth())
                hit(w)
                for dx in (4,width//2,width-5):
                    assert app.winfo_containing(x+dx,y+height//2) is w,label
                rows[y]=rows.get(y,0)+1
                details.append({"label":label,"size":[width,height],"mapped":True,"enabled":enabled(w)})
            assert len(rows)<=2 and min(rows.values())>1,rows
            viewport=preview()
            assert viewport.winfo_height()>=150 and viewport.winfo_width()>=300,(viewport.winfo_geometry(),args.geometry)
            labels=[]
            for w in descendants(dialog):
                if isinstance(w,tk.Label):
                    assert w.winfo_ismapped() and w.winfo_width()>=w.winfo_reqwidth() and w.winfo_height()>=w.winfo_reqheight(),(w.cget("text"),w.winfo_geometry(),w.winfo_reqwidth(),w.winfo_reqheight())
                    labels.append(str(w.cget("text")))
            assert any("SynthID / C2PA" in text and "不会识别、规避或移除" in text for text in labels)
            return {"buttons":details,"rowCounts":list(rows.values()),"previewSize":[viewport.winfo_width(),viewport.winfo_height()],"labels":labels}

        def choose(combo,value):
            combo.focus_force();settle(.05);hit(combo)
            px=combo.winfo_rootx()+combo.winfo_width()-12
            py=combo.winfo_rooty()+combo.winfo_height()//2
            pointer.xtst.XTestFakeMotionEvent(pointer.d,-1,px,py,0)
            pointer.xtst.XTestFakeButtonEvent(pointer.d,1,1,0)
            pointer.xtst.XTestFakeButtonEvent(pointer.d,1,0,0);pointer.x11.XSync(pointer.d,0);settle(.09)
            index=tuple(combo.cget("values")).index(value)
            popup=str(combo.tk.call("ttk::combobox::PopdownWindow",str(combo)))
            def tcl_children(path):
                for child in combo.tk.splitlist(combo.tk.call("winfo","children",path)):
                    yield str(child);yield from tcl_children(child)
            listbox=next(c for c in tcl_children(popup) if str(combo.tk.call("winfo","class",c))=="Listbox")
            assert int(combo.tk.call("winfo","ismapped",listbox))
            combo.tk.call(listbox,"see",index);settle(.04)
            x,y,width,height=map(int,combo.tk.splitlist(combo.tk.call(listbox,"bbox",index)))
            px=int(combo.tk.call("winfo","rootx",listbox))+x+width//2
            py=int(combo.tk.call("winfo","rooty",listbox))+y+height//2
            assert str(combo.tk.call("winfo","containing",px,py))==listbox
            pointer.xtst.XTestFakeMotionEvent(pointer.d,-1,px,py,0)
            pointer.xtst.XTestFakeButtonEvent(pointer.d,1,1,0)
            pointer.xtst.XTestFakeButtonEvent(pointer.d,1,0,0);pointer.x11.XSync(pointer.d,0);settle(.07)
            assert combo.get()==value

        def keyboard(reverse=False):
            start=preview()
            start.focus_force();settle(.05)
            expected={w for w in buttons().values() if enabled(w)}
            seen=set()
            shift=pointer.x11.XKeysymToKeycode(pointer.d,pointer.x11.XStringToKeysym(b"Shift_L"))
            tab=pointer.x11.XKeysymToKeycode(pointer.d,pointer.x11.XStringToKeysym(b"Tab"))
            for _ in range(45):
                if reverse:pointer.xtst.XTestFakeKeyEvent(pointer.d,shift,1,0)
                pointer.xtst.XTestFakeKeyEvent(pointer.d,tab,1,0)
                pointer.xtst.XTestFakeKeyEvent(pointer.d,tab,0,0)
                if reverse:pointer.xtst.XTestFakeKeyEvent(pointer.d,shift,0,0)
                pointer.x11.XSync(pointer.d,0);settle(.05)
                focused=dialog.focus_get()
                if focused is start:break
                assert focused is not None and focused.winfo_toplevel() is dialog and focused not in seen
                seen.add(focused)
                if focused in expected:hit(focused)
            else:raise AssertionError("focus cycle did not close")
            assert expected.issubset(seen)
            return len(seen)

        def load(path):
            picker["value"]=str(path)
            click("选择文件")
            until(lambda: any(preview().type(item)=="image" for item in preview().find_all()))
            assert not any(row["kind"]=="error" for row in notices)

        def drag_world(coords):
            c=preview()
            a,b,x,y=coords
            screen_points=[]
            for world_x,world_y in ((a,b),(x,y)):
                sx=int(round(world_x-c.canvasx(0)))+c.winfo_rootx()
                sy=int(round(world_y-c.canvasy(0)))+c.winfo_rooty()
                assert c.winfo_containing(sx,sy) is c,(coords,c.winfo_geometry(),c.xview(),c.yview(),sx,sy)
                screen_points.append((sx,sy))
            (x1,y1),(x2,y2)=screen_points
            actual=(c.canvasx(x1-c.winfo_rootx()),c.canvasy(y1-c.winfo_rooty()),
                    c.canvasx(x2-c.winfo_rootx()),c.canvasy(y2-c.winfo_rooty()))
            pointer.xtst.XTestFakeMotionEvent(pointer.d,-1,x1,y1,0)
            pointer.xtst.XTestFakeButtonEvent(pointer.d,1,1,0)
            pointer.xtst.XTestFakeMotionEvent(pointer.d,-1,x2,y2,0)
            pointer.xtst.XTestFakeButtonEvent(pointer.d,1,0,0)
            pointer.x11.XSync(pointer.d,0);settle(.1)
            return actual

        def expected_region(world,source,plan):
            x1,y1,x2,y2=world
            sx=math.floor(min(x1,x2)*source[0]/plan[0]);sy=math.floor(min(y1,y2)*source[1]/plan[1])
            ex=math.ceil(max(x1,x2)*source[0]/plan[0]);ey=math.ceil(max(y1,y2)*source[1]/plan[1])
            return {"x":sx,"y":sy,"width":ex-sx,"height":ey-sy}

        def artifact(path, source, region):
            manifest_path=path.with_suffix(path.suffix+".cleanup.json")
            data=json.loads(manifest_path.read_text(encoding="utf-8"))
            assert data["sourceFile"]==source.name and data["sourceSha256"]==sha(source)
            assert data["outputFile"]==path.name and data["outputSha256"]==sha(path)
            assert data["regions"]==[region],data["regions"]
            assert str(owned) not in manifest_path.read_text(encoding="utf-8")
            report["artifacts"].append({"file":path.name,"sha256":sha(path),"manifest":data})
            return data

        def journey():
            nonlocal dialog
            try:
                click_widget(app._media_cleanup_button)
                dialog=app._media_cleanup_workbench
                dialog.geometry(args.geometry+"+20+20");settle(.2)
                shot(dialog,"idle")
                report["idle"]=audit()
                actions=buttons()
                mode,profile=[w for w in descendants(dialog) if isinstance(w,ttk.Combobox)]
                assert not enabled(mode)
                verify("首次仅选择文件可用", {name for name,w in actions.items() if enabled(w)}=={"选择文件"})
                click("选择文件")
                verify("取消选择不产生预览或成品", not any(preview().type(i)=="image" for i in preview().find_all()))
                load(image_path)
                verify("实际FFmpeg解析自有图预览", mode.get()=="智能修复（Inpainting）" and tuple(mode.cget("values"))==("智能修复（Inpainting）",))
                assert str(mode.cget("state"))=="readonly"
                preview_size=(900,506)
                c=preview()
                assert c.bbox(next(i for i in c.find_all() if c.type(i)=="image"))==(0,0,*preview_size)
                report["imageLoaded"]=audit()
                shot(dialog,"image-loaded")
                report["keyboardImage"]=[keyboard(),keyboard(True)]
                # Use the real local candidate algorithm. Named hints are
                # local position priors, not external provider calls.
                choose(profile,"豆包")
                click("自动建议")
                until(lambda:enabled(buttons()["采用建议"]))
                assert rects() and all(c.itemcget(item,"dash") for item in rects())
                x1,y1,x2,y2=c.coords(rects()[0])
                vx0,vy0=c.canvasx(0),c.canvasy(0)
                assert min(x2,vx0+c.winfo_width())>max(x1,vx0) and min(y2,vy0+c.winfo_height())>max(y1,vy0), "candidate must be brought into view before confirmation"
                verify("真实本机候选未确认不进入清理", not enabled(buttons()["开始清理"]) and "已选 0 个区域" in feedback())
                shot(dialog,"suggested")
                click("忽略建议")
                verify("真实忽略候选清除虚线且不分配区域", not rects() and not enabled(buttons()["开始清理"]))
                choose(profile,"Gemini")
                click("自动建议")
                until(lambda:enabled(buttons()["采用建议"]))
                click("采用建议")
                verify("真实采用候选才允许清理", rects() and all(not c.itemcget(item,"dash") for item in rects()) and enabled(buttons()["开始清理"]))
                shot(dialog,"accepted")
                # Clear every confirmed candidate through the actual action.
                click("撤销区域")
                if rects():click("清空区域")
                verify("撤销与清空已选区域无误", not rects() and not enabled(buttons()["开始清理"]))
                choose(profile,"自动")

                # Exercise both ends at the actual image scale, optionally
                # resizing to the supported minimum to force real scrollbars.
                c.xview_moveto(0);c.yview_moveto(0);settle(.05)
                drag_world((70,70,160,135))
                assert len(rects())==1
                click("清空区域")
                assert not rects()
                initial_geometry=args.geometry
                if c.xview()==(0.0,1.0) or c.yview()==(0.0,1.0):
                    dialog.geometry("900x700+20+20");settle(.15)
                c.xview_moveto(0);c.yview_moveto(0);settle(.05)
                if c.xview()[1]<1:
                    horizontal=next(w for w in descendants(c.master) if isinstance(w,ttk.Scrollbar) and str(w.cget("orient"))=="horizontal")
                    hit(horizontal);px=horizontal.winfo_rootx()+horizontal.winfo_width()-5;py=horizontal.winfo_rooty()+horizontal.winfo_height()//2
                    pointer.xtst.XTestFakeMotionEvent(pointer.d,-1,px,py,0)
                    pointer.xtst.XTestFakeButtonEvent(pointer.d,1,1,0);pointer.xtst.XTestFakeButtonEvent(pointer.d,1,0,0)
                    pointer.x11.XSync(pointer.d,0);settle(.08)
                    assert c.xview()[0]>0
                if c.yview()[1]<1:
                    c.focus_force();settle(.05);pointer.key("Next");settle(.08)
                    assert c.yview()[0]>0
                c.xview_moveto(1);c.yview_moveto(1);settle(.08)
                assert c.xview()[1]==1 and c.yview()[1]==1
                report["scrolledImage"]={"xview":c.xview(),"yview":c.yview(),"origin":[c.canvasx(0),c.canvasy(0)],"viewport":[c.winfo_width(),c.winfo_height()]}
                shot(dialog,"image-bottom-right")
                world=drag_world((705,403,846,477))
                region=expected_region(world,(1280,720),preview_size)
                assert len(rects())==1 and f"{region['x']},{region['y']} {region['width']}×{region['height']}" in feedback(),(world,region,feedback())
                assert feedback().startswith("已确认手动区域") and "已采用" not in feedback()
                verify("真实滚动后远端像素框选、原始坐标无偏移", c.coords(rects()[0])==list(world))
                shot(dialog,"selected-region")
                # Explicit retained area stays at the same source coordinates
                # when the actual workbench window is resized.
                dialog.geometry(initial_geometry+"+20+20");settle(.12)
                assert c.coords(rects()[0])==list(world)
                report["selected"]=audit()
                report["keyboardSelected"]=[keyboard(),keyboard(True)]

                # Cancel via the visible action during real reconstruction,
                # with a fixture barrier after actual work reaches 5%.
                cancellation["arm"]=True
                click("开始清理")
                until(lambda:started.is_set() and enabled(buttons()["取消"]))
                assert not enabled(buttons()["选择文件"]) and not enabled(buttons()["开始清理"])
                report["busy"]=audit()
                shot(dialog,"processing")
                click("取消");release.set()
                until(lambda:"清理任务已取消" in feedback())
                cancellation["arm"]=False
                verify("真实点击取消核心重建，不发布新成品且原输入/占位不变",
                       not list(owned.glob("*.inpainted-2.png")) and sha(image_path)==originals[image_path.name] and sha(guard)==originals[guard.name])
                shot(dialog,"cancelled")

                click("开始清理")
                until(lambda:enabled(buttons()["处理前 / 后"]),timeout=20)
                cleaned=owned/"owned-geometric-image.inpainted-2.png"
                assert cleaned.is_file() and sha(guard)==originals[guard.name]
                data=artifact(cleaned,image_path,region)
                assert data["method"]=="pillow-diffusion-inpaint"
                with Image.open(image_path) as before_open, Image.open(cleaned) as after_open:
                    before=before_open.convert("RGB");after=after_open.convert("RGB")
                    assert before.size==after.size==(1280,720)
                    diff=ImageChops.difference(before,after)
                    mask=Image.new("L",before.size,255)
                    ImageDraw.Draw(mask).rectangle((region["x"],region["y"],region["x"]+region["width"]-1,region["y"]+region["height"]-1),fill=0)
                    outside=Image.new("RGB",before.size)
                    outside.paste(diff,mask=mask)
                    assert outside.getbbox() is None, "outside selected pixels must remain identical"
                    assert diff.getbbox() is not None and before.getpixel((1100,625))!=after.getpixel((1100,625))
                verify("真实图片清理文件/manifest坐标SHA与选区像素一致，旧同名文件不改", sha(image_path)==originals[image_path.name] and sha(cleaned)!=originals[image_path.name])
                report["completed"]=audit()
                shot(dialog,"completed")
                click("打开输出目录")
                verify("真实打开输出目录动作仅交付自有目录参数", open_calls[-1]=={"ownedFolder":True,"selectFile":False})
                click("处理前 / 后")
                until(lambda:any(isinstance(w,tk.Toplevel) for w in dialog.winfo_children()),timeout=15)
                compare=next(w for w in dialog.winfo_children() if isinstance(w,tk.Toplevel))
                compare_canvas=next(w for w in descendants(compare) if isinstance(w,tk.Canvas))
                label=next(w for w in descendants(compare) if isinstance(w,tk.Label))
                assert "左：处理前" in str(label.cget("text")) and label.winfo_width()>=label.winfo_reqwidth() and label.winfo_height()>=label.winfo_reqheight()
                comparison=owned/"owned-geometric-image.inpainted-2.comparison.png"
                with Image.open(comparison) as opened:
                    assert opened.size==(1452,433),opened.size
                    opened.load()
                assert compare_canvas.xview()[1]<1
                shot(compare,"comparison-start")
                compare_canvas.xview_moveto(1);settle(.06)
                assert compare_canvas.xview()[1]==1
                shot(compare,"comparison-end")
                verify("实际前后对比合法PNG与横向可达", comparison.exists())
                compare.destroy();settle(.06)

                load(video_path)
                c=preview()
                verify("真静音视频切换预览和模式，不沿用旧区域", not rects() and tuple(mode.cget("values"))==("固定水印区域","移动水印跟踪") and not enabled(buttons()["开始清理"]))
                c.xview_moveto(0);c.yview_moveto(0);settle(.06)
                choose(mode,"移动水印跟踪")
                video_bbox=c.bbox(next(i for i in c.find_all() if c.type(i)=="image"))
                assert video_bbox==(0,0,320,180)
                # A small media image is centered without changing its
                # original world coordinate system.
                assert c.canvasx(0)<0 and abs((c.canvasx(0)+c.winfo_width()/2)-160)<4
                # A blank letterboxed area should never become selected pixels.
                for world_x,world_y in ((-20,30),(340,30),(30,200),(30,-20)):
                    sx=int(round(world_x-c.canvasx(0)))+c.winfo_rootx()
                    sy=int(round(world_y-c.canvasy(0)))+c.winfo_rooty()
                    if c.winfo_containing(sx,sy) is c:
                        inside_x=int(round(100-c.canvasx(0)))+c.winfo_rootx()
                        inside_y=int(round(60-c.canvasy(0)))+c.winfo_rooty()
                        if c.winfo_containing(inside_x,inside_y) is c:
                            drag_world((world_x,world_y,100,60))
                            assert not rects()
                            checks.append("实际空白区域不产生源坐标")
                            break
                else:raise AssertionError("expected reachable letterbox")
                drag_world((78,38,146,74))
                assert len(rects())==1
                drag_world((160,80,190,105))
                verify("移动跟踪真实保持仅一确认区域", len(rects())==1 and "仅允许 1 个区域" in feedback())
                choose(mode,"固定水印区域")
                assert "固定区域清理最多支持 16" in feedback() and "移动跟踪仅允许" not in feedback()
                click("撤销区域")
                world_video=drag_world((78,38,146,74))
                video_region=expected_region(world_video,(320,180),(320,180))
                assert len(rects())==1 and feedback().startswith("已确认手动区域") and "已撤销" not in feedback()
                shot(dialog,"video-region")
                click("开始清理")
                until(lambda:enabled(buttons()["处理前 / 后"]),timeout=20)
                video_clean=owned/"owned-silent-video.cleaned.mp4"
                data=artifact(video_clean,video_path,video_region)
                assert data["method"]=="ffmpeg-delogo"
                probe=subprocess.check_output([str(ffprobe),"-v","error","-show_entries","stream=codec_type,width,height:format=duration","-of","json",str(video_clean)],text=True,timeout=10)
                metadata=json.loads(probe)
                assert metadata["streams"]==[{"codec_type":"video","width":320,"height":180}] and abs(float(metadata["format"]["duration"])-2)<0.2
                subprocess.run([str(ffmpeg),"-v","error","-i",str(video_clean),"-f","null","-"],check=True,timeout=15)
                verify("真实静音视频清理输出完整解码且无音轨", sha(video_path)==originals[video_path.name])
                shot(dialog,"video-complete")
                verify("所有源/同名文件保持字节、无临时part泄留", all(sha(owned/name)==digest for name,digest in originals.items()) and not list(owned.glob("*.part")) and not errors)
                assert not any(row["kind"]=="error" for row in notices)
                dialog.tk.call(dialog.protocol("WM_DELETE_WINDOW"));settle(.12)
                assert not dialog.winfo_exists()
                verify("真实关闭工作台无Tk错误",not errors)
                # Copy only the authorized, self-generated files and audit
                # manifests needed to independently confirm this run.
                artifact_dir=output/"owned-artifacts"
                artifact_dir.mkdir(exist_ok=True)
                for path in (image_path,guard,cleaned,cleaned.with_suffix(".png.cleanup.json"),comparison,
                             video_path,video_clean,video_clean.with_suffix(".mp4.cleanup.json")):
                    shutil.copyfile(path,artifact_dir/path.name)
            except BaseException:
                errors.append(traceback.format_exc())
            finally:
                release.set()
                (output/"report.json").write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf-8")
                app.quit()

        app.after(100,journey);app.mainloop()
        pointer.close();app.destroy()
        assert not errors,errors
        print(f"Passed {len(checks)} actual media cleanup checks ({args.appearance} {args.geometry}, scaling {args.tk_scale})")


if __name__=="__main__":
    main()
