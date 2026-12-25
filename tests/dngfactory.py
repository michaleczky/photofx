"""Synthetic DNG factory for RAW tests: pure stdlib, no binary fixtures.

Writes a minimal little-endian TIFF/DNG: uncompressed 16-bit RGGB CFA
sensor data plus DNG color tags, an Exif sub-IFD, and optionally an
embedded JPEG preview as a second IFD. LibRaw (rawpy) reads these files;
Pillow's Image.open() cannot (CFA photometric), which is exactly the
situation rawfile.read_exif() exists for.

The sensor image has a bright block at its top-left so orientation tests
can tell where pixels ended up after rotation.
"""

from __future__ import annotations

import struct
from pathlib import Path

BYTE, ASCII, SHORT, LONG, RATIONAL, SRATIONAL = 1, 2, 3, 4, 5, 10


def pack_payload(type_, values):
    if type_ == BYTE:
        return bytes(values)
    if type_ == ASCII:
        b = values.encode("ascii") if isinstance(values, str) else values
        return b + b"\0"
    if type_ == SHORT:
        return struct.pack("<%dH" % len(values), *values)
    if type_ == LONG:
        return struct.pack("<%dI" % len(values), *values)
    if type_ == RATIONAL:
        return b"".join(struct.pack("<II", n, d) for n, d in values)
    if type_ == SRATIONAL:
        return b"".join(struct.pack("<ii", n, d) for n, d in values)
    raise ValueError(type_)


def serialize_ifd(entries, cursor, blobs, next_offset=0):
    entries = sorted(entries, key=lambda e: e[0])
    out = struct.pack("<H", len(entries))
    for tag, type_, values in entries:
        payload = pack_payload(type_, values)
        count = len(payload) if type_ == ASCII else len(values)
        if len(payload) <= 4:
            field = payload + b"\0" * (4 - len(payload))
        else:
            cur = cursor[0]
            if cur % 2:
                blobs.append((cur, b"\0"))
                cur += 1
            field = struct.pack("<I", cur)
            blobs.append((cur, payload))
            cur += len(payload)
            cursor[0] = cur
        out += struct.pack("<HHI", tag, type_, count) + field
    return out + struct.pack("<I", next_offset)


def make_cfa(width, height):
    px = []
    for y in range(height):
        for x in range(width):
            if y % 2 == 0:
                v = 65535 * (x / (width - 1)) * 0.5 + 8000 if x % 2 == 0 else 65535 * (y / (height - 1)) * 0.5 + 8000
            else:
                v = 65535 * (y / (height - 1)) * 0.5 + 8000 if x % 2 == 0 else 20000
            if x < 12 and y < 12:
                v = 65535  # bright block at sensor top-left for orientation tests
            px.append(max(0, min(65535, int(v))))
    return px


