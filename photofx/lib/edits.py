"""Non-destructive tone and color edits: exposure, contrast, WB, saturation.

Values live in the sidecar (see :data:`photofx.lib.catalog.EDIT_KEYS`);
this module turns them into pixels. Everything is a global operation, so
it is scale-independent and can be applied to thumbnails and full-size
renders alike.

- exposure: EV, linear gain (2 ** ev) on all channels
- shadows:  -100..100, lift (+) or deepen (-) dark areas via a luma mask
- contrast: -100..100, stretch around the image's mean gray (Pillow)
- dehaze:   -100..100, cut haze: midtone-weighted contrast + saturation
- temp:     -100..100, cool->warm (blue -> yellow)
- tint:     -100..100, green -> magenta
- saturation: -100..100, -100 turns the image grayscale
- vibrance: -100..100, smart saturation: muted colors gain the most
"""

from __future__ import annotations

import math

from PIL import Image, ImageChops, ImageEnhance, ImageOps

from .catalog import EDIT_KEYS

TEMP_GAIN = 0.4     # red/blue gain at temp = +/-100
TINT_GAIN = 0.15    # red/blue gain at tint = +/-100
TINT_GREEN = 0.3    # green gain reduction at tint = +100

SHADOWS_GAIN = 0.8      # lift toward white at shadows = +100 (before masking)
DEHAZE_CONTRAST = 0.9   # curve strength at dehaze = +100
DEHAZE_SATURATION = 0.35  # saturation boost at dehaze = +100
VIBRANCE_GAIN = 1.0     # extra saturation on muted pixels at vibrance = +100

LUMA_TARGET = 118    # mean luma the Auto exposure aims for (18% sRGB gray)
EXPOSURE_EPS = 0.05  # Auto drops exposure suggestions smaller than this
AUTO_SAMPLE = 256    # longest side of the sample Auto computes from


def is_default(edits: dict[str, float]) -> bool:
    """True when no slider is moved (every value zero or missing)."""
    return not any(v for v in edits.values())


def apply_edits(img: Image.Image, edits: dict[str, float]) -> Image.Image:
    """Apply the edit sliders to an image; returns the input when untouched."""
    if is_default(edits):
        return img
    exposure = edits.get("exposure", 0.0)
    contrast = edits.get("contrast", 0.0)
    temp = edits.get("temp", 0.0) / 100.0
    tint = edits.get("tint", 0.0) / 100.0
    saturation = edits.get("saturation", 0.0)
    shadows = edits.get("shadows", 0.0)
    dehaze = edits.get("dehaze", 0.0)
    vibrance = edits.get("vibrance", 0.0)

    if img.mode != "RGB":
        img = img.convert("RGB")

    # exposure + white balance are per-channel gains: one LUT pass
    gains = (
        (2.0 ** exposure) * (1 + TEMP_GAIN * temp) * (1 + TINT_GAIN * tint),
        (2.0 ** exposure) * (1 - TINT_GREEN * tint),
        (2.0 ** exposure) * (1 - TEMP_GAIN * temp) * (1 + TINT_GAIN * tint),
    )
    lut: list[int] = []
    for gain in gains:
        lut.extend(min(255, int(v * gain + 0.5)) for v in range(256))
    img = img.point(lut)

    if shadows:
        img = _apply_shadows(img, shadows)
    if contrast:
        img = ImageEnhance.Contrast(img).enhance(1 + contrast / 100.0)
    if dehaze:
        img = _apply_dehaze(img, dehaze)
    if saturation:
        img = ImageEnhance.Color(img).enhance(1 + saturation / 100.0)
    if vibrance:
        img = _apply_vibrance(img, vibrance)
    return img


def _channel_lut(fn) -> list[int]:
    """A 256-entry LUT applied to all three channels of an RGB image."""
    lut = [max(0, min(255, int(fn(v) + 0.5))) for v in range(256)]
    return lut * 3


