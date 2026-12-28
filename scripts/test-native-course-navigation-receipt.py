"""R126 native course-navigation feedback/identity audit.

Real Tk Learning Center, real local SQLite/index/file publication and XTest
clicks. Only the OS browser handoff boundary is controlled; acceptance of
that request is NOT evidence of browser playback. No outside media/network.
"""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
from html.parser import HTMLParser
import json
import os
from pathlib import Path
import runpy
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import tkinter as tk
from tkinter import ttk
from unittest.mock import patch
from urllib.parse import unquote, urlsplit
from PIL import ImageGrab


def fingerprint(source):
    def git(*args):
        return subprocess.check_output(["git", "-C", str(source), *args], text=True).strip()
    return {"commit": git("rev-parse", "HEAD"), "tree": git("rev-parse", "HEAD^{tree}"),
            "clean": not bool(git("status", "--porcelain"))}


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


class PlayerAudit(HTMLParser):
    def __init__(self):
        super().__init__()
        self.media = []
        self.csp = []
        self.resource_attributes = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag in ("video", "audio"):
            self.media.append((tag, attrs))
        if tag == "meta" and attrs.get("http-equiv", "").lower() == "content-security-policy":
            self.csp.append(attrs.get("content", ""))
        self.resource_attributes.extend(v for k, v in attrs.items() if k in ("src", "href", "action") and v)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--source", type=Path, required=True)
    p.add_argument("--expect-commit", required=True)
    p.add_argument("--expect-tree", required=True)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--theme", choices=("light", "dark"), default="light")
    p.add_argument("--tk-scale", type=float, default=1.3333)
    p.add_argument("--geometry", default="1120x760")
    p.add_argument("--scenario", choices=("standard", "nonfirst", "section-intent", "long-feedback", "long-feedback-300", "scroll-pressure", "selection-visual"), default="standard",
                   help="Additional identity/long-feedback pressure in separate runs, never replacing the original four scenes.")
    a = p.parse_args()
    source = a.source.resolve()
    assert Path(__file__).resolve().is_relative_to(source), "run this exact candidate's test script"
    before = fingerprint(source)
    assert (before["commit"], before["tree"], before["clean"]) == (a.expect_commit, a.expect_tree, True), before
    out = a.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    report = {"scope": __doc__, "sourceBefore": before, "theme": a.theme, "geometry": a.geometry, "scenario": a.scenario,
              "checks": {}, "cases": {}, "screenshots": [], "handoffReceipts": [],
              "unexpectedNetwork": [], "callbackErrors": [], "errors": [], "passed": False}

    def check(name, value):
        report["checks"][name] = bool(value)
        print("PASS" if value else "FAIL", name, flush=True)

    sys.path[:0] = [str(source / "scripts"), str(source / "local-engine")]
    root = pointer = None
    try:
        with tempfile.TemporaryDirectory(prefix="r126-owned-navigation-") as tmp:
            base = Path(tmp)
            from native_test_runtime import isolated_runtime
            os.environ.update(isolated_runtime(base / "runtime"))
            for key, name in (("HOME", "home"), ("XDG_CONFIG_HOME", "config"), ("XDG_CACHE_HOME", "cache"),
                              ("XDG_DATA_HOME", "data-home"), ("XDG_STATE_HOME", "state-home"), ("TMPDIR", "tmp")):
                directory = base / name
                directory.mkdir()
                os.environ[key] = str(directory)
            os.environ.update({k: "http://127.0.0.1:9" for k in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY",
                              "http_proxy", "https_proxy", "all_proxy")})
            os.environ.update(NO_PROXY="127.0.0.1,localhost", no_proxy="127.0.0.1,localhost")
            from desktop_appearance import save_mode
            save_mode(a.theme)
            import desktop_learning
            import desktop_learning_navigation
            import desktop_course_resume
            import course_workspace
            from media_library import sync_media_library, list_media_items, resolve_media_item_path
            from headless_learning_resume import resolve_headless_course_resume
            check("real_candidate_modules", all(Path(m.__file__).resolve().is_relative_to(source) for m in
                  (desktop_learning, desktop_learning_navigation, desktop_course_resume, course_workspace)))
            downloads = base / "downloads"
            downloads.mkdir()
            from types import SimpleNamespace
            # Same production API factory that the Learning Center uses.
            api = desktop_learning._api(SimpleNamespace(default_download_dir=lambda: downloads))
            ctx = api.context
            assert all(path.resolve().is_relative_to(base) for path in
                       (ctx.data_dir(), ctx.state_dir(), ctx.default_download_dir()))
            check("isolated_real_index_and_learning_paths", True)
            first, second, missing, done = (downloads / n for n in
                                            ("first.mp4", "second.mp4", "missing.mp4", "done.mp4"))
            subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-f", "lavfi", "-i",
                            "testsrc2=size=160x96:rate=12", "-t", "6", "-an", "-c:v", "libx264",
                            "-threads", "1", "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(first)],
                           check=True, timeout=30)
            for dest in (second, missing, done):
                shutil.copyfile(first, dest)
            metadata = json.loads(subprocess.check_output(["ffprobe", "-v", "error", "-show_streams",
                                                            "-show_format", "-of", "json", str(first)], text=True))
            streams = metadata["streams"]
            check("synthetic_video_no_audio_real_metadata", len(streams) == 1 and streams[0]["codec_type"] == "video"
                  and int(streams[0]["width"]) == 160 and int(streams[0]["height"]) == 96
                  and abs(float(metadata["format"]["duration"]) - 6) < .05)
            report["fixture"] = {"bytes": first.stat().st_size, "sha256": sha(first),
                                 "duration": float(metadata["format"]["duration"]), "streamTypes": [s["codec_type"] for s in streams]}
            long_title = ("完整课时标题确保文字精确展示与本地视频进度核验" * 12)[:160]
            sentinel="【R126-END-300-SENTINEL】"
            title_300=("课程完整标题与字幕进度可用性核验"*30)[:300-len(sentinel)]+sentinel
            test_title=title_300 if a.scenario=="long-feedback-300" else long_title
            titles = {first: "Owned lesson one", second: test_title if a.scenario in ("long-feedback","long-feedback-300") else "Owned lesson two",
                      missing: "Owned unavailable lesson", done: "Owned completed lesson"}
            indexed = sync_media_library(ctx, [{"state": "completed", "filePath": str(f),
                "fileName": f.name, "label": label, "durationSeconds": 6} for f, label in titles.items()])
            ids = {item["fileName"]: item["id"] for item in list_media_items(ctx)}
            check("real_index_owns_four_media", indexed == len(titles) and len(ids) == 4
                  and all(resolve_media_item_path(ctx, ids[f.name]) == f.resolve() for f in titles))
            def create(name, files):
                course = api.create_course({"name": name})["course"]
                items = [api.add_item(course["id"], {"mediaId": ids[f.name]})["item"] for f in files]
                return course, items

            course_live, live_items = create("QA Active Course", (first, second))
            course_missing, missing_items = create("QA Missing Course", (missing,))
            course_done, done_items = create("QA Completed Course", (done,))
            if a.scenario == "scroll-pressure":
                # Real additional owned local media, not injected widget rows.
                scroll_files=[downloads/f"scroll-{i:02d}.mp4" for i in range(12)]
                for f in scroll_files:
                    shutil.copyfile(first,f)
                check("scroll_real_media_index",sync_media_library(ctx,[{"state":"completed","filePath":str(f),
                    "fileName":f.name,"label":f"Owned scroll course lesson {i+1:02d}","durationSeconds":6}
                    for i,f in enumerate(scroll_files)])==12)
                ids.update({item["fileName"]:item["id"] for item in list_media_items(ctx)})
                course_scroll,scroll_items=create("QA Scroll Course",scroll_files)
            if a.scenario in ("nonfirst","section-intent"):
                # Explicit, real stored section order; UUID sorting must not
                # make the identity test accidentally select the first row.
                from course_structure import upsert_course_section, set_course_item_metadata
                section_two = upsert_course_section(ctx, course_live["id"], provider_section_id="owned:chapter:1",
                                                    title="Owned Chapter A", position=1)
                section_one = upsert_course_section(ctx, course_live["id"], provider_section_id="owned:chapter:2",
                                                    title="Owned Chapter B", position=2)
                set_course_item_metadata(ctx, live_items[1]["id"], section_id=section_two["id"],
                                         provider_item_id="owned:lesson:2", provider_position=1)
                set_course_item_metadata(ctx, live_items[0]["id"], section_id=section_one["id"],
                                         provider_item_id="owned:lesson:1", provider_position=2)
                structured = api.items(course_live["id"])
                model_items = {row["id"]: row for row in structured["items"]}
                check("real_structure_orders_nonfirst_and_navigation", [row["id"] for row in structured["sections"]]
                      == [section_two["id"], section_one["id"]]
                      and model_items[live_items[1]["id"]]["nextItemId"] == live_items[0]["id"]
                      and model_items[live_items[0]["id"]]["previousItemId"] == live_items[1]["id"])
            api.set_progress(live_items[1]["id"], {"progressSeconds": 2.25, "completed": False})
            api.set_progress(done_items[0]["id"], {"progressSeconds": 6, "completed": True})
            missing.unlink()
            sync_media_library(ctx, [])
            check("missing_media_real_index_unavailable", resolve_media_item_path(ctx, ids[missing.name]) is None
                  and not api.items(course_missing["id"])["items"][0]["available"])
            pre = {c["id"]: resolve_headless_course_resume(api, c["id"])["resume"] for c in
                   (course_live, course_missing, course_done)}
            check("real_db_resume_contract", pre[course_live["id"]]["state"] == "resume"
                  and pre[course_live["id"]]["item"]["id"] == live_items[1]["id"]
                  and pre[course_live["id"]]["progressSeconds"] == 2.25
                  and pre[course_missing["id"]]["state"] == "empty"
                  and pre[course_done["id"]]["state"] == "completed"
                  and course_workspace.course_database_path(ctx).is_file())
            player_root = ctx.data_dir() / "learning" / "players"
            decision = {"return": False}
            def controlled_opener(uri):
                u = urlsplit(uri)
                assert u.scheme == "file" and not u.netloc and not u.query and not u.fragment
                page = Path(unquote(u.path)).resolve()
                assert page.is_relative_to(player_root) and page.is_file()
                doc = page.read_text(encoding="utf-8")
                parsed = PlayerAudit()
                parsed.feed(doc)
                assert len(parsed.media) == 1
                tag, attrs = parsed.media[0]
                receipt = {"decision": decision["return"], "ownedPlayerName": page.name, "pageSha256": sha(page),
                           "isVideo": tag == "video", "localSourceExact": attrs.get("src") == second.resolve().as_uri(),
                           "controls": "controls" in attrs, "noAutoplay": "autoplay" not in attrs,
                           "savedTimeExact": "currentTime=2.250" in doc,
                           "localOnlyCSP": len(parsed.csp) == 1 and "media-src file:" in parsed.csp[0]
                               and "connect-src 'none'" in parsed.csp[0] and "default-src 'none'" in parsed.csp[0],
                           "onlyOwnedResource": parsed.resource_attributes == [second.resolve().as_uri()]}
                report["handoffReceipts"].append(receipt)
                return decision["return"]

            def reject_network(*_args, **_kwargs):
                report["unexpectedNetwork"].append("network attempted")
                raise AssertionError("R126: no external network")

            h = runpy.run_path(str(source / "scripts/test-native-media-cleanup-batch-ui.py"))
            descendants, bounds = h["descendants"], h["bounds"]
            root = tk.Tk()
            root.tk.call("tk", "scaling", a.tk_scale)
            root.geometry("1200x800+0+0")
            root.report_callback_exception = lambda *exc: report["callbackErrors"].append(str(exc[1]))
            # The exact production EngineWindow build_ui style startup,
            # without spawning an unrelated bridge/downloader. The actual
            # Learning Center entry below is likewise built by production.
            import desktop_native_v17 as native
            import desktop_ui as desktop_ui
            # install_native_desktop_v17 injects this same facade before its
            # build_ui calls the shared style function. Avoid installing
            # the unrelated bridge/worker/window hooks in this fixture.
            native.ui = desktop_ui
            root.configure(bg=desktop_ui.BG)
            root.option_add("*Font", "{Segoe UI} 11")
            native._configure_styles(root)
            style = ttk.Style(root)
            report["productionStyleInitialization"] = {"themeMode":str(native.THEME_MODE),
                "ttkTheme":str(style.theme_use()), "optionFont":str(root.option_get("font","Font")),
                "treeField":str(style.lookup("Treeview","fieldbackground")), "treeFont":str(style.lookup("Treeview","font")),
                "treeRowHeight":str(style.lookup("Treeview","rowheight")),
                "comboBackground":str(style.lookup("TCombobox","fieldbackground")),
                "notebookBackground":str(style.lookup("TNotebook.Tab","background"))}
            check("real_production_style_initialization",
                  Path(native.__file__).resolve().is_relative_to(source) and native.THEME_MODE==a.theme
                  and bool(root.option_get("font","Font")))
            root._advanced_panel=tk.Frame(root,bg=desktop_ui.BG)
            root._advanced_panel.pack(fill="x",padx=18,pady=16)
            desktop_learning._add_learning_entry(root,ctx)
            root.update()
            pointer = h["Pointer"]()
            def settle(seconds=.12):
                until = time.monotonic() + seconds
                while time.monotonic() < until:
                    root.update()
                    time.sleep(.004)

            with patch.object(desktop_course_resume.webbrowser, "open_new_tab", side_effect=controlled_opener), patch.object(
                    socket, "getaddrinfo", side_effect=reject_network), patch.object(socket, "create_connection",
                    side_effect=reject_network), patch.object(socket.socket, "connect", side_effect=reject_network), patch.object(
                    socket.socket, "connect_ex", side_effect=reject_network):
                # Actual production entry button invokes _show_learning;
                # its navigation tab is built by the same production code.
                entry_button=next(w for w in descendants(root._advanced_panel)
                                  if isinstance(w,tk.Button) and w.cget("text")=="打开学习中心")
                root.focus_force()
                settle(.1)
                pointer.click(entry_button)
                settle(.2)
                dialog = root._learning_workspace_window
                check("production_learning_entry_actual_click", bool(dialog.winfo_exists() and dialog.winfo_viewable()))
                dialog.geometry(a.geometry + "+5+5")
                dialog.focus_force()
                settle(.3)
                notebook = next(w for w in descendants(dialog) if isinstance(w, ttk.Notebook))
                nav_id = next(tab for tab in notebook.tabs() if notebook.tab(tab, "text") == "导航 / 字幕")
                nav_index = notebook.index(nav_id)

                def click_xy(x, y):
                    assert 0 <= x < root.winfo_screenwidth() and 0 <= y < root.winfo_screenheight()
                    assert pointer.xtst.XTestFakeMotionEvent(pointer.d, -1, int(x), int(y), 0)
                    assert pointer.xtst.XTestFakeButtonEvent(pointer.d, 1, 1, 0)
                    assert pointer.xtst.XTestFakeButtonEvent(pointer.d, 1, 0, 0)
                    pointer.x11.XSync(pointer.d, 0)

                # Resolve the actual notebook tab from its native geometry,
                # then use real XTest. No fabricated virtual selection.
                candidates = []
                for y in range(2, min(notebook.winfo_height(), 75), 3):
                    xs = []
                    for x in range(2, notebook.winfo_width()-2, 4):
                        try:
                            if notebook.index(f"@{x},{y}") == nav_index:
                                xs.append(x)
                        except tk.TclError:
                            pass
                    if xs:
                        candidates.append((len(xs), y, xs))
                assert candidates, "real navigation tab not reachable"
                _, y, xs = max(candidates)
                click_xy(notebook.winfo_rootx() + xs[len(xs)//2], notebook.winfo_rooty() + y)
                settle(.2)
                assert notebook.select() == nav_id
                tab = dialog.nametowidget(nav_id)
                combos = [w for w in descendants(tab) if isinstance(w, ttk.Combobox)]
                assert len(combos) == 2
                course_combo = combos[0]
                tree = next(w for w in descendants(tab) if isinstance(w, ttk.Treeview))
                action = next(w for w in descendants(tab) if isinstance(w, tk.Button) and w.cget("text") == "继续学习")
                labels = [w for w in action.master.winfo_children() if isinstance(w, tk.Label) and w.cget("textvariable")]
                assert len(labels) == 1
                status_label = labels[0]
                check("actual_native_navigation_tab_and_button", bool(tab.winfo_viewable() and action.winfo_viewable()))
                import tkinter.font as tkfont
                tree_style=str(tree.cget("style"))
                notebook_style=str(notebook.cget("style"))
                combo_style=str(course_combo.cget("style"))
                tree_font=style.lookup(tree_style,"font") or "TkDefaultFont"
                row_metrics=tkfont.Font(master=tree,font=tree_font)
                report["learningStyle"]={"treeStyle":tree_style,"treeField":str(style.lookup(tree_style,"fieldbackground")),
                    "treeForeground":str(style.lookup(tree_style,"foreground")),
                    "rowHeight":int(style.lookup(tree_style,"rowheight")),"lineHeight":row_metrics.metrics("linespace"),
                    "notebookStyle":notebook_style,"notebookSelected":str(style.lookup(notebook_style+".Tab","background",("selected",))),
                    "comboStyle":combo_style,"comboField":str(style.lookup(combo_style,"fieldbackground",("readonly",))),
                    "comboForeground":str(style.lookup(combo_style,"foreground",("readonly",)))}
                check("learning_local_theme_and_native_row_height", tree_style.startswith("Galaxy.LearningNav.")
                    and notebook_style.startswith("Galaxy.Learning.") and combo_style.startswith("Galaxy.LearningNav.")
                    and str(style.lookup(tree_style,"fieldbackground"))==desktop_ui.PANEL_3
                    and str(style.lookup(tree_style,"foreground"))==desktop_ui.TEXT
                    and int(style.lookup(tree_style,"rowheight"))>=row_metrics.metrics("linespace")+6
                    and str(style.lookup(notebook_style+".Tab","background",("selected",)))==desktop_ui.COLOR["selection_fill"]
                    and str(style.lookup(combo_style,"fieldbackground",("readonly",)))==desktop_ui.PANEL_3
                    and str(style.lookup(combo_style,"foreground",("readonly",)))==desktop_ui.TEXT)
                intro_widgets=[w for w in descendants(dialog) if isinstance(w,tk.Label) and w.winfo_viewable()
                    and (str(w.cget("text")).startswith("授权课程下载") or
                         str(w.cget("text")).startswith(("快速跳转章节","章节课时跳转")))]
                check("learning_intro_text_wholly_visible",len(intro_widgets)==2 and all(
                    w.winfo_width()>=w.winfo_reqwidth() and w.winfo_height()>=w.winfo_reqheight() for w in intro_widgets))
                def displayed_lessons():
                    return tuple(iid for section in tree.get_children() for iid in tree.get_children(section)
                                 if iid.startswith("item:"))

                def physical_rows():
                    rows = []
                    for iid in displayed_lessons():
                        box = tree.bbox(iid, "#0")
                        full = False
                        if box:
                            x,y,w,h = box
                            probe_x = x + min(w-2, 44)
                            px,py = tree.winfo_rootx()+probe_x, tree.winfo_rooty()+y+h//2
                            full = bool(w>2 and h>2 and 0<=y<y+h<=tree.winfo_height()
                                and 0<=probe_x<tree.winfo_width()
                                and tree.identify_row(y+1)==iid and tree.identify_row(y+h-2)==iid
                                and root.winfo_containing(px,py) is tree)
                        rows.append({"iid":iid, "title":tree.item(iid,"text"), "bbox":list(box) if box else [],
                                     "wholeRowVisible":full})
                    return rows

                def snapshot():
                    text = str(status_label.getvar(status_label.cget("textvariable")))
                    return {"label": text, "widgetText": str(status_label.cget("text")),
                            "selection": list(tree.selection()), "cursor": str(tree.focus()),
                            "focusWidget": str(root.tk.call("focus")),
                            "course": course_combo.get(), "section": combos[1].get(), "statusBounds": list(bounds(status_label)),
                            "statusRequiredWidth": status_label.winfo_reqwidth(), "statusWidth": status_label.winfo_width(),
                            "statusRequiredHeight": status_label.winfo_reqheight(), "statusHeight": status_label.winfo_height(),
                            "statusWraplength": str(status_label.cget("wraplength")),
                            "statusViewable": bool(status_label.winfo_viewable()),
                            "statusCenterHit": root.winfo_containing(
                                (bounds(status_label)[0]+bounds(status_label)[2])//2,
                                (bounds(status_label)[1]+bounds(status_label)[3])//2) is status_label,
                            "treeBounds":list(bounds(tree)), "lessonRows":physical_rows(),
                            "actionBounds":[{"label":str(w.cget("text")), "bounds":list(bounds(w)),
                                "requiredWidth":w.winfo_reqwidth(), "width":w.winfo_width(),
                                "mapped":bool(w.winfo_viewable()), "enabled":str(w.cget("state"))!="disabled",
                                "hit":root.winfo_containing((bounds(w)[0]+bounds(w)[2])//2,
                                                            (bounds(w)[1]+bounds(w)[3])//2) is w}
                                for w in action.master.winfo_children() if isinstance(w,tk.Button)]}

                def screenshot(name):
                    box = bounds(dialog)
                    assert 0 <= box[0] < box[2] <= root.winfo_screenwidth() and 0 <= box[1] < box[3] <= root.winfo_screenheight(), box
                    filename = name + ".png"
                    ImageGrab.grab(xdisplay=os.environ["DISPLAY"], bbox=box).save(out / filename)
                    report["screenshots"].append(filename)

                def choose_course(course):
                    choices = tuple(course_combo.cget("values"))
                    expected = next(x for x in choices if x.split(". ", 1)[-1] == course["name"])
                    index = choices.index(expected)
                    if course_combo.get() != expected:
                        # Select the real Tcl-owned dropdown item by its
                        # native bbox, not a keyboard indexing assumption.
                        course_combo.focus_force()
                        settle(.05)
                        l, t, r, b = bounds(course_combo)
                        assert course_combo.winfo_containing(r-9, (t+b)//2) is course_combo
                        click_xy(r-9, (t+b)//2)
                        settle(.12)
                        popup = root.tk.call("ttk::combobox::PopdownWindow", str(course_combo))
                        assert int(root.tk.call("winfo", "viewable", popup))

                        def tcl_children(path):
                            for child in root.tk.splitlist(root.tk.call("winfo", "children", path)):
                                yield child
                                yield from tcl_children(child)

                        lb = next(c for c in tcl_children(popup) if root.tk.call("winfo", "class", c) == "Listbox")
                        assert int(root.tk.call("winfo", "viewable", lb))
                        actual_entry = str(root.tk.call(lb, "get", index))
                        assert actual_entry == expected, (actual_entry, expected)
                        root.tk.call(lb, "see", index)
                        settle(.05)
                        x, y, w, h = map(int, root.tk.splitlist(root.tk.call(lb, "bbox", index)))
                        px = int(root.tk.call("winfo", "rootx", lb)) + x + min(w-1, 20)
                        py = int(root.tk.call("winfo", "rooty", lb)) + y + h//2
                        assert str(root.tk.call("winfo", "containing", px, py)) == str(lb)
                        assert int(root.tk.call(lb, "nearest", py-int(root.tk.call("winfo", "rooty", lb)))) == index
                        click_xy(px, py)
                        settle(.15)
                        report.setdefault("courseSelectionInputs", []).append({
                            "nativePopupEntry": actual_entry, "targetIndex": index, "bbox": [x,y,w,h],
                            "physicalPoint": [px,py], "observedValue": course_combo.get(),
                            "observedIndex": course_combo.current()})
                    assert course_combo.current() == index and course_combo.get() == expected, (course_combo.get(), expected)
                    return expected

                def choose_item(item):
                    return choose_row("item:" + item["id"])

                def choose_row(iid):
                    assert tree.exists(iid), (iid, tree.get_children())
                    tree.see(iid)
                    settle(.06)
                    x, y, w, height = tree.bbox(iid, "#0")
                    px, py = tree.winfo_rootx() + x + min(w-2, 44), tree.winfo_rooty() + y + height//2
                    assert tree.winfo_containing(px, py) is tree and tree.identify_row(y+height//2) == iid
                    click_xy(px, py)
                    settle(.10)
                    assert tree.selection() == (iid,) and tree.focus() == iid
                    return iid

                def page_snapshot():
                    return {p.name: sha(p) for p in player_root.glob("*.html")} if player_root.is_dir() else {}

                def scene(name, course, item, should_open, accepted, expected_text, *, bounded=False, selected_iid=None):
                    selected_course = choose_course(course)
                    identity = choose_row(selected_iid) if selected_iid is not None else choose_item(item)
                    decision["return"] = accepted
                    before_state = snapshot()
                    files_before = page_snapshot()
                    before_calls = len(report["handoffReceipts"])
                    assert str(action.cget("state")) != "disabled"
                    screenshot(name + "-before")
                    pointer.click(action)
                    settle(.22)
                    after = snapshot()
                    screenshot(name + "-after-220ms")
                    settle(.85)
                    later = snapshot()
                    screenshot(name + "-after-1s")
                    receipt_delta = len(report["handoffReceipts"]) - before_calls
                    files_after = page_snapshot()
                    report["cases"][name] = {"expectedFeedback": expected_text, "expectedSelection": identity,
                        "before": before_state, "after220ms": after, "after1s": later, "receiptDelta": receipt_delta,
                        "playerFilesBefore": files_before, "playerFilesAfter": files_after}
                    check(name + "_real_action_handoff_count", receipt_delta == int(should_open))
                    if not bounded:
                        check(name + "_feedback_retained_native_visible_label",
                              all(s["statusViewable"] and s["label"] == expected_text for s in (after, later)))
                    else:
                        check(name+"_bounded_visible_feedback_explicit_disclosure",
                              all(s["statusViewable"] and s["label"].startswith("已请求打开课程播放器")
                                  and ("查看完整反馈" in s["label"] or s["label"]==expected_text)
                                  for s in (after,later)))
                    check(name + "_exact_selection_and_cursor_retained",
                          all(s["selection"] == [identity] and s["cursor"] == identity and s["course"] == selected_course
                              for s in (after, later)))
                    dx, dy, dr, db = bounds(dialog)
                    check(name + "_feedback_native_text_fits_and_not_covered",
                          all(s["statusViewable"] and s["statusCenterHit"]
                              and s["statusWidth"] >= s["statusRequiredWidth"]
                              and s["statusHeight"] >= s["statusRequiredHeight"]
                              and dx <= s["statusBounds"][0] < s["statusBounds"][2] <= dr
                              and dy <= s["statusBounds"][1] < s["statusBounds"][3] <= db
                              for s in (after, later)))
                    check(name+"_physical_complete_lesson_rows",
                          all(sum(r["wholeRowVisible"] for r in snap["lessonRows"])>=min(2,len(snap["lessonRows"]))
                              for snap in (after,later)))
                    check(name+"_four_primary_buttons_native_targets",
                          all(len(snap["actionBounds"])==4 and all(w["mapped"] and w["hit"]
                              and w["width"]>=w["requiredWidth"] and w["bounds"][3]-w["bounds"][1]>=44
                              for w in snap["actionBounds"]) for snap in (after,later)))
                    if should_open:
                        receipt = report["handoffReceipts"][-1] if receipt_delta == 1 else {}
                        check(name + "_actual_player_publication_owned_local_only",
                              receipt.get("decision") == accepted and receipt.get("ownedPlayerName") == ids[second.name] + ".html"
                              and all(receipt.get(k) for k in ("isVideo", "localSourceExact", "controls", "noAutoplay",
                                                               "savedTimeExact", "localOnlyCSP", "onlyOwnedResource")))
                    else:
                        check(name + "_no_player_created_or_changed", files_before == files_after)

                if a.scenario == "standard":
                    scene("browser-rejected", course_live, live_items[1], True, False, "未能打开课程播放器")
                    scene("browser-request-accepted", course_live, live_items[1], True, True,
                          "已请求打开课程播放器（从 2 秒位置，待手动播放）：Owned lesson two")
                    scene("no-local-media", course_missing, missing_items[0], False, False, "没有可播放的本地课时")
                    scene("course-completed", course_done, done_items[0], False, False, "课程已完成")
                elif a.scenario == "nonfirst":
                    selected_course_name = choose_course(course_live)
                    target_row = "item:" + live_items[1]["id"]
                    intended_row = "item:" + live_items[0]["id"]
                    assert displayed_lessons() == (target_row, intended_row), physical_rows()
                    check("native_real_nonfirst_row_order", displayed_lessons() == (target_row, intended_row))
                    assert choose_item(live_items[0]) == intended_row
                    previous = next(w for w in action.master.winfo_children() if isinstance(w,tk.Button)
                                    and w.cget("text") == "← 上一课")
                    following = next(w for w in action.master.winfo_children() if isinstance(w,tk.Button)
                                     and w.cget("text") == "下一课 →")
                    screenshot("nonfirst-explicit-intent")
                    check("nonfirst_previous_available_next_disabled",
                          previous.cget("state") != "disabled" and following.cget("state") == "disabled")
                    pointer.click(previous)
                    settle(.18)
                    after_prev = snapshot()
                    screenshot("previous-exact-target")
                    check("previous_exact_identity_course_no_launch", after_prev["selection"] == [target_row]
                          and after_prev["cursor"] == target_row and after_prev["course"] == selected_course_name
                          and not report["handoffReceipts"] and following.cget("state") != "disabled"
                          and previous.cget("state") == "disabled")
                    pointer.click(following)
                    settle(.18)
                    after_next = snapshot()
                    screenshot("next-exact-nonfirst")
                    check("next_exact_identity_course_no_launch", after_next["selection"] == [intended_row]
                          and after_next["cursor"] == intended_row and after_next["course"] == selected_course_name
                          and not report["handoffReceipts"])
                    report["realNavigationEvidence"] = {"displayedOrder":[target_row,intended_row],
                        "initialIntent":intended_row,"courseResumeTarget":target_row,
                        "previous":after_prev,"next":after_next}
                    # Course resume, not 'play selected lecture': the actual
                    # saved target remains lesson two, but the user's live
                    # selection of the second row is a distinct UI intent.
                    assert displayed_lessons()[1] == intended_row
                    scene("nonfirst-course-resume", course_live, live_items[0], True, True,
                          "已请求打开课程播放器（从 2 秒位置，待手动播放）：Owned lesson two")
                    observed = report["cases"]["nonfirst-course-resume"]
                    states = [observed["after220ms"], observed["after1s"]]
                    check("nonfirst_navigation_controls_same_identity",
                          all({w["label"]:w["enabled"] for w in snap["actionBounds"]} ==
                              {"继续学习":True,"下一课 →":False,"← 上一课":True,"刷新":True}
                              for snap in states))
                    check("nonfirst_settled_focus_not_stolen",
                          bool(states[0]["focusWidget"]) and states[0]["focusWidget"]==states[1]["focusWidget"])
                elif a.scenario == "selection-visual":
                    course_name=choose_course(course_live)
                    selected=choose_item(live_items[1])
                    assert tree.selection()==(selected,) and str(root.tk.call("focus"))==str(tree)
                    rows=physical_rows()
                    other=next(r["iid"] for r in rows if r["iid"]!=selected)
                    assert len(rows)==2 and all(r["wholeRowVisible"] for r in rows),rows
                    target_bg=desktop_ui.ACCENT if a.theme=="dark" else desktop_ui.COLOR["selection_fill"]
                    target_fg=desktop_ui.BG if a.theme=="dark" else desktop_ui.COLOR["selection_text"]

                    def rgb(color):
                        return tuple(channel//257 for channel in root.winfo_rgb(color))

                    def luminance(rgb_):
                        channels=[v/255 for v in rgb_]
                        return sum(weight*(v/12.92 if v<=.04045 else ((v+.055)/1.055)**2.4)
                                   for weight,v in zip((.2126,.7152,.0722),channels))

                    def contrast(one,two):
                        dark,light=sorted((luminance(one),luminance(two)))
                        return (light+.05)/(dark+.05)

                    def capture_selection(name,focused):
                        actual_focus=str(root.tk.call("focus"))
                        assert (actual_focus==str(tree))==focused and tree.selection()==(selected,) and tree.focus()==selected
                        dbox=bounds(dialog)
                        picture=ImageGrab.grab(xdisplay=os.environ["DISPLAY"],bbox=dbox).convert("RGB")
                        filename=name+".png"
                        picture.save(out/filename)
                        report["screenshots"].append(filename)
                        evidence={}
                        for role,iid,bg,fg in (("selected",selected,target_bg,target_fg),
                                                ("ordinary",other,desktop_ui.PANEL_3,desktop_ui.TEXT)):
                            x,y,w,h=tree.bbox(iid,"#0")
                            assert h>12 and w>90 and y>=0 and y+h<=tree.winfo_height()
                            origin_x=tree.winfo_rootx()-dbox[0]+x
                            origin_y=tree.winfo_rooty()-dbox[1]+y
                            # Blank area far from the short real lesson
                            # titles, cell edges and possible focus outlines.
                            blank=(origin_x+w-38,origin_y+h//2-4,origin_x+w-22,origin_y+h//2+4)
                            pixels=list(picture.crop(blank).getdata())
                            background,count=Counter(pixels).most_common(1)[0]
                            # The actual visible glyph stroke must contain
                            # pixels of the intended foreground, not merely
                            # a nominal style declaration.
                            text_box=(origin_x+4,origin_y+4,origin_x+w-42,origin_y+h-4)
                            expected_fg=rgb(fg)
                            glyph=[v for v in picture.crop(text_box).getdata()
                                   if max(abs(a-b) for a,b in zip(v,expected_fg))<=3]
                            actual_fg,glyph_count=Counter(glyph).most_common(1)[0] if glyph else ((0,0,0),0)
                            measured_contrast=contrast(background,actual_fg) if glyph_count else 0
                            evidence[role]={"iid":iid,"bbox":list(tree.bbox(iid,"#0")),"blankPixelBox":blank,
                                "backgroundRGB":background,"dominantRatio":count/len(pixels),"expectedBG":rgb(bg),
                                "textPixelBox":text_box,"glyphRGB":actual_fg,"expectedFG":expected_fg,
                                "glyphPixels":len(glyph),"textContrast":measured_contrast}
                            check(name+"_"+role+"_actual_background",background==rgb(bg) and count/len(pixels)>=.95)
                            check(name+"_"+role+"_actual_glyph_contrast_4_5",glyph_count>0 and measured_contrast>=4.5)
                        ratio=contrast(evidence["selected"]["backgroundRGB"],evidence["ordinary"]["backgroundRGB"])
                        check(name+"_selection_indicator_actual_pixel_contrast_3",ratio>=3)
                        report.setdefault("selectionPixelEvidence",{})[name]={"focus":actual_focus,
                            "selectedIid":selected,"cursor":str(tree.focus()),"course":course_name,
                            "selectionContrast":ratio,"rows":evidence}
                    capture_selection("selection-focused",True)
                    pointer.key("Tab")
                    settle(.2)
                    capture_selection("selection-unfocused",False)
                    check("selection_visual_retains_identity_without_launch",tree.selection()==(selected,)
                          and tree.focus()==selected and course_combo.get()==course_name and not report["handoffReceipts"])
                elif a.scenario == "section-intent":
                    choose_course(course_live)
                    intended_section="section:"+section_one["id"]
                    assert intended_section in tree.get_children() and tree.item(intended_section,"text").startswith("Owned Chapter B")
                    assert choose_row(intended_section)==intended_section
                    before_section=snapshot()
                    report["sectionSelectionEvidence"]={"section":intended_section,"before":before_section,
                        "actualCourseId":course_live["id"],"resumeItem":live_items[1]["id"]}
                    scene("section-intent-course-resume",course_live,None,True,True,
                          "已请求打开课程播放器（从 2 秒位置，待手动播放）：Owned lesson two",selected_iid=intended_section)
                    observed=report["cases"]["section-intent-course-resume"]
                    check("section_intent_controls_not_retargeted",
                          all({w["label"]:w["enabled"] for w in snap["actionBounds"]}==
                              {"继续学习":True,"下一课 →":False,"← 上一课":False,"刷新":True} and
                              snap["selection"]==[intended_section] and snap["cursor"]==intended_section
                              and "Owned Chapter B" in snap["section"]
                              for snap in (observed["before"],observed["after220ms"],observed["after1s"])))
                elif a.scenario in ("long-feedback","long-feedback-300"):
                    if a.scenario=="long-feedback":
                        assert len(long_title)==160
                        check("real_resume_title_160_cjk", pre[course_live["id"]]["item"]["title"] == long_title)
                    else:
                        assert len(title_300)==300 and title_300.endswith(sentinel)
                        check("real_resume_canonical_title_300_with_unique_tail",
                              pre[course_live["id"]]["item"]["title"]==title_300)
                    scene("long-feedback-pressure", course_live, live_items[1], True, True,
                          "已请求打开课程播放器（从 2 秒位置，待手动播放）：" + test_title,bounded=True)
                    observed = report["cases"]["long-feedback-pressure"]
                    frames = [observed["after220ms"], observed["after1s"]]
                    check("long_feedback_native_label_whole_visible",
                          all(s["statusViewable"] and s["statusCenterHit"]
                              and s["statusWidth"]>=s["statusRequiredWidth"]
                              and s["statusHeight"]>=s["statusRequiredHeight"] for s in frames))
                    # Do not accept the abbreviated text unless the actual
                    # user can open and read the exact original feedback.
                    assert "查看完整反馈" in frames[-1]["label"]
                    identity_before=tuple(tree.selection()),str(tree.focus())
                    pointer.click(status_label)
                    settle(.22)
                    details=next(w for w in descendants(dialog) if isinstance(w,tk.Toplevel)
                                 and w.title()=="完整课程播放反馈" and w.winfo_viewable())
                    text=next(w for w in descendants(details) if isinstance(w,tk.Text))
                    check("long_feedback_mouse_exact_readonly_full_text",text.get("1.0","end-1c")==observed["expectedFeedback"]
                          and str(text.cget("state"))=="disabled" and text.winfo_viewable())
                    detail_path=out/"long-feedback-full-text-mouse.png"
                    ImageGrab.grab(xdisplay=os.environ["DISPLAY"],bbox=bounds(details)).save(detail_path)
                    report["screenshots"].append(detail_path.name)
                    if a.scenario=="long-feedback-300":
                        # Inspect the unique actual last characters by
                        # physical wheel scrolling, not merely Text.get().
                        original_view=text.yview()
                        assert original_view[1]<1,original_view
                        pointer.click(text)
                        for _ in range(40):
                            pointer.xtst.XTestFakeButtonEvent(pointer.d,5,1,0)
                            pointer.xtst.XTestFakeButtonEvent(pointer.d,5,0,0)
                        pointer.x11.XSync(pointer.d,0)
                        settle(.2)
                        end_view=text.yview()
                        pos=text.search(sentinel,"1.0",stopindex="end")
                        assert pos
                        tail_box=[text.bbox(pos),text.bbox(f"{pos}+{len(sentinel)-1}c")]
                        tail_visible=all(b and 0<=b[0]<b[0]+b[2]<=text.winfo_width()
                                         and 0<=b[1]<b[1]+b[3]<=text.winfo_height() for b in tail_box)
                        check("canonical_300_tail_actual_wheel_visible",end_view[0]>original_view[0] and end_view[1]==1 and tail_visible)
                        report["fullTitleTailEvidence"]={"sentinel":sentinel,"before":original_view,"after":end_view,"tailBboxes":tail_box}
                        detail_path=out/"long-feedback-300-tail-visible.png"
                        ImageGrab.grab(xdisplay=os.environ["DISPLAY"],bbox=bounds(details)).save(detail_path)
                        report["screenshots"].append(detail_path.name)
                    else:
                        pointer.click(text)
                    settle(.05)
                    focus_before_close=str(root.tk.call("focus"))
                    assert focus_before_close==str(details) or focus_before_close.startswith(str(details)+".")
                    close_button=next(w for w in descendants(details) if isinstance(w,tk.Button) and w.cget("text")=="关闭")
                    pointer.click(close_button)
                    settle(.15)
                    check("full_feedback_real_close_returns_focus_to_trigger",
                          not details.winfo_exists() and str(root.tk.call("focus"))==str(status_label))
                    assert not details.winfo_exists() and str(root.tk.call("focus"))==str(status_label)
                    # No focus_force between close and repeat activation:
                    # the actual returned keyboard focus must own Return.
                    pointer.key("Return")
                    settle(.18)
                    details=next(w for w in descendants(dialog) if isinstance(w,tk.Toplevel)
                                 and w.title()=="完整课程播放反馈" and w.winfo_viewable())
                    text=next(w for w in descendants(details) if isinstance(w,tk.Text))
                    check("long_feedback_keyboard_exact_full_text",text.get("1.0","end-1c")==observed["expectedFeedback"])
                    detail_path=out/"long-feedback-full-text-keyboard.png"
                    ImageGrab.grab(xdisplay=os.environ["DISPLAY"],bbox=bounds(details)).save(detail_path)
                    report["screenshots"].append(detail_path.name)
                    pointer.click(text)
                    pointer.key("Escape")
                    settle(.15)
                    check("long_feedback_disclosure_close_preserves_identity",not details.winfo_exists()
                          and (tuple(tree.selection()),str(tree.focus()))==identity_before)
                    check("full_feedback_escape_returns_trigger_focus",str(root.tk.call("focus"))==str(status_label))
                    check("long_feedback_two_course_rows_wholly_visible",
                          all(sum(r["wholeRowVisible"] for r in s["lessonRows"]) >= 2 for s in frames))
                    check("long_feedback_all_four_actions_reachable",
                          all(len(s["actionBounds"])==4 and all(w["mapped"] and w["hit"]
                              and w["width"]>=w["requiredWidth"] for w in s["actionBounds"]) for s in frames))
                else:
                    selected_course_name=choose_course(course_scroll)
                    actual_order=displayed_lessons()
                    assert len(actual_order)==12
                    by_iid={"item:"+item["id"]:item for item in scroll_items}
                    identity=choose_item(by_iid[actual_order[0]])
                    scrollbar=next(w for w in tree.master.winfo_children() if isinstance(w,ttk.Scrollbar) and
                                   str(w.cget("orient"))=="vertical")
                    start_view=tree.yview()
                    assert start_view[1]<1 and start_view[0]==0, start_view
                    screenshot("scroll-course-initial")
                    def wheel(button):
                        px=tree.winfo_rootx()+tree.winfo_width()//2
                        py=tree.winfo_rooty()+tree.winfo_height()//2
                        assert root.winfo_containing(px,py) is tree
                        pointer.xtst.XTestFakeMotionEvent(pointer.d,-1,px,py,0)
                        for _ in range(24):
                            pointer.xtst.XTestFakeButtonEvent(pointer.d,button,1,0)
                            pointer.xtst.XTestFakeButtonEvent(pointer.d,button,0,0)
                        pointer.x11.XSync(pointer.d,0)
                        settle(.22)
                    wheel(5)
                    bottom_view=tree.yview()
                    screenshot("scroll-course-bottom")
                    bottom_rows=physical_rows()
                    check("scroll_real_wheel_reaches_bottom_rows_without_selection_change",
                          bottom_view[0]>start_view[0] and bottom_view[1]==1
                          and any(r["iid"]==actual_order[-1] and r["wholeRowVisible"] for r in bottom_rows)
                          and tree.selection()==(identity,) and tree.focus()==identity and course_combo.get()==selected_course_name)
                    check("scrollbar_real_native_visible_fractions",scrollbar.winfo_viewable()
                          and tuple(map(float,scrollbar.get()))==tuple(map(float,bottom_view)))
                    wheel(4)
                    restored_view=tree.yview()
                    screenshot("scroll-course-restored")
                    check("scroll_real_wheel_returns_first_row",restored_view[0]==0
                          and any(r["iid"]==identity and r["wholeRowVisible"] for r in physical_rows())
                          and tree.selection()==(identity,) and tree.focus()==identity)
                    report["scrollViews"]={"start":start_view,"bottom":bottom_view,"returned":restored_view,
                                           "bottomPhysicalRows":bottom_rows}
                check("actual_course_progress_unchanged", all(resolve_headless_course_resume(api, course_id)["resume"] == saved
                      for course_id, saved in pre.items()))
                check("no_unexpected_network_or_callback_errors", not report["unexpectedNetwork"] and not report["callbackErrors"])
                if a.scenario == "standard":
                    check("only_two_controlled_os_handoff_receipts", len(report["handoffReceipts"]) == 2)
                elif a.scenario=="scroll-pressure":
                    check("no_os_handoff_for_scroll",not report["handoffReceipts"])
                elif a.scenario=="selection-visual":
                    check("no_os_handoff_for_selection_visual",not report["handoffReceipts"])
                else:
                    check("only_one_controlled_os_handoff_receipt", len(report["handoffReceipts"]) == 1)
            pointer.close()
            pointer = None
            root.destroy()
            root = None
    except Exception as exc:
        report["errors"].append(type(exc).__name__ + ": " + str(exc))
        print(report["errors"][-1], flush=True)
    finally:
        if pointer is not None:
            pointer.close()
        if root is not None:
            root.destroy()
        report["sourceAfter"] = fingerprint(source)
        check("source_unchanged", report["sourceBefore"] == report["sourceAfter"])
        report["passed"] = bool(report["checks"] and all(report["checks"].values()) and not report["errors"])
        (out / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print("RESULT", sum(report["checks"].values()), "/", len(report["checks"]), flush=True)
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
