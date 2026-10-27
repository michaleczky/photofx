"""Export: bake the non-destructive edits into a new image file.

An export runs the exact pipeline the screen shows
(:func:`photofx.lib.render.render`) at full resolution and writes the
result to a new file — the original and its sidecar are never touched.
Camera metadata travels along: the EXIF block is copied with the
orientation tag removed (the exported pixels are already upright) and
the ICC profile is kept when the format supports it.
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image

from .catalog import Photo
from .render import render

JPEG_QUALITY = 95           # export quality: high but not archival-huge
EDIT_SUFFIX = "-edit"       # default name: <original stem>-edit.jpg

ORIENTATION = 274           # EXIF tag baked into the pixels by render()

# Save formats we may export to, by file suffix (anything else: JPEG).
EXPORT_FORMATS = {
    ".jpg": "JPEG", ".jpeg": "JPEG",
    ".png": "PNG",
    ".tif": "TIFF", ".tiff": "TIFF",
    ".webp": "WEBP",
}
NO_ALPHA = {"JPEG", "TIFF", "WEBP"}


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
    if fmt in ("JPEG", "PNG", "WEBP"):
        exif, icc = _metadata(photo)
        if exif:
            save["exif"] = exif
        if icc:
            save["icc_profile"] = icc
    if fmt == "JPEG":
        save["quality"] = JPEG_QUALITY
    img.save(dest, fmt, **save)
    return dest


def _metadata(photo: Photo) -> tuple[bytes | None, bytes | None]:
    """The original's EXIF block minus the orientation tag, and its ICC profile.

    Both are read from a single open of the source file; a photo without
    metadata (or an unreadable one) simply exports without them.
    """
    try:
        src = Image.open(photo.path)
        exif = src.getexif()
        exif.pop(ORIENTATION, None)  # rotation is baked into the pixels
        return exif.tobytes() or None, src.info.get("icc_profile")
    except Exception:
        return None, None
