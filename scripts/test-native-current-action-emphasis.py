"""Actual native current-file enable/emphasis transitions with an owned dummy file.

No transfer is started: these controlled lifecycle snapshots exercise only
native presentation; the separate current-actions test performs real silent
loopback transfers and independently verifies complete output bytes/frames.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sys
import tempfile
import time
import tkinter as tk

from PIL import ImageGrab

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'local-engine'), str(ROOT / 'scripts')]
from native_test_runtime import isolated_runtime


def main(args):
    args.screens.mkdir(parents=True, exist_ok=False)
    with tempfile.TemporaryDirectory(prefix='owned-current-emphasis-') as td:
        root = Path(td)
        os.environ.update(isolated_runtime(root / 'runtime'))
        from desktop_appearance import save_mode
        save_mode(args.theme)
        original = tk.Tk.__init__

        def scaled(widget, *a, **kw):
            original(widget, *a, **kw)
            widget.tk.call('tk', 'scaling', args.tk_scale)

        tk.Tk.__init__ = scaled
        import entrypoint
        import desktop_extras as extras
        from desktop_design_tokens import COLOR
        import runpy
        reveal = runpy.run_path(str(ROOT / 'scripts/test-native-transfer-presentation.py'))['reveal']

        app = entrypoint.engine.EngineWindow(None)
        app.geometry(args.geometry + '+5+5')
        button = app._open_file_button
        presentation = app._galaxy_transfer_presentation
        checks, observations, errors = {}, {}, []
        app.report_callback_exception = lambda *exc: errors.append(str(exc[1]))
        app.tk.createcommand('bgerror', lambda msg: errors.append(str(msg)))
        owned = root / 'owned-output.txt'
        fixture = 'Owned synthetic current-action fixture. No download.\n'
        owned.write_text(fixture)
        held = root / 'held-output.txt'

        def check(name, value):
            checks[name] = bool(value)

        def settle(seconds=.14):
            until = time.monotonic() + seconds
            while time.monotonic() < until:
                app.update()
                time.sleep(.005)

        def staged(state, *, running=False, outcome=None, count=None, path=owned):
            # Controlled metadata belongs exclusively to this temporary UI.
            app.running = running
            app.last_path = path
            app._update_bridge(state=state, busy=running, outputOutcome=outcome,
                               verifiedOutputCount=count, status=state.title(),
                               detail='Owned synthetic presentation fixture')

        def snapshot():
            with app._state_lock:
                return dict(app._bridge_snapshot)

        def observe():
            return {
                'state': snapshot().get('state'),
                'running': bool(app.running),
                'enabled': str(button.cget('state')) != 'disabled',
                'kind': button._kind,
                'label': str(button.cget('text')),
                'fill': str(button.cget('bg')),
                'openableOwnedFixture': extras._current_file(app) == owned,
            }

        def recorded(name, *, enabled, kind='secondary', label='打开文件', shot=False):
            data = observe()
            observations[name] = data
            expected_fill = (COLOR['button_primary'] if kind == 'primary' else button._base) if enabled else COLOR['button_disabled']
            check(name, (data['enabled'], data['kind'], data['label'], data['openableOwnedFixture'])
                  == (enabled, kind, label, enabled) and data['fill'] == expected_fill)
            if shot:
                # Flush geometry/paint only, without yielding to either
                # other timer. Capture precisely this completed callback.
                app.update_idletasks()
                ImageGrab.grab().save(args.screens / (name + '.png'))

        def in_callback(action):
            errors_before = len(errors)
            complete = []
            def invoke():
                try:
                    action()
                finally:
                    complete.append(True)
            app.after(0, invoke)
            while not complete:
                app.update()
            assert len(errors) == errors_before, errors

        def transfer():
            presentation.update(snapshot())

        def queue():
            extras._sync_open_file_state(app)

        def stage_and_sync(name, state, *, running=False, outcome=None, count=None,
                           enabled=False, kind='secondary', label='打开文件', sync=queue, shot=False):
            def action():
                staged(state, running=running, outcome=outcome, count=count)
                sync()
                recorded(name, enabled=enabled, kind=kind, label=label, shot=shot)
            in_callback(action)

        try:
            settle(.25)
            reveal(app, button.master)
            settle(.12)

            for state in ('ready', 'downloading', 'paused', 'failed', 'cancelled'):
                stage_and_sync('ineligible_' + state, state, running=state == 'downloading',
                               outcome='complete', count=1, enabled=False)
            # Queue hook may see complete while worker still holds its running flag.
            stage_and_sync('complete_running_not_openable', 'completed', running=True,
                           outcome='complete', count=1, enabled=False, sync=transfer)
            settle(.23)

            def released_from_queue():
                app.running = False
                queue()
                recorded('queue_release_atomic', enabled=True, kind='primary', shot=True)
            in_callback(released_from_queue)

            # Transfer cache likewise cannot wait for a later queue timer
            # when the file's only changed presentation input is running.
            stage_and_sync('complete_running_again', 'completed', running=True,
                           outcome='complete', count=1, enabled=False, sync=transfer)
            def released_from_transfer():
                app.running = False
                transfer()
                recorded('transfer_release_atomic', enabled=True, kind='primary', shot=True)
            in_callback(released_from_transfer)

            # A partial result remains eligible but explicitly not full success.
            stage_and_sync('partial_queue_neutral', 'failed', outcome='partial', count=1,
                           enabled=True, label='打开已完成文件', sync=queue, shot=True)
            stage_and_sync('legacy_completed_neutral', 'completed', enabled=True)
            stage_and_sync('completed_without_verified_count_neutral', 'completed',
                           outcome='complete', count=0, enabled=True)
            stage_and_sync('completed_boolean_count_neutral', 'completed',
                           outcome='complete', count=True, enabled=True)
            stage_and_sync('verified_completion_primary', 'completed',
                           outcome='complete', count=1, enabled=True, kind='primary', sync=transfer)
            # bool True equals int 1 in Python, but is not a verified count.
            stage_and_sync('transfer_boolean_not_verified_count', 'completed',
                           outcome='complete', count=True, enabled=True, sync=transfer)
            stage_and_sync('transfer_verified_integer_count', 'completed',
                           outcome='complete', count=1, enabled=True, kind='primary', sync=transfer)

            def shared_cache_recheck():
                from unittest.mock import patch
                calls = []
                real_is_file = Path.is_file
                def counted_is_file(path):
                    if path == owned:
                        calls.append('owned existence check')
                    return real_is_file(path)
                with patch.object(Path, 'is_file', counted_is_file):
                    queue()
                    first = len(calls)
                    transfer()
                    second = len(calls)
                    queue()
                    third = len(calls)
                observations['owned_file_checks'] = [first, second, third]
                check('queue_forces_existing_file_check', first == 1 and third == 2)
                check('unchanged_transfer_does_not_repeat_file_check', second == first)
            in_callback(shared_cache_recheck)

            def missing():
                owned.rename(held)
                queue()
                recorded('missing_file_disables_and_neutralizes', enabled=False, shot=True)
            in_callback(missing)
            def restored():
                held.rename(owned)
                queue()
                recorded('restored_file_enables_with_primary', enabled=True, kind='primary', shot=True)
            in_callback(restored)
            stage_and_sync('new_ready_clears_file_emphasis', 'ready', enabled=False)
            settle(.35)  # start the independent timer probe from a settled ready view

            # Real existing timers, no changes to their scheduling or waits.
            # The exact queue/transfer entry tests above detect the race
            # deterministically regardless of which native timer wins.
            def begin_natural():
                staged('completed', running=True, outcome='complete', count=1)
            in_callback(begin_natural)
            begin = time.monotonic()
            events = []
            release = []
            inconsistencies = []
            early_enabled = []
            def release_worker():
                app.running = False
                release.append(round((time.monotonic() - begin) * 1000, 1))
            app.after(300, release_worker)
            prev = None
            while time.monotonic() - begin < 1.65:
                app.update()
                value = observe()
                signature = tuple(value[k] for k in ('state', 'running', 'enabled', 'kind'))
                elapsed = round((time.monotonic() - begin) * 1000, 1)
                if signature != prev:
                    events.append(dict(value, ms=elapsed))
                    prev = signature
                if value['running'] and (value['enabled'] or value['kind'] == 'primary'):
                    early_enabled.append(elapsed)
                if not value['running'] and value['enabled'] and value['kind'] != 'primary':
                    inconsistencies.append(elapsed)
                    if len(inconsistencies) == 1:
                        ImageGrab.grab().save(args.screens / 'natural_first_inconsistent.png')
                time.sleep(.004)
            observations['natural'] = {'events': events, 'release_ms': release,
                                       'enabled_secondary_samples_ms': inconsistencies,
                                       'premature_emphasis_samples_ms': early_enabled}
            check('natural_timers_no_premature_enable', bool(release) and not early_enabled)
            check('natural_timers_no_enabled_secondary_gap', bool(release) and not inconsistencies)
            check('natural_timers_primary_after_release',
                  any(not event['running'] and event['enabled'] and event['kind'] == 'primary'
                      for event in events))
            recorded('natural_stable_verified', enabled=True, kind='primary', shot=True)
            check('owned_fixture_bytes_unchanged', owned.read_text() == fixture)
            check('zero_callback_errors', not errors)
        except Exception as exc:
            checks['test_exception'] = False
            observations['exception'] = repr(exc)
            ImageGrab.grab().save(args.screens / 'test-exception.png')
        finally:
            report = {'theme': args.theme, 'scale': args.tk_scale,
                      'geometry': args.geometry, 'observations': observations,
                      'checks': checks, 'errors': errors,
                      'passed': bool(checks) and all(checks.values()) and not errors}
            (args.screens / 'report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2))
            print(json.dumps({'checks': checks, 'errors': errors, 'passed': report['passed']}, ensure_ascii=False))
            app.destroy()
    return 0 if report['passed'] else 1


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--theme', choices=('light', 'dark'), required=True)
    parser.add_argument('--tk-scale', type=float, required=True)
    parser.add_argument('--geometry', required=True)
    parser.add_argument('--screens', type=Path, required=True)
    raise SystemExit(main(parser.parse_args()))
