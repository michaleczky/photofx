"""Shared dark theme, tool buttons, tooltips and display scaling.

The toolbars are the only ttk surfaces in either app; ``dark_style``
re-skins the clam theme so they match the dark windows instead of
rendering as light-gray default widgets.
"""

from __future__ import annotations

import os
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, ttk

from photofx.lib import icons

PANEL = "#252526"          # toolbar / panel background
BUTTON = "#2d2d30"         # idle button
BUTTON_HOVER = "#3d3d44"   # hovered button
BUTTON_PRESSED = "#222226"
FIELD = "#333337"          # entry and combobox fields
FG = "#cccccc"
FG_ENTRY = "#dddddd"
SEPARATOR = "#3a3a3d"
ACCENT = "#4a9eff"

SCALE = 1.0      # process-wide UI scale; set by apply_display_scale()


def _scale_from_dpi(dpi: float) -> float:
    """Display scale from DPI: 1.0 at 96 DPI, in quarter steps.

    Clamped to [1.0, 4.0]: never smaller than the design size, and
    bounded against bogus DPI reports (VMs, odd X servers).
    """
    return min(4.0, max(1.0, int(dpi / 96.0 * 4 + 0.5) / 4))


def apply_display_scale(root: tk.Misc) -> float:
    """Set the process-wide UI scale from the display DPI.

    Fonts scale themselves through Tk's point sizes; this factor covers
    the pixel constants (thumbnails, icons, paddings, window geometry).
    ``PHOTOFX_SCALE`` overrides the detection — the test suite pins it.
    Call once per window at startup, before building any widget.
    """
    global SCALE
    override = os.environ.get("PHOTOFX_SCALE")
    if override is not None:
        try:
            SCALE = float(override)
            return SCALE
        except ValueError:
            pass
    SCALE = _scale_from_dpi(root.winfo_fpixels("1i"))
    return SCALE


def px(n: float) -> int:
    """A design pixel length (96-DPI basis) in real pixels for the display."""
    return max(1, int(n * SCALE + 0.5))


def scaled_geometry(root: tk.Misc, w: int, h: int, margin: int = 60) -> str:
    """``WxH`` geometry scaled for the display.

    Capped to the screen only when the scaled size would exceed it, so
    scale 1.0 behaves exactly as before.
    """
    sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
    w, h = px(w), px(h)
    if w > sw:
        w = sw - margin
    if h > sh:
        h = sh - margin
    return f"{w}x{h}"


def dark_style(widget: tk.Misc) -> ttk.Style:
    """Configure the clam theme dark, app-wide (styles are per interpreter)."""
    style = ttk.Style(widget)
    style.theme_use("clam")
    style.configure("TFrame", background=PANEL)
    style.configure("TLabel", background=PANEL, foreground=FG)
    style.configure("TSeparator", background=SEPARATOR)
    style.configure("TButton", background=BUTTON, foreground=FG, borderwidth=0,
                    lightcolor=BUTTON, darkcolor=BUTTON, bordercolor=BUTTON,
                    focusthickness=0, padding=(px(10), px(5)))
    style.map("TButton",
              background=[("disabled", BUTTON), ("pressed", BUTTON_PRESSED),
                          ("active", BUTTON_HOVER)],
              lightcolor=[("pressed", BUTTON), ("active", BUTTON_HOVER)],
              darkcolor=[("pressed", BUTTON), ("active", BUTTON_HOVER)],
              bordercolor=[("pressed", BUTTON), ("active", BUTTON_HOVER)],
              foreground=[("disabled", "#666666")])
    style.configure("Accent.TButton", background=ACCENT, foreground="#ffffff",
                    borderwidth=0, lightcolor=ACCENT, darkcolor=ACCENT,
                    focusthickness=0, padding=(px(10), px(5)))
    style.map("Accent.TButton",
              background=[("disabled", BUTTON), ("pressed", "#3f86dd"),
                          ("active", "#63a9ff")],
              lightcolor=[("pressed", ACCENT), ("active", "#63a9ff")],
              darkcolor=[("pressed", ACCENT), ("active", "#63a9ff")],
              bordercolor=[("pressed", ACCENT), ("active", "#63a9ff")],
              foreground=[("disabled", "#666666")])
    style.configure("TEntry", fieldbackground=FIELD, foreground=FG_ENTRY,
                    bordercolor=SEPARATOR, lightcolor=SEPARATOR, darkcolor=SEPARATOR,
                    insertcolor=FG_ENTRY, padding=px(4))
    style.configure("TScale", background=PANEL, troughcolor=FIELD,
                    bordercolor=SEPARATOR, lightcolor=BUTTON_HOVER,
                    darkcolor=BUTTON)
    style.configure("TCombobox", fieldbackground=FIELD, background=BUTTON,
                    foreground=FG_ENTRY, arrowcolor=FG, bordercolor=SEPARATOR,
                    lightcolor=SEPARATOR, darkcolor=SEPARATOR, padding=px(4))
    style.map("TCombobox",
              fieldbackground=[("readonly", FIELD)],
              selectbackground=[("readonly", FIELD)],
              selectforeground=[("readonly", FG_ENTRY)])
    # the combobox popdown is a plain Tk listbox styled via the option DB
    widget.option_add("*TCombobox*Listbox.background", FIELD)
    widget.option_add("*TCombobox*Listbox.foreground", FG_ENTRY)
    widget.option_add("*TCombobox*Listbox.selectBackground", ACCENT)
    widget.option_add("*TCombobox*Listbox.selectForeground", "#ffffff")
    return style


