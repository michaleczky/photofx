"""Catalog: photo model, sidecar JSON metadata, folder scanning, trash."""

from __future__ import annotations

import json
import shutil
from dataclasses import dataclass, field
from pathlib import Path

from .looks import LOOKS
from . import rawfile

# Non-RAW formats; RAW_EXTS (rawfile) are scanned only when rawpy is present.
IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".tif", ".tiff", ".bmp", ".webp"}
TRASH_DIRNAME = ".photofx_trash"

PICK = "pick"
REJECT = "reject"

# Non-destructive edit sliders, all defaulting to 0.0 (= untouched).
# exposure is in EV, the rest run from -100 to +100.
EDIT_KEYS = ("exposure", "contrast", "temp", "tint", "saturation",
             "shadows", "dehaze", "vibrance")


@dataclass
class Photo:
    path: Path
    flag: str | None = None          # "pick" | "reject" | None
    rotation: int = 0                # 0, 90, 180, 270 (clockwise, on top of EXIF)
    crop: tuple[float, float, float, float] | None = None  # x0, y0, x1, y1 in 0..1, rotated space
    edits: dict[str, float] = field(default_factory=dict)   # nonzero values of EDIT_KEYS
    filter: str | None = None          # name of a photofx.lib.looks entry ("" would mean none)

    @property
    def name(self) -> str:
        return self.path.name

    @property
    def sidecar(self) -> Path:
        return self.path.with_name(self.path.name + ".json")

    @property
    def edits_key(self) -> tuple[float, ...]:
        """Edits as a fixed-order tuple, usable in cache keys."""
        return tuple(self.edits.get(k, 0.0) for k in EDIT_KEYS)


@dataclass
class Scan:
    """Folder scan result.

    ``skipped_raw`` lists RAW files found while rawpy is not installed;
    they cannot be decoded, and the UI warns about them once per folder.
    """
    photos: list[Photo]
    skipped_raw: list[Path] = field(default_factory=list)


def load_photo(path: Path) -> Photo:
    photo = Photo(path=path)
    sidecar = photo.sidecar
    if sidecar.exists():
        try:
            data = json.loads(sidecar.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            data = {}
        if data.get("flag") in (PICK, REJECT):
            photo.flag = data["flag"]
        if data.get("rotation") in (90, 180, 270):
            photo.rotation = data["rotation"]
        crop = data.get("crop")
        if isinstance(crop, list) and len(crop) == 4:
            x0, y0, x1, y1 = crop
            if all(isinstance(v, (int, float)) for v in (x0, y0, x1, y1)):
                photo.crop = (min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1))
        edits = data.get("edits")
        if isinstance(edits, dict):
            for key in EDIT_KEYS:
                value = edits.get(key)
                if isinstance(value, (int, float)) and not isinstance(value, bool):
                    if value != 0.0:
                        photo.edits[key] = float(value)
        name = data.get("filter")
        if isinstance(name, str) and name in LOOKS:
            photo.filter = name
    return photo


def save_photo(photo: Photo) -> None:
    data: dict = {"flag": photo.flag, "rotation": photo.rotation}
    if photo.crop is not None:
        data["crop"] = [round(v, 6) for v in photo.crop]
    if photo.edits:
        data["edits"] = {k: round(v, 6) for k, v in sorted(photo.edits.items())
                         if v != 0.0}
    if photo.filter:
        data["filter"] = photo.filter
    photo.sidecar.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def scan_folder(root: Path) -> Scan:
    """Recursively find images, skipping hidden dirs and the trash folder.

    RAW files are included only when rawpy is installed; otherwise they are
    collected in ``Scan.skipped_raw`` so the UI can warn about them. With
    RAW support active, a non-RAW photo whose folder and stem match a RAW
    (IMG_0001.JPG next to IMG_0001.CR2) is hidden: RAW wins.
    """
    photos: list[Photo] = []
    skipped: list[Path] = []
    if not root.is_dir():
        return Scan(photos, skipped)
    raw_ok = rawfile.raw_available()
    for path in sorted(root.rglob("*"), key=lambda p: str(p).lower()):
        if not path.is_file():
            continue
        if path.name.startswith("."):
            continue  # hidden file (e.g. macOS ._ forks, editor backups)
        rel = path.relative_to(root)
        if any(part.startswith(".") for part in rel.parts[:-1]):
            continue  # hidden dir (e.g. .photofx_trash)
        suffix = path.suffix.lower()
        if suffix in rawfile.RAW_EXTS:
            if raw_ok:
                photos.append(load_photo(path))
            else:
                skipped.append(path)
            continue
        if suffix not in IMAGE_EXTS:
            continue
        photos.append(load_photo(path))
    if raw_ok:
        photos = _hide_non_raw_twins(photos)
    return Scan(photos, skipped)


def _hide_non_raw_twins(photos: list[Photo]) -> list[Photo]:
    """Drop non-RAW photos whose folder + lowercase stem matches a RAW photo."""
    raw_keys = {(p.path.parent, p.path.stem.lower()) for p in photos
                if rawfile.is_raw(p.path)}
    if not raw_keys:
        return photos
    return [p for p in photos
            if rawfile.is_raw(p.path)
            or (p.path.parent, p.path.stem.lower()) not in raw_keys]


def trash_target(root: Path, photo: Photo) -> Path:
    """Where this photo would be moved inside the trash folder."""
    rel = photo.path.relative_to(root)
    dest = root / TRASH_DIRNAME / rel
    return dest


def move_to_trash(root: Path, photo: Photo) -> None:
    dest = trash_target(root, photo)
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists():
        stem = dest.stem
        dest = dest.with_name(f"{stem}_{photo.path.suffix}{dest.suffix}")
    shutil.move(str(photo.path), str(dest))
    if photo.sidecar.exists():
        sidecar_dest = dest.with_name(dest.name + ".json")
        if sidecar_dest.exists():
            sidecar_dest.unlink()
        shutil.move(str(photo.sidecar), str(sidecar_dest))
