"""Tests for photofx.catalog: scanning, sidecar JSON, trash."""

from __future__ import annotations

import json

import pytest
from PIL import Image

from photofx.lib.catalog import (
    PICK,
    REJECT,
    TRASH_DIRNAME,
    load_photo,
    move_to_trash,
    save_photo,
    scan_folder,
)
from tests.conftest import make_image

EXPECTED_NAMES = {"IMG_0001.jpg", "IMG_0002.jpg", "beach.png",
                  "sunset.jpg", "portrait.tif", "DSC_0099.webp"}


class TestScan:
    def test_finds_images_recursively(self, photo_dir):
        photos = scan_folder(photo_dir).photos
        assert {p.name for p in photos} == EXPECTED_NAMES
        assert len(photos) == 6

    def test_sorted_case_insensitively(self, photo_dir):
        photos = scan_folder(photo_dir).photos
        names = [p.name.lower() for p in photos]
        assert names == sorted(names)

    def test_skips_hidden_directories(self, photo_dir):
        (photo_dir / ".holidays").mkdir()
        make_image(photo_dir / ".holidays" / "secret.jpg", (100, 100), (10, 10, 10))
        assert len(scan_folder(photo_dir).photos) == 6

    def test_skips_trash_folder(self, photo_dir):
        (photo_dir / TRASH_DIRNAME).mkdir()
        make_image(photo_dir / TRASH_DIRNAME / "gone.jpg", (100, 100), (10, 10, 10))
        assert len(scan_folder(photo_dir).photos) == 6

    def test_ignores_non_image_files(self, photo_dir):
        (photo_dir / "notes.txt").write_text("hello")
        (photo_dir / "video.mp4").write_bytes(b"x")
        assert len(scan_folder(photo_dir).photos) == 6

    def test_skips_hidden_files(self, photo_dir):
        make_image(photo_dir / ".secret.jpg", (100, 100), (10, 10, 10))
        make_image(photo_dir / "._IMG_0001.jpg", (100, 100), (10, 10, 10))
        assert len(scan_folder(photo_dir).photos) == 6

    def test_missing_folder_returns_empty(self, tmp_path):
        assert scan_folder(tmp_path / "nope").photos == []

    def test_sidecar_json_files_are_not_images(self, photo_dir):
        photo = scan_folder(photo_dir).photos[0]
        save_photo(photo)  # writes IMG_0001.jpg.json
        assert len(scan_folder(photo_dir).photos) == 6


