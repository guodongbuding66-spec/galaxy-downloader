from __future__ import annotations

"""Shared native Desktop UI facade backed by the runtime design-token registry."""

import sys
import tkinter as tk
import tkinter.font as tkfont
from typing import Callable

import _desktop_ui_impl as _impl
from desktop_design_tokens import (
    ACCENT,
    ACCENT_HOVER,
    BG,
    BORDER,
    BORDER_SOFT,
    COLOR,
    CONTROL,
    CYAN,
    DANGER,
    DANGER_HOVER,
    FOCUS,
    MUTED,
    PANEL,
    PANEL_2,
    PANEL_3,
    SUBTLE,
    SUCCESS,
    TEXT,
    TYPE,
    WARNING,
    font,
    target_padding,
)

_RUNTIME_ALIASES = {
    "BG": BG,
    "PANEL": PANEL,
    "PANEL_2": PANEL_2,
    "PANEL_3": PANEL_3,
    "BORDER": BORDER,
    "BORDER_SOFT": BORDER_SOFT,
    "TEXT": TEXT,
    "MUTED": MUTED,
    "SUBTLE": SUBTLE,
    "ACCENT": ACCENT,
    "ACCENT_HOVER": ACCENT_HOVER,
    "CYAN": CYAN,
    "SUCCESS": SUCCESS,
    "DANGER": DANGER,
    "DANGER_HOVER": DANGER_HOVER,
    "WARNING": WARNING,
}
for _name, _value in _RUNTIME_ALIASES.items():
    setattr(_impl, _name, _value)

DANGER_CONTRAST = COLOR["danger_contrast"]
SECONDARY_HOVER = COLOR["secondary_hover"]
FONT_FAMILY = str(TYPE["family"])
BUTTON_PAD_X = int(CONTROL["button_pad_x"])
BUTTON_PAD_Y = int(CONTROL["button_pad_y"])
BUTTON_COMPACT_PAD_X = int(CONTROL["button_compact_pad_x"])
BUTTON_COMPACT_PAD_Y = int(CONTROL["button_compact_pad_y"])
FOCUS_RING_WIDTH = int(CONTROL["focus_ring_width"])

_TYPE_SIZE_BY_LEGACY = {
    7: int(TYPE["caption"]),
    8: int(TYPE["body_sm"]),
    9: int(TYPE["body"]),
    10: int(TYPE["title_sm"]),
    16: int(TYPE["title"]),
    17: int(TYPE["brand"]),
    18: int(TYPE["display"]),
}


