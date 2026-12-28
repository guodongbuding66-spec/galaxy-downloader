"""Recovery-store failure gates: actual policy, durable state and source UI callbacks.

All jobs/data are self-authored. Reuses the no-I/O worker harness from the
existing lifecycle gate. Uses exact production callback definitions for
status mapping, row projection and close/tray UI entrypoints without opening
Tk, starting media workers, using external URLs or requiring GUI libraries.
"""
from __future__ import annotations

import argparse
import ast
import errno
import hashlib
import json
from pathlib import Path
import runpy
import subprocess
import sys
import threading
import time
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch


def run(args):
    source = args.source.resolve()
    commit, tree = subprocess.check_output(
        ["git", "rev-parse", "HEAD", "HEAD^{tree}"], cwd=source, text=True
    ).splitlines()
    assert not args.expect_commit or commit == args.expect_commit
    args.out.mkdir(parents=True, exist_ok=False)
    sys.path[:0] = [str(source / "local-engine"), str(source / "scripts")]
    ns = runpy.run_path(str(source / "scripts/test-local-pause-resume.py"), run_name="owned_persistence_harness")
    Harness, Job, Value, policy = (ns[x] for x in ("PauseResumeLifecycleTests", "FakeJob", "Value", "pause_resume"))
    from job_scheduler import media_worker_slot_busy
    from resume_bridge import PauseResumeLocalBridge
    checks, observations, network_calls = {}, {}, []

    def check(name, value):
        checks[name] = bool(value)

    def load_definition(filename, name, namespace, klass=None):
        path = source / "local-engine" / filename
        body = ast.parse(path.read_text()).body
        if klass:
            body = next(x.body for x in body if isinstance(x, ast.ClassDef) and x.name == klass)
        node = next(x for x in body if isinstance(x, ast.FunctionDef) and x.name == name)
        env = dict(namespace)
        exec(compile(ast.Module(body=[node], type_ignores=[]), str(path), "exec"), env)
        return env[name]

    projected_rows = load_definition("task_center.py", "_resume_rows", {"Any": Any})
    real_status = load_definition("engine.py", "set_status", {"Any": Any}, klass="EngineWindow")

    def no_network(*_a, **_kw):
        network_calls.append("unexpected network")
        raise AssertionError("No network in owned fixture")

    def harness(*, real_terminal=False):
        h = Harness(methodName="test_pause_persists_progress_and_resume_reuses_same_job_id")
        if real_terminal:
            original_install = policy.install_pause_resume_policy

            def install(engine):
                cls = engine.EngineWindow
                old_init, base_run = cls.__init__, cls._run_job

                def init(w, job):
                    old_init(w, job)
                    w.speed_var, w.eta_var = Value("—"), Value("—")
                    w.ui = lambda fn, *a: fn(*a)

                def worker(w):
                    fixture = getattr(w, "_owned_terminal", None)
                    if fixture is None:
                        return base_run(w)
                    title, outcome, wait_to_finish, entering, publish = fixture
                    assert wait_to_finish.wait(3), "controlled terminal timeout"
                    w._update_bridge(outputOutcome=outcome)
                    entering.set()
                    w.set_status(title, "Owned terminal receipt fixture")
                    if publish is not None:
                        publish.set()
                        assert w._owned_release.wait(3)
                    w.running = False
                    w._update_bridge(busy=False)
                cls.__init__, cls.set_status, cls._run_job = init, real_status, worker
                return original_install(engine)

            with patch.object(policy, "install_pause_resume_policy", install):
                h.setUp()
        else:
            h.setUp()
        h.engine._galaxy_native_media_output_guard = True
        return h

    def new_window(h, label):
        w = h.engine.EngineWindow(Job("https://owned-pause.invalid/" + label, "1080p"))
        assert w._resume_store.path.is_relative_to(h.root)
        return w

    def file_sha(w):
        path = w._resume_store.path
        return hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else None

    def snapshot(h, w):
        bridge = w.bridge_status()
        records = w._resume_store.records()
        return {"running": bool(w.running), "queuePaused": bool(w.queue_paused),
                "holder": getattr(w, "_pause_queue_holder_id", ""),
                "active": str(bridge.get("activeJobId") or ""),
                "cancel": w.cancel_event.is_set(), "pause": w.pause_event.is_set(),
                "status": w.status_var.get(), "detail": w.detail_var.get(),
                "bridgeState": bridge.get("state"), "outputOutcome": bridge.get("outputOutcome"),
                "canResume": bridge.get("canResume"), "pauseError": bridge.get("pauseStorageError", ""),
                "readWarning": bridge.get("resumeStorageWarning", ""),
                "public": [{k: r.get(k) for k in ("id", "state", "progress", "recoveryStorageWarning")}
                           for r in bridge["resumeJobs"]],
                "durable": [{k: r.get(k) for k in ("id", "state", "progress", "resumeMode")}
                            for r in records],
                "rows": [{k: r.get(k) for k in ("jobId", "state", "recoveryLabel", "detail", "recoveryReadBlocked")}
                         for r in projected_rows(w, h.engine)],
                "fileSHA": file_sha(w)}

    def failing_writes(store, states, attempts):
        original = store._write_unlocked
        def injected(records):
            state = str(records[0].get("state")) if records else "remove"
            fault = "*" in states or state in states
            attempts.append((state, fault))
            if fault:
                raise OSError(errno.ENOSPC, "Owned synthetic recovery-store write failure")
            return original(records)
        return patch.object(store, "_write_unlocked", side_effect=injected)

    def recovery_row(snap, ident):
        return next((r for r in snap["rows"] if r["jobId"] == ident), None)

    def pause_admission_failure(name, *, fail_initial=False, prepaused=False):
        h = harness()
        try:
            w = new_window(h, name)
            attempts = []
            w.queue_paused = prepaused
            if fail_initial:
                with failing_writes(w._resume_store, {"running"}, attempts):
                    w.start_job()
            else:
                w.start_job()
            ident = w.bridge_status()["activeJobId"]
            w.percent_var.set(47.25)
            w._update_bridge(progress=47.25)
            before = snapshot(h, w)
            with failing_writes(w._resume_store, {"*"}, attempts):
                accepted = w.pause_active_job()
                after = snapshot(h, w)
            check(name+"_pause_rejected_no_signal", not accepted and after["running"] and not after["pause"] and not after["cancel"])
            check(name+"_queue_and_real_status_unchanged", all(before[k] == after[k] for k in
                  ("queuePaused", "holder", "status", "detail", "bridgeState", "active", "fileSHA")))
            check(name+"_fixed_error_no_fake_success", bool(after["pauseError"]) and "owned-pause.invalid" not in after["pauseError"]
                  and not after["canResume"])
            check(name+"_next_real_pause_succeeds", w.pause_active_job())
            w._run_job()
            paused = snapshot(h, w)
            check(name+"_same_original_recovery", recovery_row(paused, ident) is not None
                  and paused["bridgeState"] == "paused" and not paused["pauseError"])
            check(name+"_resume_original_id", w.resume_job(ident) and w.bridge_status()["activeJobId"] == ident)
            w.cancel()
            w._run_job()
            terminal = snapshot(h, w)
            check(name+"_explicit_cancel_cleans_original", not terminal["durable"] and not terminal["rows"])
            check(name+"_preexisting_queue_choice_preserved", terminal["queuePaused"] == prepaused)
            observations[name] = {"before": before, "rejected": after, "recovered": paused,
                                  "terminal": terminal, "writes": attempts}
        finally:
            h.tearDown()

    def prepare_final_failure(h, *, prepaused=False):
        w = new_window(h, "finalizer")
        w.queue_paused = prepaused
        assert w._resume_store.upsert({"id": "other-owned", "state": "paused",
                                      "payload": {"sourceUrl": "https://owned-pause.invalid/other"}})
        w.start_job()
        ident = w.bridge_status()["activeJobId"]
        w.percent_var.set(47.25)
        w.size_var.set("Owned progress")
        assert w.pause_active_job()
        assert w._resume_store.get(ident)["state"] == "pausing"
        return w, ident

    def terminal_write_failure(name, *, operation, prepaused=False):
        h = harness()
        try:
            w, ident = prepare_final_failure(h, prepaused=prepaused)
            raw_before = file_sha(w)
            attempts = []
            w._galaxy_worker_in_flight = True
            with failing_writes(w._resume_store, {"*"}, attempts):
                w._run_job()  # real outer policy, controlled base Cancelled
                while_owned = snapshot(h, w)
                check(name+"_no_resume_while_outer_slot_owned", not while_owned["canResume"]
                      and recovery_row(while_owned, ident) is None)
                w._galaxy_worker_in_flight = False
                degraded = snapshot(h, w)
                row = recovery_row(degraded, ident)
                check(name+"_raw_pausing_unchanged_but_same_id_actionable", degraded["fileSHA"] == raw_before
                      and any(r["id"] == ident and r["state"] == "pausing" for r in degraded["durable"])
                      and row is not None and row["state"] == "interrupted" and row["recoveryLabel"] == "重新开始")
                check(name+"_explicit_storage_warning_no_private_payload", "最终恢复状态未能保存" in row["detail"]
                      and any(r["id"] == ident and r["recoveryStorageWarning"] for r in degraded["public"])
                      and "owned-pause.invalid" not in str(degraded["public"]))
                check(name+"_other_durable_id_preserved", recovery_row(degraded, "other-owned") is not None)
                check(name+"_resume_and_discard_fail_closed_during_storage_fault",
                      not w.resume_job(ident) and not w.discard_resume_job(ident)
                      and w.queue_paused and recovery_row(snapshot(h, w), ident) is not None)
            if operation == "resume":
                check(name+"_explicit_resume_after_recovery_uses_same_id", w.resume_job(ident)
                      and w.bridge_status()["activeJobId"] == ident)
                w.cancel()
                w._run_job()
            else:
                check(name+"_discard_after_storage_recovery", w.discard_resume_job(ident))
            after = snapshot(h, w)
            check(name+"_only_original_id_removed", {r["id"] for r in after["durable"]} == {"other-owned"})
            check(name+"_restore_original_queue_preference", after["queuePaused"] == prepaused)
            observations[name] = {"whileOwned": while_owned, "degraded": degraded, "after": after, "writes": attempts}
        finally:
            h.tearDown()

    def restart_while_write_unavailable():
        name = "restart_unavailable"
        h = harness()
        try:
            w, ident = prepare_final_failure(h)
            with failing_writes(w._resume_store, {"*"}, []):
                w._run_job()
            prior = file_sha(w)
            with patch.object(policy.ResumeStateStore, "_write_unlocked",
                              side_effect=OSError(errno.ENOSPC, "Owned startup rewrite failure")):
                reopened = h.engine.EngineWindow(None)
                observed = snapshot(h, reopened)
                row = recovery_row(observed, ident)
                check(name+"_startup_survives_and_does_not_rewrite", row is not None
                      and row["state"] == "interrupted" and observed["fileSHA"] == prior
                      and any(r["id"] == ident and r["state"] == "pausing" for r in observed["durable"])
                      and any(r["id"] == ident and r["recoveryStorageWarning"] for r in observed["public"]))
            check(name+"_storage_recovers_explicit_resume", reopened.resume_job(ident)
                  and reopened.bridge_status()["activeJobId"] == ident)
            reopened.cancel(); reopened._run_job()
            observations[name] = observed
        finally:
            h.tearDown()

    def temporary_terminal_read_and_write_fault():
        h=harness();name="terminal_read_write_fault"
        try:
            w,ident=prepare_final_failure(h)
            store=w._resume_store;path=store.path;prior=file_sha(w)
            real_read=Path.read_text;failed_write=[False]
            def write_fault(_records):
                failed_write[0]=True
                raise OSError(errno.ENOSPC,"Owned terminal commit failure")
            def read_fault(target,*a,**kw):
                if target==path and failed_write[0]:
                    raise PermissionError(errno.EACCES,"Owned temporary terminal read error")
                return real_read(target,*a,**kw)
            with patch.object(store,"_write_unlocked",side_effect=write_fault),patch.object(Path,"read_text",read_fault):
                w._run_job()
                unavailable=snapshot(h,w)
                check(name+"_unconfirmed_never_claims_recoverable",failed_write[0] and
                      unavailable["bridgeState"]=="cancelled" and recovery_row(unavailable,ident) is None
                      and not unavailable["canResume"] and not unavailable["queuePaused"])
            recovered=snapshot(h,w);row=recovery_row(recovered,ident)
            check(name+"_original_proof_reappears_only_after_exact_read",recovered["fileSHA"]==prior
                  and row is not None and row["state"]=="interrupted"
                  and any(r["id"]==ident and r["state"]=="pausing" for r in recovered["durable"]))
            check(name+"_explicit_same_id_resume_after_recovered_read",w.resume_job(ident)
                  and w.bridge_status()["activeJobId"]==ident)
            w.cancel();w._run_job()
            observations[name]={"unavailable":unavailable,"recovered":recovered}
        finally:h.tearDown()

    def legacy_missing_time_stable_across_read():
        h=harness();name="legacy_missing_time"
        try:
            w=h.engine.EngineWindow(None);path=w._resume_store.path
            path.write_text(json.dumps({"jobs":[{"id":"legacy-owned","state":"pausing",
                "payload":{"sourceUrl":"https://owned-pause.invalid/legacy"}}]}),encoding="utf-8")
            prior=file_sha(w)
            with patch.object(policy.ResumeStateStore,"_write_unlocked",side_effect=OSError(errno.ENOSPC,"Owned rewrite failure")):
                with patch.object(policy,"_utc_now",return_value="2026-12-27T00:00:00Z"):
                    reopened=h.engine.EngineWindow(None)
                with patch.object(policy,"_utc_now",return_value="2026-12-27T00:00:02Z"):
                    after=snapshot(h,reopened)
            check(name+"_no_invented_timestamp_invalidates_proof",after["fileSHA"]==prior
                  and recovery_row(after,"legacy-owned") is not None
                  and any(r["id"]=="legacy-owned" and r["state"]=="pausing" for r in after["durable"]))
            observations[name]=after
        finally:h.tearDown()

    def terminal_race(title, outcome, *, before_pause=False):
        name = "race_" + title.lower().replace(" ", "_") + ("_before" if before_pause else "_during")
        h = harness(real_terminal=True)
        try:
            w = new_window(h, name)
            w.start_job()
            ident = w.bridge_status()["activeJobId"]
            go, entering, published = threading.Event(), threading.Event(), threading.Event()
            w._owned_release = threading.Event()
            w._owned_terminal = (title, outcome, go, entering, published if before_pause else None)
            errors = []
            def controlled_worker():
                try:w._run_job()
                except BaseException as exc:errors.append(repr(exc))
            thread = threading.Thread(target=controlled_worker)
            thread.start()
            try:
                if before_pause:
                    go.set()
                    assert published.wait(2)
                    accepted = w.pause_active_job()
                    check(name+"_terminal_already_selected_rejects_pause", not accepted and not w.cancel_event.is_set())
                    w._owned_release.set()
                else:
                    original = w._resume_store._write_unlocked
                    def interleave(records):
                        if records and records[0]["state"] == "pausing":
                            go.set()
                            assert entering.wait(2)
                        return original(records)
                    with patch.object(w._resume_store, "_write_unlocked", side_effect=interleave):
                        accepted = w.pause_active_job()
                thread.join(3)
                assert not thread.is_alive(), "owned worker deadlock"
            finally:
                go.set();w._owned_release.set();thread.join(3)
            final = snapshot(h, w)
            expected_state = "completed" if title == "Completed" else "failed"
            check(name+"_actual_production_terminal_mapping_preserved", not errors and final["status"] == title
                  and final["bridgeState"] == expected_state and final["outputOutcome"] == outcome)
            check(name+"_no_ghost_pause_record_or_hold", not any(r["id"] == ident for r in final["durable"])
                  and not final["queuePaused"] and not final["pause"])
            observations[name] = {"pauseAccepted": accepted, "final": final, "workerErrors": errors}
        finally:
            h.tearDown()

    def stale_progress_write():
        h = harness()
        name = "stale_progress_snapshot"
        try:
            w = new_window(h,name)
            w.start_job()
            ident = w.bridge_status()["activeJobId"]
            w._resume_last_persist_at = 0.0
            snapshot_taken,release = threading.Event(),threading.Event()
            original_record = policy._record_for_window
            errors=[]
            def delayed_record(window,engine,state):
                record=original_record(window,engine,state)
                if state=="running" and threading.current_thread() is thread:
                    snapshot_taken.set()
                    assert release.wait(3)
                return record
            def stale_worker():
                try:w._update_bridge(progress=12.5)
                except BaseException as exc:errors.append(repr(exc))
            thread=threading.Thread(target=stale_worker)
            with patch.object(policy,"_record_for_window",side_effect=delayed_record):
                thread.start()
                try:
                    assert snapshot_taken.wait(2)
                    w.percent_var.set(47.25)
                    assert w.pause_active_job()
                    committed=file_sha(w)
                    release.set();thread.join(3)
                    assert not thread.is_alive(),"owned progress deadlock"
                    record=w._resume_store.get(ident)
                    check(name+"_old_running_snapshot_cannot_overwrite_committed_pausing",
                          not errors and record and record["state"]=="pausing"
                          and file_sha(w)==committed and w.pause_event.is_set())
                finally:
                    release.set();thread.join(3)
            w._run_job()
            final=snapshot(h,w)
            check(name+"_normal_finalizer_same_id", recovery_row(final,ident) is not None
                  and any(r["id"]==ident and r["state"]=="paused" for r in final["durable"]))
            observations[name]={"errors":errors,"final":final}
        finally:
            h.tearDown()

    def inactive_running_and_terminal_cleanup():
        h = harness()
        name = "inactive_running_terminal_cleanup"
        try:
            w = new_window(h, name)
            source_url = "https://owned-pause.invalid/dormant"
            assert w._resume_store.upsert({"id":"inactive-running","state":"running","payload":{"sourceUrl":source_url}})
            before = snapshot(h, w)
            check(name+"_unrelated_stale_running_not_resumable_live", not before["canResume"]
                  and not before["rows"] and not w.resume_job("inactive-running"))
            w.start_job()
            ident = w.bridge_status()["activeJobId"]
            original = w._resume_store._write_unlocked
            def deny_remove(records):
                if not any(r["id"] == ident for r in records):raise OSError(errno.ENOSPC, "Owned remove failure")
                return original(records)
            with patch.object(w._resume_store,"_write_unlocked",side_effect=deny_remove):
                w._run_job()
            failed = snapshot(h, w)
            check(name+"_terminal_remove_failure_not_resurrected", failed["bridgeState"] == "completed"
                  and any(r["id"] == ident for r in failed["durable"])
                  and not any(r["id"] == ident for r in failed["public"]) and not w.resume_job(ident))
            w.retry_terminal_resume_cleanup()
            cleaned = snapshot(h,w)
            check(name+"_cleanup_only_exact_terminal_id", {r["id"] for r in cleaned["durable"]} == {"inactive-running"})
            observations[name] = {"before":before,"removeFailed":failed,"cleanup":cleaned}
        finally:
            h.tearDown()

    def read_failure_preserves_records():
        h = harness()
        name = "strict_read"
        try:
            w = new_window(h,name)
            assert w._resume_store.upsert({"id":"other-owned","state":"paused",
                                          "payload":{"sourceUrl":"https://owned-pause.invalid/other"}})
            w.start_job()
            path = w._resume_store.path
            raw = path.read_bytes()
            original_read = Path.read_text
            def broken(target,*a,**kw):
                if target == path:raise PermissionError(errno.EACCES,"Owned recovery read failure")
                return original_read(target,*a,**kw)
            with patch.object(Path,"read_text",broken):
                accepted = w.pause_active_job()
                status = w.bridge_status()
            check(name+"_unreadable_not_overwritten_or_cancelled", not accepted and w.running
                  and not w.cancel_event.is_set() and path.read_bytes()==raw and bool(status["resumeStorageWarning"]))
            valid=json.loads(raw)
            valid["jobs"].append({"id":"damaged","state":"paused","payload":None})
            corrupt=json.dumps(valid).encode()
            path.write_bytes(corrupt)
            # No active worker in this independent reopened view. A valid
            # row can still be displayed but mutation on an incomplete
            # read must not be advertised or even enter source admission.
            idle=h.engine.EngineWindow(None)
            partial=snapshot(h,idle)
            other=recovery_row(partial,"other-owned")
            check(name+"_partial_read_visible_but_actions_blocked", other is not None
                  and other["recoveryReadBlocked"] and not partial["canResume"] and bool(partial["readWarning"])
                  and not idle.resume_job("other-owned") and not idle.discard_resume_job("other-owned")
                  and path.read_bytes()==corrupt)
            for label,action in (("upsert",lambda:w._resume_store.upsert({"id":"new-owned","state":"paused",
                                                        "payload":{"sourceUrl":"https://owned-pause.invalid/new"}})),
                                 ("remove",lambda:w._resume_store.remove("other-owned"))):
                try:action();rejected=False
                except OSError:rejected=True
                check(name+"_cleaning_failure_preserves_"+label, rejected and path.read_bytes()==corrupt)
            w._resume_store.recover_after_restart()
            check(name+"_restart_conversion_does_not_overwrite_damaged_record",path.read_bytes()==corrupt)
            duplicates=json.loads(raw)
            duplicate=dict(next(r for r in duplicates["jobs"] if r["id"]=="other-owned"))
            duplicate["payload"]={"sourceUrl":"https://owned-pause.invalid/different-owned"}
            duplicates["jobs"].append(duplicate)
            ambiguous=json.dumps(duplicates).encode();path.write_bytes(ambiguous)
            rows=projected_rows(idle,h.engine)
            try:idle._resume_store.remove("other-owned");duplicate_rejected=False
            except OSError:duplicate_rejected=True
            check(name+"_duplicate_raw_id_is_ambiguous_and_not_mutated",duplicate_rejected
                  and not any(r["jobId"]=="other-owned" for r in rows) and path.read_bytes()==ambiguous)
            malformed=b'{"jobs":['
            path.write_bytes(malformed)
            try:w._resume_store.upsert({"id":"new-owned","state":"paused","payload":{"sourceUrl":"https://owned-pause.invalid/new"}}); rejected=False
            except OSError:rejected=True
            check(name+"_bad_json_fail_closed",rejected and path.read_bytes()==malformed)
            observations[name] = {"priorSHA":hashlib.sha256(raw).hexdigest(),"preservedOtherId":"other-owned",
                                  "readError":status["resumeStorageWarning"],"cleaningRejected":True}
        finally:
            h.tearDown()

    def exact_full_record_version():
        h=harness()
        name="same_second_record_change"
        try:
            w, ident=prepare_final_failure(h)
            with failing_writes(w._resume_store,{"*"},[]):
                w._run_job()
            raw=w._resume_store.records()
            changed=[dict(r) for r in raw]
            for r in changed:
                if r["id"]==ident:
                    r["payload"]=dict(r["payload"],sourceUrl="https://owned-pause.invalid/different")
            # A same-ID same-timestamp edit in the owned fixture must not
            # inherit an exact interrupted fallback authorization.
            w._resume_store._write_unlocked(changed)
            actual=snapshot(h,w)
            check(name+"_same_id_timestamp_different_payload_no_fallback",
                  recovery_row(actual,ident) is None and not w.resume_job(ident))
            observations[name] = actual
        finally:
            h.tearDown()

    def failed_explicit_resume_then_storage_fault():
        h=harness();name="failed_explicit_resume_after_running_commit"
        try:
            w,ident=prepare_final_failure(h)
            w._run_job()
            assert w._resume_store.get(ident)["state"]=="paused"
            w.fail_start=True
            original=w._resume_store._write_unlocked
            attempts=[]
            def fault(records):
                state=next((r["state"] for r in records if r["id"]==ident),"removed")
                fail=bool(attempts)
                attempts.append((state,fail))
                if fail:raise OSError(errno.ENOSPC,"Owned subsequent resume write failure")
                return original(records)
            with patch.object(w._resume_store,"_write_unlocked",side_effect=fault):
                accepted=w.resume_job(ident)
                failed=snapshot(h,w)
                check(name+"_actual_running_commit_then_failed_start", not accepted and not w.running
                      and attempts[0]==("running",False) and len(attempts)>1 and all(x[1] for x in attempts[1:]))
                row=recovery_row(failed,ident)
                check(name+"_durable_running_known_unstarted_interrupted",
                      any(r["id"]==ident and r["state"]=="running" for r in failed["durable"])
                      and row is not None and row["state"]=="interrupted" and "最终恢复状态未能保存" in row["detail"])
                check(name+"_same_hold_and_other_id",failed["holder"]==ident and failed["queuePaused"]
                      and recovery_row(failed,"other-owned") is not None)
            w.fail_start=False
            check(name+"_same_id_retry_after_storage_recovers",w.resume_job(ident)
                  and w.bridge_status()["activeJobId"]==ident)
            w.cancel();w._run_job()
            check(name+"_explicit_cancel_only_original_removed",
                  {r["id"] for r in w._resume_store.records()}=={"other-owned"})
            observations[name]={"writes":attempts,"failed":failed}
        finally:h.tearDown()

    def resume_record_changes_during_admission():
        h=harness()
        name="resume_same_id_changed_during_admission"
        try:
            w,ident=prepare_final_failure(h)
            with failing_writes(w._resume_store,{"*"},[]):
                w._run_job()
            before=snapshot(h,w)
            original_admission=h.engine.job_from_payload
            updated=[]
            def changed(payload):
                result=original_admission(payload)
                records=w._resume_store.records()
                for record in records:
                    if record["id"]==ident:
                        record["payload"]=dict(record["payload"],sourceUrl="https://owned-pause.invalid/other-version")
                w._resume_store._write_unlocked(records)
                updated.append(file_sha(w))
                return result
            with patch.object(h.engine,"job_from_payload",side_effect=changed):
                accepted=w.resume_job(ident)
            after=snapshot(h,w)
            check(name+"_changed_record_not_admitted_or_overwritten",
                  not accepted and not after["running"] and len(updated)==1 and after["fileSHA"]==updated[0]
                  and after["queuePaused"]==before["queuePaused"] and after["holder"]==before["holder"])
            observations[name]={"before":before,"after":after}
        finally:
            h.tearDown()

    def unknown_terminal_version_not_deleted():
        h=harness();name="unknown_terminal_version"
        try:
            w=new_window(h,name);w.start_job()
            ident=w.bridge_status()["activeJobId"];store=w._resume_store;path=store.path
            original_read=Path.read_text
            def broken(target,*a,**kw):
                if target==path:raise PermissionError(errno.EACCES,"Owned terminal read error")
                return original_read(target,*a,**kw)
            with patch.object(Path,"read_text",broken):
                w._run_job()
            raw=store.records()
            assert any(r["id"]==ident for r in raw)
            changed=[dict(r,payload={"sourceUrl":"https://owned-pause.invalid/different"}) if r["id"]==ident else r for r in raw]
            store._write_unlocked(changed);before=file_sha(w)
            w.retry_terminal_resume_cleanup()
            after=snapshot(h,w)
            check(name+"_no_automatic_delete_without_exact_prior_version",after["fileSHA"]==before
                  and any(r["id"]==ident for r in after["durable"])
                  and not any(r["id"]==ident for r in after["public"]))
            observations[name]=after
        finally:h.tearDown()

    def terminal_close_wait(*, accepted_pause=False):
        name="close_wait_accepted_pause" if accepted_pause else "close_wait_terminal"
        h=harness(real_terminal=not accepted_pause)
        try:
            w=new_window(h,name);w.start_job()
            go, entering, published = threading.Event(), threading.Event(), threading.Event()
            w._owned_release=threading.Event()
            thread=None;errors=[]
            if accepted_pause:
                assert w.pause_active_job()
            else:
                w._owned_terminal=("Completed","complete",go,entering,published)
                def worker():
                    try:w._run_job()
                    except BaseException as exc:errors.append(repr(exc))
                thread=threading.Thread(target=worker);thread.start()
                go.set();assert published.wait(2)
            w._galaxy_worker_in_flight=True
            callbacks=[];closed=[];clears=[]
            w.after=lambda _,fn,*a:callbacks.append(lambda:fn(*a))
            w.clear_queued_jobs=lambda:clears.append(True)
            w.cancel_button=SimpleNamespace(state=lambda *_:None)
            close=load_definition("entrypoint.py","_graceful_close_app",{
                "engine":SimpleNamespace(APP_NAME="Galaxy",EngineWindow=object),"media_worker_slot_busy":media_worker_slot_busy,
                "_IMAGE_JOB_LOCK":SimpleNamespace(locked=lambda:False),"media_cleanup_active":lambda _:False,
                "_original_image_parser_active":lambda _:False,"time":time,"ORIGINAL_IMAGE_PARSE_CLOSE_GRACE_SECONDS":5,
                "_original_close_app":lambda _:closed.append(True),"cancel_image_download_job":lambda:None,
                "cancel_active_media_cleanup":lambda _:None})
            try:
                before=snapshot(h,w);close(w);during=snapshot(h,w)
                check(name+"_close_waits_without_republishing_or_extra_cancel",not closed and bool(callbacks)
                      and all(before[k]==during[k] for k in ("bridgeState","status","detail","outputOutcome","cancel"))
                      and len(clears)==1)
            finally:
                if thread:
                    # Terminal history cleanup may fail only after close
                    # has already begun waiting. Restore storage before
                    # the actual idle close callback and recheck that it
                    # removes the exact known terminal record.
                    with failing_writes(w._resume_store,{"*"},[]):
                        w._owned_release.set();thread.join(3)
                        assert not thread.is_alive()
                    check(name+"_late_terminal_remove_failure_observed",bool(w._resume_store.records()))
                else:w._run_job()
                w._galaxy_worker_in_flight=False
            while callbacks:callbacks.pop(0)()
            final=snapshot(h,w)
            check(name+"_normal_close_only_after_release",closed==[True] and not errors
                  and final["bridgeState"]==("paused" if accepted_pause else "completed"))
            if not accepted_pause:
                check(name+"_late_exact_terminal_cleanup_retried_at_idle",not final["durable"])
            observations[name]={"before":before,"during":during,"after":final}
        finally:h.tearDown()

    def close_tray_bridge():
        h=harness()
        name="close_tray_bridge"
        try:
            w=new_window(h,name);w.start_job()
            w._quick_parse_token=threading.Event()
            w._quick_original_images_token=threading.Event()
            clears=[]; messages=[]; other_calls=[]
            w.clear_queued_jobs=lambda:clears.append("cleared")
            w.after=lambda _delay,fn,*a:fn(*a)
            reporter=SimpleNamespace(showwarning=lambda title,msg,**kw:messages.append(msg))
            fake_tk=SimpleNamespace(messagebox=reporter)
            close=load_definition("entrypoint.py","_graceful_close_app",{
                "engine":SimpleNamespace(APP_NAME="Galaxy",EngineWindow=object),"media_worker_slot_busy":media_worker_slot_busy,
                "_IMAGE_JOB_LOCK":SimpleNamespace(locked=lambda:False),
                "media_cleanup_active":lambda _w:False,
                "_original_image_parser_active":lambda _w:False,"time":time,
                "ORIGINAL_IMAGE_PARSE_CLOSE_GRACE_SECONDS":5,
                "_original_close_app":lambda _w:other_calls.append("closed"),
                "cancel_image_download_job":lambda:other_calls.append("image cancel"),
                "cancel_active_media_cleanup":lambda _w:other_calls.append("cleanup cancel")})
            tray=load_definition("desktop_tray.py","_pause_all_downloads",{})
            bridge=PauseResumeLocalBridge(status_provider=w.bridge_status,submit_job=lambda _:(True,"OK"),
                                          cancel_job=lambda:None,open_folder=lambda:None)
            before=snapshot(h,w)
            with failing_writes(w._resume_store,{"*"},[]), patch.dict(sys.modules,{"tkinter":fake_tk}):
                close(w)
                check(name+"_failed_close_preserves_other_work", not getattr(w,"_galaxy_close_pending",False)
                      and not w._quick_parse_token.is_set() and not w._quick_original_images_token.is_set()
                      and not clears and not other_calls and not w.cancel_event.is_set() and w.running
                      and len(messages)==1)
                ok,status,code,message=bridge._pause_result()
                check(name+"_bridge_rejects_fixed_message_no_202_or_private_path",
                      not ok and status==409 and code=="PAUSE_STATE_NOT_SAVED"
                      and "owned-pause.invalid" not in message and "Owned synthetic" not in message)
                check(name+"_tray_independent_waiting_pause_preserved", tray(w) and w.queue_paused
                      and w.running and not w.cancel_event.is_set() and len(messages)==2)
            observations[name] = {"before":before,"after":snapshot(h,w),"messages":messages,
                                  "bridge":[ok,status,code,message]}
        finally:
            h.tearDown()

    start=time.monotonic()
    with patch("socket.getaddrinfo",side_effect=no_network),patch("socket.create_connection",side_effect=no_network):
        pause_admission_failure("existing_running_save")
        pause_admission_failure("no_initial_save",fail_initial=True)
        pause_admission_failure("prepaused_queue",prepaused=True)
        terminal_write_failure("finalizer_resume",operation="resume")
        terminal_write_failure("finalizer_discard",operation="discard",prepaused=True)
        restart_while_write_unavailable()
        temporary_terminal_read_and_write_fault()
        legacy_missing_time_stable_across_read()
        for title,outcome in (("Completed","complete"),("Partial output","partial"),
                              ("Archive skipped","archive-skip"),("No output produced","no-output"),
                              ("Download failed","no-output")):
            terminal_race(title,outcome)
        terminal_race("Completed","complete",before_pause=True)
        stale_progress_write()
        inactive_running_and_terminal_cleanup()
        read_failure_preserves_records()
        exact_full_record_version()
        failed_explicit_resume_then_storage_fault()
        resume_record_changes_during_admission()
        unknown_terminal_version_not_deleted()
        terminal_close_wait()
        terminal_close_wait(accepted_pause=True)
        close_tray_bridge()
    check("zero_network",not network_calls)
    report={"sourceCommit":commit,"sourceTree":tree,"checks":checks,"observations":observations,
            "networkAttempts":network_calls,"elapsedMs":round((time.monotonic()-start)*1000,2),
            "passed":bool(checks) and all(checks.values())}
    (args.out/"report.json").write_text(json.dumps(report,ensure_ascii=False,indent=2))
    print(json.dumps({"passed":report["passed"],"checks":len(checks),
                      "failed":[k for k,v in checks.items() if not v],
                      "elapsedMs":report["elapsedMs"]},ensure_ascii=False))
    return 0 if report["passed"] else 1


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--source",type=Path,default=Path(__file__).resolve().parents[1])
    p.add_argument("--expect-commit")
    p.add_argument("--out",type=Path,required=True)
    raise SystemExit(run(p.parse_args()))
