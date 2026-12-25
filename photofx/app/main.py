"""photofx grid application window.

:class:`App` is the composition root and coordinator of the grid
application. It owns the folder and its photo list, applies the current
filter, runs selection operations (flag / rotate / delete) and wires the
window together:

- :class:`~photofx.app.grid.PhotoGrid` — the thumbnail grid
- :class:`~photofx.app.filters.PhotoFilter` — the visible-photo filter
- :class:`~photofx.app.bars.Toolbar` / :class:`~photofx.app.bars.StatusBar`
- :class:`~photofx.viewer.viewer.Viewer` — opened over the visible photos
"""

from __future__ import annotations

import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from photofx.lib.catalog import PICK, REJECT, Photo, Scan, save_photo, scan_folder
from photofx.lib import ui
from photofx.lib import update
from photofx.lib.export import default_dest, export_photo, unique_dest
from photofx.lib.ops import apply_rotation, delete_photo
from photofx.lib.render import ThumbWorker
from photofx.lib import settings
from photofx.app.bars import StatusBar, Toolbar
from photofx.app.filters import PhotoFilter
from photofx.app.grid import BG, PhotoGrid
from photofx.viewer.viewer import Viewer

STATUS_HINT = ("Click to select · Ctrl-click to add · Shift-click for ranges "
               "· double-click to view")


