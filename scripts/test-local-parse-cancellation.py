"""Owned subprocess lifecycle and unchanged bridge authentication contract."""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "local-engine"))
import bridge


class ParseCancellation(unittest.TestCase):
    def test_pre_cancel_does_not_launch_any_process(self):
        token = threading.Event()
        token.set()
        with patch.object(bridge.subprocess, "Popen") as spawn:
            result = bridge._capture_cancelable_parse([sys.executable, "-c", "raise SystemExit(1)"], token)
        self.assertEqual(result["code"], "PARSE_CANCELLED")
        spawn.assert_not_called()

    def test_real_owned_process_cancel_does_not_stop_another_process(self):
        with tempfile.TemporaryDirectory(prefix="owned-parse-cancel-") as tmp:
            marker = Path(tmp) / "started"
            after = Path(tmp) / "escaped"
            token = threading.Event()
            command = [sys.executable, "-c",
                       "import pathlib,sys,time;pathlib.Path(sys.argv[1]).write_text('owned');time.sleep(60);pathlib.Path(sys.argv[2]).write_text('late')",
                       str(marker), str(after)]
            result = []
            processes = []
            real_popen = subprocess.Popen

            def tracked(*args, **kwargs):
                process = real_popen(*args, **kwargs)
                processes.append(process)
                return process

            unrelated = real_popen([sys.executable, "-c", "import time;time.sleep(60)"])
            worker = threading.Thread(target=lambda: result.append(bridge._capture_cancelable_parse(command, token)))
            try:
                with patch.object(bridge.subprocess, "Popen", side_effect=tracked):
                    worker.start()
                    end = time.monotonic() + 5
                    while not marker.exists() and time.monotonic() < end:
                        time.sleep(.02)
                    self.assertTrue(marker.exists(), "real child did not start")
                    begin = time.monotonic()
                    token.set()
                    worker.join(5)
                    self.assertFalse(worker.is_alive(), "cancel must be bounded")
                    self.assertLess(time.monotonic() - begin, 5)
                self.assertEqual(result[0]["code"], "PARSE_CANCELLED")
                self.assertEqual(len(processes), 1)
                self.assertIsNotNone(processes[0].poll(), "owned child must be reaped")
                self.assertIsNone(unrelated.poll(), "unrelated process must keep running")
                self.assertFalse(after.exists())
            finally:
                token.set()
                worker.join(5)
                for proc in [*processes, unrelated]:
                    if proc.poll() is None:
                        proc.kill()
                    proc.wait(timeout=5)

    def test_real_success_preserves_output_and_exit_code(self):
        expected = "owned 真实数据"
        result = bridge._capture_cancelable_parse(
            [sys.executable, "-X", "utf8", "-c", "import sys;print(sys.argv[1]);print('owned-stderr',file=sys.stderr)", expected],
            threading.Event())
        self.assertIsInstance(result, subprocess.CompletedProcess)
        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.stdout.strip(), expected)
        self.assertEqual(result.stderr.strip(), "owned-stderr")

    def test_real_timeout_stops_owned_process(self):
        real_popen = subprocess.Popen
        processes = []

        def tracked(*args, **kwargs):
            process = real_popen(*args, **kwargs)
            processes.append(process)
            return process

        try:
            with patch.object(bridge, "LOCAL_PARSE_TIMEOUT_SECONDS", .20), patch.object(bridge.subprocess, "Popen", side_effect=tracked):
                with self.assertRaises(subprocess.TimeoutExpired):
                    bridge._capture_cancelable_parse([sys.executable, "-c", "import time;time.sleep(60)"],
                                                     threading.Event())
            self.assertEqual(len(processes), 1)
            self.assertIsNotNone(processes[0].poll())
        finally:
            for proc in processes:
                if proc.poll() is None:
                    proc.kill()
                proc.wait(timeout=5)

    def test_cancelled_public_attempt_never_starts_login_fallback(self):
        token = threading.Event()
        calls = []

        def public_attempt(path, source, requested, *, cancel_event=None):
            calls.append((source, requested))
            self.assertIs(cancel_event, token)
            token.set()
            return subprocess.CompletedProcess([], 1, "", "login required")

        with patch.object(bridge, "_yt_dlp_path", return_value=Path(sys.executable)), patch.object(bridge, "_run_parse", side_effect=public_attempt):
            result = bridge.parse_with_bundled_ytdlp("https://owned.example.invalid/item", "edge", cancel_event=token)
        self.assertEqual(result["code"], "PARSE_CANCELLED")
        self.assertEqual(calls, [("https://owned.example.invalid/item", "none")])

    def test_cancellation_during_error_classification_never_admits_fallback(self):
        token = threading.Event()
        completed = subprocess.CompletedProcess([], 1, "", "login required")

        def classify(error):
            token.set()
            return True

        with patch.object(bridge, "_yt_dlp_path", return_value=Path(sys.executable)), patch.object(bridge, "_run_parse", return_value=completed) as run, patch.object(bridge, "_auth_required", side_effect=classify):
            result = bridge.parse_with_bundled_ytdlp("https://owned.example.invalid/item", "edge", cancel_event=token)
        self.assertEqual(result["code"], "PARSE_CANCELLED")
        self.assertEqual(run.call_count, 1)

    def test_original_signature_and_explicit_auth_policy_are_unchanged(self):
        source = "https://owned.example.invalid/item"
        login_error = subprocess.CompletedProcess([], 1, "", "login required")
        owned_result = subprocess.CompletedProcess([], 0, json.dumps({"title": "owned", "formats": []}), "")
        with patch.object(bridge, "_yt_dlp_path", return_value=Path(sys.executable)), patch.object(bridge, "_run_parse", side_effect=[login_error, owned_result]) as run:
            self.assertTrue(bridge.parse_with_bundled_ytdlp(source, "edge")["success"])
            self.assertEqual([call.args[2] for call in run.call_args_list], ["none", "edge"])
            self.assertTrue(all(not call.kwargs for call in run.call_args_list))
        with patch.object(bridge, "_yt_dlp_path", return_value=Path(sys.executable)), patch.object(bridge, "_run_parse", return_value=login_error) as run:
            self.assertEqual(bridge.parse_with_bundled_ytdlp(source, "none")["code"], "AUTH_REQUIRED")
            self.assertEqual(run.call_count, 1)

    def test_pre_cancel_before_validation_does_not_inspect_bundled_parser(self):
        token = threading.Event()
        token.set()
        with patch.object(bridge, "_yt_dlp_path") as lookup, patch.object(bridge, "_run_parse") as run:
            result = bridge.parse_with_bundled_ytdlp("https://owned.example.invalid/item", "edge", cancel_event=token)
        self.assertEqual(result["code"], "PARSE_CANCELLED")
        lookup.assert_not_called()
        run.assert_not_called()


if __name__ == "__main__":
    unittest.main(verbosity=2)
