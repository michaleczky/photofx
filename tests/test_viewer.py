"""Tests for the viewer application (photofx.viewer).

The viewer is tested as its own application: on its own Tk root, without
the grid app, plus the standalone entry point (python -m photofx.viewer).

GUI boots are expensive (Tk root + first full-resolution render, roughly
1.5 s each), so each class is written as chained scenario tests: one
viewer boot, then a sequence of user actions with assertions along the
way. Every step sets up what the next step needs; nothing is deleted,
only regrouped.
"""

from __future__ import annotations

import subprocess
import sys
import time

import pytest

from tests.conftest import DISPLAY_OK

pytest.importorskip("PIL")

from photofx.lib.catalog import load_photo, save_photo, scan_folder  # noqa: E402

requires_display = pytest.mark.skipif(not DISPLAY_OK, reason="no X display available")

pytestmark = pytest.mark.gui


@pytest.fixture
def viewer(photo_dir):
    """A viewer window on its own withdrawn root, sidecars saved on change."""
    import tkinter as tk
    from photofx.viewer.viewer import Viewer

    root = tk.Tk()
    root.withdraw()
    photos = scan_folder(photo_dir).photos
    window = Viewer(root, photos, 0, on_change=save_photo)
    window.update_idletasks()
    yield window
    job = getattr(window, "_show_job", None)     # a pending debounce redraw
    if job is not None:                          # would fire on a dead widget
        try:
            window.after_cancel(job)
        except Exception:
            pass
    if window.winfo_exists():
        window.destroy()
    root.destroy()


@requires_display
class TestFlagToggles:
    def test_flag_toggles_round_trip(self, viewer, photo_dir):
        name = viewer.photo.name
        stored = lambda: load_photo(photo_dir / name)

        viewer.toggle_pick()                      # pick sets and persists
        assert viewer.photo.flag == "pick"
        assert stored().flag == "pick"
        viewer.toggle_pick()                      # toggling again clears
        assert viewer.photo.flag is None
        assert stored().flag is None

        viewer.set_flag("reject")                 # pick replaces reject...
        viewer.toggle_pick()
        assert viewer.photo.flag == "pick"
        viewer.toggle_reject()                    # ...and vice versa
        assert viewer.photo.flag == "reject"

        viewer.toggle_pick()                      # buttons show toggled state
        viewer._show(keep_crop=True)
        assert viewer.toolbar.pick_btn.cget("style") == "Accent.TButton"
        assert viewer.toolbar.reject_btn.cget("style") == "TButton"
        viewer.toggle_pick()
        viewer._show(keep_crop=True)
        assert viewer.toolbar.pick_btn.cget("style") == "TButton"

        viewer.set_flag("reject")                 # info label spells it out
        text = viewer.toolbar.info.cget("text")
        assert "REJECT" in text
        assert viewer.photo.name in text


@requires_display
class TestZoom:
    def test_zoom_wheel_pan_and_reset(self, viewer):
        class Ev:
            x = 10
            y = 10
            delta = 120

        viewer._show()
        viewer.view.zoom_by(1.25)                 # in, then out
        assert viewer.view.zoom == 1.25
        viewer.view.zoom_by(1 / 1.25)
        assert viewer.view.zoom == 1.0
        viewer.view.zoom_by(1 / 1.25)              # cannot go below fit
        assert viewer.view.zoom == 1.0

        viewer.view.zoom_by(1.25)                  # image larger than window
        viewer._show(keep_crop=True)
        old = viewer.view.img_box
        viewer.view.pan_by(-5, -5)                 # within bounds: exact shift
        assert viewer.view.img_box[0] == old[0] - 5
        dw = old[2] - old[0]
        viewer.view.pan_by(-10 ** 6, -10 ** 6)     # way out: clamped
        assert viewer.view.img_box[0] == viewer.view.canvas.winfo_width() - dw

        viewer.navigate(1)                         # navigation resets the view
        assert viewer.view.zoom == 1.0
        assert (viewer.view.pan_x, viewer.view.pan_y) == (0, 0)

        viewer._on_wheel(Ev())                     # wheel zooms in and out
        assert viewer.view.zoom == 1.25
        Ev.delta = -120
        viewer._on_wheel(Ev())
        assert viewer.view.zoom == 1.0


