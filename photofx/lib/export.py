"""Export: bake the non-destructive edits into a new image file.

An export runs the exact pipeline the screen shows
(:func:`photofx.lib.render.render`) at full resolution and writes the
result to a new file — the original and its sidecar are never touched.

Metadata travels along in tiers. Non-RAW sources keep their EXIF (minus
orientation) and ICC profile via Pillow. RAW sources get their standard
EXIF from the container (rawfile.read_exif — Pillow's tag parser needs no
pixel decoding), filtered to camera tags, plus a *generated* sRGB profile:
the demosaic output is sRGB, so copying the RAW's own ICC would mislabel
the pixels. When the container yields no EXIF (e.g. CR3) and ``exiftool``
is installed, it backfills the EXIF after the save. Anything unreadable
simply exports without that metadata.
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

from PIL import Image, ImageCms

from . import rawfile
from .catalog import Photo
from .render import render

JPEG_QUALITY = 95           # export quality: high but not archival-huge
EDIT_SUFFIX = "-edit"       # default name: <original stem>-edit.jpg

ORIENTATION = 274           # EXIF tag baked into the pixels by render()
EXIF_IFD = 0x8769
GPS_IFD = 0x8825
MAKERNOTE = 37500

# Save formats we may export to, by file suffix (anything else: JPEG).
EXPORT_FORMATS = {
    ".jpg": "JPEG", ".jpeg": "JPEG",
    ".png": "PNG",
    ".tif": "TIFF", ".tiff": "TIFF",
    ".webp": "WEBP",
}
NO_ALPHA = {"JPEG", "TIFF", "WEBP"}
METADATA_FORMATS = {"JPEG", "PNG", "WEBP"}

# IFD0 tags worth carrying out of a RAW container into an export.
# Image-structure tags (sizes, strip offsets) and DNG-specific tags
# (color matrices, CFA pattern) are deliberately left behind, as is the
# orientation tag (the exported pixels are already upright).
_KEEP_0TH = {
    270, 271, 272, 305, 306, 315, 33432,   # description/make/model/software/date/artist/copyright
    282, 283, 296,                         # resolution
    EXIF_IFD, GPS_IFD,                     # sub-IFD pointers
}

_SRGB_ICC: bytes | None = None


def default_dest(photo: Photo, folder: Path | None = None) -> Path:
    """Suggested export path: <stem>-edit.jpg beside the photo or in ``folder``."""
    base = Path(folder) if folder is not None else photo.path.parent
    return base / f"{photo.path.stem}{EDIT_SUFFIX}.jpg"


def unique_dest(dest: Path) -> Path:
    """The first free path: dest, then <stem>-1, <stem>-2, ... — never overwrites."""
    if not dest.exists():
        return dest
    for n in range(1, 1000):
        candidate = dest.with_name(f"{dest.stem}-{n}{dest.suffix}")
        if not candidate.exists():
            return candidate
    raise FileExistsError(f"no free variant of {dest}")


def export_photo(photo: Photo, dest: Path, max_size: int | None = None) -> Path:
    """Render the photo with all its edits and save it as ``dest``.

    Returns the path written. Raises ValueError when ``dest`` is the
    original file (an export must never overwrite its source).
    """
    dest = Path(dest)
    if dest.absolute() == photo.path.absolute():
        raise ValueError("export destination is the original file")
    fmt = EXPORT_FORMATS.get(dest.suffix.lower(), "JPEG")
    img = render(photo, max_size)
    if fmt in NO_ALPHA and img.mode != "RGB":
        img = img.convert("RGB")
    dest.parent.mkdir(parents=True, exist_ok=True)
    save: dict = {}
    if fmt in METADATA_FORMATS:
        exif, icc = _metadata(photo)
        if exif:
            save["exif"] = exif
        if icc:
            save["icc_profile"] = icc
    if fmt == "JPEG":
        save["quality"] = JPEG_QUALITY
    img.save(dest, fmt, **save)
    if (fmt in METADATA_FORMATS and not save.get("exif")
            and rawfile.is_raw(photo.path)):
        _backfill_exif(photo, dest)     # tier 2: exiftool, when installed
    return dest


def _metadata(photo: Photo) -> tuple[bytes | None, bytes | None]:
    """The EXIF block (minus orientation) and ICC profile for the export.

    RAW files always get a generated sRGB profile — the demosaic output
    is sRGB — plus their standard EXIF when the container is readable.
    """
    if rawfile.is_raw(photo.path):
        return _raw_exif(photo), _srgb_icc()
    try:
        src = Image.open(photo.path)
        exif = src.getexif()
        exif.pop(ORIENTATION, None)  # rotation is baked into the pixels
        return exif.tobytes() or None, src.info.get("icc_profile")
    except Exception:
        return None, None


def _raw_exif(photo: Photo) -> bytes | None:
    """Standard EXIF from a TIFF-based RAW container, orientation removed.

    MakerNote is dropped: its internal offsets point into the original
    file and would be corrupt in the export (exiftool rewrites them
    properly when available). Non-TIFF containers (e.g. CR3) return None.
    """
    exif = rawfile.read_exif(photo.path)
    if exif is None:
        return None
    try:
        for tag in list(exif.keys()):
            if tag not in _KEEP_0TH:
                del exif[tag]
        exif.pop(ORIENTATION, None)
        exif.get_ifd(EXIF_IFD).pop(MAKERNOTE, None)
        return exif.tobytes() or None
    except Exception:
        return None


def _srgb_icc() -> bytes:
    """A generated sRGB profile matching the demosaic pipeline's output."""
    global _SRGB_ICC
    if _SRGB_ICC is None:
        profile = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB"))
        _SRGB_ICC = profile.tobytes()
    return _SRGB_ICC


def _backfill_exif(photo: Photo, dest: Path) -> None:
    """Copy EXIF from the RAW into the export with exiftool, when installed.

    Covers containers Pillow cannot parse (e.g. CR3). Orientation is
    excluded (the pixels are already upright) and -overwrite_original
    keeps backup files from appearing beside the export. Best effort:
    any failure leaves the export as it is.
    """
    tool = shutil.which("exiftool")
    if tool is None:
        return
    try:
        subprocess.run(
            [tool, "-overwrite_original", "-m",
             "-TagsFromFile", str(photo.path),
             "-EXIF:All", "--IFD0:Orientation",
             str(dest)],
            check=True, capture_output=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        pass
