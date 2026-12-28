from __future__ import annotations

from copy import deepcopy
from dataclasses import replace
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
LOCAL_ENGINE = ROOT / "local-engine"
if str(LOCAL_ENGINE) not in sys.path:
    sys.path.insert(0, str(LOCAL_ENGINE))

from desktop_hooks import registered_after_build_ui_hooks  # noqa: E402
from desktop_quick_download import (  # noqa: E402
    QuickPreview,
    _format_rows,
    _human_duration,
    _option_label,
    _submission_result,
    build_quick_download_payload,
    install_desktop_quick_download,
    preview_from_parse_result,
    run_desktop_quick_download_self_test,
)


def parse_result(*, muxed: bool = False):
    video = {
        "id": "video:22" if muxed else "video:137",
        "formatId": "22" if muxed else "137",
        "label": "720p · AVC · MP4 · 含音频" if muxed else "1080p · AVC · MP4",
        "streamType": "muxed" if muxed else "video-only",
        "height": 720 if muxed else 1080,
        "filesizeApprox": 25 * 1024 * 1024,
    }
    return {
        "success": True,
        "data": {
            "title": "  Demo   video  ",
            "platform": "youtube",
            "duration": 125,
            "collectionCount": 1,
            "downloadVideoUrl": "https://signed.example/video?token=secret",
            "formatCatalog": {
                "videoOptions": [video],
                "audioOptions": [
                    {
                        "id": "audio:251",
                        "formatId": "251",
                        "label": "160 kbps · OPUS · WEBM",
                        "streamType": "audio-only",
                        "audioBitrate": 160,
                    }
                ],
                "defaultVideoId": video["id"],
                "defaultAudioId": "audio:251",
            },
        },
    }


