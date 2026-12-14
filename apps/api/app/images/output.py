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


def normalize_generated(data: bytes) -> GeneratedImage:
    """Decode provider image bytes, strip metadata, and re-encode as PNG."""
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

            out_buf = io.BytesIO()
            save_kwargs: dict[str, Any] = {"format": "PNG", "optimize": True}
            if isinstance(icc_profile, bytes) and icc_profile:
                save_kwargs["icc_profile"] = icc_profile
            prepared.save(out_buf, **save_kwargs)
            encoded = out_buf.getvalue()
    except UnsupportedImageTypeError:
        raise
    except (
        Image.DecompressionBombError,
        UnidentifiedImageError,
        OSError,
        SyntaxError,
        EOFError,
        ValueError,
    ) as exc:
        raise UnsupportedImageTypeError("Could not decode generated image.") from exc

    return GeneratedImage(png=encoded, width=out_w, height=out_h)
