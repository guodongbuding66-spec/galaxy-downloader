"""Actual native storage navigation label and stable workbench geometry.

Synthetic health snapshots at the existing UI data boundary only. No disk
writes/settings/task/network actions; the tested button command is inert.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import runpy
import sys
import tempfile
import time
import tkinter as tk
from tkinter import font as tkfont
from unittest.mock import patch

from PIL import ImageGrab

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'scripts'), str(ROOT / 'local-engine')]
from native_test_runtime import isolated_runtime


def run(args):
    args.out.mkdir(parents=True, exist_ok=False)
    with tempfile.TemporaryDirectory(prefix='owned-storage-nav-') as tmp:
        os.environ.update(isolated_runtime(Path(tmp) / 'runtime'))
        from desktop_appearance import save_mode
        save_mode(args.theme)
        original = tk.Tk.__init__
        def scaled(widget, *a, **kw):
            original(widget, *a, **kw)
            widget.tk.call('tk', 'scaling', args.scale)
        tk.Tk.__init__ = scaled
        import entrypoint
        import desktop_runtime
        import desktop_ui as ui
        from desktop_hooks import run_queue_tick_hooks
        reveal = runpy.run_path(str(ROOT / 'scripts/test-native-transfer-presentation.py'))['reveal']
        Input = runpy.run_path(str(ROOT / 'scripts/test-native-media-library-stable-filters.py'))['Input']
        gib = 1024**3
        initial_free = int((0.1 if args.initial_warning else 80.5)*gib)
        health = {'freeBytes': initial_free, 'warning': args.initial_warning}
        with patch.object(desktop_runtime, 'disk_health', lambda _engine: dict(health)):
            app = entrypoint.engine.EngineWindow(None)
            app.geometry(args.geometry + '+0+0')
            inp = Input()
            storage = app._storage_button
            entry = app._quick_url_entry
            parse = app._quick_parse_button
            log_button = app._diagnostic_log_button
            calls, errors, checks, observations = [], [], {}, {}
            app.report_callback_exception = lambda *exc: errors.append(str(exc[1]))
            app.tk.createcommand('bgerror', lambda message: errors.append(str(message)))
            original_command = str(storage.cget('command'))
            assert original_command and storage.cget('image')
            storage.configure(command=lambda: calls.append('synthetic-storage-action'))

            def check(name, value):
                checks[name] = bool(value)

            def settle(seconds=.14):
                end = time.monotonic() + seconds
                while time.monotonic() < end:
                    app.update()
                    time.sleep(.004)

            def rect(w):
                return [w.winfo_rootx(), w.winfo_rooty(), w.winfo_width(), w.winfo_height()]

            def capture(name):
                reveal(app, storage)
                settle(.10)
                x, y, w, h = rect(storage)
                font = tkfont.Font(master=app, font=storage.cget('font'))
                data = {
                    'text': str(storage.cget('text')), 'fg': str(storage.cget('fg')),
                    'activeForeground': str(storage.cget('activeforeground')),
                    'bg': str(storage.cget('bg')), 'hover': storage._hover,
                    'font': font.actual(), 'wrap': int(storage.cget('wraplength') or 0),
                    'allocated': rect(storage), 'requested': [storage.winfo_reqwidth(), storage.winfo_reqheight()],
                    'icon': str(storage.cget('image')),
                    'hit': all(storage.winfo_containing(px, py) is storage for px, py in
                               ((x+w//2, y+h//2), (x+4, y+h//2), (x+w-5, y+h//2),
                                (x+w//2, y+4), (x+w//2, y+h-5))),
                    'main': rect(app._compact_workbench_main), 'entry': rect(entry), 'parse': rect(parse),
                    'entryText': entry.get(), 'entryFocus': app.focus_displayof() is entry,
                    'storageFocus': app.focus_displayof() is storage, 'focusRing': str(storage.cget('highlightbackground')),
                    'warning': health['warning'],
                }
                observations[name] = data
                ImageGrab.grab().save(args.out / (name + '.png'))
                return data

            def width_fit(data):
                return data['allocated'][2] >= data['requested'][0] and data['allocated'][3] >= data['requested'][1]

            def expected():
                # Preserve the production capacity value and unit verbatim.
                return ('磁盘不足' if health['warning'] else '磁盘') + '\n' + desktop_runtime._human_gb(health['freeBytes'])

            def correct_color(data):
                return data['fg'] == (ui.WARNING if health['warning'] else ui.MUTED) and data['activeForeground'] == (ui.WARNING if health['warning'] else ui.TEXT)

            def change(free, warning):
                health.update(freeBytes=free, warning=warning)
                app._storage_next_refresh = 0
                run_queue_tick_hooks(app)
                settle(.25)

            def point():
                return storage.winfo_rootx()+storage.winfo_width()//2, storage.winfo_rooty()+storage.winfo_height()//2

            def movement(x,y):
                assert inp.xtst.XTestFakeMotionEvent(inp.d,-1,x,y,0)
                inp.x11.XSync(inp.d,0)
                settle(.08)

            def audit(name, prior_geometry):
                data = capture(name)
                check(name+'_complete_original_capacity_and_unit', data['text']==expected())
                check(name+'_measured_full_text', width_fit(data))
                check(name+'_semantic_warning_and_normal_colors', correct_color(data))
                check(name+'_physical_hit_and_44px', data['hit'] and data['allocated'][3]>=44)
                check(name+'_main_geometry_stable', (data['main'],data['entry'],data['parse'])==prior_geometry)
                check(name+'_entry_text_focus_unchanged', data['entryText']=='ownedfixture' and data['entryFocus'])
                return data

            try:
                settle(.35)
                reveal(app, storage)
                reveal(app, entry)
                entry.focus_force()
                settle(.07)
                for char in 'ownedfixture':
                    inp.key(char)
                    settle(.015)
                first = capture('01-initial')
                original_geometry = (first['main'],first['entry'],first['parse'])
                check('initial_exact_capacity_and_color', first['text']==expected() and correct_color(first))
                check('initial_full_text_and_hit', width_fit(first) and first['hit'] and first['allocated'][3]>=44)

                change(int(.1*gib), True)
                warning = audit('02-low-space-warning', original_geometry)
                change(int(5123.7*gib), False)
                large = audit('03-five-tb-recovery', original_geometry)
                change(int(1.0*gib), False)
                short = audit('04-short-normal', original_geometry)
                # A signed-64-bit realistic API maximum; preserving every
                # digit/GB may wrap inside the button instead of truncating.
                change(2**63-1, False)
                huge = audit('05-extreme-capacity', original_geometry)
                change(int(.1*gib), True)
                final = audit('06-warning-again', original_geometry)
                check('normal_warning_typical_height_stable',
                      warning['allocated'][3]==large['allocated'][3]==short['allocated'][3]==final['allocated'][3])
                check('no_font_shrink_or_icon_replacement',
                      all(v['font']==first['font'] and v['icon']==first['icon'] for v in observations.values()))

                # Native focus traversal and actual Space on the ordinary
                # button: only the test's inert counter receives activation.
                reveal(app, log_button)
                log_button.focus_force()
                settle(.05)
                inp.key('Tab')
                settle(.12)
                check('native_tab_reaches_storage', app.focus_displayof() is storage)
                movement(*point())
                before = capture('07-focused-hovered-warning')
                check('warning_native_hover_and_focus', before['storageFocus'] and before['focusRing']==ui.FOCUS and before['bg']==storage._hover)
                change(int(5123.7*gib), False)
                hovered = capture('08-hovered-recovery')
                check('hover_and_focus_survive_background_update', hovered['storageFocus'] and hovered['focusRing']==ui.FOCUS and hovered['bg']==storage._hover and
                      (hovered['main'],hovered['entry'],hovered['parse'])==original_geometry and width_fit(hovered))
                inp.key('space')
                settle(.12)
                check('native_space_invokes_once', calls==['synthetic-storage-action'])
                calls.clear()
                storage.state(['disabled'])
                settle(.08)
                inp.click(*point())
                settle(.12)
                check('disabled_click_cannot_invoke', not calls and storage.cget('state')=='disabled')
                storage.state(['!disabled'])
                settle(.08)
                check('reenable_under_pointer_hover', storage.winfo_containing(*point()) is storage and storage.cget('bg')==storage._hover)
                check('no_real_task_or_callback_error', not app.running and not errors)
            except Exception as exc:
                checks['test_exception'] = False
                observations['exception'] = repr(exc)
                ImageGrab.grab().save(args.out/'test-exception.png')
            finally:
                report = {'theme': args.theme, 'scale': args.scale, 'geometry': args.geometry,
                          'physicalScreen': [app.winfo_screenwidth(), app.winfo_screenheight()],
                          'initialWarning': args.initial_warning, 'checks': checks,
                          'observations': observations, 'errors': errors,
                          'passed': bool(checks) and all(checks.values()) and not errors}
                (args.out/'report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2))
                print(json.dumps({'checks': checks, 'errors': errors, 'passed': report['passed']}, ensure_ascii=False))
                inp.close()
                app.destroy()
    return 0 if report['passed'] else 1


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--out', type=Path, required=True)
    p.add_argument('--theme', choices=('dark','light'), required=True)
    p.add_argument('--scale', type=float, required=True)
    p.add_argument('--geometry', required=True)
    p.add_argument('--initial-warning', action='store_true')
    raise SystemExit(run(p.parse_args()))
