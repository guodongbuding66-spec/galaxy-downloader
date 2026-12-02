"""Exercise the real scroll and action layout helpers in Tk."""
from __future__ import annotations
import tkinter as tk
import unittest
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


if __name__ == "__main__":
    unittest.main()