@requires_display
class TestShowOriginal:
    def test_original_shows_uncropped(self, viewer):
        photo = viewer.photos[0]
        viewer.toggle_crop()
        viewer.draft = [0.1, 0.1, 0.6, 0.7]
        viewer.apply_crop()
        assert photo.crop is not None

        viewer.toggle_original()
        assert viewer.show_original is True
        assert viewer.toolbar.original_btn.cget("style") == "Accent.TButton"
        viewer._show(keep_crop=True)
        bw, bh = viewer.view.base.size
        ox, oy, ox2, oy2 = viewer.view.img_box
        assert abs((ox2 - ox) / (oy2 - oy) - bw / bh) < 0.01

        viewer.toggle_original()
        assert viewer.show_original is False
        viewer._show(keep_crop=True)
        ox, oy, ox2, oy2 = viewer.view.img_box
        cw = photo.crop[2] - photo.crop[0]
        chh = photo.crop[3] - photo.crop[1]
        assert abs((ox2 - ox) / (oy2 - oy) - (bw * cw) / (bh * chh)) < 0.05


@requires_display
class TestViewerCrop:
    def test_crop_apply_esc_reject_clear_rotate(self, viewer, photo_dir):
        photo = viewer.photos[0]
        stored = lambda: load_photo(photo_dir / photo.name)

        viewer.toggle_crop()                       # apply persists
        viewer.draft = [0.1, 0.1, 0.6, 0.7]
        viewer.apply_crop()
        assert stored().crop == (0.1, 0.1, 0.6, 0.7)
        assert viewer.crop_mode is False

        viewer.toggle_crop()                       # Esc leaves the crop as-is
        viewer.draft = [0.1, 0.1, 0.5, 0.5]
        viewer._exit_crop()
        assert stored().crop == (0.1, 0.1, 0.6, 0.7)

        viewer.toggle_crop()                        # a tiny crop is rejected
        viewer.draft = [0.4, 0.4, 0.41, 0.45]
        viewer.apply_crop()
        assert stored().crop == (0.1, 0.1, 0.6, 0.7)

        viewer.clear_crop()                        # clear resets to nothing
        assert stored().crop is None

        viewer.toggle_crop()                        # rotate remaps the crop
        viewer.draft = [0.1, 0.2, 0.8, 0.9]
        viewer.apply_crop()
        viewer.rotate(90)
        after = stored()
        assert after.rotation == 90
        assert all(abs(a - b) < 1e-9 for a, b in
                   zip(after.crop, (1 - 0.9, 0.1, 1 - 0.2, 0.8)))


@requires_display
class TestCropToolbar:
    def _pixel_ratio(self, viewer):
        x0, y0, x1, y1 = viewer.draft
        bw, bh = viewer.view.base.size
        return (x1 - x0) * bw / ((y1 - y0) * bh)

    def test_bar_layout(self, viewer):
        viewer.update()                            # bar only in crop mode
        assert not viewer.crop_toolbar.frame.winfo_ismapped()
        viewer.toggle_crop()
        viewer.update()
        assert viewer.crop_toolbar.frame.winfo_ismapped()
        assert viewer.crop_toolbar.frame.winfo_rooty() \
            < viewer.toolbar.frame.winfo_rooty()   # above the main toolbar
        labels = [str(w.cget("text")) for w in viewer.crop_toolbar.frame.winfo_children()
                  if w.winfo_class() == "TButton"]
        assert "Apply crop" in labels
        assert "Clear crop" in labels
        viewer._exit_crop()
        viewer.update()
        assert not viewer.crop_toolbar.frame.winfo_ismapped()

    def test_ratio_constraints(self, viewer, photo_dir):
        viewer._show()
        viewer.toggle_crop()

        viewer.set_ratio("4:3")                    # ratio reshapes the draft
        assert viewer.crop.ratio.label == "4:3"
        assert abs(self._pixel_ratio(viewer) - 4 / 3) < 0.01
        assert viewer.crop_toolbar.ratio_buttons["4:3"].cget("style") \
            == "Accent.TButton"

        viewer.set_ratio("16:9")                   # toggling off returns to free
        viewer.set_ratio("16:9")
        assert viewer.crop.ratio.label is None
        assert viewer.crop_toolbar.ratio_buttons["16:9"].cget("style") == "TButton"

        viewer.set_ratio("original")              # original matches the aspect
        bw, bh = viewer.view.base.size
        assert abs(self._pixel_ratio(viewer) - bw / bh) < 0.01

        viewer.set_ratio("4:3")                   # orientation swap flips it
        viewer.swap_orientation()
        assert viewer.crop.ratio.transposed is True
        assert abs(self._pixel_ratio(viewer) - 3 / 4) < 0.01
        assert viewer.crop_toolbar.orientation_btn.cget("style") \
            == "Accent.TButton"
        assert "3:4" in viewer.toolbar.info.cget("text")

        viewer.set_ratio("4:3")                   # swap without a ratio
        viewer.swap_orientation()                 # adopts the original aspect
        assert viewer.crop.ratio.label == "original"
        assert abs(self._pixel_ratio(viewer) - bh / bw) < 0.01

        viewer.set_ratio("1:1")                   # edge drag keeps the ratio
        ox, oy, ox2, oy2 = viewer.view.img_box
        viewer.crop.start_drag("e", 0.5, 0.5)
        viewer.crop.motion(0.9, 0.6, viewer.view.size)   # rel coords
        x0, y0, x1, y1 = viewer.draft
        assert abs((x1 - x0) * bw - (y1 - y0) * bh) < 2  # square in pixels

        viewer.set_ratio("16:9")                  # a fresh rect keeps it too
        rect = viewer.crop.new_rect(0.2, 0.2, 0.8, 0.8, viewer.view.size)
        w = (rect[2] - rect[0]) * bw
        h = (rect[3] - rect[1]) * bh
        assert abs(w / h - 16 / 9) < 0.01

        viewer._exit_crop()                       # a fresh session seeds the
        viewer.crop.draft = None                  # default draft, like the
        viewer.toggle_crop()                      # original single-shot test
        viewer.set_ratio("4:3")                  # a ratio crop applies
        draft = tuple(viewer.draft)
        viewer.apply_crop()
        stored = load_photo(photo_dir / viewer.photo.name)
        assert stored.crop is not None
        # save_photo rounds crop values to 6 decimals in the sidecar
        assert all(abs(a - b) < 1e-6 for a, b in zip(stored.crop, draft))
        assert viewer.crop_mode is False


