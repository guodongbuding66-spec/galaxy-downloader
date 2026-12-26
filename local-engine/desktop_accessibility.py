from __future__ import annotations

import os
import tkinter as tk
from tkinter import ttk
from collections.abc import Iterator
from typing import Any

_REDUCED_MOTION_VALUES = frozenset({"1", "true", "yes", "on", "reduce", "reduced"})


def reduced_motion_requested(environ: dict[str, str] | None = None) -> bool:
    """Return the explicit reduced-motion preference for Desktop UI.

    Galaxy's Tk desktop intentionally avoids decorative animation. This flag is
    still exposed as a runtime contract so future motion must opt out when the
    user requests reduced motion. The environment override is deterministic on
    Windows/macOS/Linux and works for portable builds where a desktop settings
    service may be unavailable.
    """
    values = os.environ if environ is None else environ
    raw = str(values.get("GALAXY_REDUCE_MOTION") or values.get("REDUCE_MOTION") or "").strip().lower()
    return raw in _REDUCED_MOTION_VALUES


def _walk_widgets(widget: tk.Misc) -> Iterator[tk.Misc]:
    for child in widget.winfo_children():
        # A nested Toplevel is another window, not a candidate control in
        # this dialog's own focus traversal.
        if isinstance(child, tk.Toplevel):
            continue
        yield child
        yield from _walk_widgets(child)


def _widget_accepts_focus(widget: tk.Misc) -> bool:
    try:
        state = str(widget.cget("state")) if "state" in widget.keys() else "normal"
        if isinstance(widget, ttk.Widget) and widget.instate(("disabled",)):
            return False
    except tk.TclError:
        return False
    if state in {"disabled", "hidden"}:
        return False
    try:
        takefocus = str(widget.cget("takefocus")) if "takefocus" in widget.keys() else ""
    except tk.TclError:
        return False
    if takefocus in {"0", "false", "False"}:
        return False
    return isinstance(widget, (tk.Entry, tk.Button, tk.Checkbutton, tk.Radiobutton, tk.Listbox, tk.Text, tk.Scale, tk.Spinbox, tk.Canvas)) or bool(takefocus)


def focus_first_control(dialog: tk.Misc) -> tk.Misc | None:
    """Focus the first enabled keyboard-focusable descendant, if any."""
    for widget in _walk_widgets(dialog):
        if not _widget_accepts_focus(widget):
            continue
        try:
            if not widget.winfo_viewable():
                continue
            widget.focus_set()
            return widget
        except tk.TclError:
            continue
    return None


def _invoke_dialog_close(top: tk.Toplevel) -> None:
    callback = getattr(top, "_galaxy_escape_handler", None)
    if callable(callback):
        callback()
        return
    # Respect a dialog's WM_DELETE_WINDOW handler so Escape follows the same
    # cleanup path as the window close button (important for transfer sessions,
    # worker handles, temporary servers, and other resource-owning dialogs).
    try:
        protocol_command = str(top.protocol("WM_DELETE_WINDOW") or "").strip()
    except tk.TclError:
        protocol_command = ""
    if protocol_command:
        # The WM protocol is a Tcl script (normally a Python-registered
        # command); execute it the same way the window manager would.
        top.tk.eval(protocol_command)
    else:
        top.destroy()


def _has_specific_escape_binding(widget: tk.Misc) -> bool:
    """Do not override a widget, class or dialog's own Escape semantics.

    Tk dispatches widget/class/toplevel tags before "all". Some intentional
    handlers return None (e.g. clear the music search), so merely waiting for
    a Tcl "break" is insufficient. Leave that event to the specific binding,
    including native popup/selection cancellation.
    """
    for tag in widget.bindtags():
        if tag == "all":
            continue
        script = str(widget.tk.call("bind", tag, "<Escape>"))
        # Tk Entry, TEntry and Text intentionally bind Escape to the
        # comment-only script "# nothing" to suppress literal text input.
        # That is not a user-facing cancel action; permit the fallback.
        if any(line.strip() and not line.lstrip().startswith("#")
               for line in script.splitlines()):
            return True
    return False


