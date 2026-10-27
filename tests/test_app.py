"""GUI tests for the grid application (photofx.app).

These run against the real tkinter UI and are skipped automatically when
no X display is available.
"""

from __future__ import annotations

import pytest

from tests.conftest import DISPLAY_OK

pytest.importorskip("PIL")

from photofx.lib import icons  # noqa: E402
from photofx.lib.catalog import load_photo  # noqa: E402

requires_display = pytest.mark.skipif(not DISPLAY_OK, reason="no X display available")

pytestmark = pytest.mark.gui


class FakeEvent:
    """Just enough of a tkinter event for grid click handling."""

    def __init__(self, x, y, state=0):
        self.x = x
        self.y = y
        self.state = state


@pytest.fixture
def app(photo_dir):
    from photofx.app.main import App
    application = App(restore_folder=False)
    application.open_folder(str(photo_dir))
    application.update()
    yield application
    application.grid.thumbs.pending.clear()  # no thumbnail pump after destroy
    try:
        application.destroy()
    except Exception:
        pass


def click(grid, index, state=0):
    """Simulate a click on the cell at the given filtered index."""
    col = index % grid.columns
    row = index // grid.columns
    x = 10 + col * grid.cell_w + 5     # PAD + col*cell + a bit inside
    y = 10 + row * grid.cell_h + 5
    grid._on_click(FakeEvent(x, y, state))


@requires_display
class TestFolderMemory:
    """Startup restores the last folder; opening a folder saves it."""

    def test_app_restores_saved_folder(self, photo_dir):
        from photofx.app.main import App
        from photofx.lib import settings
        settings.save_folder(photo_dir)
        app = App(restore_folder=True)
        try:
            assert app.root_folder == photo_dir
        finally:
            app.grid.thumbs.pending.clear()
            app.destroy()

    def test_pictures_dir_is_the_untouched_default(self, photo_dir, monkeypatch):
        from photofx.app.main import App
        from photofx.lib import settings
        monkeypatch.setattr(settings, "pictures_folder", lambda: photo_dir)
        app = App(restore_folder=True)
        try:
            assert app.root_folder == photo_dir
            assert settings.saved_folder() is None  # fallback is not pinned
        finally:
            app.grid.thumbs.pending.clear()
            app.destroy()

    def test_opening_a_folder_saves_it(self, app, photo_dir, tmp_path):
        from photofx.lib import settings
        other = tmp_path / "elsewhere"
        other.mkdir()
        app.open_folder(str(other))
        assert settings.saved_folder() == other

    def test_folder_dialog_opens_at_current_folder(self, app, photo_dir, monkeypatch):
        import tkinter.filedialog as fd
        seen = {}
        monkeypatch.setattr(fd, "askdirectory", lambda **kw: seen.update(kw) or "")
        app.open_folder()
        assert seen.get("initialdir") == str(photo_dir)

    def test_exclude_patterns_hide_matching_photos(self, photo_dir):
        from photofx.app.main import App
        from photofx.lib import settings
        import json

        hidden = photo_dir / ".secret.jpg"
        hidden.write_bytes((photo_dir / "IMG_0001.jpg").read_bytes())
        cfg = settings.config_dir()
        cfg.mkdir(parents=True)
        (cfg / "settings.json").write_text(
            json.dumps({"exclude": ["^IMG_0002", "webp$"]}), encoding="utf-8")

        app = App(restore_folder=False)
        try:
            app.open_folder(str(photo_dir))
            names = {p.name for p in app.all_photos}
        finally:
            app.grid.thumbs.pending.clear()
            app.destroy()
        assert names == {"IMG_0001.jpg", "beach.png", "sunset.jpg", "portrait.tif"}
        # ".secret.jpg" (dotfile) and "IMG_0002.jpg"/"DSC_0099.webp" (regexes) are gone