@requires_display
class TestViewerNavigation:
    def test_navigate_flags_rotate(self, viewer, photo_dir):
        viewer.navigate(-1)                        # wraps to last...
        assert viewer.index == len(viewer.photos) - 1
        viewer.navigate(1)                         # ...and back to first
        assert viewer.index == 0

        name = viewer.photo.name                   # flags persist
        viewer.set_flag("reject")
        assert load_photo(photo_dir / name).flag == "reject"
        viewer.set_flag(None)
        assert load_photo(photo_dir / name).flag is None

        viewer.rotate(90)                          # rotation persists
        assert load_photo(photo_dir / name).rotation == 90


@requires_display
class TestViewerRemoveCurrent:
    def test_remove_clamps_and_can_empty(self, viewer):
        viewer.navigate(len(viewer.photos) - 1)    # deleting the last clamps
        victim = viewer.photo
        viewer.remove_current()
        assert victim not in viewer.photos
        assert viewer.index == len(viewer.photos) - 1

        while viewer.photos:                       # the whole list can go
            viewer.remove_current()
        assert viewer.photos == []
        assert viewer.index == 0

    def test_delete_flow_like_standalone_app(self, viewer, photo_dir, monkeypatch):
        import tkinter.messagebox as mb
        from photofx.lib.ops import delete_photo

        monkeypatch.setattr(mb, "askyesno", lambda *a, **k: True)

        def on_delete(photo):
            delete_photo(photo_dir, photo)
            viewer.remove_current()

        viewer.on_delete = on_delete  # same wiring photofx.viewer uses
        viewer.navigate(2)
        victim = viewer.photo
        viewer.delete_current()
        assert not victim.path.exists()
        assert (photo_dir / ".photofx_trash" / victim.name).exists()
        assert victim not in viewer.photos


