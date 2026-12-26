from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "local-engine"))

import aria2_task_provider as provider
from aria2_transfer import Aria2TransferOptions, Aria2TransferSession
import job_history as history
from workspace_policy import save_workspace_preferences



def synthetic_success(session):
    """A mocked successful child must still furnish a real staged artifact."""
    guard = session._output_guard
    stage, name, _ = guard.prepare()
    (stage/(name or "fixture.bin")).write_bytes(b"synthetic successful child")
    guard.child_exited(0)
    return 0, ""


class Aria2TerminalHistoryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        root = self.root

        class Engine:
            @staticmethod
            def app_dir():
                return root/"program"

            @staticmethod
            def state_dir():
                return root/"state"

            @staticmethod
            def default_download_dir():
                return root/"downloads"

        self.engine = Engine
        self.sessions = []
        save_workspace_preferences(self.engine, {"historyEnabled": True, "historyLimit": 20})

    def tearDown(self):
        for session in self.sessions:
            session.cancel()
            session.join(3)
        with provider._LOCK:
            for key,record in tuple(provider._SESSIONS.items()):
                if record.history_engine is self.engine:
                    provider._SESSIONS.pop(key,None)
        self.temp.cleanup()

    def new(self, label):
        session=Aria2TransferSession(Path("aria2c"),Aria2TransferOptions(
            "https://fixture.invalid/path?token=synthetic-secret",
            self.root/"downloads",file_name=label+".bin",
            headers=("Cookie: synthetic-credential",),max_attempts=1))
        self.sessions.append(session)
        key=provider.register_aria2_session(session,title="synthetic-unsafe-title",engine_module=self.engine)
        return session,key

    def read(self):
        return history.load_history(self.engine)

    def rows(self,key):
        return [row for row in provider._provider_snapshots() if row.task_id==key]

    def test_strict_history_schema_does_not_accept_source_fields(self):
        inside=self.root/"downloads"/"owned.bin"
        inside.parent.mkdir()
        inside.write_bytes(b"own")
        outside=self.root/"other.bin";outside.write_bytes(b"other")
        unsafe=inside.parent/"token=private.bin";unsafe.write_bytes(b"other")
        base={
            "providerId":"aria2","id":"aria2-0123456789abcdef","state":"completed",
            "videoQuality":"HTTP","finishedAt":"2026-12-26T00:00:00Z",
            "sourceUrl":"https://fixture.invalid/path?token=unsafe-secret",
            "retryPayload":{"sourceUrl":"https://fixture.invalid/path?token=unsafe-secret"},
            "detail":"Authorization: unsafe-secret",
            "label":"unsafe-secret","fileName":"unsafe-secret","headers":["Cookie: unsafe-secret"],
            "retryable":True,"smartRetryable":True,
        }
        good=history._clean_item(self.engine,{**base,"filePath":str(inside)})
        self.assertEqual(good["fileName"],"owned.bin")
        self.assertEqual(Path(good["filePath"]).resolve(),inside.resolve())
        self.assertEqual(good["sourceHost"],"aria2")
        self.assertFalse(good["retryable"] or good["smartRetryable"])
        self.assertEqual(good["retryPayload"],{})
        self.assertNotIn("unsafe-secret",json.dumps(good))
        for path in (outside,unsafe):
            row=history._clean_item(self.engine,{**base,"filePath":str(path)})
            self.assertEqual((row["fileName"],row["filePath"]),("",""))
        bad=history._clean_item(self.engine,{**base,"videoQuality":"unsafe-secret","finishedAt":"unsafe-secret","state":"failed"})
        self.assertNotIn("unsafe-secret",json.dumps(bad))
        self.assertEqual(bad["videoQuality"],"aria2")
        self.assertFalse(bad["filePath"])
        self.assertIsNone(history._clean_item(self.engine,{**base,"id":"unsafe-secret"}))
        self.assertIsNone(history._clean_item(self.engine,{**base,"state":"running"}))
        torrent=history._clean_item(self.engine,{**base,"videoQuality":"Torrent","filePath":str(inside)})
        self.assertEqual(torrent["filePath"],"")

    def test_history_limit_and_mixed_concurrent_records(self):
        # Both provider records and ordinary history share one bounded writer.
        history.append_history(self.engine,{"id":"ordinary","state":"completed","label":"ordinary"})
        keys=[f"aria2-{i:016x}" for i in range(18)]
        with ThreadPoolExecutor(max_workers=8) as executor:
            outcomes=list(executor.map(lambda key:history.record_aria2_terminal_history(self.engine,key,"HTTPS","failed"),keys))
        self.assertTrue(all(status=="saved" for _,status in outcomes))
        self.assertEqual({r["id"] for r in self.read()},set(keys)|{"ordinary"})
        for key in keys:
            self.assertEqual(history.record_aria2_terminal_history(self.engine,key,"HTTPS","completed")[1],"saved")
        self.assertEqual(len(self.read()),19)
        self.assertTrue(all(r["state"]=="completed" for r in self.read()))
        for i in range(3):
            history.append_history(self.engine,{"id":f"media-{i}","state":"completed"})
        self.assertEqual(len(self.read()),20)
        self.assertEqual(len({r["id"] for r in self.read()}),20)

    def test_clear_committing_terminal_is_linearized_and_does_not_resurrect(self):
        session,key=self.new("clear-terminal")
        run_entered, finish_run = threading.Event(), threading.Event()
        def transfer():
            run_entered.set()
            finish_run.wait(3)
            return synthetic_success(session)
        session._run_once=transfer
        entered,release,clear_done=threading.Event(),threading.Event(),threading.Event()
        original=history._write_history
        failures=[]
        def delayed(*args):
            entered.set()
            release.wait(4)
            return original(*args)
        def clear():
            try:
                history.clear_history(self.engine)
            except Exception as exc:
                failures.append(exc)
            finally:
                clear_done.set()
        with patch.object(history,"_write_history",side_effect=delayed):
            session.start()
            try:
                self.assertTrue(run_entered.wait(2))
                finish_run.set()
                self.assertTrue(entered.wait(2))
                thread=threading.Thread(target=clear)
                thread.start()
                self.assertFalse(clear_done.wait(.08),"Clear must serialize terminal write")
            finally:
                release.set()
            session.join(3)
            thread.join(3)
        self.assertTrue(clear_done.is_set() and not failures, failures)
        self.assertEqual(session.state,"completed")
        self.assertFalse(self.read())
        self.assertFalse(self.rows(key))
        self.assertEqual(provider.register_aria2_session(session),key)
        self.assertFalse(self.rows(key))

    def test_clear_active_keeps_the_worker_and_admits_only_new_terminal(self):
        session,key=self.new("clear-active")
        entered,release=threading.Event(),threading.Event()
        def hold():
            entered.set();release.wait(3)
            return synthetic_success(session)
        session._run_once=hold
        session.start()
        try:
            self.assertTrue(entered.wait(2))
            self.assertEqual(self.rows(key)[0].state,"active")
            history.clear_history(self.engine)
            self.assertEqual(self.rows(key)[0].state,"active")
            self.assertFalse(self.read())
        finally:
            release.set();session.join(3)
        self.assertEqual(session.state,"completed")
        self.assertEqual([r["id"] for r in self.read()],[key])
        self.assertEqual(self.rows(key)[0].state,"completed")

    def test_storage_failure_keeps_previous_history_and_cleans_temp(self):
        original=history.append_history(self.engine,{"id":"ordinary","state":"completed"})
        session,key=self.new("storage-failure")
        session._run_once=lambda:synthetic_success(session)
        with patch.object(Path,"replace",side_effect=OSError("synthetic disk write failed")):
            session.start();session.join(3)
        self.assertEqual(session.state,"completed")
        self.assertEqual([r["id"] for r in self.read()],[original["id"]])
        self.assertFalse(list((self.root/"state").glob(".download-history-*.tmp")))
        self.assertIn("未能保存",self.rows(key)[0].advice)

    def test_disabled_history_does_not_write_but_live_terminal_remains(self):
        save_workspace_preferences(self.engine,{"historyEnabled":False,"historyLimit":20})
        session,key=self.new("off")
        self.assertTrue(session.cancel())
        self.assertFalse(self.read())
        self.assertFalse(history._history_path(self.engine).exists())
        self.assertEqual(self.rows(key)[0].state,"cancelled")
        save_workspace_preferences(self.engine,{"historyEnabled":True,"historyLimit":20})
        next_session,next_key=self.new("on")
        self.assertTrue(next_session.cancel())
        self.assertEqual([r["id"] for r in self.read()],[next_key])


if __name__=="__main__":
    unittest.main(verbosity=2)