class App(tk.Tk):
    """The grid application window."""

    def __init__(self, restore_folder: bool = True):
        super().__init__()
        ui.apply_display_scale(self)
        self.title("photofx")
        self.geometry(ui.scaled_geometry(self, 1280, 820))
        self.configure(bg=BG)
        ui.dark_style(self)

        self.root_folder: Path | None = None
        self.all_photos: list[Photo] = []
        self.filter = PhotoFilter()
        self.viewer: Viewer | None = None
        self._raw_warned: set[Path] = set()   # folders already warned about hidden RAW

        self.toolbar = Toolbar(self)
        self._build_grid()
        self.statusbar = StatusBar(self, bg=BG)
        self._bind_keys()
        if restore_folder:
            self._restore_last_folder()

    # ---------------------------------------------------------------- layout
    def _build_grid(self):
        frame = ttk.Frame(self)
        frame.pack(side="top", fill="both", expand=True)
        self.grid = PhotoGrid(frame, thumb_size=170,
                              on_select=self._selection_changed, on_open=self.open_viewer)
        self.grid.scroll.pack(side="right", fill="y")
        self.grid.pack(side="left", fill="both", expand=True)
        self.grid.bind("<Button-3>", self._context_menu, add="+")

    def _typing(self) -> bool:
        """True when keyboard focus is in a text field — single-key shortcuts must not fire."""
        return isinstance(self.focus_get(), (tk.Entry, ttk.Entry, ttk.Combobox))

    def _bind_keys(self):
        def key(seq, fn):
            def guarded(_event=None):
                if not self._typing():
                    fn()
            self.bind(seq, guarded)
            self._key_actions[seq] = guarded
        self._key_actions = {}
        key("p", lambda: self.flag_selection(PICK))
        key("x", lambda: self.flag_selection(REJECT))
        key("u", lambda: self.flag_selection(None))
        key("bracketleft", lambda: self.rotate_selection(-90))
        key("bracketright", lambda: self.rotate_selection(90))
        key("<Delete>", self.delete_selection)
        key("<Control-e>", self.export_selection)
        key("<Control-a>", lambda: self.grid.select_all())
        key("<Escape>", lambda: self.grid.clear_selection())
        key("<Right>", lambda: self.grid.move_selection(1))
        key("<Left>", lambda: self.grid.move_selection(-1))
        key("<Down>", lambda: self.grid.move_selection(self.grid.columns))
        key("<Up>", lambda: self.grid.move_selection(-self.grid.columns))

    # ------------------------------------------------------------- folder io
    def _restore_last_folder(self):
        """Open the folder from the last session, or the Pictures directory."""
        folder = settings.default_folder()
        if folder is not None:
            self.open_folder(str(folder), remember=False)

    def open_folder(self, chosen: str | None = None, remember: bool = True):
        if chosen is None:
            start = self.root_folder or settings.default_folder()
            chosen = filedialog.askdirectory(
                title="Choose photo folder", initialdir=str(start) if start else None)
        if not chosen:
            return
        self._set_folder(Path(chosen), remember=remember)

    def _set_folder(self, folder: Path, remember: bool = True):
        if remember:
            settings.save_folder(folder)
        self.grid.shutdown()
        self.root_folder = folder
        self.title(f"photofx — {folder.name}")
        scan = self._scan(folder)
        self.all_photos = scan.photos
        ui.show_raw_warning(self, folder, scan.skipped_raw, self._raw_warned)
        self.grid.set_worker(ThumbWorker(folder, self.grid.cache))
        self._apply_filter(keep_selection=False)

    def _scan(self, folder: Path) -> Scan:
        """Scan, dropping photos whose name matches a user exclude pattern."""
        scan = scan_folder(folder)
        excluded = settings.exclude_patterns()
        if not excluded:
            return scan
        return Scan(
            [p for p in scan.photos if not any(rx.search(p.name) for rx in excluded)],
            [p for p in scan.skipped_raw if not any(rx.search(p.name) for rx in excluded)],
        )

    def destroy(self):
        self.grid.shutdown()
        super().destroy()

    def rescan(self):
        if self.root_folder:
            scan = self._scan(self.root_folder)
            self.all_photos = scan.photos
            ui.show_raw_warning(self, self.root_folder, scan.skipped_raw,
                                self._raw_warned)
            self._apply_filter()

    # -------------------------------------------------------------- filtering
    def _filter_changed(self, _event=None):
        self.filter = PhotoFilter(self.toolbar.current_filter())
        self._apply_filter()

    def _apply_filter(self, keep_selection=True):
        self.grid.set_photos(self.filter.apply(self.all_photos),
                             keep_selection=keep_selection)
        self._update_status()

    # ------------------------------------------------------------ operations
    def export_selection(self):
        """Export every selected photo, edits baked in, into a chosen folder.

        Each photo lands as <stem>-edit.jpg (or -1, -2, ... when a file of
        that name already exists), so nothing is ever overwritten — the
        originals included.
        """
        photos = self.grid.selected_photos()
        if not photos:
            return
        folder = filedialog.askdirectory(
            parent=self, title="Export to folder",
            mustexist=True,
            initialdir=str(self.root_folder) if self.root_folder else None)
        if not folder:
            return
        dest_root = Path(folder)
        exported, failed = [], []
        for photo in photos:
            dest = unique_dest(default_dest(photo, dest_root))
            try:
                export_photo(photo, dest)
                exported.append(dest)
            except (OSError, ValueError):
                failed.append(photo.name)
        where = f" to {dest_root}" if dest_root != self.root_folder else ""
        if exported:
            shown = exported[0].name + (" ..." if len(exported) > 1 else "")
            self.statusbar.set(
                f"Exported {len(exported)} photo(s){where} — {shown}")
        if failed:
            messagebox.showerror(
                "Export", "Could not export:\n" + "\n".join(failed[:10])
                + (f"\n... and {len(failed) - 10} more" if len(failed) > 10 else ""))

    def _each_selected(self, fn):
        photos = self.grid.selected_photos()
        for photo in photos:
            fn(photo)
            save_photo(photo)
        self.grid.refresh_cells(photos)
        self._update_status()
        return photos

    def rotate_selection(self, degrees: int):
        self._each_selected(lambda p: apply_rotation(p, degrees))

    def flag_selection(self, flag: str | None):
        self._each_selected(lambda p: setattr(p, "flag", flag))

    def toggle_pick(self):
        self._toggle_flag(PICK)

    def toggle_reject(self):
        self._toggle_flag(REJECT)

    def _toggle_flag(self, flag: str):
        """Clicking Pick/Reject: set on the whole selection, or clear when already set."""
        photos = self.grid.selected_photos()
        if not photos:
            return
        if all(p.flag == flag for p in photos):
            self._each_selected(lambda p: setattr(p, "flag", None))
        else:
            self._each_selected(lambda p: setattr(p, "flag", flag))

    def delete_selection(self):
        photos = self.grid.selected_photos()
        if not photos:
            return
        names = ", ".join(p.name for p in photos[:5])
        more = f" ... and {len(photos) - 5} more" if len(photos) > 5 else ""
        if not messagebox.askyesno(
                "Delete",
                f"Move {len(photos)} photo(s) to the .photofx_trash folder?\n\n{names}{more}\n\n"
                "Originals are moved, not destroyed — you can restore them from the folder."):
            return
        self._remove_from_library(photos)
        if self.viewer is not None and self.viewer.winfo_exists():
            gone = {str(p.path) for p in photos}
            self.viewer.photos = [p for p in self.viewer.photos
                                  if str(p.path) not in gone]
            if self.viewer.photo is None:
                self.viewer.navigate(0)
        self._update_status()

    def _remove_from_library(self, photos: list[Photo]):
        """Move photos to trash, purge their thumbnails, drop them everywhere."""
        for photo in photos:
            delete_photo(self.root_folder, photo)
            self.grid.purge_thumbnail(photo)
        gone = {str(p.path) for p in photos}
        self.all_photos = [p for p in self.all_photos if str(p.path) not in gone]
        self.grid.remove_paths(list(gone))

    # -------------------------------------------------------------- viewer
    def open_viewer(self, photo: Photo):
        visible = self.grid.filtered
        try:
            index = next(i for i, p in enumerate(visible) if p is photo)
        except StopIteration:
            index, visible = 0, [photo]
        self.viewer = Viewer(self, list(visible), index,
                             on_change=self._viewer_changed, on_delete=self._viewer_delete)

    def _viewer_changed(self, photo: Photo):
        save_photo(photo)
        self.grid.cache.drop(photo.path)
        self.grid.refresh_cell(photo)
        self._update_status()

    def _viewer_delete(self, photo: Photo):
        if not messagebox.askyesno("Delete", f"Move {photo.name} to .photofx_trash?"):
            return
        self._remove_from_library([photo])
        viewer = self.viewer
        if viewer is not None and viewer.winfo_exists():
            viewer.remove_current()
            if not viewer.photos:
                viewer.destroy()

    # -------------------------------------------------------- context menu
    def _context_menu(self, event):
        hit = self.grid._photo_at_event(event)
        if hit is None:
            return
        idx, photo = hit
        if str(photo.path) not in self.grid.selection.paths:
            self.grid.select_one(idx)
        menu = tk.Menu(self, tearoff=0)
        menu.add_command(label="Open in viewer", command=lambda: self.open_viewer(photo))
        menu.add_separator()
        menu.add_command(label="Pick", command=lambda: self.flag_selection(PICK))
        menu.add_command(label="Reject", command=lambda: self.flag_selection(REJECT))
        menu.add_command(label="Clear flag", command=lambda: self.flag_selection(None))
        menu.add_separator()
        menu.add_command(label="Rotate", command=lambda: self.rotate_selection(90))
        menu.add_separator()
        menu.add_command(label="Export to folder...", command=self.export_selection)
        menu.add_separator()
        menu.add_command(label="Delete...", command=self.delete_selection)
        menu.tk_popup(event.x_root, event.y_root)

    # --------------------------------------------------------------- status
    def _selection_changed(self, _photos):
        self._update_status()

    def _update_status(self):
        total = len(self.all_photos)
        visible = len(self.grid.filtered)
        sel = self.grid.selected_photos()
        if len(sel) == 1:
            p = sel[0]
            info = p.name
            if p.flag == PICK:
                info += "  ★"
            elif p.flag == REJECT:
                info += "  ✕"
            if p.rotation:
                info += f"  ↻{p.rotation}°"
            if p.crop:
                info += "  [cropped]"
        elif sel:
            info = f"{len(sel)} selected"
        else:
            info = STATUS_HINT
        self.statusbar.set(
            f"{visible} / {total} photos · {len(sel)} selected   |   {info}")
        self.toolbar.sync_flags(sel)


def main():
    app = App()
    update.maybe_prompt(app)
    app.mainloop()