@requires_display
class TestEnhancePane:
    def test_pane_toggle_sliders_and_persistence(self, viewer, photo_dir):
        from photofx.lib.catalog import EDIT_KEYS

        viewer.toggle_enhance()                    # pane shows and hides
        assert viewer.enhance_visible
        assert viewer.enhance_pane.frame.winfo_manager() == "pack"
        assert set(viewer.enhance_pane.scales) == set(EDIT_KEYS)
        for scale in viewer.enhance_pane.scales.values():
            assert float(scale.get()) == 0.0        # sliders start at zero

        name = viewer.photo.name
        viewer.enhance_pane.scales["exposure"].set(0.5)   # drag previews
        assert viewer._live_edits is not None
        viewer._show(keep_crop=True)
        assert abs(viewer.view.edits["exposure"] - 0.5) < 1e-9
        assert viewer.photo.edits == {}            # not stored while dragging
        viewer.commit_enhance()                    # release persists
        assert abs(viewer.photo.edits["exposure"] - 0.5) < 1e-9
        assert load_photo(photo_dir / name).edits["exposure"] == 0.5
        viewer.enhance_pane.scales["exposure"].set(0)    # back to no edits
        viewer.commit_enhance()
        assert viewer.photo.edits == {}

        viewer.enhance_pane.scales["contrast"].set(25)   # zero is not stored
        viewer.commit_enhance()
        assert viewer.photo.edits == {"contrast": 25.0}
        viewer.enhance_pane.scales["contrast"].set(0)
        viewer.commit_enhance()
        assert viewer.photo.edits == {}

        viewer.enhance_pane.scales["tint"].set(-15)     # navigation resyncs
        viewer.commit_enhance()
        viewer.navigate(1)                         # photo without edits
        assert viewer.photo.edits == {}
        for scale in viewer.enhance_pane.scales.values():
            assert float(scale.get()) == 0.0
        viewer.navigate(-1)                       # back to the edited one
        assert abs(float(viewer.enhance_pane.scales["tint"].get()) + 15) < 1e-9

        viewer.enhance_pane.scales["exposure"].set(1.0)  # closing keeps edits
        viewer.commit_enhance()
        viewer.toggle_enhance()                    # close
        assert viewer.photo.edits                  # the earlier edit persists
        assert viewer._live_edits is None
        assert not viewer.enhance_visible          # and the pane is hidden
        assert viewer.enhance_pane.frame.winfo_manager() == ""

    def test_auto_and_reset(self, viewer, photo_dir):
        name = viewer.photo.name
        viewer.toggle_enhance()
        viewer.auto_enhance()                      # Auto suggests from pixels
        assert viewer.photo.edits                  # something was suggested
        assert viewer._live_edits is None          # no dangling drag state
        stored = load_photo(photo_dir / name).edits
        assert stored == viewer.photo.edits
        for key, scale in viewer.enhance_pane.scales.items():
            assert abs(float(scale.get()) - stored.get(key, 0.0)) < 1e-9

        viewer.enhance_pane.scales["saturation"].set(40)
        viewer.commit_enhance()
        assert viewer.photo.edits
        viewer.reset_enhance()                    # Reset clears everything
        assert viewer.photo.edits == {}
        assert load_photo(photo_dir / name).edits == {}

    def test_show_original_ignores_edits(self, viewer):
        viewer.toggle_enhance()
        viewer.enhance_pane.scales["temp"].set(30)
        viewer.commit_enhance()
        assert "[edited]" in viewer.toolbar.info.cget("text")
        viewer.toggle_original()
        viewer._show(keep_crop=True)
        assert viewer.view.edits == {}
        viewer.toggle_original()
        viewer._show(keep_crop=True)
        assert viewer.view.edits == {"temp": 30.0}

    def test_pane_visibility_is_remembered(self, photo_dir):
        import tkinter as tk
        from photofx.lib import settings
        from photofx.viewer.viewer import Viewer

        root = tk.Tk()
        root.withdraw()
        photos = scan_folder(photo_dir).photos
        assert settings.get_value("enhance_pane", False) is False
        first = Viewer(root, list(photos), 0)
        assert not first.enhance_visible        # hidden on first launch
        first.toggle_enhance()                  # leave it open
        first.destroy()

        second = Viewer(root, list(photos), 0)  # a fresh viewer remembers
        assert second.enhance_visible
        assert second.enhance_pane.frame.winfo_manager() == "pack"
        second.toggle_enhance()                 # leave it closed
        second.destroy()

        third = Viewer(root, list(photos), 0)
        assert not third.enhance_visible
        third.destroy()
        root.destroy()


