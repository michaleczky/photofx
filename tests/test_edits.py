"""Tests for photofx.lib.edits: the slider math and the Auto suggestion."""

from __future__ import annotations

import math

import pytest
from PIL import Image

from photofx.lib.edits import auto_edits, apply_edits, is_default

NEUTRAL = (128, 128, 128)


def solid(color, size=(300, 200)) -> Image.Image:
    return Image.new("RGB", size, color)


class TestIsDefault:
    def test_empty_is_default(self):
        assert is_default({})

    def test_zero_values_are_default(self):
        assert is_default({"exposure": 0.0, "temp": 0})

    def test_any_nonzero_is_an_edit(self):
        assert not is_default({"temp": -5})


class TestApplyEdits:
    def test_default_returns_same_object(self):
        img = solid(NEUTRAL)
        assert apply_edits(img, {}) is img
        assert apply_edits(img, {"contrast": 0, "tint": 0.0}) is img

    def test_exposure_brightens_linearly(self):
        img = solid((60, 60, 60))
        out = apply_edits(img, {"exposure": 1.0})     # +1 EV = double
        assert out.getpixel((5, 5)) == (120, 120, 120)

    def test_negative_exposure_darkens(self):
        img = solid((200, 200, 200))
        out = apply_edits(img, {"exposure": -1.0})
        assert out.getpixel((5, 5)) == (100, 100, 100)

    def test_highlights_clip_at_255(self):
        img = solid((200, 200, 200))
        out = apply_edits(img, {"exposure": 2.0})    # x4 -> 800
        assert out.getpixel((5, 5)) == (255, 255, 255)

    def test_temp_positive_warms(self):
        img = solid((100, 100, 100))
        out = apply_edits(img, {"temp": 50})
        r, g, b = out.getpixel((5, 5))
        assert r > g > b

    def test_temp_negative_cools(self):
        img = solid((100, 100, 100))
        out = apply_edits(img, {"temp": -50})
        r, g, b = out.getpixel((5, 5))
        assert b > g > r

    def test_tint_positive_is_magenta(self):
        img = solid((100, 100, 100))
        out = apply_edits(img, {"tint": 50})
        r, g, b = out.getpixel((5, 5))
        assert g < r and g < b

    def test_saturation_minus_100_is_grayscale(self):
        img = solid((200, 40, 40))
        out = apply_edits(img, {"saturation": -100})
        r, g, b = out.getpixel((5, 5))
        assert r == g == b

    def test_saturation_50_boosts_color(self):
        img = solid((150, 100, 100))
        out = apply_edits(img, {"saturation": 50})
        r, g, b = out.getpixel((5, 5))
        assert r - g > 50          # spread wider than the original 50
        assert b == g              # equal channels stay equal

    def test_contrast_stretches_around_the_mean(self):
        # Pillow's Contrast pivots at the image's mean gray
        img = Image.new("RGB", (20, 2))
        for x in range(20):
            for y in range(2):
                img.putpixel((x, y), (60, 60, 60) if x < 10 else (190, 190, 190))
        out = apply_edits(img, {"contrast": 50})     # factor 1.5
        assert out.getpixel((0, 0))[0] <= 30          # 60 moves away from mean
        assert out.getpixel((15, 0))[0] >= 220        # 190 moves away from mean

    def test_does_not_mutate_input(self):
        img = solid((100, 120, 140))
        before = img.copy()
        apply_edits(img, {"exposure": 1.0, "temp": 30})
        assert img.getpixel((5, 5)) == before.getpixel((5, 5))

    def test_non_rgb_mode_is_converted(self):
        img = solid((200, 100, 100)).convert("L")
        out = apply_edits(img, {"exposure": 1.0})
        assert out.mode == "RGB"
        assert out.getpixel((5, 5))[0] == 255

    def test_scale_independent(self):
        """Same edits on a big and a small render give matching pixels."""
        img = solid((100, 140, 200), (1200, 800))
        small = img.resize((60, 40), Image.LANCZOS)
        a = apply_edits(img, {"exposure": 0.5, "temp": 30})
        b = apply_edits(small, {"exposure": 0.5, "temp": 30})
        assert a.getpixel((0, 0)) == b.getpixel((0, 0))


