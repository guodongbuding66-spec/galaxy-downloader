"""Actual native hover colors across enabled/priority changes, with XTest.

Owned temporary current-file receipt and inert synthetic button command only.
No transfer, file opening, external action or user data.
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

from PIL import ImageGrab

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'scripts'), str(ROOT / 'local-engine')]
from native_test_runtime import isolated_runtime


def run(args):
    args.out.mkdir(parents=True, exist_ok=False)
    with tempfile.TemporaryDirectory(prefix='owned-hover-transition-') as tmp:
        os.environ.update(isolated_runtime(Path(tmp) / 'runtime'))
        from desktop_appearance import save_mode
        save_mode(args.theme)
        original = tk.Tk.__init__
        def scaled(widget, *a, **kw):
            original(widget, *a, **kw)
            widget.tk.call('tk', 'scaling', args.scale)
        tk.Tk.__init__ = scaled
        import entrypoint
        import desktop_ui as ui
        import desktop_extras as extras
        from desktop_design_tokens import COLOR
        reveal = runpy.run_path(str(ROOT / 'scripts/test-native-transfer-presentation.py'))['reveal']
        Input = runpy.run_path(str(ROOT / 'scripts/test-native-media-library-stable-filters.py'))['Input']
        app = entrypoint.engine.EngineWindow(None)
        app.geometry(args.geometry + '+10+10')
        inp = Input()
        checks, observations, errors = {}, {}, []
        app.report_callback_exception = lambda *e: errors.append(str(e[1]))
        app.tk.createcommand('bgerror', lambda msg: errors.append(str(msg)))
        owned = Path(tmp) / 'owned-output.txt'
        owned.write_text('Synthetic presentation-only current receipt.')
        current = app._open_file_button
        events = []

        def check(name, value):
            checks[name] = bool(value)

        def settle(seconds=.08):
            end = time.monotonic() + seconds
            while time.monotonic() < end:
                app.update()
                time.sleep(.004)

        def color_pixel(w, image):
            # Sample an interior corner, away from the label, border and
            # focus outline. Record the actual X11 rendered RGB, not only bg.
            margin = int(w.cget('bd')) + int(w.cget('highlightthickness')) + 6
            p = (w.winfo_rootx()+margin, w.winfo_rooty()+margin)
            return '#%02X%02X%02X' % tuple(image.convert('RGB').getpixel(p))

        def rgb(w, value):
            return '#%02X%02X%02X' % tuple(v//257 for v in w.winfo_rgb(value))

        def observe(w, name, *, pixel=True):
            x, y = w.winfo_pointerxy()
            hit = w.winfo_containing(x, y)
            image = ImageGrab.grab()
            data = {'pointer': [x, y], 'actualHit': hit is w, 'state': str(w.cget('state')),
                    'kind': w._kind, 'bg': str(w.cget('bg')), 'activebackground': str(w.cget('activebackground')),
                    'base': w._base, 'hover': w._hover, 'relief': str(w.cget('relief')),
                    'focused': str(w.tk.call('focus')) == str(w),
                    'focusRing': str(w.cget('highlightbackground')),
                    'rect': [w.winfo_rootx(), w.winfo_rooty(), w.winfo_width(), w.winfo_height()],
                    'pixel': color_pixel(w, image) if pixel else None,
                    'eventCounts': {k: events.count(k) for k in ('Enter', 'Leave', 'Motion')}}
            observations[name] = data
            image.save(args.out / (name+'.png'))
            return data

        def feedback(w, data, expected, *, pixel=True):
            return (data['bg'] == expected and
                    (not pixel or data['pixel'] == rgb(w, expected)) and
                    data['activebackground'] == (COLOR['button_disabled'] if data['state'] == 'disabled' else w._hover))

        def point(w, edge=False):
            return (w.winfo_rootx()+w.winfo_width()-18 if edge else w.winfo_rootx()+w.winfo_width()//2,
                    w.winfo_rooty()+w.winfo_height()//2)

        def motion(x, y):
            assert inp.xtst.XTestFakeMotionEvent(inp.d, -1, x, y, 0)
            inp.x11.XSync(inp.d, 0)
            settle(.08)

        def mouse(down):
            assert inp.xtst.XTestFakeButtonEvent(inp.d, 1, int(down), 0)
            inp.x11.XSync(inp.d, 0)
            settle(.04)

        space = inp.x11.XKeysymToKeycode(inp.d, inp.x11.XStringToKeysym(b'space'))
        assert space
        def key(down):
            assert inp.xtst.XTestFakeKeyEvent(inp.d, space, int(down), 0)
            inp.x11.XSync(inp.d, 0)
            settle(.04)

        def stage(state, outcome='', count=0, path=None):
            app.running = False
            app.last_path = path
            app._update_bridge(state=state, busy=False, status=state.title(),
                               detail='Owned presentation-only receipt', outputOutcome=outcome,
                               verifiedOutputCount=count)
            extras._sync_open_file_state(app)
            settle(.08)

        tray = None
        overlay = None
        try:
            settle(.25)
            reveal(app, current.master)
            settle(.15)
            for event in ('Enter', 'Leave', 'Motion'):
                current.bind('<'+event+'>', lambda _e, event=event: events.append(event), add='+')
            motion(30, 30)
            x, y = point(current, edge=True)
            motion(x, y)
            before = observe(current, '01-disabled-under-pointer')
            check('initial_disabled_is_neutral', before['actualHit'] and feedback(current, before, COLOR['button_disabled']))
            stage('failed', 'partial', 1, owned)
            partial = observe(current, '02-partial-stationary')
            check('actual_pointer_never_crossed_on_enable', partial['actualHit'] and partial['pointer']==before['pointer'] and
                  partial['eventCounts']['Enter']==before['eventCounts']['Enter'] and
                  partial['eventCounts']['Leave']==before['eventCounts']['Leave'])
            check('enable_under_pointer_immediate_hover', partial['state']!='disabled' and feedback(current, partial, current._hover))
            motion(x-5, y)
            inner = observe(current, '03-partial-inner-motion')
            check('inner_motion_without_boundary_keeps_hover', inner['actualHit'] and
                  inner['eventCounts']['Enter']==partial['eventCounts']['Enter'] and feedback(current, inner, current._hover))
            motion(30, 30)
            leave = observe(current, '04-true-leave')
            check('actual_leave_neutral', not leave['actualHit'] and feedback(current, leave, current._base))
            motion(x, y)
            entered = observe(current, '05-true-reenter')
            check('actual_enter_hover', entered['actualHit'] and feedback(current, entered, current._hover))
            stage('completed', 'complete', 1, owned)
            complete = observe(current, '06-new-kind-stationary')
            check('kind_change_same_actual_pointer', complete['actualHit'] and complete['pointer']==entered['pointer'] and
                  complete['eventCounts']['Enter']==entered['eventCounts']['Enter'] and complete['kind']=='primary')
            check('kind_change_under_pointer_keeps_new_hover', feedback(current, complete, current._hover))
            stage('ready')
            disabled = observe(current, '07-disable-under-pointer')
            check('disable_overrides_hover', disabled['actualHit'] and feedback(current, disabled, COLOR['button_disabled']))

            # Inert native control in an ordinary synthetic dialog for real
            # mouse/Space gestures; no transfer or external command can run.
            sw, sh = app.winfo_screenwidth(), app.winfo_screenheight()
            tray = tk.Toplevel(app)
            tray.title('Owned hover gesture test')
            tray.geometry(f'500x210+{max(5,(sw-500)//2)}+{max(5,(sh-210)//2)}')
            tray.configure(bg=ui.BG)
            calls = []
            button = ui.ActionButton(tray, text='测试按钮', command=lambda: calls.append('invoked'), kind='secondary')
            button.place(relx=.15, rely=.3, relwidth=.7, height=64)
            tray.lift()
            settle(.12)
            button.focus_force()
            motion(*point(button))
            mouse(True)
            pressed = observe(button, '08-mouse-down')
            button.set_kind('primary')
            settle(.08)
            changed = observe(button, '09-kind-during-mouse-hold')
            check('held_mouse_keeps_pressed_feedback', pressed['relief']=='sunken' and changed['relief']=='sunken' and
                  changed['actualHit'] and feedback(button, changed, button._hover) and not calls and
                  changed['rect']==pressed['rect'])
            check('held_mouse_focus_not_stolen', changed['focused']==pressed['focused'] and changed['focusRing']==ui.FOCUS)
            mouse(False)
            released = observe(button, '10-mouse-release')
            check('held_mouse_release_exactly_once', calls==['invoked'] and released['relief']=='flat')
            calls.clear()
            motion(*point(button))
            mouse(True)
            motion(tray.winfo_rootx()+15, tray.winfo_rooty()+15)
            button.set_kind('secondary')
            settle(.08)
            dragged = observe(button, '11-drag-out-kind-change')
            check('drag_out_not_hovered', not dragged['actualHit'] and feedback(button, dragged, button._base))
            mouse(False)
            check('drag_out_cancels_command', not calls and button.cget('relief')=='flat')
            motion(*point(button))
            mouse(True)
            button.state(['disabled'])
            settle(.08)
            disabled_hold = observe(button, '12-disable-while-mouse-held')
            mouse(False)
            check('mouse_disabled_release_never_invokes', not calls and disabled_hold['state']=='disabled' and
                  feedback(button, disabled_hold, COLOR['button_disabled']))
            button.state(['!disabled'])
            settle(.08)
            enabled_again = observe(button, '13-reenable-under-pointer')
            check('reenable_never_invokes_and_restores_hover', not calls and feedback(button, enabled_again, button._hover))

            motion(tray.winfo_rootx()+16, tray.winfo_rooty()+16)
            button.focus_force()
            settle(.04)
            key(True)
            original_hold = observe(button, '14-space-down-away')
            button.set_kind('primary')
            settle(.08)
            space_changed = observe(button, '15-kind-during-space-hold')
            check('space_held_new_kind_keeps_pressed_visual', not space_changed['actualHit'] and
                  original_hold['relief']=='sunken' and space_changed['relief']=='sunken' and
                  feedback(button, space_changed, button._hover) and not calls and button._space_armed)
            check('space_focus_not_stolen', space_changed['focused'] and space_changed['focusRing']==ui.FOCUS)
            key(False)
            after_space = observe(button, '16-space-release')
            check('space_release_exactly_once_and_neutral', calls==['invoked'] and after_space['relief']=='flat' and
                  feedback(button, after_space, button._base))
            calls.clear()
            button.focus_force()
            key(True)
            button.state(['disabled'])
            key(False)
            settle(.08)
            check('space_disabled_no_phantom_activation', not calls and button.cget('state')=='disabled' and not button._space_armed)
            button.state(['!disabled'])
            settle(.08)
            away = observe(button, '17-reenable-away')
            check('enable_pointer_outside_neutral', not away['actualHit'] and feedback(button, away, button._base))

            # A visible mapped control behind another actual window isn't
            # hovered merely because the pointer matches its rectangle.
            motion(*point(button))
            button.state(['disabled'])
            overlay = tk.Toplevel(tray)
            overlay.overrideredirect(True)
            ox, oy = button.winfo_rootx(), button.winfo_rooty()
            overlay.geometry(f'{button.winfo_width()}x{button.winfo_height()}+{ox}+{oy}')
            tk.Label(overlay, text='遮挡测试', bg=ui.PANEL).pack(fill='both', expand=True)
            overlay.lift()
            settle(.12)
            button.state(['!disabled'])
            button.set_kind('secondary')
            settle(.08)
            covered = observe(button, '18-obscured-enable', pixel=False)
            check('actual_obscured_pointer_not_hover', not covered['actualHit'] and feedback(button, covered, button._base, pixel=False))
            check('no_command_during_obscured_transition', not calls)
            overlay.destroy()
            overlay = None
            motion(tray.winfo_rootx()+12, tray.winfo_rooty()+12)
            final = observe(button, '19-final-neutral')
            check('leave_after_overlay_neutral', not final['actualHit'] and feedback(button, final, button._base))

            # Repeated refresh with identical enabled state/kind does not
            # reconfigure a button or steal focus.
            original_configure = button.configure
            config_calls = []
            def counted(*a, **kw):
                config_calls.append(kw)
                return original_configure(*a, **kw)
            button.configure = counted
            for _ in range(10):
                button.state(['!disabled'])
                button.set_kind(button._kind)
            button.configure = original_configure
            check('unchanged_state_and_kind_no_reconfigure', not config_calls)
            check('owned_fixture_unchanged', owned.read_text()=='Synthetic presentation-only current receipt.')
            check('zero_callback_errors', not errors)
        except Exception as exc:
            checks['test_exception'] = False
            observations['exception'] = repr(exc)
            ImageGrab.grab().save(args.out/'test-exception.png')
        finally:
            report = {'theme': args.theme, 'scale': args.scale, 'geometry': args.geometry,
                      'physicalScreen': [app.winfo_screenwidth(), app.winfo_screenheight()],
                      'checks': checks, 'observations': observations, 'errors': errors,
                      'passed': bool(checks) and all(checks.values()) and not errors}
            (args.out/'report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2))
            print(json.dumps({'checks': checks, 'errors': errors, 'passed': report['passed']}, ensure_ascii=False))
            inp.close()
            if overlay is not None and overlay.winfo_exists():
                overlay.destroy()
            if tray is not None and tray.winfo_exists():
                tray.destroy()
            app.destroy()
    return 0 if report['passed'] else 1


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--theme', choices=('light','dark'), required=True)
    parser.add_argument('--scale', type=float, required=True)
    parser.add_argument('--geometry', required=True)
    raise SystemExit(run(parser.parse_args()))
