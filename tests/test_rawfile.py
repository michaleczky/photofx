"""Tests for photofx.lib.rawfile: RAW decode, previews, container metadata."""

from __future__ import annotations

import pytest
from PIL import Image, ImageChops, ImageStat

from photofx.lib import rawfile
from tests.dngfactory import preview_jpeg, write_dng

# Independent expectation of the EXIF orientation -> transpose mapping
# (deliberately not imported from rawfile: the test pins the behavior).
EXIF_TRANSPOSE = {
    2: Image.Transpose.FLIP_LEFT_RIGHT,
    3: Image.Transpose.ROTATE_180,
    4: Image.Transpose.FLIP_TOP_BOTTOM,
    5: Image.Transpose.TRANSPOSE,
    6: Image.Transpose.ROTATE_270,
    7: Image.Transpose.TRANSVERSE,
    8: Image.Transpose.ROTATE_90,
}


class TestDetection:
    def test_raw_extensions_detected_case_insensitively(self):
        for ext in rawfile.RAW_EXTS:
            assert rawfile.is_raw(f"/x/IMG_0001{ext}")
            assert rawfile.is_raw(f"/x/IMG_0001{ext.upper()}")

    def test_non_raw_extensions_rejected(self):
        for name in ("a.jpg", "b.png", "c.tif", "d.webp", "e.bmp", "f.txt"):
            assert not rawfile.is_raw(name)

    def test_raw_available_is_boolean(self):
        assert isinstance(rawfile.raw_available(), bool)


@pytest.mark.usefixtures("requires_rawpy")
class TestOpenRaw:
    def test_demosaic_dimensions_and_mode(self, tmp_path):
        path = write_dng(tmp_path / "a.dng", width=96, height=64)
        img = rawfile.open_raw(path)
        assert img.size == (96, 64)
        assert img.mode == "RGB"

    def test_half_size_quarter_pixels(self, tmp_path):
        path = write_dng(tmp_path / "a.dng", width=96, height=64)
        assert rawfile.open_raw(path, half=True).size == (48, 32)

    def test_all_exif_orientations_applied(self, tmp_path):
        """LibRaw auto-rotates: every orientation matches the transposed reference."""
        base = rawfile.open_raw(write_dng(tmp_path / "o1.dng", orientation=1))
        for orient, method in EXIF_TRANSPOSE.items():
            path = write_dng(tmp_path / f"o{orient}.dng", orientation=orient)
            img = rawfile.open_raw(path)
            expected = base.transpose(method)
            assert img.size == expected.size, f"orientation {orient}"
            diff = ImageChops.difference(img, expected)
            mean = sum(ImageStat.Stat(diff).mean) / 3
            assert mean < 2.0, f"orientation {orient} differs (mean {mean})"

    def test_missing_rawpy_raises(self, tmp_path, monkeypatch):
        path = write_dng(tmp_path / "a.dng")
        monkeypatch.setattr(rawfile, "rawpy", None)
        assert not rawfile.raw_available()
        with pytest.raises(RuntimeError):
            rawfile.open_raw(path)
        with pytest.raises(RuntimeError):
            rawfile.open_preview(path)
        # metadata helpers degrade gracefully instead of raising
        assert rawfile.raw_dimensions(path) is None
        assert rawfile.camera_info(path) == {}


@pytest.mark.usefixtures("requires_rawpy")
class TestOpenPreview:
    def test_preview_decoded(self, tmp_path):
        path = write_dng(tmp_path / "a.dng", preview_jpeg=preview_jpeg())
        img = rawfile.open_preview(path)
        assert img is not None
        assert img.size == (48, 32)

    def test_preview_rotated_upright(self, tmp_path):
        """Embedded JPEGs are stored unrotated; the container orientation applies."""
        base = rawfile.open_preview(
            write_dng(tmp_path / "o1.dng", orientation=1, preview_jpeg=preview_jpeg()))
        for orient, method in EXIF_TRANSPOSE.items():
            path = write_dng(tmp_path / f"o{orient}.dng", orientation=orient,
                             preview_jpeg=preview_jpeg())
            img = rawfile.open_preview(path)
            expected = base.transpose(method)
            assert img.size == expected.size, f"orientation {orient}"
            assert ImageChops.difference(img, expected).getbbox() is None, \
                f"orientation {orient}"

    def test_no_preview_returns_none(self, tmp_path):
        path = write_dng(tmp_path / "a.dng")  # no preview IFD
        assert rawfile.open_preview(path) is None

    def test_corrupt_file_returns_none(self, tmp_path):
        bad = tmp_path / "bad.dng"
        bad.write_bytes(b"this is not a raw file")
        assert rawfile.open_preview(bad) is None


@pytest.mark.usefixtures("requires_rawpy")
class TestContainerMetadata:
    def test_read_exif_tags(self, tmp_path):
        path = write_dng(tmp_path / "a.dng")
        exif = rawfile.read_exif(path)
        assert exif is not None
        assert exif.get(271) == "photofx"
        assert exif.get(272) == "SyntheticDNG"
        sub = exif.get_ifd(0x8769)
        assert sub.get(34855) == 200                       # ISO
        assert float(sub.get(33434)) == pytest.approx(1 / 125)
        assert float(sub.get(33437)) == pytest.approx(2.8)
        assert sub.get(42036) == "TestLens 50mm f/1.8"

    def test_read_exif_rejects_non_tiff(self, tmp_path):
        bad = tmp_path / "a.cr3"
        bad.write_bytes(b"\x00\x00\x00\x18ftypcrx  \x00\x00\x00\x00crx ")
        assert rawfile.read_exif(bad) is None
        assert rawfile.read_orientation(bad) == 1

    def test_read_orientation(self, tmp_path):
        assert rawfile.read_orientation(write_dng(tmp_path / "a.dng", orientation=6)) == 6
        assert rawfile.read_orientation(write_dng(tmp_path / "b.dng", orientation=1)) == 1

    def test_raw_dimensions_upright(self, tmp_path):
        assert rawfile.raw_dimensions(write_dng(tmp_path / "a.dng", orientation=1)) == (96, 64)
        assert rawfile.raw_dimensions(write_dng(tmp_path / "b.dng", orientation=6)) == (64, 96)
        assert rawfile.raw_dimensions(write_dng(tmp_path / "c.dng", orientation=3)) == (96, 64)

    def test_raw_dimensions_corrupt(self, tmp_path):
        bad = tmp_path / "bad.dng"
        bad.write_bytes(b"nope")
        assert rawfile.raw_dimensions(bad) is None

    def test_camera_info_fields(self, tmp_path):
        path = write_dng(tmp_path / "a.dng")
        info = rawfile.camera_info(path)
        assert info["iso"] == pytest.approx(200)
        assert info["shutter"] == pytest.approx(1 / 125)
        assert info["aperture"] == pytest.approx(2.8)
        assert info["focal"] == pytest.approx(50)
        assert info["lens_model"] == "TestLens 50mm f/1.8"
        assert info["timestamp"].year == 2024

    def test_camera_info_corrupt(self, tmp_path):
        bad = tmp_path / "bad.dng"
        bad.write_bytes(b"nope")
        assert rawfile.camera_info(bad) == {}