class QuickPreviewCoreTests(unittest.TestCase):
    def test_self_test(self):
        run_desktop_quick_download_self_test()

    def test_preview_uses_catalog_not_legacy_signed_url(self):
        preview = preview_from_parse_result("https://example.test/watch", parse_result())
        self.assertEqual(preview.title, "Demo video")
        self.assertEqual(preview.default_video_id, "video:137")
        self.assertEqual(preview.default_audio_id, "audio:251")
        self.assertNotIn("signed.example", str(preview))
        self.assertNotIn("downloadUrl", str(preview))

    def test_separate_stream_payload_uses_real_format_ids(self):
        preview = preview_from_parse_result("https://example.test/watch", parse_result())
        payload = build_quick_download_payload(
            preview,
            selected_video_id="video:137",
            selected_audio_id="audio:251",
            browser="edge",
        )
        self.assertEqual(payload["videoFormatId"], "137")
        self.assertEqual(payload["audioFormatId"], "251")
        self.assertFalse(payload["selectedVideoHasAudio"])
        self.assertTrue(payload["includeAudio"])
        self.assertEqual(payload["videoQuality"], "1080p")
        self.assertEqual(payload["browser"], "edge")

    def test_muxed_payload_ignores_separate_audio_selection(self):
        preview = preview_from_parse_result("https://example.test/watch", parse_result(muxed=True))
        payload = build_quick_download_payload(
            preview,
            selected_video_id="video:22",
            selected_audio_id="audio:251",
        )
        self.assertEqual(payload["videoFormatId"], "22")
        self.assertIsNone(payload["audioFormatId"])
        self.assertTrue(payload["selectedVideoHasAudio"])
        self.assertTrue(payload["includeAudio"])

    def test_audio_only_payload_is_supported(self):
        preview = QuickPreview(
            source_url="https://example.test/audio",
            title="Audio",
            platform="soundcloud",
            duration_seconds=30,
            video_options=(),
            audio_options=(
                {
                    "id": "audio:251",
                    "formatId": "251",
                    "label": "160 kbps · OPUS",
                    "streamType": "audio-only",
                    "audioBitrate": 160,
                },
            ),
            default_video_id=None,
            default_audio_id="audio:251",
            collection_count=1,
        )
        payload = build_quick_download_payload(
            preview,
            selected_video_id=None,
            selected_audio_id="audio:251",
        )
        self.assertIsNone(payload["videoFormatId"])
        self.assertEqual(payload["audioFormatId"], "251")
        self.assertEqual(payload["videoQuality"], "audio-only")

    def test_parse_errors_are_stable(self):
        with self.assertRaisesRegex(ValueError, "AUTH_REQUIRED"):
            preview_from_parse_result(
                "https://example.test/private",
                {"success": False, "code": "AUTH_REQUIRED", "error": "请登录"},
            )

    def test_no_formats_fail_closed_at_download(self):
        preview = preview_from_parse_result(
            "https://example.test/article",
            {"success": True, "data": {"title": "Article", "formatCatalog": {}}},
        )
        self.assertFalse(preview.has_exact_formats)
        with self.assertRaisesRegex(ValueError, "没有可用于本机下载"):
            build_quick_download_payload(preview, selected_video_id=None, selected_audio_id=None)

    def test_unknown_default_ids_are_not_trusted(self):
        result = parse_result()
        result["data"]["formatCatalog"]["defaultVideoId"] = "video:does-not-exist"
        preview = preview_from_parse_result("https://example.test/watch", result)
        self.assertIsNone(preview.default_video_id)
        self.assertEqual(len(preview.video_options), 1)
        with self.assertRaisesRegex(ValueError, "有效的视频格式"):
            build_quick_download_payload(preview, selected_video_id=None, selected_audio_id="audio:251")

    def test_missing_recommendation_is_explicitly_unselected(self):
        result = parse_result()
        del result["data"]["formatCatalog"]["defaultAudioId"]
        preview = preview_from_parse_result("https://example.test/watch", result)
        self.assertIsNone(preview.default_audio_id)
        self.assertEqual(preview.default_video_id, "video:137")

    def test_repeated_public_id_dedupes_only_identical_content(self):
        result = parse_result()
        catalog = result["data"]["formatCatalog"]
        catalog["videoOptions"].append(deepcopy(catalog["videoOptions"][0]))
        before = deepcopy(result)
        preview = preview_from_parse_result("https://example.test/watch", result)
        self.assertEqual(len(preview.video_options), 1)
        self.assertEqual(result, before)
        catalog["videoOptions"][1]["streamType"] = "muxed"
        with self.assertRaisesRegex(ValueError, "冲突的格式标识"):
            preview_from_parse_result("https://example.test/watch", result)

    def test_mismatched_public_identity_is_not_admitted(self):
        result = parse_result()
        catalog = result["data"]["formatCatalog"]
        catalog["videoOptions"][0]["formatId"] = "different"
        preview = preview_from_parse_result("https://example.test/watch", result)
        self.assertEqual(preview.video_options, ())
        self.assertIsNone(preview.default_video_id)

    def test_unknown_audio_does_not_turn_separate_video_silent(self):
        preview = preview_from_parse_result("https://example.test/watch", parse_result())
        with self.assertRaisesRegex(ValueError, "有效的音频格式"):
            build_quick_download_payload(preview, selected_video_id="video:137", selected_audio_id="audio:missing")
        payload = build_quick_download_payload(preview, selected_video_id="video:137", selected_audio_id=None)
        self.assertFalse(payload["includeAudio"])
        self.assertIsNone(payload["audioFormatId"])
        ambiguous = replace(preview, audio_options=preview.audio_options*2)
        with self.assertRaisesRegex(ValueError, "有效的音频格式"):
            build_quick_download_payload(ambiguous, selected_video_id="video:137", selected_audio_id="audio:251")
        muxed = preview_from_parse_result("https://example.test/watch", parse_result(muxed=True))
        payload = build_quick_download_payload(muxed, selected_video_id="video:22", selected_audio_id="audio:missing")
        self.assertTrue(payload["includeAudio"])
        self.assertIsNone(payload["audioFormatId"])

    def test_identical_metadata_get_unique_ordered_labels_with_exact_id(self):
        preview = preview_from_parse_result("https://example.test/watch", parse_result())
        first = preview.video_options[0]
        second = {**first, "id":"video:138", "formatId":"138"}
        options = (first, second)
        before = deepcopy(options)
        rows = _format_rows(options, "video")
        self.assertEqual(tuple(option_id for option_id, _ in rows), ("video:137","video:138"))
        self.assertEqual(len({label for _, label in rows}), 2)
        self.assertIn("ID 137", rows[0][1])
        self.assertIn("ID 138", rows[1][1])
        self.assertEqual(options, before)

    def test_format_label_adds_size_without_exposing_url(self):
        label = _option_label(
            {
                "formatId": "137",
                "label": "1080p · AVC",
                "filesize": 5 * 1024 * 1024,
                "downloadUrl": "https://should-not-appear.example/secret",
            }
        )
        self.assertIn("5.0 MB", label)
        self.assertNotIn("http", label)

    def test_duration_formatting(self):
        self.assertEqual(_human_duration(125), "2:05")
        self.assertEqual(_human_duration(3661), "1:01:01")

    def test_submission_normalizes_queue_contract(self):
        result = SimpleNamespace(accepted=True, message="queued", code="QUEUED")
        self.assertEqual(_submission_result(result), (True, "queued", "QUEUED"))
        self.assertEqual(_submission_result((True, "accepted")), (True, "accepted", ""))


class QuickPreviewArchitectureTests(unittest.TestCase):
    def test_desktop_hook_is_registered_without_wrapping_build_ui(self):
        class Window:
            pass

        engine = SimpleNamespace(EngineWindow=Window)
        install_desktop_quick_download(engine)
        self.assertIn("desktop-quick-download", registered_after_build_ui_hooks(Window))
        self.assertFalse(hasattr(Window, "_build_ui"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
