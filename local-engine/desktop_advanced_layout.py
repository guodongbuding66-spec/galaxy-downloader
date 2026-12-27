"""Responsive presentation helpers for the native Advanced settings region.

The existing widgets/variables/commands stay intact. Layout follows measured
Tk requests and the actual panel width; there is only one scroll viewport.
"""
from __future__ import annotations

import math
import tkinter as tk
import tkinter.font as tkfont

from desktop_design_tokens import LAYOUT

CLOSED_TITLE = "高级下载设置  ›"
OPEN_TITLE = "高级下载设置  ▾"


def title_width(widget, font) -> int:
    measured = tkfont.Font(master=widget, font=font)
    return math.ceil(max(measured.measure(CLOSED_TITLE), measured.measure(OPEN_TITLE))
                     / max(1, measured.measure("0")))


def _listen(parent, layout) -> None:
    def configure(event=None):
        if event is None or event.widget is parent:
            width = parent.winfo_width() if event is None else event.width
            if width > 16:
                layout(width)

    parent.bind("<Configure>", configure, add="+")
    # Mapped parents already have an actual width; unmapped panels are
    # initialized by their first real Configure event.
    configure()


def wrap_label(parent, label) -> None:
    label.configure(justify="left", anchor="w")
    if label.winfo_manager() == "pack":
        label.pack_configure(fill="x", anchor="w")

    def fit(width):
        length = max(1, width - 4)
        if int(label.cget("wraplength") or 0) != length:
            label.configure(wraplength=length)

    # A card's width includes its own padding. The packed label's actual
    # allocation is the correct wrap limit after geometry has settled.
    def parent_fit(width):
        actual = label.winfo_width()
        fit(min(width, actual) if actual > 16 else width)

    _listen(parent, parent_fit)
    label.bind("<Configure>", lambda event: fit(event.width) if event.width > 16 else None, add="+")


def wrap_check(parent, check) -> None:
    measured = tkfont.Font(master=check, font=check.cget("font"))
    extra = max(0, check.winfo_reqwidth() - measured.measure(str(check.cget("text"))))
    if check.winfo_manager() == "pack":
        check.pack_configure(fill="x", anchor="w")

    def fit(width):
        length = max(1, width - extra - 4)
        if int(check.cget("wraplength") or 0) != length:
            check.configure(wraplength=length, justify="left", anchor="w")

    _listen(parent, fit)


def flow_controls(parent, controls, *, maximum: int | None = None) -> None:
    """Place natural-width buttons/checks in as many columns as fit."""
    widgets = tuple(controls)
    if not widgets:
        return
    gap = LAYOUT["inline"]
    max_columns = max(1, min(len(widgets), maximum or len(widgets)))
    natural = [w.winfo_reqwidth() for w in widgets]
    extras = []
    fonts = []

    def text_width(widget, font):
        variable = str(widget.cget("textvariable")) if "textvariable" in widget.keys() else ""
        text = str(widget.getvar(variable) if variable else widget.cget("text"))
        return max((font.measure(line) for line in text.splitlines()), default=0)

    for widget, width in zip(widgets, natural):
        if "wraplength" in widget.keys():
            font = tkfont.Font(master=widget, font=widget.cget("font"))
            fonts.append(font)
            extras.append(max(0, width - text_width(widget, font)))
        else:
            fonts.append(None)
            extras.append(None)
        if widget.winfo_manager() == "pack":
            widget.pack_forget()
    columns = 0

    def fit(width):
        nonlocal columns
        widths = [
            text_width(widget, font) + extra if font is not None else initial
            for widget, font, extra, initial in zip(widgets, fonts, extras, natural)
        ]
        desired = 1
        for count in range(max_columns, 1, -1):
            if sum(max(widths[col::count]) + gap for col in range(count)) <= width:
                desired = count
                break
        # Only a single control may need text wrapping on an especially
        # narrow pane. Preserve its native command, indicator and focus.
        for widget, original, extra in zip(widgets, widths, extras):
            if extra is not None:
                wrap = max(1, width - extra - gap) if desired == 1 and original + gap > width else 0
                if int(widget.cget("wraplength") or 0) != wrap:
                    widget.configure(wraplength=wrap, justify="left")
        if desired == columns:
            return
        columns = desired
        for index, widget in enumerate(widgets):
            widget.grid(row=index // columns, column=index % columns,
                        sticky="w", padx=(0, gap), pady=(0, LAYOUT["micro"]))

    # Keep the children mapped when the first viewport has not been sized.
    for index, widget in enumerate(widgets):
        widget.grid(row=index, column=0, sticky="w", pady=(0, LAYOUT["micro"]))
    _listen(parent, fit)
    # A status label or other textvariable may change without resizing the
    # whole parent. Re-evaluate on its real Configure event as well.
    for widget in widgets:
        widget.bind("<Configure>", lambda _event: fit(parent.winfo_width())
                    if parent.winfo_width() > 16 else None, add="+")


