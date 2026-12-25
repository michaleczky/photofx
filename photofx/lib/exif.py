"""EXIF and file metadata: the data shown in the viewer's info pane.

:func:`photo_info` turns a photo into sections of ``(label, value)`` rows
— the File facts always known, plus the camera data (EXIF) when present.
Rows whose value is unknown are dropped, so a photo without EXIF simply
shows the File section only.

RAW files are handled through rawfile: format and upright dimensions come
from LibRaw (Pillow cannot open CFA sensor data), camera make/model from
the container's EXIF tags, and the exposure fields from LibRaw's own
parse — which works for every container, including CR3.
"""

from __future__ import annotations

from fractions import Fraction

from PIL import Image
from PIL.ExifTags import IFD

from . import rawfile
from .catalog import Photo

# EXIF tag ids (kept local: ExifTags.TAGS maps ids to names, not the other way)
MAKE = 271
MODEL = 272
DATETIME = 306
EXPOSURE_TIME = 33434
FNUMBER = 33437
ISO = 34855
DATETIME_ORIGINAL = 36867
FOCAL_LENGTH = 37386
LENS_MODEL = 42036


def photo_info(photo: Photo) -> list[tuple[str, list[tuple[str, str]]]]:
    """The info pane's content: section title -> (label, value) rows."""
    file_rows = _file_rows(photo)
    camera_rows = _camera_rows(photo.path)
    sections = [("File", file_rows)]
    if camera_rows:
        sections.append(("Camera", camera_rows))
    return sections


# -------------------------------------------------------------- file facts
def _file_rows(photo: Photo) -> list[tuple[str, str]]:
    rows = [("Name", photo.name)]
    if rawfile.is_raw(photo.path):
        rows.append(("Format", photo.path.suffix.lstrip(".").upper()))
        dims = rawfile.raw_dimensions(photo.path)
        if dims:
            rows.append(("Dimensions", f"{dims[0]} x {dims[1]} px"))
    else:
        try:
            img = Image.open(photo.path)
            fmt = img.format or photo.path.suffix.lstrip(".").upper()
            rows.append(("Format", fmt.upper()))
            rows.append(("Dimensions", f"{img.size[0]} x {img.size[1]} px"))
        except Exception:
            pass
    try:
        size = photo.path.stat().st_size
        rows.append(("Size", _file_size(size)))
        rows.append(("Modified", _timestamp(photo.path.stat().st_mtime)))
    except OSError:
        pass
    return rows


def _file_size(size: int) -> str:
    if size >= 1024 * 1024:
        return f"{size / 1024 / 1024:.1f} MB"
    return f"{max(1, size // 1024)} KB"


def _timestamp(mtime: float) -> str:
    from datetime import datetime
    return datetime.fromtimestamp(mtime).strftime("%Y-%m-%d %H:%M")


# ------------------------------------------------------------- camera data
def _camera_rows(path) -> list[tuple[str, str]]:
    if rawfile.is_raw(path):
        return _raw_camera_rows(path)
    try:
        exif = Image.open(path).getexif()
    except Exception:
        return []
    sub = exif.get_ifd(IFD.Exif)

    def get(tag):
        value = sub.get(tag, exif.get(tag))
        return None if value in (None, "") else value

    rows = [
        ("Camera", _join(_text(get(MAKE)), _text(get(MODEL)))),
        ("Date taken", _exif_date(get(DATETIME_ORIGINAL) or get(DATETIME))),
        ("Exposure", _exposure(get(EXPOSURE_TIME))),
        ("Aperture", _aperture(get(FNUMBER))),
        ("ISO", _iso(get(ISO))),
        ("Focal length", _focal(get(FOCAL_LENGTH))),
        ("Lens", _text(get(LENS_MODEL))),
    ]
    return [(label, value) for label, value in rows if value]


