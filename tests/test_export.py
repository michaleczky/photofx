"""Tests for photofx.export: baking edits into a new image file."""

from __future__ import annotations

import pytest

pytest.importorskip("PIL")

from PIL import Image

from tests.conftest import make_exif_image  # noqa: E402

from photofx.lib.catalog import Photo  # noqa: E402
from photofx.lib.export import (  # noqa: E402
    default_dest, export_photo, unique_dest)


class TestDefaultDest:
    def test_edit_suffix_beside_the_original(self, photo_factory):
        photo = Photo(path=photo_factory(name="IMG_0001.jpg"))
        assert default_dest(photo) == photo.path.parent / "IMG_0001-edit.jpg"

    def test_folder_overrides_the_location(self, photo_factory, tmp_path):
        photo = Photo(path=photo_factory(name="IMG_0001.jpg"))
        out = default_dest(photo, tmp_path)
        assert out == tmp_path / "IMG_0001-edit.jpg"
        assert out.parent == tmp_path


class TestUniqueDest:
    def test_free_path_is_kept(self, tmp_path):
        dest = tmp_path / "out.jpg"
        assert unique_dest(dest) == dest

    def test_existing_file_steps_aside(self, tmp_path):
        dest = tmp_path / "out.jpg"
        dest.write_bytes(b"x")
        assert unique_dest(dest) == tmp_path / "out-1.jpg"
        (tmp_path / "out-1.jpg").write_bytes(b"x")
        assert unique_dest(dest) == tmp_path / "out-2.jpg"


class TestExportPhoto:
    def test_full_pipeline_baked_in(self, photo_factory):
        # same geometry math as the render pipeline test: EXIF + rotation
        # cancel out, then the crop halves both dimensions
        path = photo_factory(size=(1600, 1200), exif_orientation=6)
        photo = Photo(path=path, rotation=90, crop=(0.25, 0.25, 0.75, 0.75))
        dest = path.with_name("exported.jpg")
        export_photo(photo, dest)
        img = Image.open(dest)
        assert img.format == "JPEG"
        assert img.size == (800, 600)

    def test_edits_baked_in(self, photo_factory):
        path = photo_factory(color=(60, 60, 60))
        plain = export_photo(Photo(path=path), path.with_name("plain.jpg"))
        edited = export_photo(Photo(path=path, edits={"exposure": 1.0}),
                               path.with_name("bright.jpg"))
        p = Image.open(plain).getpixel((5, 5))
        e = Image.open(edited).getpixel((5, 5))
        assert e[0] > p[0]

    def test_filter_baked_in(self, photo_factory):
        path = photo_factory(color=(90, 120, 180))
        dest = export_photo(Photo(path=path, filter="mono"),
                            path.with_name("gray.jpg"))
        r, g, b = Image.open(dest).getpixel((5, 5))
        assert r == g == b

    def test_original_untouched(self, photo_factory):
        path = photo_factory()
        before = path.read_bytes()
        export_photo(Photo(path=path, crop=(0.1, 0.1, 0.9, 0.9)),
                     path.with_name("out.jpg"))
        assert path.read_bytes() == before

    def test_refuses_to_overwrite_the_original(self, photo_factory):
        path = photo_factory()
        with pytest.raises(ValueError):
            export_photo(Photo(path=path), path)

    def test_creates_missing_folders(self, photo_factory, tmp_path):
        path = photo_factory()
        dest = tmp_path / "deep" / "nested" / "out.jpg"
        export_photo(Photo(path=path), dest)
        assert dest.exists()

    def test_png_with_alpha_flattens_for_jpeg(self, tmp_path):
        src = tmp_path / "alpha.png"
        Image.new("RGBA", (50, 40), (10, 20, 30, 128)).save(src)
        dest = export_photo(Photo(path=src), tmp_path / "flat.jpg")
        img = Image.open(dest)
        assert img.mode == "RGB"
        assert img.size == (50, 40)

    def test_png_export_keeps_the_format(self, photo_factory, tmp_path):
        path = photo_factory(name="shot.png")
        dest = export_photo(Photo(path=path), tmp_path / "out.png")
        assert Image.open(dest).format == "PNG"


class TestExportMetadata:
    def test_exif_carried_over_orientation_dropped(self, tmp_path):
        from PIL.ExifTags import IFD

        src = make_exif_image(
            tmp_path / "cam.jpg", make="Acme", model="X100",
            exposure=(1, 125), iso=200)
        photo = Photo(path=src, rotation=90)   # pixels get rotated by render
        dest = export_photo(photo, tmp_path / "out.jpg")

        exif = Image.open(dest).getexif()
        assert exif.get(271) == "Acme"
        assert exif.get(272) == "X100"
        assert exif.get(274) is None          # rotation is baked into pixels
        sub = exif.get_ifd(IFD.Exif)
        assert sub.get(33434) is not None    # camera data survives
        assert sub.get(34855) == 200

    def test_photo_without_exif_still_exports(self, photo_factory):
        path = photo_factory()
        dest = export_photo(Photo(path=path), path.with_name("out.jpg"))
        assert Image.open(dest).size == (800, 600)