def _apply_shadows(img: Image.Image, value: float) -> Image.Image:
    """Lift (positive) or deepen (negative) dark areas, masked by luma.

    The curve pulls pixels toward white (or away from it), and a squared
    luma mask concentrates the blend on shadows so highlights stay put.
    """
    k = value / 100.0 * SHADOWS_GAIN
    lifted = img.point(_channel_lut(lambda v: v + (255 - v) * k))
    luma = img.convert("L")
    mask = luma.point([int(255 * (1 - i / 255.0) ** 2) for i in range(256)])
    return Image.composite(lifted, img, mask)


def _apply_dehaze(img: Image.Image, value: float) -> Image.Image:
    """Cut haze: midtone-weighted contrast plus a saturation boost.

    A scale-independent approximation (no local-contrast filter). The
    curve pivots at the image's mean luma — like Pillow's Contrast, and
    unlike a fixed mid-gray pivot, which would only darken an already
    dark photo — with extra strength around the midtones, where haze
    flattens an image. Negative values add haze instead.
    """
    amount = value / 100.0
    hist = img.convert("L").histogram()
    total = max(1, sum(hist))
    pivot = sum(v * c for v, c in enumerate(hist)) / total
    pivot = min(224.0, max(32.0, pivot))       # keep the curve sane

    def curve(v: float) -> float:
        d = (v - pivot) / 128.0
        weight = 0.35 + 0.65 * max(0.0, 1.0 - d * d)  # midtones get the most
        return v + amount * DEHAZE_CONTRAST * (v - pivot) * weight

    img = img.point(_channel_lut(curve))
    saturation = max(0.0, 1.0 + amount * DEHAZE_SATURATION)
    return ImageEnhance.Color(img).enhance(saturation)


def _apply_vibrance(img: Image.Image, value: float) -> Image.Image:
    """Smart saturation: muted pixels gain the most color.

    The per-pixel chroma (max - min channel) drives a blend mask: positive
    values boost low-chroma pixels the most, negative values pull the most
    saturated pixels toward gray first. Pure grays never change.
    """
    amount = value / 100.0
    r, g, b = img.split()
    maxc = ImageChops.lighter(ImageChops.lighter(r, g), b)
    minc = ImageChops.darker(ImageChops.darker(r, g), b)
    chroma = ImageChops.subtract(maxc, minc)
    boosted = ImageEnhance.Color(img).enhance(max(0.0, 1.0 + amount * VIBRANCE_GAIN))
    if amount >= 0:
        mask = chroma.point([255 - i for i in range(256)])  # muted -> strongest
    else:
        mask = chroma                                       # saturated -> strongest
    return Image.composite(boosted, img, mask)