@requires_display
class TestFiltersPane:
    def _captions(self, viewer):
        """The caption of every tile in the pane."""
        texts = []
        for row in viewer.filters_pane.body.winfo_children():
            for tile in row.winfo_children():
                for widget in tile.winfo_children():
                    if widget.winfo_class() == "TLabel":
                        texts.append(str(widget.cget("text")))
        return texts

    def test_looks_preview_store_and_clear(self, viewer, photo_dir):
        from photofx.lib.looks import LOOKS

        name = viewer.photo.name
        viewer.toggle_filters()                    # pane shows and hides
        assert viewer.filter_visible
        assert viewer.filters_pane.frame.winfo_manager() == "pack"
        assert self._captions(viewer)[0] == "Original"    # tile order
        assert self._captions(viewer)[1:] == list(LOOKS.values())

        viewer.live_filter("noir")                 # hover previews, no store
        viewer._show(keep_crop=True)
        assert viewer.view.look == "noir"
        assert viewer.photo.filter is None         # preview only
        assert load_photo(photo_dir / name).filter is None
        viewer.cancel_filter()
        viewer._show(keep_crop=True)
        assert viewer.view.look is None            # back to the stored look

        viewer.commit_filter("sepia")              # a click stores the look
        assert viewer.photo.filter == "sepia"
        assert viewer.view.look == "sepia"         # rendered right away
        assert load_photo(photo_dir / name).filter == "sepia"

        viewer.commit_filter("mono")               # hovering Original previews
        viewer.live_filter("")                     # no look, but keeps mono
        viewer._show(keep_crop=True)
        assert viewer.view.look is None
        assert viewer.photo.filter == "mono"       # not cleared by the hover

        viewer.commit_filter("")                   # the Original tile clears
        assert viewer.photo.filter is None
        assert load_photo(photo_dir / name).filter is None

        viewer.toggle_filters()                    # button toggled state
        viewer._show(keep_crop=True)
        assert viewer.toolbar.filters_btn.cget("style") == "TButton"
        viewer.toggle_filters()
        viewer._show(keep_crop=True)
        assert viewer.toolbar.filters_btn.cget("style") == "Accent.TButton"

        viewer.toggle_original()                   # Original ignores the look
        viewer._show(keep_crop=True)
        assert viewer.view.look is None
        assert viewer.view.edits == {}
        viewer.toggle_original()

        viewer.commit_filter("fade")               # info line marks it
        assert "[edited]" in viewer.toolbar.info.cget("text")

        viewer.navigate(1)                         # pane follows navigation
        assert len(self._captions(viewer)) == len(LOOKS) + 1
        assert viewer.view.look is None           # the new photo is unfiltered

        while viewer.photos:                       # pane empties with the list
            viewer.remove_current()
        viewer._photo_changed()
        assert self._captions(viewer) == []

    def test_pane_visibility_is_remembered(self, photo_dir):
        import tkinter as tk
        from photofx.lib import settings
        from photofx.viewer.viewer import Viewer

        root = tk.Tk()
        root.withdraw()
        photos = scan_folder(photo_dir).photos
        assert settings.get_value("filters_pane", False) is False
        first = Viewer(root, list(photos), 0)
        assert not first.filter_visible        # hidden on first launch
        first.toggle_filters()                 # leave it open
        first.destroy()

        second = Viewer(root, list(photos), 0)  # a fresh viewer remembers
        assert second.filter_visible
        assert second.filters_pane.frame.winfo_manager() == "pack"
        second.toggle_filters()                 # leave it closed
        second.destroy()

        third = Viewer(root, list(photos), 0)
        assert not third.filter_visible
        third.destroy()
        root.destroy()


