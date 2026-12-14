"""Generated image PNG normalization and pipeline hook (R10)."""

from __future__ import annotations

import io
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from PIL import Image, ImageOps, UnidentifiedImageError

from app.images.sanitize import (
    _KEPT_INFO_KEYS,
    MAX_LOGO_DIMENSION,
    UnsupportedImageTypeError,
    _prepare_mode,
    _sniff_format,
)


@dataclass(frozen=True, slots=True)
class GeneratedImage:
    """Normalized generated image encoded as clean PNG bytes with pixel dimensions."""

    png: bytes
    width: int
    height: int


ImagePipeline = Callable[[bytes], GeneratedImage]

_DECODE_ERRORS = (
    Image.DecompressionBombError,
    UnidentifiedImageError,
    OSError,
    SyntaxError,
    EOFError,
    ValueError,
)


def decode_generated(data: bytes) -> tuple[Image.Image, bytes | None]:
    """Decode provider image bytes into a metadata-free RGB/RGBA/L image and its ICC profile.

    The image is fully loaded and detached from ``data``. Bad or oversized input raises
    ``UnsupportedImageTypeError``.
    """
    if not data:
        raise UnsupportedImageTypeError("Generated image payload is empty.")

    sniffed = _sniff_format(data)
    try:
        with Image.open(io.BytesIO(data), formats=[sniffed]) as opened:
            width, height = opened.size
            if width <= 0 or height <= 0:
                raise UnsupportedImageTypeError("Generated image has invalid dimensions.")
            if width > MAX_LOGO_DIMENSION or height > MAX_LOGO_DIMENSION:
                raise UnsupportedImageTypeError("Generated image dimensions exceed maximum.")

            opened.seek(0)
            opened.load()

            transposed = ImageOps.exif_transpose(opened)
            out_w, out_h = transposed.size
            if out_w <= 0 or out_h <= 0:
                raise UnsupportedImageTypeError("Generated image has invalid dimensions.")

            icc_profile = opened.info.get("icc_profile") or transposed.info.get("icc_profile")
            prepared = _prepare_mode(transposed, sniffed)
            if prepared.mode == "CMYK":
                # PNG cannot store CMYK; the CMYK ICC profile no longer applies after conversion.
                prepared = prepared.convert("RGB")
                icc_profile = None
            prepared.info = {k: v for k, v in prepared.info.items() if k in _KEPT_INFO_KEYS}
            prepared.load()
    except UnsupportedImageTypeError:
        raise
    except _DECODE_ERRORS as exc:
        raise UnsupportedImageTypeError("Could not decode generated image.") from exc

    icc = icc_profile if isinstance(icc_profile, bytes) and icc_profile else None
    return prepared, icc


def encode_png(image: Image.Image, icc_profile: bytes | None = None) -> GeneratedImage:
    """Encode ``image`` as PNG, keeping only its ICC profile."""
    out_buf = io.BytesIO()
    save_kwargs: dict[str, Any] = {"format": "PNG", "optimize": True}
    if icc_profile:
        save_kwargs["icc_profile"] = icc_profile
    image.save(out_buf, **save_kwargs)
    return GeneratedImage(png=out_buf.getvalue(), width=image.width, height=image.height)


def normalize_generated(data: bytes) -> GeneratedImage:
    """Decode provider image bytes, strip metadata, and re-encode as PNG."""
    image, icc_profile = decode_generated(data)
    return encode_png(image, icc_profile)
