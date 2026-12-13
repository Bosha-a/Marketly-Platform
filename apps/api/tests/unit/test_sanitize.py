"""Unit tests for image sniffing, sanitization, limits, and metadata stripping (T012, T020)."""

from __future__ import annotations

import io
import struct
import zlib

import pytest
from PIL import Image

from app.images.sanitize import (
    ImageTooLargeError,
    UnsupportedImageTypeError,
    sanitize,
)


def _encode_image(
    fmt: str,
    size: tuple[int, int] = (64, 32),
    mode: str = "RGB",
    color: tuple[int, ...] = (20, 120, 220),
) -> bytes:
    img = Image.new(mode, size, color)
    buf = io.BytesIO()
    img.save(buf, format=fmt)
    return buf.getvalue()


def _png_chunk(chunk_type: bytes, body: bytes) -> bytes:
    raw = chunk_type + body
    return struct.pack(">I", len(body)) + raw + struct.pack(">I", zlib.crc32(raw) & 0xFFFFFFFF)


def test_sanitize_png_jpeg_webp_happy_paths() -> None:
    png_out = sanitize(_encode_image("PNG", (80, 40)))
    assert png_out.format == "png"
    assert png_out.mime_type == "image/png"
    assert png_out.ext == "png"
    assert (png_out.width, png_out.height) == (80, 40)

    jpeg_out = sanitize(_encode_image("JPEG", (100, 50)))
    assert jpeg_out.format == "jpeg"
    assert jpeg_out.mime_type == "image/jpeg"
    assert jpeg_out.ext == "jpg"
    assert (jpeg_out.width, jpeg_out.height) == (100, 50)

    webp_out = sanitize(_encode_image("WEBP", (90, 60)))
    assert webp_out.format == "webp"
    assert webp_out.mime_type == "image/webp"
    assert webp_out.ext == "webp"
    assert (webp_out.width, webp_out.height) == (90, 60)


def test_transparent_png_keeps_alpha() -> None:
    raw = _encode_image("PNG", (32, 32), mode="RGBA", color=(10, 20, 30, 128))
    out = sanitize(raw)
    reopened = Image.open(io.BytesIO(out.data))
    assert reopened.mode in ("RGBA", "LA")
    pixel = reopened.getpixel((0, 0))
    assert isinstance(pixel, tuple)
    assert pixel[-1] == 128


def test_palette_png_with_transparency_keeps_alpha() -> None:
    img = Image.new("P", (16, 16))
    img.putpalette([0, 0, 0, 255, 0, 0] * 128)
    buf = io.BytesIO()
    img.save(buf, format="PNG", transparency=0)
    out = sanitize(buf.getvalue())
    reopened = Image.open(io.BytesIO(out.data))
    assert reopened.mode == "RGBA"
    pixel = reopened.getpixel((0, 0))
    assert isinstance(pixel, tuple)
    assert pixel[3] == 0


def test_animated_webp_first_frame_only() -> None:
    f1 = Image.new("RGB", (32, 32), (255, 0, 0))
    f2 = Image.new("RGB", (32, 32), (0, 255, 0))
    buf = io.BytesIO()
    f1.save(buf, format="WEBP", save_all=True, append_images=[f2], duration=100)
    raw = buf.getvalue()
    assert getattr(Image.open(io.BytesIO(raw)), "n_frames", 1) == 2

    out = sanitize(raw)
    reopened = Image.open(io.BytesIO(out.data))
    assert getattr(reopened, "n_frames", 1) == 1
    assert reopened.getpixel((0, 0)) != (0, 255, 0)


@pytest.mark.parametrize(
    "bad_bytes",
    [
        b"",
        b"\x7fELF\x02\x01\x01\x00" + b"\x00" * 32,
        b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n",
        b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>',
        _encode_image("GIF", (16, 16)),
        _encode_image("PNG", (64, 64))[:40],
        # PNG signature followed by non-PNG bytes
        b"\x89PNG\r\n\x1a\n" + b"not-a-valid-ihdr-chunk",
    ],
)
def test_unsupported_or_corrupt_files_refused(bad_bytes: bytes) -> None:
    with pytest.raises(UnsupportedImageTypeError):
        sanitize(bad_bytes)


