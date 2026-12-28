"""R118 actual Task Center badge/queue-summary coherence with owned fixtures.

Runs a REAL Tk/X11 event loop and production waiting queue admission and
widgets. No real task executes and no external URL resolves/downloads:
the only URL-validation seam accepts the exact reserved .invalid fixtures.
History/resume use only a new temporary runtime. Provider/active snapshots
are controlled display fixtures, never claims of successful transfers.

Observes the FIRST completed UI event pump with matching live queue summary
and row IDs, before opening Task Center (which itself forces a badge count).
No artificial cache timestamp writes, no direct calls to its refresh helper.
The independent count oracle is fixture arithmetic AND the actual unfiltered
Task Center table/count text, not the production badge implementation.
"""
from __future__ import annotations

import argparse
from collections import Counter
from contextlib import ExitStack
import json
import os
from pathlib import Path
import re
import runpy
import subprocess
import sys
import tempfile
import threading
import time
import tkinter as tk
from tkinter import ttk
from types import SimpleNamespace
from unittest.mock import patch

from PIL import ImageGrab


def run(args):
    source = args.source.resolve()
    commit, tree = subprocess.check_output(
        ["git", "rev-parse", "HEAD", "HEAD^{tree}"], cwd=source, text=True
    ).splitlines()
    assert not args.expect_commit or commit == args.expect_commit, (commit, args.expect_commit)
    sys.path[:0] = [str(source / "scripts"), str(source / "local-engine")]
    args.out.mkdir(parents=True, exist_ok=False)
    from native_test_runtime import (
        isolated_runtime, task_center_model_values, TaskCenterProjectionGeometryMismatch,
    )

    report = dict(sourceCommit=commit, sourceTree=tree, geometry=args.geometry,
                  theme=args.theme, scale=args.scale, checks={}, events={},
                  stable={}, syncCost={}, errors=[], workerAttempts=[])
    checks, events, errors = report["checks"], report["events"], report["errors"]
    worker_attempts = report["workerAttempts"]
    totals, ids = Counter(), {}
    phase = ["empty"]
    started = time.monotonic()
    fixture_keys = "ABCDEFGHIJK"
    urls = {k: f"https://owned-r118.invalid/fixture-{k}" for k in fixture_keys}
    owned = set(urls.values())
    active_url = "https://owned-r118.invalid/current-fixture"
    owned.add(active_url)
    check = lambda label, result: checks.__setitem__(label, bool(result))

    def delta(before):
        return dict(totals - before)

    def ms():
        return round((time.monotonic() - started) * 1000, 1)

    with tempfile.TemporaryDirectory(prefix="r118-owned-count-") as td:
        runtime = Path(td) / "runtime"
        os.environ.update(isolated_runtime(runtime))
        from desktop_appearance import save_mode
        save_mode(args.theme)
        old_init = tk.Tk.__init__

        def scaled(widget, *a, **kw):
            old_init(widget, *a, **kw)
            widget.tk.call("tk", "scaling", args.scale)

        tk.Tk.__init__ = scaled
        import entrypoint, task_center, job_history
        from job_history import append_history, load_history
        from desktop_task_identity import begin_task_ui_run, invalidate_task_ui_run
        from workspace_policy import save_workspace_preferences
        from local_task_provider import (LocalTaskSnapshot, register_local_task_provider,
                                         unregister_local_task_provider)
        from aria2_transfer import Aria2TransferSnapshot, Aria2Progress
        from aria2_task_provider import register_aria2_session

        engine = entrypoint.engine
        helper = runpy.run_path(str(source / "scripts/test-native-media-cleanup-batch-ui.py"))
        descendants = helper["descendants"]
        fully_visible = helper["fully_visible"]
        pointer = helper["Pointer"]()

        def forbid_worker(*_args, **_kwargs):
            worker_attempts.append("unexpected real-worker/extractor call")
            raise AssertionError("This test must never execute a transfer")

        def validate_owned(url):
            if url not in owned:
                raise AssertionError("Unexpected non-fixture URL")
            return url

        # Existing history badge/Task Center code executes unmodified.
        # Install observation only, not fake count rows or fake timer ticks.
        actual_rows = task_center._task_rows
        actual_read_text = Path.read_text
        history_path = runtime / "state" / job_history.HISTORY_FILENAME
        resume_path = None

        def observed_rows(*a, **kw):
            totals["full_task_row_scans"] += 1
            return actual_rows(*a, **kw)

        def observed_read(path, *a, **kw):
            if path == history_path:
                totals["history_file_read_attempts"] += 1
            elif resume_path is not None and path == resume_path:
                totals["resume_file_read_attempts"] += 1
            return actual_read_text(path, *a, **kw)

        app = None
        try:
            with ExitStack() as stack:
                stack.enter_context(patch.object(engine, "_validated_source_url", side_effect=validate_owned))
                stack.enter_context(patch.object(engine, "YoutubeDL", side_effect=forbid_worker))
                stack.enter_context(patch.object(engine, "external_ytdlp_path", return_value=None))
                stack.enter_context(patch.object(engine.EngineWindow, "_run_job", forbid_worker))
                app = engine.EngineWindow(None)
                app.geometry(args.geometry + "+5+5")
                app.report_callback_exception = lambda *e: errors.append(repr(e[1]))
                app.tk.createcommand("bgerror", lambda s: errors.append(str(s)))
                resume_path = app._resume_store.path
                stack.enter_context(patch.object(task_center, "_task_rows", observed_rows))
                stack.enter_context(patch.object(Path, "read_text", observed_read))
                presentation = app._galaxy_transfer_presentation
                original_sync = presentation.sync_queue_status

                def cost_record():
                    return report["syncCost"].setdefault(phase[0], {
                        "presentationCalls": 0, "maxPresentationMs": 0.0,
                        "maxEventPumpMs": 0.0, "authoritativePresentationSamples": [],
                    })

                def observed_sync(*a, **kw):
                    totals["queue_presentation_syncs"] += 1
                    before_scan = totals["full_task_row_scans"]
                    before_reads = totals["history_file_read_attempts"]
                    t0 = time.perf_counter()
                    try:
                        return original_sync(*a, **kw)
                    finally:
                        elapsed = (time.perf_counter() - t0) * 1000
                        cost = cost_record()
                        cost["presentationCalls"] += 1
                        cost["maxPresentationMs"] = round(max(cost["maxPresentationMs"], elapsed), 2)
                        scans = totals["full_task_row_scans"] - before_scan
                        if scans:
                            cost["authoritativePresentationSamples"].append({
                                "atMs": ms(), "elapsedMs": round(elapsed, 2),
                                "scans": scans, "historyReads": totals["history_file_read_attempts"] - before_reads,
                            })

                stack.enter_context(patch.object(presentation, "sync_queue_status", observed_sync))
                badge = app._history_button
                provider_rows = []

                def provider_snapshot():
                    totals["owned_provider_snapshot_calls"] += 1
                    return tuple(provider_rows)

                register_local_task_provider("qa-r118-owned", label="Owned display provider",
                                             snapshot=provider_snapshot)
                stack.callback(unregister_local_task_provider, "qa-r118-owned")

                def pump():
                    t0 = time.perf_counter()
                    app.update()
                    elapsed = (time.perf_counter() - t0) * 1000
                    cost = cost_record()
                    cost["maxEventPumpMs"] = round(max(cost["maxEventPumpMs"], elapsed), 2)
                    return elapsed

                def settle(seconds=.08):
                    end = time.monotonic() + seconds
                    while time.monotonic() < end:
                        pump()
                        time.sleep(.006)

                def wait(predicate, seconds=7):
                    end = time.monotonic() + seconds
                    while time.monotonic() < end:
                        pump()
                        if predicate():
                            return True
                        time.sleep(.006)
                    return False

                def shot(name):
                    app.update_idletasks()
                    ImageGrab.grab(xdisplay=os.environ["DISPLAY"]).save(args.out / (name + ".png"))

                def rect(widget):
                    return [widget.winfo_rootx(), widget.winfo_rooty(), widget.winfo_width(), widget.winfo_height()]

                def canvas_for(widget):
                    parent = widget.master
                    while parent is not None:
                        if isinstance(parent, tk.Canvas):
                            return parent
                        parent = parent.master
                    return None

                def safe_wheel_target(canvas):
                    # Do not wheel blindly over the centre: on a compact
                    # scroll surface the current centre can be a Combobox,
                    # which correctly consumes wheel input itself. Use
                    # actual X window hit-testing to choose a noninteractive
                    # padding/label in this exact scroll surface instead.
                    x, y, w, h = rect(canvas)
                    safe_types = (tk.Frame, tk.Label, ttk.Frame, ttk.Label)
                    horizontal = [3, 6, 9, 12, w-4, w-8, w-12, w//2]
                    vertical = [h//2, h//4, 3*h//4, 4, h-5]
                    for dx in horizontal:
                        for dy in vertical:
                            if not 0 < dx < w-1 or not 0 < dy < h-1:
                                continue
                            px, py = x+dx, y+dy
                            hit = app.winfo_containing(px, py)
                            if not isinstance(hit, safe_types):
                                continue
                            owner = hit
                            while owner is not None and owner is not canvas:
                                owner = owner.master
                            if owner is canvas:
                                return px, py, hit
                    return None

                def reach(widget, *, scroll_trace=None):
                    canvas = canvas_for(widget)
                    if canvas is not None:
                        # Explicit initial fixture anchor only. Every actual
                        # downward navigation step below is real XTest input.
                        canvas.yview_moveto(0)
                        settle(.05)
                    for _ in range(85):
                        if fully_visible(widget, app):
                            return True
                        if canvas is None:
                            break
                        target = safe_wheel_target(canvas)
                        if target is None:
                            if scroll_trace is not None:
                                scroll_trace.append({"reason": "no-safe-noninteractive-wheel-target"})
                            break
                        px, py, hit = target
                        before = canvas.yview()
                        hit_class, hit_path = hit.winfo_class(), str(hit)
                        pointer.xtst.XTestFakeMotionEvent(pointer.d, -1, px, py, 0)
                        pointer.xtst.XTestFakeButtonEvent(pointer.d, 5, 1, 0)
                        pointer.xtst.XTestFakeButtonEvent(pointer.d, 5, 0, 0)
                        pointer.x11.XSync(pointer.d, 0)
                        settle(.035)
                        after = canvas.yview()
                        if scroll_trace is not None:
                            scroll_trace.append({"point": [px, py], "hitClass": hit_class,
                                                 "hitPath": hit_path, "before": list(before),
                                                 "after": list(after)})
                        if after == before:
                            break
                    return False

                def combobox_snapshot():
                    return {str(w): str(w.get()) for w in descendants(app)
                            if isinstance(w, ttk.Combobox) and w.winfo_exists()}

                def row(key):
                    job_id = ids[key]
                    return next((w for w in app._queue_panel.winfo_children()
                                 if getattr(w, "_galaxy_queue_job_id", None) == job_id), None)

                def waiting_ids():
                    with app._queue_lock:
                        return tuple(q.job_id for q in app.pending_jobs)

                def painted_ids():
                    return tuple(getattr(w, "_galaxy_queue_job_id") for w in app._queue_panel.winfo_children()
                                 if getattr(w, "_galaxy_queue_job_id", None) and w.winfo_ismapped())

                def badge_text():
                    return str(badge.cget("text"))

                def summary_text():
                    return app._queue_count_var.get()

                def expected_summary(queued, active=0):
                    return f"当前 {active} · 等待 {queued} · 已暂停"

                def matches_queue(keys, active=0):
                    want = tuple(ids[k] for k in keys)
                    return (waiting_ids() == want and painted_ids() == want[:8]
                            and summary_text() == expected_summary(len(keys), active)
                            and (str(app._queue_clear_button.cget("state")) != "disabled") == bool(keys))

                def badge_visible():
                    return (fully_visible(badge, app) and badge.winfo_width() >= badge.winfo_reqwidth()
                            and badge.winfo_height() >= max(44, badge.winfo_reqheight()))

                def observe_transition(name, keys, nonqueue=0, active=0, after_sync=None):
                    """No forced refresh between mutation and first painted sample."""
                    expected = f"任务 {len(keys) + nonqueue}"
                    assert wait(lambda: matches_queue(keys, active) and (
                        after_sync is None or totals["queue_presentation_syncs"] > after_sync
                    )), (name, waiting_ids(), painted_ids(), summary_text())
                    painted_time = time.monotonic()
                    first = badge_text()
                    # All geometry and labels sampled AFTER the event pump.
                    # Capture even RED before opening any dialog.
                    first_data = {"ms": ms(), "firstBadge": first, "expectedBadge": expected,
                                  "summary": summary_text(), "waitingIds": list(waiting_ids()),
                                  "paintedIds": list(painted_ids()), "rect": rect(badge),
                                  "badgeVisible": badge_visible()}
                    check(name + "_same_painted_frame_count", first == expected)
                    check(name + "_summary_list_clear_coherent", matches_queue(keys, active))
                    # The badge's rail header is intentionally reachable at
                    # the top anchor; never scroll the selected remove target
                    # back until its first-frame text has been observed.
                    capture_start = time.monotonic()
                    shot(name + "-first-painted")
                    first_data["captureMs"] = round((time.monotonic()-capture_start)*1000, 1)
                    deadline = painted_time + 7.2
                    while badge_text() != expected and time.monotonic() < deadline:
                        pump()
                        time.sleep(.010)
                    first_data.update(caughtUp=badge_text() == expected, finalBadge=badge_text(),
                                      staleObservedMs=round((time.monotonic()-painted_time)*1000, 1)
                                      if first != expected else 0.0)
                    events[name] = first_data
                    check(name + "_eventual_authoritative_count", first_data["caughtUp"])
                    assert reach(badge)
                    check(name + "_badge_text_hit_no_clip", badge_visible())
                    if first != expected:
                        shot(name + "-eventual-count")
                    return first_data

                def submit(key):
                    replies, thread_errors = [], []

                    def worker():
                        try:
                            replies.append(app.submit_bridge_job({
                                "sourceUrl": urls[key], "displayTitle": "Owned waiter " + key,
                                "includeAudio": False, "browser": "none",
                            }))
                        except BaseException as exc:
                            thread_errors.append(repr(exc))

                    thread = threading.Thread(target=worker)
                    thread.start()
                    assert wait(lambda: replies or thread_errors), "queue handoff timed out"
                    thread.join(1)
                    assert not thread.is_alive() and not thread_errors, thread_errors
                    assert replies[0].accepted and replies[0].code == "QUEUED", replies[0]
                    # Query production scheduler directly; no test-induced
                    # bridge_status calls adding resume reads to I/O interval.
                    with app._queue_lock:
                        item = app.pending_jobs[-1]
                        assert item.label == "Owned waiter " + key
                        ids[key] = item.job_id
                    check("admit_" + key + "_real_queue_id", bool(ids[key]) and len(set(ids.values())) == len(ids))

                def task_center_actual(name, expected_count, expected_titles=None, absent_titles=()):
                    # This is also an unmodified intentional forced refresh;
                    # it provides a deterministic fresh-cache anchor before
                    # the next queue mutation, not a fabricated expiry time.
                    assert reach(badge)
                    pointer.click(badge)
                    assert wait(lambda: getattr(app, "_task_center_window", None) is not None)
                    dialog = app._task_center_window
                    table = next(w for w in descendants(dialog) if isinstance(w, ttk.Treeview))
                    combo = next(w for w in descendants(dialog) if isinstance(w, ttk.Combobox))
                    assert combo.get() == "全部", combo.get()
                    settle(.07)
                    started_projection = time.monotonic()
                    deadline = started_projection + 2.0

                    def count_snapshot():
                        # No event pumping or product refresh. Counts and
                        # canonical identity must already be correct on the
                        # original sampled frame, not after repaint settles.
                        assert combo.get() == "全部", combo.get()
                        iids = tuple(table.get_children())
                        assert len(iids) == len(set(iids)), iids
                        rows = []
                        for iid in iids:
                            raw = dialog._task_center_row_values(iid)
                            assert raw is not None and table.exists(iid), iid
                            raw = tuple(map(str, raw))
                            shown = tuple(map(str, table.item(iid, "values")))
                            assert len(raw) == len(shown) == 6, (iid, raw, shown)
                            assert all(shown[i] == raw[i] for i in (0, 2, 3)), (iid, raw, shown)
                            rows.append(raw)
                        count_label = []
                        for w in descendants(dialog):
                            if not isinstance(w, tk.Label):
                                continue
                            var = str(w.cget("textvariable"))
                            value = str(dialog.getvar(var)) if var else str(w.cget("text"))
                            if re.fullmatch(r"\d+ / \d+ 项", value):
                                count_label.append(value)
                        return iids, tuple(rows), count_label, badge_text()

                    initial = count_snapshot()
                    iids, rows, count_label, sampled_badge = initial
                    expected_label = f"{expected_count} / {expected_count} 项"
                    check(name + "_actual_all_row_count", len(rows) == expected_count)
                    check(name + "_actual_count_label", count_label == [expected_label])
                    check(name + "_badge_matches_unfiltered_table", sampled_badge == f"任务 {len(rows)}")
                    titles = [r[4] for r in rows]
                    if absent_titles:
                        check(name + "_removed_fixture_titles_absent", all(t not in titles for t in absent_titles))
                    if expected_titles is not None:
                        check(name + "_expected_fixture_titles_unique", all(titles.count(t) == 1 for t in expected_titles))
                    events[name] = dict(actualCount=len(rows), displayedCount=count_label, badge=sampled_badge,
                                        states=dict(Counter(r[0] for r in rows)),
                                        ownedWaiterTitles=[r[4] for r in rows if r[4].startswith("Owned waiter ")])
                    # A failed first-frame count/identity check cannot be
                    # rescued by waiting for the decorative projection.
                    assert all(result for key, result in checks.items() if key.startswith(name + "_")), events[name]

                    audit = events[name]["projectionAudit"] = {
                        "deadlineSeconds": 2.0, "rows": len(iids), "passes": 0,
                        "firstPending": None, "lastPending": None, "allRowsMeasured": 0,
                    }
                    while True:
                        audit["passes"] += 1
                        assert count_snapshot() == initial, (name, "count or canonical row changed during projection")
                        assert table.winfo_viewable() and table.winfo_height() > 0
                        # Real native viewport intersection, including
                        # partial rows corroborated by each pixel's hit row.
                        boxes = {iid: tuple(table.bbox(iid)) for iid in iids}
                        visible = {iid for iid, box in boxes.items()
                                   if box and box[1] < table.winfo_height() and box[1] + box[3] > 0}
                        visible.update(table.identify_row(y) for y in range(table.winfo_height()))
                        visible.discard("")
                        assert bool(visible) == bool(iids) and visible <= set(iids), (name, visible)
                        if audit["passes"] == 1:
                            audit["firstVisible"] = {iid: boxes[iid] for iid in iids if iid in visible}
                        for iid in iids:
                            if iid in visible:
                                task_center_model_values(table, iid)

                        # Only a measured mismatch of an exact original or
                        # honest ellipsis on a genuinely offscreen row is
                        # eligible for the normal asynchronous repaint wait.
                        pending = []
                        for iid in iids:
                            if iid in visible:
                                continue
                            try:
                                task_center_model_values(table, iid)
                            except TaskCenterProjectionGeometryMismatch as exc:
                                pending.append((iid, str(exc)))
                        if pending:
                            first_iid, first_error = pending[0]
                            detail = {"iid": first_iid, "bbox": boxes[first_iid],
                                      "elapsedSeconds": time.monotonic() - started_projection,
                                      "count": len(pending), "error": first_error}
                            if audit["firstPending"] is None:
                                audit["firstPending"] = detail
                            audit["lastPending"] = detail
                        assert time.monotonic() <= deadline, (name, "projection timeout", audit)
                        assert not errors, errors
                        if not pending:
                            # The original strict actual-widget helper still
                            # checks every row and every field, atomically,
                            # with no event pump in between measurements.
                            final_rows = tuple(task_center_model_values(table, iid) for iid in iids)
                            assert final_rows == rows and count_snapshot() == initial, (name, "row identity changed")
                            audit["allRowsMeasured"] = len(final_rows)
                            audit["elapsedSeconds"] = time.monotonic() - started_projection
                            assert time.monotonic() <= deadline, (name, "projection audit timeout", audit)
                            break
                        pump()
                        time.sleep(.006)
                    shot(name + "-actual-task-center")
                    # Xvfb without a window manager cannot click an OS title
                    # bar close button. Invoke the registered WM close
                    # protocol, not a private product count or dispose API.
                    dialog.tk.call(dialog.protocol("WM_DELETE_WINDOW"))
                    assert wait(lambda: getattr(app, "_task_center_window", None) is None)
                    app.focus_force()
                    settle(.05)

                def real_remove(key):
                    target = row(key)._galaxy_queue_action_buttons["remove"]
                    assert reach(target), (key, rect(target))
                    assert str(target.cget("state")) != "disabled"
                    pointer.click(target)
                    assert wait(lambda: ids[key] not in waiting_ids())

                def real_clear():
                    button = app._queue_clear_button
                    assert reach(button) and str(button.cget("state")) != "disabled"
                    pointer.click(button)
                    assert wait(lambda: not waiting_ids())

                def same_count_real_reorder():
                    # Between two natural authoritative anchors (far inside
                    # five seconds), a real reorder is not a count change.
                    # A count-only refresh must not unnecessarily walk the
                    # 300 history records or call provider snapshots.
                    target = row("H")._galaxy_queue_action_buttons["up"]
                    assert reach(target)
                    before = totals.copy()
                    pointer.click(target)
                    assert wait(lambda: matches_queue("HGIJK"))
                    check("reorder_same_count_badge_unchanged", badge_text() == "任务 308")
                    assert reach(row("H")._galaxy_queue_action_buttons["down"])
                    pointer.click(row("H")._galaxy_queue_action_buttons["down"])
                    assert wait(lambda: matches_queue("GHIJK"))
                    counts = delta(before)
                    events["pure-reorder"] = {"calls": counts, "badge": badge_text(),
                                               "waitingIds": list(waiting_ids())}
                    check("pure_reorder_does_not_scan_history_or_providers",
                          counts.get("full_task_row_scans", 0) == 0
                          and counts.get("history_file_read_attempts", 0) == 0
                          and counts.get("owned_provider_snapshot_calls", 0) == 0
                          and counts.get("matching_provider_snapshot_calls", 0) == 0)
                    shot("13b-pure-reorder-no-badge-recount")

                def stable_measure(name, expected_text):
                    first = totals.copy()
                    samples = []
                    max_pump = 0.0
                    t0 = time.monotonic()
                    early = None
                    while time.monotonic() - t0 < 6.25:
                        max_pump = max(max_pump, pump())
                        if badge_text() != expected_text or summary_text() != expected_summary(0):
                            samples.append((ms(), badge_text(), summary_text()))
                        if early is None and time.monotonic()-t0 >= 2:
                            early = delta(first)
                        time.sleep(.010)
                    last = delta(first)
                    obj = report["stable"][name] = {
                        "seconds": round(time.monotonic()-t0, 3),
                        "early2sCalls": early, "allCalls": last, "mismatches": samples,
                        "maxObservedEventPumpMs": round(max_pump, 2),
                    }
                    # Baseline normal five-second authoritative polling is
                    # preserved. Bound actual work deterministically rather
                    # than asserting wall-clock latency on shared CI. A
                    # 180ms unconditional full refresh violates these bounds.
                    check(name + "_stable_hits_real_ui_timers", last.get("queue_presentation_syncs", 0) >= 12)
                    check(name + "_stable_no_extra_full_scan_per_tick", last.get("full_task_row_scans", 0) <= 2
                          and last.get("history_file_read_attempts", 0) <= 4
                          and last.get("owned_provider_snapshot_calls", 0) <= 2
                          and last.get("matching_provider_snapshot_calls", 0) <= 2)
                    check(name + "_stable_no_badge_flicker_or_queue_change", not samples)
                    shot(name + "-stable")
                    return obj

                def nonqueue_eventual(name, expected_count, max_seconds=7.2):
                    # Background history/resume/provider changes must still
                    # eventually be represented even while waiting count is
                    # unchanged. Do not force refresh or open dialog first.
                    t0 = time.monotonic()
                    desired = f"任务 {expected_count}"
                    ok = wait(lambda: badge_text() == desired, max_seconds)
                    check(name + "_nonqueue_changes_eventually_visible", ok)
                    events[name] = dict(expected=desired, actual=badge_text(),
                                        latencyMs=round((time.monotonic()-t0)*1000, 1))
                    shot(name + "-eventual-nonqueue")

                def exception_and_terminal_finalizer():
                    # Controlled current-slot snapshots, no admitted worker.
                    # The real native presenter and Tk widgets execute; one
                    # existing history hook boundary raises intentionally.
                    toggle = app._compact_workbench_switch
                    compact = toggle.winfo_viewable()
                    if compact:
                        assert app._compact_workbench_queue.winfo_viewable() and reach(toggle)
                        pointer.click(toggle)
                        assert wait(lambda: not app._compact_workbench_queue.winfo_viewable())
                    app.job = engine.job_from_payload({
                        "sourceUrl": active_url, "includeAudio": False, "browser": "none"
                    })
                    app.running = True
                    app._galaxy_worker_in_flight = True
                    run = begin_task_ui_run(app, app.job)
                    assert run is not None
                    datum = dict(state="downloading", busy=True, progress=37.5, progressScope="file",
                                 progressDeterminate=True, speed="24.4 KB/s", eta="25s", downloaded="1.2 MB")
                    hook_calls = []
                    actual_hooks = task_center.extras.run_history_button_hooks

                    def one_failure(*a, **kw):
                        hook_calls.append(ms())
                        if len(hook_calls) == 1:
                            raise RuntimeError("Owned one-shot badge refresh failure")
                        return actual_hooks(*a, **kw)

                    with patch.object(task_center.extras, "run_history_button_hooks", one_failure):
                        # Trigger precisely one real presenter update at
                        # this fault boundary, then return to ordinary Tk
                        # timers. No simulated progress is called a real
                        # transfer; only UI behavior is being exercised.
                        app._update_bridge(**datum)
                        with app._state_lock:
                            snapshot = dict(app._bridge_snapshot)
                        raised = None
                        try:
                            presentation.update(snapshot)
                        except Exception as exc:
                            raised = repr(exc)
                        check("badge_fault_one_trigger_old_label_preserved",
                              len(hook_calls) == 1 and badge_text() == "任务 0")
                        metric_values = {k: v.get() for k, _cell, v, _label in presentation.cells}
                        check("badge_fault_does_not_interrupt_actual_progress_presenter",
                              raised is None and abs(presentation.progress_value.get()-37.5) < .01
                              and presentation.progress.winfo_manager() == "pack"
                              and presentation.metrics.winfo_manager() == "pack"
                              and metric_values == {k: datum[k] for k in ("speed", "eta", "downloaded")})
                        app._update_bridge(progress=57.0, speed="30.0 KB/s", eta="18s", downloaded="1.8 MB")
                        before = totals.copy()
                        settle(1.2)
                        counts = delta(before)
                        check("badge_fault_unchanged_ticks_do_not_retry_storm",
                              len(hook_calls) == 1 and counts.get("queue_presentation_syncs", 0) >= 4
                              and counts.get("full_task_row_scans", 0) == 0
                              and counts.get("history_file_read_attempts", 0) == 0)
                        check("badge_fault_subsequent_real_tick_updates_metrics",
                              abs(presentation.progress_value.get()-57.0) < .01
                              and {k: v.get() for k, _c, v, _l in presentation.cells} ==
                              {"speed": "30.0 KB/s", "eta": "18s", "downloaded": "1.8 MB"})
                        # Position the actual visible metrics without
                        # changing any status or badge values.
                        scroll_trace = []
                        combo_before = combobox_snapshot()
                        browser_before = app._quick_browser_var.get()
                        check("badge_fault_visible_real_progress_control",
                              reach(presentation.progress_label, scroll_trace=scroll_trace))
                        combo_after = combobox_snapshot()
                        browser_after = app._quick_browser_var.get()
                        check("badge_fault_real_scroll_keeps_all_combobox_values",
                              combo_before == combo_after and browser_before == browser_after
                              and all(step.get("hitClass") in {"Frame", "Label", "TFrame", "TLabel"}
                                      for step in scroll_trace))
                        shot("09b-one-shot-badge-fault-metrics")
                        retry_ok = wait(lambda: badge_text() == "任务 1", 7.2)
                        check("badge_fault_old_five_second_retry_works", retry_ok and len(hook_calls) == 2)
                        events["badge-fault"] = {"hookCallMs": hook_calls[:], "firstExceptionEscaped": raised,
                                                 "unchangedCalls": counts, "recoveredBadge": badge_text(),
                                                 "continuedProgress": presentation.progress_value.get(),
                                                 "progressGeometry": rect(presentation.progress_label),
                                                 "scrollTrace": scroll_trace, "comboboxBefore": combo_before,
                                                 "comboboxAfter": combo_after, "browserBefore": browser_before,
                                                 "browserAfter": browser_after}
                    if compact:
                        assert reach(toggle)
                        pointer.click(toggle)
                        assert wait(lambda: app._compact_workbench_queue.winfo_viewable())
                    task_center_actual("09c-actual-current-before-finalizer", 1)
                    # The actual base engine marks running false before
                    # terminal history/resume wrappers have completed.
                    # Hold the slot as the real outer engine would. First
                    # observe the genuine intermediate, unpersisted total.
                    app.running = False
                    app._update_bridge(state="failed", busy=False)
                    assert app._galaxy_worker_in_flight and not load_history(engine)
                    observe_transition("09d-running-ended-slot-owned", "", 0)
                    task_center_actual("09e-terminal-before-save", 0)
                    # Commit real owned history via production API and then
                    # execute the real slot release (queue remains paused).
                    # No change to waiting or running count; the ownership
                    # transition alone invalidates the authoritative total.
                    first_sync = totals["queue_presentation_syncs"]
                    committed = append_history(engine, {"id": "r118-terminal-finalizer",
                        "state": "failed", "label": "Owned terminal fixture", "finishedAt": "2026-12-27T09:00:00Z"})
                    assert committed and committed["id"] == "r118-terminal-finalizer"
                    app._release_media_worker_slot()
                    assert not app._galaxy_worker_in_flight and not app.running and not waiting_ids()
                    observe_transition("09f-history-committed-slot-released", "", 1, after_sync=first_sync)
                    task_center_actual("09g-terminal-after-save", 1, ["Owned terminal fixture"])
                    invalidate_task_ui_run(app, run)
                    app.job = None

                def seed_history_and_resumes():
                    # 300 legal history records, not 300 real transfers.
                    # The product serializer receives the entire synthetic
                    # fixture once; all subsequent reads use normal cleanup
                    # and historyLimit=300 (no O(n²) append fixture setup).
                    prefs = save_workspace_preferences(engine, {"historyLimit": 300})
                    assert prefs["historyLimit"] == 300
                    class OwnedAriaTerminal:
                        options = SimpleNamespace(source="https://owned-r118.invalid/dormant-provider",
                                                  file_name="Owned matching live provider")
                        def snapshot(self):
                            totals["matching_provider_snapshot_calls"] += 1
                            return Aria2TransferSnapshot("failed", 1, 1, Aria2Progress(0, "", "", 0), runtime)
                    aria_id = register_aria2_session(OwnedAriaTerminal(), title="Owned matching live provider")
                    base = [{
                        "id": f"r118-history-{i:03d}", "state": ("failed" if i % 3 == 0 else "completed"),
                        "label": f"Owned historical record {i:03d}", "finishedAt": "2026-12-27T08:00:00Z",
                    } for i in range(299)]
                    job_history._write_history(engine, base)
                    assert append_history(engine, {"providerId": "aria2", "id": aria_id, "state": "failed",
                                                   "videoQuality": "HTTP", "finishedAt": "2026-12-27T08:00:00Z"})
                    pre = totals["history_file_read_attempts"]
                    saved = load_history(engine)
                    check("history_io_spy_observes_real_isolated_read", totals["history_file_read_attempts"] == pre + 1)
                    assert len(saved) == 300 and len({x["id"] for x in saved}) == 300
                    assert any(x["id"] == aria_id for x in saved)
                    for key, state in (("R1", "paused"), ("R2", "interrupted")):
                        assert app._resume_store.upsert({
                            "id": "r118-" + key, "state": state, "label": "Owned recovery " + key,
                            "progress": 17, "videoQuality": "best", "resumeMode": "restart",
                            "payload": {"sourceUrl": "https://owned-r118.invalid/dormant-" + key},
                        })
                    assert len(app.get_resume_jobs()) == 2
                    provider_rows.append(LocalTaskSnapshot("r118-extra", "active", "Owned extra provider", "QA"))
                    # 299 ordinary + 1 persisted/live deduplicated provider
                    # + 2 recoverable + 1 additional live provider = 303.
                    return 303

                original_browser_choice = app._quick_browser_var.get()

                def run_scenario():
                    settle(.35)
                    toggle = app._compact_workbench_switch
                    if toggle.winfo_viewable() and not app._compact_workbench_queue.winfo_viewable():
                        assert reach(toggle)
                        pointer.click(toggle)
                        assert wait(lambda: app._compact_workbench_queue.winfo_viewable())
                    assert app._compact_workbench_queue.winfo_viewable()
                    assert reach(app._queue_pause_button)
                    pointer.click(app._queue_pause_button)
                    assert wait(lambda: app.queue_paused)
                    # Empty paused queue exact baseline. No worker admitted.
                    assert wait(lambda: matches_queue(""))
                    task_center_actual("00-empty", 0)
                    submit("A")
                    observe_transition("01-zero-to-one", "A")
                    task_center_actual("02-one", 1, ["Owned waiter A"])
                    # Burst uses normal admission; only the final frame must
                    # contain all six exact queue IDs. No test-created queue.
                    for key in "BCDEF":
                        submit(key)
                    observe_transition("03-one-to-six", "ABCDEF")
                    task_center_actual("04-six", 6, ["Owned waiter " + k for k in "ABCDEF"])
                    real_remove("A")
                    observe_transition("05-remove-exact-A", "BCDEF")
                    task_center_actual("06-five", 5, ["Owned waiter " + k for k in "BCDEF"])
                    real_clear()
                    observe_transition("07-clear-all", "")
                    task_center_actual("08-cleared", 0)
                    stable_measure("09-stable-empty", "任务 0")
                    exception_and_terminal_finalizer()

                    nonqueue = seed_history_and_resumes()
                    phase[0] = "mixed300"
                    nonqueue_eventual("10-history-resume-provider-arrivals", nonqueue)
                    task_center_actual("11-mixed-base", nonqueue, [
                        "Owned historical record 000", "Owned historical record 298",
                        "Owned recovery R1", "Owned recovery R2",
                        "Owned matching live provider", "Owned extra provider"])
                    for key in "GHIJK":
                        submit(key)
                    observe_transition("12-mixed-plus-five-waiting", "GHIJK", nonqueue)
                    task_center_actual("13-mixed-all", nonqueue+5, ["Owned waiter G", "Owned recovery R1"])
                    same_count_real_reorder()
                    task_center_actual("13c-reorder-restored", nonqueue+5)
                    real_remove("G")
                    observe_transition("14-mixed-remove-exact-G", "HIJK", nonqueue)
                    task_center_actual("15-mixed-after-remove", nonqueue+4)
                    real_clear()
                    observe_transition("16-mixed-clear-waiting-only", "", nonqueue)
                    task_center_actual("17-mixed-preserved", nonqueue)
                    stable_measure("18-stable-300-history", f"任务 {nonqueue}")
                    # Persisted/live provider dedupe and history/resume
                    # remain correct when a nonqueue record changes later.
                    assert app._resume_store.remove("r118-R1")
                    provider_rows.append(LocalTaskSnapshot("r118-new", "paused", "Owned newer provider", "QA"))
                    # Replace one resume with one provider, preserving total;
                    # actual table must show new identity, not old cached rows.
                    task_center_actual("19-same-total-different-identity", nonqueue, ["Owned newer provider", "Owned recovery R2"], ["Owned recovery R1"])
                    assert app._resume_store.remove("r118-R2")
                    nonqueue_eventual("20-nonqueue-removal", nonqueue-1)
                    task_center_actual("21-final-mixed", nonqueue-1, ["Owned matching live provider", "Owned newer provider"], ["Owned recovery R1", "Owned recovery R2"])

                    # Controlled current slot snapshot only: no actual job
                    # start/thread/network. Preserve production active-row
                    # computation and bridge status presenter.
                    app.job = engine.job_from_payload({"sourceUrl": active_url, "includeAudio": False, "browser": "none"})
                    app.running = True
                    prior_run = begin_task_ui_run(app, app.job)
                    assert prior_run is not None
                    app._update_bridge(state="downloading", busy=True)
                    observe_transition("22-controlled-active-enters", "", nonqueue, active=1)
                    task_center_actual("23-controlled-active", nonqueue)

                    # A same-object fresh admitted UI run is still a new
                    # volatile identity. Model a simultaneous recovery
                    # arrival without starting real workers. The aggregate
                    # local current/waiting counts remain 1/0, but total
                    # must account for the new independently persisted row.
                    first_sync = totals["queue_presentation_syncs"]
                    assert app._resume_store.upsert({
                        "id": "r118-R3", "state": "paused", "label": "Owned recovery R3",
                        "progress": 25, "videoQuality": "best", "resumeMode": "restart",
                        "payload": {"sourceUrl": "https://owned-r118.invalid/dormant-R3"},
                    })
                    new_run = begin_task_ui_run(app, app.job)
                    assert new_run is not None and new_run.token is not prior_run.token
                    observe_transition("23b-same-count-new-run", "", nonqueue+1,
                                       active=1, after_sync=first_sync)
                    task_center_actual("23c-same-count-new-run", nonqueue+1, ["Owned recovery R3"])
                    app.running = False
                    invalidate_task_ui_run(app, new_run)
                    app.job = None
                    app._update_bridge(state="ready", busy=False)
                    observe_transition("24-controlled-active-leaves", "", nonqueue)
                    task_center_actual("25-controlled-active-ended", nonqueue)

                    check("no_real_worker_no_external_transfer", not worker_attempts and not app.running and app.queue_paused)
                    check("no_native_callback_errors", not errors)
                    check("fixture_browser_choice_never_changed",
                          app._quick_browser_var.get() == original_browser_choice)
                    check("owned_all_ids_unique", len(ids) == len(set(ids.values())) == len(fixture_keys))

                def sequence():
                    try:
                        run_scenario()
                    except BaseException as exc:
                        report["exception"] = repr(exc)
                        import traceback
                        report["traceback"] = traceback.format_exc()
                        shot("99-exception")
                    finally:
                        app.after(5, app.quit)

                app.after(120, sequence)
                app.mainloop()
        finally:
            pointer.close()
            if app is not None:
                app.cancel_event.set()
                app.destroy()
            tk.Tk.__init__ = old_init
    report["observedCalls"] = dict(totals)
    report["passed"] = bool(checks) and all(checks.values()) and not errors and not worker_attempts and "exception" not in report
    (args.out / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2))
    print(json.dumps(dict(passed=report["passed"], checks=len(checks), failed=[k for k,v in checks.items() if not v],
                          exception=report.get("exception"), calls=report["observedCalls"]), ensure_ascii=False))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--source", type=Path, required=True)
    p.add_argument("--expect-commit")
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--theme", choices=("light", "dark"), required=True)
    p.add_argument("--scale", type=float, required=True)
    p.add_argument("--geometry", required=True)
    raise SystemExit(run(p.parse_args()))
