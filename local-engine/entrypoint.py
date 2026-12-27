from __future__ import annotations

import sys
import time
import threading
from urllib.parse import urlparse

import bridge
import image_download
import web_document
from parse_cancellation import cancelled_result, invoke_parser, terminal_parse_result
from archive_policy import install_archive_policy
from batch_identity import install_batch_identity_policy, run_batch_identity_self_test
from batch_input import run_batch_input_self_test
from batch_submission import run_batch_submission_self_test
from bridge_submission_policy import StructuredLocalBridge
from desktop_ai import install_desktop_ai, run_desktop_ai_self_test
from desktop_ai_providers import install_desktop_ai_providers, run_desktop_ai_providers_self_test
from desktop_ai_tasks import install_desktop_ai_tasks, run_desktop_ai_tasks_self_test
from desktop_asr import install_desktop_asr, run_desktop_asr_self_test
from desktop_transcript import install_desktop_transcript, run_desktop_transcript_self_test
from desktop_download_workbench import (
    install_desktop_download_workbench,
    run_desktop_download_workbench_self_test,
)
from desktop_extras import install_desktop_extras
from desktop_gallery_dl import install_desktop_gallery_dl, run_desktop_gallery_dl_self_test
from desktop_learning import install_desktop_learning, run_desktop_learning_self_test
from desktop_manager import install_desktop_manager
from desktop_marketplace import install_desktop_marketplace, run_desktop_marketplace_self_test
from desktop_music import install_desktop_music, run_desktop_music_self_test
from desktop_platform_features import install_desktop_platform_features, run_desktop_platform_features_self_test
from desktop_profile_manager import install_desktop_profile_manager, run_desktop_profile_manager_self_test
from desktop_quick_download import install_desktop_quick_download, run_desktop_quick_download_self_test
from desktop_reader import install_desktop_reader, run_desktop_reader_self_test
from desktop_runtime import install_desktop_runtime
from desktop_tools import install_desktop_tools
from desktop_transfers import install_desktop_transfers, run_desktop_transfers_self_test
from desktop_ui import install_desktop_ui
from document_policy import (
    install_document_policy,
    parse_web_document,
    prefer_media_first,
    should_try_web_document,
)
from dynamic_document import parse_dynamic_web_document
from exact_format_policy import install_exact_format_policy, run_exact_format_policy_self_test
from download_profile_policy import install_download_profile_policy, run_download_profile_policy_self_test
from failure_policy import run_failure_policy_self_test
from gallery_dl_bridge import GalleryDlLocalBridge, install_gallery_dl_bridge, run_gallery_dl_bridge_self_test
from gallery_dl_executor import install_gallery_dl_executor, run_gallery_dl_executor_self_test
from image_archive_policy import install_image_archive_policy
from image_bridge import ImageBridge
from image_download import (
    _IMAGE_JOB_LOCK,
    _sniff_extension,
    _wechat_original_candidate,
    cancel_image_download_job,
)
from job_history import install_history_policy, run_history_self_test
from job_queue import install_job_queue_policy
from job_scheduler import media_worker_slot_busy, run_job_scheduler_self_test
from media_cleanup import run_media_cleanup_self_test
from media_cleanup_workbench import (
    cancel_active_media_cleanup,
    install_media_cleanup_workbench,
    media_cleanup_active,
    run_media_cleanup_workbench_self_test,
)
from media_cleanup_workbench_v2 import (
    install_media_cleanup_workbench_v2_patch,
    run_media_cleanup_workbench_v2_self_test,
)
from media_policy import install_media_policy
from nfo_integration_policy import install_nfo_sidecar_policy, run_nfo_integration_self_test
from pause_resume_policy import install_pause_resume_policy, run_pause_resume_self_test
from resume_bridge import PauseResumeLocalBridge, install_resume_bridge, run_resume_bridge_self_test
from queue_controls import install_queue_controls, run_queue_controls_self_test
from recovery_display import install_recovery_display, run_recovery_display_self_test
from recovery_policy import install_recovery_policy, run_recovery_self_test
from runtime_health import install_runtime_health, run_runtime_health_self_test
from runtime_storage import run_runtime_storage_self_test
from runtime_paths_policy import (
    install_runtime_paths_policy,
    run_runtime_paths_policy_self_test,
)
from task_center import install_task_center, run_task_center_self_test
from tool_manager import install_tool_manager, run_tool_manager_self_test
from url_policy import is_public_http_url, validated_public_http_url
from workspace_policy import install_workspace_policy, run_workspace_self_test

