"""Tests for photofx.render: EXIF, rotation, crop pipeline, thumbnail cache."""

from __future__ import annotations

import pytest

from photofx.lib.catalog import Photo, load_photo
from photofx.lib.render import (
    ThumbCache,
    load_thumb,
    open_rotated,
    open_rotated_preview,
    render,
)
from tests.dngfactory import preview_jpeg, write_dng


class TestOpenRotated:
    def test_exif_orientation_applied(self, photo_factory):
        path = photo_factory(size=(800, 600), exif_orientation=6)  # 90 CW
        assert open_rotated(Photo(path=path)).size == (600, 800)

    def test_exif_orientation_1_is_upright(self, photo_factory):
        path = photo_factory(size=(800, 600), exif_orientation=1)
        assert open_rotated(Photo(path=path)).size == (800, 600)

    def test_metadata_rotation_clockwise(self, photo_factory):
        path = photo_factory(size=(800, 600))
        photo = Photo(path=path, rotation=90)
        assert open_rotated(photo).size == (600, 800)   # 90 CW
        photo.rotation = 180
        assert open_rotated(photo).size == (800, 600)
        photo.rotation = 270
        assert open_rotated(photo).size == (600, 800)

    def test_exif_and_metadata_stack(self, photo_factory):
        # EXIF says 90 CW, sidecar says another 180 -> 270 total -> portrait again
        path = photo_factory(size=(800, 600), exif_orientation=6)
        photo = Photo(path=path, rotation=180)
        assert open_rotated(photo).size == (600, 800)


class TestRenderPipeline:
    def test_crop_in_original_space(self, photo_factory):
        path = photo_factory(size=(1000, 500))
        photo = Photo(path=path, crop=(0.1, 0.2, 0.6, 1.0))
        img = render(photo)
        assert img.size == (500, 400)   # 0.5*1000 x 0.8*500

    def test_crop_in_rotated_space(self, photo_factory):
        # crop coordinates refer to the image AFTER rotation is applied
        path = photo_factory(size=(800, 600))
        photo = Photo(path=path, rotation=90, crop=(0.0, 0.0, 0.5, 0.5))
        img = render(photo)
        assert img.size == (300, 400)  # rotated to 600x800, half of each

    def test_max_size_downscales_preserving_aspect(self, photo_factory):
        path = photo_factory(size=(2000, 1000))
        img = render(Photo(path=path), max_size=300)
        assert max(img.size) <= 300
        assert img.size == (300, 150)

    def test_max_size_never_upscales(self, photo_factory):
        path = photo_factory(size=(200, 100))
        assert render(Photo(path=path), max_size=300).size == (200, 100)

    def test_full_pipeline(self, photo_factory):
        path = photo_factory(size=(1600, 1200), exif_orientation=6)
        photo = Photo(path=path, rotation=90, crop=(0.25, 0.25, 0.75, 0.75))
        img = render(photo, max_size=400)
        # 1600x1200 --exif 90--> 1200x1600 --rot 90--> 1600x1200
        # crop half -> 800x600, downscaled to 400x300
        assert img.size == (400, 300)

    def test_edits_change_pixels_not_geometry(self, photo_factory):
        path = photo_factory(color=(60, 60, 60))
        plain = render(Photo(path=path), max_size=200)
        edited = render(Photo(path=path, edits={"exposure": 1.0}), max_size=200)
        assert edited.size == plain.size
        assert edited.getpixel((5, 5))[0] > plain.getpixel((5, 5))[0]

    def test_edits_apply_after_downscale(self, photo_factory):
        """Edits are global: applying before or after resize matches."""
        from PIL import Image
        from photofx.lib.edits import apply_edits
        path = photo_factory(size=(1600, 1200), color=(100, 120, 140))
        edits = {"exposure": 0.5, "temp": 20}
        full = render(Photo(path=path), max_size=None)
        after = apply_edits(full.resize((200, 150), Image.LANCZOS), edits)
        direct = render(Photo(path=path, edits=edits), max_size=200)
        assert after.getpixel((10, 10)) == direct.getpixel((10, 10))

    def test_no_edits_leaves_render_untouched(self, photo_factory):
        path = photo_factory(color=(90, 120, 180))
        assert render(Photo(path=path), 300).getpixel((5, 5)) == (90, 120, 180)

    def test_filter_applied_at_the_end_of_the_pipeline(self, photo_factory):
        path = photo_factory(color=(90, 120, 180))
        photo = Photo(path=path, filter="mono")
        img = render(photo, 300)
        r, g, b = img.getpixel((5, 5))
        assert r == g == b   # gray even though the original was blue-ish

    def test_filter_applies_after_edits(self, photo_factory):
        """The look colors the corrected image: exposure first, then the LUT."""
        path = photo_factory(color=(60, 60, 60))
        photo = Photo(path=path, edits={"exposure": 1.0}, filter="arctic")
        r, _g, b = render(photo, 300).getpixel((5, 5))
        # +1 EV doubles 60 to 120, arctic then cools: blue above red
        assert b > r

    def test_corrupt_file_raises_in_render(self, tmp_path):
        bad = tmp_path / "bad.jpg"
        bad.write_bytes(b"this is not an image")
        try:
            render(Photo(path=bad))
        except Exception:
            pass
        else:
            raise AssertionError("expected render() to raise on corrupt file")

    def test_load_thumb_returns_none_for_corrupt_file(self, tmp_path):
        bad = tmp_path / "bad.jpg"
        bad.write_bytes(b"this is not an image")
        assert load_thumb(Photo(path=bad), 170) is None

    def test_load_thumb_fits_budget(self, photo_dir):
        photo = load_photo(photo_dir / "IMG_0001.jpg")
        thumb = load_thumb(photo, 170)
        assert thumb is not None
        assert max(thumb.size) <= 170

    def test_load_thumb_respects_rotation(self, photo_dir):
        photo = load_photo(photo_dir / "IMG_0002.jpg")   # 1200x1600 stored
        photo.rotation = 90
        thumb = load_thumb(photo, 170)
        assert thumb.size[0] > thumb.size[1]  # landscape after 90 CW


