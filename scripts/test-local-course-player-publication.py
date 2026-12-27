"""Local player publication: real isolated files, links & injected write failures."""
from __future__ import annotations

import os
import sys
import tempfile
import unittest
import wave
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

# The optional second checkout provides only unchanged dependencies for the
# independent sparse candidate. Full-repository CI needs neither adjustment.
ROOT = Path(__file__).resolve().parents[1]
DEPS = Path(os.environ.get("GALAXY_QA_DEPENDENCIES_SOURCE", str(ROOT))).resolve()
sys.dont_write_bytecode = True
sys.path[:0] = [str(ROOT / "local-engine"), str(DEPS / "local-engine")]
from course_workspace import CourseWorkspaceError, create_local_player  # noqa: E402
from media_library import list_media_items, sync_media_library  # noqa: E402

MARKER = b"OWNED synthetic sentinel; course page must not truncate this."


@contextmanager
def owned_fixture():
    with tempfile.TemporaryDirectory(prefix="owned-course-publication-") as name:
        base = Path(name)
        program, state, data, downloads, outside = (
            base / item for item in ("program", "state", "data", "downloads", "outside")
        )
        for directory in (program, state, data, downloads, outside):
            directory.mkdir(mode=0o700)

        class Engine:
            app_dir = staticmethod(lambda: program)
            state_dir = staticmethod(lambda: state)
            data_dir = staticmethod(lambda: data)
            default_download_dir = staticmethod(lambda: downloads)

        # Real zero-amplitude PCM, never a user file or external recording.
        media_file = downloads / "Owned silence.wav"
        with wave.open(str(media_file), "wb") as handle:
            handle.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
            handle.writeframes(bytes(16000 * 2))
        assert sync_media_library(Engine, [{
            "state": "completed", "fileName": media_file.name, "filePath": str(media_file),
        }]) == 1
        media_id = list_media_items(Engine)[0]["id"]
        learning = data / "learning"
        players = learning / "players"
        sentinel = outside / "sentinel.html"
        sentinel.write_bytes(MARKER)
        assert sentinel.stat().st_dev == data.stat().st_dev
        yield Engine, media_id, learning, players, (players / (media_id + ".html")), outside, sentinel


