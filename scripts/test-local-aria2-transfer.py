from __future__ import annotations

import sys
import tempfile
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LOCAL_ENGINE = ROOT / "local-engine"
if str(LOCAL_ENGINE) not in sys.path:
    sys.path.insert(0, str(LOCAL_ENGINE))

from aria2_task_provider import (  # noqa: E402
    _detail, _source_kind, _provider_snapshots, _LOCK, _SESSIONS,
    register_aria2_session, run_aria2_task_provider_self_test,
)
from aria2_transfer import Aria2TransferError, Aria2TransferOptions, Aria2TransferSession, run_aria2_transfer_self_test
from desktop_aria2_transfer import torrent_snapshot_text  # noqa: E402
from task_center import run_task_center_self_test  # noqa: E402
from transfer_center import run_transfer_center_self_test  # noqa: E402



def synthetic_success(session):
    """A mocked successful child must still furnish a real staged artifact."""
    guard = session._output_guard
    stage, name, _ = guard.prepare()
    (stage/(name or "fixture.bin")).write_bytes(b"synthetic successful child")
    guard.child_exited(0)
    return 0, ""


class Aria2TransferTests(unittest.TestCase):
    def test_lifecycle_parser_retry_and_security_boundaries(self) -> None:
        run_aria2_transfer_self_test()

    def test_task_provider_projection_and_actions(self) -> None:
        run_aria2_task_provider_self_test()

    def test_task_type_is_source_scheme_not_url_suffix(self):
        cases = [
            ("HTTP://example.invalid/video.torrent", "HTTP"),
            ("https://example.invalid/get?filename=archive.torrent", "HTTPS"),
            ("https://example.invalid/file.torrent#fragment.torrent", "HTTPS"),
            ("https://example.invalid/video.torrent/", "HTTPS"),
            ("MAGNET:?xt=urn:btih:0123456789abcdef0123456789abcdef01234567", "Magnet"),
            ("/tmp/fixture.TORRENT", "Torrent"),
            (r"C:\downloads\fixture.torrent", "Torrent"),
            (r"\\server\share\fixture.torrent", "Torrent"),
            ("fixture.torrent", "Torrent"),
            ("file:///tmp/fixture.torrent", "aria2"),
            ("ftp://example.invalid/fixture.torrent", "aria2"),
            ("other:fixture.torrent", "aria2"),
            ("", "aria2"),
        ]
        for source, expected in cases:
            with self.subTest(source=source):
                self.assertEqual(_source_kind(source), expected)

    def test_registration_is_threadsafe_by_session_identity_and_title(self):
        with tempfile.TemporaryDirectory() as folder:
            opts = Aria2TransferOptions(
                source="https://example.invalid/file.torrent?token=fixture-secret.torrent",
                destination=Path(folder),
            )
            one = Aria2TransferSession(Path("aria2c"), opts)
            another = Aria2TransferSession(Path("aria2c"), opts)
            ids = []
            try:
                with ThreadPoolExecutor(max_workers=8) as executor:
                    ids.extend(executor.map(lambda _: register_aria2_session(one), range(16)))
                self.assertEqual(len(set(ids)), 1)
                self.assertEqual(register_aria2_session(one, title="replace?"), ids[0])
                ids.append(register_aria2_session(another))
                self.assertNotEqual(ids[0], ids[-1])
                rows = [r for r in _provider_snapshots() if r.task_id in ids]
                self.assertEqual(len(rows), 2)
                self.assertTrue(all(r.title == "HTTPS 下载" and r.task_type == "HTTPS" for r in rows), rows)
                self.assertNotIn("fixture-secret", repr(rows))
            finally:
                with _LOCK:
                    for task_id in ids:
                        _SESSIONS.pop(task_id, None)

    def test_task_center_routes_provider_pause_resume(self) -> None:
        run_task_center_self_test()
        source = (LOCAL_ENGINE / "task_center.py").read_text(encoding="utf-8")
        for marker in (
            'provider_can_pause = bool(provider and "pause" in provider_actions)',
            'active_pause_button.configure(text="暂停任务" if provider_can_pause else "暂停当前")',
            'provider_can_resume = bool(provider and "resume" in provider_actions)',
            'if provider is not None and "pause" in tuple(provider.get("providerActions") or ()):',
            'run_provider_action("pause")',
            'if provider is not None and "resume" in tuple(provider.get("providerActions") or ()):',
            'run_provider_action("resume")',
            'rows[0].get("kind") == "provider" and "resume" in tuple(rows[0].get("providerActions") or ())',
        ):
            self.assertIn(marker, source)

    def test_transfer_facade_preserves_legacy_contract(self) -> None:
        run_transfer_center_self_test()

    def _wait_state(self, session, state):
        deadline = time.monotonic() + 4
        while time.monotonic() < deadline:
            if session.state == state: return
            time.sleep(.01)
        self.fail(f"Expected {state}, got {session.snapshot()}")

    def test_manual_resumes_preserve_failed_attempt_budget(self):
        with tempfile.TemporaryDirectory() as folder:
            session = Aria2TransferSession(Path("aria2c"), Aria2TransferOptions(
                source="https://fixture.invalid/qa.bin", destination=Path(folder), max_attempts=2),
                retry_base_seconds=0)
            calls = []
            entered = [threading.Event(), threading.Event()]
            release = [threading.Event(), threading.Event()]
            def run_once():
                index = len(calls)
                calls.append(session.snapshot().attempt)
                if index < 2:
                    entered[index].set()
                    release[index].wait(3)
                    return 143, "manual pause"
                return (2, "synthetic failure") if index == 2 else synthetic_success(session)
            session._run_once = run_once
            try:
                session.start()
                for i in range(2):
                    self.assertTrue(entered[i].wait(3))
                    self.assertEqual(session.snapshot().attempt,1)
                    self.assertTrue(session.pause())
                    release[i].set()
                    self._wait_state(session,"paused")
                    self.assertTrue(session.resume())
                final = session.wait(4)
                self.assertEqual((final.state, final.attempt, final.manual_resumes),("completed",2,2))
                self.assertEqual(calls,[1,1,1,2])
                for text in (_detail(final),torrent_snapshot_text(final)[1]):
                    self.assertIn("尝试 2/2",text)
                    self.assertIn("手动继续 2 次",text)
            finally:
                for e in release: e.set()
                session.cancel();session.join(2)

    def test_paused_retry_wait_preserves_pending_failed_slot(self):
        with tempfile.TemporaryDirectory() as folder:
            entered, release = threading.Event(), threading.Event()
            def listener(snapshot):
                if snapshot.state == "retrying":
                    entered.set();release.wait(3)
            session = Aria2TransferSession(Path("aria2c"), Aria2TransferOptions(
                source="https://fixture.invalid/qa.bin",destination=Path(folder),max_attempts=2),
                on_update=listener,retry_base_seconds=1)
            calls = []
            def run_once():
                calls.append(session.snapshot().attempt)
                return (2, "synthetic failure") if len(calls)==1 else synthetic_success(session)
            session._run_once=run_once
            try:
                session.start()
                self.assertTrue(entered.wait(3))
                self.assertTrue(session.pause())
                release.set()
                self._wait_state(session,"paused")
                self.assertEqual(session.snapshot().attempt,1)
                self.assertTrue(session.resume())
                final=session.wait(4)
                self.assertEqual((final.state,final.attempt,final.manual_resumes),("completed",2,1))
                self.assertEqual(calls,[1,2])
            finally:
                release.set();session.cancel();session.join(2)

    def test_changed_directory_never_spawns_or_remains_active(self):
        with tempfile.TemporaryDirectory() as folder:
            dest = Path(folder) / "output"
            spawns = []
            def no_spawn(*args, **kwargs):
                spawns.append(True)
                self.fail("Preflight must not spawn aria2")
            session = Aria2TransferSession(Path("aria2c"), Aria2TransferOptions(
                source="https://fixture.invalid/doc.bin", destination=dest,
                max_attempts=5), popen_factory=no_spawn, retry_base_seconds=0)
            dest.rmdir()
            dest.write_text("existing user file", encoding="utf-8")
            session.start()
            session.join(2)
            state = session.wait(.1)
            self.assertEqual((state.state,state.attempt,state.returncode), ("failed",1,None))
            self.assertIn("下载目录",state.error)
            self.assertEqual(spawns,[])
            self.assertEqual(dest.read_text(encoding="utf-8"),"existing user file")

    def test_missing_or_replaced_directory_does_not_recreate_or_download(self):
        with tempfile.TemporaryDirectory() as folder:
            dest = Path(folder) / "output"
            moved = Path(folder) / "saved"
            session = Aria2TransferSession(Path("aria2c"), Aria2TransferOptions(
                source="https://fixture.invalid/doc.bin",destination=dest),
                popen_factory=lambda *a, **kw: self.fail("Unexpected child process"))
            dest.rename(moved)
            session.start()
            self.assertEqual(session.wait(2).state,"failed")
            self.assertFalse(dest.exists(),"Preflight must not create a new destination")
            dest.mkdir()
            if dest.stat().st_ino and moved.stat().st_ino:
                self.assertTrue(session.retry())
                self.assertEqual(session.wait(2).state,"failed")
                self.assertIn("目录已更换",session.snapshot().error)
                self.assertEqual(list(dest.iterdir()),[])

    def test_control_during_directory_preflight_wins_over_failure(self):
        for action, expected in (("pause","paused"),("cancel","cancelled")):
            with self.subTest(action=action), tempfile.TemporaryDirectory() as folder:
                session = Aria2TransferSession(Path("aria2c"), Aria2TransferOptions(
                    source="https://fixture.invalid/doc.bin",destination=Path(folder)))
                entered, release = threading.Event(), threading.Event()
                def late_error(_path):
                    entered.set()
                    release.wait(2)
                    raise Aria2TransferError("下载目录不可用")
                with patch("aria2_transfer._directory_identity",side_effect=late_error):
                    session.start()
                    try:
                        self.assertTrue(entered.wait(2))
                        self.assertTrue(getattr(session, action)())
                    finally:
                        release.set()
                        session.join(2)
                    self.assertEqual(session.state,expected)

    def test_retry_preflight_does_not_report_previous_child_exit(self):
        with tempfile.TemporaryDirectory() as folder:
            dest = Path(folder) / "output"
            def move_on_retry(snapshot):
                if snapshot.state == "retrying":
                    dest.rename(Path(folder) / "saved")
            session = Aria2TransferSession(Path(folder) / "missing-aria2c",
                Aria2TransferOptions(source="https://fixture.invalid/tmp.bin",
                destination=dest,max_attempts=3,sha256="a"*64),retry_base_seconds=0,on_update=move_on_retry)
            session.start()
            final=session.wait(2)
            self.assertEqual((final.state,final.attempt,final.returncode),("failed",2,None))
            self.assertIn("下载目录",final.error)

    def test_failed_session_retry_resets_both_counters(self):
        with tempfile.TemporaryDirectory() as folder:
            session = Aria2TransferSession(Path("aria2c"), Aria2TransferOptions(
                source="https://fixture.invalid/qa.bin",destination=Path(folder),max_attempts=2),
                retry_base_seconds=0)
            calls = []
            def run_once():
                calls.append(session.snapshot().attempt)
                return (2,"synthetic failure") if len(calls)<=2 else synthetic_success(session)
            session._run_once=run_once
            try:
                session.start()
                final=session.wait(4)
                self.assertEqual((final.state,final.attempt),("failed",2))
                self.assertTrue(session.retry())
                final=session.wait(4)
                self.assertEqual((final.state,final.attempt,final.manual_resumes),("completed",1,0))
                self.assertEqual(calls,[1,2,1])
            finally:
                session.cancel();session.join(2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
