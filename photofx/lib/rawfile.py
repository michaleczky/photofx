"""RAW decoding (LibRaw via rawpy) and RAW-container metadata.

rawpy is a required dependency, but this module still imports fine without
it: :func:`raw_available` reports False and callers skip RAW files, so a
broken install degrades gracefully instead of crashing.

Orientation: LibRaw's ``postprocess()`` applies the file's orientation
itself (default ``user_flip=-1``), so :func:`open_raw` returns upright
pixels. Embedded preview JPEGs are stored unrotated, so
:func:`open_preview` applies the container's EXIF orientation explicitly.
Both behaviors are pinned by tests with synthetic DNG fixtures.
"""

from __future__ import annotations

import io
from pathlib import Path

from PIL import Image

try:
    import rawpy
except ImportError:
    rawpy = None

RAW_EXTS = frozenset({
    ".cr2", ".cr3", ".nef", ".arw", ".dng",
    ".raf", ".orf", ".rw2", ".pef", ".srw",
})

ORIENTATION = 274

# EXIF orientation -> PIL transpose; the same mapping ImageOps.exif_transpose uses.
_EXIF_TRANSPOSE = {
    2: Image.Transpose.FLIP_LEFT_RIGHT,
    3: Image.Transpose.ROTATE_180,
    4: Image.Transpose.FLIP_TOP_BOTTOM,
    5: Image.Transpose.TRANSPOSE,
    6: Image.Transpose.ROTATE_270,
    7: Image.Transpose.TRANSVERSE,
    8: Image.Transpose.ROTATE_90,
}


def raw_available() -> bool:
    """True when rawpy (and therefore LibRaw) is importable."""
    return rawpy is not None


def is_raw(path: Path) -> bool:
    """Suffix-based RAW detection; independent of rawpy availability."""
    return Path(path).suffix.lower() in RAW_EXTS


def _require_rawpy() -> None:
    if rawpy is None:
        raise RuntimeError(
            "RAW support requires rawpy: pip install rawpy")


def open_raw(path: Path, *, half: bool = False) -> Image.Image:
    """Demosaic to an upright RGB image (camera white balance, sRGB output).

    ``half=True`` renders at half dimensions (a quarter of the pixels) —
    fast enough for thumbnails when a file has no embedded preview.
    Raises RuntimeError when rawpy is not installed.
    """
    _require_rawpy()
    with rawpy.imread(str(path)) as raw:
        arr = raw.postprocess(
            use_camera_wb=True,
            output_color=rawpy.ColorSpace.sRGB,
            half_size=half,
        )
    return Image.fromarray(arr, "RGB")


def open_preview(path: Path) -> Image.Image | None:
    """The embedded JPEG preview, rotated upright; None when there is none.

    Bitmap thumbnails are not decoded (rare); callers fall back to a
    half-size demosaic in that case.
    """
    _require_rawpy()
    try:
        with rawpy.imread(str(path)) as raw:
            thumb = raw.extract_thumb()
    except Exception:
        return None
    if thumb.format != rawpy.ThumbFormat.JPEG:
        return None
    data = thumb.data if isinstance(thumb.data, bytes) else bytes(thumb.data)
    try:
        img = Image.open(io.BytesIO(data))
        img.load()
    except Exception:
        return None
    method = _EXIF_TRANSPOSE.get(read_orientation(path))
    if method is not None:
        img = img.transpose(method)
    return img


def read_exif(path: Path) -> Image.Exif | None:
    """EXIF parsed straight from a TIFF-based RAW container (DNG/NEF/CR2/...).

    Pillow's Exif parser reads tags without decoding pixels, so it works
    where ``Image.open()`` fails on CFA sensor data. Non-TIFF containers
    (e.g. CR3) and unparseable files return None.
    """
    try:
        exif = Image.Exif()
        exif.load(Path(path).read_bytes())
        return exif
    except Exception:
        return None


def read_orientation(path: Path) -> int:
    """The container's EXIF orientation tag (1..8); 1 when unknown."""
    exif = read_exif(path)
    if exif is None:
        return 1
    value = exif.get(ORIENTATION, 1)
    return value if isinstance(value, int) and 1 <= value <= 8 else 1


def raw_dimensions(path: Path) -> tuple[int, int] | None:
    """Visible pixel dimensions, upright (swapped for quarter-turn flips).

    LibRaw's flip bit 2 (value 4) marks the 90/270-degree component, so
    flips >= 4 swap width and height. Metadata-only: no demosaic.
    Returns None when rawpy is missing or the file is unreadable.
    """
    if rawpy is None:
        return None
    try:
        with rawpy.imread(str(path)) as raw:
            w, h, flip = raw.sizes.iwidth, raw.sizes.iheight, raw.sizes.flip
    except Exception:
        return None
    if w <= 0 or h <= 0:
        return None
    return (h, w) if flip >= 4 else (w, h)


def camera_info(path: Path) -> dict:
    """Exposure fields parsed by LibRaw; works for any container (incl. CR3).

    Returns a dict with any of: ``iso``, ``shutter`` (seconds), ``aperture``,
    ``focal`` (mm), ``timestamp`` (datetime), ``lens_model``, ``lens_make``.
    Unknown fields are absent. Camera make/model are not exposed by rawpy;
    use :func:`read_exif` for those on TIFF-based files. Returns an empty
    dict when rawpy is missing or the file is unreadable.
    """
    if rawpy is None:
        return {}
    out: dict = {}
    try:
        with rawpy.imread(str(path)) as raw:
            other, lens = raw.other, raw.lens
            if other.iso_speed:
                out["iso"] = other.iso_speed
            if other.shutter_speed:
                out["shutter"] = other.shutter_speed
            if other.aperture:
                out["aperture"] = other.aperture
            if other.focal_length:
                out["focal"] = other.focal_length
            ts = other.timestamp
            if ts and getattr(ts, "year", 0) > 1970:
                out["timestamp"] = ts
            if lens.model:
                out["lens_model"] = lens.model
            if lens.make:
                out["lens_make"] = lens.make
    except Exception:
        pass
    return out
