from __future__ import annotations

import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LOCAL_ENGINE = ROOT / "local-engine"
if str(LOCAL_ENGINE) not in sys.path:
    sys.path.insert(0, str(LOCAL_ENGINE))

from aria2_task_provider import _detail, run_aria2_task_provider_self_test  # noqa: E402
from aria2_transfer import Aria2TransferOptions, Aria2TransferSession, run_aria2_transfer_self_test
from desktop_aria2_transfer import torrent_snapshot_text  # noqa: E402
from task_center import run_task_center_self_test  # noqa: E402
from transfer_center import run_transfer_center_self_test  # noqa: E402


class Aria2TransferTests(unittest.TestCase):
    def test_lifecycle_parser_retry_and_security_boundaries(self) -> None:
        run_aria2_transfer_self_test()

    def test_task_provider_projection_and_actions(self) -> None:
        run_aria2_task_provider_self_test()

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
                return (2, "synthetic failure") if index == 2 else (0, "")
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
                    self.assertIn("手动续传 2 次",text)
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
                return (2, "synthetic failure") if len(calls)==1 else (0, "")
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

    def test_failed_session_retry_resets_both_counters(self):
        with tempfile.TemporaryDirectory() as folder:
            session = Aria2TransferSession(Path("aria2c"), Aria2TransferOptions(
                source="https://fixture.invalid/qa.bin",destination=Path(folder),max_attempts=2),
                retry_base_seconds=0)
            calls = []
            def run_once():
                calls.append(session.snapshot().attempt)
                return (2,"synthetic failure") if len(calls)<=2 else (0,"")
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