class TestSidecar:
    def test_new_photo_has_defaults(self, photo_dir):
        photo = load_photo(photo_dir / "IMG_0001.jpg")
        assert photo.flag is None
        assert photo.rotation == 0
        assert photo.crop is None
        assert photo.edits == {}

    def test_edits_roundtrip(self, photo_dir):
        path = photo_dir / "IMG_0001.jpg"
        photo = load_photo(path)
        photo.edits = {"exposure": 0.75, "contrast": -20, "temp": 15,
                       "tint": -5, "saturation": 40}
        save_photo(photo)
        reloaded = load_photo(path)
        assert reloaded.edits == {"exposure": 0.75, "contrast": -20.0,
                                   "temp": 15.0, "tint": -5.0,
                                   "saturation": 40.0}
        from photofx.lib.catalog import EDIT_KEYS
        original = {"exposure": 0.75, "contrast": -20.0, "temp": 15.0,
                    "tint": -5.0, "saturation": 40.0}
        assert reloaded.edits_key == tuple(original.get(k, 0.0) for k in EDIT_KEYS)

    def test_edits_coexist_with_crop_and_rotation(self, photo_dir):
        path = photo_dir / "beach.png"
        photo = load_photo(path)
        photo.rotation = 90
        photo.crop = (0.1, 0.1, 0.9, 0.9)
        photo.edits = {"exposure": -1.0}
        save_photo(photo)
        reloaded = load_photo(path)
        assert reloaded.rotation == 90
        assert reloaded.crop == (0.1, 0.1, 0.9, 0.9)
        assert reloaded.edits == {"exposure": -1.0}

    def test_empty_edits_not_written_to_sidecar(self, photo_dir):
        path = photo_dir / "beach.png"
        photo = load_photo(path)
        photo.edits = {}
        save_photo(photo)
        data = json.loads((photo_dir / "beach.png.json").read_text())
        assert "edits" not in data

    def test_zero_edit_values_dropped(self, photo_dir):
        path = photo_dir / "beach.png"
        photo = load_photo(path)
        photo.edits = {"exposure": 0.0, "temp": 30}
        save_photo(photo)
        data = json.loads((photo_dir / "beach.png.json").read_text())
        assert data["edits"] == {"temp": 30}

    def test_filter_roundtrip(self, photo_dir):
        path = photo_dir / "beach.png"
        photo = load_photo(path)
        photo.filter = "sepia"
        save_photo(photo)
        data = json.loads((path.with_name("beach.png.json")).read_text())
        assert data["filter"] == "sepia"
        assert load_photo(path).filter == "sepia"

    def test_no_filter_not_written_to_sidecar(self, photo_dir):
        path = photo_dir / "beach.png"
        photo = load_photo(path)
        save_photo(photo)
        data = json.loads((path.with_name("beach.png.json")).read_text())
        assert "filter" not in data

    def test_unknown_filter_ignored_on_load(self, photo_dir):
        path = photo_dir / "beach.png"
        (path.with_name("beach.png.json")).write_text(json.dumps({
            "filter": "no-such-look"}))
        assert load_photo(path).filter is None

    def test_tolerates_bad_edits(self, photo_dir):
        path = photo_dir / "beach.png"
        (path.with_name("beach.png.json")).write_text(json.dumps({
            "edits": {
                "exposure": 1.5,
                "contrast": "high",       # not a number -> ignored
                "bogus": 42,              # unknown slider -> ignored
                "temp": True,             # bool is not a value -> ignored
            },
        }))
        photo = load_photo(path)
        assert photo.edits == {"exposure": 1.5}

    def test_edits_key_order_follows_edit_keys(self, photo_dir):
        from photofx.lib.catalog import EDIT_KEYS
        photo = load_photo(photo_dir / "beach.png")
        photo.edits = {"saturation": 10, "exposure": -0.5}
        assert len(photo.edits_key) == len(EDIT_KEYS)
        assert photo.edits_key[EDIT_KEYS.index("exposure")] == -0.5
        assert photo.edits_key[EDIT_KEYS.index("saturation")] == 10

    def test_roundtrip(self, photo_dir):
        path = photo_dir / "IMG_0001.jpg"
        photo = load_photo(path)
        photo.flag = PICK
        photo.rotation = 270
        photo.crop = (0.1, 0.2, 0.8, 0.9)
        save_photo(photo)

        data = json.loads((photo_dir / "IMG_0001.jpg.json").read_text())
        assert data["flag"] == "pick"
        assert data["rotation"] == 270
        assert data["crop"] == [0.1, 0.2, 0.8, 0.9]

        reloaded = load_photo(path)
        assert reloaded.flag == PICK
        assert reloaded.rotation == 270
        assert reloaded.crop == (0.1, 0.2, 0.8, 0.9)

    def test_empty_metadata_writes_minimal_sidecar(self, photo_dir):
        path = photo_dir / "beach.png"
        photo = load_photo(path)
        save_photo(photo)
        data = json.loads((photo_dir / "beach.png.json").read_text())
        assert data == {"flag": None, "rotation": 0}

    def test_tolerates_invalid_json(self, photo_dir):
        path = photo_dir / "beach.png"
        (path.with_name("beach.png.json")).write_text("{not json")
        photo = load_photo(path)
        assert photo.flag is None and photo.rotation == 0

    def test_tolerates_bad_values(self, photo_dir):
        path = photo_dir / "beach.png"
        (path.with_name("beach.png.json")).write_text(json.dumps({
            "flag": "weird",
            "rotation": 45,          # not a multiple of 90 -> ignored
            "crop": [0.1, 0.2],      # wrong length -> ignored
        }))
        photo = load_photo(path)
        assert photo.flag is None
        assert photo.rotation == 0
        assert photo.crop is None

    def test_reject_flag_roundtrip(self, photo_dir):
        path = photo_dir / "IMG_0002.jpg"
        photo = load_photo(path)
        photo.flag = REJECT
        save_photo(photo)
        assert load_photo(path).flag == REJECT

    def test_crop_is_normalized_on_load(self, photo_dir):
        path = photo_dir / "beach.png"
        (path.with_name("beach.png.json")).write_text(json.dumps({
            "flag": None, "rotation": 0, "crop": [0.8, 0.9, 0.1, 0.2],
        }))
        photo = load_photo(path)
        assert photo.crop == (0.1, 0.2, 0.8, 0.9)

    def test_original_file_is_never_modified(self, photo_dir):
        path = photo_dir / "IMG_0001.jpg"
        before = path.read_bytes()
        photo = load_photo(path)
        photo.rotation, photo.flag, photo.crop = 90, PICK, (0, 0, 1, 1)
        save_photo(photo)
        assert path.read_bytes() == before

    def test_new_edit_keys_roundtrip(self, photo_dir):
        path = photo_dir / "beach.png"
        photo = load_photo(path)
        photo.edits = {"shadows": 40, "dehaze": -20, "vibrance": 65}
        save_photo(photo)
        assert load_photo(path).edits == {"shadows": 40.0, "dehaze": -20.0,
                                          "vibrance": 65.0}
        data = json.loads((photo_dir / "beach.png.json").read_text())
        assert data["edits"] == {"dehaze": -20, "shadows": 40, "vibrance": 65}