@requires_display
class TestInfoPane:
    def _texts(self, viewer):
        """Every label text in the pane, headers and row values alike."""
        texts = []
        for child in viewer.info_pane.body.winfo_children():
            if child.winfo_class() == "TFrame":
                for widget in child.winfo_children():
                    texts.append(str(widget.cget("text")))
            elif child.winfo_class() == "TLabel":
                texts.append(str(child.cget("text")))
        return texts

    def test_pane_toggle_and_navigation(self, viewer):
        viewer.toggle_info()                      # pane shows and hides
        assert viewer.info_visible
        assert viewer.info_pane.frame.winfo_manager() == "pack"
        viewer.toggle_info()
        assert not viewer.info_visible
        assert viewer.info_pane.frame.winfo_manager() == ""

        viewer.toggle_info()                      # button toggled state
        viewer._show(keep_crop=True)
        assert viewer.toolbar.info_btn.cget("style") == "Accent.TButton"
        viewer.toggle_info()
        viewer._show(keep_crop=True)
        assert viewer.toolbar.info_btn.cget("style") == "TButton"

        viewer.toggle_info()                      # pane follows navigation
        assert viewer.photos[0].name in self._texts(viewer)
        viewer.navigate(1)
        assert viewer.photos[1].name in self._texts(viewer)

        while viewer.photos:                      # pane empties with the list
            viewer.remove_current()
        viewer._photo_changed()
        assert self._texts(viewer) == []

    def test_pane_shows_file_and_camera_info(self, tmp_path):
        import tkinter as tk
        from tests.conftest import make_exif_image
        from photofx.viewer.viewer import Viewer

        folder = tmp_path / "cam"
        folder.mkdir()
        make_exif_image(folder / "cam.jpg", make="TestCam", model="Model X100",
                        exposure=(1, 125), aperture=(28, 10), iso=200)
        root = tk.Tk()
        root.withdraw()
        window = Viewer(root, scan_folder(folder).photos, 0)
        try:
            window.toggle_info()
            texts = self._texts(window)
            assert "FILE" in texts and "CAMERA" in texts
            for expected in ("cam.jpg", "JPEG", "800 x 600 px",
                             "TestCam Model X100", "1/125 s", "f/2.8",
                             "ISO 200"):
                assert expected in texts
        finally:
            window.destroy()
            root.destroy()

    def test_pane_visibility_is_remembered(self, photo_dir):
        import tkinter as tk
        from photofx.lib import settings
        from photofx.viewer.viewer import Viewer

        root = tk.Tk()
        root.withdraw()
        photos = scan_folder(photo_dir).photos
        assert settings.get_value("info_pane", False) is False
        first = Viewer(root, list(photos), 0)
        assert not first.info_visible          # hidden on first launch
        first.toggle_info()                    # leave it open
        first.destroy()

        second = Viewer(root, list(photos), 0)
        assert second.info_visible
        assert second.info_pane.frame.winfo_manager() == "pack"
        second.toggle_info()                   # leave it closed
        second.destroy()

        third = Viewer(root, list(photos), 0)
        assert not third.info_visible
        third.destroy()
        root.destroy()


@requires_display
class TestSidePane:
    """Enhance and info share one right-hand column: enhance above info."""

    def test_both_panes_stack_in_one_column(self, viewer):
        viewer.toggle_enhance()
        viewer.toggle_info()
        viewer.update()
        assert viewer.side_pane.winfo_manager() == "pack"
        enhance = viewer.enhance_pane.frame
        info = viewer.info_pane.frame
        assert enhance.winfo_rootx() == info.winfo_rootx()   # same column
        assert enhance.winfo_rooty() < info.winfo_rooty()    # enhance on top

        viewer.toggle_info()                    # reopen the other way round:
        viewer.toggle_enhance()                 # info first, enhance second
        viewer.toggle_info()
        viewer.toggle_enhance()
        viewer.update()
        assert (viewer.enhance_pane.frame.winfo_rooty()
                < viewer.info_pane.frame.winfo_rooty())

        viewer.toggle_enhance()                 # column stays while one is on
        assert viewer.side_pane.winfo_manager() == "pack"   # info still on
        viewer.toggle_info()
        assert viewer.side_pane.winfo_manager() == ""

        viewer.toggle_info()                   # a single pane uses it too
        viewer.update()
        assert viewer.side_pane.winfo_manager() == "pack"
        assert viewer.info_pane.frame.winfo_manager() == "pack"
        assert not viewer.enhance_pane.frame.winfo_ismapped()


@requires_display
class TestViewerExport:
    """The Export action: save dialog, baked pixels, original untouched."""

    def _dialog(self, monkeypatch, chosen):
        from tkinter import filedialog
        monkeypatch.setattr(filedialog, "asksaveasfilename",
                            lambda **kwargs: chosen)

    def test_export_dialogs_and_pixels(self, viewer, photo_dir, monkeypatch):
        from PIL import Image
        import tkinter.messagebox as mb

        self._dialog(monkeypatch, "")               # cancel writes nothing
        viewer.export_current()
        assert not list(photo_dir.glob("*-edit.jpg"))

        out = photo_dir / "handed_off.jpg"          # baked pixels
        self._dialog(monkeypatch, str(out))
        photo = viewer.photo                       # beach.png: 1000x650
        photo.crop = (0.25, 0.25, 0.75, 0.75)
        viewer.export_current()
        assert Image.open(out).size == (500, 325)
        assert "Exported" in viewer.toolbar.info.cget("text")
        assert not photo.sidecar.exists()  # export never writes the sidecar

        errors = []                                # original overwrite refused
        monkeypatch.setattr(mb, "showerror", lambda *a, **k: errors.append(a))
        self._dialog(monkeypatch, str(viewer.photo.path))
        viewer.export_current()
        assert errors
        assert viewer.photo.path.stat().st_size > 0  # still there, untouched