def _current_grab(widget: tk.Misc) -> tuple[str, str] | None:
    """Return the exact Tk grab path and owning Toplevel on this display.

    Query Tcl paths directly: native combobox/menu popdowns may have no
    corresponding Python widget, so Python grab_current() can raise KeyError.
    """
    path = str(widget.tk.call("grab", "current", str(widget)))
    if not path:
        return None
    return path, str(widget.tk.call("winfo", "toplevel", path))


def _schedule_grab_owner_focus(widget: tk.Misc, grab: tuple[str, str]) -> None:
    if grab[0] != grab[1]:
        return
    try:
        # Tcl-only native menus/popdowns have no Python Toplevel to focus.
        modal = widget._root().nametowidget(grab[0])
        if isinstance(modal, tk.Toplevel):
            _schedule_initial_focus(modal)
    except (KeyError, tk.TclError):
        return


def close_dialog_from_escape(event: Any) -> str | None:
    """Fallback for a plain Escape unclaimed by the focused widget/dialog."""
    widget = getattr(event, "widget", None)
    if not isinstance(widget, tk.Misc):
        # Tcl-only widgets (e.g. parts of native menus/popdowns) must not be
        # dismissed by the Galaxy fallback.
        return None
    try:
        if not widget.winfo_exists():
            return None
        top = widget.winfo_toplevel()
        if not top.winfo_exists():
            return None
        grab = _current_grab(widget)
        if grab is not None:
            grabbed_path, grabbed_top = grab
            target = str(widget)
            if grabbed_top != str(top) or not (
                target == grabbed_path or target.startswith(grabbed_path + ".")
            ):
                # A modal/popup is in charge. A stale focus in its parent or
                # peer cannot send that other window through WM_DELETE.
                # A late grab (after Map) can recover its keyboard owner
                # safely without replaying this key into a different window.
                if grabbed_top != str(top):
                    _schedule_grab_owner_focus(widget, grab)
                return None
        if not isinstance(top, tk.Toplevel):
            return None
        if bool(getattr(top, "_galaxy_escape_disabled", False)):
            return None
        # Preserve modified shortcuts; X11 Mod2 is commonly Num Lock.
        state = getattr(event, "state", 0)
        modifier_mask = 0xED  # Shift, Control, Mod1, Mod3/4/5; not Lock/Mod2
        system = top.tk.call("tk", "windowingsystem")
        if system == "aqua":
            modifier_mask |= 0x10  # Option
        elif system == "win32":
            modifier_mask |= 0x20000  # Alt
        if isinstance(state, int) and state & modifier_mask:
            return None
        if _has_specific_escape_binding(widget):
            return None
        # A close handler can pump the event loop to confirm/dispose work.
        # Do not reenter the same dialog's cleanup on a queued Escape.
        if getattr(top, "_galaxy_escape_closing", False):
            return "break"
        top._galaxy_escape_closing = True
        try:
            _invoke_dialog_close(top)
        finally:
            top._galaxy_escape_closing = False
    except (KeyError, tk.TclError):
        return None
    return "break"


def _focus_initial_if_active(dialog: tk.Toplevel) -> None:
    dialog._galaxy_initial_focus_pending = False
    if getattr(dialog, "_galaxy_initial_focus_disabled", False):
        return
    try:
        if (not dialog.winfo_exists() or not dialog.winfo_viewable()
                or dialog._root().nametowidget(str(dialog)) is not dialog):
            # A same-path replacement must not inherit a destroyed dialog's
            # pending callback.
            return
        focused = dialog.focus_get()
        if focused is None:
            # Another application is active. Even an app-local grab is not
            # permission to steal the operating system's keyboard focus.
            return
        grab = _current_grab(dialog)
        if grab is not None and grab[1] != str(dialog):
            return
        if focused.winfo_toplevel() != dialog:
            # Ordinary background Map is not permission to take focus.
            # A grab on this Toplevel is an explicit modal contract: if this
            # interpreter is already active, move its keyboard into the
            # modal instead of leaving the now-blocked parent as target.
            if grab != (str(dialog), str(dialog)):
                return
            previous = dialog.focus_lastfor()
            if (previous is not None and previous != dialog
                    and previous.winfo_toplevel() == dialog
                    and previous.winfo_viewable() and _widget_accepts_focus(previous)):
                previous.focus_set()
                dialog._galaxy_initial_focus_done = True
            elif focus_first_control(dialog) is not None:
                dialog._galaxy_initial_focus_done = True
            else:
                # Even a buttonless modal owns the keyboard while grabbed.
                dialog.focus_set()
            return
        if focused != dialog:
            # A user/dialog has already selected an input/reader control.
            dialog._galaxy_initial_focus_done = True
        elif (not getattr(dialog, "_galaxy_initial_focus_done", False)
              and focus_first_control(dialog) is not None):
            dialog._galaxy_initial_focus_done = True
    except (AttributeError, KeyError, tk.TclError):
        return