def test_4097px_image_refused_as_too_large() -> None:
    raw = _encode_image("PNG", (4097, 16))
    with pytest.raises(ImageTooLargeError):
        sanitize(raw)


def test_5mb_plus_bytes_refused_as_too_large() -> None:
    oversized = b"\x89PNG\r\n\x1a\n" + (b"\x00" * (5 * 1024 * 1024))
    with pytest.raises(ImageTooLargeError):
        sanitize(oversized)


def test_decompression_bomb_refused_without_decoding(monkeypatch: pytest.MonkeyPatch) -> None:
    ihdr = struct.pack(">IIBBBBB", 100_000, 100_000, 8, 2, 0, 0, 0)
    idat = zlib.compress(b"\x00\xff\x00\x00")
    bomb_png = (
        b"\x89PNG\r\n\x1a\n"
        + _png_chunk(b"IHDR", ihdr)
        + _png_chunk(b"IDAT", idat)
        + _png_chunk(b"IEND", b"")
    )
    assert len(bomb_png) < 1024

    def _forbid_load(self: Image.Image) -> None:
        raise AssertionError("Pillow load() must not run on decompression bomb header")

    monkeypatch.setattr(Image.Image, "load", _forbid_load)
    with pytest.raises(ImageTooLargeError):
        sanitize(bomb_png)


def test_gps_exif_stripped_and_icc_profile_kept() -> None:
    img = Image.new("RGB", (40, 20), (10, 80, 160))
    exif = Image.Exif()
    exif[0x0112] = 6  # Orientation: rotate 90 CW -> transposed size becomes (20, 40)
    exif[0x8825] = {1: "N", 2: (37, 0, 0)}  # GPSInfo IFD
    icc_bytes = b"fake-icc-profile-payload"
    xmp_bytes = b"<x:xmpmeta>gps-location-secret</x:xmpmeta>"

    buf = io.BytesIO()
    img.save(buf, format="JPEG", exif=exif.tobytes(), icc_profile=icc_bytes, xmp=xmp_bytes)
    raw = buf.getvalue()

    out = sanitize(raw)
    assert (out.width, out.height) == (20, 40)

    reopened = Image.open(io.BytesIO(out.data))
    assert len(reopened.getexif()) == 0
    assert "xmp" not in reopened.info
    assert reopened.info.get("icc_profile") == icc_bytes


@pytest.mark.parametrize("fmt", ["JPEG", "PNG", "WEBP"])
@pytest.mark.parametrize("orientation", [None, 6])
def test_gps_and_xmp_stripped_for_every_format(fmt: str, orientation: int | None) -> None:
    """SC-004 for all three formats, with and without an EXIF rotation.

    exif_transpose() copies the remaining EXIF (GPS included) into ``info``; this guards
    against an encoder ever writing it back.
    """
    exif = Image.Exif()
    exif[0x8825] = {1: "N", 2: (37.0, 1.0, 2.0)}
    if orientation is not None:
        exif[0x0112] = orientation
    buf = io.BytesIO()
    Image.new("RGB", (40, 20), (10, 80, 160)).save(
        buf, format=fmt, exif=exif.tobytes(), xmp=b"<x:xmpmeta>gps-location-secret</x:xmpmeta>"
    )

    out = sanitize(buf.getvalue())

    reopened = Image.open(io.BytesIO(out.data))
    assert len(reopened.getexif()) == 0
    assert "xmp" not in reopened.info
    assert b"gps-location-secret" not in out.data
    expected = (20, 40) if orientation == 6 else (40, 20)
    assert (out.width, out.height) == expected


def test_sanitize_does_not_touch_warning_filters() -> None:
    """sanitize runs in worker threads; it must not mutate the process-wide warning filters."""
    import warnings

    before = list(warnings.filters)
    sanitize(_encode_image("PNG", size=(4096, 10)))
    assert warnings.filters == before


def test_jpeg_comment_is_not_carried_over() -> None:
    """Pillow's JPEG encoder writes ``info["comment"]`` back as a COM segment."""
    buf = io.BytesIO()
    Image.new("RGB", (20, 10)).save(buf, format="JPEG", comment=b"taken at 37N secret-spot")

    out = sanitize(buf.getvalue())

    assert b"secret-spot" not in out.data
    assert "comment" not in Image.open(io.BytesIO(out.data)).info