def write_dng(path, width=96, height=64, orientation=1, with_exif=True,
              preview_jpeg=None, preview_size=(48, 32)):
    """Write a synthetic DNG and return its Path.

    orientation is the EXIF orientation tag (1..8). preview_jpeg, when
    given, is embedded as a reduced-resolution JPEG IFD (LibRaw's
    extract_thumb() finds it).
    """
    pixel_bytes = struct.pack("<%dH" % (width * height), *make_cfa(width, height))
    ifd0 = [
        (256, LONG, [width]), (257, LONG, [height]), (258, SHORT, [16]),
        (259, SHORT, [1]), (262, SHORT, [32803]),
        (271, ASCII, "photofx"), (272, ASCII, "SyntheticDNG"),
        (273, LONG, [0]), (274, SHORT, [orientation]),
        (277, SHORT, [1]), (278, LONG, [height]), (279, LONG, [len(pixel_bytes)]),
        (284, SHORT, [1]), (306, ASCII, "2024:01:02 03:04:05"),
        (33421, SHORT, [2, 2]), (33422, BYTE, [0, 1, 1, 2]),
        (50706, BYTE, [1, 4, 0, 0]), (50707, BYTE, [1, 1, 0, 0]),
        (50708, ASCII, "photofx Synthetic"),
        (50714, RATIONAL, [(0, 1)]), (50717, RATIONAL, [(65535, 1)]),
        (50721, SRATIONAL, [(1, 1), (0, 1), (0, 1), (0, 1), (1, 1), (0, 1), (0, 1), (0, 1), (1, 1)]),
        (50728, RATIONAL, [(1, 1), (1, 1), (1, 1)]),
        (50778, SHORT, [21]),
    ]
    exif = [
        (33434, RATIONAL, [(1, 125)]), (33437, RATIONAL, [(28, 10)]),
        (34855, SHORT, [200]), (36867, ASCII, "2024:01:02 03:04:05"),
        (37386, RATIONAL, [(50, 1)]), (42036, ASCII, "TestLens 50mm f/1.8"),
    ] if with_exif else []
    if with_exif:
        ifd0.append((34665, LONG, [0]))

    pw, ph = preview_size
    preview = [
        (254, LONG, [1]), (256, LONG, [pw]), (257, LONG, [ph]),
        (258, SHORT, [8, 8, 8]), (259, SHORT, [7]), (262, SHORT, [6]),
        (273, LONG, [0]), (277, SHORT, [3]),
        (279, LONG, [len(preview_jpeg)]), (284, SHORT, [1]),
    ] if preview_jpeg else []

    ifd0_size = 2 + 12 * len(ifd0) + 4
    exif_size = 2 + 12 * len(exif) + 4 if exif else 0
    preview_size_bytes = 2 + 12 * len(preview) + 4 if preview else 0
    exif_offset = 8 + ifd0_size
    preview_offset = exif_offset + exif_size
    pixel_offset = preview_offset + preview_size_bytes
    jpeg_offset = pixel_offset + len(pixel_bytes)

    ifd0 = [(t, ty, [pixel_offset] if t == 273 else ([exif_offset] if t == 34665 else v))
            for t, ty, v in ifd0]
    preview = [(t, ty, [jpeg_offset] if t == 273 else v) for t, ty, v in preview]

    blobs = []
    cursor = [jpeg_offset + len(preview_jpeg or b"")]
    ifd0_bytes = serialize_ifd(ifd0, cursor, blobs, next_offset=preview_offset if preview else 0)
    exif_bytes = serialize_ifd(exif, cursor, blobs) if exif else b""
    preview_bytes = serialize_ifd(preview, cursor, blobs) if preview else b""

    buf = bytearray(cursor[0])
    buf[0:4] = b"II*\0"
    buf[4:8] = struct.pack("<I", 8)
    buf[8:8 + len(ifd0_bytes)] = ifd0_bytes
    if exif_bytes:
        buf[exif_offset:exif_offset + len(exif_bytes)] = exif_bytes
    if preview_bytes:
        buf[preview_offset:preview_offset + len(preview_bytes)] = preview_bytes
    buf[pixel_offset:pixel_offset + len(pixel_bytes)] = pixel_bytes
    if preview_jpeg:
        buf[jpeg_offset:jpeg_offset + len(preview_jpeg)] = preview_jpeg
    for off, payload in blobs:
        buf[off:off + len(payload)] = payload
    Path(path).write_bytes(bytes(buf))
    return Path(path)


def preview_jpeg(size=(48, 32)):
    """A small JPEG with a bright block at its top-left, for preview tests."""
    import io

    from PIL import Image

    w, h = size
    img = Image.new("RGB", size, (40, 40, 40))
    px = img.load()
    for y in range(h):
        for x in range(w):
            px[x, y] = (x * 5 % 256, y * 8 % 256, 128)
    for y in range(min(8, h)):
        for x in range(min(8, w)):
            px[x, y] = (255, 255, 255)
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=90)
    return buf.getvalue()
