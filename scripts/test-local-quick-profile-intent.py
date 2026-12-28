"""Offline production-chain contract for explicit Quick format/login choices.

No Tk root, DNS, extractor execution, cookies, media, or existing state is
accessed. Catalog metadata and profile settings are self-authored fixtures;
the actual Quick payload builder, persisted profile matching, installed Job
normalization/serialization, format selector and external argument builder run.

Quick's visible choices are explicit (including login 'none'). A preset can
still supply its independent title/path/subtitle/archive settings. Generic
non-Quick callers retain the original preset override contract.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import tkinter as tk
from unittest.mock import patch


def run(source: Path, output: Path, history_retry: bool = False) -> int:
    commit, tree = subprocess.check_output(
        ["git", "rev-parse", "HEAD", "HEAD^{tree}"], cwd=source, text=True
    ).splitlines()
    sys.path[:0] = [str(source / "scripts"), str(source / "local-engine")]
    from native_test_runtime import isolated_runtime

    report = {"sourceCommit": commit, "sourceTree": tree, "passed": False,
              "checks": {}, "cases": {}, "forbiddenCalls": []}
    checks = report["checks"]

    def check(name, value):
        checks[name] = bool(value)

    def forbidden(*_a, **_kw):
        report["forbiddenCalls"].append("network, process, or Tk launch attempted")
        raise AssertionError("This owned-fixture contract permits no network, process or Tk launch")

    output.parent.mkdir(parents=True, exist_ok=True)
    assert not output.exists(), output
    try:
        with tempfile.TemporaryDirectory(prefix="r126-owned-profile-") as directory:
            root = Path(directory)
            os.environ.update(isolated_runtime(root / "runtime"))
            for key, name in (("HOME", "home"), ("XDG_CACHE_HOME", "cache"),
                              ("XDG_CONFIG_HOME", "config"), ("XDG_DATA_HOME", "data"),
                              ("XDG_STATE_HOME", "state")):
                child = root / name
                child.mkdir()
                os.environ[key] = str(child)
            with (patch.object(socket, "getaddrinfo", forbidden),
                  patch.object(socket, "create_connection", forbidden),
                  patch.object(socket.socket, "connect", forbidden),
                  patch.object(socket.socket, "connect_ex", forbidden),
                  patch.object(tk.Tk, "__init__", forbidden)):
                import entrypoint, download_profiles
                import yt_dlp.cookies
                from desktop_quick_download import preview_from_parse_result, build_quick_download_payload
                engine = entrypoint.engine

                # Profile settings other than the explicit quick intent
                # remain part of the user's selected/automatic preset.
                shared = {
                    "video": "360p", "browser": "chrome", "subtitle": "en,zh-Hans",
                    "directory": "Owned fixture/QA", "filename": "Owned %(id)s",
                    "archive": True, "rateLimitMiB": 7.0,
                }
                profiles = {
                    name: download_profiles.create_profile(
                        engine, "Owned " + name,
                        settings={**shared, "audio": quality},
                        patterns=[f"owned-r126-{name}.invalid/*"],
                    ) for name, quality in (("mute", "none"), ("audible", "best"))
                }
                check("only_two_owned_profiles", download_profiles.list_profiles(engine) == list(profiles.values()))

                v = {"id": "video:v1080", "formatId": "v1080", "label": "1080p AVC MP4",
                     "streamType": "video-only", "height": 1080}
                m = {"id": "video:m720", "formatId": "m720", "label": "720p muxed MP4",
                     "streamType": "muxed", "height": 720}
                a = {"id": "audio:a128", "formatId": "a128", "label": "128 kbps AAC",
                     "streamType": "audio-only", "audioBitrate": 128}
                # Independent expected effective choices, never learned from
                # the product's post-profile job or chosen selector.
                shapes = {
                    "separate": ([v], [a], "video:v1080", "audio:a128",
                                 {"video": "v1080", "audio": "a128", "videoQuality": "1080p",
                                  "audioQuality": "128", "includeAudio": True, "muxed": False,
                                  "selector": "v1080+a128"}, "mute"),
                    "muxed": ([m], [a], "video:m720", "audio:a128",
                              {"video": "m720", "audio": None, "videoQuality": "720p",
                               "includeAudio": True, "muxed": True, "selector": "m720"}, "mute"),
                    "audio-only": ([], [a], None, "audio:a128",
                                   {"video": None, "audio": "a128", "videoQuality": "audio-only",
                                    "audioQuality": "128", "includeAudio": True, "muxed": False,
                                    "selector": "a128"}, "mute"),
                    "silent": ([v], [], "video:v1080", None,
                               {"video": "v1080", "audio": None, "videoQuality": "1080p",
                                "includeAudio": False, "muxed": False, "selector": "v1080"}, "audible"),
                }

                def fixture_url(shape, mode, profile_name):
                    host = profile_name if mode == "auto" else mode
                    return f"https://owned-r126-{host}.invalid/{shape}"

                urls = {fixture_url(shape, mode, data[-1]) for shape, data in shapes.items()
                        for mode in ("control", "auto", "manual")}
                ordinary_url = "https://owned-r126-mute.invalid/generic"
                urls.add(ordinary_url)

                def validate_owned(value):
                    assert value in urls, "Only self-authored reserved .invalid fixture URLs"
                    return value

                def effective(job):
                    selector = engine.format_selector(job)
                    # Construct the exact kind of extraction arguments the
                    # native consumer receives; never execute that command.
                    command = engine.build_external_command(
                        root / "DO-NOT-EXECUTE", job.source_url,
                        format_selector=selector, output_template=str(root / "unused.%(ext)s"),
                        ffmpeg_location=None, browser=job.browser, playlist=job.playlist,
                        include_subtitle=job.include_subtitle, subtitle_language=job.subtitle_lang,
                        include_cover=job.include_cover, collection_mode=job.collection_mode,
                        selected_items=job.collection_items,
                    )
                    flags = [command[i+1] for i, value in enumerate(command[:-1])
                             if value == "--cookies-from-browser"]
                    return {
                        "video": job.video_format_id, "audio": job.audio_format_id,
                        "videoQuality": job.video_quality, "audioQuality": job.audio_quality,
                        "includeAudio": job.include_audio, "muxed": job.selected_video_has_audio,
                        "browser": job.browser, "cookieFlags": flags,
                        "selector": selector, "argumentSelector": command[command.index("-f")+1],
                        "profileId": job.download_profile_id,
                        "directory": job.profile_directory, "filename": job.profile_filename,
                        "includeSubtitle": job.include_subtitle,
                        "subtitleLanguages": list(job.subtitle_languages),
                        "archive": job.skip_previously_downloaded, "rateLimitMiB": job.profile_rate_limit_mib,
                    }

                def matches(expected, observed):
                    return all(observed.get(key) == value for key, value in expected.items())

                with (patch.object(engine, "_validated_source_url", validate_owned),
                      patch.object(subprocess, "Popen", forbidden),
                      patch.object(yt_dlp.cookies, "extract_cookies_from_browser", forbidden)):
                    for shape, (videos, audios, video_id, audio_id, wanted, profile_name) in shapes.items():
                        for mode in ("control", "auto", "manual"):
                            url = fixture_url(shape, mode, profile_name)
                            preview = preview_from_parse_result(url, {"success": True, "data": {
                                "title": "Owned " + shape, "formatCatalog": {
                                    "videoOptions": videos, "audioOptions": audios,
                                    "defaultVideoId": video_id, "defaultAudioId": audio_id,
                                },
                            }})
                            profile_id = profiles[profile_name]["id"] if mode != "control" else ""
                            for browser in ("none", "edge"):
                                key = f"{shape}-{mode}-{browser}"
                                payload = build_quick_download_payload(
                                    preview, selected_video_id=video_id, selected_audio_id=audio_id,
                                    browser=browser, download_profile_id=profile_id if mode == "manual" else None,
                                )
                                expected = {
                                    **wanted, "browser": browser, "cookieFlags": [] if browser == "none" else [browser],
                                    "argumentSelector": wanted["selector"], "profileId": profile_id,
                                    "directory": shared["directory"] if profile_id else "",
                                    "filename": shared["filename"] if profile_id else "",
                                    "includeSubtitle": bool(profile_id),
                                    "subtitleLanguages": ["en", "zh-Hans"] if profile_id else [],
                                    "archive": bool(profile_id), "rateLimitMiB": shared["rateLimitMiB"] if profile_id else None,
                                }
                                # First confirm that the visible chosen
                                # identities really entered the Quick payload.
                                expected_payload = {
                                    "videoFormatId": wanted["video"], "audioFormatId": wanted["audio"],
                                    "videoQuality": wanted["videoQuality"], "includeAudio": wanted["includeAudio"],
                                    "selectedVideoHasAudio": wanted["muxed"], "browser": browser,
                                }
                                check(key + "_explicit_payload", matches(expected_payload, payload))
                                job = engine.job_from_payload(payload)
                                before = effective(job)
                                # This is the normal queue/resume-rehydration
                                # Job serialization boundary, not a new UI choice.
                                serialized = engine.job_to_payload(job)
                                after = effective(engine.job_from_payload(serialized))
                                report["cases"][key] = {"expected": expected, "quickPayload": payload,
                                                        "originalEffective": before,
                                                        "serializedEffectivePayload": serialized,
                                                        "rehydratedEffective": after}
                                check(key + "_effective_job", matches(expected, before))
                                check(key + "_rehydration", matches(expected, after))
                                if history_retry:
                                    # The actual on-disk history sanitizer is
                                    # stricter than the resume store. It used
                                    # to discard all the exact Quick IDs.
                                    import job_history
                                    ident = "r126-" + key
                                    assert job_history.append_history(engine, {
                                        "id": ident, "state": "failed", "sourceUrl": url,
                                        "label": "Owned retry fixture", "retryPayload": serialized,
                                    })
                                    saved = next(item for item in job_history.load_history(engine)
                                                 if item["id"] == ident)
                                    retry = saved["retryPayload"]
                                    retry_effective = effective(engine.job_from_payload(retry))
                                    report["cases"][key]["persistedHistoryRetry"] = retry_effective
                                    check(key + "_stored_quick_intent", retry.get("quickFormatIntent") is True
                                          and retry.get("videoFormatId") == wanted["video"]
                                          and retry.get("audioFormatId") == wanted["audio"]
                                          and retry.get("browser") == browser)
                                    check(key + "_history_rehydration", matches(expected, retry_effective))

                    # Generic callers without explicit Quick/exact intent
                    # must still honor their existing profile contract.
                    generic = {"sourceUrl": ordinary_url, "videoQuality": "1080p",
                               "audioQuality": "128", "includeAudio": True, "browser": "none"}
                    legacy_expected = {"videoQuality": "360p", "audioQuality": "none",
                                       "includeAudio": False, "browser": "chrome",
                                       "cookieFlags": ["chrome"], "profileId": profiles["mute"]["id"]}
                    legacy_auto = effective(engine.job_from_payload(generic))
                    legacy_manual = effective(engine.job_from_payload({
                        **generic, "downloadProfileId": profiles["audible"]["id"]}))
                    report["cases"]["legacy-generic"] = {"auto": legacy_auto, "manual": legacy_manual}
                    check("legacy_auto_profile_override_preserved", matches(legacy_expected, legacy_auto))
                    check("legacy_manual_profile_priority_preserved", matches({
                        **legacy_expected, "audioQuality": "best", "includeAudio": True,
                        "profileId": profiles["audible"]["id"]}, legacy_manual))
                    if history_retry:
                        from urllib.parse import urlencode
                        from download_profile_policy import DownloadProfileApplicationError
                        generic_history = job_history._safe_retry_payload(
                            engine.job_to_payload(engine.job_from_payload(generic)))
                        check("legacy_history_remains_generic", "quickFormatIntent" not in generic_history
                              and "videoFormatId" not in generic_history and "downloadProfileId" not in generic_history)
                        protocol = engine.parse_job("galaxy-downloader://download?" + urlencode({
                            "url": ordinary_url, "video": "1080p", "audio": "128", "browser": "none",
                            "include_audio": "1", "profile": profiles["mute"]["id"],
                        }))
                        check("legacy_protocol_profile_override_preserved", matches(legacy_expected, effective(protocol)))
                        malformed = {"sourceUrl": ordinary_url, "quickFormatIntent": True,
                                     "browser": "none", "includeAudio": True, "selectedVideoHasAudio": False}
                        check("missing_exact_ids_disable_history_retry", job_history._safe_retry_payload(malformed) == {})
                        check("unsafe_exact_id_disables_history_retry", job_history._safe_retry_payload({
                            **malformed, "videoFormatId": "v1+best", "audioFormatId": "a1"}) == {})
                        check("ambiguous_audio_disables_history_retry", job_history._safe_retry_payload({
                            **malformed, "videoFormatId": "v1", "audioFormatId": None}) == {})
                        for label, invalid in (
                            ("missing_ids", malformed),
                            ("inconsistent_audio", {**malformed, "videoFormatId": "v1"}),
                            ("unrecognized_login", {**malformed, "videoFormatId": "v1", "audioFormatId": "a1",
                                                   "browser": "unexpected"}),
                        ):
                            try:
                                engine.job_from_payload(invalid)
                            except DownloadProfileApplicationError:
                                check("marked_quick_" + label + "_rejected", True)
                            else:
                                check("marked_quick_" + label + "_rejected", False)
        report["passed"] = bool(checks) and all(checks.values()) and not report["forbiddenCalls"]
    except BaseException:
        import traceback
        report["exception"] = traceback.format_exc()
        raise
    finally:
        output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps({"passed": report["passed"], "checks": len(checks),
                          "failed": [key for key, value in checks.items() if not value],
                          "forbiddenCalls": report["forbiddenCalls"]}, ensure_ascii=False))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--history-retry", action="store_true",
                        help="Additionally exercise real persisted retry sanitization and malformed intent rejection.")
    args = parser.parse_args()
    raise SystemExit(run(args.source.resolve(), args.out.resolve(), args.history_retry))
