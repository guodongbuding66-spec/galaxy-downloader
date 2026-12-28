"""Fresh, isolated runtime paths for native UI fixtures.

A GALAXY_HOME by itself does not select installed mode. Mark a brand-new test
root as initialized so runtime migration cannot read an existing portable
application's state from beside its source files. The marker is never created
inside a pre-existing root.
"""
from __future__ import annotations

import json
from pathlib import Path
import sys

# CI invokes tests directly, without an inherited application PYTHONPATH.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "local-engine"))

from runtime_storage import KNOWN_STATE_FILES, STATE_IMPORT_LEDGER, STATE_IMPORT_LEDGER_VERSION


def isolated_runtime(root: Path) -> dict[str, str]:
    root.mkdir(parents=True,exist_ok=False)
    state = root / "state"
    state.mkdir()
    (state / STATE_IMPORT_LEDGER).write_text(json.dumps({
        "version":STATE_IMPORT_LEDGER_VERSION,
        "files":list(KNOWN_STATE_FILES),
    }),encoding="utf-8")
    return {"GALAXY_HOME":str(root),"GALAXY_PORTABLE":"0"}


class TaskCenterProjectionGeometryMismatch(AssertionError):
    """Only a measured fit/width mismatch of an exact or honest projected value."""


def task_center_model_values(tree, iid) -> tuple[str, ...]:
    """Validate the actual widget and return its exact, unclipped public model.

    Keep old identity tests meaningful after presentation-only ellipsis.
    Non-projected values still match literally. A reliably fitting short
    field must also remain literal; an overflowing one must be an honest
    cluster-safe omission within the independently measured native budget.
    The dedicated real readability gate exercises unreliable native glyphs
    and the exact issued-code disclosure through both mouse and keyboard.
    """
    import tkinter as tk
    from tkinter import ttk, font as tkfont
    import unicodedata

    raw = tree.winfo_toplevel()._task_center_row_values(iid)
    assert raw is not None and tree.exists(iid), iid
    raw = tuple(map(str, raw))
    shown = tuple(map(str, tree.item(iid, "values")))
    assert len(raw) == len(shown) == 6, (iid, raw, shown)
    style_font = ttk.Style(tree).lookup(tree.cget("style"), "font")
    signature = (str(style_font), float(tree.tk.call("tk", "scaling")))
    cached = getattr(tree, "_qa_task_center_metrics", None)
    if cached is None or cached[0] != signature:
        metric = tkfont.Font(master=tree, font=style_font)
        cached = [signature, metric, {}]
        tree._qa_task_center_metrics = cached
    _, metric, advances = cached
    line = metric.metrics("linespace")
    columns = tuple(tree["columns"])

    def measured(value):
        if value in advances:
            return advances[value]
        nominal = metric.measure(value)
        suspect = any(c in ("\u200d", "\ufe0f") or (ord(c) >= 0x2600 and unicodedata.category(c) == "So") for c in value)
        result = nominal if not value or 0 < nominal <= max(64, len(value) * line * 4) else None
        if value and (suspect or result is None):
            # Independent same-font, transient Label checks fallback
            # rather than interpreting negative width as fit or leaving a
            # hidden test widget behind in the real layout.
            probe = tk.Label(tree.winfo_toplevel(), font=style_font, bd=0, padx=0, pady=0,
                             highlightthickness=0, wraplength=0, takefocus=False)
            try:
                samples = []
                for _ in range(3):
                    nom = metric.measure(value)
                    probe.configure(text=value)
                    samples.append((nom, probe.winfo_reqwidth(), probe.winfo_reqheight()))
                result = max(samples[0][:2]) if len(set(samples)) == 1 and all(
                    0 < n <= max(64, len(value) * line * 4) and w > 0
                    and abs(n - w) <= 2 and line - 2 <= h <= line + 8 for n,w,h in samples) else None
            finally:
                probe.destroy()
        if len(advances) >= 8192:
            advances.clear()
        advances[value] = result
        return result

    def boundary(value, index):
        if index in (0, len(value)):
            return True
        left, right = value[index-1], value[index]
        if left == "\u200d" or right == "\u200d" or unicodedata.category(right).startswith("M") or 0x1f3fb <= ord(right) <= 0x1f3ff:
            return False
        if 0x1f1e6 <= ord(left) <= 0x1f1ff and 0x1f1e6 <= ord(right) <= 0x1f1ff:
            j = index-1
            while j >= 0 and 0x1f1e6 <= ord(value[j]) <= 0x1f1ff:
                j -= 1
            if (index-j-1) % 2:
                return False
        return True

    def honest_ellipsis(original, visible):
        return any(original.startswith(visible[:i]) and original.endswith(visible[i+1:])
                   and len(visible)-1 < len(original)
                   and boundary(original,i) and boundary(original,len(original)-len(visible[i+1:]))
                   for i, letter in enumerate(visible) if letter == "…")

    for index, (original, visible) in enumerate(zip(raw, shown)):
        if index not in (1, 4, 5):
            assert visible == original, (iid, index, original, visible)
            continue
        budget = int(tree.column(columns[index], "width")) - 16
        original_width, visible_width = measured(original), measured(visible)
        if original_width is not None and original_width <= budget:
            if visible != original and honest_ellipsis(original, visible):
                raise TaskCenterProjectionGeometryMismatch((iid, original, visible, original_width, budget))
            assert visible == original, (iid, original, visible, original_width, budget)
        else:
            if not (visible_width is not None and 0 < visible_width <= budget):
                if visible == original or honest_ellipsis(original, visible):
                    raise TaskCenterProjectionGeometryMismatch((iid, original, visible, visible_width, budget))
            assert visible_width is not None and 0 < visible_width <= budget, (iid, original, visible, visible_width, budget)
            assert honest_ellipsis(original, visible), (iid, original, visible)
    return raw
