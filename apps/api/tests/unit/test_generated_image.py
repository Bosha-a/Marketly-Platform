"""Unit tests for generated image PNG normalization (T020)."""

from __future__ import annotations

import io
import struct

import pytest
from PIL import Image, PngImagePlugin

from app.images.output import GeneratedImage, normalize_generated
from app.images.sanitize import UnsupportedImageTypeError


def _chunk_types(png_bytes: bytes) -> list[bytes]:
    pos = 8
    types: list[bytes] = []
    while pos + 8 <= len(png_bytes):
        length = struct.unpack(">I", png_bytes[pos : pos + 4])[0]
        ctype = png_bytes[pos + 4 : pos + 8]
        types.append(ctype)
        pos += 12 + length
    return types


@pytest.mark.parametrize("fmt", ["PNG", "JPEG", "WEBP"])
def test_normalizes_png_jpeg_webp_to_clean_png(fmt: str) -> None:
    img = Image.new("RGB", (64, 48), (30, 120, 210))
    buf = io.BytesIO()
    if fmt == "PNG":
        pnginfo = PngImagePlugin.PngInfo()
        pnginfo.add_text("Comment", "secret-prompt-metadata")
        img.save(buf, format="PNG", pnginfo=pnginfo)
    elif fmt == "JPEG":
        exif = Image.Exif()
        exif[0x010E] = "camera-secret"
        img.save(buf, format="JPEG", exif=exif.tobytes())
    else:
        exif = Image.Exif()
        exif[0x010E] = "webp-secret"
        img.save(buf, format="WEBP", exif=exif.tobytes())

    result = normalize_generated(buf.getvalue())
    assert isinstance(result, GeneratedImage)
    assert result.png.startswith(b"\x89PNG\r\n\x1a\n")
    assert (result.width, result.height) == (64, 48)

    types = _chunk_types(result.png)
    assert b"tEXt" not in types
    assert b"zTXt" not in types
    assert b"iTXt" not in types
    assert b"eXIf" not in types

    reopened = Image.open(io.BytesIO(result.png))
    assert reopened.format == "PNG"
    assert reopened.size == (64, 48)
    assert len(reopened.getexif()) == 0


def test_non_image_bytes_raise() -> None:
    with pytest.raises(UnsupportedImageTypeError):
        normalize_generated(b"definitely not an image")


def test_cmyk_jpeg_is_converted_to_rgb_png() -> None:
    buf = io.BytesIO()
    Image.new("CMYK", (32, 24), (0, 255, 255, 0)).save(buf, format="JPEG")

    result = normalize_generated(buf.getvalue())

    assert (result.width, result.height) == (32, 24)
    with Image.open(io.BytesIO(result.png)) as out:
        assert out.format == "PNG"
        assert out.mode == "RGB"
        assert "icc_profile" not in out.info