class TestDiskThumbCache:
    def test_roundtrip(self, photo_dir):
        from PIL import Image
        from photofx.lib.render import DiskThumbCache
        cache = DiskThumbCache(photo_dir)
        photo = load_photo(photo_dir / "beach.png")
        img = Image.new("RGB", (20, 15), (10, 20, 30))
        assert cache.get(photo, 170) is None
        cache.put(photo, 170, img)
        got = cache.get(photo, 170)
        assert got is not None
        assert got.size == (20, 15)

    def test_invalidated_by_rotation(self, photo_dir):
        from PIL import Image
        from photofx.lib.render import DiskThumbCache
        cache = DiskThumbCache(photo_dir)
        photo = load_photo(photo_dir / "beach.png")
        cache.put(photo, 170, Image.new("RGB", (20, 15)))
        photo.rotation = 90
        assert cache.get(photo, 170) is None  # stale variant must not be served

    def test_invalidated_by_crop(self, photo_dir):
        from PIL import Image
        from photofx.lib.render import DiskThumbCache
        cache = DiskThumbCache(photo_dir)
        photo = load_photo(photo_dir / "beach.png")
        cache.put(photo, 170, Image.new("RGB", (20, 15)))
        photo.crop = (0.1, 0.1, 0.9, 0.9)
        assert cache.get(photo, 170) is None

    def test_invalidated_by_edits(self, photo_dir):
        from PIL import Image
        from photofx.lib.render import DiskThumbCache
        cache = DiskThumbCache(photo_dir)
        photo = load_photo(photo_dir / "beach.png")
        cache.put(photo, 170, Image.new("RGB", (20, 15)))
        photo.edits = {"exposure": 0.5}
        assert cache.get(photo, 170) is None
        cache.put(photo, 170, Image.new("RGB", (20, 15)))
        photo.edits = {"exposure": 0.5, "temp": 10}   # same exposure, new key
        assert cache.get(photo, 170) is None

    def test_invalidated_by_source_change(self, photo_dir):
        from PIL import Image
        from photofx.lib.render import DiskThumbCache
        cache = DiskThumbCache(photo_dir)
        photo = load_photo(photo_dir / "beach.png")
        cache.put(photo, 170, Image.new("RGB", (20, 15)))
        Image.new("RGB", (50, 50), (1, 2, 3)).save(photo.path)  # new mtime
        assert cache.get(photo, 170) is None

    def test_purge_removes_all_variants(self, photo_dir):
        from PIL import Image
        from photofx.lib.render import DiskThumbCache
        cache = DiskThumbCache(photo_dir)
        photo = load_photo(photo_dir / "beach.png")
        cache.put(photo, 170, Image.new("RGB", (20, 15)))
        cache.put(photo, 96, Image.new("RGB", (20, 15)))
        assert len(list(cache.dir.glob("*.jpg"))) == 2
        cache.purge(photo.path)
        assert list(cache.dir.glob("*.jpg")) == []

    def test_cache_dir_is_hidden_from_scan(self, photo_dir):
        from PIL import Image
        from photofx.lib.render import DiskThumbCache
        from photofx.lib.catalog import scan_folder
        cache = DiskThumbCache(photo_dir)
        cache.put(load_photo(photo_dir / "beach.png"), 170, Image.new("RGB", (20, 15)))
        assert len(scan_folder(photo_dir).photos) == 6  # .photofx_cache is skipped