def section_columns(parent, left, right) -> None:
    # At high DPI prefer readable single-column sections over forcing
    # half-width groups. A fixed 320px at 100% scales with real font DPI.
    ratio = max(1.0, float(parent.tk.call("tk", "scaling")) / (96.0 / 72.0))
    minimum = round(320 * ratio)
    current = None

    def fit(width):
        nonlocal current
        two = width >= minimum * 2 + LAYOUT["section"]
        if two == current:
            return
        current = two
        parent.grid_columnconfigure(0, weight=1, uniform="advanced" if two else "")
        parent.grid_columnconfigure(1, weight=1 if two else 0, uniform="advanced" if two else "")
        left.grid(row=0, column=0, sticky="new", padx=(0, LAYOUT["inline"] if two else 0))
        right.grid(row=0 if two else 1, column=1 if two else 0, sticky="new",
                   padx=(LAYOUT["inline"] if two else 0, 0),
                   pady=(0 if two else LAYOUT["section"], 0))

    _listen(parent, fit)


def field_rows(parent, pairs, *, allow_two=False) -> None:
    """Keep labels adjacent to stretchable native inputs, wrap by pair."""
    pairs = tuple(pairs)
    gap = LAYOUT["inline"]
    wanted = [label.winfo_reqwidth() + field.winfo_reqwidth() + gap * 2 for label, field in pairs]
    min_pair = max(label.winfo_reqwidth() + 44 + gap for label, _ in pairs)
    for _, field in pairs:
        field.configure(width=1)
    mode = None

    def fit(width):
        nonlocal mode
        desired = "stack" if width < min_pair else ("two" if allow_two and width >= sum(wanted) else "one")
        if desired == mode:
            return
        mode = desired
        for col in range(len(pairs) * 2):
            parent.grid_columnconfigure(col, weight=0, minsize=0)
        for index, (label, field) in enumerate(pairs):
            if desired == "stack":
                label.grid(row=index * 2, column=0, sticky="w", pady=(gap if index else 0, 0))
                field.grid(row=index * 2 + 1, column=0, sticky="ew", padx=0, pady=(0, gap))
                parent.grid_columnconfigure(0, weight=1)
            else:
                col = 2 * index if desired == "two" else 0
                row = 0 if desired == "two" else index
                label.grid(row=row, column=col, sticky="w", pady=(gap if row else 0, 0))
                field.grid(row=row, column=col + 1, sticky="ew", padx=(gap, gap if desired == "two" and index == 0 else 0),
                           pady=(gap if row else 0, 0))
                parent.grid_columnconfigure(col + 1, weight=1, minsize=44)

    # An initial one-pair-per-row layout is safe before a Configure event.
    for index, (label, field) in enumerate(pairs):
        label.grid(row=index, column=0, sticky="w")
        field.grid(row=index, column=1, sticky="ew", padx=(gap, 0))
    parent.grid_columnconfigure(1, weight=1)
    _listen(parent, fit)


def _text_action_pair(parent, text, action) -> None:
    """Reflow a hook's existing description and single action/entry."""
    if getattr(parent, "_galaxy_advanced_pair", False):
        return
    parent._galaxy_advanced_pair = True
    action_width = action.winfo_reqwidth()
    ratio = max(1.0, float(parent.tk.call("tk", "scaling")) / (96.0 / 72.0))
    mode = None
    gap = LAYOUT["inline"]
    for label in text.winfo_children():
        if isinstance(label, tk.Label):
            wrap_label(text, label)

    def fit(width):
        nonlocal mode
        # Reserve the action first, with sufficient remaining description
        # width. On small screens, stack rather than cropping either.
        side = width >= action_width + round(180 * ratio) + gap
        if side == mode:
            return
        mode = side
        text.pack_forget()
        action.pack_forget()
        if isinstance(action, tk.Entry):
            # Keep a readable input on narrow screens; its value/scrolling
            # behavior and all save actions remain unchanged.
            action.configure(width=12 if side else 1)
        if side:
            action.pack(side="right", anchor="n", padx=(gap, 0))
            text.pack(side="left", fill="x", expand=True)
        else:
            text.pack(fill="x")
            action.pack(anchor="w", fill="x" if isinstance(action, tk.Entry) else "none",
                        pady=(gap, 0))

    _listen(parent, fit)


def reflow_hook_cards(panel) -> None:
    """Adapt known presentation shapes added by installed after-build hooks.

    No hook behavior is changed; inspect only existing widget types and
    pack geometry. The description+action and bandwidth footer are ordinary
    local UI, independent of which feature opens on activation.
    """
    for card in panel.winfo_children():
        if not isinstance(card, tk.Frame):
            continue
        # Hook cards lead with a divider and a description/action pair,
        # or a divider followed by a description/entry row and footer.
        children = card.winfo_children()
        if len(children) < 2 or not isinstance(children[0], tk.Frame):
            continue
        lead = children[0]
        if lead.winfo_children() or lead.winfo_manager() != "pack":
            continue
        containers = [card] + [child for child in children[1:] if isinstance(child, tk.Frame)]
        for parent in containers:
            widgets = parent.winfo_children()
            texts = [w for w in widgets if isinstance(w, tk.Frame) and w.winfo_children()
                     and all(isinstance(child, tk.Label) for child in w.winfo_children())]
            actions = [w for w in widgets if isinstance(w, (tk.Button, tk.Entry))]
            if len(texts) == len(actions) == 1 and all(w.winfo_manager() == "pack" for w in (*texts, *actions)):
                _text_action_pair(parent, texts[0], actions[0])
            elif (len(widgets) >= 2 and any(isinstance(w, tk.Button) for w in widgets)
                  and all(isinstance(w, (tk.Label, tk.Button)) and w.winfo_manager() == "pack" for w in widgets)):
                flow_controls(parent, widgets)