@requires_display
class TestGridCellRendering:
    """Caption centering, thumbnail centering, badge stacking."""

    def test_caption_is_centered(self, app):
        from photofx.app.grid import PAD
        grid = app.grid
        photo = grid.filtered[0]
        caption = next((i for i in grid.find_all()
                        if grid.type(i) == "text"
                        and grid.itemcget(i, "text").startswith(photo.name)), None)
        assert caption is not None
        assert grid.itemcget(caption, "anchor") == "n"
        assert grid.coords(caption)[0] == PAD + grid.thumb_size / 2

    def test_thumbnail_centered_in_cell(self, app):
        from PIL import Image, ImageTk
        grid = app.grid
        photo = grid.filtered[0]     # 800x600 -> thumb 170x127
        path = str(photo.path)
        grid.update_thumbnail(path, ImageTk.PhotoImage(Image.new("RGB", (170, 127))))
        x, y = grid.coords(grid.find_withtag("img:" + path)[0])[:2]
        assert y == 10 + (170 - 127) // 2   # cell origin + vertical centering
        assert x == 10                      # full-width thumb: no horizontal shift

    def test_badge_stays_above_loaded_thumbnail(self, app, photo_dir):
        from PIL import Image, ImageTk
        import time

        photo = app.grid.filtered[0]
        path = str(photo.path)
        app.grid.select({path})
        app.flag_selection("pick")

        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            app.update()
            if app.grid.find_withtag("img:" + path):
                break
            time.sleep(0.02)
        assert app.grid.find_withtag("img:" + path), "thumbnail never arrived"

        order = app.grid.find_all()
        img = app.grid.find_withtag("img:" + path)[0]
        overlays = app.grid.find_withtag("ov:" + path)
        assert overlays, "badge overlay items are missing"
        assert all(order.index(i) > order.index(img) for i in overlays), \
            "flag badge is drawn below the thumbnail"


@requires_display
class TestFlagToggleButtons:
    def test_toggle_pick_sets_then_clears(self, app, photo_dir):
        photos = app.grid.filtered[:3]
        app.grid.select({str(p.path) for p in photos})
        app.toggle_pick()
        assert all(load_photo(photo_dir / p.name).flag == "pick" for p in photos)
        assert app.toolbar.pick_btn.cget("style") == "Accent.TButton"
        app.toggle_pick()                      # toggling again clears
        assert all(p.flag is None for p in photos)
        assert app.toolbar.pick_btn.cget("style") == "TButton"

    def test_pick_removes_reject(self, app):
        photos = app.grid.filtered[:2]
        app.grid.select({str(p.path) for p in photos})
        app.toggle_reject()
        assert all(p.flag == "reject" for p in photos)
        app.toggle_pick()
        assert all(p.flag == "pick" for p in photos)
        assert app.toolbar.reject_btn.cget("style") == "TButton"

    def test_mixed_selection_keeps_button_untoggled(self, app):
        photos = app.grid.filtered[:2]
        app.grid.select({str(photos[0].path)})
        app.flag_selection("pick")                    # only photos[0] is picked
        app.grid.select({str(photos[1].path)})    # now only the unpicked one
        app._update_status()
        assert app.toolbar.pick_btn.cget("style") == "TButton"
        app.grid.select({str(photos[0].path)})    # the picked one: pressed
        app._update_status()
        assert app.toolbar.pick_btn.cget("style") == "Accent.TButton"


