"""Tests for photofx.lib.exif: the info pane's data source."""

from __future__ import annotations

import pytest

pytest.importorskip("PIL")

from tests.conftest import make_exif_image  # noqa: E402

from photofx.lib.catalog import load_photo  # noqa: E402
from photofx.lib.exif import photo_info  # noqa: E402


def rows(sections, section):
    for title, rows in sections:
        if title == section:
            return dict(rows)
    return {}


def test_plain_photo_shows_file_section_only(photo_dir):
    photo = load_photo(photo_dir / "IMG_0001.jpg")
    sections = photo_info(photo)
    assert [title for title, _ in sections] == ["File"]
    file_rows = rows(sections, "File")
    assert file_rows["Name"] == "IMG_0001.jpg"
    assert file_rows["Format"] == "JPEG"
    assert file_rows["Dimensions"] == "800 x 600 px"


def test_file_rows_report_size_and_mtime(photo_dir):
    from datetime import datetime

    photo = load_photo(photo_dir / "IMG_0001.jpg")
    stat = photo.path.stat()
    file_rows = rows(photo_info(photo), "File")
    assert file_rows["Size"].endswith(("KB", "MB"))
    assert file_rows["Modified"] == datetime.fromtimestamp(
        stat.st_mtime).strftime("%Y-%m-%d %H:%M")


def test_camera_rows_from_exif(photo_dir):
    path = make_exif_image(
        photo_dir / "IMG_0001.jpg",
        make="TestCam", model="Model X100",
        exposure=(1, 125), aperture=(56, 10), iso=200,
        focal_length=(240, 10), lens="Lens 24-70",
        date_taken="2024:05:01 10:20:29")
    photo = load_photo(path)
    camera = rows(photo_info(photo), "Camera")
    assert camera["Camera"] == "TestCam Model X100"
    assert camera["Exposure"] == "1/125 s"
    assert camera["Aperture"] == "f/5.6"
    assert camera["ISO"] == "ISO 200"
    assert camera["Focal length"] == "24 mm"
    assert camera["Lens"] == "Lens 24-70"
    assert camera["Date taken"] == "2024-05-01 10:20:29"


def test_exif_datetime_used_when_no_original(photo_dir):
    path = make_exif_image(photo_dir / "IMG_0001.jpg", datetime="2023:01:02 03:04:05")
    camera = rows(photo_info(load_photo(path)), "Camera")
    assert camera["Date taken"] == "2023-01-02 03:04:05"


def test_partial_exif_only_reports_known_values(photo_dir):
    path = make_exif_image(photo_dir / "IMG_0001.jpg",
                           model="Model X100", iso=400)
    camera = rows(photo_info(load_photo(path)), "Camera")
    assert camera == {"Camera": "Model X100", "ISO": "ISO 400"}


def test_whole_second_exposure_is_not_a_fraction(photo_dir):
    path = make_exif_image(photo_dir / "IMG_0001.jpg", exposure=(2, 1))
    camera = rows(photo_info(load_photo(path)), "Camera")
    assert camera["Exposure"] == "2 s"


@pytest.mark.usefixtures("requires_rawpy")
class TestRawInfo:
    def test_file_rows_from_raw_container(self, tmp_path):
        from photofx.lib.catalog import Photo
        from tests.dngfactory import write_dng

        photo = Photo(path=write_dng(tmp_path / "a.dng", orientation=1))
        file_rows = rows(photo_info(photo), "File")
        assert file_rows["Name"] == "a.dng"
        assert file_rows["Format"] == "DNG"
        assert file_rows["Dimensions"] == "96 x 64 px"
        assert file_rows["Size"].endswith(("KB", "MB"))

    def test_dimensions_are_upright(self, tmp_path):
        from photofx.lib.catalog import Photo
        from tests.dngfactory import write_dng

        photo = Photo(path=write_dng(tmp_path / "a.dng", orientation=6))
        file_rows = rows(photo_info(photo), "File")
        assert file_rows["Dimensions"] == "64 x 96 px"

    def test_camera_rows_from_libraw_and_exif(self, tmp_path):
        from photofx.lib.catalog import Photo
        from tests.dngfactory import write_dng

        photo = Photo(path=write_dng(tmp_path / "a.dng"))
        camera = rows(photo_info(photo), "Camera")
        assert camera["Camera"] == "photofx SyntheticDNG"
        assert camera["Date taken"] == "2024-01-02 03:04:05"
        assert camera["Exposure"] == "1/125 s"
        assert camera["Aperture"] == "f/2.8"
        assert camera["ISO"] == "ISO 200"
        assert camera["Focal length"] == "50 mm"
        assert camera["Lens"] == "TestLens 50mm f/1.8"


class TestRawInfoWithoutRawpy:
    def test_file_facts_survive_without_rawpy(self, tmp_path, monkeypatch):
        from photofx.lib import rawfile
        from photofx.lib.catalog import Photo
        from tests.dngfactory import write_dng

        monkeypatch.setattr(rawfile, "rawpy", None)
        photo = Photo(path=write_dng(tmp_path / "a.dng"))
        sections = photo_info(photo)
        file_rows = rows(sections, "File")
        assert file_rows["Name"] == "a.dng"
        assert file_rows["Format"] == "DNG"
        assert "Dimensions" not in file_rows      # needs LibRaw
        # EXIF-derived rows survive (read_exif is pure Pillow); the
        # LibRaw exposure fields do not.
        camera = rows(sections, "Camera")
        assert camera.get("Camera") == "photofx SyntheticDNG"
        assert camera.get("Date taken") == "2024-01-02 03:04:05"
        assert "Exposure" not in camera
        assert "ISO" not in camera
