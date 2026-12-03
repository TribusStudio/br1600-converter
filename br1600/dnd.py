"""Finder drag-and-drop onto entry fields (optional: needs the tkinterdnd2 package).

Without tkinterdnd2 everything still works, just without drop support.
"""

from __future__ import annotations

import tkinter as tk
from pathlib import Path
from typing import Callable

try:
    from tkinterdnd2 import DND_FILES, TkinterDnD
except ImportError:  # running from source without the optional package
    DND_FILES = TkinterDnD = None


def make_root() -> tk.Tk:
    """A Tk root with drag-and-drop support when available."""
    if TkinterDnD is not None:
        try:
            return TkinterDnD.Tk()
        except Exception:  # native tkdnd library failed to load
            pass
    return tk.Tk()


def dnd_available(root: tk.Misc) -> bool:
    try:
        root.tk.call("package", "present", "tkdnd")
        return True
    except tk.TclError:
        return False


def enable_drop(widget: tk.Widget, var: tk.StringVar, after: Callable[[], None] | None = None,
                folders_only: bool = True) -> None:
    """Let a Finder file/folder be dropped onto `widget`; its path goes into `var`.

    With `folders_only`, dropping a file uses the folder that contains it.
    """
    if DND_FILES is None or not dnd_available(widget):
        return

    def on_drop(event):
        paths = widget.tk.splitlist(event.data)
        if not paths:
            return event.action
        path = Path(paths[0])
        if folders_only and not path.is_dir():
            path = path.parent
        var.set(str(path))
        if after:
            widget.after_idle(after)
        return event.action

    widget.drop_target_register(DND_FILES)
    widget.dnd_bind("<<Drop>>", on_drop)
