"""Navigate the actual compact workbench action in existing QA gates.

A hidden pane is never silently omitted from a coverage inventory. New
hardware-pointer/keyboard tests separately exercise the same real switch.
"""
from __future__ import annotations


def _switch(app):
    button = getattr(app, "_compact_workbench_switch", None)
    return button if button is not None and button.winfo_ismapped() else None


def select_view(app, view):
    switch = _switch(app)
    if switch is None:
        return False
    pane = app._compact_workbench_main if view == "workspace" else app._compact_workbench_queue
    other = app._compact_workbench_queue if view == "workspace" else app._compact_workbench_main
    if pane.winfo_ismapped():
        assert not other.winfo_ismapped()
        return False
    # The existing actual button must be enabled and physically hit-testable
    # before invoking its unchanged native command as an audit setup step.
    assert str(switch.cget("state")) != "disabled"
    x = switch.winfo_rootx() + switch.winfo_width() // 2
    y = switch.winfo_rooty() + switch.winfo_height() // 2
    assert app.winfo_containing(x, y) is switch
    switch.invoke()
    app.update()
    assert pane.winfo_ismapped() and not other.winfo_ismapped()
    return True


def ensure_target_view(app, widget):
    if _switch(app) is None:
        return
    target = str(widget)
    for view, pane in (("workspace", app._compact_workbench_main), ("queue", app._compact_workbench_queue)):
        if target == str(pane) or target.startswith(str(pane) + "."):
            select_view(app, view)
            return


def visible_workbench_views(app):
    if _switch(app) is None:
        yield "wide"
        return
    initial = "workspace" if app._compact_workbench_main.winfo_ismapped() else "queue"
    try:
        for view in ("workspace", "queue"):
            select_view(app, view)
            yield view
    finally:
        select_view(app, initial)