class TestTrash:
    def test_moves_photo_and_sidecar(self, photo_dir):
        photo = load_photo(photo_dir / "IMG_0001.jpg")
        save_photo(photo)
        move_to_trash(photo_dir, photo)

        dest = photo_dir / TRASH_DIRNAME / "IMG_0001.jpg"
        assert dest.exists()
        assert (photo_dir / TRASH_DIRNAME / "IMG_0001.jpg.json").exists()
        assert not photo.path.exists()
        assert not photo.sidecar.exists()

    def test_preserves_subfolder_structure(self, photo_dir):
        photo = load_photo(photo_dir / "sub" / "portrait.tif")
        move_to_trash(photo_dir, photo)
        assert (photo_dir / TRASH_DIRNAME / "sub" / "portrait.tif").exists()

    def test_renames_on_name_collision(self, photo_dir):
        # two different files with the same name in different folders
        make_image(photo_dir / "sub" / "IMG_0001.jpg", (64, 64), (1, 2, 3))
        first = load_photo(photo_dir / "IMG_0001.jpg")
        second = load_photo(photo_dir / "sub" / "IMG_0001.jpg")
        move_to_trash(photo_dir, first)
        move_to_trash(photo_dir, second)

        assert (photo_dir / TRASH_DIRNAME / "IMG_0001.jpg").exists()
        renamed = photo_dir / TRASH_DIRNAME / "sub" / "IMG_0001.jpg"
        assert renamed.exists() or (photo_dir / TRASH_DIRNAME / "sub" / "IMG_0001_.jpg.jpg").exists()

    def test_trash_is_excluded_from_rescan(self, photo_dir):
        photo = load_photo(photo_dir / "sunset.jpg")
        move_to_trash(photo_dir, photo)
        photos = scan_folder(photo_dir).photos
        assert "sunset.jpg" not in {p.name for p in photos}
        assert len(photos) == 5


class TestRawScan:
    """RAW scanning: inclusion, the RAW-wins pairing rule, skipped_raw."""

    def test_raw_included_and_jpeg_twin_hidden(self, photo_dir, monkeypatch):
        from photofx.lib import rawfile
        monkeypatch.setattr(rawfile, "raw_available", lambda: True)
        (photo_dir / "IMG_0001.CR2").write_bytes(b"fake raw")
        scan = scan_folder(photo_dir)
        names = {p.name for p in scan.photos}
        assert "IMG_0001.CR2" in names
        assert "IMG_0001.jpg" not in names      # RAW wins over its JPEG twin
        assert "IMG_0002.jpg" in names
        assert scan.skipped_raw == []

    def test_pairing_is_per_folder_and_case_insensitive(self, photo_dir, monkeypatch):
        from photofx.lib import rawfile
        monkeypatch.setattr(rawfile, "raw_available", lambda: True)
        (photo_dir / "img_0002.cr2").write_bytes(b"fake raw")          # lowercase stem
        (photo_dir / "sub" / "IMG_0001.CR2").write_bytes(b"fake raw")  # same stem, other folder
        scan = scan_folder(photo_dir)
        names = {p.name for p in scan.photos}
        assert "img_0002.cr2" in names
        assert "IMG_0002.jpg" not in names       # case-insensitive stem match
        assert "IMG_0001.jpg" in names           # RAW in sub/ doesn't hide this one
        assert "IMG_0001.CR2" in names

    def test_multiple_raws_same_stem_all_visible(self, photo_dir, monkeypatch):
        from photofx.lib import rawfile
        monkeypatch.setattr(rawfile, "raw_available", lambda: True)
        (photo_dir / "IMG_0001.CR2").write_bytes(b"a")
        (photo_dir / "IMG_0001.DNG").write_bytes(b"b")
        scan = scan_folder(photo_dir)
        names = {p.name for p in scan.photos}
        assert {"IMG_0001.CR2", "IMG_0001.DNG"} <= names
        assert "IMG_0001.jpg" not in names

    def test_raw_skipped_and_reported_without_rawpy(self, photo_dir, monkeypatch):
        from photofx.lib import rawfile
        monkeypatch.setattr(rawfile, "rawpy", None)   # simulate missing dependency
        (photo_dir / "IMG_0001.CR2").write_bytes(b"fake raw")
        scan = scan_folder(photo_dir)
        names = {p.name for p in scan.photos}
        assert "IMG_0001.CR2" not in names
        assert "IMG_0001.jpg" in names       # no pairing when RAW is not scanned
        assert [p.name for p in scan.skipped_raw] == ["IMG_0001.CR2"]

    def test_skipped_raw_respects_hidden_rules(self, photo_dir, monkeypatch):
        from photofx.lib import rawfile
        monkeypatch.setattr(rawfile, "rawpy", None)
        (photo_dir / ".hidden.CR2").write_bytes(b"x")
        (photo_dir / ".holidays").mkdir()
        (photo_dir / ".holidays" / "secret.CR2").write_bytes(b"x")
        (photo_dir / TRASH_DIRNAME).mkdir()
        (photo_dir / TRASH_DIRNAME / "gone.CR2").write_bytes(b"x")
        (photo_dir / "visible.CR2").write_bytes(b"x")
        scan = scan_folder(photo_dir)
        assert [p.name for p in scan.skipped_raw] == ["visible.CR2"]
