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


@pytest.mark.usefixtures("requires_rawpy")
class TestRawExportMetadata:
    def test_raw_export_carries_standard_exif(self, tmp_path):
        from PIL.ExifTags import IFD
        from tests.dngfactory import write_dng

        src = write_dng(tmp_path / "a.dng", orientation=6)
        dest = export_photo(Photo(path=src), tmp_path / "out.jpg")

        img = Image.open(dest)
        assert img.size == (64, 96)          # demosaiced and upright
        exif = img.getexif()
        assert exif.get(271) == "photofx"
        assert exif.get(272) == "SyntheticDNG"
        assert exif.get(274) is None         # orientation baked into pixels
        assert 256 not in exif               # no sensor-structure tags
        assert 50706 not in exif             # no DNG-specific tags
        sub = exif.get_ifd(IFD.Exif)
        assert sub.get(34855) == 200         # ISO
        assert float(sub.get(33434)) == pytest.approx(1 / 125)
        assert sub.get(42036) == "TestLens 50mm f/1.8"

    def test_raw_export_tags_srgb_not_source_icc(self, tmp_path):
        import io
        from PIL import ImageCms
        from tests.dngfactory import write_dng

        src = write_dng(tmp_path / "a.dng")
        dest = export_photo(Photo(path=src), tmp_path / "out.jpg")
        icc = Image.open(dest).info.get("icc_profile")
        assert icc
        name = ImageCms.getProfileName(
            ImageCms.ImageCmsProfile(io.BytesIO(icc)))
        assert "sRGB" in name

    def test_unreadable_container_still_tags_srgb_and_backfills(self, tmp_path, monkeypatch):
        """CR3-like case: no tier-1 EXIF, sRGB ICC kept, tier 2 attempted."""
        from photofx.lib import export as export_mod
        from tests.dngfactory import write_dng

        src = write_dng(tmp_path / "a.dng")
        monkeypatch.setattr(export_mod, "_raw_exif", lambda photo: None)
        backfill = []
        monkeypatch.setattr(export_mod, "_backfill_exif",
                            lambda photo, dest: backfill.append(dest))
        dest = export_photo(Photo(path=src), tmp_path / "out.jpg")
        img = Image.open(dest)
        assert img.getexif().get(271) is None
        assert img.info.get("icc_profile")       # sRGB still tagged
        assert backfill == [dest]                # tier 2 attempted

    def test_backfill_skipped_when_exif_present(self, tmp_path, monkeypatch):
        from photofx.lib import export as export_mod
        from tests.dngfactory import write_dng

        src = write_dng(tmp_path / "a.dng")
        backfill = []
        monkeypatch.setattr(export_mod, "_backfill_exif",
                            lambda photo, dest: backfill.append(dest))
        export_photo(Photo(path=src), tmp_path / "out.jpg")
        assert backfill == []


class TestExiftoolBackfill:
    """Tier 2 command construction; the tool itself is optional."""

    def test_runs_exiftool_with_orientation_excluded(self, tmp_path, monkeypatch):
        from photofx.lib import export as export_mod

        runs = []
        monkeypatch.setattr(export_mod.shutil, "which",
                            lambda name: "/usr/bin/exiftool")
        monkeypatch.setattr(export_mod.subprocess, "run",
                            lambda *a, **k: runs.append((a, k)))
        src = tmp_path / "a.cr3"
        dest = tmp_path / "out.jpg"
        export_mod._backfill_exif(Photo(path=src), dest)
        assert len(runs) == 1
        args, kwargs = runs[0]
        cmd = args[0]
        assert cmd[0] == "/usr/bin/exiftool"
        assert "-overwrite_original" in cmd
        assert "--IFD0:Orientation" in cmd
        assert str(src) in cmd
        assert cmd[-1] == str(dest)
        assert kwargs.get("check") is True

    def test_noop_without_exiftool(self, tmp_path, monkeypatch):
        from photofx.lib import export as export_mod

        runs = []
        monkeypatch.setattr(export_mod.shutil, "which", lambda name: None)
        monkeypatch.setattr(export_mod.subprocess, "run",
                            lambda *a, **k: runs.append(a))
        export_mod._backfill_exif(Photo(path=tmp_path / "a.cr3"), tmp_path / "out.jpg")
        assert runs == []

    def test_failures_are_swallowed(self, tmp_path, monkeypatch):
        import subprocess
        from photofx.lib import export as export_mod

        monkeypatch.setattr(export_mod.shutil, "which",
                            lambda name: "/usr/bin/exiftool")

        def fail(*a, **k):
            raise subprocess.CalledProcessError(1, "exiftool")

        monkeypatch.setattr(export_mod.subprocess, "run", fail)
        export_mod._backfill_exif(Photo(path=tmp_path / "a.cr3"),
                                  tmp_path / "out.jpg")   # must not raise
