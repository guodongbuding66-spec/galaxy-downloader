"""Actual native resolved-output identity boundary, without extraction.

The original EngineWindow worker stops at the real MediaOutputSession
constructor after recording its payload. All Jobs use self-authored URLs and
isolated state. No network, GUI, subprocess/extractor or real file download runs.
"""
from __future__ import annotations

import argparse
from dataclasses import asdict
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import threading
import tkinter as tk
from types import SimpleNamespace
from unittest.mock import patch


def run(source: Path, out: Path) -> int:
    commit, tree = subprocess.check_output(["git", "rev-parse", "HEAD", "HEAD^{tree}"],
                                           cwd=source, text=True).splitlines()
    sys.path[:0] = [str(source / "scripts"), str(source / "local-engine")]
    from native_test_runtime import isolated_runtime
    report = {"sourceCommit": commit, "sourceTree": tree, "passed": False,
              "checks": {}, "cases": {}, "forbiddenCalls": []}
    checks = report["checks"]

    def check(key, value):
        checks[key] = bool(value)

    def forbidden(*_a, **_kw):
        report["forbiddenCalls"].append("unexpected GUI, network, worker, or command execution")
        raise AssertionError("Owned contract stops before download")

    class BoundaryObserved(RuntimeError):
        pass

    assert not out.exists(), out
    out.parent.mkdir(parents=True, exist_ok=True)
    try:
        with tempfile.TemporaryDirectory(prefix="owned-quick-output-identity-") as td:
            root = Path(td)
            os.environ.update(isolated_runtime(root / "runtime"))
            for key, name in (("HOME", "home"), ("XDG_CACHE_HOME", "cache"),
                              ("XDG_CONFIG_HOME", "config"), ("XDG_DATA_HOME", "data"),
                              ("XDG_STATE_HOME", "state")):
                child = root / name
                child.mkdir()
                os.environ[key] = str(child)
            downloads = root / "downloads"
            downloads.mkdir()
            with (patch.object(tk.Tk, "__init__", forbidden),
                  patch.object(socket, "getaddrinfo", forbidden),
                  patch.object(socket, "create_connection", forbidden),
                  patch.object(socket.socket, "connect", forbidden),
                  patch.object(socket.socket, "connect_ex", forbidden)):
                # Retain the actual original worker's code, then install all
                # normal Job and serializer policies before invoking it.
                import engine
                base_worker = engine.EngineWindow._run_job
                import entrypoint, download_profiles, native_media_output, yt_dlp.cookies
                from desktop_quick_download import preview_from_parse_result, build_quick_download_payload
                from runtime_storage import state_dir
                assert entrypoint.engine is engine
                real_session = native_media_output.MediaOutputSession
                source_url = "https://owned-r126.invalid/identity"
                generic_url = "https://owned-r126-profile.invalid/generic"
                profile = download_profiles.create_profile(
                    engine, "Owned profile",
                    settings={"video": "720p", "audio": "best", "browser": "none",
                              "directory": "Owned/QA", "filename": "Owned %(id)s"},
                    patterns=["owned-r126-profile.invalid/*"])
                preview = preview_from_parse_result(source_url, {"success": True, "data": {
                    "title": "Owned exact metadata", "formatCatalog": {
                        "videoOptions": [{"id": "video:v1", "formatId": "v1", "label": "1080p",
                                          "streamType": "video-only", "height": 1080}],
                        "audioOptions": [{"id": "audio:a1", "formatId": "a1", "label": "128 kbps",
                                          "streamType": "audio-only", "audioBitrate": 128}],
                        "defaultVideoId": "video:v1", "defaultAudioId": "audio:a1",
                    },
                }})
                quick = build_quick_download_payload(preview, selected_video_id="video:v1", selected_audio_id="audio:a1")
                unmarked_exact = {k: v for k, v in quick.items() if k != "quickFormatIntent"}
                requests = {
                    "ordinary-generic": {"sourceUrl": generic_url, "videoQuality": "best", "browser": "none"},
                    "unmarked-exact": unmarked_exact,
                    "marked-exact": quick,
                    "marked-other-audio": {**quick, "audioFormatId": "a2"},
                    "marked-other-browser": {**quick, "browser": "edge"},
                    "marked-profile-output": {**quick, "downloadProfileId": profile["id"]},
                }

                def validate_owned(url):
                    assert url in {source_url, generic_url}
                    return url

                def fingerprint(payload):
                    session = real_session(downloads, state_dir(engine), payload, engine.VERSION, lambda: False)
                    result = (session.fingerprint, session.can_reuse)
                    assert session.finish() is None
                    return result

                with (patch.object(engine, "_validated_source_url", validate_owned),
                      patch.object(engine, "default_download_dir", return_value=downloads),
                      patch.object(engine, "YoutubeDL", forbidden),
                      patch.object(engine, "external_ytdlp_path", forbidden),
                      patch.object(engine, "download_with_external_ytdlp", forbidden),
                      patch.object(yt_dlp.cookies, "extract_cookies_from_browser", forbidden),
                      patch.object(subprocess, "Popen", forbidden),
                      patch.object(native_media_output, "getproxies", return_value={})):
                    for name, request in requests.items():
                        job = engine.job_from_payload(request)
                        # Independent legacy formula: serialize all final
                        # resolved fields, remove only the newly introduced
                        # provenance keys (no other fields existed to remove).
                        legacy = dict(engine.job_to_payload(job))
                        legacy.update(asdict(job))
                        legacy.pop("quickFormatIntent", None)
                        legacy.pop("quick_format_intent", None)

                        captured, status = [], []

                        def observe(root_path, storage, payload, version, cancelled):
                            assert Path(root_path) == downloads and version == engine.VERSION
                            assert not cancelled()
                            actual = real_session(root_path, storage, payload, version, cancelled)
                            captured.append((dict(payload), actual.fingerprint, actual.can_reuse))
                            assert actual.finish() is None
                            # Deliberately stop at the constructor boundary,
                            # before even asking which extractor is installed.
                            raise BoundaryObserved("QUICK_OUTPUT_BOUNDARY_OWNED_STOP")

                        holder = SimpleNamespace(job=job, cancel_event=threading.Event(), running=True,
                                                 set_status=lambda *a: status.append(a),
                                                 _update_bridge=lambda **_kw: None,
                                                 ui=lambda *_a: None,
                                                 cancel_button=SimpleNamespace(state=lambda *_a: None))
                        with patch.object(engine, "MediaOutputSession", side_effect=observe):
                            base_worker(holder)
                        assert len(captured) == 1 and status == [
                            ("Download failed", "QUICK_OUTPUT_BOUNDARY_OWNED_STOP")] and not holder.running
                        actual, digest, reuse = captured[0]
                        expected_digest, expected_reuse = fingerprint(legacy)
                        report["cases"][name] = {"resolvedPayloadMatchesLegacy": actual == legacy,
                                                 "fingerprint": digest, "legacyFingerprint": expected_digest,
                                                 "canReuse": reuse}
                        check(name + "_identical_final_fields_except_marker", actual == legacy)
                        check(name + "_legacy_fingerprint_preserved", digest == expected_digest)
                        check(name + "_legacy_reuse_scope_preserved", reuse == expected_reuse)

                    cases = report["cases"]
                    check("same_resolved_exact_job_across_provenance",
                          cases["unmarked-exact"]["fingerprint"] == cases["marked-exact"]["fingerprint"])
                    check("changed_actual_audio_still_changes_fingerprint",
                          cases["marked-other-audio"]["fingerprint"] != cases["marked-exact"]["fingerprint"])
                    check("changed_actual_login_still_changes_fingerprint_and_forbids_reuse",
                          cases["marked-other-browser"]["fingerprint"] != cases["marked-exact"]["fingerprint"]
                          and not cases["marked-other-browser"]["canReuse"])
                    check("changed_profile_output_still_changes_fingerprint",
                          cases["marked-profile-output"]["fingerprint"] != cases["marked-exact"]["fingerprint"])
                    # The general receipt guard remains untouched. Arbitrary
                    # payload callers do NOT gain a new ignored field.
                    direct = {"sourceUrl": source_url, "browser": "none"}
                    check("core_receipt_guard_still_hashes_arbitrary_fields",
                          fingerprint(direct)[0] != fingerprint({**direct, "quickFormatIntent": True})[0])
        report["passed"] = bool(checks) and all(checks.values()) and not report["forbiddenCalls"]
    except BaseException:
        import traceback
        report["exception"] = traceback.format_exc()
        raise
    finally:
        out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps({"passed": report["passed"], "checks": len(checks),
                          "failed": [key for key, value in checks.items() if not value],
                          "forbiddenCalls": report["forbiddenCalls"]}))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--source", type=Path, default=Path(__file__).resolve().parents[1])
    p.add_argument("--out", type=Path, required=True)
    args = p.parse_args()
    raise SystemExit(run(args.source.resolve(), args.out.resolve()))