@requires_display
@pytest.mark.slow
class TestStandaloneEntry:
    """python -m photofx.viewer — argument validation and launch smoke.

    Marked slow: each launch boots a real subprocess and waits a fixed
    few seconds, so these run out of the quick loop (`pytest -m "not slow"`).
    """

    def test_invalid_folder_shows_error(self, monkeypatch, tmp_path):
        import tkinter.messagebox as mb
        from photofx.viewer.__main__ import main
        calls = []
        monkeypatch.setattr(mb, "showerror", lambda *a, **k: calls.append("error"))
        monkeypatch.setattr(mb, "showinfo", lambda *a, **k: calls.append("info"))
        main([str(tmp_path / "does-not-exist")])
        assert calls == ["error"]

    def test_empty_folder_shows_info(self, monkeypatch, tmp_path):
        import tkinter.messagebox as mb
        from photofx.viewer.__main__ import main
        (tmp_path / "empty").mkdir()
        calls = []
        monkeypatch.setattr(mb, "showerror", lambda *a, **k: calls.append("error"))
        monkeypatch.setattr(mb, "showinfo", lambda *a, **k: calls.append("info"))
        main([str(tmp_path / "empty")])
        assert calls == ["info"]

    def test_cancelled_dialog_returns_quietly(self, monkeypatch):
        from tkinter import filedialog
        from photofx.viewer.__main__ import main
        monkeypatch.setattr(filedialog, "askdirectory", lambda **k: "")
        main([])  # must return without error

    def test_launch_stays_up_and_saves_folder(self, photo_dir):
        """One boot covers both smoke concerns: alive + folder remembered."""
        from photofx.lib import settings
        proc = subprocess.Popen(
            [sys.executable, "-m", "photofx.viewer", str(photo_dir)],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        try:
            time.sleep(3)
            assert proc.poll() is None, "viewer exited unexpectedly"
        finally:
            proc.terminate()
            out, err = proc.communicate(timeout=10)
        assert b"Traceback" not in err, err.decode()
        assert settings.saved_folder() == photo_dir

    def test_launch_without_args_uses_saved_folder(self, photo_dir):
        from photofx.lib import settings
        settings.save_folder(photo_dir)
        proc = subprocess.Popen(
            [sys.executable, "-m", "photofx.viewer"],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        try:
            time.sleep(3)
            assert proc.poll() is None, "viewer exited instead of showing the saved folder"
        finally:
            proc.terminate()
            proc.communicate(timeout=10)


@requires_display
class TestStandaloneRawWarning:
    """Standalone viewer: a RAW-only folder without rawpy explains itself."""

    def test_raw_only_folder_warns_instead_of_no_photos(self, monkeypatch, tmp_path):
        import tkinter.messagebox as mb
        from photofx.lib import rawfile, ui
        from photofx.viewer.__main__ import main

        folder = tmp_path / "rawonly"
        folder.mkdir()
        (folder / "IMG_0001.CR2").write_bytes(b"fake raw")
        monkeypatch.setattr(rawfile, "rawpy", None)   # simulate missing rawpy
        calls = []
        monkeypatch.setattr(mb, "showinfo", lambda *a, **k: calls.append("info"))
        monkeypatch.setattr(ui.messagebox, "showwarning",
                            lambda *a, **k: calls.append("warning"))
        main([str(folder)])       # returns before the mainloop: nothing to show
        assert calls == ["warning"]


@requires_display
@pytest.mark.usefixtures("requires_rawpy")
class TestRawViewer:
    """RAW photos in the viewer: async develop, fast rotation, fallbacks."""

    def _wait_base(self, window, timeout=15.0):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            window.update()
            if window.view.base is not None:
                return True
            time.sleep(0.02)
        return False

    def _window(self, root, photo):
        from photofx.viewer.viewer import Viewer
        return Viewer(root, [photo], 0)

    def test_develops_async_then_rotates_without_redemosaic(self, tmp_path, monkeypatch):
        import tkinter as tk
        from photofx.lib import rawfile
        from photofx.lib.catalog import Photo
        from tests.dngfactory import write_dng

        calls = []
        real = rawfile.open_raw
        monkeypatch.setattr(rawfile, "open_raw",
                            lambda *a, **k: calls.append(1) or real(*a, **k))

        path = write_dng(tmp_path / "a.dng", width=96, height=64)
        root = tk.Tk()
        root.withdraw()
        window = self._window(root, Photo(path=path))
        try:
            assert self._wait_base(window)          # async develop finished
            assert window.view.base.size == (96, 64)
            assert window.view.matches(window.photo)
            assert len(calls) == 1

            window.rotate(90)                       # derived, not re-demosaiced
            assert window.view.base.size == (64, 96)
            assert window.view.matches(window.photo)
            assert len(calls) == 1
            assert not window.view.loading
        finally:
            window.destroy()
            root.destroy()

    def test_navigation_cancels_stale_develop(self, tmp_path):
        import tkinter as tk
        from photofx.lib.catalog import Photo
        from tests.dngfactory import write_dng

        first = write_dng(tmp_path / "a.dng")
        second = write_dng(tmp_path / "b.dng")
        root = tk.Tk()
        root.withdraw()
        window = self._window(root, Photo(path=first))
        window.photos.append(Photo(path=second))
        try:
            window.update()                         # first develop starts
            window.navigate(1)                      # away before it finishes
            assert self._wait_base(window)
            assert window.view.matches(window.photo)
            assert window.view.base_key[0] == str(second)
        finally:
            window.destroy()
            root.destroy()

    def test_corrupt_raw_fails_without_retry_loop(self, tmp_path):
        import tkinter as tk
        from photofx.lib.catalog import Photo

        bad = tmp_path / "bad.dng"
        bad.write_bytes(b"not a raw file")
        root = tk.Tk()
        root.withdraw()
        window = self._window(root, Photo(path=bad))
        try:
            deadline = time.monotonic() + 15
            while time.monotonic() < deadline:      # wait for the develop to start
                window.update()
                if window.view.loading:
                    break
                time.sleep(0.01)
            while window.view.loading and time.monotonic() < deadline:
                window.update()
                time.sleep(0.02)
            assert window.view.base is None
            assert not window.view.loading
            gen = window.view._gen
            for _ in range(5):                      # redraws must not retry
                window.update()
                time.sleep(0.05)
            assert window.view._gen == gen
        finally:
            window.destroy()
            root.destroy()

    def test_filters_fall_back_to_fast_preview(self, tmp_path, monkeypatch):
        import tkinter as tk
        from photofx.lib.catalog import Photo
        from photofx.viewer import filters as filters_mod
        from tests.dngfactory import preview_jpeg, write_dng

        path = write_dng(tmp_path / "a.dng", preview_jpeg=preview_jpeg((48, 32)))
        root = tk.Tk()
        root.withdraw()
        photo = Photo(path=path)
        window = self._window(root, photo)
        try:
            calls = []
            real = filters_mod.open_rotated_preview
            monkeypatch.setattr(filters_mod, "open_rotated_preview",
                                lambda p: calls.append(p) or real(p))
            window.view.invalidate()                # no base -> fallback path
            window.filters_pane.sync(photo)
            assert calls == [photo]
            assert window.filters_pane.body.winfo_children()   # tiles built
        finally:
            window.destroy()
            root.destroy()

    def test_auto_enhance_on_raw(self, tmp_path):
        import tkinter as tk
        from photofx.lib.catalog import Photo
        from tests.dngfactory import write_dng

        path = write_dng(tmp_path / "a.dng")
        root = tk.Tk()
        root.withdraw()
        window = self._window(root, Photo(path=path))
        try:
            window.toggle_enhance()
            window.auto_enhance()                   # synchronous ensure_base
            assert window.view.base is not None
            assert isinstance(window.photo.edits, dict)
        finally:
            window.destroy()
            root.destroy()

    def test_info_pane_shows_raw_metadata(self, tmp_path):
        import tkinter as tk
        from photofx.lib.catalog import Photo
        from tests.dngfactory import write_dng

        path = write_dng(tmp_path / "a.dng")
        root = tk.Tk()
        root.withdraw()
        window = self._window(root, Photo(path=path))
        try:
            window.toggle_info()
            texts = []
            for child in window.info_pane.body.winfo_children():
                if child.winfo_class() == "TFrame":
                    for widget in child.winfo_children():
                        texts.append(str(widget.cget("text")))
                elif child.winfo_class() == "TLabel":
                    texts.append(str(child.cget("text")))
            for expected in ("DNG", "96 x 64 px", "photofx SyntheticDNG",
                             "1/125 s", "f/2.8", "ISO 200", "50 mm",
                             "TestLens 50mm f/1.8"):
                assert expected in texts
        finally:
            window.destroy()
            root.destroy()
