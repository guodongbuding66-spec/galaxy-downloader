from __future__ import annotations

import unittest
from pathlib import Path


_SCRIPT = Path(__file__).with_name("web-dashboard") / "learning-player.js"


class HeadlessLearningProgressUiTests(unittest.TestCase):
    def test_progress_uses_existing_authenticated_learning_endpoint(self) -> None:
        script = _SCRIPT.read_text(encoding="utf-8")
        self.assertIn("/v1/learning/items/${encodeURIComponent(snapshot.itemId)}/progress", script)
        self.assertIn("method: 'POST'", script)
        self.assertIn("headers: authHeaders({ 'Content-Type': 'application/json' })", script)
        self.assertIn("progressSeconds: snapshot.seconds", script)
        self.assertIn("completed: snapshot.completed", script)

    def test_progress_is_throttled_and_flushes_on_meaningful_events(self) -> None:
        script = _SCRIPT.read_text(encoding="utf-8")
        self.assertIn("PROGRESS_INTERVAL_SECONDS = 10", script)
        self.assertIn("snapshot.seconds - state.lastQueuedSeconds", script)
        self.assertIn("distance < PROGRESS_INTERVAL_SECONDS", script)
        for event in ("'timeupdate'", "'seeked'", "'pause'", "'ended'"):
            self.assertIn(event, script)
        self.assertIn("queueProgress(false)", script)
        self.assertIn("queueProgress(false, { force: true })", script)
        self.assertIn("queueProgress(true, { force: true })", script)
        self.assertIn("state.lastSavedSeconds = snapshot.seconds", script)
        self.assertIn("state.lastQueuedSeconds = state.lastSavedSeconds", script)

    def test_completion_refreshes_shared_resume_only_after_successful_save(self) -> None:
        script = _SCRIPT.read_text(encoding="utf-8")
        self.assertIn("async function completePlayback", script)
        self.assertIn("const saved = await queueProgress(true, { force: true })", script)
        self.assertIn("if (!saved)", script)
        self.assertIn("完成状态未能保存", script)
        self.assertIn("stopMedia({ save: false })", script)
        self.assertIn("state.resume = null", script)
        self.assertIn("await refreshCurrent()", script)
        self.assertIn("课时已完成，正在查找下一课时", script)

    def test_page_exit_uses_keepalive_fetch_not_send_beacon(self) -> None:
        script = _SCRIPT.read_text(encoding="utf-8")
        self.assertIn("keepalive: Boolean(keepalive)", script)
        self.assertIn("writeProgress(snapshot, { keepalive: true })", script)
        self.assertIn("visibilitychange", script)
        self.assertIn("beforeunload", script)
        self.assertNotIn("sendBeacon", script)
        self.assertIn("headers.Authorization = `Bearer ${token}`", script)

    def test_switching_course_or_view_saves_before_stopping_player(self) -> None:
        script = _SCRIPT.read_text(encoding="utf-8")
        self.assertIn("nextCourseId !== state.courseId", script)
        self.assertIn("stopMedia()", script)
        self.assertIn("!navItem.matches('[data-learning-view]')", script)
        self.assertIn("if (save) void queueProgress(false, { force: true })", script)

    def test_failed_or_unresolved_seek_never_becomes_progress(self) -> None:
        script = _SCRIPT.read_text(encoding="utf-8")
        snapshot = script.split("function activeProgressSnapshot(", 1)[1].split("function currentProgress(", 1)[0]
        guard = "media.error || media.seeking || media.readyState < 2"
        self.assertIn(guard, snapshot)
        self.assertLess(snapshot.index(guard), snapshot.index("safeSeconds(media.currentTime)"))
        self.assertIn("(completed && !media.ended)", snapshot)
        self.assertIn("return { media, itemId, seconds, completed:", snapshot)
        self.assertIn("state.media === snapshot.media", script.split("function currentProgress(", 1)[1].split("async function writeProgress(", 1)[0])
        queue = script.split("function queueProgress(", 1)[1].split("function flushProgressKeepalive(", 1)[0]
        flush = script.split("function flushProgressKeepalive(", 1)[1].split("function stopMedia(", 1)[0]
        for writer in (queue, flush):
            self.assertIn("activeProgressSnapshot(", writer)
            self.assertIn("if (!snapshot) return", writer)
            self.assertIn("currentProgress(snapshot)", writer)
        complete = script.split("async function completePlayback(", 1)[1].split("function failLearningMedia(", 1)[0]
        self.assertIn("media.error || media.seeking || !media.ended", complete)

    def test_failure_releases_old_media_and_requires_explicit_same_lesson_retry(self) -> None:
        script = _SCRIPT.read_text(encoding="utf-8")
        failure = script.split("function failLearningMedia(", 1)[1].split("function mountMedia(", 1)[0]
        self.assertIn("if (state.media !== media) return", failure)
        self.assertIn("state.lastSavedSeconds", failure)
        self.assertNotIn("media.currentTime", failure)
        self.assertLess(failure.index("stopMedia({ save: false })"), failure.index("state.retry ="))
        self.assertIn("courseId, target, seconds", failure)
        self.assertNotIn("issuePlayback(", failure)
        render = script.split("function renderResume(", 1)[1].split("async function refreshCurrent(", 1)[0]
        self.assertIn("setAction('重试课时', true)", render)
        self.assertIn("setStatus(retry.message, 'error')", render)
        mount = script.split("function mountMedia(", 1)[1].split("async function startPlayback(", 1)[0]
        self.assertIn("now > lastClock + .01", mount)
        self.assertIn("!media.seeking", mount)
        self.assertIn("media.addEventListener('error', () => failLearningMedia(media, target, courseId))", mount)
        self.assertNotIn("issuePlayback(", mount)
        play = mount.split("media.addEventListener('play',", 1)[1].split("media.addEventListener('playing',", 1)[0]
        self.assertNotIn("'success'", play)
        start = script.split("async function startPlayback(", 1)[1].split("function scheduleRefresh(", 1)[0]
        self.assertEqual(start.count("await issuePlayback(target.mediaId)"), 1)
        self.assertIn("retry?.target || actionableResume()", start)
        self.assertIn("retry ? safeSeconds(retry.seconds)", start)
        self.assertIn("if (state.media !== media) return", start)
        self.assertNotIn("'success'", start)

    def test_progress_sync_still_does_not_reference_local_paths(self) -> None:
        script = _SCRIPT.read_text(encoding="utf-8")
        for private_field in ("localPath", "filePath", "relativePath", "cookieFile", "httpHeaders"):
            self.assertNotIn(private_field, script)
        self.assertNotIn("file://", script)


if __name__ == "__main__":
    unittest.main()
