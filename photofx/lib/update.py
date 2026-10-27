"""Update check: look for a newer GitHub release at startup.

Both applications call :func:`maybe_prompt` with their root window
right after startup. The network call runs on a daemon thread with a
short timeout, so startup never waits on it and a failed check is
silent. When a newer release is found the user is asked whether to
open the download page in the browser; nothing is downloaded or
applied automatically.
"""

from __future__ import annotations

import json
import threading
import urllib.request
import webbrowser

import tkinter as tk
from tkinter import messagebox

from photofx import __version__

RELEASES_URL = ("https://api.github.com/repos/"
                "michaleczky/photofx/releases/latest")
TIMEOUT = 5                     # seconds before giving up


def latest_release(timeout: float = TIMEOUT) -> dict | None:
    """The latest GitHub release as {"tag", "url"}, or None on any failure."""
    req = urllib.request.Request(
        RELEASES_URL, headers={"User-Agent": f"photofx/{__version__}"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except Exception:
        return None
    tag, url = data.get("tag_name"), data.get("html_url")
    if not tag or not url:
        return None
    return {"tag": tag, "url": url}


def parse_version(text: str) -> tuple[int, ...] | None:
    """"v0.1.2" -> (0, 1, 2); None when not a plain dotted number."""
    parts = str(text).strip().lower().lstrip("v").split(".")
    try:
        return tuple(int(part) for part in parts)
    except ValueError:
        return None


def is_newer(current: str, tag: str) -> bool:
    """True when the release tag is a strictly newer dotted version."""
    here, there = parse_version(current), parse_version(tag)
    if here is None or there is None:
        return False
    return there > here


def maybe_prompt(root, version: str | None = None):
    """Kick off the background check; prompt the user when newer.

    ``root`` is any widget of the window (used to marshal back to the
    Tk thread and parent the dialog); it may already be destroyed by
    the time the answer arrives, which is handled.
    """
    threading.Thread(target=_check, args=(root, version or __version__),
                     daemon=True, name="photofx-update-check").start()


def _check(root, version: str):
    """Body of the background thread: prompt only when a newer release."""
    release = latest_release()
    if release is None or not is_newer(version, release["tag"]):
        return
    try:
        root.after(0, prompt, root, release, version)
    except tk.TclError:
        pass                    # the window was closed meanwhile


def prompt(root, release: dict, version: str) -> bool:
    """Offer the update; True when the download page was opened."""
    friendly = release["tag"].lstrip("vV")
    text = (f"photofx {friendly} is available — you have {version}.\\n\\n"
            "Open the download page?")
    if not messagebox.askyesno("photofx update", text, parent=root):
        return False
    webbrowser.open(release["url"])
    return True
