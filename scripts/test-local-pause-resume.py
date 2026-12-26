from __future__ import annotations

import importlib.util
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch
from dataclasses import dataclass
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
LOCAL_ENGINE = ROOT / "local-engine"
sys.path.insert(0, str(LOCAL_ENGINE))


def load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Unable to load {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


pause_resume = load_module(
    "galaxy_pause_resume_lifecycle_test",
    ROOT / "local-engine" / "pause_resume_policy.py",
)


class Value:
    def __init__(self, value: object) -> None:
        self.value = value

    def get(self):
        return self.value

    def set(self, value: object) -> None:
        self.value = value


@dataclass(frozen=True)
class FakeJob:
    source_url: str
    video_quality: str = "best"


class ResumeControlAdmissionTests(unittest.TestCase):
    def test_unclaimed_timed_out_pause_resume_discard_never_executes(self):
        import job_queue
        from resume_bridge import PauseResumeLocalBridge
        class Owner:
            def __init__(self):
                self.callbacks = []
                self.calls = []
            def status(self):
                return {"busy": False}
            def after(self, _delay, callback):
                self.callbacks.append(callback)
        for action in ("pause", "resume", "discard"):
            with self.subTest(action=action):
                owner = Owner()
                bridge = PauseResumeLocalBridge(
                    status_provider=owner.status,
                    submit_job=lambda _: (True, "OK"),
                    cancel_job=lambda: None,
                    open_folder=lambda: None,
                )
                callback = lambda: owner.calls.append(action) or True
                with patch.object(job_queue, "HANDOFF_TIMEOUT_SECONDS", 0):
                    result = bridge._invoke_owner(callback)
                self.assertEqual(result[:3], (False, 504, "ENGINE_HANDOFF_TIMEOUT"))
                self.assertEqual(owner.calls, [])
                stale = owner.callbacks.pop()
                owner.after = lambda _delay, fn: fn()
                self.assertTrue(bridge._invoke_owner(callback)[0])
                stale()
                self.assertEqual(owner.calls, [action])


class PauseResumeLifecycleTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

        root = self.root

        class FakeWindow:
            def __init__(self, job: FakeJob | None) -> None:
                self.job = job
                self.cancel_event = threading.Event()
                self.running = False
                self.queue_paused = False
                self.percent_var = Value(0.0)
                self.size_var = Value("—")
                self.status_var = Value("Ready")
                self.detail_var = Value("Waiting")
                self._snapshot: dict[str, Any] = {
                    "state": "ready",
                    "status": "Ready",
                    "detail": "Waiting",
                    "busy": False,
                    "progress": 0.0,
                }
                self.deiconified = False
                self.started_next = 0

            def bridge_status(self) -> dict[str, Any]:
                return dict(self._snapshot)

            def _update_bridge(self, **changes: Any) -> None:
                self._snapshot.update(changes)

            def set_status(self, title: str, detail: str | None = None) -> None:
                self.status_var.set(title)
                if detail is not None:
                    self.detail_var.set(detail)
                state = {
                    "Ready": "ready",
                    "Starting": "starting",
                    "Completed": "completed",
                    "Cancelling": "cancelling",
                    "Cancelled": "cancelled",
                    "Download failed": "failed",
                }.get(title, "working" if self.running else "ready")
                self._update_bridge(
                    state=state,
                    status=title,
                    detail=self.detail_var.get(),
                    busy=self.running,
                )

            def start_job(self) -> None:
                if self.job is None or self.running:
                    return
                if getattr(self, "fail_start", False):
                    raise RuntimeError("worker setup failed")
                self.running = True
                self.cancel_event.clear()
                self.set_status("Starting", self.job.source_url)
                self._update_bridge(busy=True)

            def _run_job(self) -> None:
                if self.cancel_event.is_set():
                    self.set_status("Cancelled", "The local download was cancelled")
                else:
                    self.percent_var.set(100.0)
                    self._update_bridge(progress=100.0)
                    self.set_status("Completed", "Finished")
                self.running = False
                self._update_bridge(busy=False)

            def cancel(self) -> None:
                if not self.running:
                    return
                self.cancel_event.set()
                self.set_status("Cancelling", "Stopping")

            def deiconify(self) -> None:
                self.deiconified = True

            def lift(self) -> None:
                return

            def focus_force(self) -> None:
                return

            def _start_next_queued_job(self) -> None:
                if not self.running and not self.queue_paused:
                    self.started_next += 1

        class FakeEngine:
            EngineWindow = FakeWindow

            @staticmethod
            def app_dir() -> Path:
                return root

            @staticmethod
            def job_to_payload(job: FakeJob) -> dict[str, Any]:
                return {
                    "sourceUrl": job.source_url,
                    "videoQuality": job.video_quality,
                }

            @staticmethod
            def job_from_payload(payload: dict[str, Any]) -> FakeJob:
                source = str(payload.get("sourceUrl") or "")
                if not source.startswith(("http://", "https://")):
                    raise ValueError("bad source")
                return FakeJob(
                    source_url=source,
                    video_quality=str(payload.get("videoQuality") or "best"),
                )

            @staticmethod
            def is_wechat_channels_url(source_url: str) -> bool:
                return "channels.weixin.qq.com" in source_url or "weixin.qq.com/sph/" in source_url

        self.engine = FakeEngine
        pause_resume.install_pause_resume_policy(self.engine)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def test_start_failure_does_not_leave_a_ghost_running_record(self) -> None:
        window = self.engine.EngineWindow(FakeJob("https://media.example.com/video/1"))
        window.fail_start = True
        with self.assertRaises(RuntimeError):
            window.start_job()
        self.assertFalse(window.running)
        self.assertEqual(window.get_resume_jobs(), [])
        self.assertIsNone(window.bridge_status()["activeJobId"])

    def test_failed_explicit_resume_retains_checkpoint_and_queue_hold(self) -> None:
        window = self.engine.EngineWindow(FakeJob("https://media.example.com/video/2"))
        window.start_job()
        active_id = window.bridge_status()["activeJobId"]
        window.update_progress = 42
        window.percent_var.set(42)
        window._update_bridge(progress=42)
        self.assertTrue(window.pause_active_job())
        window._run_job()
        window.fail_start = True
        self.assertFalse(window.resume_job(active_id))
        self.assertTrue(window.queue_paused)
        self.assertIsNone(window.bridge_status()["activeJobId"])
        self.assertFalse(window.bridge_status()["busy"])
        self.assertTrue(window.bridge_status()["canResume"])
        self.assertEqual([r["id"] for r in window.get_resume_jobs()], [active_id])
        self.assertEqual(window.get_resume_jobs()[0]["state"], "interrupted")
        window.fail_start = False
        self.assertTrue(window.resume_job(active_id))
        self.assertEqual(window.bridge_status()["activeJobId"], active_id)
        window._run_job()
        self.assertEqual(window.get_resume_jobs(), [])

    def test_pause_persists_progress_and_resume_reuses_same_job_id(self) -> None:
        window = self.engine.EngineWindow(FakeJob("https://media.example.com/video/123", "1080"))
        window.start_job()
        active_id = window.bridge_status()["activeJobId"]
        self.assertTrue(active_id)
        self.assertTrue(window.running)

        window.percent_var.set(47.25)
        window.size_var.set("472 MB / 1.0 GB")
        window._update_bridge(progress=47.25, downloaded="472 MB / 1.0 GB")

        self.assertTrue(window.pause_active_job())
        self.assertTrue(window.queue_paused)
        self.assertTrue(window.cancel_event.is_set())
        self.assertEqual(window.bridge_status()["state"], "pausing")

        window._run_job()
        self.assertFalse(window.running)
        paused = window.get_resume_jobs()
        self.assertEqual(len(paused), 1)
        self.assertEqual(paused[0]["id"], active_id)
        self.assertEqual(paused[0]["state"], "paused")
        self.assertEqual(paused[0]["progress"], 47.25)
        self.assertEqual(paused[0]["downloaded"], "472 MB / 1.0 GB")
        self.assertEqual(paused[0]["resumeMode"], "continue")
        self.assertFalse(window.pause_event.is_set())

        self.assertTrue(window.resume_job(active_id))
        self.assertTrue(window.running)
        self.assertTrue(window.deiconified)
        self.assertEqual(window.bridge_status()["activeJobId"], active_id)
        self.assertFalse(window.queue_paused, "queue pause state must return to its pre-pause value")
        running_record = window._resume_store.get(active_id)
        self.assertIsNotNone(running_record)
        self.assertEqual(running_record["state"], "running")

        window.cancel()
        self.assertTrue(window.cancel_event.is_set())
        window._run_job()
        self.assertFalse(window.running)
        self.assertEqual(window.status_var.get(), "Cancelled")
        self.assertEqual(window.get_resume_jobs(), [], "explicit cancel must remove recovery state")

    def test_pause_preserves_preexisting_queue_pause_state(self) -> None:
        window = self.engine.EngineWindow(FakeJob("https://media.example.com/video/456"))
        window.queue_paused = True
        window.start_job()
        active_id = window.bridge_status()["activeJobId"]
        self.assertTrue(window.pause_active_job())
        window._run_job()
        self.assertTrue(window.resume_job(active_id))
        self.assertTrue(window.queue_paused)

    def test_wechat_recovery_is_explicit_restart_not_fake_checkpoint_resume(self) -> None:
        window = self.engine.EngineWindow(
            FakeJob("https://channels.weixin.qq.com/finder-preview/pages/sph?id=abc123")
        )
        window.start_job()
        window.percent_var.set(63.0)
        self.assertTrue(window.pause_active_job())
        window._run_job()
        records = window.get_resume_jobs()
        self.assertEqual(records[0]["resumeMode"], "restart")
        self.assertEqual(records[0]["progress"], 63.0)

    def test_stale_running_record_becomes_interrupted_without_auto_restart(self) -> None:
        store = pause_resume.ResumeStateStore(self.engine)
        record = store.upsert(
            {
                "id": "abc123",
                "state": "running",
                "payload": {
                    "sourceUrl": "https://media.example.com/video/stale",
                    "videoQuality": "720",
                },
                "progress": 31.0,
                "downloaded": "310 MB",
                "resumeMode": "continue",
            }
        )
        self.assertIsNotNone(record)

        window = self.engine.EngineWindow(None)
        self.assertFalse(window.running, "restart recovery must never auto-start a download")
        records = window.get_resume_jobs()
        self.assertEqual(records[0]["state"], "interrupted")
        self.assertEqual(records[0]["progress"], 31.0)
        self.assertEqual(window.status_var.get(), "Paused")


    def test_public_recovery_uses_current_guard_without_changing_legacy_record(self) -> None:
        store = pause_resume.ResumeStateStore(self.engine)
        for ident, mode in (("legacy-continue", "continue"), ("legacy-restart", "restart")):
            self.assertIsNotNone(store.upsert({
                "id": ident, "state": "paused",
                "payload": {"sourceUrl": "https://media.example.com/owned?token=fixture", "videoQuality": "720"},
                "resumeMode": mode, "progress": 31,
            }))
        before = store.path.read_bytes()
        old_modes = {r["id"]: r["resumeMode"] for r in store.public_records()}
        self.assertEqual(old_modes, {"legacy-continue": "continue", "legacy-restart": "restart"})
        self.engine._galaxy_native_media_output_guard = True
        window = self.engine.EngineWindow(None)
        self.assertEqual({r["id"]: r["resumeMode"] for r in window.bridge_status()["resumeJobs"]},
                         {"legacy-continue": "restart", "legacy-restart": "restart"})
        self.assertEqual({r["id"]: r["resumeMode"] for r in store.records()}, old_modes)
        self.assertEqual(store.path.read_bytes(), before)
        self.assertFalse(window.running)
        self.assertNotIn("token=fixture", str(window.bridge_status()["resumeJobs"]))

    def test_dormant_records_do_not_trigger_admission_or_discard_wrapper_fields(self) -> None:
        store = pause_resume.ResumeStateStore(self.engine)
        payload = {
            "sourceUrl": "https://media.example.com/owned?token=private-fixture",
            "videoQuality": "720", "downloadProfileId": "old/profile",
            "videoFormatId": "owned-id", "selectedItems": [2, 4],
            "futureOption": {"value": ["unchanged"]},
        }
        with patch.object(self.engine, "job_from_payload", side_effect=AssertionError("dormant read contacted admission")) as admission:
            self.assertIsNotNone(store.upsert({"id": "dormant", "state": "running", "payload": payload}))
            self.assertEqual(store.recover_after_restart()[0]["state"], "interrupted")
            before = store.path.read_bytes()
            self.assertEqual(store.get("dormant")["payload"], payload)
            self.assertEqual(store.records()[0]["payload"], payload)
            self.assertNotIn("private-fixture", str(store.public_records()))
            self.assertEqual(store.path.read_bytes(), before)
            admission.assert_not_called()
        # A stored record cannot bypass actual admission on explicit resume.
        window = self.engine.EngineWindow(None)
        with patch.object(self.engine, "job_from_payload", side_effect=ValueError("full admission refused")) as admission:
            self.assertFalse(window.resume_job("dormant"))
            admission.assert_called_once_with(payload)
            self.assertFalse(window.running)
            self.assertEqual(store.path.read_bytes(), before)

    def test_dormant_source_local_structure_never_resolves_dns(self) -> None:
        store = pause_resume.ResumeStateStore(self.engine)
        accepted = [
            "https://media.example.com/asset?token=owned",
            "https://例子.example/asset",
            "https://media_edge.example.com/asset",
            "https://1.1.1.1/asset",
            "https://[2606:4700:4700::1111]/asset",
        ]
        rejected = [
            "http://127.0.0.1/asset", "http://10.0.0.1/asset",
            "http://[::1]/asset", "http://[fe80::1%25eth0]/asset",
            "http://localhost./asset", "http://foo.local/asset",
            "http://ｌｏｃａｌｈｏｓｔ/asset",
            "http://127.1/asset", "http://0x7f000001/asset",
            "https://name:secret@media.example.com/asset",
            "https://media.example.com:99999/asset",
            "https://bad host.example/asset",
            "ftp://media.example.com/asset", None, {"url": "https://example.com"},
        ]
        def attempt(source, ident):
            return store.upsert({"id": ident, "state": "paused", "payload": {"sourceUrl": source}})
        with patch("socket.getaddrinfo", side_effect=AssertionError("local record must not resolve DNS")) as resolver:
            for index, url in enumerate(accepted):
                with self.subTest(accepted=url):
                    self.assertIsNotNone(attempt(url, f"valid-{index}"))
            for index, url in enumerate(rejected):
                with self.subTest(rejected=url):
                    self.assertIsNone(attempt(url, f"invalid-{index}"))
            self.assertIsNone(store.upsert({
                "id": "malformed-batch", "state": "paused",
                "payload": {"sourceUrl": accepted[0], "batchId": "a"*32,
                            "batchIndex": float("inf"), "batchSize": 2},
            }))
            self.assertEqual(len(store.records()), len(accepted))
            resolver.assert_not_called()

    def test_discarding_paused_job_releases_temporary_queue_hold(self) -> None:
        window = self.engine.EngineWindow(FakeJob("https://media.example.com/video/discard"))
        window.start_job()
        job_id = window.bridge_status()["activeJobId"]
        self.assertTrue(window.pause_active_job())
        window._run_job()
        self.assertTrue(window.queue_paused)
        self.assertTrue(window.discard_resume_job(job_id))
        self.assertFalse(window.queue_paused)
        self.assertEqual(window.started_next, 1)

    def test_cancel_during_pausing_is_terminal_and_releases_queue_hold(self) -> None:
        window = self.engine.EngineWindow(FakeJob("https://media.example.com/video/cancel-during-pause"))
        window.start_job()
        job_id = window.bridge_status()["activeJobId"]
        self.assertTrue(window.pause_active_job())
        self.assertTrue(window.queue_paused)
        window.cancel()
        self.assertFalse(window.pause_event.is_set())
        self.assertFalse(window.queue_paused)
        window._run_job()
        self.assertIsNone(window._resume_store.get(job_id))


if __name__ == "__main__":
    unittest.main(verbosity=2)