def tool_button(bar: tk.Misc, text: str, command, icon: str | None = None,
                hint: str | None = None) -> ttk.Button:
    """Flat toolbar button: icon-only when an icon exists, else a text button.

    Icon-only buttons get a tooltip (``hint`` if given, else ``text``).
    """
    image = icons.load(icon, size=px(18), master=bar) if icon else None
    button = ttk.Button(bar, text="" if image else text, command=command,
                        image=image, padding=(px(8), px(5)) if image else (px(10), px(5)))
    if image is not None:
        Tooltip(button, hint or text)
    button.pack(side="left", padx=px(2), pady=px(3))
    return button


def set_toggled(button: ttk.Button, on: bool) -> None:
    """Show a toolbar button as pressed (accent) or released (normal)."""
    button.configure(style="Accent.TButton" if on else "TButton")


def show_raw_warning(parent: tk.Misc | None, folder: Path, paths: list[Path],
                     warned: set[Path]) -> bool:
    """Warn once per folder that RAW files are hidden (rawpy missing).

    ``warned`` persists across calls so re-scans of the same folder don't
    nag. Returns True when a warning was shown.
    """
    if not paths or folder in warned:
        return False
    warned.add(folder)
    count = len(paths)
    exts = ", ".join(sorted({p.suffix.lstrip(".").upper() for p in paths}))
    noun = "file" if count == 1 else "files"
    messagebox.showwarning(
        "RAW files hidden",
        f"{count} RAW {noun} ({exts}) in this folder won't be shown: "
        "RAW support is not installed.\n\n"
        "Install it with 'pip install photofx[raw]' and reopen the folder.",
        parent=parent)
    return True


class Tooltip:
    """Small dark tooltip shown after a hover delay."""

    DELAY = 600  # ms

    def __init__(self, widget: tk.Misc, text: str):
        self.widget = widget
        self.text = text
        self._job = None
        self._tip: tk.Toplevel | None = None
        widget.bind("<Enter>", self._schedule, add="+")
        widget.bind("<Leave>", self._cancel, add="+")
        widget.bind("<ButtonPress>", self._cancel, add="+")

    def _schedule(self, _event=None):
        self._cancel()
        self._job = self.widget.after(self.DELAY, self._show)

    def _cancel(self, _event=None):
        if self._job is not None:
            try:
                self.widget.after_cancel(self._job)
            except tk.TclError:
                pass
            self._job = None
        if self._tip is not None:
            try:
                self._tip.destroy()
            except tk.TclError:
                pass
            self._tip = None

    def _show(self):
        self._job = None
        try:
            if not self.widget.winfo_exists():
                return
            x = self.widget.winfo_rootx() + self.widget.winfo_width() // 2
            below = self.widget.winfo_rooty() + self.widget.winfo_height() + px(8)
            if below + px(40) > self.widget.winfo_screenheight():
                below = self.widget.winfo_rooty() - px(36)
        except tk.TclError:
            return
        self._tip = tip = tk.Toplevel(self.widget)
        tip.wm_overrideredirect(True)
        tk.Label(tip, text=self.text, justify="center",
                 bg=BUTTON_HOVER, fg="#eeeeee", padx=px(8), pady=px(4),
                 font=("TkDefaultFont", 8)).pack()
        try:
            tip.update_idletasks()
            tip.wm_geometry(f"+{x - tip.winfo_reqwidth() // 2}+{below}")
            tip.attributes("-topmost", True)
        except tk.TclError:
            pass
