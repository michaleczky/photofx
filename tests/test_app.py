"""GUI tests for the grid application (photofx.app).

These run against the real tkinter UI and are skipped automatically when
no X display is available.

Booting the App is expensive (~1 s each), so each class is written as a
chained scenario: one App per test, a sequence of user actions with
assertions along the way. Every step sets up what the next step needs;
nothing was deleted, only regrouped.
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

    def test_folder_dialog_opens_at_current_folder_and_saves(self, app, photo_dir,
                                                             tmp_path, monkeypatch):
        import tkinter.filedialog as fd
        from photofx.lib import settings
        seen = {}
        monkeypatch.setattr(fd, "askdirectory", lambda **kw: seen.update(kw) or "")
        app.open_folder()
        assert seen.get("initialdir") == str(photo_dir)

        other = tmp_path / "elsewhere"
        other.mkdir()
        app.open_folder(str(other))
        assert settings.saved_folder() == other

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

    def test_cells_center_their_content_and_stack_the_badge(self, app, photo_dir):
        import time
        from PIL import Image, ImageTk
        from photofx.app.grid import PAD

        grid = app.grid
        photo = grid.filtered[0]
        caption = next((i for i in grid.find_all()
                        if grid.type(i) == "text"
                        and grid.itemcget(i, "text").startswith(photo.name)), None)
        assert caption is not None
        assert grid.itemcget(caption, "anchor") == "n"
        assert grid.coords(caption)[0] == PAD + grid.thumb_size / 2

        path = str(photo.path)                    # 800x600 -> thumb 170x127
        grid.update_thumbnail(path, ImageTk.PhotoImage(Image.new("RGB", (170, 127))))
        x, y = grid.coords(grid.find_withtag("img:" + path)[0])[:2]
        assert y == 10 + (170 - 127) // 2   # cell origin + vertical centering
        assert x == 10                      # full-width thumb: no horizontal shift

        grid.select({path})                      # a flag badge rides on top
        app.flag_selection("pick")
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            app.update()
            if grid.find_withtag("img:" + path):
                break
            time.sleep(0.02)
        assert grid.find_withtag("img:" + path), "thumbnail never arrived"
        order = grid.find_all()
        img = grid.find_withtag("img:" + path)[0]
        overlays = grid.find_withtag("ov:" + path)
        assert overlays, "badge overlay items are missing"
        assert all(order.index(i) > order.index(img) for i in overlays), \
            "flag badge is drawn below the thumbnail"


@requires_display
class TestFlagToggleButtons:
    def test_flag_buttons_toggle_and_mixed_states(self, app, photo_dir):
        photos = app.grid.filtered[:3]
        app.grid.select({str(p.path) for p in photos})
        app.toggle_pick()                          # pick sets and persists
        assert all(load_photo(photo_dir / p.name).flag == "pick" for p in photos)
        assert app.toolbar.pick_btn.cget("style") == "Accent.TButton"
        app.toggle_pick()                          # toggling again clears
        assert all(p.flag is None for p in photos)
        assert app.toolbar.pick_btn.cget("style") == "TButton"

        first_two = app.grid.filtered[:2]
        app.grid.select({str(p.path) for p in first_two})
        app.toggle_reject()                        # pick removes a reject...
        assert all(p.flag == "reject" for p in first_two)
        app.toggle_pick()
        assert all(p.flag == "pick" for p in first_two)
        assert app.toolbar.reject_btn.cget("style") == "TButton"

        app.grid.select({str(p.path) for p in first_two})
        app.toggle_pick()                          # clear the flags again
        assert all(p.flag is None for p in first_two)

        app.grid.select({str(photos[0].path)})     # mixed selection stays off
        app.flag_selection("pick")                 # only photos[0] is picked
        app.grid.select({str(photos[1].path)})     # now only the unpicked one
        app._update_status()
        assert app.toolbar.pick_btn.cget("style") == "TButton"
        app.grid.select({str(photos[0].path)})     # the picked one: pressed
        app._update_status()
        assert app.toolbar.pick_btn.cget("style") == "Accent.TButton"


@requires_display
class TestGridSelection:
    def test_click_selects_toggles_ranges_and_moves(self, app):
        grid = app.grid
        grid.columns = 3

        click(grid, 4)                              # single click selects one
        selected = grid.selected_photos()
        assert len(selected) == 1
        assert selected[0] is grid.filtered[4]

        click(grid, 0)                              # ctrl toggles
        click(grid, 2, state=0x0004)
        assert len(grid.selection.paths) == 2
        click(grid, 0, state=0x0004)               # ctrl again removes
        assert len(grid.selection.paths) == 1

        click(grid, 1)                              # shift selects a range
        click(grid, 3, state=0x0001)
        selected = grid.selected_photos()
        assert len(selected) == 3
        assert {p.name for p in selected} == set(
            grid.filtered[i].name for i in (1, 2, 3))

        click(grid, 2)                              # no modifier -> replace
        assert len(grid.selection.paths) == 1

        click(grid, 0)                              # a click on empty area clears
        grid._on_click(FakeEvent(5, 100000, state=0))   # far below grid
        assert grid.selection.paths == set()

        grid.select_all()                           # select all / clear
        assert len(grid.selection.paths) == len(grid.filtered)
        grid.clear_selection()
        assert grid.selection.paths == set()

        click(grid, 0)                              # move clamps and anchors
        grid.move_selection(1)
        assert grid.selected_photos()[0] is grid.filtered[1]
        grid.move_selection(-50)                    # clamps at 0
        assert grid.selected_photos()[0] is grid.filtered[0]
        grid.move_selection(500)                    # clamps at end
        last = len(grid.filtered) - 1
        assert grid.selected_photos()[0] is grid.filtered[last]

        victim = grid.filtered[0]                   # removal drops both
        grid.select_all()
        grid.remove_paths([str(victim.path)])
        assert str(victim.path) not in grid.selection.paths
        assert victim not in grid.photos
        assert len(grid.filtered) == len(app.all_photos) - 1


@requires_display
class TestDoubleClick:
    """Double-click on a cell opens the viewer; the grid detects it itself."""

    def test_same_cell_twice_opens_and_other_patterns_dont(self, app):
        grid = app.grid
        grid.columns = 3
        photo = grid.filtered[0]

        click(grid, 1)                       # different cells: no open
        click(grid, 0)
        assert app.viewer is None

        click(grid, 0)                       # same cell again at once: open
        assert app.viewer is not None
        assert app.viewer.photo is photo
        app.viewer.destroy()
        app.viewer = None

        click(grid, 2)                       # the open reset the tracker
        click(grid, 0)                       # different cell: still no open
        assert app.viewer is None


@requires_display
class TestDisplayScale:
    """The app applies the display scale to its pixel metrics."""

    def test_env_override_scales_the_grid(self, photo_dir, monkeypatch):
        from photofx.app.main import App
        from photofx.lib import ui
        monkeypatch.setenv("PHOTOFX_SCALE", "2")
        app = App(restore_folder=False)
        try:
            app.open_folder(str(photo_dir))
            assert ui.SCALE == 2.0
            assert app.grid.thumb_size == 340
            assert app.grid.pad == 20
            assert app.grid.cell_w == 340 + 2 * 20
        finally:
            app.grid.thumbs.pending.clear()
            app.destroy()


@requires_display
class TestFilters:
    def test_flag_filters_and_all_photos(self, app):
        photos = app.grid.filtered
        app.toolbar.filter_box.set("Rejected")      # nothing rejected yet
        app._filter_changed()
        assert app.grid.filtered == []
        app.toolbar.filter_box.set("All photos")
        app._filter_changed()
        assert len(app.grid.filtered) == len(app.all_photos)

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


@requires_display
class TestOperations:
    def test_flag_rotate_and_delete_persist(self, app, photo_dir, monkeypatch):
        import tkinter.messagebox
        photos = app.grid.filtered[:3]
        app.grid.select({str(p.path) for p in photos})
        app.flag_selection("pick")                  # flags persist to sidecars
        for p in photos:
            assert load_photo(photo_dir / p.name).flag == "pick"

        first_two = app.grid.filtered[:2]
        app.grid.select({str(p.path) for p in first_two})
        app.rotate_selection(90)                   # rotation persists
        for p in first_two:
            assert load_photo(photo_dir / p.name).rotation == 90

        photo = app.grid.filtered[0]                # rotate remaps the crop
        photo.crop = (0.1, 0.2, 0.8, 0.9)           # (photo already at 90 deg)
        app.grid.select({str(photo.path)})
        app.rotate_selection(90)
        stored = load_photo(photo_dir / photo.name)
        assert stored.rotation == 180
        assert all(abs(a - b) < 1e-9 for a, b in
                   zip(stored.crop, (0.1, 0.1, 0.8, 0.8)))

        monkeypatch.setattr(tkinter.messagebox, "askyesno", lambda *a, **k: True)
        victims = app.grid.filtered[:2]             # delete moves to trash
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

    def test_export_cancel_write_and_step_aside(self, app, monkeypatch, tmp_path):
        from PIL import Image
        from tkinter import filedialog
        pick_folder = lambda folder: monkeypatch.setattr(
            filedialog, "askdirectory", lambda **kwargs: folder)

        pick_folder("")                           # cancelled: nothing written
        app.grid.select({str(app.grid.filtered[0].path)})
        app.export_selection()
        assert not list(tmp_path.rglob("*-edit.jpg"))

        pick_folder(str(tmp_path))                # edits baked in, nothing lost
        photos = {p.name: p for p in app.grid.filtered}
        first = photos["IMG_0001.jpg"]
        second = photos["IMG_0002.jpg"]
        first.crop = (0.25, 0.25, 0.75, 0.75)   # 800x600 -> 400x300
        second.rotation = 90                     # 600x800 -> 800x600
        app.grid.select({str(first.path), str(second.path)})
        app.export_selection()
        assert Image.open(tmp_path / "IMG_0001-edit.jpg").size == (400, 300)
        assert Image.open(tmp_path / "IMG_0002-edit.jpg").size == (800, 600)
        assert first.path.exists() and second.path.exists()  # originals kept
        assert "Exported 2" in app.statusbar.label.cget("text")

        app.grid.select({str(first.path)})      # second export steps aside
        app.export_selection()
        first_img = Image.open(tmp_path / "IMG_0001-edit.jpg")
        app.export_selection()
        assert (tmp_path / "IMG_0001-edit-1.jpg").exists()
        assert Image.open(tmp_path / "IMG_0001-edit.jpg").size == first_img.size


@requires_display
class TestKeyboardGuard:
    def test_typing_guard_and_shortcuts(self, app, monkeypatch):
        monkeypatch.setattr(app, "focus_get", lambda: None)
        assert app._typing() is False          # grid/nowhere -> shortcuts fire
        monkeypatch.setattr(app, "focus_get", lambda: app.grid)
        assert app._typing() is False
        monkeypatch.setattr(app, "focus_get", lambda: app.toolbar.filter_box)
        assert app._typing() is True           # combobox -> shortcuts suppressed

        app.grid.select_all()                 # single keys ignored in combobox
        app.flag_selection(None)
        app._key_actions["p"]()
        app.update()
        assert all(p.flag is None for p in app.grid.selected_photos()), \
            "P must not flag while the filter box has focus"

        monkeypatch.setattr(app, "focus_get", lambda: None)
        app._key_actions["p"]()               # they work when grid focused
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

    def test_worker_caches_refilters_and_purges(self, app, photo_dir, monkeypatch):
        import tkinter.messagebox
        from photofx.lib.render import DiskThumbCache

        cache_dir = photo_dir / ".photofx_cache" / "thumbs"
        assert self._wait_for(app, lambda: len(list(cache_dir.glob("*.jpg"))) >= 6)
        assert self._wait_for(app, lambda: len(app.grid.tk_images) >= 6)
        for photo in app.grid.filtered:      # every visible cell shows a real image
            assert app.grid.find_withtag("img:" + str(photo.path))

        before = len(app.grid.tk_images)     # refiltering serves from cache
        app.grid.select_all()
        app.flag_selection("pick")           # forces badge redraw + refresh_cells
        app.toolbar.filter_box.set("Picks")
        app._filter_changed()
        assert self._wait_for(app, lambda: len(app.grid.tk_images) == 6)
        assert before == 6                   # nothing was lost by the round-trip

        monkeypatch.setattr(tkinter.messagebox, "askyesno", lambda *a, **k: True)
        victim = app.grid.filtered[0]        # delete purges only the victim
        app.grid.select({str(victim.path)})
        app.delete_selection()
        remaining = list(cache_dir.glob("*.jpg"))
        assert len(remaining) == 5
        assert DiskThumbCache(photo_dir).get(victim, app.grid.thumb_size) is None


@requires_display
class TestIcons:
    def test_toolbar_icons_load_and_missing_is_none(self, app):
        for name in ("folder", "rotate", "prev", "next", "zoom-in", "zoom-out",
                     "crop", "star", "close", "trash"):
            photo_img = icons.load(name)
            assert photo_img is not None, f"missing icon: {name}"
            assert photo_img.width() <= 32
        assert icons.load("does-not-exist") is None


@requires_display
class TestEmbeddedViewer:
    """The grid app launching the viewer window over its current selection."""

    def test_viewer_crop_persists_and_delete_updates_grid(self, app, photo_dir,
                                                           monkeypatch):
        import tkinter.messagebox
        photo = app.grid.filtered[0]
        app.open_viewer(photo)
        viewer = app.viewer
        viewer.update_idletasks()
        viewer.toggle_crop()
        viewer.draft = [0.1, 0.1, 0.6, 0.7]
        viewer.apply_crop()
        stored = load_photo(photo_dir / photo.name)
        assert stored.crop == (0.1, 0.1, 0.6, 0.7)

        monkeypatch.setattr(tkinter.messagebox, "askyesno", lambda *a, **k: True)
        viewer.delete_current()
        assert not photo.path.exists()
        assert (photo_dir / ".photofx_trash" / photo.name).exists()
        assert photo not in app.grid.photos
        assert photo not in viewer.photos
        assert viewer.index < len(viewer.photos)
        viewer.destroy()


@requires_display
class TestRawWarning:
    """Grid app: warn once when a folder has RAW files but rawpy is missing."""

    def test_warns_on_open_and_not_on_rescan(self, photo_dir, monkeypatch):
        from photofx.app.main import App
        from photofx.lib import rawfile, ui

        (photo_dir / "IMG_9999.CR2").write_bytes(b"fake raw")
        monkeypatch.setattr(rawfile, "rawpy", None)   # simulate missing rawpy
        calls = []
        monkeypatch.setattr(ui.messagebox, "showwarning",
                            lambda *a, **k: calls.append(a))

        app = App(restore_folder=False)
        try:
            app.open_folder(str(photo_dir))
            assert len(calls) == 1
            assert "1 RAW file (CR2)" in calls[0][1]
            assert "IMG_9999.CR2" not in {p.name for p in app.all_photos}
            app.rescan()                              # same folder: no re-nag
            assert len(calls) == 1
        finally:
            app.grid.thumbs.pending.clear()
            app.destroy()

    def test_exclude_pattern_suppresses_the_warning(self, photo_dir, monkeypatch):
        import json
        from photofx.app.main import App
        from photofx.lib import rawfile, settings, ui

        (photo_dir / "IMG_9999.CR2").write_bytes(b"fake raw")
        monkeypatch.setattr(rawfile, "rawpy", None)
        cfg = settings.config_dir()
        cfg.mkdir(parents=True, exist_ok=True)
        (cfg / "settings.json").write_text(
            json.dumps({"exclude": ["CR2$"]}), encoding="utf-8")
        calls = []
        monkeypatch.setattr(ui.messagebox, "showwarning",
                            lambda *a, **k: calls.append(a))

        app = App(restore_folder=False)
        try:
            app.open_folder(str(photo_dir))
            assert calls == []       # deliberately excluded RAWs don't nag
        finally:
            app.grid.thumbs.pending.clear()
            app.destroy()