class TestAutoEdits:
    def test_neutral_image_suggests_little(self):
        # 18% sRGB gray is the exposure target: almost nothing to do
        out = auto_edits(solid((118, 118, 118)))
        assert abs(out.get("exposure", 0.0)) <= 0.05
        assert out.get("temp", 0) == 0
        assert out.get("tint", 0) == 0

    def test_blue_cast_gets_warmed(self):
        out = auto_edits(solid((70, 110, 190)))
        assert out.get("temp", 0) > 0          # yellow up, blue down

    def test_orange_cast_gets_cooled(self):
        out = auto_edits(solid((190, 110, 70)))
        assert out.get("temp", 0) < 0

    def test_green_cast_gets_magenta_tint(self):
        out = auto_edits(solid((110, 190, 110)))
        assert out.get("tint", 0) > 0

    def test_dark_image_gets_positive_exposure(self):
        out = auto_edits(solid((40, 40, 40)))
        assert out.get("exposure", 0.0) > 0

    def test_bright_image_gets_negative_exposure(self):
        out = auto_edits(solid((240, 240, 240)))
        assert out.get("exposure", 0.0) < 0

    def test_exposure_is_clamped(self):
        out = auto_edits(solid((2, 2, 2)))
        assert out["exposure"] <= 1.5
        out = auto_edits(solid((254, 254, 254)))
        assert out["exposure"] >= -1.5

    def test_only_known_keys_returned(self):
        from photofx.lib.catalog import EDIT_KEYS
        out = auto_edits(solid((70, 110, 190)))
        assert set(out) <= set(EDIT_KEYS)
        assert all(v != 0 for v in out.values())

    def test_suggested_edits_really_balance_the_image(self):
        """After applying Auto's WB, channel means should be near equal."""
        img = solid((90, 115, 160))     # mild cast, no clamping needed
        out = auto_edits(img)
        edited = apply_edits(img, out)
        r, g, b = edited.getpixel((5, 5))
        assert abs(r - g) <= 4 and abs(b - g) <= 4

    def test_works_from_large_image_quickly(self):
        import time
        img = solid((70, 110, 190), (4000, 3000))
        start = time.monotonic()
        auto_edits(img)
        assert time.monotonic() - start < 2.0   # samples, no full-res math

    def test_crushed_shadows_get_shadows_suggestion(self):
        img = Image.new("RGB", (20, 2))
        for x in range(20):
            for y in range(2):
                img.putpixel((x, y), (10, 10, 10) if x < 10 else (120, 120, 120))
        out = auto_edits(img)
        assert out.get("shadows", 0) > 0

    def test_exposure_alone_suffices_for_uniform_dark(self):
        out = auto_edits(solid((40, 40, 40)))
        assert out.get("exposure", 0) > 0
        assert "shadows" not in out       # exposure already lifted the dark end
        assert "dehaze" not in out        # uniform image has no tonal content
        assert "vibrance" not in out      # gray has no color to boost

    def test_flat_hazy_image_gets_dehaze(self):
        img = Image.new("RGB", (40, 20))
        for x in range(40):
            for y in range(20):
                v = 90 + x                 # 90..129: narrow range, lifted blacks
                img.putpixel((x, y), (v, v, v))
        out = auto_edits(img)
        assert out.get("dehaze", 0) > 0

    def test_muted_colors_get_vibrance(self):
        img = Image.new("RGB", (20, 2))
        for x in range(20):
            for y in range(2):
                img.putpixel((x, y), (118, 115, 112) if x < 10 else (112, 115, 118))
        out = auto_edits(img)
        assert out.get("vibrance", 0) > 0

    def test_colorful_image_gets_no_vibrance(self):
        img = Image.new("RGB", (20, 2))
        for x in range(20):
            for y in range(2):
                img.putpixel((x, y), (200, 40, 40) if x < 10 else (40, 200, 40))
        out = auto_edits(img)
        assert out.get("vibrance", 0) == 0

    def test_new_suggestions_are_capped(self):
        out = auto_edits(solid((2, 2, 2)))
        assert out.get("shadows", 0) <= 60
        assert out.get("dehaze", 0) <= 40
        assert out.get("vibrance", 0) <= 50


