"""Real native course-switch failure and stale-navigation contract.

Real SQLite/index and actual production Learning Center/Treeview, driven by
XTest. Only course B's items API read is deliberately failed after A loads.
No playback, downloader, external media or network is permitted.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import runpy
import socket
import subprocess
import sys
import tempfile
import time
import tkinter as tk
from tkinter import ttk
from types import SimpleNamespace
from unittest.mock import patch
from PIL import ImageGrab


def source_identity(source):
    def git(*args):
        return subprocess.check_output(["git", "-C", str(source), *args], text=True).strip()
    return {"commit": git("rev-parse", "HEAD"), "tree": git("rev-parse", "HEAD^{tree}"),
            "clean": not bool(git("status", "--porcelain"))}


def run(args):
    source = args.source.resolve()
    before = source_identity(source)
    assert before["clean"] and (not args.expect_commit or before["commit"] == args.expect_commit)
    assert not args.expect_tree or before["tree"] == args.expect_tree
    sys.path[:0] = [str(source / "scripts"), str(source / "local-engine")]
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    report = {"sourceBefore": before, "scope": __doc__, "contractOnly": args.contract_only,
              "theme": args.theme, "geometry": args.geometry, "scale": args.scale,
              "checks": {}, "cases": {}, "apiCalls": [], "callbackErrors": [],
              "forbiddenCalls": [], "screenshots": [], "passed": False}

    def check(name, value):
        report["checks"][name] = bool(value)
        print("PASS" if value else "FAIL", name, flush=True)

    def forbidden(*_args, **_kwargs):
        report["forbiddenCalls"].append("unexpected network or browser playback")
        raise AssertionError("Only owned local course data allowed")

    root = pointer = None
    try:
        with tempfile.TemporaryDirectory(prefix="owned-course-switch-") as tmp:
            base = Path(tmp)
            from native_test_runtime import isolated_runtime
            os.environ.update(isolated_runtime(base / "runtime"))
            for key, name in (("HOME", "home"), ("XDG_CONFIG_HOME", "config"), ("XDG_CACHE_HOME", "cache"),
                              ("XDG_DATA_HOME", "data-home"), ("XDG_STATE_HOME", "state-home")):
                directory = base / name
                directory.mkdir()
                os.environ[key] = str(directory)
            os.environ.update({key: "http://127.0.0.1:9" for key in (
                "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy")})
            os.environ.update(NO_PROXY="127.0.0.1,localhost", no_proxy="127.0.0.1,localhost")
            from desktop_appearance import save_mode
            save_mode(args.theme)
            import desktop_learning, desktop_course_resume, desktop_learning_navigation, course_workspace
            from headless_learning_api import HeadlessLearningApi, HeadlessLearningApiError
            from media_library import sync_media_library, list_media_items, resolve_media_item_path
            from course_structure import upsert_course_section, set_course_item_metadata

            downloads = base / "downloads"
            downloads.mkdir()
            api = desktop_learning._api(SimpleNamespace(default_download_dir=lambda: downloads))
            ctx = api.context
            assert all(path.resolve().is_relative_to(base) for path in
                       (ctx.data_dir(), ctx.state_dir(), ctx.default_download_dir()))
            # Actual owned files and indexed metadata. They are documents,
            # not a claim of audio/video decode; navigation alone is tested.
            files = {name: downloads / f"owned-{name}.txt" for name in ("A1", "A2", "B1", "B2")}
            for name, path in files.items():
                path.write_text(f"Owned local lesson document {name}\n", encoding="utf-8")
            count = sync_media_library(ctx, [{"state": "completed", "filePath": str(path),
                "fileName": path.name, "label": f"Owned lesson {name}"} for name, path in files.items()])
            ids = {item["fileName"]: item["id"] for item in list_media_items(ctx)}
            check("actual_owned_index_four_files", count == len(files) == len(ids)
                  and all(resolve_media_item_path(ctx, ids[p.name]) == p.resolve() for p in files.values()))

            def create_course(letter):
                course = api.create_course({"name": f"Owned Course {letter}"})["course"]
                section = upsert_course_section(ctx, course["id"], provider_section_id=f"owned:{letter}:chapter",
                                               title=f"Owned {letter} Chapter", position=1)
                items = []
                for i in (1, 2):
                    item = api.add_item(course["id"], {"mediaId": ids[files[f"{letter}{i}"].name]})["item"]
                    set_course_item_metadata(ctx, item["id"], section_id=section["id"],
                                             provider_item_id=f"owned:{letter}:lesson:{i}", provider_position=i)
                    items.append(item["id"])
                return course["id"], items, section["id"]

            # Correctness of the normal API is independently established
            # before we inject one precise, recoverable B read exception.
            course_a, items_a, section_a = create_course("A")
            course_b, items_b, section_b = create_course("B")
            assert course_workspace.course_database_path(ctx).is_file()
            fault = {"active": False}
            actual_items = HeadlessLearningApi.items

            def observed_items(self, course_id, *aa, **kw):
                ident = str(course_id)
                fail = fault["active"] and ident == course_b
                report["apiCalls"].append({"courseId": ident, "failed": fail})
                if fail:
                    raise HeadlessLearningApiError("Owned fixture: B course items read failed")
                return actual_items(self, course_id, *aa, **kw)

            def exact_course(payload, letter, item_ids, section_id):
                rows = sorted(payload["items"], key=lambda item: int(item["sectionItemIndex"]))
                return ([item["id"] for item in rows] == item_ids
                        and [item["title"] for item in rows] == [f"Owned lesson {letter}1", f"Owned lesson {letter}2"]
                        and rows[0]["nextItemId"] == item_ids[1]
                        and rows[1]["previousItemId"] == item_ids[0]
                        and payload["sections"][0]["id"] == section_id)

            with (patch.object(HeadlessLearningApi, "items", observed_items),
                  patch.object(desktop_course_resume.webbrowser, "open_new_tab", forbidden),
                  patch.object(socket, "getaddrinfo", forbidden), patch.object(socket, "create_connection", forbidden),
                  patch.object(socket.socket, "connect", forbidden), patch.object(socket.socket, "connect_ex", forbidden)):
                check("normal_course_a_api_exact", exact_course(api.items(course_a), "A", items_a, section_a))
                check("normal_course_b_api_exact", exact_course(api.items(course_b), "B", items_b, section_b))
                fault["active"] = True
                got_b_failure = False
                try:
                    api.items(course_b)
                except HeadlessLearningApiError as exc:
                    got_b_failure = str(exc) == "Owned fixture: B course items read failed"
                check("controlled_b_items_only_failure", got_b_failure
                      and exact_course(api.items(course_a), "A", items_a, section_a))
                fault["active"] = False
                check("controlled_failure_is_recoverable", exact_course(api.items(course_b), "B", items_b, section_b))
                from headless_learning_resume import resolve_headless_course_resume
                resume_model = resolve_headless_course_resume(api, course_b)["resume"]
                check("real_b_resume_contract_only_documents_no_playable_media",
                      resume_model["courseId"] == course_b and resume_model["state"] == "empty"
                      and resume_model["item"] is None)
                if not args.contract_only:
                    # Actual Learning Center entry and navigation controls.
                    helper = runpy.run_path(str(source / "scripts/test-native-media-cleanup-batch-ui.py"))
                    descendants, bounds = helper["descendants"], helper["bounds"]
                    root = tk.Tk()
                    root.tk.call("tk", "scaling", args.scale)
                    root.geometry("1200x800+0+0")
                    root.report_callback_exception = lambda *exc: report["callbackErrors"].append(str(exc[1]))
                    root.tk.createcommand("bgerror", lambda msg: report["callbackErrors"].append(str(msg)))
                    import desktop_native_v17 as native, desktop_ui
                    native.ui = desktop_ui
                    root.configure(bg=desktop_ui.BG)
                    root.option_add("*Font", "{Segoe UI} 11")
                    native._configure_styles(root)
                    root._advanced_panel = tk.Frame(root, bg=desktop_ui.BG)
                    root._advanced_panel.pack(fill="x", padx=18, pady=16)
                    desktop_learning._add_learning_entry(root, ctx)
                    pointer = helper["Pointer"]()

                    def settle(seconds=.12):
                        until = time.monotonic() + seconds
                        while time.monotonic() < until:
                            root.update()
                            time.sleep(.005)

                    def click_xy(x, y):
                        assert 0 <= x < root.winfo_screenwidth() and 0 <= y < root.winfo_screenheight()
                        assert pointer.xtst.XTestFakeMotionEvent(pointer.d, -1, int(x), int(y), 0)
                        assert pointer.xtst.XTestFakeButtonEvent(pointer.d, 1, 1, 0)
                        assert pointer.xtst.XTestFakeButtonEvent(pointer.d, 1, 0, 0)
                        pointer.x11.XSync(pointer.d, 0)
                        settle(.15)

                    root.focus_force()
                    settle(.20)
                    entry = next(w for w in descendants(root._advanced_panel)
                                 if isinstance(w, tk.Button) and w.cget("text") == "打开学习中心")
                    pointer.click(entry)
                    settle(.2)
                    dialog = root._learning_workspace_window
                    assert dialog.winfo_viewable()
                    dialog.geometry(args.geometry + "+5+5")
                    dialog.focus_force()
                    settle(.3)
                    notebook = next(w for w in descendants(dialog) if isinstance(w, ttk.Notebook))
                    nav_id = next(tab for tab in notebook.tabs() if notebook.tab(tab, "text") == "导航 / 字幕")
                    nav_index = notebook.index(nav_id)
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
                    assert candidates, "actual navigation tab unreachable"
                    _, y, xs = max(candidates)
                    click_xy(notebook.winfo_rootx()+xs[len(xs)//2], notebook.winfo_rooty()+y)
                    assert notebook.select() == nav_id
                    tab = dialog.nametowidget(nav_id)
                    course_combo, section_combo = [w for w in descendants(tab) if isinstance(w, ttk.Combobox)]
                    tree = next(w for w in descendants(tab) if isinstance(w, ttk.Treeview))
                    controls = {str(w.cget("text")): w for w in descendants(tab) if isinstance(w, tk.Button)}
                    prev, following, resume, refresh = [controls[n] for n in ("← 上一课", "下一课 →", "继续学习", "刷新")]
                    status_label = next(w for w in resume.master.winfo_children()
                                        if isinstance(w, tk.Label) and w.cget("textvariable"))

                    def choose_course(letter):
                        choices = tuple(course_combo["values"])
                        label = next(t for t in choices if t.endswith(f"Owned Course {letter}"))
                        index = choices.index(label)
                        course_combo.focus_force()
                        x, y, r, b = bounds(course_combo)
                        assert course_combo.winfo_containing(r-8, (y+b)//2) is course_combo
                        click_xy(r-8, (y+b)//2)
                        pop = str(course_combo.tk.call("ttk::combobox::PopdownWindow", str(course_combo)))
                        assert int(course_combo.tk.call("winfo", "ismapped", pop))
                        def paths(path):
                            for child in course_combo.tk.splitlist(course_combo.tk.call("winfo", "children", path)):
                                yield str(child)
                                yield from paths(child)
                        lb = next(child for child in paths(pop)
                                  if str(course_combo.tk.call("winfo", "class", child)) == "Listbox")
                        course_combo.tk.call(lb, "see", index)
                        settle(.05)
                        x, y, w, h = map(int, course_combo.tk.splitlist(course_combo.tk.call(lb, "bbox", index)))
                        px = int(course_combo.tk.call("winfo", "rootx", lb))+x+min(w-1, 20)
                        py = int(course_combo.tk.call("winfo", "rooty", lb))+y+h//2
                        assert str(course_combo.tk.call("winfo", "containing", px, py)) == lb
                        click_xy(px, py)
                        assert course_combo.current() == index and course_combo.get() == label, (course_combo.get(),label)

                    def lessons():
                        return [row for section in tree.get_children() for row in tree.get_children(section)
                                if row.startswith("item:")]

                    def snapshot():
                        return {"course": course_combo.get(), "section": section_combo.get(),
                                "sectionChoices": list(section_combo["values"]),
                                "sectionDisabled": section_combo.instate(["disabled"]),
                                "allRootRows": list(tree.get_children()), "rows": lessons(),
                                "titles": [str(tree.item(iid,"text")) for iid in lessons()],
                                "selection": list(tree.selection()), "cursor": str(tree.focus()),
                                "status": str(status_label.getvar(status_label.cget("textvariable"))),
                                "actions": {name: {"enabled": str(button.cget("state"))!="disabled",
                                                   "viewable": bool(button.winfo_viewable()), "bounds": list(bounds(button))}
                                            for name, button in controls.items()}}

                    def cleared_with_retry(state):
                        return (state["course"].endswith("Owned Course B")
                                and not state["allRootRows"] and not state["rows"]
                                and not state["sectionChoices"] and not state["section"]
                                and state["sectionDisabled"]
                                and not state["selection"] and not state["cursor"]
                                and all(state["actions"][name]["viewable"] for name in
                                        ("← 上一课", "下一课 →", "继续学习", "刷新"))
                                and not state["actions"]["← 上一课"]["enabled"]
                                and not state["actions"]["下一课 →"]["enabled"]
                                and state["actions"]["继续学习"]["enabled"]
                                and state["actions"]["刷新"]["enabled"])

                    def shot(tag):
                        settle(.05)
                        path = out / f"{tag}.png"
                        ImageGrab.grab(xdisplay=os.environ["DISPLAY"], bbox=bounds(dialog)).save(path)
                        report["screenshots"].append(path.name)

                    def click_lesson(iid):
                        tree.see(iid)
                        settle(.08)
                        x, y, w, h = tree.bbox(iid, "#0")
                        px, py = tree.winfo_rootx()+x+min(w-2, 44), tree.winfo_rooty()+y+h//2
                        assert tree.winfo_containing(px, py) is tree and tree.identify_row(y+h//2) == iid
                        click_xy(px, py)
                        assert tree.selection() == (iid,) and tree.focus() == iid

                    a_rows = ["item:"+ident for ident in items_a]
                    b_rows = ["item:"+ident for ident in items_b]
                    choose_course("A")
                    click_lesson(a_rows[0])
                    a_state = snapshot()
                    report["cases"]["loaded_a"] = a_state
                    check("a_selected_real_first_lesson_and_next_enabled", sorted(a_state["rows"]) == sorted(a_rows)
                          and a_state["selection"] == [a_rows[0]] and a_state["actions"]["下一课 →"]["enabled"])
                    shot("01-a-success")

                    fault["active"] = True
                    before_calls = len(report["apiCalls"])
                    choose_course("B")
                    failed = snapshot()
                    report["cases"]["failed_b"] = failed
                    check("b_selection_actually_failed", failed["course"].endswith("Owned Course B")
                          and {"courseId": course_b, "failed": True} in report["apiCalls"][before_calls:]
                          and failed["status"] == "课程导航读取失败")
                    check("failed_b_does_not_show_unrelated_a_rows", not set(a_rows).intersection(failed["rows"])
                          and not any("Owned A Chapter" in name for name in failed["sectionChoices"]))
                    check("failed_b_no_stale_selection_or_cursor", not failed["selection"] and not failed["cursor"])
                    check("failed_b_stale_nav_actions_disabled", not failed["actions"]["← 上一课"]["enabled"]
                          and not failed["actions"]["下一课 →"]["enabled"])
                    check("failed_b_all_stale_rows_section_and_navigation_cleared_retry_controls_remain", cleared_with_retry(failed))
                    shot("02-b-failed")

                    # Real physical click of the original Next control,
                    # even when disabled. Never invoke a private command.
                    assert following.winfo_viewable()
                    x, y, r, b = bounds(following)
                    assert root.winfo_containing((x+r)//2, (y+b)//2) is following
                    click_xy((x+r)//2, (y+b)//2)
                    after_next = snapshot()
                    report["cases"]["clicked_next_after_b_failure"] = after_next
                    check("failed_b_next_click_cannot_operate_old_a_lesson",
                          not set(a_rows).intersection(after_next["selection"])
                          and after_next["selection"] == failed["selection"]
                          and after_next["cursor"] == failed["cursor"]
                          and after_next["status"] == "课程导航读取失败")
                    shot("03-b-failed-next")

                    fault["active"] = False
                    pointer.click(refresh)
                    settle(.2)
                    recovered = snapshot()
                    report["cases"]["recovered_b"] = recovered
                    check("refresh_recovers_exact_b_rows", recovered["course"].endswith("Owned Course B")
                          and sorted(recovered["rows"]) == sorted(b_rows)
                          and recovered["selection"] and recovered["selection"][0] in b_rows)
                    click_lesson(b_rows[0])
                    check("recovered_b_first_lesson_next_enabled", str(following.cget("state")) != "disabled")
                    shot("04-b-recovered")
                    pointer.click(following)
                    settle(.15)
                    check("recovered_b_next_operates_b_identity_only",
                          tree.selection() == (b_rows[1],) and tree.focus() == b_rows[1])
                    # Same-course failure must not leave the old B second
                    # lesson or its previous control looking current either.
                    fault["active"] = True
                    before_calls = len(report["apiCalls"])
                    pointer.click(refresh)
                    settle(.2)
                    same_failed = snapshot()
                    report["cases"]["same_b_refresh_failed"] = same_failed
                    check("same_b_refresh_observes_actual_failure_and_clears_old_b",
                          {"courseId": course_b, "failed": True} in report["apiCalls"][before_calls:]
                          and same_failed["status"] == "课程导航读取失败" and cleared_with_retry(same_failed))
                    shot("06-same-b-refresh-failed")
                    fault["active"] = False
                    pointer.click(refresh)
                    settle(.2)
                    same_recovered = snapshot()
                    check("same_b_refresh_recovers_only_exact_section_and_two_lessons",
                          sorted(same_recovered["rows"]) == sorted(b_rows)
                          and same_recovered["allRootRows"] == ["section:"+section_b]
                          and not same_recovered["sectionDisabled"]
                          and len(same_recovered["sectionChoices"]) == 1
                          and "Owned B Chapter" in same_recovered["section"])
                    # Explicit section focus/selection exercises the retention
                    # path on a real resume -> refresh exception. The actual
                    # resolver returns empty for these owned documents, so no
                    # browser opens and no fabricated playback is reported.
                    click_lesson("section:"+section_b)
                    before_resume = snapshot()
                    check("resume_failure_precondition_exact_b_section_intent",
                          before_resume["selection"] == ["section:"+section_b]
                          and before_resume["cursor"] == "section:"+section_b
                          and before_resume["actions"]["继续学习"]["enabled"])
                    fault["active"] = True
                    before_calls = len(report["apiCalls"])
                    pointer.click(resume)
                    settle(.2)
                    resume_failed = snapshot()
                    report["cases"]["same_b_resume_refresh_failed"] = resume_failed
                    check("same_b_resume_post_refresh_failure_priority_and_truthful_receipt",
                          {"courseId": course_b, "failed": True} in report["apiCalls"][before_calls:]
                          and resume_failed["status"] == "课程导航刷新失败 · 没有可播放的本地课时"
                          and cleared_with_retry(resume_failed))
                    shot("07-same-b-resume-refresh-failed")
                    fault["active"] = False
                    pointer.click(refresh)
                    settle(.2)
                    resume_recovered = snapshot()
                    check("same_b_resume_refresh_failure_recovery_exact_b_identity",
                          sorted(resume_recovered["rows"]) == sorted(b_rows)
                          and resume_recovered["allRootRows"] == ["section:"+section_b]
                          and not resume_recovered["sectionDisabled"]
                          and len(resume_recovered["sectionChoices"]) == 1
                          and "Owned B Chapter" in resume_recovered["section"]
                          and resume_recovered["status"] == "1 个章节 · 2 个课时")
                    shot("08-same-b-recovered")
                    choose_course("A")
                    check("normal_return_to_a_still_works", sorted(lessons()) == sorted(a_rows))
                    shot("05-back-to-a")
                    pointer.close()
                    pointer = None
                    root.destroy()
                    root = None
        report["sourceAfter"] = source_identity(source)
        check("source_unchanged", report["sourceAfter"] == report["sourceBefore"])
        check("no_network_browser_or_callback_errors", not report["forbiddenCalls"] and not report["callbackErrors"])
        report["passed"] = bool(report["checks"]) and all(report["checks"].values())
    except BaseException:
        import traceback
        report["exception"] = traceback.format_exc()
        if root is not None:
            try:
                ImageGrab.grab(xdisplay=os.environ["DISPLAY"]).save(out / "99-exception.png")
            except Exception:
                pass
        raise
    finally:
        if pointer is not None:
            pointer.close()
        if root is not None:
            root.destroy()
        (out / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps({"passed": report["passed"], "checks": len(report["checks"]),
                          "failed": [key for key, value in report["checks"].items() if not value],
                          "forbiddenCalls": report["forbiddenCalls"]}, ensure_ascii=False))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--source", type=Path, default=Path(__file__).resolve().parents[1])
    p.add_argument("--expect-commit")
    p.add_argument("--expect-tree")
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--geometry", default="1120x760")
    p.add_argument("--scale", type=float, default=1.3333)
    p.add_argument("--theme", choices=("light","dark"), default="light")
    p.add_argument("--contract-only", action="store_true")
    raise SystemExit(run(p.parse_args()))