class TestThumbWorker:
    def test_renders_and_caches_in_background(self, photo_dir):
        import time
        from photofx.lib.render import DiskThumbCache, ThumbCache, ThumbWorker
        memory = ThumbCache()
        worker = ThumbWorker(photo_dir, memory)
        try:
            photos = [load_photo(photo_dir / n) for n in
                      ("IMG_0001.jpg", "IMG_0002.jpg", "beach.png")]
            for p in photos:
                worker.submit(p, 170)

            results = []
            deadline = time.monotonic() + 15
            while len(results) < 3 and time.monotonic() < deadline:
                results.extend(worker.collect())
                time.sleep(0.01)
            assert len(results) == 3

            paths = {path for path, _size, _img in results}
            assert paths == {str(p.path) for p in photos}
            for p in photos:
                assert memory.get(p, 170) is not None
            assert len(list(DiskThumbCache(photo_dir).dir.glob("*.jpg"))) >= 3
        finally:
            worker.shutdown()

    def test_second_pass_hits_cache(self, photo_dir):
        import time
        from photofx.lib.render import DiskThumbCache, ThumbCache, ThumbWorker
        memory = ThumbCache()
        worker = ThumbWorker(photo_dir, memory)
        try:
            photo = load_photo(photo_dir / "sunset.jpg")
            worker.submit(photo, 170)
            deadline = time.monotonic() + 15
            while not worker.collect() and time.monotonic() < deadline:
                time.sleep(0.01)
            assert DiskThumbCache(photo_dir).get(photo, 170) is not None

            # a fresh worker with an empty memory cache serves from disk only
            worker2 = ThumbWorker(photo_dir, ThumbCache())
            try:
                worker2.submit(photo, 170)
                deadline = time.monotonic() + 15
                got = []
                while not got and time.monotonic() < deadline:
                    got = worker2.collect()
                    time.sleep(0.01)
                assert got and got[0][0] == str(photo.path)
            finally:
                worker2.shutdown()
        finally:
            worker.shutdown()


class TestThumbCache:
    def test_put_get_roundtrip(self, photo_dir):
        from PIL import Image
        cache = ThumbCache()
        photo = load_photo(photo_dir / "beach.png")
        img = Image.new("RGB", (16, 16))
        assert cache.get(photo, 16) is None
        cache.put(photo, 16, img)
        assert cache.get(photo, 16) is img

    def test_key_changes_with_rotation(self, photo_dir):
        from PIL import Image
        cache = ThumbCache()
        photo = load_photo(photo_dir / "beach.png")
        cache.put(photo, 16, Image.new("RGB", (16, 16)))
        photo.rotation = 90
        assert cache.get(photo, 16) is None   # stale entry must not be reused

    def test_key_changes_with_crop(self, photo_dir):
        from PIL import Image
        cache = ThumbCache()
        photo = load_photo(photo_dir / "beach.png")
        cache.put(photo, 16, Image.new("RGB", (16, 16)))
        photo.crop = (0.1, 0.1, 0.9, 0.9)
        assert cache.get(photo, 16) is None

    def test_key_changes_with_edits(self, photo_dir):
        from PIL import Image
        cache = ThumbCache()
        photo = load_photo(photo_dir / "beach.png")
        cache.put(photo, 16, Image.new("RGB", (16, 16)))
        photo.edits = {"saturation": -30}
        assert cache.get(photo, 16) is None   # stale entry must not be reused

    def test_evicts_oldest_beyond_max(self, photo_dir):
        from PIL import Image
        cache = ThumbCache(max_items=2)
        photos = [load_photo(photo_dir / n) for n in
                  ("IMG_0001.jpg", "IMG_0002.jpg", "beach.png")]
        cache.put(photos[0], 16, Image.new("RGB", (16, 16)))
        cache.put(photos[1], 16, Image.new("RGB", (16, 16)))
        cache.put(photos[2], 16, Image.new("RGB", (16, 16)))
        assert cache.get(photos[0], 16) is None      # evicted
        assert cache.get(photos[1], 16) is not None
        assert cache.get(photos[2], 16) is not None

    def test_drop_removes_all_sizes_for_path(self, photo_dir):
        from PIL import Image
        cache = ThumbCache()
        photo = load_photo(photo_dir / "beach.png")
        cache.put(photo, 16, Image.new("RGB", (16, 16)))
        cache.put(photo, 32, Image.new("RGB", (32, 32)))
        cache.drop(photo.path)
        assert cache.get(photo, 16) is None
        assert cache.get(photo, 32) is None