# Static document redirects and CDP request interception resolve this helper from
# the shared web_document module at request time. Install the fail-closed public
# URL boundary before either parser begins serving requests.
web_document._safe_http_url = is_public_http_url
install_document_policy()
_original_media_parse = bridge.parse_with_bundled_ytdlp


def _bad_source_url() -> dict[str, object]:
    return {
        "success": False,
        "code": "BAD_REQUEST",
        "status": 400,
        "error": "仅允许解析公网 HTTP(S) 链接，localhost、私网、保留地址和带凭据的 URL 已被阻止。",
    }


def _document_fallback(source_url: str, browser: str, *, cancel_event: threading.Event | None = None):
    if cancel_event is not None and cancel_event.is_set():
        return cancelled_result()
    if not should_try_web_document(source_url):
        return None

    document = invoke_parser(parse_web_document, source_url, browser, cancel_event)
    if document.get("success") or terminal_parse_result(document):
        return document

    dynamic = invoke_parser(parse_dynamic_web_document, source_url, browser, cancel_event)
    if dynamic.get("success") or terminal_parse_result(dynamic):
        return dynamic
    return None


def _hybrid_parse(source_url: str, browser: str = "none", *, cancel_event: threading.Event | None = None):
    """Use the correct parser order for media, documents and mixed social posts.

    Explicit document/photo routes use the document parser first. Ambiguous
    social post routes (Instagram /p/, X status, Reddit comments, Threads, etc.)
    are media-first so a real video is never replaced by page-wide image assets.
    If yt-dlp finds no playable media, the document parser still gets a chance to
    return a genuine carousel/photo post.
    """
    if cancel_event is not None and cancel_event.is_set():
        return cancelled_result()
    if not is_public_http_url(source_url):
        return _bad_source_url()
    if cancel_event is not None and cancel_event.is_set():
        return cancelled_result()

    if prefer_media_first(source_url):
        media = invoke_parser(_original_media_parse, source_url, browser, cancel_event)
        if media.get("success") or terminal_parse_result(media):
            return media
        document = invoke_parser(_document_fallback, source_url, browser, cancel_event)
        if document is not None:
            return document
        return media

    document = invoke_parser(_document_fallback, source_url, browser, cancel_event)
    if document is not None:
        return document
    return invoke_parser(_original_media_parse, source_url, browser, cancel_event)


# LocalBridge resolves this function from the bridge module at request time, so
# assigning it before engine.main() starts the HTTP server is sufficient and
# avoids duplicating the stable bridge implementation.
bridge._valid_source_url = is_public_http_url
bridge.parse_with_bundled_ytdlp = _hybrid_parse

# parse_job() and job_from_payload() resolve this global when a protocol/HTTP
# download request is received. Patching it once at process start keeps parse,
# bridge downloads, and galaxy-downloader:// launches on the same public-URL
# boundary without duplicating the engine's stable job normalization logic.
import engine  # noqa: E402  import after bridge/document policy installation

