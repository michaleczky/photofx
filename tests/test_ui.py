"""GUI tests for the shared dark theme, tool buttons and tooltips."""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk

import pytest

from tests.conftest import DISPLAY_OK

pytest.importorskip("PIL")

from photofx.lib import ui  # noqa: E402

requires_display = pytest.mark.skipif(not DISPLAY_OK, reason="no X display available")

pytestmark = pytest.mark.gui


@pytest.fixture
def root():
    r = tk.Tk()
    r.withdraw()
    yield r
    r.destroy()


@requires_display
class TestDarkStyle:
    def test_theme_is_clam_dark(self, root):
        style = ui.dark_style(root)
        assert style.theme_use() == "clam"
        assert style.lookup("TFrame", "background") == ui.PANEL
        assert style.lookup("TButton", "background") == ui.BUTTON

    def test_button_has_hover_state(self, root):
        style = ui.dark_style(root)
        hover = style.map("TButton", "background")
        assert ("active", ui.BUTTON_HOVER) in hover

    def test_style_is_idempotent(self, root):
        ui.dark_style(root)
        style = ui.dark_style(root)
        assert style.lookup("TFrame", "background") == ui.PANEL


@requires_display
class TestToolButton:
    def test_icon_button_is_icon_only_with_tooltip(self, root):
        bar = ttk.Frame(root)
        button = ui.tool_button(bar, "Pick", lambda: None, icon="star", hint="Pick  P")
        assert button.cget("text") == ""
        assert button.cget("image")
        enter_bound = button.bind("<Enter>")
        assert enter_bound, "icon-only button must have a tooltip binding"

    def test_missing_icon_falls_back_to_text(self, root):
        bar = ttk.Frame(root)
        button = ui.tool_button(bar, "Pick", lambda: None, icon="does-not-exist")
        assert button.cget("text") == "Pick"
        assert not button.bind("<Enter>"), "text button needs no tooltip"

    def test_plain_text_button(self, root):
        bar = ttk.Frame(root)
        button = ui.tool_button(bar, "Add tag", lambda: None)
        assert button.cget("text") == "Add tag"


@requires_display
class TestSetToggled:
    def test_swaps_style(self, root):
        bar = ttk.Frame(root)
        button = ui.tool_button(bar, "Pick", lambda: None, icon="star")
        assert button.cget("style") in ("", "TButton")
        ui.set_toggled(button, True)
        assert button.cget("style") == "Accent.TButton"
        ui.set_toggled(button, False)
        assert button.cget("style") == "TButton"


class TestDisplayScale:
    """UI scale: DPI detection, px() conversion, the env override."""

    def test_scale_from_dpi_quarter_steps(self):
        assert ui._scale_from_dpi(96) == 1.0
        assert ui._scale_from_dpi(100) == 1.0      # Xvfb reports ~100 DPI
        assert ui._scale_from_dpi(120) == 1.25
        assert ui._scale_from_dpi(144) == 1.5
        assert ui._scale_from_dpi(192) == 2.0
        assert ui._scale_from_dpi(72) == 1.0        # clamped at 1.0
        assert ui._scale_from_dpi(480) == 4.0       # clamped at 4.0

    def test_px_uses_the_current_scale(self, monkeypatch):
        monkeypatch.setattr(ui, "SCALE", 2.0)
        assert ui.px(10) == 20
        assert ui.px(170) == 340
        monkeypatch.setattr(ui, "SCALE", 1.0)
        assert ui.px(10) == 10

    def test_env_override_wins_over_dpi(self, root, monkeypatch):
        monkeypatch.setenv("PHOTOFX_SCALE", "1.5")
        assert ui.apply_display_scale(root) == 1.5
        assert ui.px(10) == 15

    def test_detection_reads_the_display_dpi(self, root, monkeypatch):
        monkeypatch.delenv("PHOTOFX_SCALE", raising=False)
        expected = ui._scale_from_dpi(root.winfo_fpixels("1i"))
        assert ui.apply_display_scale(root) == expected


@requires_display
class TestTooltip:
    def test_show_and_cancel(self, root):
        bar = ttk.Frame(root)
        root.update_idletasks()
        button = ttk.Button(bar, text="x")
        button.pack()
        root.update()
        tip = ui.Tooltip(button, "Pick  P")
        tip._show()
        assert tip._tip is not None and tip._tip.winfo_exists()
        label = tip._tip.children
        (child,) = [w for w in label.values() if isinstance(w, tk.Label)]
        assert child.cget("text") == "Pick  P"
        tip._cancel()
        assert tip._tip is None

    def test_hover_schedules_one_show(self, root):
        bar = ttk.Frame(root)
        button = ttk.Button(bar, text="x")
        button.pack()
        root.update()
        tip = ui.Tooltip(button, "hint")
        tip._schedule()
        first = tip._job
        tip._schedule()  # re-entering must cancel the pending show, not stack
        assert tip._job is not None and tip._job != first
        tip._cancel()
        root.update()
        assert tip._tip is None


class TestRawWarning:
    """The hidden-RAW warning: content, once per folder, no nagging.

    The messagebox is mocked, so these need no display of their own.
    """

    def test_warns_once_per_folder(self, tmp_path, monkeypatch):
        calls = []
        monkeypatch.setattr(ui.messagebox, "showwarning",
                            lambda *a, **k: calls.append(a))
        folder = tmp_path / "pics"
        raw = folder / "IMG_0001.CR2"
        warned = set()
        assert ui.show_raw_warning(None, folder, [raw], warned) is True
        assert ui.show_raw_warning(None, folder, [raw], warned) is False  # no re-nag
        assert len(calls) == 1
        assert calls[0][0] == "RAW files hidden"
        assert "1 RAW file (CR2)" in calls[0][1]
        assert "pip install rawpy" in calls[0][1]

    def test_no_warning_without_raw_files(self, tmp_path, monkeypatch):
        calls = []
        monkeypatch.setattr(ui.messagebox, "showwarning",
                            lambda *a, **k: calls.append(a))
        assert ui.show_raw_warning(None, tmp_path, [], set()) is False
        assert calls == []

    def test_other_folder_warns_again_and_formats_are_listed(self, tmp_path, monkeypatch):
        calls = []
        monkeypatch.setattr(ui.messagebox, "showwarning",
                            lambda *a, **k: calls.append(a))
        warned = set()
        a, b = tmp_path / "a", tmp_path / "b"
        ui.show_raw_warning(None, a, [a / "x.CR2", a / "y.NEF"], warned)
        ui.show_raw_warning(None, b, [b / "z.DNG"], warned)
        assert len(calls) == 2
        assert "2 RAW files (CR2, NEF)" in calls[0][1]