class TestShadows:
    def test_lifts_dark_areas(self):
        out = apply_edits(solid((40, 40, 40)), {"shadows": 80})
        assert out.getpixel((5, 5))[0] > 100        # ~138 by the curve math

    def test_leaves_bright_areas_alone(self):
        out = apply_edits(solid((235, 235, 235)), {"shadows": 80})
        assert abs(out.getpixel((5, 5))[0] - 235) <= 3

    def test_selective_on_mixed_image(self):
        img = Image.new("RGB", (20, 2))
        for x in range(20):
            for y in range(2):
                img.putpixel((x, y), (40, 40, 40) if x < 10 else (220, 220, 220))
        out = apply_edits(img, {"shadows": 80})
        assert out.getpixel((0, 0))[0] - 40 > 30
        assert abs(out.getpixel((15, 0))[0] - 220) < 5

    def test_negative_deepens_shadows(self):
        out = apply_edits(solid((60, 60, 60)), {"shadows": -80})
        assert out.getpixel((5, 5))[0] < 40


class TestDehaze:
    def _two_tone(self):
        img = Image.new("RGB", (20, 2))
        for x in range(20):
            for y in range(2):
                img.putpixel((x, y), (100, 100, 100) if x < 10 else (156, 156, 156))
        return img

    def test_expands_midtone_contrast(self):
        out = apply_edits(self._two_tone(), {"dehaze": 60})
        low = out.getpixel((0, 0))[0]
        high = out.getpixel((15, 0))[0]
        assert low < 100 and high > 156
        assert high - low > 56 * 1.3          # original spread 56 grows

    def test_expands_around_the_image_mean(self):
        """Dark grays below the mean deepen, midtones lift, brightness stays."""
        img = Image.new("RGB", (20, 2))
        for x in range(20):
            for y in range(2):
                img.putpixel((x, y), (60, 60, 60) if x < 10 else (100, 100, 100))
        out = apply_edits(img, {"dehaze": 60})       # mean luma 80
        low = out.getpixel((0, 0))[0]
        high = out.getpixel((15, 0))[0]
        assert low < 60 and high > 100
        assert high - low > 40 * 1.3                 # original spread 40 grows
        assert abs((low + high) / 2 - 80) < 6        # mean brightness preserved

    def test_boosts_saturation(self):
        out = apply_edits(solid((120, 110, 100)), {"dehaze": 60})
        r, _g, b = out.getpixel((5, 5))
        assert r - b > 20                     # original spread 20

    def test_negative_adds_haze(self):
        out = apply_edits(self._two_tone(), {"dehaze": -60})
        low = out.getpixel((0, 0))[0]
        high = out.getpixel((15, 0))[0]
        assert high - low < 56                # flatter than the original


class TestVibrance:
    def test_boosts_muted_colors_proportionally_more(self):
        muted = apply_edits(solid((128, 130, 126)), {"vibrance": 80})    # spread 4
        saturated = apply_edits(solid((200, 40, 40)), {"vibrance": 80})  # spread 160
        m = max(muted.getpixel((5, 5))) - min(muted.getpixel((5, 5)))
        s = max(saturated.getpixel((5, 5))) - min(saturated.getpixel((5, 5)))
        assert m > 4 and s > 160
        assert m / 4 > s / 160               # muted gains proportionally more

    def test_gray_stays_gray(self):
        out = apply_edits(solid((128, 128, 128)), {"vibrance": 100})
        assert out.getpixel((5, 5)) == (128, 128, 128)

    def test_negative_pulls_saturated_toward_gray(self):
        s = apply_edits(solid((200, 40, 40)), {"vibrance": -80})
        m = apply_edits(solid((128, 130, 126)), {"vibrance": -80})
        s_spread = max(s.getpixel((5, 5))) - min(s.getpixel((5, 5)))
        m_spread = max(m.getpixel((5, 5))) - min(m.getpixel((5, 5)))
        assert s_spread < 110                # strong desaturation of saturated
        assert abs(m_spread - 4) <= 2        # muted barely touched


class TestNewEditsIntegration:
    def test_combine_with_existing_edits(self):
        img = solid((90, 100, 110))
        out = apply_edits(img, {"exposure": 0.5, "shadows": 40,
                                "dehaze": 30, "vibrance": 50})
        assert out.getpixel((5, 5)) != (90, 100, 110)

    def test_scale_independent(self):
        img = solid((100, 140, 200), (1200, 800))
        small = img.resize((60, 40), Image.LANCZOS)
        edits = {"shadows": 50, "dehaze": 40, "vibrance": 60}
        a = apply_edits(img, edits)
        b = apply_edits(small, edits)
        assert a.getpixel((0, 0)) == b.getpixel((0, 0))