engine._validated_source_url = validated_public_http_url
# Policy order matters: archive/media fields extend Job first. NFO then wraps
# those media behaviors so metadata uses the exact same source/cookies/collection
# request while its temporary JSON remains isolated. Exact format selection is
# installed after both so an explicit format_id still wins over generic media
# preferences. Workspace owns persistent output/transport defaults; recovery then
# adds optional per-job transport overrides without mutating those defaults. The
# queue captures that final Job type; queue/history/runtime policies wrap
# execution; presentation is installed last before the first Tk instance exists.
# Runtime paths are installed first so every later policy can resolve mutable
# storage without assuming Windows.
install_runtime_paths_policy(engine)
install_tool_manager(engine)
install_archive_policy(engine)
install_media_policy(engine)
install_nfo_sidecar_policy(engine)
install_exact_format_policy(engine)
install_workspace_policy(engine)
install_download_profile_policy(engine)
install_recovery_policy(engine)
install_batch_identity_policy(engine)
install_pause_resume_policy(engine)
install_job_queue_policy(engine)
install_resume_bridge(engine)
# gallery-dl remains an explicit execution mode. Install its bounded executor
# before the bridge layer so EngineWindow exposes the trusted submit callback
# when the loopback bridge is constructed; no yt-dlp fallback is introduced.
install_gallery_dl_executor(engine)
install_gallery_dl_bridge(engine)
install_queue_controls(engine)
install_history_policy(engine)
install_runtime_health(engine)
install_image_archive_policy(image_download)
install_desktop_ui(engine)
install_desktop_quick_download(engine)
install_desktop_download_workbench(engine)
install_desktop_extras(engine)
# Expose the already-implemented, explicit gallery-dl fallback in the production
# desktop workbench. Its UI hook runs after Quick Download (order 47 vs 40), so
# the quick panel exists before the fallback card is attached.
install_desktop_gallery_dl(engine)
install_desktop_manager(engine)
install_desktop_runtime(engine)
install_desktop_tools(engine)
# Platform integrations are installed before the higher-level workspaces so
# media-library/subscription state, bandwidth controls, clipboard, tray and the
# global hotkey are available to every advanced surface.
install_desktop_platform_features(engine)
install_desktop_profile_manager(engine)
install_desktop_ai(engine)
install_desktop_ai_providers(engine)
install_desktop_ai_tasks(engine)
install_desktop_asr(engine)
install_desktop_transcript(engine)
install_desktop_reader(engine)
install_desktop_learning(engine)
install_desktop_music(engine)
install_desktop_marketplace(engine)
install_desktop_transfers(engine)
install_media_cleanup_workbench_v2_patch()
install_media_cleanup_workbench(engine)
install_recovery_display(engine)
install_task_center(engine)

# A protocol handoff that reaches an already-running bridge but gets a 4xx (for
# example, a full queue) must still count as "the resident instance handled the
# launch". Otherwise engine.main() starts a second Tk process which can never
# bind port 17836. The website gets the actual 4xx directly and can show it; the
# protocol helper's responsibility is only single-instance coordination.
_original_protocol_handoff = engine.post_job_to_running_engine


def _single_instance_protocol_handoff(payload: dict[str, object], timeout: float = 0.8) -> bool:
    if _original_protocol_handoff(payload, timeout):
        return True
    return engine.bridge_is_running(timeout=min(max(timeout, 0.1), 0.8))


engine.post_job_to_running_engine = _single_instance_protocol_handoff


# EngineWindow used to destroy Tk immediately after setting the media cancel
# event. A bundled yt-dlp/FFmpeg child or the separate image worker could still
# be writing at that moment, leaving an orphan process or partial file. Keep the
# window alive in a cancelling state until both internal job locks are idle.
_original_close_app = engine.EngineWindow.close_app
ORIGINAL_IMAGE_PARSE_CLOSE_GRACE_SECONDS = 5.0


def _original_image_parser_active(window: engine.EngineWindow) -> bool:
    return any(worker.is_alive() for worker in getattr(window, "_quick_original_images_workers", ()))