def auto_edits(img: Image.Image) -> dict[str, float]:
    """Suggest edits from the image itself: WB, exposure, contrast and the
    shadows/dehaze/vibrance sliders.

    Computed from a small sample, so it is cheap to call on the full-size
    render. The tone/color suggestions are measured after the WB, exposure
    and contrast suggestions are applied, so they compose. Only nonzero
    values are returned; applying Auto replaces the photo's whole edits
    dict, so manual values not suggested here are cleared.
    """
    sample = img.convert("RGB")
    sample.thumbnail((AUTO_SAMPLE, AUTO_SAMPLE), Image.BILINEAR)

    # --- white balance: gray-world gains, inverted into temp/tint ------
    means = []
    for channel in sample.split():
        hist = channel.histogram()
        total = sum(count * value for count, value in enumerate(hist))
        means.append(total / (sample.width * sample.height))
    mr, mg, mb = means
    avg = (mr + mg + mb) / 3
    gains = tuple(min(2.0, max(0.5, avg / m)) if m > 1 else 1.0 for m in means)

    # Solve E*(1+Tt)(1+Ts) = gr, E*(1-Ts') = gg, E*(1-Tt)(1+Ts) = gb up to
    # a common factor E (absorbed by exposure): with
    # A = (1 + TINT_GAIN*s) / (1 - TINT_GREEN*s), dividing the red and
    # blue equations by the green one gives A = (gr + gb) / (2*gg).
    gr, gg, gb = gains
    denom = 2 * gg
    A = (gr + gb) / denom if denom > 0 else 1.0
    s = (A - 1) / (TINT_GAIN + TINT_GREEN * A)
    t = ((gr / gg) / A - 1) / TEMP_GAIN if A > 0 else 0.0
    temp = min(100.0, max(-100.0, t * 100.0))
    tint = min(100.0, max(-100.0, s * 100.0))

    # --- exposure: bring the post-WB mean luma near LUMA_TARGET ---------
    luma_gain = 0.299 * gr + 0.587 * gg + 0.114 * gb
    luma = avg * luma_gain
    exposure = min(1.5, max(-1.5, math.log2(LUMA_TARGET / max(1.0, luma))))
    if abs(exposure) < EXPOSURE_EPS:
        exposure = 0.0

    # --- contrast: stretch the luma range toward ~20..235 ---------------
    # Pillow's Contrast pivots at the image's mean gray:
    # out = mean + (v - mean) * factor.
    gray = ImageOps.grayscale(sample)
    hist = gray.histogram()
    total = sample.width * sample.height
    mean = sum(v * count for v, count in enumerate(hist)) / total
    low = _percentile(hist, total, 0.005)
    high = _percentile(hist, total, 0.995)
    factor = 1.0
    if high < 235 or low > 20:
        f_high = (235 - mean) / max(1.0, high - mean) if high > mean else 1.0
        f_low = (20 - mean) / min(-1.0, low - mean) if low < mean else 1.0
        factor = min(1.6, max(0.8, (min(2.0, f_high) + min(2.0, f_low)) / 2))
    contrast = (factor - 1.0) * 100.0

    # --- compose: measure the new sliders on the adjusted sample --------
    # Suggestions are evaluated after the WB/exposure/contrast above are
    # applied, so they compose instead of stacking blindly.
    suggested = {"exposure": round(exposure, 2), "contrast": int(round(contrast)),
                 "temp": int(round(temp)), "tint": int(round(tint))}
    suggested = {k: v for k, v in suggested.items() if v != 0}
    adjusted = apply_edits(sample, suggested)
    hist = ImageOps.grayscale(adjusted).histogram()
    total = sample.width * sample.height

    # shadows: lift only when the dark end is still crushed after exposure
    dark = _percentile(hist, total, 0.02)
    shadows = min(60, round((24 - dark) * 2)) if dark < 24 else 0

    # dehaze: lifted blacks and a narrow range that contrast could not fix
    low = _percentile(hist, total, 0.005)
    high = _percentile(hist, total, 0.995)
    spread = high - low
    dehaze = 0
    if low > 20 and 8 < spread < 200:
        dehaze = min(40, round((low - 20) * 1.2 + (200 - spread) * 0.1))

    # vibrance: only when there is color, but it is muted
    r, g, b = adjusted.split()
    maxc = ImageChops.lighter(ImageChops.lighter(r, g), b)
    minc = ImageChops.darker(ImageChops.darker(r, g), b)
    chroma = ImageChops.subtract(maxc, minc)
    mean_chroma = sum(v * c for v, c in enumerate(chroma.histogram())) / total
    vibrance = 0
    if 2 <= mean_chroma < 16:
        vibrance = min(50, round((16 - mean_chroma) * 4))

    out = dict(suggested)
    out.update(shadows=int(shadows), dehaze=int(dehaze), vibrance=int(vibrance))
    return {k: v for k, v in out.items() if k in EDIT_KEYS and v != 0}


def _percentile(hist: list[int], total: int, fraction: float) -> int:
    """Value below which ``fraction`` of the pixels fall."""
    target = total * fraction
    cumulative = 0
    for value, count in enumerate(hist):
        cumulative += count
        if cumulative >= target:
            return value
    return 255
