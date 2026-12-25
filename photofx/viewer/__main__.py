"""Standalone viewer application: python -m photofx.viewer [folder]

Opens the full-screen single-photo viewer over a folder. Without an
argument it opens the last used folder, or the user's Pictures directory
on first launch; a folder picker only appears when neither exists. The
folder shown is remembered for the next launch. Crop, rotate, flag and
delete work as in the grid app; every change is written to the photo's
JSON sidecar, originals are never modified.
"""

from __future__ import annotations

import sys
from pathlib import Path


def main(argv: list[str] | None = None) -> None:
    import tkinter as tk
    from tkinter import filedialog, messagebox

    from photofx.lib.catalog import scan_folder, save_photo
    from photofx.lib.ops import delete_photo
    from photofx.lib import settings, ui, update
    from photofx.viewer.viewer import Viewer

    argv = sys.argv[1:] if argv is None else argv

    root = tk.Tk()
    root.withdraw()

    remember = False
    if argv:
        folder, remember = Path(argv[0]), True
    else:
        folder = settings.default_folder()
    if folder is None:
        chosen = filedialog.askdirectory(title="Choose photo folder")
        if not chosen:
            root.destroy()
            return
        folder, remember = Path(chosen), True
    if not folder.is_dir():
        messagebox.showerror("photofx viewer", f"Not a folder: {folder}")
        root.destroy()
        return
    if remember:
        settings.save_folder(folder)
    scan = scan_folder(folder)
    photos = scan.photos
    if not photos:
        if scan.skipped_raw:
            # Only RAW files, but no RAW support: say why, not "no photos".
            ui.show_raw_warning(root, folder, scan.skipped_raw, set())
        else:
            messagebox.showinfo("photofx viewer", "No photos found in that folder.")
        root.destroy()
        return

    def on_change(photo):
        save_photo(photo)

    def on_delete(photo):
        if not messagebox.askyesno("Delete", f"Move {photo.name} to .photofx_trash?"):
            return
        delete_photo(folder, photo)
        viewer.remove_current()
        if not viewer.photos:
            root.destroy()

    viewer = Viewer(root, photos, 0, on_change=on_change, on_delete=on_delete)
    ui.show_raw_warning(viewer, folder, scan.skipped_raw, set())
    viewer.title(f"photofx viewer — {folder.name}")
    viewer.protocol("WM_DELETE_WINDOW", root.destroy)
    update.maybe_prompt(viewer)
    root.mainloop()


if __name__ == "__main__":
    main()
