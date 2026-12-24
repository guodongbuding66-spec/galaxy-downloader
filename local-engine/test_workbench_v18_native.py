"""Exercise the real scroll and action layout helpers in Tk."""
from __future__ import annotations
import tkinter as tk
import unittest
from tkinter import ttk
from types import SimpleNamespace
from desktop_quick_download import _bind_quick_url_state
from desktop_native_v17 import _arrange_buttons, _scroll_surface


class NativeWorkbench(unittest.TestCase):
    def test_editing_url_invalidates_previous_preview(self):
        root = tk.Tk()
        try:
            from tkinter import ttk
            preview_panel = tk.Frame(root)
            preview_panel.pack()
            window = SimpleNamespace(
                _quick_url_var=tk.StringVar(value="https://example.com/a"),
                _quick_preview=object(),
                _quick_preview_panel=preview_panel,
                _quick_download_button=ttk.Button(root),
                _quick_caption_button=ttk.Button(root),
                _quick_parse_button=ttk.Button(root),
                _quick_state_var=tk.StringVar(),
            )
            _bind_quick_url_state(window)
            window._quick_parsing = True
            window._quick_url_var.set("https://example.com/b")
            self.assertIsNone(window._quick_preview)
            self.assertEqual(window._quick_parse_generation, 1)
            self.assertFalse(window._quick_parsing)
            self.assertEqual(preview_panel.winfo_manager(), "")
            self.assertTrue(window._quick_download_button.instate(["disabled"]))
            self.assertTrue(window._quick_caption_button.instate(["disabled"]))
            self.assertFalse(window._quick_parse_button.instate(["disabled"]))
            window._quick_submitting = True
            window._quick_parse_button.state(["disabled"])
            window._quick_url_var.set("https://example.com/c")
            self.assertTrue(window._quick_parse_button.instate(["disabled"]))
        finally:
            root.destroy()

    def test_scroll_and_actions_at_small_window(self):
        root = tk.Tk()
        try:
            root.geometry("920x560")
            body = tk.Frame(root)
            body.pack(fill="both", expand=True)
            outer, inner = _scroll_surface(body, bg="#141922")
            outer.pack(fill="both", expand=True)
            title = tk.Label(inner, text="Tools")
            title.pack()
            calls = []
            buttons = []
            for i in range(24):
                button = tk.Button(inner, text=f"Tool {i}", height=2,
                                   command=lambda index=i: calls.append(index))
                button.pack()
                buttons.append(button)
            _arrange_buttons(inner, columns=1, leading=title)
            root.update_idletasks()
            root.update()
            self.assertTrue(all(button.winfo_manager() == "grid" for button in buttons))
            self.assertEqual(int(title.grid_info()["row"]), 0)
            buttons[7].invoke()
            self.assertEqual(calls, [7])
            canvas = inner.master
            self.assertLess(canvas.yview()[1], 1.0)
            canvas.yview_moveto(1)
            root.update_idletasks()
            self.assertGreater(canvas.yview()[0], 0.0)
            self.assertGreaterEqual(canvas.yview()[1], .99)
        finally:
            root.destroy()


    def test_keyboard_focus_reveals_minimally_and_manual_scroll_is_not_overridden(self):
        root = tk.Tk()
        try:
            root.geometry("440x300")
            outer, inner = _scroll_surface(root, bg="#141922")
            outer.pack(fill="both", expand=True)
            buttons = [tk.Button(inner, text=f"Tool {index}", height=2, takefocus=True) for index in range(24)]
            for button in buttons:
                button.pack(fill="x")
            root.update_idletasks()
            root.update()
            canvas = inner.master

            def focus(button):
                button.focus_force()
                root.update_idletasks()
                root.update()
                self.assertIs(root.focus_get(), button)
                self.assertGreaterEqual(button.winfo_rooty(), canvas.winfo_rooty())
                self.assertLessEqual(button.winfo_rooty() + button.winfo_height(), canvas.winfo_rooty() + canvas.winfo_height())

            focus(buttons[0])
            start = canvas.yview()
            focus(buttons[1])
            self.assertEqual(canvas.yview(), start, "already-visible focus must not scroll")
            focus(buttons[14])
            self.assertGreater(canvas.yview()[0], 0)
            self.assertLessEqual(
                canvas.winfo_rooty() + canvas.winfo_height() - (buttons[14].winfo_rooty() + buttons[14].winfo_height()),
                2,
                "reveal only as much as needed",
            )
            # Real viewport resize must keep a following focus visible.
            root.geometry("440x240")
            root.update_idletasks()
            root.update()
            self.assertIs(root.focus_get(), buttons[14])
            self.assertLessEqual(buttons[14].winfo_rooty() + buttons[14].winfo_height(), canvas.winfo_rooty() + canvas.winfo_height())
            # Manual scrolling is allowed to move away from the focused
            # action and must not be cancelled by a later Configure event.
            bar = next(w for w in outer.winfo_children() if isinstance(w, ttk.Scrollbar))
            bar.tk.call(*bar.tk.splitlist(str(bar.cget("command"))), "moveto", 0.0)
            root.update_idletasks()
            root.update()
            self.assertEqual(canvas.yview()[0], 0.0)
            self.assertIs(root.focus_get(), buttons[14])
            buttons[14].event_generate("<KeyPress-Tab>", when="tail")
            root.update()
            self.assertIs(root.focus_get(), buttons[15])
            self.assertGreaterEqual(buttons[15].winfo_rooty(), canvas.winfo_rooty())
            self.assertLessEqual(buttons[15].winfo_rooty() + buttons[15].winfo_height(), canvas.winfo_rooty() + canvas.winfo_height())

            canvas.yview_moveto(0)
            root.update()
            buttons[15].event_generate("<KeyPress-Next>", when="tail")
            root.update()
            self.assertGreater(canvas.yview()[0], 0)
            self.assertIs(root.focus_get(), buttons[15])
            buttons[15].event_generate("<KeyPress-Prior>", when="tail")
            root.update()
            self.assertEqual(canvas.yview()[0], 0.0)
            self.assertIs(root.focus_get(), buttons[15])
        finally:
            root.destroy()

    def test_nested_focus_reveals_inner_and_outer_regions(self):
        root = tk.Tk()
        try:
            root.geometry("460x300")
            outer, inner = _scroll_surface(root, bg="#141922")
            outer.pack(fill="both", expand=True)
            for index in range(12):
                tk.Button(inner, text=f"Outer {index}", height=2, takefocus=True).pack(fill="x")
            nested_outer, nested_inner = _scroll_surface(inner, bg="#141922")
            nested_outer.configure(height=160)
            nested_outer.grid_propagate(False)
            nested_outer.pack(fill="x")
            buttons = [tk.Button(nested_inner, text=f"Nested {index}", height=2, takefocus=True) for index in range(24)]
            for button in buttons:
                button.pack(fill="x")
            root.update_idletasks()
            root.update()
            last = buttons[-1]
            last.focus_force()
            root.update_idletasks()
            root.update()
            self.assertIs(root.focus_get(), last)
            for canvas in (inner.master, nested_inner.master):
                self.assertGreater(canvas.yview()[0], 0)
                self.assertGreaterEqual(last.winfo_rooty(), canvas.winfo_rooty())
                self.assertLessEqual(last.winfo_rooty() + last.winfo_height(), canvas.winfo_rooty() + canvas.winfo_height())
        finally:
            root.destroy()


    def test_delayed_independent_and_same_pane_reflow_do_not_override_manual_scroll(self):
        root = tk.Tk()
        try:
            root.geometry("620x300")
            primary_outer, primary_inner = _scroll_surface(root, bg="#141922")
            secondary_outer, secondary_inner = _scroll_surface(root, bg="#141922")
            primary_outer.pack(side="left", fill="both", expand=True)
            secondary_outer.pack(side="left", fill="both", expand=True)
            primary_buttons = [tk.Button(primary_inner, text=f"Primary {i}", height=2, takefocus=True) for i in range(24)]
            for button in primary_buttons:
                button.pack(fill="x")
            for i in range(5):
                tk.Label(secondary_inner, text=f"Status {i}").pack(fill="x")
            root.update_idletasks()
            root.update()
            primary_canvas = primary_inner.master
            focused = primary_buttons[14]
            focused.focus_force()
            root.update()
            self.assertGreater(primary_canvas.yview()[0], 0)

            def wait_for_delayed_geometry(host):
                changed = tk.BooleanVar(root, value=False)
                label = tk.Label(host, text="Periodic status update")
                root.after(80, lambda: label.pack(fill="x"))
                root.after(160, label.destroy)
                root.after(280, lambda: changed.set(True))
                root.wait_variable(changed)
                root.update_idletasks()
                root.update()

            # Even without the manual-scroll guard, irrelevant geometry in
            # another scroll pane must not schedule reveal in the first pane.
            primary_canvas.yview_moveto(0)
            root.update()
            wait_for_delayed_geometry(secondary_inner)
            self.assertEqual(primary_canvas.canvasy(0), 0)
            self.assertIs(root.focus_get(), focused)

            # Resume actual focus following, then use the visible scrollbar
            # callback to move away. Same-pane layout changes must not undo
            # this explicit pointer/scrollbar action either.
            primary_buttons[15].focus_force()
            root.update()
            self.assertGreater(primary_canvas.yview()[0], 0)
            bar = next(w for w in primary_outer.winfo_children() if isinstance(w, ttk.Scrollbar))
            bar.tk.call(*bar.tk.splitlist(str(bar.cget("command"))), "moveto", 0.0)
            root.update()
            wait_for_delayed_geometry(primary_inner)
            wait_for_delayed_geometry(secondary_inner)
            self.assertEqual(primary_canvas.canvasy(0), 0)
            self.assertIs(root.focus_get(), primary_buttons[15])

            # A genuine Tab transition must clear the intentional hold.
            primary_buttons[15].event_generate("<KeyPress-Tab>", when="tail")
            root.update()
            self.assertIs(root.focus_get(), primary_buttons[16])
            self.assertGreater(primary_canvas.yview()[0], 0)
            self.assertGreaterEqual(primary_buttons[16].winfo_rooty(), primary_canvas.winfo_rooty())
            self.assertLessEqual(primary_buttons[16].winfo_rooty() + primary_buttons[16].winfo_height(),
                                 primary_canvas.winfo_rooty() + primary_canvas.winfo_height())
        finally:
            root.destroy()

    def test_native_dialog_focus_is_not_a_python_widget(self):
        root = tk.Tk()
        try:
            outer, inner = _scroll_surface(root, bg="#141922")
            outer.pack(fill="both", expand=True)
            tk.Button(inner, text="Safe").pack()
            root.update()
            original = root.focus_get
            errors = []
            root.report_callback_exception = lambda *error: errors.append(error)

            def native_dialog_focus():
                # Tcl's native system messagebox can have this path without a
                # Python widget. This is the actual Tkinter exception boundary.
                raise KeyError("__tk__messagebox")

            root.focus_get = native_dialog_focus
            schedule, _note_manual = root._galaxy_scroll_keyboard_policy
            schedule(surface=inner.master)
            schedule()
            root.update_idletasks()
            root.update()
            self.assertEqual(errors, [])
            root.focus_get = original
        finally:
            root.destroy()


if __name__ == "__main__":
    unittest.main()