def _graceful_close_app(window: engine.EngineWindow) -> None:
    if getattr(window, "_galaxy_close_pending", False):
        return

    # Determine the real owner phase before claiming close ownership or
    # touching independent waiting/parser work. Even the pending-close flag
    # can cause the scheduler to clear a queue during worker finalization.
    pause_for_exit = getattr(window, "pause_for_exit", None)
    close_state = getattr(window, "close_pause_state", None)
    wait_for_media = media_worker_slot_busy(window) and not window.running
    legacy_cancel = False
    if window.running:
        if callable(pause_for_exit):
            state = close_state() if callable(close_state) else "active"
            if state == "settling":
                wait_for_media = True
            else:
                accepted = bool(pause_for_exit())
                state = close_state() if callable(close_state) else ("settling" if not window.running else "active")
                wait_for_media = accepted or state in {"settling", "idle"}
                if not wait_for_media:
                    error = getattr(window, "pause_storage_error", lambda: "")()
                    from tkinter import messagebox
                    messagebox.showwarning(engine.APP_NAME,
                        (error or "当前下载尚未确认安全暂停，请稍后重试。") + "\n本次关闭已取消，等待队列及其他任务保持原状。",
                        parent=window)
                    return
        else:
            # Compatibility only for engines with no pause/recovery policy.
            legacy_cancel = True
    setattr(window, "_galaxy_close_pending", True)
    retry_resume_cleanup = getattr(window, "retry_terminal_resume_cleanup", None)
    if callable(retry_resume_cleanup):
        try:
            retry_resume_cleanup()
        except Exception:
            pass
    parse_token = getattr(window, "_quick_parse_token", None)
    if parse_token is not None:
        parse_token.set()
    original_token = getattr(window, "_quick_original_images_token", None)
    if original_token is not None:
        original_token.set()
    clear_queue = getattr(window, "clear_queued_jobs", None)
    if callable(clear_queue):
        clear_queue()

    media_active = media_worker_slot_busy(window)
    image_active = _IMAGE_JOB_LOCK.locked()
    cleanup_active = media_cleanup_active(window)
    original_parser_active = _original_image_parser_active(window)
    if not media_active and not image_active and not cleanup_active and not original_parser_active:
        _original_close_app(window)
        return

    original_parser_deadline = time.monotonic() + ORIGINAL_IMAGE_PARSE_CLOSE_GRACE_SECONDS
    if window.running and legacy_cancel:
        window.cancel_event.set()
    if image_active:
        cancel_image_download_job()
    if cleanup_active:
        cancel_active_media_cleanup(window)
    if wait_for_media:
        # An already committed pause or genuine terminal worker owns its
        # state until the full outer slot releases. Do not cancel again or
        # overwrite its completed/failed/paused output receipt.
        pass
    elif window.running or image_active or cleanup_active:
        window.set_status("Cancelling", "Waiting for local downloads to stop safely before exit")
    elif original_parser_active:
        window.set_status("Cancelling", "正在停止网页原图解析…")
    try:
        window.cancel_button.state(["disabled"])
    except Exception:
        pass

    def finish_when_idle() -> None:
        if (media_worker_slot_busy(window) or _IMAGE_JOB_LOCK.locked() or media_cleanup_active(window)
                or (_original_image_parser_active(window) and time.monotonic() < original_parser_deadline)):
            window.after(100, finish_when_idle)
            return
        # A media finalizer may only have encountered its terminal
        # cleanup fault after close admission. Retry exact known cleanup
        # once the complete slot is idle, without removing unknown versions.
        if callable(retry_resume_cleanup):
            try:
                retry_resume_cleanup()
            except Exception:
                pass
        # A noncooperative system DNS call may outlive the bounded grace.
        # Its token is already cancelled and Tk will never admit its result.
        _original_close_app(window)

    window.after(100, finish_when_idle)


engine.EngineWindow.close_app = _graceful_close_app


def _consume_open_protocol_request() -> bool:
    """Turn galaxy-downloader://open into a normal desktop-app launch.

    The installer already registers the galaxy-downloader protocol. Keeping this
    action outside engine.parse_job() avoids weakening the media download grammar
    while still giving the website a reliable "Open Local Engine" button.
    """
    for index, argument in enumerate(sys.argv[1:], start=1):
        if argument.startswith("--"):
            continue
        try:
            parsed = urlparse(argument)
        except ValueError:
            return False
        action = (parsed.netloc or parsed.path.lstrip("/")).lower()
        if parsed.scheme.lower() == engine.PROTOCOL and action == "open":
            del sys.argv[index]
            return True
        return False
    return False


