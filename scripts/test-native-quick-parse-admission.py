"""Real Tk/XTest parser admission and cancellation, using only owned fixtures.

The test intentionally holds synthetic validation/parser/submission boundaries.
It does not access any platform, cookie jar, protected media or network.
Separate subprocess tests verify real cancellation and auth-fallback admission.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import runpy
import sys
import tempfile
import threading
import time
import tkinter as tk
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from PIL import ImageGrab

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "local-engine"), str(ROOT / "scripts")]
from native_test_runtime import isolated_runtime


def run(args):
    out = args.screens.resolve()
    out.mkdir(parents=True, exist_ok=False)
    errors = []
    checks = {}
    report = {
        "theme": args.theme, "geometry": args.geometry, "tkScale": args.tk_scale,
        "sourceHashes": {name: hashlib.sha256((ROOT / "local-engine" / name).read_bytes()).hexdigest()
                         for name in ("desktop_quick_download.py", "desktop_download_workbench.py",
                                      "desktop_native_v17.py", "desktop_original_images.py", "desktop_clipboard.py",
                                      "desktop_preview_handoff.py", "bridge.py", "entrypoint.py", "parse_cancellation.py",
                                      "document_policy.py", "web_document.py", "dynamic_document.py",
                                      "home_depot_direct.py", "home_depot_graphql.py", "home_depot_policy.py")
                         if (ROOT / "local-engine" / name).is_file()},
        "screens": [], "checks": checks, "errors": errors, "observations": {},
    }
    with tempfile.TemporaryDirectory(prefix="owned-quick-admission-", dir=out.parent) as tmp:
        os.environ.update(isolated_runtime(Path(tmp) / "runtime"))
        os.environ["REDUCE_MOTION"] = "1"
        os.environ["GALAXY_REDUCE_MOTION"] = "1"
        from desktop_appearance import save_mode, read_mode
        if args.theme == "light":
            save_mode("light")
        assert read_mode() == args.theme
        old_init = tk.Tk.__init__

        def scaled_init(w, *a, **kw):
            old_init(w, *a, **kw)
            w.tk.call("tk", "scaling", args.tk_scale)

        tk.Tk.__init__ = scaled_init
        import entrypoint
        import bridge
        import desktop_ui as ui
        import desktop_download_workbench as workbench
        import desktop_original_images as original_images

        engine = entrypoint.engine
        app = engine.EngineWindow(None)
        app.geometry(args.geometry + "+10+10")
        helper = runpy.run_path(str(ROOT / "scripts/test-native-media-cleanup-batch-ui.py"))
        Pointer, descendants, bounds, fully_visible = (helper[k] for k in ("Pointer", "descendants", "bounds", "fully_visible"))
        pointer = Pointer()
        app.report_callback_exception = lambda *_exc: errors.append(str(_exc[1]))
        app.tk.createcommand("bgerror", lambda msg: errors.append(str(msg)))
        base = "http://127.0.0.1:12391/owned-"
        a, b, c, d = (base + x for x in ("a", "b", "c", "dns"))
        allowed = {a, b, c, d}
        calls = []
        validations = []
        submissions = []
        image_submissions = []
        submit_release = threading.Event()
        dns_release = threading.Event()
        dns_entered = threading.Event()
        dns_done = threading.Event()
        last_token = None

        def succeed(title):
            return {"success": True, "data": {
                "title": title, "platform": "owned-fixture", "duration": 2,
                "textContent": "Self-authored caption.",
                "formatCatalog": {"videoOptions": [
                    {"id": "video:owned-mux", "formatId": "owned-mux", "label": "320p MP4",
                     "streamType": "muxed", "height": 320}], "audioOptions": [],
                    "defaultVideoId": "video:owned-mux"}}}

        def validate(url):
            assert url in allowed, "not an owned fixture"
            validations.append(url)
            if url == d:
                dns_entered.set()
                assert dns_release.wait(15), "DNS fixture was not released"
                dns_done.set()
            return url

        def parse_adapter(url, browser, *, cancel_event=None):
            assert url in allowed and browser in {"none", "edge"}, "unexpected source or login"
            call = {"url": url, "browser": browser, "token": cancel_event,
                    "release": threading.Event(), "done": threading.Event(),
                    "result": succeed("默认自有解析标题")}
            calls.append(call)
            # Deliberately noncooperative: the old response may arrive after
            # cancellation. The UI must not publish or unlock the new parse.
            assert call["release"].wait(15), "Parser fixture was not released"
            call["done"].set()
            return call["result"]

        def submit_adapter(payload):
            assert payload["sourceUrl"] in allowed and payload["browser"] == "none"
            submissions.append(dict(payload))
            assert submit_release.wait(15), "Submission fixture was not released"
            return SimpleNamespace(accepted=False, code="OWNED_STOP", message="自有测试明确拒绝，无下载")

        def image_submit_adapter(payload):
            assert payload["sourceUrl"] in allowed
            image_submissions.append(payload)
            return False, "自有原图测试拒绝，无实际下载"

        def settle(seconds=.08):
            end = time.monotonic() + seconds
            while time.monotonic() < end:
                app.update()
                time.sleep(.008)

        def wait(pred, timeout=7):
            end = time.monotonic() + timeout
            while time.monotonic() < end:
                settle(.025)
                if pred():
                    return
            raise AssertionError(("state timeout", app._quick_state_var.get(), len(calls)))

        def reveal(w):
            p = w.master
            while p is not None and p is not app:
                if isinstance(p, tk.Canvas):
                    r = p.bbox("all")
                    top = p.canvasy(w.winfo_rooty() - p.winfo_rooty())
                    p.yview_moveto((top - r[1] - (p.winfo_height() - w.winfo_height()) / 2) / (r[3] - r[1]))
                    settle(.06)
                p = p.master

        def click(w):
            reveal(w)
            assert fully_visible(w, app), (str(w), bounds(w))
            w.focus_force()
            settle(.045)
            pointer.click(w)
            settle(.085)

        def key(w, value):
            reveal(w)
            assert fully_visible(w, app), (str(w), bounds(w))
            w.focus_force()
            settle(.04)
            pointer.key(value)
            settle(.085)

        def paste_url(value):
            app.clipboard_clear()
            app.clipboard_append(value)
            app.update()
            click(paste)

        def popup_select(w, index):
            reveal(w)
            assert fully_visible(w, app)
            w.focus_force()
            settle(.05)
            x, y, r, bottom = bounds(w)
            pointer.xtst.XTestFakeMotionEvent(pointer.d, -1, r - 8, (y + bottom) // 2, 0)
            pointer.xtst.XTestFakeButtonEvent(pointer.d, 1, 1, 0)
            pointer.xtst.XTestFakeButtonEvent(pointer.d, 1, 0, 0)
            pointer.x11.XSync(pointer.d, 0)
            settle(.09)
            pop = w.tk.call("ttk::combobox::PopdownWindow", str(w))
            assert int(w.tk.call("winfo", "viewable", pop))
            if index is None:
                previous = w.current()
                pointer.key("Escape")
                settle(.12)
                assert not int(w.tk.call("winfo", "viewable", pop)) and w.current() == previous
                return

            def walk(parent):
                for child in w.tk.splitlist(w.tk.call("winfo", "children", parent)):
                    yield child
                    yield from walk(child)

            box = next(child for child in walk(pop) if w.tk.call("winfo", "class", child) == "Listbox")
            w.tk.call(box, "see", index)
            settle(.03)
            x, y, width, height = map(int, w.tk.splitlist(w.tk.call(box, "bbox", index)))
            px = int(w.tk.call("winfo", "rootx", box)) + x + min(width - 1, 20)
            py = int(w.tk.call("winfo", "rooty", box)) + y + height // 2
            assert str(w.tk.call("winfo", "containing", px, py)) == str(box)
            pointer.xtst.XTestFakeMotionEvent(pointer.d, -1, px, py, 0)
            pointer.xtst.XTestFakeButtonEvent(pointer.d, 1, 1, 0)
            pointer.xtst.XTestFakeButtonEvent(pointer.d, 1, 0, 0)
            pointer.x11.XSync(pointer.d, 0)
            settle(.1)
            assert w.current() == index

        def shot(name, target=None):
            if target is not None:
                reveal(target)
            settle(.06)
            p = out / (name + ".png")
            ImageGrab.grab(xdisplay=os.environ["DISPLAY"], bbox=bounds(app)).save(p)
            report["screens"].append(p.name)

        def release(index, result):
            calls[index]["result"] = result
            calls[index]["release"].set()
            wait(calls[index]["done"].is_set)
            settle(.12)

        def disabled(w):
            return str(w.cget("state")) == "disabled"

        def current():
            return app._quick_state_var.get()

        def pending():
            return app._quick_parsing and disabled(parse) and cancel.winfo_ismapped() and not disabled(cancel)

        def reset():
            return not app._quick_parsing and not disabled(parse) and not cancel.winfo_ismapped() and app._quick_preview is None and disabled(app._quick_download_button)

        def no_old_output():
            return app._quick_preview is None and not app._quick_preview_panel.winfo_ismapped() and not app._quick_title_var.get()

        def success(title, url):
            return (app._quick_preview is not None and app._quick_preview.title == title
                    and app._quick_preview.source_url == url and app._quick_title_var.get() == title
                    and not disabled(app._quick_download_button) and not disabled(parse)
                    and not app._quick_parsing and not cancel.winfo_ismapped())

        entry = app._quick_url_entry
        parse = app._quick_parse_button
        cancel = getattr(app, "_quick_parse_cancel_button", None)
        paste = next(w for w in descendants(app._quick_download_panel)
                     if isinstance(w, tk.Button) and w.cget("text") == "粘贴")
        status = app._galaxy_quick_status_label

        def sequence():
            nonlocal last_token
            try:
                settle(.2)
                paste_url(a)
                checks["explicitPasteDoesNotParse"] = app._quick_url_var.get() == a and not calls
                old_row = bounds(status.master)
                old_entry = bounds(entry)
                click(parse)
                wait(lambda: len(calls) == 1)
                generation = app._quick_parse_generation
                assert disabled(parse)
                if not args.baseline:
                    checks["pendingPreviewDisablesOriginalImageAdmission"] = disabled(app._original_images_button)
                pending_status = current()
                if not args.baseline:
                    # The actual first-screen click must reveal cancel
                    # without a scroll-to-widget helper or synthetic resize.
                    checks["cancelVisibleImmediatelyAfterPrimaryClick"] = fully_visible(cancel, app)
                    shot("01-first-parse-pending")
                else:
                    shot("01-first-parse-pending")
                key(entry, "Return")
                settle(.2)
                report["observations"]["firstAdmission"] = {
                    "calls": len(calls), "firstGeneration": generation,
                    "generationAfterReturn": app._quick_parse_generation,
                    "buttonDisabled": disabled(parse),
                }
                checks["returnWhileDisabledSingleAdmission"] = len(calls) == 1 and app._quick_parse_generation == generation
                shot("02-return-while-disabled", cancel)
                if args.baseline:
                    return
                assert checks["returnWhileDisabledSingleAdmission"]
                assert cancel is not None
                key(entry, "Return")
                click(parse)
                paste_url("  " + a + "  ")
                key(entry, "End")
                key(entry, "space")
                key(entry, "Return")
                checks["sameIntentAndWhitespaceNoRestart"] = (
                    len(calls) == 1 and app._quick_parse_generation == generation
                    and pending() and current() == pending_status)
                reveal(cancel)
                cancel_rect = bounds(cancel)
                report["observations"]["cancelTarget"] = {
                    "width": cancel.winfo_width(), "height": cancel.winfo_height(),
                    "rowHeightIdle": old_row[3] - old_row[1],
                    "rowHeightPending": status.master.winfo_height(),
                    "inputWidthIdle": old_entry[2] - old_entry[0], "inputWidthPending": entry.winfo_width(),
                    "statusWidth": status.winfo_width(), "statusReqWidth": status.winfo_reqwidth(),
                    "statusHeight": status.winfo_height(), "statusReqHeight": status.winfo_reqheight(),
                }
                checks["cancelVisibleMeasuredAndStableTarget"] = (
                    pending() and fully_visible(cancel, app) and cancel.winfo_height() >= 44
                    and cancel.winfo_width() >= cancel.winfo_reqwidth()
                    and cancel_rect[0] >= bounds(status)[2]
                    and status.winfo_width() >= status.winfo_reqwidth()
                    and status.winfo_height() >= status.winfo_reqheight()
                    and status.master.winfo_height() == old_row[3] - old_row[1]
                    and entry.winfo_width() == old_entry[2] - old_entry[0])
                shot("03-pending-cancel-target", cancel)
                first = calls[0]["token"]
                click(cancel)
                checks["mouseCancelClearsAndRestoresFocus"] = (
                    first is not None and first.is_set() and reset() and no_old_output()
                    and "已取消本次解析" in current() and app.focus_get() is entry)
                shot("04-mouse-cancelled", status)
                key(entry, "Return")
                wait(lambda: len(calls) == 2)
                checks["cancelledSameSourceExplicitRetry"] = pending() and calls[1]["token"] is not first and calls[1]["url"] == a
                active_gen = app._quick_parse_generation
                release(0, succeed("绝不可显示的旧响应"))
                checks["lateCancelledSuccessCannotUnlockRetry"] = (
                    pending() and app._quick_parse_generation == active_gen and no_old_output()
                    and current() == pending_status)
                shot("05-old-success-ignored", cancel)
                release(1, {"success": False, "code": "OWNED_FAILURE", "error": "自有 fixture 失败"})
                wait(lambda: reset() and "OWNED_FAILURE" in current())
                checks["currentFailureOnlyReleasesItsGeneration"] = no_old_output() and status.cget("fg") == ui.DANGER
                shot("06-current-failure", status)
                key(entry, "Return")
                wait(lambda: len(calls) == 3)
                release(2, succeed("自有 A 正常预览"))
                wait(lambda: success("自有 A 正常预览", a))
                checks["failureRetryProducesExactCurrentPreview"] = success("自有 A 正常预览", a) and not disabled(app._quick_caption_button)
                shot("07-current-success", app._quick_title_label)

                paste_url(b)
                click(parse)
                wait(lambda: len(calls) == 4)
                old_b = calls[3]["token"]
                paste_url(c)
                checks["newSourceCancelsWithoutAutoParse"] = old_b.is_set() and reset() and no_old_output() and len(calls) == 4 and app._quick_url_var.get() == c
                key(entry, "Return")
                wait(lambda: len(calls) == 5)
                new_c = calls[4]["token"]
                release(3, {"success": False, "code": "STALE_B", "error": "旧 B 报错不可显示"})
                checks["staleNewSourceFailureCannotUnlockCurrent"] = pending() and not new_c.is_set() and no_old_output() and "STALE_B" not in current()
                shot("08-new-source-old-error-ignored", cancel)
                release(4, succeed("自有 C 正常预览"))
                wait(lambda: success("自有 C 正常预览", c))
                checks["newSourcePublishesOnlyCurrentExactResult"] = success("自有 C 正常预览", c)

                click(parse)
                wait(lambda: len(calls) == 6)
                old_login = calls[5]["token"]
                popup_select(app._galaxy_login_combo, None)
                checks["nativePopupEscapeDoesNotCancelParser"] = pending() and not old_login.is_set() and len(calls) == 6
                popup_select(app._galaxy_login_combo, 1)  # explicit Edge choice, synthetic only
                checks["loginIntentInvalidatesWithoutReadingCookies"] = old_login.is_set() and reset() and len(calls) == 6 and no_old_output()
                key(entry, "Return")
                wait(lambda: len(calls) == 7)
                checks["explicitLoginRetryCapturedOnce"] = calls[6]["url"] == c and calls[6]["browser"] == "edge" and pending()
                release(5, succeed("旧登录环境结果不得显示"))
                checks["oldLoginResultIgnored"] = pending() and no_old_output()
                key(parse, "Escape")
                checks["keyboardEscapeSameCancellation"] = calls[6]["token"].is_set() and reset() and no_old_output() and app.focus_get() is entry and "已取消" in current()
                release(6, succeed("旧 Edge 结果不可显示"))
                checks["lateResponseAfterEscapeStillIgnored"] = reset() and no_old_output() and "已取消" in current()
                shot("09-keyboard-cancelled", status)
                popup_select(app._galaxy_login_combo, 0)
                paste_url(d)
                key(entry, "Return")
                wait(dns_entered.is_set)
                dns_token = app._quick_parse_token
                assert pending()
                key(entry, "Escape")
                dns_release.set()
                wait(dns_done.is_set)
                settle(.2)
                checks["cancelDuringValidationNeverStartsParser"] = dns_token.is_set() and reset() and len(calls) == 7 and d in validations
                shot("10-dns-cancel-no-parser", status)

                paste_url(c)
                key(entry, "Return")
                wait(lambda: len(calls) == 8)
                release(7, succeed("自有提交预览"))
                wait(lambda: success("自有提交预览", c))
                click(app._quick_download_button)
                wait(lambda: len(submissions) == 1)
                key(entry, "Return")
                paste_url(b)
                key(entry, "Return")
                checks["pendingSubmitBlocksEveryParseEntry"] = (
                    app._quick_submitting and disabled(parse) and len(calls) == 8
                    and no_old_output() and not cancel.winfo_ismapped())
                shot("11-submit-admission-blocks-parse", status)
                submit_release.set()
                wait(lambda: not app._quick_submitting and "上一链接任务提交失败" in current())
                checks["previousSubmitReceiptNeverPublishesCurrentPreview"] = reset() and app._quick_url_var.get() == b
                click(app._original_images_button)
                wait(lambda: len(calls) == 9)
                key(entry, "Return")
                paste_url(c)
                key(entry, "Return")
                checks["originalImageAdmissionCannotBeBypassedByReturn"] = (
                    app._quick_original_images_busy and disabled(parse)
                    and disabled(app._original_images_button) and len(calls) == 9)
                release(8, {"success": True, "data": {"title": "Owned image",
                    "images": [{"downloadUrl": base + "owned-image"}]}})
                wait(lambda: not app._quick_original_images_busy and "上一链接原图任务未启动" in current())
                checks["originalImageReceiptDoesNotPublishNewLink"] = reset() and no_old_output() and len(image_submissions) == 1 and image_submissions[0]["sourceUrl"] == b
                shot("12-original-image-admission", status)
                key(entry, "Return")
                wait(lambda: len(calls) == 10)
                last_token = calls[9]["token"]
                checks["submitReleaseAllowsExplicitCurrentParse"] = pending() and calls[9]["url"] == c and not last_token.is_set()
                shot("13-before-root-destroy", cancel)
                checks["exactOwnedAdmissionAndNoUnintendedDownload"] = (
                    [q["url"] for q in calls] == [a, a, a, b, c, c, c, c, b, c]
                    and [q["browser"] for q in calls] == ["none"] * 6 + ["edge", "none", "none", "none"]
                    and len(validations) == 11 and len(submissions) == 1
                    and submissions[0]["sourceUrl"] == c and len(image_submissions) == 1 and not app.running)
            except BaseException as exc:
                report["failure"] = repr(exc)
                try:
                    shot("failure")
                except Exception:
                    pass
            finally:
                app.after(10, app.quit)

        try:
            # Keep the installed runtime hybrid parser in the actual UI call
            # chain; place the controlled adapter at its media boundary.
            assert bridge.parse_with_bundled_ytdlp is entrypoint._hybrid_parse
            with (patch.object(engine, "_validated_source_url", side_effect=validate),
                  patch.object(entrypoint, "is_public_http_url", side_effect=lambda url: url in allowed),
                  patch.object(entrypoint, "prefer_media_first", return_value=True),
                  patch.object(entrypoint, "should_try_web_document", return_value=False),
                  patch.object(entrypoint, "_original_media_parse", side_effect=parse_adapter),
                  patch.object(app, "submit_bridge_job", side_effect=submit_adapter),
                  patch.object(original_images, "start_image_download_job", side_effect=image_submit_adapter)):
                app.after(120, sequence)
                app.mainloop()
                # Destruction must signal only the current owned parse,
                # without performing Tk writes on a destroyed app.
                app.destroy()
                if last_token is not None:
                    checks["rootDestroyCancelsOwnedGeneration"] = last_token.is_set()
                for call in calls:
                    call["release"].set()
                dns_release.set()
                submit_release.set()
                for call in calls:
                    call["done"].wait(2)
                time.sleep(.15)
        finally:
            pointer.close()
        report["calls"] = [{"fixture": q["url"].removeprefix(base), "browser": q["browser"],
                            "cancelled": q["token"].is_set() if q["token"] else None}
                           for q in calls]
        report["validations"] = [url.removeprefix(base) for url in validations]
        report["result"] = "PASS" if checks and all(checks.values()) and not errors and not report.get("failure") else "FAIL"
        (out / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf8")
        print(json.dumps(checks, ensure_ascii=False), flush=True)
        assert report["result"] == "PASS", (checks, errors, report.get("failure"))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--screens", type=Path, required=True)
    parser.add_argument("--geometry", required=True)
    parser.add_argument("--tk-scale", type=float, required=True)
    parser.add_argument("--theme", choices=("dark", "light"), required=True)
    parser.add_argument("--baseline", action="store_true")
    run(parser.parse_args())
