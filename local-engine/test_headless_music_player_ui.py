from __future__ import annotations

import unittest
from pathlib import Path

from headless_web_dashboard import _with_learning_assets


ROOT = Path(__file__).resolve().parent
DASHBOARD = ROOT / "web-dashboard"
JS_PATH = DASHBOARD / "music-player.js"
CSS_PATH = DASHBOARD / "music-player.css"
DASHBOARD_SERVER_PATH = ROOT / "headless_web_dashboard.py"


class MusicPlayerUiContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.js = JS_PATH.read_text(encoding="utf-8")
        cls.css = CSS_PATH.read_text(encoding="utf-8")
        cls.server = DASHBOARD_SERVER_PATH.read_text(encoding="utf-8")

    def test_dashboard_serves_and_injects_music_assets_once(self) -> None:
        self.assertIn('"/dashboard/music-player.js": ("music-player.js", "text/javascript; charset=utf-8")', self.server)
        self.assertIn('"/dashboard/music-player.css": ("music-player.css", "text/css; charset=utf-8")', self.server)
        source = b"<html><head></head><body></body></html>"
        first = _with_learning_assets(source, "index.html").decode("utf-8")
        second = _with_learning_assets(first.encode("utf-8"), "index.html").decode("utf-8")
        self.assertEqual(second.count('/dashboard/music-player.css'), 1)
        self.assertEqual(second.count('/dashboard/music-player.js'), 1)

    def test_music_view_is_a_real_product_entry(self) -> None:
        for contract in (
            "button.dataset.musicView = 'music'",
            "音乐库",
            "正在播放",
            "仅显示收藏",
            "同步音乐库",
            "musicQueue",
            "musicLyrics",
            '<audio id="musicAudio"',
            'controls preload="metadata"',
        ):
            self.assertIn(contract, self.js)

    def test_player_uses_existing_bounded_music_contracts(self) -> None:
        required = (
            "/v1/music/songs?",
            "/v1/music/queue",
            "/v1/music/player",
            "/v1/music/player/seek",
            "/v1/music/player/${direction}",
            "/v1/music/media/${encodeURIComponent(id)}/playback-ticket",
            "/v1/music/songs/${encodeURIComponent(id)}/lyrics",
            "/v1/music/songs/${encodeURIComponent(id)}/state",
        )
        for value in required:
            self.assertIn(value, self.js)
        self.assertIn("playbackPathPattern", self.js)
        self.assertIn(r"\/v1\/music\/playback\/", self.js)

    def test_bearer_token_never_enters_playback_url_or_query(self) -> None:
        self.assertIn("sessionStorage.getItem('galaxy.headless.token')", self.js)
        self.assertIn("headers.Authorization = `Bearer ${token}`", self.js)
        forbidden = (
            "?token=",
            "&token=",
            "access_token=",
            "authToken=",
            "localPath",
            "filePath",
            "cookieFile",
            "httpHeaders",
        )
        for value in forbidden:
            self.assertNotIn(value, self.js)
        self.assertNotIn("Bearer ${token}` +", self.js)
        self.assertNotIn("playback.url +", self.js)

    def test_user_content_is_escaped_and_lyrics_use_text_content(self) -> None:
        self.assertIn("const esc =", self.js)
        self.assertIn("esc(song.title", self.js)
        self.assertIn("esc(song.artist", self.js)
        self.assertIn("node.textContent =", self.js)
        self.assertNotIn("musicLyrics').innerHTML", self.js)

    def test_playback_progress_and_transport_are_state_safe(self) -> None:
        self.assertIn("PROGRESS_INTERVAL_SECONDS = 10", self.js)
        self.assertIn("await queueProgress({ force: true })", self.js)
        self.assertIn("keepalive: Boolean(keepalive)", self.js)
        self.assertIn("if (state.loading || !['previous', 'next'].includes(direction)) return", self.js)
        self.assertIn("state.loading = false", self.js)
        self.assertIn("if (song) await prepareSong(song", self.js)
        self.assertIn("repeatMode", self.js)
        self.assertIn("shuffle", self.js)
        self.assertIn("volume", self.js)
        self.assertNotIn("setInterval(", self.js)

    def test_accepted_progress_drains_before_server_track_selection(self) -> None:
        progress = self.js.split("  function queueProgress(", 1)[1].split("  function clearAudioSource(", 1)[0]
        self.assertIn("state.saveChain = state.saveChain.catch(() => false).then(write)", progress)
        self.assertIn("if (keepalive) return trackImmediateProgress(write())", progress)
        self.assertIn("state.session === snapshot.session", progress)
        drain = self.js.split("  async function drainSelectionProgress(", 1)[1].split("  function queueProgress(", 1)[0]
        self.assertIn("await state.saveChain.catch(() => false)", drain)
        self.assertIn("await Promise.allSettled([...state.immediateProgress])", drain)
        prepare = self.js.split("  async function prepareSong(", 1)[1].split("  async function playFromLibrary(", 1)[0]
        after_ticket = prepare.split("const url = await issuePlayback(id)", 1)[1]
        # The valid position captured while the ticket was pending must not be
        # discarded, and no new old-track work can enter after source teardown.
        self.assertLess(after_ticket.index("void queueProgress({ force: true })"), after_ticket.index("clearAudioSource()"))
        self.assertLess(after_ticket.index("clearAudioSource()"), after_ticket.index("await drainSelectionProgress()"))
        self.assertLess(after_ticket.index("await drainSelectionProgress()"), after_ticket.index("postJson('/v1/music/player', { currentMediaId: id })"))
        self.assertIn("if (!operationCurrent(operation)) return false", after_ticket.split("await drainSelectionProgress()", 1)[1].split("if (updatePlayer)", 1)[0])
        navigate = self.js.split("  async function navigate(", 1)[1].split("  async function updateFavorite(", 1)[0]
        self.assertLess(navigate.index("void queueProgress({ force: true })"), navigate.index("previous.navigationPending = true"))
        self.assertLess(navigate.index("previous.navigationPending = true"), navigate.index("await drainSelectionProgress()"))
        self.assertLess(navigate.index("await drainSelectionProgress()"), navigate.index("postJson(`/v1/music/player/${direction}`, {})"))
        self.assertIn("trackImmediateProgress(postJson('/v1/music/player/seek', { positionSeconds: 0 })", self.js)

    def test_ticket_recovery_is_bounded(self) -> None:
        # The old automatic fresh-ticket recovery silently switched file
        # versions and persisted a failed seek. Preserve the recovery gate
        # with the stronger explicit-user, confirmed-clock contract.
        failure = self.js.split("  function failPlayback(session)", 1)[1].split("  function bindAudioEvents", 1)[0]
        self.assertIn("if (!sessionCurrent(session)) return", failure)
        self.assertIn("position = session.confirmedSeconds", failure)
        self.assertIn("clearAudioSource()", failure)
        self.assertNotIn("issuePlayback(", failure)
        self.assertNotIn("recoverPlayback(", self.js)
        self.assertNotIn("Playback stream refreshed.", self.js)
        self.assertIn("if (prepareCurrent && !state.failure", self.js)
        self.assertIn("void retryCurrentTrack()", self.js)
        self.assertIn('id="musicRetryButton"', self.js)
        self.assertIn("audio.addEventListener('error', () => failPlayback(session))", self.js)
        self.assertIn("state.session = null", self.js)
        self.assertIn("audio.seeking || audio.error || audio.readyState < 2", self.js)
        self.assertIn("session.confirmedSeconds = seconds", self.js)
        self.assertIn("audio.currentTime > session.clockBase + 0.02", self.js)
        self.assertIn("operationCurrent(operation)", self.js)
        self.assertIn("sameCredential(session.credential)", self.js)
        self.assertIn("oldAudio.replaceWith(audio)", self.js)

    def test_accessibility_and_responsive_contract(self) -> None:
        js_contracts = (
            'aria-live="polite"',
            'aria-label="播放控制"',
            'aria-pressed="${song.favorite ? \'true\' : \'false\'}"',
        )
        css_contracts = (
            ":focus-visible",
            "min-height:44px",
            "@media(max-width:900px)",
            "@media(max-width:620px)",
            "@media(max-width:380px)",
            "@media(hover:hover)",
            "@media(prefers-color-scheme:dark)",
        )
        for value in js_contracts:
            self.assertIn(value, self.js)
        for value in css_contracts:
            self.assertIn(value, self.css)

    def test_zh_presentation_preserves_player_values_and_raw_user_content(self) -> None:
        for contract in (
            '<option value="off">不循环</option>',
            '<option value="all">列表循环</option>',
            '<option value="one">单曲循环</option>',
            "esc(song.title || '未知曲目')",
            "esc(song.artist || '未知歌手')",
            "esc(song.album)",
            "String(row.text || '').trim()",
            "String(lyrics.text || '').trim()",
            'data-music-play="${esc(id)}"',
            'data-music-queue-remove="${esc(queueId)}"',
            "return error instanceof MusicUiError ? error.message : fallback",
        ):
            self.assertIn(contract, self.js)
        self.assertNotIn("payload.error", self.js)

    def test_assets_do_not_widen_dashboard_csp(self) -> None:
        self.assertIn("default-src 'self'", self.server)
        self.assertIn("connect-src 'self'", self.server)
        self.assertIn("object-src 'none'", self.server)
        self.assertIn("frame-ancestors 'none'", self.server)
        self.assertNotIn("unsafe-inline", self.server)
        self.assertNotIn("unsafe-eval", self.server)


if __name__ == "__main__":
    unittest.main()
