"""Actual OS-level native media output safety contracts.

No network; the files here are deliberately authored test fixtures.
The platform's real no-replace publication and directory identity APIs are used.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
from contextlib import ExitStack
from typing import Callable
from types import SimpleNamespace
import shutil

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "local-engine"))
import native_media_output as guard
from native_media_output import (
    MediaOutputError, MediaOutputSession, ReceiptStore,
    publish_sidecar_no_replace, _dir_identity, _public_reuse_scope,
    _credentialed_command, _credentialed_options,
)


class NativeMediaOutputTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="galaxy-output-contract-")
        self.addCleanup(self.tmp.cleanup)
        self.parent = Path(self.tmp.name).resolve()
        self.root = self.parent / "downloads"
        self.root.mkdir()
        self.state = self.parent / "state"
        self.state.mkdir()
        self.cancelled = False
        proxy_patch = patch("native_media_output.getproxies", return_value={})
        proxy_patch.start()
        self.addCleanup(proxy_patch.stop)

    def session(self, **kwargs):
        payload = {"sourceUrl": "https://owned.example.invalid/file?id=a", "browser": "none",
                   "collectionMode": "single", "videoQuality": "best", **kwargs}
        return MediaOutputSession(self.root, self.state, payload, "fixture-1", lambda: self.cancelled)

    def attempt(self, session, template="%(title)s.%(ext)s"):
        return session.begin_attempt(str(self.root / template), "embedded")

    def item(self, attempt, *, name="owned.mp4", key="Generic", identifier="owned", index="single",
             body=b"owned-media-A", relative=""):
        folder = attempt.directory / "items" / key / identifier / index / relative
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / name
        path.write_bytes(body)
        return {"filepath": path, "id": identifier, "extractor_key": key,
                "playlist_index": int(index) if index.isdecimal() else None}

    def first(self):
        session = self.session()
        attempt = self.attempt(session)
        result = session.publish_receipts([self.item(attempt)])
        self.assertEqual(len(result), 1)
        path = self.root / "owned.mp4"
        self.assertEqual(path.read_bytes(), b"owned-media-A")
        self.assertIsNone(session.finish())
        return path

    def test_verified_cross_process_style_reuse_is_copy_not_link(self):
        final = self.first()
        stamp = final.stat()
        store = ReceiptStore(self.state)
        key = store._key()
        self.assertIsNotNone(key, "first verified publication did not create a local receipt key")
        # Parse directly so the actual OS error is reported instead of the
        # production fail-closed empty-cache fallback.
        records = store._parse(key)
        self.assertEqual(len(records), 1, "first verified publication did not record one receipt")
        record = records[0]
        session = self.session()
        self.assertTrue(session.can_reuse, "public fixture must be eligible")
        self.assertEqual(record.root_identity, session.identity, "root file identity changed across sessions")
        self.assertGreaterEqual(shutil.disk_usage(self.root).free // 2, stamp.st_size)
        observed: list[str] = []

        def trace(name: str, original: Callable):
            def call(*args, **kwargs):
                try:
                    return original(*args, **kwargs)
                except (OSError, ValueError, RuntimeError) as exc:
                    # Fixture-owned path diagnostics only; never print the
                    # receipt secret, signatures, URL or environment.
                    observed.append(f"{name}: {type(exc).__name__}: {exc}")
                    raise
            return call

        # Report a guard's exact rejection if the production preseed logic
        # safely declines reuse. All actual filesystem calls are unchanged.
        with ExitStack() as wrapped:
            for name in ("_identity_chain", "_assert_chain", "_read_checked", "_file_stamp", "_entry_exists"):
                wrapped.enter_context(patch.object(guard, name, side_effect=trace(name, getattr(guard, name))))
            attempt = self.attempt(session)
        self.assertEqual(record.key, attempt.key, "different source/config fingerprint")
        private = attempt.directory / "items/Generic/owned/single/owned.mp4"
        self.assertIn(private, attempt.preseeded, f"safe preseed did not admit valid receipt: {observed}")
        self.assertEqual(private.read_bytes(), final.read_bytes())
        self.assertNotEqual(private.stat().st_ino, stamp.st_ino)
        result = session.publish_receipts([{"filepath": private, "id": "owned", "extractor_key": "Generic"}])
        self.assertEqual(len(result), 1)
        self.assertTrue(result[0]["reused"])
        self.assertEqual(session.reused_count, 1)
        self.assertEqual(final.stat().st_ino, stamp.st_ino)
        self.assertEqual(final.stat().st_mtime_ns, stamp.st_mtime_ns)
        self.assertEqual(final.read_bytes(), b"owned-media-A")

    def test_windows_stat_views_agree_but_handle_change_still_fails(self):
        path = self.root / "windows-metadata-fixture.bin"
        fixture = b"owned Windows timestamp fixture"
        path.write_bytes(fixture)
        actual_fstat = os.fstat
        actual_stamp = guard._stamp
        calls = 0

        def simulated_windows_fd(fd, *, changed):
            nonlocal calls
            info = actual_fstat(fd)
            calls += 1
            # CPython Windows path ctime is creation; handle ctime may be
            # metadata ChangeTime. Model that discrepancy using the actual
            # fixture's real identity, file type, links, size and mtime.
            birth = getattr(info, "st_birthtime_ns", info.st_ctime_ns)
            return SimpleNamespace(
                st_dev=info.st_dev, st_ino=info.st_ino, st_mode=info.st_mode,
                st_size=info.st_size, st_mtime_ns=info.st_mtime_ns,
                st_nlink=info.st_nlink, st_birthtime_ns=birth,
                st_file_attributes=getattr(info, "st_file_attributes", 0),
                st_ctime_ns=info.st_ctime_ns + (200 if changed and calls > 1 else 100),
            )

        def win_stamp(info):
            return actual_stamp(info, windows=True)

        copied = self.root / "independent-fixture-copy.bin"
        with patch.object(guard, "_stamp", side_effect=win_stamp), patch(
            "native_media_output.os.fstat", side_effect=lambda fd: simulated_windows_fd(fd, changed=False)
        ):
            digest, _stamp, _ = guard._read_checked(path, lambda: False, target=copied)
        self.assertEqual(digest, hashlib.sha256(fixture).hexdigest())
        self.assertEqual(copied.read_bytes(), fixture)
        self.assertNotEqual(copied.stat().st_ino, path.stat().st_ino)
        calls = 0
        with patch.object(guard, "_stamp", side_effect=win_stamp), patch(
            "native_media_output.os.fstat", side_effect=lambda fd: simulated_windows_fd(fd, changed=True)
        ):
            with self.assertRaises(MediaOutputError):
                guard._read_checked(path, lambda: False)
        self.assertEqual(path.read_bytes(), fixture)

    def test_changed_config_and_different_url_never_preseed(self):
        final = self.first()
        for kwargs in ({"videoQuality": "480p"}, {"sourceUrl": "https://owned.example.invalid/file?id=b"},
                       {"profile_post_process": "convert"}):
            session = self.session(**kwargs)
            attempt = self.attempt(session)
            self.assertFalse(attempt.preseeded)
            self.assertEqual(session.publish_receipts([self.item(attempt, body=b"owned-media-B")]), [])
            self.assertEqual(final.read_bytes(), b"owned-media-A")
            self.assertTrue(session.conflicts)
            self.assertIsNotNone(session.finish())

    def test_changed_bytes_same_size_and_mtime_fail_reuse_safely(self):
        final = self.first()
        before = final.stat()
        final.write_bytes(b"owned-media-B")
        os.utime(final, ns=(before.st_atime_ns, before.st_mtime_ns))
        session = self.session()
        attempt = self.attempt(session)
        self.assertFalse(attempt.preseeded)
        self.assertEqual(session.publish_receipts([self.item(attempt)]), [])
        self.assertEqual(final.read_bytes(), b"owned-media-B")
        self.assertEqual(final.stat().st_mtime_ns, before.st_mtime_ns)
        self.assertTrue(session.conflicts)

    def test_forged_receipt_never_authorizes_existing_file(self):
        final = self.first()
        final.write_bytes(b"owned-media-B")
        store = ReceiptStore(self.state)
        original = json.loads(store.path.read_text())
        original["records"][0]["sha256"] = hashlib.sha256(final.read_bytes()).hexdigest()
        store.path.write_text(json.dumps(original))
        bad = store.path.read_bytes()
        self.assertEqual(store.load(), [])
        session = self.session()
        attempt = self.attempt(session)
        self.assertFalse(attempt.preseeded)
        self.assertEqual(session.publish_receipts([self.item(attempt)]), [])
        self.assertEqual(final.read_bytes(), b"owned-media-B")
        self.assertEqual(store.path.read_bytes(), bad)

    def test_malformed_receipt_proof_cannot_break_new_download(self):
        self.first()
        store = ReceiptStore(self.state)
        values = json.loads(store.path.read_text())
        values["records"][0]["proof"] = "非" * 64
        store.path.write_text(json.dumps(values))
        self.assertEqual(store.load(), [])
        session = self.session()
        attempt = self.attempt(session)
        self.assertFalse(attempt.preseeded)
        self.assertEqual(len(session.publish_receipts([self.item(attempt, name="new.mp4")])), 1)
        self.assertEqual((self.root / "new.mp4").read_bytes(), b"owned-media-A")
        self.assertTrue(session.warnings)

    def test_credential_scopes_never_authorize_reuse(self):
        final = self.first()
        for payload in (
            {"browser": "edge"},
            {"skipPreviouslyDownloaded": True},
            {"sourceUrl": "https://user:pass@owned.example.invalid/file"},
            {"sourceUrl": "https://owned.example.invalid/file?token=owned"},
            {"sourceUrl": "https://owned.example.invalid/file?unknown=owned"},
            {"sourceUrl": "https://owned.example.invalid/file#secret"},
            {"cookiefile": "owned-session.txt"},
            {"http_headers": {"Authorization": "owned-secret"}},
            {"proxy": "http://owner:password@localhost:8080"},
        ):
            session = self.session(**payload)
            self.assertFalse(session.can_reuse, payload)
            self.assertFalse(self.attempt(session).preseeded)
        with patch("native_media_output.getproxies", return_value={"https": "http://owner:password@localhost:8080"}):
            session = self.session()
            self.assertFalse(session.can_reuse)
            self.assertFalse(self.attempt(session).preseeded)
        self.assertEqual(final.read_bytes(), b"owned-media-A")
        self.assertTrue(_credentialed_options({"http_headers": {"X-API-Key": "owned"}}))
        self.assertTrue(_credentialed_command(["yt-dlp", "--add-headers", "Authorization: owned", "--", "https://owned.example.invalid"]))
        self.assertTrue(_credentialed_command(["yt-dlp", "--cookies", "owned.txt", "--", "https://owned.example.invalid"]))
        self.assertTrue(_credentialed_command(["yt-dlp", "--proxy=http://u:p@localhost:9", "--", "https://owned.example.invalid"]))
        self.assertFalse(_public_reuse_scope({"sourceUrl": "https://owned.example.invalid/file?token=owned"}))

    def test_archive_late_conflict_preserves_old_archive_and_file(self):
        archive = self.state / "download-archive.txt"
        archive.write_text("generic prior\n")
        session = self.session(skipPreviouslyDownloaded=True)
        attempt = self.attempt(session)
        private = session._archive_copy(archive, attempt)
        private.write_text("generic prior\ngeneric owned\n")
        receipt = self.item(attempt)
        final = self.root / "owned.mp4"
        final.write_bytes(b"user-existing")
        self.assertEqual(session.publish_receipts([receipt]), [])
        self.assertEqual(archive.read_text(), "generic prior\n")
        self.assertEqual(final.read_bytes(), b"user-existing")
        self.assertTrue(receipt["filepath"].is_file())

    def test_archive_commits_only_actual_published_item(self):
        archive = self.state / "download-archive.txt"
        archive.write_text("generic prior\n")
        session = self.session(skipPreviouslyDownloaded=True, collectionMode="all")
        attempt = self.attempt(session)
        private = session._archive_copy(archive, attempt)
        private.write_text("generic prior\ngeneric a\ngeneric b\ngeneric unrelated\n")
        a = self.item(attempt, identifier="a", index="1")
        b = self.item(attempt, identifier="b", index="2", body=b"owned-media-B")
        # Two different collection items have an identical desired final
        # name. Only the first actually published item may enter the archive.
        result = session.publish_receipts([a, b])
        self.assertEqual(len(result), 1)
        self.assertEqual((self.root / "owned.mp4").read_bytes(), b"owned-media-A")
        self.assertEqual(archive.read_text().splitlines(), ["generic prior", "generic a"])
        self.assertTrue(b["filepath"].is_file())

    def test_moved_root_does_not_create_entries_in_replacement(self):
        session = self.session()
        attempt = self.attempt(session)
        receipt = self.item(attempt, relative="nested")
        moved = self.parent / "original-downloads"
        self.root.rename(moved)
        self.root.mkdir()
        guard = self.root / "guard.txt"
        guard.write_bytes(b"replacement fixture")
        self.assertEqual(session.publish_receipts([receipt]), [])
        self.assertEqual(sorted(p.name for p in self.root.iterdir()), ["guard.txt"])
        self.assertEqual(guard.read_bytes(), b"replacement fixture")
        self.assertTrue(receipt["filepath"].is_file())
        self.assertEqual(session.finish(), session.stage)

    def test_cancel_before_publish_preserves_private_stage(self):
        archive = self.state / "download-archive.txt"
        session = self.session(skipPreviouslyDownloaded=True)
        attempt = self.attempt(session)
        private = session._archive_copy(archive, attempt)
        private.write_text("generic owned\n")
        receipt = self.item(attempt)
        self.cancelled = True
        with self.assertRaises(MediaOutputError):
            session.publish_receipts([receipt])
        self.assertEqual(list(self.root.iterdir()), [])
        self.assertFalse(archive.exists())
        self.assertTrue(receipt["filepath"].is_file())
        self.assertEqual(session.finish(), session.stage)

    def test_dangling_or_directory_link_never_replaced(self):
        outside = self.parent / "unrelated"
        outside.mkdir()
        try:
            (self.root / "owned.mp4").symlink_to("unrelated-missing.mp4")
            (self.root / "nested").symlink_to(outside, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("OS does not permit creating symlinks in this test")
        session = self.session()
        attempt = self.attempt(session)
        direct = self.item(attempt)
        nested = self.item(attempt, identifier="second", relative="nested")
        self.assertEqual(session.publish_receipts([direct, nested]), [])
        self.assertTrue((self.root / "owned.mp4").is_symlink())
        self.assertEqual(os.readlink(self.root / "owned.mp4"), "unrelated-missing.mp4")
        self.assertTrue((self.root / "nested").is_symlink())
        self.assertEqual(list(outside.iterdir()), [])

    def test_portable_names_and_existing_sidecar_no_replace(self):
        session = self.session()
        attempt = self.attempt(session)
        for name in ("CON.mp4", "AUX.mp4"):
            if os.name == "nt":
                # Windows itself may reject creation; test the portable
                # validation through the guard's component parser instead.
                from native_media_output import _relative_record
                with self.assertRaises(MediaOutputError):
                    _relative_record(name)
            else:
                receipt = self.item(attempt, name=name)
                self.assertEqual(session.publish_receipts([receipt]), [])
        sidecars = self.parent / "sidecars"
        sidecars.mkdir()
        source, target = sidecars / "owned.nfo", self.root / "owned.nfo"
        source.write_bytes(b"new authored nfo")
        target.write_bytes(b"existing authored nfo")
        with self.assertRaises((MediaOutputError, OSError)):
            publish_sidecar_no_replace(source, target, source_identity=_dir_identity(sidecars),
                                       target_identity=_dir_identity(self.root))
        self.assertEqual(source.read_bytes(), b"new authored nfo")
        self.assertEqual(target.read_bytes(), b"existing authored nfo")
        target.unlink()
        publish_sidecar_no_replace(source, target, source_identity=_dir_identity(sidecars),
                                   target_identity=_dir_identity(self.root))
        self.assertEqual(target.read_bytes(), b"new authored nfo")
        self.assertFalse(source.exists())

    def test_auxiliary_conflict_preserves_primary_and_existing_subtitle(self):
        session = self.session()
        attempt = self.attempt(session)
        receipt = self.item(attempt)
        path = receipt["filepath"].with_suffix(".srt")
        path.write_bytes(b"owned newly generated subtitle")
        existing = self.root / "owned.srt"
        existing.write_bytes(b"user authored existing subtitle")
        result = session.publish_receipts([receipt])
        self.assertEqual(len(result), 1)
        self.assertTrue(session.conflicts)
        self.assertEqual(existing.read_bytes(), b"user authored existing subtitle")
        self.assertEqual(path.read_bytes(), b"owned newly generated subtitle")
        self.assertEqual((self.root / "owned.mp4").read_bytes(), b"owned-media-A")

    def test_explicit_danmaku_json_only_and_existing_aux_no_replace(self):
        for conflict in (False, True):
            session = self.session()
            attempt = self.attempt(session)
            primary_name = f"owned-{conflict}.mp4"
            receipt = self.item(attempt, name=primary_name)
            path = Path(session.auxiliary_template(str(self.root / "owned.danmaku.json")))
            path.write_bytes(b'{"owned": "comment"}')
            private = path.with_name("private.info.json")
            private.write_bytes(b'{"private": "fixture"}')
            session.register_auxiliary(path)
            with self.assertRaises(MediaOutputError):
                session.register_auxiliary(private)
            target = self.root / path.name
            if conflict:
                target.write_bytes(b"user-authored sidecar")
            self.assertEqual(len(session.publish_receipts([receipt])), 1)
            self.assertEqual((self.root / primary_name).read_bytes(), b"owned-media-A")
            self.assertEqual(session.published_auxiliary_formats, set() if conflict else {"json"})
            self.assertEqual(session.auxiliary_conflict, conflict)
            self.assertEqual(target.read_bytes(), b"user-authored sidecar" if conflict else b'{"owned": "comment"}')
            self.assertTrue(private.is_file())
            self.assertFalse((self.root / private.name).exists())

    def test_unknown_metadata_and_control_files_never_published(self):
        session = self.session()
        attempt = self.attempt(session)
        receipt = self.item(attempt)
        folder = receipt["filepath"].parent
        for name in ("secret.info.json", "old.part", "control.aria2", "unknown.dat"):
            (folder / name).write_bytes(b"private fixture")
        result = session.publish_receipts([receipt])
        self.assertEqual(len(result), 1)
        self.assertEqual(sorted(p.name for p in self.root.iterdir()), ["owned.mp4"])
        self.assertTrue((folder / "secret.info.json").is_file())
        self.assertIsNotNone(session.finish())


if __name__ == "__main__":
    unittest.main(verbosity=2)