def _raw_camera_rows(path) -> list[tuple[str, str]]:
    """Camera rows for a RAW file: EXIF make/model + LibRaw exposure fields.

    LibRaw parses ISO/shutter/aperture/focal/lens/timestamp for every
    container (including CR3, which Pillow cannot read); camera make and
    model are not exposed by rawpy, so those come from the EXIF tags when
    the container is TIFF-based.
    """
    info = rawfile.camera_info(path)
    exif = rawfile.read_exif(path)
    rows: list[tuple[str, str]] = []
    if exif is not None:
        camera = _join(_text(exif.get(MAKE)), _text(exif.get(MODEL)))
        if camera:
            rows.append(("Camera", camera))
    timestamp = info.get("timestamp")
    if timestamp is not None:
        rows.append(("Date taken", timestamp.strftime("%Y-%m-%d %H:%M:%S")))
    elif exif is not None:
        sub = exif.get_ifd(IFD.Exif)
        date = _exif_date(_text(sub.get(DATETIME_ORIGINAL) or exif.get(DATETIME)))
        if date:
            rows.append(("Date taken", date))
    shutter = info.get("shutter")
    if shutter:
        rows.append(("Exposure", _shutter_text(shutter)))
    aperture = info.get("aperture")
    if aperture:
        rows.append(("Aperture", f"f/{aperture:g}"))
    iso = info.get("iso")
    if iso:
        rows.append(("ISO", f"ISO {int(round(iso))}"))
    focal = info.get("focal")
    if focal:
        rows.append(("Focal length", f"{focal:g} mm"))
    lens = _text(info.get("lens_model"))
    if lens:
        rows.append(("Lens", lens))
    return rows


def _shutter_text(seconds: float) -> str:
    """'1/125 s' for short exposures, '2 s' for whole seconds.

    LibRaw reports floats with single-precision noise, so the fraction is
    derived with a tight denominator bound to keep the display clean.
    """
    if seconds >= 1:
        return f"{seconds:g} s"
    fraction = Fraction(seconds).limit_denominator(1000)
    return f"{fraction.numerator}/{fraction.denominator} s"


def _text(value) -> str | None:
    """Decode a possibly-bytes EXIF string; empty/unknown becomes None."""
    if value is None:
        return None
    if isinstance(value, bytes):
        value = value.decode("utf-8", "replace")
    value = str(value).strip()
    return value or None


def _join(*parts: str | None) -> str | None:
    out = " ".join(p for p in parts if p)
    return out or None


def _exif_date(raw) -> str | None:
    """'2024:05:01 10:20:29' -> '2024-05-01 10:20:29'."""
    text = _text(raw)
    if text is None:
        return None
    return text.replace(":", "-", 2)


def _rational(value) -> Fraction | None:
    if value is None:
        return None
    try:
        if isinstance(value, Fraction):
            return value
        num = getattr(value, "numerator", None)
        den = getattr(value, "denominator", None)
        if num is not None and den:
            return Fraction(num, den)
        return Fraction(float(value)).limit_denominator(1000000)
    except (ValueError, ZeroDivisionError, OverflowError):
        return None


def _exposure(raw) -> str | None:
    fraction = _rational(raw)
    if fraction is None:
        return None
    if fraction.denominator == 1:
        return f"{fraction.numerator} s"
    return f"{fraction.numerator}/{fraction.denominator} s"


def _aperture(raw) -> str | None:
    fraction = _rational(raw)
    if fraction is None or fraction <= 0:
        return None
    return f"f/{float(fraction):g}"


def _iso(raw) -> str | None:
    if isinstance(raw, (tuple, list)):    # some files store several ratings
        raw = raw[0] if raw else None
    text = _text(raw)
    if text is None:
        return None
    try:
        return f"ISO {int(float(text))}"
    except ValueError:
        return text


def _focal(raw) -> str | None:
    fraction = _rational(raw)
    if fraction is None or fraction <= 0:
        return None
    return f"{float(fraction):g} mm"