def _run_image_self_test() -> None:
    sample = "https://mmbiz.qpic.cn/sz_mmbiz_jpg/demo/640?wx_fmt=jpeg&tp=webp&wxfrom=5"
    original = _wechat_original_candidate(sample)
    assert original is not None
    assert "/0?" in original
    assert "wx_fmt=jpeg" in original
    assert "tp=webp" not in original
    assert _sniff_extension(b"\xff\xd8\xff\xe0", "application/octet-stream", sample) == "jpg"
    assert _sniff_extension(b"RIFF\x00\x00\x00\x00WEBP", "", sample) == "webp"
    assert getattr(engine.EngineWindow, "_galaxy_queue_enabled", False) is True
    assert getattr(engine.EngineWindow, "_galaxy_queue_controls_installed", False) is True
    assert getattr(engine.EngineWindow, "_galaxy_history_installed", False) is True
    assert getattr(engine.EngineWindow, "_galaxy_runtime_health_installed", False) is True
    assert getattr(engine.EngineWindow, "_galaxy_desktop_ui_installed", False) is True
    assert getattr(engine.EngineWindow, "_galaxy_desktop_quick_download_installed", False) is True
    assert getattr(engine.EngineWindow, "_galaxy_desktop_download_workbench_installed", False) is True
    assert getattr(engine.EngineWindow, "_galaxy_desktop_extras_installed", False) is True
    assert getattr(engine.EngineWindow, "_galaxy_desktop_gallery_dl_installed", False) is True
    assert getattr(engine.EngineWindow, "_galaxy_desktop_manager_installed", False) is True
    assert getattr(engine.EngineWindow, "_galaxy_desktop_runtime_installed", False) is True
    assert getattr(engine.EngineWindow, "_galaxy_desktop_tools_installed", False) is True
    assert getattr(engine.EngineWindow, "_galaxy_desktop_ai_installed", False) is True
    assert getattr(engine.EngineWindow, "_galaxy_desktop_ai_providers_installed", False) is True
    assert getattr(engine.EngineWindow, "_galaxy_desktop_ai_tasks_installed", False) is True
    assert getattr(engine.EngineWindow, "_galaxy_desktop_asr_installed", False) is True
    assert getattr(engine.EngineWindow, "_galaxy_desktop_transcript_installed", False) is True
    assert getattr(engine.EngineWindow, "_galaxy_desktop_reader_installed", False) is True
    assert getattr(engine.EngineWindow, "_galaxy_desktop_learning_installed", False) is True
    assert getattr(engine.EngineWindow, "_galaxy_desktop_music_installed", False) is True
    assert getattr(engine.EngineWindow, "_galaxy_desktop_marketplace_installed", False) is True
    assert getattr(engine.EngineWindow, "_galaxy_desktop_transfers_installed", False) is True
    assert getattr(engine, "_galaxy_desktop_platform_features_installed", False) is True
    assert getattr(engine.EngineWindow, "_galaxy_desktop_profile_manager_installed", False) is True
    assert getattr(engine.EngineWindow, "_galaxy_media_cleanup_workbench_installed", False) is True
    assert getattr(engine.EngineWindow, "_galaxy_recovery_display_installed", False) is True
    assert getattr(engine.EngineWindow, "_galaxy_task_center_installed", False) is True
    assert getattr(engine, "_galaxy_runtime_paths_policy_installed", False) is True
    assert getattr(engine, "_galaxy_tool_manager_installed", False) is True
    assert getattr(engine.EngineWindow, "_galaxy_tool_manager_installed", False) is True
    assert getattr(engine.EngineWindow, "_galaxy_runtime_paths_policy_installed", False) is True
    assert getattr(engine, "_galaxy_archive_policy_installed", False) is True
    assert getattr(engine, "_galaxy_media_policy_installed", False) is True
    assert getattr(engine, "_galaxy_nfo_sidecar_policy_installed", False) is True
    assert getattr(engine, "_galaxy_exact_format_policy_installed", False) is True
    assert getattr(engine, "_galaxy_workspace_policy_installed", False) is True
    assert getattr(engine, "_galaxy_download_profile_policy_installed", False) is True
    assert getattr(engine, "_galaxy_recovery_policy_installed", False) is True
    assert getattr(engine, "_galaxy_batch_identity_installed", False) is True
    assert getattr(engine, "_galaxy_pause_resume_installed", False) is True
    assert getattr(engine, "_galaxy_resume_bridge_installed", False) is True
    assert getattr(engine, "_galaxy_gallery_dl_executor_installed", False) is True
    assert getattr(engine.EngineWindow, "_galaxy_gallery_dl_executor_installed", False) is True
    assert getattr(engine, "_galaxy_gallery_dl_bridge_installed", False) is True
    assert getattr(engine, "_galaxy_runtime_health_installed", False) is True
    assert getattr(engine, "_galaxy_recovery_display_installed", False) is True
    assert getattr(engine, "_galaxy_task_center_installed", False) is True
    assert getattr(image_download, "_galaxy_image_archive_policy_installed", False) is True
    assert issubclass(PauseResumeLocalBridge, StructuredLocalBridge)
    assert issubclass(GalleryDlLocalBridge, PauseResumeLocalBridge)
    assert engine.LocalBridge is GalleryDlLocalBridge
    assert engine.post_job_to_running_engine is _single_instance_protocol_handoff
    run_media_cleanup_self_test()
    run_media_cleanup_workbench_self_test()
    run_media_cleanup_workbench_v2_self_test()
    run_batch_input_self_test()
    run_batch_identity_self_test(engine)
    run_batch_submission_self_test()
    run_job_scheduler_self_test()
    run_queue_controls_self_test()
    run_failure_policy_self_test()
    run_recovery_self_test()
    run_pause_resume_self_test()
    run_resume_bridge_self_test()
    run_gallery_dl_executor_self_test()
    run_gallery_dl_bridge_self_test()
    run_recovery_display_self_test()
    run_history_self_test()
    run_workspace_self_test()
    run_download_profile_policy_self_test()
    run_runtime_health_self_test()
    run_runtime_paths_policy_self_test()
    run_runtime_storage_self_test()
    run_tool_manager_self_test()
    run_nfo_integration_self_test()
    run_exact_format_policy_self_test()
    run_desktop_quick_download_self_test()
    run_desktop_download_workbench_self_test()
    run_desktop_gallery_dl_self_test()
    run_desktop_platform_features_self_test()
    run_desktop_profile_manager_self_test()
    run_desktop_ai_self_test()
    run_desktop_ai_providers_self_test()
    run_desktop_ai_tasks_self_test()
    run_desktop_asr_self_test()
    run_desktop_transcript_self_test()
    run_desktop_reader_self_test()
    run_desktop_learning_self_test()
    run_desktop_music_self_test()
    run_desktop_marketplace_self_test()
    run_desktop_transfers_self_test()
    run_task_center_self_test()


