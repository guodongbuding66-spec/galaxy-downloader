"""Actual Tk Quick controls -> actual normalized Job/options, without admission.

All metadata, URLs and persisted profiles are self-authored isolated fixtures.
The real XTest controls and submit callback run; the admission boundary captures
the production Job/options and deliberately rejects every request. No network,
extractor, file download, browser cookies, worker or queue admission is allowed.
"""
from __future__ import annotations

import argparse
from copy import deepcopy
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
from unittest.mock import patch

from PIL import ImageGrab


def run(args) -> int:
    source = args.source.resolve()
    commit, tree = subprocess.check_output(
        ["git", "rev-parse", "HEAD", "HEAD^{tree}"], cwd=source, text=True
    ).splitlines()
    assert not args.expect_commit or commit == args.expect_commit, (commit, args.expect_commit)
    assert not args.expect_tree or tree == args.expect_tree, (tree, args.expect_tree)
    sys.path[:0] = [str(source / "scripts"), str(source / "local-engine")]
    from native_test_runtime import isolated_runtime

    args.out.mkdir(parents=True, exist_ok=False)
    report = {"sourceCommit": commit, "sourceTree": tree, "geometry": args.geometry,
              "scale": args.scale, "theme": args.theme, "passed": False, "checks": {},
              "cases": {}, "errors": [], "forbiddenCalls": [], "parseCalls": [], "submissions": []}
    checks, errors, submissions = report["checks"], report["errors"], report["submissions"]

    def check(name, value):
        checks[name] = bool(value)

    def forbidden(*_a, **_kw):
        report["forbiddenCalls"].append("unexpected network/extractor/worker/cookie/process call")
        raise AssertionError("Owned fixture forbids actual download, network, cookie or process execution")

    app = inp = None
    original_tk = tk.Tk.__init__
    try:
        with tempfile.TemporaryDirectory(prefix="r126-owned-quick-ui-") as td:
            root = Path(td)
            os.environ.update(isolated_runtime(root / "runtime"))
            for key, name in (("HOME", "home"), ("XDG_CACHE_HOME", "cache"),
                              ("XDG_CONFIG_HOME", "config"), ("XDG_DATA_HOME", "data"),
                              ("XDG_STATE_HOME", "state")):
                child = root / name
                child.mkdir()
                os.environ[key] = str(child)
            from desktop_appearance import save_mode
            save_mode(args.theme)

            def scaled(widget, *a, **kw):
                original_tk(widget, *a, **kw)
                widget.tk.call("tk", "scaling", args.scale)

            tk.Tk.__init__ = scaled
            with (patch.object(socket, "getaddrinfo", forbidden),
                  patch.object(socket, "create_connection", forbidden),
                  patch.object(socket.socket, "connect", forbidden),
                  patch.object(socket.socket, "connect_ex", forbidden)):
                import entrypoint, bridge, download_profiles
                import yt_dlp.cookies
                from bridge_submission_policy import JobSubmissionResult
                from types import SimpleNamespace
                import desktop_quick_download as quick
                engine = entrypoint.engine
                from native_media_output import current_session

                shared = {"video": "360p", "browser": "chrome", "subtitle": "en,zh-Hans",
                          "directory": "Owned fixture/QA", "filename": "Owned %(id)s",
                          "archive": True, "rateLimitMiB": 7.0}
                profiles = {kind: download_profiles.create_profile(
                    engine, "Owned " + kind, settings={**shared, "audio": audio},
                    patterns=[f"owned-r126-{kind}.invalid/*"],
                ) for kind, audio in (("mute", "none"), ("audible", "best"))}
                v720 = {"id": "video:v720", "formatId": "v720", "label": "720p AVC MP4",
                        "streamType": "video-only", "height": 720}
                v1080 = {**v720, "id": "video:v1080", "formatId": "v1080", "label": "1080p AVC MP4", "height": 1080}
                m480 = {"id": "video:m480", "formatId": "m480", "label": "480p muxed MP4",
                        "streamType": "muxed", "height": 480}
                m720 = {**m480, "id": "video:m720", "formatId": "m720", "label": "720p muxed MP4", "height": 720}
                a96 = {"id": "audio:a96", "formatId": "a96", "label": "96 kbps AAC",
                       "streamType": "audio-only", "audioBitrate": 96}
                a128 = {**a96, "id": "audio:a128", "formatId": "a128", "label": "128 kbps AAC", "audioBitrate": 128}
                shapes = {
                    "separate": ([v720, v1080], [a96, a128], "v1080", "a128", False, True,
                                 "v1080+a128", "1080p", "mute"),
                    "muxed": ([m480, m720], [a96, a128], "m720", None, True, True,
                              "m720", "720p", "mute"),
                    "audio-only": ([], [a96, a128], None, "a128", False, True,
                                   "a128", "audio-only", "mute"),
                    "silent": ([v720, v1080], [], "v1080", None, False, False,
                               "v1080", "1080p", "audible"),
                }
                scenarios = [(shape, mode, browser) for shape in shapes
                             for mode in ("control", "auto", "manual") for browser in ("none", "edge")]
                if not args.full:
                    scenarios = [("separate", "control", "none"), ("separate", "auto", "none"),
                                 ("separate", "auto", "edge"), ("separate", "manual", "none"),
                                 ("separate", "manual", "edge"), ("muxed", "manual", "edge"),
                                 ("audio-only", "auto", "none"), ("silent", "manual", "none")]
                responses = {}
                for shape, mode, browser in scenarios:
                    videos, audios, *_rest, profile_kind = shapes[shape]
                    host = profile_kind if mode == "auto" else mode
                    url = f"https://owned-r126-{host}.invalid/{shape}-{browser}"
                    responses[url] = {"success": True, "data": {
                        "title": "自有格式选择验证 · " + shape, "platform": "owned-fixture", "duration": 3,
                        "formatCatalog": {"videoOptions": videos, "audioOptions": audios,
                                          "defaultVideoId": videos[0]["id"] if videos else None,
                                          "defaultAudioId": audios[0]["id"] if audios else None},
                    }}

                unresolved_url = "https://owned-r126-control.invalid/unselected-video"
                responses[unresolved_url] = {"success": True, "data": {
                    "title": "自有待选择视频验证", "platform": "owned-fixture", "duration": 3,
                    "formatCatalog": {"videoOptions": [v720, v1080], "audioOptions": [a96, a128],
                                      "defaultVideoId": None, "defaultAudioId": a96["id"]},
                }}

                def validate_owned(url):
                    assert url in responses, "Only self-authored reserved .invalid fixture URLs"
                    return url

                def parse_adapter(url, browser, *, cancel_event=None):
                    assert url in responses and browser in {"none", "edge"}
                    report["parseCalls"].append({"url": url, "browser": browser})
                    return deepcopy(responses[url])

                output_dir = root / "downloads"
                output_dir.mkdir()

                def capture(job):
                    # Exercise the installed production options builder on a
                    # no-worker holder. No Tk calls originate in this thread.
                    fake = SimpleNamespace(job=job, progress_hook=forbidden, postprocessor_hook=forbidden)
                    assert current_session() is None
                    options = engine.EngineWindow.build_options(fake)
                    selector = engine.format_selector(job)
                    command = engine.build_external_command(
                        root / "DO-NOT-EXECUTE", job.source_url, format_selector=selector,
                        output_template=str(root / "unused.%(ext)s"), ffmpeg_location=None,
                        browser=job.browser, playlist=job.playlist, include_subtitle=job.include_subtitle,
                        subtitle_language=job.subtitle_lang, include_cover=job.include_cover,
                        collection_mode=job.collection_mode, selected_items=job.collection_items,
                    )
                    cookie_flags = [command[i+1] for i, value in enumerate(command[:-1])
                                    if value == "--cookies-from-browser"]
                    return {
                        "video": job.video_format_id, "audio": job.audio_format_id,
                        "videoQuality": job.video_quality, "includeAudio": job.include_audio,
                        "muxed": job.selected_video_has_audio, "browser": job.browser,
                        "selector": selector, "embeddedFormat": options["format"],
                        "externalFormat": command[command.index("-f")+1],
                        "embeddedCookies": list(options["cookiesfrombrowser"]) if "cookiesfrombrowser" in options else [],
                        "externalCookies": cookie_flags, "profileId": job.download_profile_id,
                        "directory": job.profile_directory, "filename": job.profile_filename,
                        "subtitleLanguages": list(job.subtitle_languages),
                        "archive": job.skip_previously_downloaded,
                        "outtmpl": str(options["outtmpl"]), "rateLimit": options.get("ratelimit"),
                    }

                def capture_submission(payload):
                    assert payload["sourceUrl"] in responses
                    job = engine.job_from_payload(payload)
                    effective = capture(job)
                    serialized = engine.job_to_payload(job)
                    rehydrated = capture(engine.job_from_payload(serialized))
                    submissions.append({"payload": deepcopy(payload), "job": effective,
                                        "serialized": serialized, "rehydrated": rehydrated})
                    return JobSubmissionResult(False, "自有测试明确拒绝，不启动下载", 409, "QA_OWNED_STOP")

                with (patch.object(engine, "_validated_source_url", validate_owned),
                      patch.object(bridge, "parse_with_bundled_ytdlp", parse_adapter),
                      patch.object(engine.EngineWindow, "_run_job", forbidden),
                      patch.object(engine, "YoutubeDL", forbidden),
                      patch.object(engine, "download_with_external_ytdlp", forbidden),
                      patch.object(engine, "default_download_dir", return_value=output_dir),
                      patch.object(engine, "ffmpeg_dir", return_value=None),
                      patch.object(engine, "external_ytdlp_path", return_value=None),
                      patch.object(yt_dlp.cookies, "extract_cookies_from_browser", forbidden)):
                    app = engine.EngineWindow(None)
                    app.geometry(args.geometry + "+5+5")
                    app.report_callback_exception = lambda *exc: errors.append(str(exc[1]))
                    app.tk.createcommand("bgerror", lambda msg: errors.append(str(msg)))
                    inp = runpy.run_path(str(source / "scripts/test-native-media-library-stable-filters.py"))["Input"]()
                    reveal = runpy.run_path(str(source / "scripts/test-native-transfer-presentation.py"))["reveal"]
                    helper = runpy.run_path(str(source / "scripts/test-native-media-cleanup-batch-ui.py"))
                    descendants, bounds, fully_visible = (helper[k] for k in ("descendants", "bounds", "fully_visible"))

                    def settle(seconds=.10):
                        end = time.monotonic() + seconds
                        while time.monotonic() < end:
                            app.update()
                            time.sleep(.005)

                    def wait(predicate, seconds=7.0):
                        end = time.monotonic() + seconds
                        while time.monotonic() < end:
                            settle(.025)
                            if predicate():
                                return
                        raise AssertionError(("timeout", app._quick_state_var.get(), len(submissions), errors))

                    def click(widget, edge=False):
                        reveal(app, widget)
                        settle(.06)
                        assert fully_visible(widget, app), (str(widget), bounds(widget))
                        x, y, r, b = bounds(widget)
                        px, py = (r - 9 if edge else (x+r)//2), (y+b)//2
                        assert app.winfo_containing(px, py) is widget
                        inp.click(px, py)
                        settle(.08)

                    def popup_choose(combo, index, keyboard=False):
                        old = combo.current()
                        click(combo, edge=True)
                        popup = str(combo.tk.call("ttk::combobox::PopdownWindow", str(combo)))
                        assert int(combo.tk.call("winfo", "ismapped", popup)), popup
                        def paths(path):
                            for child in combo.tk.splitlist(combo.tk.call("winfo", "children", path)):
                                yield str(child)
                                yield from paths(child)
                        lb = next(path for path in paths(popup)
                                  if str(combo.tk.call("winfo", "class", path)) == "Listbox")
                        if keyboard:
                            if old < 0:
                                inp.key("Home")
                                settle(.04)
                                old = 0
                            for _ in range(abs(index-old)):
                                inp.key("Down" if index > old else "Up")
                                settle(.04)
                            inp.key("Return")
                        else:
                            combo.tk.call(lb, "see", index)
                            settle(.06)
                            x, y, w, h = map(int, combo.tk.splitlist(combo.tk.call(lb, "bbox", index)))
                            px = int(combo.tk.call("winfo", "rootx", lb)) + x + max(1, min(w-1, 15))
                            py = int(combo.tk.call("winfo", "rooty", lb)) + y + h//2
                            assert str(combo.tk.call("winfo", "containing", px, py)) == lb
                            inp.click(px, py)
                        settle(.13)
                        assert combo.current() == index, (combo.current(), index)

                    def choose_label(combo, label, keyboard=False):
                        popup_choose(combo, tuple(combo["values"]).index(label), keyboard)
                        assert combo.get() == label

                    def shot(name):
                        app.update_idletasks()
                        ImageGrab.grab(xdisplay=os.environ["DISPLAY"]).save(args.out / (name + ".png"))

                    def audit_audio_hint(name, expected):
                        hint_var = app._workbench_audio_hint_var
                        hint_label = next(w for w in descendants(app._quick_preview_panel)
                                          if isinstance(w, tk.Label)
                                          and str(w.cget("textvariable")) == str(hint_var))
                        reveal(app, hint_label)
                        settle(.06)
                        actual = str(hint_label.cget("text"))
                        detail = {"expected": expected, "actual": actual, "variable": hint_var.get(),
                                  "bounds": list(bounds(hint_label)),
                                  "requiredHeight": hint_label.winfo_reqheight(),
                                  "visible": fully_visible(hint_label, app)}
                        check(name + "_actual_audio_hint", actual == hint_var.get() == expected
                              and detail["visible"] and hint_label.winfo_height() >= hint_label.winfo_reqheight())
                        shot(name + "-audio-hint")
                        return detail

                    # Tk worker callbacks schedule window.after from their
                    # background thread. Repeated update() outside a running
                    # mainloop is not Tk's cross-thread dispatch contract.
                    sequence_errors = []

                    def sequence():
                        try:
                            settle(.5)
                            paste = next(w for w in descendants(app._quick_download_panel)
                                         if isinstance(w, tk.Button) and w.cget("text") == "粘贴")
                            for number, (shape, mode, browser) in enumerate(scenarios):
                                videos, audios, video_id, audio_id, muxed, include_audio, selector, quality, profile_kind = shapes[shape]
                                key = f"{number+1:02d}-{shape}-{mode}-{browser}"
                                host = profile_kind if mode == "auto" else mode
                                url = f"https://owned-r126-{host}.invalid/{shape}-{browser}"
                                choose_label(app._galaxy_login_combo, quick._BROWSER_BY_KEY[browser], keyboard=number % 2 == 1)
                                choose_label(app._quick_profile_combo, "Owned " + profile_kind if mode == "manual" else "自动匹配")
                                app.clipboard_clear()
                                app.clipboard_append(url)
                                click(paste)
                                assert app._quick_url_var.get() == url
                                parsed_before = len(report["parseCalls"])
                                click(app._quick_parse_button)
                                wait(lambda: len(report["parseCalls"]) == parsed_before + 1 and not app._quick_parsing
                                     and app._quick_preview is not None and app._quick_preview.source_url == url)
                                check(key + "_parse_login", report["parseCalls"][-1] == {"url": url, "browser": browser})
                                if video_id:
                                    popup_choose(app._quick_video_combo, 1, keyboard=number % 2 == 0)
                                    check(key + "_selected_video", quick._selected_format_id(app, "video") == "video:" + video_id)
                                else:
                                    check(key + "_no_video", str(app._quick_video_combo.cget("state")) == "disabled")
                                if audio_id:
                                    popup_choose(app._quick_audio_combo, 1, keyboard=number % 2 == 1)
                                    check(key + "_selected_audio", quick._selected_format_id(app, "audio") == "audio:" + audio_id)
                                else:
                                    check(key + "_no_separate_audio", str(app._quick_audio_combo.cget("state")) == "disabled")

                                # Independent wording oracle for each real
                                # selected combination. The current selection
                                # and actual displayed native label both count.
                                expected_hint = {
                                    "separate": "当前视频为独立视频流，可选择音频轨道后由 FFmpeg 合并。",
                                    "muxed": "当前视频已包含音频，无需再选择独立音轨。",
                                    "audio-only": "当前仅提供音频格式，可直接选择所需音轨下载。",
                                    "silent": "当前解析结果没有独立音频轨道。",
                                }[shape]
                                hint_evidence = audit_audio_hint(key, expected_hint)

                                note = next((w for w in descendants(app._quick_preview_panel)
                                             if isinstance(w, tk.Label)
                                             and "本次格式与登录环境优先" in str(w.cget("text"))
                                             and "下载方案补充其余设置" in str(w.cget("text"))
                                             and "Cookie" in str(w.cget("text"))), None)
                                if note is not None:
                                    reveal(app, note)
                                    settle(.06)
                                    check(key + "_visible_profile_precedence", fully_visible(note, app)
                                          and note.winfo_height() >= note.winfo_reqheight())
                                else:
                                    check(key + "_visible_profile_precedence", False)
                                shot(key + "-choice")

                                previous = len(submissions)
                                with patch.object(app, "submit_bridge_job", capture_submission):
                                    # Protect the actual submission boundary additionally
                                    # against any subprocess execution. Only pure options
                                    # and argument construction should occur here.
                                    with patch.object(subprocess, "Popen", forbidden):
                                        click(app._quick_download_button)
                                        wait(lambda: not app._quick_submitting)
                                assert len(submissions) == previous + 1, (key, app._quick_state_var.get())
                                result = submissions[-1]
                                profile_id = profiles[profile_kind]["id"] if mode != "control" else ""
                                expected = {"video": video_id, "audio": audio_id, "videoQuality": quality,
                                            "includeAudio": include_audio, "muxed": muxed, "browser": browser,
                                            "selector": selector, "embeddedFormat": selector, "externalFormat": selector,
                                            "embeddedCookies": [] if browser == "none" else [browser, None, None, None],
                                            "externalCookies": [] if browser == "none" else [browser],
                                            "profileId": profile_id, "directory": shared["directory"] if profile_id else "",
                                            "filename": shared["filename"] if profile_id else "",
                                            "subtitleLanguages": ["en", "zh-Hans"] if profile_id else [],
                                            "archive": bool(profile_id)}
                                report["cases"][key] = {"expected": expected, **result,
                                                        "status": app._quick_state_var.get(), "audioHint": hint_evidence}
                                check(key + "_effective_job_and_options", all(result["job"].get(k) == v for k, v in expected.items()))
                                check(key + "_rehydrated_job_and_options", all(result["rehydrated"].get(k) == v for k, v in expected.items()))
                                check(key + "_profile_extra_options", not profile_id or (
                                    result["job"]["rateLimit"] == int(shared["rateLimitMiB"] * 1024 * 1024)
                                    and "Owned fixture/QA" in result["job"]["outtmpl"].replace("\\", "/")
                                    and "Owned %(id)s" in result["job"]["outtmpl"]))
                                check(key + "_no_false_success", "QA_OWNED_STOP" in app._quick_state_var.get()
                                      and not app.running and not app.pending_jobs and app.job is None)
                                reveal(app, app._quick_download_button)
                                settle(.06)
                                shot(key + "-captured")
                            # An actually parsed video catalog without a
                            # recommended ID must not claim a video was chosen.
                            # Select via native XTest afterwards and verify the
                            # original separate-video hint returns. No download.
                            choose_label(app._galaxy_login_combo, quick._BROWSER_BY_KEY["none"])
                            choose_label(app._quick_profile_combo, "自动匹配")
                            app.clipboard_clear()
                            app.clipboard_append(unresolved_url)
                            click(paste)
                            assert app._quick_url_var.get() == unresolved_url
                            parsed_before = len(report["parseCalls"])
                            click(app._quick_parse_button)
                            wait(lambda: len(report["parseCalls"]) == parsed_before + 1 and not app._quick_parsing
                                 and app._quick_preview is not None and app._quick_preview.source_url == unresolved_url)
                            check("unselected_video_still_requires_choice",
                                  quick._selected_format_id(app, "video") is None
                                  and app._quick_video_combo.current() == -1
                                  and "请选择" in app._quick_state_var.get())
                            pending_hint = audit_audio_hint("unselected-video", "请先选择视频格式，再选择所需的独立音轨。")
                            popup_choose(app._quick_video_combo, 1, keyboard=True)
                            check("unselected_video_real_choice", quick._selected_format_id(app, "video") == "video:v1080")
                            selected_hint = audit_audio_hint("selected-after-unselected",
                                                             "当前视频为独立视频流，可选择音频轨道后由 FFmpeg 合并。")
                            report["hintTransition"] = {"unselected": pending_hint, "selected": selected_hint}
                            check("all_cases_captured_once", len(submissions) == len(scenarios))
                            check("no_real_workers_or_network_or_cookies", not report["forbiddenCalls"])
                            check("no_tk_callback_errors", not errors)
                        except BaseException as exc:
                            sequence_errors.append(exc)
                        finally:
                            app.after(5, app.quit)

                    app.after(120, sequence)
                    app.mainloop()
                    if sequence_errors:
                        raise sequence_errors[0]
                    inp.close()
                    inp = None
                    app.destroy()
                    app = None
        report["passed"] = bool(checks) and all(checks.values()) and not errors and not report["forbiddenCalls"]
    except BaseException:
        import traceback
        report["exception"] = traceback.format_exc()
        if app is not None:
            try:
                ImageGrab.grab(xdisplay=os.environ["DISPLAY"]).save(args.out / "99-exception.png")
            except Exception:
                pass
        raise
    finally:
        if inp is not None:
            inp.close()
        if app is not None:
            app.destroy()
        tk.Tk.__init__ = original_tk
        (args.out / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps({"passed": report["passed"], "checks": len(checks),
                          "failed": [key for key, value in checks.items() if not value],
                          "errors": errors, "forbiddenCalls": report["forbiddenCalls"]}, ensure_ascii=False))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--source", type=Path, default=Path(__file__).resolve().parents[1])
    p.add_argument("--expect-commit")
    p.add_argument("--expect-tree")
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--theme", choices=("light", "dark"), default="light")
    p.add_argument("--scale", type=float, default=1.3333)
    p.add_argument("--geometry", default="1366x900")
    p.add_argument("--full", action="store_true", help="Run all 24 combinations instead of the eight critical scenarios.")
    raise SystemExit(run(p.parse_args()))