class CoursePlayerPublicationTests(unittest.TestCase):
    def no_temp(self, directory):
        self.assertFalse(list(directory.glob(".*.tmp")))

    def test_leaf_symbolic_link_rejected_without_following(self):
        with owned_fixture() as (engine, media, _, players, page, _, sentinel):
            players.mkdir(parents=True)
            page.symlink_to(sentinel)
            with self.assertRaises(CourseWorkspaceError):
                create_local_player(engine, media)
            self.assertTrue(page.is_symlink())
            self.assertEqual(page.readlink(), sentinel)
            self.assertEqual(sentinel.read_bytes(), MARKER)
            self.no_temp(players)

    def test_dangling_leaf_link_rejected_without_creating_its_target(self):
        with owned_fixture() as (engine, media, _, players, page, outside, _):
            players.mkdir(parents=True)
            missing = outside / "missing.html"
            page.symlink_to(missing)
            with self.assertRaises(CourseWorkspaceError):
                create_local_player(engine, media)
            self.assertTrue(page.is_symlink())
            self.assertFalse(missing.exists())
            self.no_temp(players)

    def test_leaf_hardlink_replaced_without_truncating_other_name(self):
        with owned_fixture() as (engine, media, _, players, page, _, sentinel):
            players.mkdir(parents=True)
            os.link(sentinel, page)
            before = sentinel.stat()
            self.assertEqual(page.stat().st_ino, before.st_ino)
            self.assertEqual(create_local_player(engine, media, start_seconds=.5), page)
            self.assertEqual(sentinel.read_bytes(), MARKER)
            self.assertEqual(sentinel.stat().st_ino, before.st_ino)
            self.assertNotEqual(page.stat().st_ino, before.st_ino)
            self.assertIn("currentTime=0.500", page.read_text(encoding="utf-8"))
            self.no_temp(players)

    def test_learning_parent_link_rejected(self):
        with owned_fixture() as (engine, media, learning, _, page, outside, _):
            (outside / "players").mkdir()
            sentinel = outside / "players" / page.name
            sentinel.write_bytes(MARKER)
            learning.symlink_to(outside, target_is_directory=True)
            with self.assertRaises(CourseWorkspaceError):
                create_local_player(engine, media)
            self.assertTrue(learning.is_symlink())
            self.assertEqual(sentinel.read_bytes(), MARKER)
            self.no_temp(outside / "players")

    def test_players_link_rejected(self):
        with owned_fixture() as (engine, media, learning, players, page, outside, _):
            learning.mkdir()
            sentinel = outside / page.name
            sentinel.write_bytes(MARKER)
            players.symlink_to(outside, target_is_directory=True)
            with self.assertRaises(CourseWorkspaceError):
                create_local_player(engine, media)
            self.assertTrue(players.is_symlink())
            self.assertEqual(sentinel.read_bytes(), MARKER)
            self.no_temp(outside)

    def test_dangling_directory_links_rejected(self):
        for parent in (True, False):
            with self.subTest(learning_parent=parent), owned_fixture() as (engine, media, learning, players, _, outside, _):
                missing = outside / "missing-directory"
                if not parent:
                    learning.mkdir()
                target = learning if parent else players
                target.symlink_to(missing, target_is_directory=True)
                with self.assertRaises(CourseWorkspaceError):
                    create_local_player(engine, media)
                self.assertTrue(target.is_symlink())
                self.assertFalse(missing.exists())

    def test_non_directory_parents_rejected_without_modification(self):
        for parent in (True, False):
            with self.subTest(learning_parent=parent), owned_fixture() as (engine, media, learning, players, _, _, _):
                if not parent:
                    learning.mkdir()
                target = learning if parent else players
                target.write_bytes(MARKER)
                with self.assertRaises(CourseWorkspaceError):
                    create_local_player(engine, media)
                self.assertEqual(target.read_bytes(), MARKER)

    def test_leaf_directory_rejected(self):
        with owned_fixture() as (engine, media, _, players, page, _, _):
            page.mkdir(parents=True)
            marker = page / "keep"
            marker.write_bytes(MARKER)
            with self.assertRaises(CourseWorkspaceError):
                create_local_player(engine, media)
            self.assertEqual(marker.read_bytes(), MARKER)
            self.no_temp(players)

    def test_same_id_regular_page_replaced_and_complete(self):
        with owned_fixture() as (engine, media, _, players, page, _, _):
            self.assertEqual(create_local_player(engine, media, start_seconds=.25), page)
            first = page.stat()
            self.assertIn("currentTime=0.250", page.read_text(encoding="utf-8"))
            self.assertEqual(create_local_player(engine, media, start_seconds=.75), page)
            second = page.stat()
            self.assertNotEqual(first.st_ino, second.st_ino)
            text = page.read_text(encoding="utf-8")
            self.assertIn("currentTime=0.750", text)
            self.assertTrue(text.startswith("<!doctype html>") and text.endswith("</body></html>"))
            self.no_temp(players)

    def test_injected_fsync_failure_preserves_previous_complete_page(self):
        with owned_fixture() as (engine, media, _, players, page, _, _):
            create_local_player(engine, media, start_seconds=.25)
            before = page.read_bytes()
            with patch("course_workspace.os.fsync", side_effect=OSError("owned injected flush failure")):
                with self.assertRaises(CourseWorkspaceError):
                    create_local_player(engine, media, start_seconds=.75)
            self.assertEqual(page.read_bytes(), before)
            self.no_temp(players)

    def test_injected_replace_failure_preserves_previous_complete_page(self):
        with owned_fixture() as (engine, media, _, players, page, _, _):
            create_local_player(engine, media, start_seconds=.25)
            before = page.read_bytes()
            with patch("course_workspace.os.replace", side_effect=PermissionError("owned injected replace failure")):
                with self.assertRaises(CourseWorkspaceError):
                    create_local_player(engine, media, start_seconds=.75)
            self.assertEqual(page.read_bytes(), before)
            self.no_temp(players)

    def test_injected_interruption_preserves_previous_page_and_no_temp(self):
        with owned_fixture() as (engine, media, _, players, page, _, _):
            create_local_player(engine, media, start_seconds=.25)
            before = page.read_bytes()
            with patch("course_workspace.os.fsync", side_effect=KeyboardInterrupt):
                with self.assertRaises(KeyboardInterrupt):
                    create_local_player(engine, media, start_seconds=.75)
            self.assertEqual(page.read_bytes(), before)
            self.no_temp(players)

    @unittest.skipUnless(os.name == "posix" and hasattr(os, "O_NOFOLLOW") and hasattr(os, "O_DIRECTORY")
                         and all(method in os.supports_dir_fd for method in (os.open, os.stat, os.rename, os.unlink)),
                         "POSIX dirfd boundary; no claim for other filesystems")
    def test_late_parent_rebind_rejects_and_cleans_owned_pinned_directory(self):
        with owned_fixture() as (engine, media, learning, players, page, outside, _):
            create_local_player(engine, media, start_seconds=.25)
            before = page.read_bytes()
            (outside / "players").mkdir()
            external = outside / "players" / page.name
            external.write_bytes(MARKER)
            moved = learning.with_name("owned-renamed-learning")
            real_fsync = os.fsync

            def rebind(fd):
                real_fsync(fd)
                learning.rename(moved)
                learning.symlink_to(outside, target_is_directory=True)

            with patch("course_workspace.os.fsync", side_effect=rebind):
                with self.assertRaises(CourseWorkspaceError):
                    create_local_player(engine, media, start_seconds=.75)
            self.assertTrue(learning.is_symlink())
            self.assertEqual(external.read_bytes(), MARKER)
            self.assertEqual((moved / "players" / page.name).read_bytes(), before)
            self.no_temp(moved / "players")
            self.no_temp(outside / "players")

    @unittest.skipUnless(os.name == "posix" and hasattr(os, "O_NOFOLLOW") and hasattr(os, "O_DIRECTORY")
                         and all(method in os.supports_dir_fd for method in (os.open, os.stat, os.rename, os.unlink)),
                         "POSIX dirfd boundary; no claim for other filesystems")
    def test_parent_rebound_after_atomic_replace_never_returns_wrong_path(self):
        with owned_fixture() as (engine, media, learning, _, page, outside, _):
            create_local_player(engine, media, start_seconds=.25)
            (outside / "players").mkdir()
            external = outside / "players" / page.name
            external.write_bytes(MARKER)
            moved = learning.with_name("owned-renamed-after-publish")
            real_replace = os.replace

            def rebind(*args, **kwargs):
                real_replace(*args, **kwargs)
                learning.rename(moved)
                learning.symlink_to(outside, target_is_directory=True)

            with patch("course_workspace.os.replace", side_effect=rebind):
                with self.assertRaises(CourseWorkspaceError):
                    create_local_player(engine, media, start_seconds=.75)
            self.assertEqual(external.read_bytes(), MARKER)
            self.assertIn("currentTime=0.750", (moved / "players" / page.name).read_text(encoding="utf-8"))
            self.no_temp(moved / "players")
            self.no_temp(outside / "players")

    def test_late_leaf_link_rejected_before_replace(self):
        with owned_fixture() as (engine, media, _, players, page, _, sentinel):
            create_local_player(engine, media, start_seconds=.25)
            before = page.read_bytes()
            saved = players / "owned-original.html"
            real_fsync = os.fsync

            def rebind(fd):
                real_fsync(fd)
                page.rename(saved)
                page.symlink_to(sentinel)

            with patch("course_workspace.os.fsync", side_effect=rebind):
                with self.assertRaises(CourseWorkspaceError):
                    create_local_player(engine, media, start_seconds=.75)
            self.assertTrue(page.is_symlink())
            self.assertEqual(sentinel.read_bytes(), MARKER)
            self.assertEqual(saved.read_bytes(), before)
            self.no_temp(players)

    def test_portable_path_branch_same_volume_replace_and_failure_cleanup(self):
        # On Linux force the portable implementation for its own regression;
        # this is not Windows execution or a Windows filesystem claim.
        with owned_fixture() as (engine, media, _, players, page, _, sentinel):
            players.mkdir(parents=True)
            os.link(sentinel, page)
            with patch("course_workspace.os.supports_dir_fd", set()):
                create_local_player(engine, media, start_seconds=.25)
                before = page.read_bytes()
                self.assertEqual(sentinel.read_bytes(), MARKER)
                self.assertNotEqual(page.stat().st_ino, sentinel.stat().st_ino)
                with patch("course_workspace.os.replace", side_effect=PermissionError("owned portable failure")):
                    with self.assertRaises(CourseWorkspaceError):
                        create_local_player(engine, media, start_seconds=.75)
                self.assertEqual(page.read_bytes(), before)
                self.no_temp(players)
                page.unlink()
                page.symlink_to(sentinel)
                with self.assertRaises(CourseWorkspaceError):
                    create_local_player(engine, media)
                self.assertTrue(page.is_symlink())
                self.assertEqual(sentinel.read_bytes(), MARKER)
                self.no_temp(players)


if __name__ == "__main__":
    unittest.main(verbosity=2)