def _run_ui_smoke_test() -> int:
    """Construct the fully wrapped Tk desktop UI and close cleanly."""
    app = engine.EngineWindow(None)
    app.withdraw()
    app.update_idletasks()
    app.after(100, app.close_app)
    app.mainloop()
    return 0


def _cancel_image_worker_before_exit(timeout_seconds: float = 40.0) -> None:
    """Best-effort cleanup for non-GUI exits and unexpected main-loop returns."""
    if not _IMAGE_JOB_LOCK.locked():
        return
    cancel_image_download_job()
    deadline = time.monotonic() + timeout_seconds
    while _IMAGE_JOB_LOCK.locked() and time.monotonic() < deadline:
        time.sleep(0.05)


def main() -> int:
    _consume_open_protocol_request()
    if "--self-test" in sys.argv:
        _run_image_self_test()
        return engine.main()
    if "--version" in sys.argv:
        return engine.main()
    if "--ui-smoke-test" in sys.argv:
        return _run_ui_smoke_test()

    # A second loopback bridge handles direct image/original-asset downloads.
    # It never routes image bytes through Galaxy's public Cloudflare/Container
    # infrastructure; the user's machine connects to the source CDN directly.
    image_bridge = ImageBridge(engine.VERSION)
    started = image_bridge.start()
    try:
        return engine.main()
    finally:
        _cancel_image_worker_before_exit()
        if started:
            image_bridge.stop()


if __name__ == "__main__":
    raise SystemExit(main())