class ActionButton(_impl.ActionButton):
    """Native button with 44px target, visible focus, hover and press feedback."""

    def __init__(
        self,
        master,
        *,
        text: str,
        command: Callable[[], None],
        kind: str = "secondary",
        width: int | None = None,
        compact: bool = False,
    ) -> None:
        self._space_armed = False
        self._space_release_call: str | None = None
        super().__init__(master, text=text, command=command, kind=kind, width=width, compact=compact)
        button_font = font("body_sm" if compact else "body", bold=True)
        try:
            line_height = int(tkfont.Font(master=self, font=button_font).metrics("linespace"))
        except (tk.TclError, RuntimeError):
            line_height = max(1, int(TYPE["body_sm" if compact else "body"]) * 2)
        self._normal_padx = BUTTON_COMPACT_PAD_X if compact else BUTTON_PAD_X
        self._normal_pady = target_padding(line_height, compact=compact)
        self._outline = BORDER if kind in {"secondary", "danger"} else self._base
        self.configure(
            font=button_font,
            padx=self._normal_padx,
            pady=self._normal_pady,
            # Let Tk test disabled state before including a Button in traversal.
            # Explicit True bypasses this native check, even on disabled buttons.
            takefocus="",
            relief="flat",
            bd=1,
            highlightthickness=FOCUS_RING_WIDTH,
            highlightbackground=self._outline,
            highlightcolor=FOCUS,
        )
        self.bind("<ButtonPress-1>", self._mouse_press, add="+")
        self.bind("<ButtonRelease-1>", self._native_release, add="+")
        self.bind("<FocusIn>", lambda _event: self.configure(highlightbackground=FOCUS), add="+")
        self.bind("<FocusOut>", self._focus_out, add="+")
        self.bind("<KeyPress-space>", self._space_press, add="+")
        self.bind("<KeyRelease-space>", self._space_release, add="+")
        self.bind("<<Invoke>>", self._virtual_invoke, add="+")
        self.bind("<Unmap>", lambda _event: self._cancel_space(), add="+")
        self.bind("<Destroy>", lambda _event: self._cancel_space(reset_visual=False), add="+")

    def configure(self, cnf=None, **kw):
        result = super().configure(cnf, **kw)
        state = kw.get("state", cnf.get("state") if isinstance(cnf, dict) else None)
        if state == "disabled":
            self._cancel_space()
            if str(self.tk.call("focus")) == str(self):
                # Busy/refresh may change several buttons together. Wait until all
                # states settle; never reclaim focus after activation or another click.
                self._root().after_idle(self._release_disabled_focus)
        return result

    config = configure

    def _release_disabled_focus(self) -> None:
        try:
            if (not self.winfo_exists() or str(self["state"]) != "disabled" or
                    str(self.tk.call("focus")) != str(self)):
                return
            top = str(self.winfo_toplevel())
            grab = str(self.tk.call("grab", "current", self) or "")
            if grab and str(self.tk.call("winfo", "toplevel", grab)) != top:
                return
            # Tcl may return a native popup widget without a Python wrapper.
            target = str(self.tk.call("tk_focusNext", self) or "")
            if not target or target == str(self) or str(self.tk.call("winfo", "toplevel", target)) != top:
                target = top
            self.tk.call("focus", target)
        except tk.TclError:
            # The window or Tcl interpreter can be closing at idle.
            return

    def _pointer_inside(self) -> bool:
        try:
            if not self.winfo_viewable():
                return False
            x, y = self.winfo_pointerxy()
            return str(self.tk.call("winfo", "containing", "-displayof", self, x, y)) == str(self)
        except tk.TclError:
            return False

    def state(self, spec: list[str] | tuple[str, ...]) -> tuple[str, ...]:
        was_disabled = "!disabled" in spec and str(self["state"]) == "disabled"
        result = super().state(spec)
        # Enabling beneath a stationary pointer does not generate a new
        # <Enter>. Paint the actual hover once, without changing activation.
        if was_disabled and "disabled" not in result and self._pointer_inside():
            self.configure(bg=self._hover)
        return result

    def set_kind(self, kind: str) -> None:
        """Change visual priority without recreating a command or focus target."""
        if kind == self._kind:
            return
        palette = {
            "primary": (COLOR["button_primary"], COLOR["button_primary_text"], COLOR["button_primary_hover"]),
            "danger": (COLOR["button_danger"], COLOR["button_danger_text"], COLOR["button_danger_hover"]),
            "secondary": (PANEL_3, TEXT, COLOR["secondary_hover"]),
            "ghost": (PANEL, MUTED, PANEL_2),
        }
        self._base, foreground, self._hover = palette[kind]
        self._kind = kind
        self._outline = BORDER if kind in {"secondary", "danger"} else self._base
        disabled = str(self["state"]) == "disabled"
        # A priority change is visual only: preserve the physically hovered
        # color and the held Space cue, without touching focus or relief.
        fill = COLOR["button_disabled"] if disabled else (
            self._hover if self._space_armed or self._pointer_inside() else self._base
        )
        outline = COLOR["button_disabled"] if disabled else (FOCUS if str(self.tk.call("focus")) == str(self) else self._outline)
        self.configure(bg=fill, fg=foreground, activeforeground=foreground,
                       activebackground=fill if disabled else self._hover,
                       highlightbackground=outline)

    def _activation_allowed(self, *, require_focus: bool) -> bool:
        try:
            if not self.winfo_viewable() or str(self["state"]) == "disabled":
                return False
            if require_focus and str(self.tk.call("focus")) != str(self):
                return False
            grab = str(self.tk.call("grab", "current", self) or "")
            return not grab or str(self.tk.call("winfo", "toplevel", grab)) == str(self.winfo_toplevel())
        except tk.TclError:
            return False

    def _cancel_space_release(self) -> None:
        callback = self._space_release_call
        self._space_release_call = None
        if callback is not None:
            try:
                self._root().after_cancel(callback)
            except tk.TclError:
                pass

    def _reset_key_visual(self) -> None:
        try:
            if not self.winfo_exists():
                return
            if str(self["state"]) == "disabled":
                self.configure(relief="flat")
                return
            self.configure(relief="flat", bg=self._hover if self._pointer_inside() else self._base)
        except tk.TclError:
            pass

    def _cancel_space(self, *, reset_visual=True) -> None:
        armed = self._space_armed
        self._space_armed = False
        self._cancel_space_release()
        if armed and reset_visual:
            self._reset_key_visual()

    def _focus_out(self, _event=None) -> None:
        self._cancel_space()
        try:
            self.configure(highlightbackground=self._outline if str(self["state"]) != "disabled" else COLOR["button_disabled"])
        except tk.TclError:
            pass

    def _space_press(self, _event=None):
        # The stock Tk Button class captures state/relief on keypress, then
        # blindly restores them and invokes 100 ms later. A disable or a
        # focus/window change during that delay must not revive a control.
        # Own the Space gesture and never dispatch that delayed class binding.
        if self._activation_allowed(require_focus=True):
            self._cancel_space_release()  # coalesce X11 autorepeat pairs
            if not self._space_armed:
                self._space_armed = True
                self._native_press()
        else:
            self._cancel_space()
        return "break"

    def _space_release(self, _event=None):
        if self._space_armed:
            self._cancel_space_release()
            if self._activation_allowed(require_focus=True):
                # X11 can deliver an autorepeat release/press pair together.
                # Commit only at idle, after any pending disable/focus event.
                self._space_release_call = self._root().after_idle(self._commit_space)
            else:
                self._cancel_space()
        return "break"

    def _commit_space(self) -> None:
        self._space_release_call = None
        activate = self._space_armed and self._activation_allowed(require_focus=True)
        self._cancel_space()
        if activate:
            self.invoke()

    def _virtual_invoke(self, _event=None):
        # Accessibility's programmatic activation remains a single native
        # invocation, without the stock class's stale timer.
        self._cancel_space()
        if self._activation_allowed(require_focus=False):
            self.invoke()
        return "break"

    def _mouse_press(self, event=None) -> None:
        # Native mouse bindings still own click and drag cancellation.
        self._cancel_space()
        self._native_press(event)

    def _native_press(self, _event=None) -> None:
        if str(self["state"]) != "disabled":
            # A native pressed color/relief cue gives feedback without
            # changing the requested geometry or moving adjacent controls.
            self.configure(bg=self._hover, relief="sunken")

    def _native_release(self, event=None) -> None:
        if str(self["state"]) == "disabled":
            return
        inside = True if event is None or not hasattr(event, "x") else False
        if event is not None and hasattr(event, "x"):
            try:
                inside = 0 <= event.x < self.winfo_width() and 0 <= event.y < self.winfo_height()
            except tk.TclError:
                inside = False
        self.configure(
            bg=self._hover if inside else self._base,
            relief="flat",
        )


