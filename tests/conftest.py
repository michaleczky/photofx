"""Shared fixtures: sample photo trees and a Tk root when a display exists."""

from __future__ import annotations

import random
import tkinter as tk

import pytest
from PIL import Image, ImageDraw

# Sizes keep the aspect ratios of typical camera output but stay small:
# every GUI test decodes/renders these, so pixel count drives the suite's
# runtime. Geometry tests rely on the exact values (see SPECS users).
SPECS = [
    # (name, size, color, subfolder)
    ("IMG_0001.jpg", (800, 600), (180, 90, 60), ""),
    ("IMG_0002.jpg", (600, 800), (60, 120, 180), ""),
    ("beach.png", (1000, 650), (80, 160, 200), ""),
    ("sunset.jpg", (1200, 800), (220, 120, 60), ""),
    ("portrait.tif", (450, 700), (120, 100, 160), "sub"),
    ("DSC_0099.webp", (500, 350), (100, 200, 100), ""),
]


def make_image(path, size, color, seed=0):
    rng = random.Random(seed)
    img = Image.new("RGB", size, color)
    draw = ImageDraw.Draw(img)
    for _ in range(30):
        x, y = rng.randint(0, size[0] - 1), rng.randint(0, size[1] - 1)
        r = rng.randint(5, 60)
        c = tuple(min(255, v + rng.randint(-60, 60)) for v in color)
        draw.ellipse([x, y, x + r, y + r], fill=c)
    img.save(path)
    return img


def make_exif_image(path, size=(800, 600), color=(90, 120, 180), **tags):
    """Save a JPEG carrying the given EXIF values, e.g. make="Foo".

    Camera tags (exposure, aperture, ISO, focal length, date taken, lens)
    land in the Exif sub-IFD like a real camera would write them.
    """
    from PIL.TiffImagePlugin import IFDRational

    base = {"make": 271, "model": 272, "datetime": 306}
    sub_tags = {
        "exposure": (33434, lambda v: IFDRational(v[0], v[1])),
        "aperture": (33437, lambda v: IFDRational(v[0], v[1])),
        "iso": (34855, lambda v: v),
        "focal_length": (37386, lambda v: IFDRational(v[0], v[1])),
        "date_taken": (36867, lambda v: v),
        "lens": (42036, lambda v: v),
    }
    exif = Image.Exif()
    for name, value in tags.items():
        if name in base:
            exif[base[name]] = value
        elif name in sub_tags:
            tag, wrap = sub_tags[name]
            exif.get_ifd(0x8769)[tag] = wrap(value)
        else:
            raise ValueError(f"unknown exif tag {name!r}")
    Image.new("RGB", size, color).save(path, exif=exif)
    return path


@pytest.fixture
def photo_dir(tmp_path):
    """A folder tree with six sample photos (jpg/png/tif/webp, one nested)."""
    root = tmp_path / "vacation"
    (root / "sub").mkdir(parents=True)
    for i, (name, size, color, sub) in enumerate(SPECS):
        make_image(root / sub / name, size, color, seed=i)
    return root


@pytest.fixture
def photo_factory(tmp_path):
    """Callable(name, size=(w,h), color=(r,g,b), exif_orientation=None) -> Path."""
    folder = tmp_path / "single"
    folder.mkdir()

    def make(name="test.jpg", size=(800, 600), color=(90, 120, 180), exif_orientation=None):
        img = Image.new("RGB", size, color)
        path = folder / name
        if exif_orientation is not None:
            exif = Image.Exif()
            exif[274] = exif_orientation  # Orientation tag
            img.save(path, exif=exif)
        else:
            img.save(path)
        return path

    return make


def _display_available() -> bool:
    try:
        root = tk.Tk()
        root.destroy()
        return True
    except Exception:
        return False


DISPLAY_OK = _display_available()


@pytest.fixture(autouse=True)
def isolated_settings(tmp_path, monkeypatch):
    """Point every test's settings at a throwaway config directory.

    The apps persist the last opened folder in the user's config dir;
    tests must neither read nor clobber the developer's real settings.
    The UI scale is pinned to 1.0 too: pixel assertions assume it.
    """
    monkeypatch.setenv("PHOTOFX_CONFIG_DIR", str(tmp_path / "photofx-config"))
    monkeypatch.setenv("PHOTOFX_SCALE", "1")
    from photofx.lib import ui
    monkeypatch.setattr(ui, "SCALE", 1.0)


@pytest.fixture
def requires_rawpy():
    """Skip the test when the optional rawpy dependency is missing."""
    from photofx.lib import rawfile
    if not rawfile.raw_available():
        pytest.skip("rawpy not installed")


@pytest.fixture
def dng_factory(tmp_path):
    """Callable(name='test.dng', **write_dng kwargs) -> Path inside tmp_path."""
    from tests.dngfactory import write_dng

    def make(name="test.dng", **kwargs):
        return write_dng(tmp_path / name, **kwargs)

    return make