@requires_display
class TestGridSelection:
    def test_single_click_selects_one(self, app):
        app.grid.columns = 3
        click(app.grid, 4)
        selected = app.grid.selected_photos()
        assert len(selected) == 1
        assert selected[0] is app.grid.filtered[4]

    def test_ctrl_click_toggles(self, app):
        app.grid.columns = 3
        click(app.grid, 0)
        click(app.grid, 2, state=0x0004)   # ctrl
        assert len(app.grid.selection.paths) == 2
        click(app.grid, 0, state=0x0004)   # ctrl again removes
        assert len(app.grid.selection.paths) == 1

    def test_shift_click_selects_range(self, app):
        app.grid.columns = 3
        click(app.grid, 1)
        click(app.grid, 3, state=0x0001)   # shift
        selected = app.grid.selected_photos()
        assert len(selected) == 3
        assert {p.name for p in selected} == set(
            app.grid.filtered[i].name for i in (1, 2, 3))

    def test_plain_click_replaces_selection(self, app):
        app.grid.columns = 3
        click(app.grid, 0, state=0x0004)
        click(app.grid, 1, state=0x0004)
        click(app.grid, 2)                  # no modifier -> replace
        assert len(app.grid.selection.paths) == 1

    def test_click_on_empty_area_clears(self, app):
        app.grid.columns = 3
        click(app.grid, 0)
        app.grid._on_click(FakeEvent(5, 100000, state=0))  # far below grid
        assert app.grid.selection.paths == set()

    def test_select_all_and_clear(self, app):
        app.grid.select_all()
        assert len(app.grid.selection.paths) == len(app.grid.filtered)
        app.grid.clear_selection()
        assert app.grid.selection.paths == set()

    def test_move_selection_clamps_and_updates_anchor(self, app):
        app.grid.columns = 3
        click(app.grid, 0)
        app.grid.move_selection(1)
        assert app.grid.selected_photos()[0] is app.grid.filtered[1]
        app.grid.move_selection(-50)                    # clamps at 0
        assert app.grid.selected_photos()[0] is app.grid.filtered[0]
        app.grid.move_selection(500)                    # clamps at end
        last = len(app.grid.filtered) - 1
        assert app.grid.selected_photos()[0] is app.grid.filtered[last]

    def test_remove_paths_drops_selection_and_photos(self, app):
        victim = app.grid.filtered[0]
        app.grid.select_all()
        app.grid.remove_paths([str(victim.path)])
        assert str(victim.path) not in app.grid.selection.paths
        assert victim not in app.grid.photos
        assert len(app.grid.filtered) == len(app.all_photos) - 1


@requires_display
class TestFilters:
    def test_flag_filters(self, app):
        photos = app.grid.filtered
        app.grid.select({str(photos[0].path), str(photos[1].path)})
        app.flag_selection("pick")
        app.grid.select({str(photos[2].path)})
        app.flag_selection("reject")

        for name, expected in (
            ("Picks", {photos[0].name, photos[1].name}),
            ("Rejected", {photos[2].name}),
            ("Without rejects", {p.name for p in photos} - {photos[2].name}),
            ("Unflagged", {p.name for p in photos[2:]} - {photos[2].name}),
        ):
            app.toolbar.filter_box.set(name)
            app._filter_changed()
            assert {p.name for p in app.grid.filtered} == expected, name

    def test_all_photos_shows_everything(self, app):
        app.toolbar.filter_box.set("Rejected")
        app._filter_changed()
        assert app.grid.filtered == []
        app.toolbar.filter_box.set("All photos")
        app._filter_changed()
        assert len(app.grid.filtered) == len(app.all_photos)


@requires_display
class TestOperations:
    def test_flag_selection_persists_sidecars(self, app, photo_dir):
        photos = app.grid.filtered[:3]
        app.grid.select({str(p.path) for p in photos})
        app.flag_selection("pick")
        for p in photos:
            assert load_photo(photo_dir / p.name).flag == "pick"

    def test_rotate_selection_persists(self, app, photo_dir):
        photos = app.grid.filtered[:2]
        app.grid.select({str(p.path) for p in photos})
        app.rotate_selection(90)
        for p in photos:
            assert load_photo(photo_dir / p.name).rotation == 90

    def test_rotate_selection_remaps_crop(self, app, photo_dir):
        photo = app.grid.filtered[0]
        photo.crop = (0.1, 0.2, 0.8, 0.9)
        app.grid.select({str(photo.path)})
        app.rotate_selection(90)
        stored = load_photo(photo_dir / photo.name)
        assert stored.rotation == 90
        assert all(abs(a - b) < 1e-9 for a, b in
                   zip(stored.crop, (0.1, 0.1, 0.8, 0.8)))

    def test_delete_selection_moves_to_trash(self, app, photo_dir, monkeypatch):
        import tkinter.messagebox
        monkeypatch.setattr(tkinter.messagebox, "askyesno", lambda *a, **k: True)
        victims = app.grid.filtered[:2]
        app.grid.select({str(p.path) for p in victims})
        app.delete_selection()

        trash = photo_dir / ".photofx_trash"
        for p in victims:
            assert (trash / p.name).exists()
            assert not p.path.exists()
        assert len(app.grid.filtered) == len(app.all_photos) == 4


