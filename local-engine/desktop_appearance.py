"""User-selected native chrome, read before Tk widgets capture palette values.

The preference belongs to the active runtime (portable or installed). Choosing
an appearance never restarts a window or changes a running download.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import stat
import tempfile

from platform_paths import resolve_platform_paths

MODES = ("dark", "light")
DEFAULT_MODE = "dark"
FILENAME = "desktop-appearance.json"
_MAX_SIZE = 256


def preference_path() -> Path:
    # Exactly the same pure path resolution as engine's startup. No import of
    # engine/Tk, migration, mkdir or environment mutation while loading tokens.
    return resolve_platform_paths(source_file=__file__).state_dir / FILENAME


def _ordinary(info) -> bool:
    return (stat.S_ISREG(info.st_mode) and info.st_nlink == 1
            and not getattr(info, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400))


def read_mode(path: Path | None = None) -> str:
    try:
        target = preference_path() if path is None else Path(path)
        before = target.lstat()
        if not _ordinary(before) or before.st_size > _MAX_SIZE:
            return DEFAULT_MODE
        flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
        with os.fdopen(os.open(target, flags), "rb") as source:
            opened = os.fstat(source.fileno())
            if (not _ordinary(opened) or (opened.st_dev, opened.st_ino) != (before.st_dev, before.st_ino)):
                return DEFAULT_MODE
            data = source.read(_MAX_SIZE + 1)
        if len(data) > _MAX_SIZE:
            return DEFAULT_MODE
        value = json.loads(data.decode("utf-8"))
        if (isinstance(value, dict) and set(value) == {"version", "mode"}
                and type(value["version"]) is int and value["version"] == 1
                and value["mode"] in MODES):
            return value["mode"]
    except (OSError, ValueError, RuntimeError, TypeError):
        pass
    return DEFAULT_MODE


def save_mode(mode: str, path: Path | None = None) -> None:
    if mode not in MODES:
        raise ValueError("Unknown native appearance")
    target = preference_path() if path is None else Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        if not _ordinary(target.lstat()):
            raise OSError("Appearance preference is not an ordinary app file")
    except FileNotFoundError:
        pass
    fd, temporary_name = tempfile.mkstemp(prefix=".desktop-appearance-", suffix=".tmp", dir=target.parent)
    temporary = Path(temporary_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as output:
            json.dump({"version": 1, "mode": mode}, output)
            output.write("\n")
        os.replace(temporary, target)
    finally:
        temporary.unlink(missing_ok=True)


def show_appearance_dialog(parent, *, opener=None) -> None:
    import tkinter as tk
    import tkinter.font as tkfont
    import desktop_ui as ui
    from desktop_design_tokens import LAYOUT, THEME_MODE, font, target_padding

    existing = getattr(parent, "_appearance_window", None)
    if existing is not None and existing.winfo_exists():
        existing.deiconify()
        existing.lift()
        existing._focus_appearance_choice()
        return
    dialog = tk.Toplevel(parent)
    parent._appearance_window = dialog
    dialog.title("外观 · Galaxy Local Engine")
    dialog.configure(bg=ui.BG)
    dialog.transient(parent)
    dialog.resizable(False, False)
    # Keep the parent's chrome visually separate without adding a second
    # heavy accent outline. Neutral surface and border establish the layer.
    shell = tk.Frame(dialog, bg=ui.PANEL, padx=LAYOUT["panel"], pady=LAYOUT["section"],
                     highlightthickness=1, highlightbackground=ui.BORDER_SOFT,
                     highlightcolor=ui.BORDER_SOFT)
    shell.pack(fill="both", expand=True)
    # Measure the actual CJK fonts at the active DPI. Each status has complete
    # phrase lines, rather than allowing a lone final character to wrap.
    body = tkfont.Font(master=dialog, font=font("body_sm"))
    initial_message = "重新打开本机工作台后生效。\n不会中断当前下载任务。"
    pending_message = "尚未保存选择。\n重新打开本机工作台后生效。"
    saved_message = "已保存。\n重新打开本机工作台后生效。"
    current_message = "已保存。当前外观已生效。"
    error_message = "无法保存外观设置。\n请检查应用设置目录。"
    phrase_width = max(body.measure(line) for message in
                       (initial_message, pending_message, saved_message, current_message, error_message)
                       for line in message.splitlines())
    max_width = max(240, dialog.winfo_screenwidth() - 4 * LAYOUT["panel"])
    width = min(phrase_width + LAYOUT["inline"] * 2, max_width)
    names = {"dark": "深色", "light": "浅灰"}
    saved_mode = read_mode()
    choice = tk.StringVar(dialog, value=saved_mode)
    ui._label(shell, "工作台外观", size="title_sm", weight="bold", bg=ui.PANEL).pack(anchor="w")
    ui._label(shell, f"当前使用：{names[THEME_MODE]} · 仅改变配色", size="caption", color=ui.MUTED,
              bg=ui.PANEL, wraplength=width, justify="left").pack(anchor="w", pady=(LAYOUT["micro"], LAYOUT["section"]))
    options = tk.Frame(shell, bg=ui.PANEL_2, padx=LAYOUT["content"], pady=LAYOUT["inline"],
                       highlightthickness=1, highlightbackground=ui.BORDER_SOFT,
                       highlightcolor=ui.BORDER_SOFT)
    options.pack(fill="x")
    spacing = target_padding(body.metrics("linespace"), compact=True)
    radios = []
    for mode in MODES:
        radio = tk.Radiobutton(options, text=names[mode], value=mode, variable=choice,
                              bg=ui.PANEL_2, fg=ui.TEXT, activebackground=ui.PANEL_3,
                              activeforeground=ui.TEXT, selectcolor=ui.PANEL_3,
                              font=font("body_sm"), anchor="w", padx=LAYOUT["inline"],
                              pady=spacing, highlightthickness=2, highlightbackground=ui.PANEL_2,
                              highlightcolor=ui.FOCUS, takefocus=True, relief="flat", bd=0)
        # Native Tk radio clicks select without moving the old keyboard
        # focus on some platforms. Let the user's click own its row so
        # the real indicator and visible focus ring agree.
        radio.bind("<Button-1>", lambda event: event.widget.focus_set(), add="+")
        radio.pack(fill="x")
        radios.append(radio)
    status = ui._label(shell, initial_message, size="body_sm", color=ui.MUTED,
                       bg=ui.PANEL, wraplength=width, justify="left", anchor="nw")
    status.pack(fill="x", pady=(LAYOUT["section"], LAYOUT["inline"]))
    footer = tk.Frame(shell, bg=ui.PANEL)
    footer.pack(side="bottom", fill="x")

    def update_pending(*_args):
        # A new choice invalidates the preceding save confirmation. Avoid
        # presenting green success for an unsaved option.
        message = pending_message if choice.get() != saved_mode else initial_message
        status.configure(text=message, fg=ui.MUTED)

    choice.trace_add("write", update_pending)

    def close(_event=None):
        parent._appearance_window = None
        dialog.destroy()
        # Mouse activation does not necessarily give focus to a Tk button.
        # Resume from the actual opener, not the toplevel's first tab stop.
        if opener is not None and opener.winfo_exists() and opener.winfo_viewable():
            opener.focus_set()
        else:
            parent.focus_set()
        return "break"

    def save():
        nonlocal saved_mode
        try:
            save_mode(choice.get())
        except (OSError, ValueError, RuntimeError):
            status.configure(text=error_message, fg=ui.DANGER)
        else:
            saved_mode = choice.get()
            message = saved_message if saved_mode != THEME_MODE else current_message
            status.configure(text=message, fg=ui.SUCCESS)

    cancel_button = ui.ActionButton(footer, text="关闭", command=close, kind="secondary", compact=True)
    save_button = ui.ActionButton(footer, text="保存外观", command=save, kind="primary", compact=True)
    save_button.pack(side="right")
    cancel_button.pack(side="right", padx=(0, LAYOUT["inline"]))
    dialog.bind("<Escape>", close)
    dialog.protocol("WM_DELETE_WINDOW", close)
    dialog.update_idletasks()
    # A shorter save confirmation must not shrink the window out from under
    # the pointer or move its action buttons. Keep the measured initial size
    # as a minimum so a longer message can still expand naturally.
    # A single-purpose Desktop dialog starts at a comfortable compact width;
    # larger fonts may exceed it. Never scale this floor above measured needs.
    dialog_width = max(dialog.winfo_reqwidth(), min(320, max_width))
    dialog_height = dialog.winfo_reqheight()
    dialog.minsize(dialog_width, dialog_height)
    # Center without moving a chosen native window (including multiple screens).
    x = max(0, parent.winfo_rootx() + (parent.winfo_width() - dialog_width) // 2)
    y = max(0, parent.winfo_rooty() + (parent.winfo_height() - dialog_height) // 2)
    dialog.geometry(f"{dialog_width}x{dialog_height}+{x}+{y}")

    def focus_choice():
        radios[MODES.index(choice.get())].focus_set()

    dialog._focus_appearance_choice = focus_choice
    focus_choice()
