"""Actual native task-detail return focus for row, mouse and keyboard callers.

Synthetic display rows and owned in-memory job metadata; no task, file,
network or external action is executed.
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
from tkinter import ttk
from types import SimpleNamespace

from PIL import ImageGrab

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'scripts'), str(ROOT / 'local-engine')]
from native_test_runtime import isolated_runtime, task_center_model_values


def run(args):
    args.screens.mkdir(parents=True, exist_ok=False)
    with tempfile.TemporaryDirectory(prefix='owned-task-opener-') as temp:
        os.environ.update(isolated_runtime(Path(temp) / 'runtime'))
        from desktop_appearance import save_mode
        save_mode(args.appearance)
        original = tk.Tk.__init__
        def scaled(widget, *a, **kw):
            original(widget, *a, **kw)
            widget.tk.call('tk', 'scaling', args.tk_scale)
        tk.Tk.__init__ = scaled

        import entrypoint
        import task_center
        from desktop_hooks import show_desktop_presenter
        Input = runpy.run_path(str(ROOT / 'scripts/test-native-media-library-stable-filters.py'))['Input']
        own_job = SimpleNamespace(source_url='', video_quality='720p')
        active = {'kind': 'active', 'key': 'active', 'state': 'active',
                  'label': 'Owned current task A', 'sourceHost': '', 'videoQuality': '720p',
                  'when': '43%', 'transferMetrics': ('1.5 MiB/s', '00:20', '32 MiB'),
                  'job': own_job, 'uiRunToken': object(), 'detail': 'Owned display fixture.'}
        other = {'kind': 'queued', 'key': 'q:owned-other', 'state': 'queued',
                 'jobId': 'owned-other', 'label': 'Owned waiting task', 'sourceHost': '',
                 'videoQuality': '1080p', 'when': '#1'}
        rows = [active, other]
        task_center._task_rows = lambda *_: [dict(row) for row in rows]
        task_center.extras._sync_history_button = lambda *_a, **_kw: None
        app = entrypoint.engine.EngineWindow(None)
        app.job = own_job  # only read-only task parameters; never start
        assert not app.running
        app.geometry(f'{min(app.winfo_screenwidth()-30,1366)}x{min(app.winfo_screenheight()-80,900)}+0+0')
        errors = []
        app.report_callback_exception = lambda *e: errors.append(str(e[1]))
        app.tk.createcommand('bgerror', lambda msg: errors.append(str(msg)))
        app.update()
        show_desktop_presenter(app, 'history')
        dialog = app._task_center_window
        dialog.geometry(args.geometry + '+5+5')
        inp = Input()
        checks, obs = {}, {}

        def settle(seconds=.14):
            end = time.monotonic() + seconds
            while time.monotonic() < end:
                app.update()
                time.sleep(.005)

        def descendants(w):
            for child in w.winfo_children():
                yield child
                yield from descendants(child)

        settle(.45)
        tree = next(w for w in descendants(dialog) if isinstance(w, ttk.Treeview))
        button = next(w for w in descendants(dialog) if isinstance(w, tk.Button) and w.cget('text') == '任务详情')

        def check(name, value):
            checks[name] = bool(value)

        def shot(name):
            ImageGrab.grab().save(args.screens / (name + '.png'))

        def chosen():
            return [str(task_center_model_values(tree,i)[4]) for i in tree.selection()]

        def focus_snapshot(name):
            focused = dialog.focus_displayof()
            obs[name] = {'class': focused.winfo_class() if focused else None,
                         'button': str(focused.cget('text')) if isinstance(focused, tk.Button) else None,
                         'treeFocus': focused is tree, 'selected': chosen(),
                         'cursor': str(tree.focus())}

        def active_point():
            iid = next(i for i in tree.get_children() if task_center_model_values(tree,i)[4] == rows[0]['label'])
            tree.see(iid)
            settle(.05)
            x, y, w, h = tree.bbox(iid)
            px, py = tree.winfo_rootx() + x + min(15, w//2), tree.winfo_rooty() + y + h//2
            assert tree.winfo_containing(px, py) is tree and tree.identify_row(py-tree.winfo_rooty()) == iid
            return iid, px, py

        def real_double():
            tree.focus_force()
            iid, px, py = active_point()
            inp.click(px, py)
            settle(.57)  # separate this selection press from the actual double gesture
            assert tree.selection() == (iid,) and tree.focus() == iid and dialog.focus_displayof() is tree
            inp.click(px, py)
            settle(.025)
            inp.click(px, py)
            settle(.18)
            return detail_dialog()

        def detail_dialog():
            children = [w for w in app.winfo_children() if isinstance(w, tk.Toplevel)
                        and w.winfo_ismapped() and '任务详情' in w.title()]
            assert len(children) == 1, len(children)
            child = children[0]
            focused = child.focus_displayof()
            assert focused is not None and focused.winfo_toplevel() is child
            return child

        def escape(child):
            inp.key('Escape')
            settle(.13)
            assert not child.winfo_exists() and dialog.winfo_exists()

        def click_button():
            assert button.winfo_viewable() and button.cget('state') != 'disabled'
            button.focus_force()
            settle(.05)
            px = button.winfo_rootx() + button.winfo_width()//2
            py = button.winfo_rooty() + button.winfo_height()//2
            assert button.winfo_containing(px, py) is button
            inp.click(px, py)
            settle(.18)
            return detail_dialog()

        try:
            child = real_double()
            check('row_double_opens_one_actual_details', True)
            shot('01-double-opened')
            escape(child)
            focus_snapshot('row_escape')
            shot('02-row-escape')
            check('row_escape_returns_tree', dialog.focus_displayof() is tree)
            check('row_escape_preserves_logical_selection', chosen() == [active['label']] and bool(tree.focus()))

            child = click_button()
            check('mouse_button_opens_same_details', True)
            escape(child)
            focus_snapshot('button_escape')
            check('mouse_button_escape_returns_button', dialog.focus_displayof() is button)
            shot('03-mouse-button-escape')

            # The existing native keyboard activation is Space on the button.
            # Do not invent a new Enter binding on the Tree or bypass the
            # button's actual native key handling in the test.
            button.focus_force()
            settle(.08)
            inp.key('space')
            settle(.18)
            child = detail_dialog()
            check('native_space_opens_actual_details', True)
            escape(child)
            focus_snapshot('space_escape')
            check('space_escape_returns_button', dialog.focus_displayof() is button)
            shot('04-space-button-escape')

            # If the visible active row is replaced during that read-only
            # dialog, closing must not select the new numeric row by accident.
            child = real_double()
            successor = dict(active, label='Owned successor B', job=object(), uiRunToken=object(),
                             transferMetrics=('—', '—', '—'))
            rows[0] = successor
            settle(.85)
            check('replacement_no_inherited_selection', not chosen())
            escape(child)
            focus_snapshot('replacement_escape')
            check('replacement_escape_returns_tree', dialog.focus_displayof() is tree)
            check('replacement_still_not_selected', not chosen())
            shot('05-replacement-escape')
            check('no_task_started', not app.running)
            check('zero_callback_errors', not errors)
        except Exception as exc:
            checks['test_exception'] = False
            obs['exception'] = repr(exc)
            shot('test-exception')
        finally:
            report = {'screen': [app.winfo_screenwidth(), app.winfo_screenheight()],
                      'geometry': args.geometry, 'scale': args.tk_scale,
                      'appearance': args.appearance, 'checks': checks,
                      'observations': obs, 'errors': errors,
                      'passed': bool(checks) and all(checks.values()) and not errors}
            (args.screens / 'report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2))
            print(json.dumps({'checks': checks, 'errors': errors, 'passed': report['passed']}, ensure_ascii=False))
            inp.close()
            app.destroy()
    return 0 if report['passed'] else 1


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--geometry', required=True)
    parser.add_argument('--tk-scale', type=float, required=True)
    parser.add_argument('--appearance', choices=('light', 'dark'), required=True)
    parser.add_argument('--screens', type=Path, required=True)
    raise SystemExit(run(parser.parse_args()))