def _schedule_initial_focus(dialog: tk.Toplevel) -> None:
    if (getattr(dialog, "_galaxy_initial_focus_disabled", False)
            or getattr(dialog, "_galaxy_initial_focus_pending", False)):
        return
    try:
        if (getattr(dialog, "_galaxy_initial_focus_done", False)
                and _current_grab(dialog) != (str(dialog), str(dialog))):
            return
        dialog._galaxy_initial_focus_pending = True
        # Register on the interpreter's root, not a transient Toplevel: the
        # dialog may be destroyed before idle. Recheck existence/activation.
        dialog._root().after_idle(lambda: _focus_initial_if_active(dialog))
    except tk.TclError:
        dialog._galaxy_initial_focus_pending = False


def _focus_dialog_on_map(event: Any) -> None:
    """Schedule one initial focus check on Map / first actual activation."""
    dialog = getattr(event, "widget", None)
    if isinstance(dialog, tk.Toplevel):
        _schedule_initial_focus(dialog)


def _focus_dialog_on_activation(event: Any) -> None:
    """Observe the actual focused descendant, not only Toplevel-class events."""
    widget = getattr(event, "widget", None)
    if not isinstance(widget, tk.Misc):
        return
    try:
        dialog = widget.winfo_toplevel()
        grab = _current_grab(widget)
        if grab is not None and grab[1] != str(dialog):
            # The active app just received FocusIn through an underlying
            # window. Redirect the app-local keyboard to its real modal.
            _schedule_grab_owner_focus(widget, grab)
            return
        if not isinstance(dialog, tk.Toplevel):
            return
        if widget != dialog and dialog.focus_get() == widget:
            # Explicit focus_set()/keyboard/mouse selection has won. Do not
            # replace that choice if focus later returns to the Toplevel.
            dialog._galaxy_initial_focus_done = True
            return
        _schedule_initial_focus(dialog)
    except (KeyError, tk.TclError):
        return


def configure_dialog_accessibility(
    dialog: tk.Toplevel,
    *,
    close_handler=None,
    focus_initial: bool = True,
) -> tk.Toplevel:
    """Configure a dialog without replacing its existing key bindings."""
    if close_handler is not None:
        dialog._galaxy_escape_handler = close_handler
    if not focus_initial:
        dialog._galaxy_initial_focus_disabled = True
    install_desktop_accessibility(dialog._root())
    if focus_initial:
        _schedule_initial_focus(dialog)
    return dialog


def install_desktop_accessibility(window: tk.Misc) -> None:
    """Install one per-interpreter keyboard/motion contract for Toplevels."""
    if isinstance(window, tk.Misc):
        window = window._root()
    if bool(getattr(window, "_galaxy_accessibility_installed", False)):
        return
    window._galaxy_accessibility_installed = True  # type: ignore[attr-defined]
    window._galaxy_reduced_motion = reduced_motion_requested()  # type: ignore[attr-defined]
    # Tk child bindtags contain the containing Toplevel's *instance path*,
    # not its "Toplevel" class. An "all" fallback reaches the actual focused
    # child while leaving specific handlers first in dispatch order.
    window.bind_all("<Escape>", close_dialog_from_escape, add="+")
    window.bind_class("Toplevel", "<Map>", _focus_dialog_on_map, add="+")
    window.bind_all("<FocusIn>", _focus_dialog_on_activation, add="+")


def run_self_test() -> None:
    assert reduced_motion_requested({"GALAXY_REDUCE_MOTION": "1"})
    assert reduced_motion_requested({"REDUCE_MOTION": "true"})
    assert reduced_motion_requested({"GALAXY_REDUCE_MOTION": "YES"})
    assert not reduced_motion_requested({})
    assert not reduced_motion_requested({"GALAXY_REDUCE_MOTION": "0"})
    assert close_dialog_from_escape(object()) is None