@requires_display
class TestExport:
    """Export selection: every edit baked into a new folder, nothing overwritten."""

    def _pick_folder(self, monkeypatch, folder):
        from tkinter import filedialog
        monkeypatch.setattr(filedialog, "askdirectory", lambda **kwargs: str(folder))

    def test_export_selection_writes_edit_files(self, app, photo_dir, monkeypatch, tmp_path):
        from PIL import Image
        out = tmp_path / "exports"
        out.mkdir()
        self._pick_folder(monkeypatch, out)

        photos = {p.name: p for p in app.grid.filtered}
        first = photos["IMG_0001.jpg"]
        second = photos["IMG_0002.jpg"]
        first.crop = (0.25, 0.25, 0.75, 0.75)   # 800x600 -> 400x300
        second.rotation = 90                     # 600x800 -> 800x600
        app.grid.select({str(first.path), str(second.path)})
        app.export_selection()

        assert Image.open(out / "IMG_0001-edit.jpg").size == (400, 300)
        assert Image.open(out / "IMG_0002-edit.jpg").size == (800, 600)
        assert first.path.exists() and second.path.exists()  # originals kept
        assert "Exported 2" in app.statusbar.label.cget("text")

    def test_second_export_steps_aside_not_over(self, app, monkeypatch, tmp_path):
        from PIL import Image
        out = tmp_path / "exports"
        out.mkdir()
        self._pick_folder(monkeypatch, out)
        photo = next(p for p in app.grid.filtered if p.name == "IMG_0001.jpg")
        app.grid.select({str(photo.path)})

        app.export_selection()
        first = Image.open(out / "IMG_0001-edit.jpg")
        app.export_selection()
        assert (out / "IMG_0001-edit-1.jpg").exists()
        assert Image.open(out / "IMG_0001-edit.jpg").size == first.size

    def test_cancelled_dialog_exports_nothing(self, app, monkeypatch, tmp_path):
        self._pick_folder(monkeypatch, "")
        app.grid.select({str(app.grid.filtered[0].path)})
        app.export_selection()
        assert not list(tmp_path.rglob("*-edit.jpg"))


@requires_display
class TestKeyboardGuard:
    def test_typing_guard_classifies_focus(self, app, monkeypatch):
        monkeypatch.setattr(app, "focus_get", lambda: None)
        assert app._typing() is False          # grid/nowhere -> shortcuts fire
        monkeypatch.setattr(app, "focus_get", lambda: app.grid)
        assert app._typing() is False
        monkeypatch.setattr(app, "focus_get", lambda: app.toolbar.filter_box)
        assert app._typing() is True           # combobox -> shortcuts suppressed

    def test_single_keys_ignored_in_combobox(self, app, monkeypatch):
        app.grid.select_all()
        app.flag_selection(None)
        monkeypatch.setattr(app, "focus_get", lambda: app.toolbar.filter_box)
        app._key_actions["p"]()
        app.update()
        assert all(p.flag is None for p in app.grid.selected_photos()), \
            "P must not flag while the filter box has focus"

    def test_single_keys_work_when_grid_focused(self, app, monkeypatch):
        app.grid.select_all()
        app.flag_selection(None)
        monkeypatch.setattr(app, "focus_get", lambda: None)
        app._key_actions["p"]()
        app.update()
        assert all(p.flag == "pick" for p in app.grid.selected_photos())