def _resolve_type_size(size: int | str) -> int:
    if isinstance(size, str):
        if size not in TYPE or size == "family":
            raise KeyError(f"unknown type token: {size}")
        return int(TYPE[size])
    numeric = int(size)
    return int(_TYPE_SIZE_BY_LEGACY.get(numeric, numeric))


def _label(master, text: str | None = None, *, variable=None, size=9, weight="normal", color=TEXT, bg=PANEL, **kwargs):
    token_size = _resolve_type_size(size)
    widget = _ORIGINAL_LABEL(master, text, variable=variable, size=token_size, weight=weight, color=color, bg=bg, **kwargs)
    widget.configure(font=(FONT_FAMILY, token_size, weight))
    return widget


def _entry(master, variable: tk.Variable, width: int) -> tk.Entry:
    widget = _ORIGINAL_ENTRY(master, variable, width)
    widget.configure(font=font("body_sm"), takefocus=True, highlightthickness=FOCUS_RING_WIDTH, highlightbackground=BORDER, highlightcolor=FOCUS)
    return widget


def _check(master, text: str, variable: tk.BooleanVar) -> tk.Checkbutton:
    widget = _ORIGINAL_CHECK(master, text, variable)
    widget.configure(font=font("body_sm"), takefocus=True, highlightthickness=FOCUS_RING_WIDTH, highlightbackground=PANEL_2, highlightcolor=FOCUS)
    return widget


_ORIGINAL_LABEL = _impl._label
_ORIGINAL_ENTRY = _impl._entry
_ORIGINAL_CHECK = _impl._check
_impl.ActionButton = ActionButton
_impl._label = _label
_impl._entry = _entry
_impl._check = _check

SPONSOR_LABELS = _impl.SPONSOR_LABELS
WEBSITE_URL = _impl.WEBSITE_URL
_BASE_INSTALL_DESKTOP_UI = _impl.install_desktop_ui


def install_desktop_ui(engine_module):
    window_cls = _BASE_INSTALL_DESKTOP_UI(engine_module)
    from desktop_native_v17 import install_native_desktop_v17
    return install_native_desktop_v17(engine_module, sys.modules[__name__])


def __getattr__(name: str):
    try:
        return getattr(_impl, name)
    except AttributeError as exc:
        raise AttributeError(f"module 'desktop_ui' has no attribute {name!r}") from exc


def run_self_test() -> None:
    for name, expected in _RUNTIME_ALIASES.items():
        assert getattr(_impl, name) == expected
    assert BG == COLOR["bg"]
    assert ACCENT == COLOR["accent"]
    assert DANGER_CONTRAST == COLOR["danger_contrast"]
    assert BUTTON_PAD_X == CONTROL["button_pad_x"]
    assert FONT_FAMILY == TYPE["family"]
    assert FOCUS_RING_WIDTH == CONTROL["focus_ring_width"]
    assert CONTROL["target_min"] >= 44
    assert FOCUS_RING_WIDTH >= 2
    assert _impl.ActionButton is ActionButton
    assert _impl._label is _label
    assert _impl._entry is _entry
    assert _impl._check is _check
    assert __getattr__("_divider") is _impl._divider
    assert __getattr__("_section_title") is _impl._section_title
    assert issubclass(ActionButton, tk.Button)
    assert _TYPE_SIZE_BY_LEGACY[8] == TYPE["body_sm"]
    assert _TYPE_SIZE_BY_LEGACY[9] == TYPE["body"]
    assert _TYPE_SIZE_BY_LEGACY[17] == TYPE["brand"]
    assert _TYPE_SIZE_BY_LEGACY[18] == TYPE["display"]
    assert _resolve_type_size("body_sm") == TYPE["body_sm"]
    assert _resolve_type_size("title") == TYPE["title"]
    assert _resolve_type_size(9) == TYPE["body"]
    assert target_padding(16) >= BUTTON_PAD_Y
    assert callable(install_desktop_ui)


if __name__ == "__main__":
    run_self_test()
    print("Desktop UI token facade self-test passed")
