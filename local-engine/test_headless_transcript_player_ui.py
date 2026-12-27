from __future__ import annotations

import unittest
from pathlib import Path

from headless_web_dashboard import _DASHBOARD_ASSETS, _with_learning_assets


_ROOT = Path(__file__).with_name("web-dashboard")


class HeadlessTranscriptPlayerUiTests(unittest.TestCase):
    def test_player_assets_are_registered_and_injected(self) -> None:
        self.assertIn("/dashboard/transcript-player.js", _DASHBOARD_ASSETS)
        self.assertIn("/dashboard/transcript-player.css", _DASHBOARD_ASSETS)
        rendered = _with_learning_assets(b"<html><head></head><body></body></html>", "index.html")
        self.assertIn(b"/dashboard/transcript-player.css", rendered)
        self.assertIn(b"/dashboard/transcript-player.js", rendered)

    def test_transcript_rows_publish_safe_seek_metadata(self) -> None:
        script = (_ROOT / "app.js").read_text(encoding="utf-8")
        self.assertIn("data-transcript-seek", script)
        self.assertIn("data-transcript-end", script)
        self.assertIn("data-transcript-media-id", script)
        self.assertIn('aria-label="Seek ', script)
        self.assertNotIn("Web Dashboard has no media streaming endpoint yet", script)

    def test_player_uses_opaque_ticket_and_html5_seek(self) -> None:
        script = (_ROOT / "transcript-player.js").read_text(encoding="utf-8")
        self.assertIn("/playback-ticket", script)
        self.assertIn("playbackPathPattern", script)
        self.assertIn("playbackPathPattern", script)
        self.assertIn("media.currentTime", script)
        self.assertIn("timeupdate", script)
        self.assertIn("syncActiveSegment", script)
        self.assertIn("scrollIntoView", script)
        self.assertIn("aria-current", script)
        self.assertIn("headers.Authorization = 'Bearer ' + token", script)
        self.assertNotIn("file://", script)
        self.assertNotIn("filePath", script)
        self.assertNotIn("localPath", script)
        self.assertNotIn("?token=", script)
        self.assertNotIn("?access_token=", script)

    def test_library_preview_reuses_registered_player_assets_and_existing_ticket(self) -> None:
        html = (_ROOT / "index.html").read_text(encoding="utf-8")
        app = (_ROOT / "app.js").read_text(encoding="utf-8")
        player = (_ROOT / "transcript-player.js").read_text(encoding="utf-8")
        for widget in ("libraryPreview", "libraryPreviewTitle", "libraryPreviewStage",
                       "libraryPreviewStatus", "libraryPreviewClose", "libraryPreviewRetry"):
            self.assertEqual(html.count('id="' + widget + '"'), 1)
        self.assertIn("item.available === true", app)
        self.assertIn("data-library-preview", app)
        self.assertIn('aria-controls="libraryPreview"', app)
        self.assertIn("data-media-transcript", app)
        self.assertIn("issuePlayback(item.mediaId, session.controller.signal)", player)
        self.assertIn("libraryCurrent(session)", player)
        self.assertIn("closeLibraryPreview", player)
        self.assertIn("LIBRARY_METADATA_WAIT", player)
        self.assertIn("media.controls = true", player)
        # New library mount uses the real browser controls, not transcript seek
        # semantics: neither a synthetic clock nor an implicit autoplay.
        mount = player.split("function mountLibraryMedia(", 1)[1].split("async function openLibraryPreview(", 1)[0]
        self.assertNotIn("media.play()", mount)
        self.assertIn("media.ended", mount)
        self.assertIn("media.currentTime", mount)
        self.assertIn("media.paused", mount)

    def test_chinese_library_labels_keep_machine_fields(self) -> None:
        app = (_ROOT / "app.js").read_text(encoding="utf-8")
        library = app.split("const libraryMediaTypeLabels", 1)[1].split("function mediaTitle(", 1)[0]
        for label in ("当前页", "第 ", "视频", "音频", "图片", "其他", "可用", "缺失",
                      "查看转写", "没有匹配的媒体项目", "正在读取媒体库", "媒体库暂不可用",
                      "读取媒体库失败", "同步媒体库失败", "连接认证已失效"):
            self.assertIn(label, library)
        for old in ("items on this page", "'Available' : 'Missing'", ">Transcript</button>",
                    "No media items match this filter", "Loading Library", "Library is unavailable"):
            self.assertNotIn(old, library)
        self.assertIn("esc(item.title || item.fileName)", library)
        self.assertIn("esc(item.fileName || item.id)", library)
        self.assertIn("esc(item.sourceHost || '—')", library)
        self.assertIn("params.set('type', state.mediaType)", library)

    def test_player_styles_keep_timestamp_target_accessible(self) -> None:
        stylesheet = (_ROOT / "transcript-player.css").read_text(encoding="utf-8")
        self.assertIn(".time-button[data-transcript-seek]{min-height:44px", stylesheet)
        self.assertIn(":focus-visible", stylesheet)
        self.assertIn(".segment.is-active", stylesheet)
        self.assertIn("@media(prefers-color-scheme:dark)", stylesheet)
        self.assertNotIn("@import", stylesheet)
        self.assertNotIn("http://", stylesheet)
        self.assertNotIn("https://", stylesheet)


if __name__ == "__main__":
    unittest.main()