@requires_display
class TestThumbnailWorker:
    def _wait_for(self, app, cond, timeout=20.0):
        import time
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            app.update()
            if cond():
                return True
            time.sleep(0.02)
        return False

    def test_worker_populates_disk_cache_and_grid(self, app, photo_dir):
        cache_dir = photo_dir / ".photofx_cache" / "thumbs"
        assert self._wait_for(app, lambda: len(list(cache_dir.glob("*.jpg"))) >= 6)
        assert self._wait_for(app, lambda: len(app.grid.tk_images) >= 6)
        # every visible cell now shows a real image item
        for photo in app.grid.filtered:
            assert app.grid.find_withtag("img:" + str(photo.path))

    def test_worker_uses_cache_on_refilter(self, app, photo_dir):
        self._wait_for(app, lambda: len(app.grid.tk_images) >= 6)
        before = len(app.grid.tk_images)
        app.grid.select_all()
        app.flag_selection("pick")          # forces badge redraw + refresh_cells
        app.toolbar.filter_box.set("Picks")
        app._filter_changed()
        assert self._wait_for(app, lambda: len(app.grid.tk_images) == 6)
        assert before == 6  # nothing was lost by the filter round-trip

    def test_purge_on_delete(self, app, photo_dir, monkeypatch):
        import tkinter.messagebox
        monkeypatch.setattr(tkinter.messagebox, "askyesno", lambda *a, **k: True)
        cache_dir = photo_dir / ".photofx_cache" / "thumbs"
        assert self._wait_for(app, lambda: len(list(cache_dir.glob("*.jpg"))) >= 6)
        victim = app.grid.filtered[0]
        app.grid.select({str(victim.path)})
        app.delete_selection()
        remaining = list(cache_dir.glob("*.jpg"))
        assert len(remaining) == 5  # only the victim's thumbnails were purged
        # the victim's cache entry is really gone
        from photofx.lib.render import DiskThumbCache
        assert DiskThumbCache(photo_dir).get(victim, app.grid.thumb_size) is None


@requires_display
class TestIcons:
    def test_all_toolbar_icons_load(self, app):
        for name in ("folder", "rotate", "prev", "next", "zoom-in", "zoom-out",
                     "crop", "star", "close", "trash"):
            photo_img = icons.load(name)
            assert photo_img is not None, f"missing icon: {name}"
            assert photo_img.width() <= 32

    def test_missing_icon_returns_none(self, app):
        assert icons.load("does-not-exist") is None


@requires_display
class TestEmbeddedViewer:
    """The grid app launching the viewer window over its current selection."""

    def test_open_viewer_and_apply_crop(self, app, photo_dir):
        photo = app.grid.filtered[0]
        app.open_viewer(photo)
        viewer = app.viewer
        viewer.update_idletasks()
        viewer.toggle_crop()
        viewer.draft = [0.1, 0.1, 0.6, 0.7]
        viewer.apply_crop()
        stored = load_photo(photo_dir / photo.name)
        assert stored.crop == (0.1, 0.1, 0.6, 0.7)
        viewer.destroy()

    def test_viewer_delete_updates_grid(self, app, photo_dir, monkeypatch):
        import tkinter.messagebox
        monkeypatch.setattr(tkinter.messagebox, "askyesno", lambda *a, **k: True)
        photo = app.grid.filtered[0]
        app.open_viewer(photo)
        viewer = app.viewer
        viewer.update_idletasks()
        viewer.delete_current()
        assert not photo.path.exists()
        assert (photo_dir / ".photofx_trash" / photo.name).exists()
        assert photo not in app.grid.photos
        assert photo not in viewer.photos
        assert viewer.index < len(viewer.photos)
        viewer.destroy()