@pytest.mark.usefixtures("requires_rawpy")
class TestRawRender:
    def test_open_rotated_demosaics_and_orients(self, tmp_path):
        path = write_dng(tmp_path / "a.dng", orientation=6)
        img = open_rotated(Photo(path=path))
        assert img.size == (64, 96)       # 96x64 sensor, EXIF 6 -> portrait

    def test_sidecar_rotation_stacks_on_raw(self, tmp_path):
        path = write_dng(tmp_path / "a.dng", orientation=1)
        img = open_rotated(Photo(path=path, rotation=90))
        assert img.size == (64, 96)

    def test_render_full_pipeline_on_raw(self, tmp_path):
        path = write_dng(tmp_path / "a.dng", width=96, height=64)
        photo = Photo(path=path, crop=(0.25, 0.25, 0.75, 0.75))
        img = render(photo, max_size=32)
        assert img.size == (32, 21)       # half of each dimension, then fit

    def test_open_rotated_preview_rotates_preview_upright(self, tmp_path):
        path = write_dng(tmp_path / "a.dng", orientation=6,
                         preview_jpeg=preview_jpeg((48, 32)))
        img = open_rotated_preview(Photo(path=path))
        assert img.size == (32, 48)

    def test_open_rotated_preview_non_raw_matches_open_rotated(self, photo_factory):
        path = photo_factory(size=(800, 600), exif_orientation=6)
        photo = Photo(path=path)
        assert open_rotated_preview(photo).size == open_rotated(photo).size == (600, 800)

    def test_load_thumb_uses_embedded_preview(self, tmp_path, monkeypatch):
        """No demosaic when the file carries a preview JPEG."""
        from photofx.lib import rawfile
        path = write_dng(tmp_path / "a.dng", preview_jpeg=preview_jpeg((48, 32)))
        calls = []
        real = rawfile.open_raw
        monkeypatch.setattr(rawfile, "open_raw",
                            lambda *a, **k: calls.append(a) or real(*a, **k))
        thumb = load_thumb(Photo(path=path), 170)
        assert thumb is not None
        assert calls == []

    def test_load_thumb_falls_back_to_half_demosaic(self, tmp_path, monkeypatch):
        from photofx.lib import rawfile
        path = write_dng(tmp_path / "a.dng")        # no preview IFD
        seen = []
        real = rawfile.open_raw

        def spy(p, *, half=False):
            seen.append(half)
            return real(p, half=half)

        monkeypatch.setattr(rawfile, "open_raw", spy)
        thumb = load_thumb(Photo(path=path), 170)
        assert thumb is not None
        assert seen == [True]                       # half-size, never full

    def test_load_thumb_applies_rotation_and_edits(self, tmp_path):
        from PIL import ImageStat
        path = write_dng(tmp_path / "a.dng", width=96, height=64)
        plain = load_thumb(Photo(path=path), 40)
        rotated = load_thumb(Photo(path=path, rotation=90), 40)
        assert max(rotated.size) <= 40
        assert rotated.size[1] > rotated.size[0]    # portrait after 90 CW
        bright = load_thumb(Photo(path=path, edits={"exposure": 1.0}), 40)
        assert sum(ImageStat.Stat(bright).mean) > sum(ImageStat.Stat(plain).mean)
