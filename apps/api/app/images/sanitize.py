"""Pure synchronous image sniffing, bomb checks, metadata stripping, and re-encoding (R2-R4)."""

from __future__ import annotations

import io
from dataclasses import dataclass
from typing import Any, Literal

from PIL import Image, ImageOps, UnidentifiedImageError

MAX_LOGO_BYTES = 5 * 1024 * 1024
MAX_LOGO_DIMENSION = 4096
MAX_LOGO_PIXELS = MAX_LOGO_DIMENSION * MAX_LOGO_DIMENSION

ImageFormat = Literal["png", "jpeg", "webp"]

# Pillow raises DecompressionBombError while *opening* anything over twice this many pixels, and
# only warns between 1x and 2x. A warning can only happen when one side is over 4096, which the
# explicit dimension check refuses before load(), so no warnings filter is needed. (Changing the
# filters with warnings.catch_warnings() is not thread-safe, and sanitize runs in worker
# threads.) Set once at import: it is process-wide, and feature 011 inherits the same cap.
Image.MAX_IMAGE_PIXELS = MAX_LOGO_PIXELS


class ImageTooLargeError(Exception):
    """Raised when an image exceeds the 5 MB or 4096 x 4096 px limits."""


class UnsupportedImageTypeError(Exception):
    """Raised when bytes are not a valid, decodable PNG, JPEG, or WebP image."""


@dataclass(frozen=True, slots=True)
class SanitizedImage:
    """Re-encoded image payload stripped of EXIF, XMP, and text metadata."""

    data: bytes
    format: ImageFormat
    mime_type: str
    ext: str
    width: int
    height: int


# ``transparency`` carries a PNG tRNS colour key for RGB/L images; everything else in ``info``
# (comments, text, EXIF, XMP, DPI...) is dropped before encoding.
_KEPT_INFO_KEYS = frozenset({"transparency"})

_FORMAT_META: dict[Literal["PNG", "JPEG", "WEBP"], tuple[ImageFormat, str, str]] = {
    "PNG": ("png", "image/png", "png"),
    "JPEG": ("jpeg", "image/jpeg", "jpg"),
    "WEBP": ("webp", "image/webp", "webp"),
}


def _sniff_format(data: bytes) -> Literal["PNG", "JPEG", "WEBP"]:
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "PNG"
    if data.startswith(b"\xff\xd8\xff"):
        return "JPEG"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "WEBP"
    raise UnsupportedImageTypeError("Logo must be a PNG, JPEG, or WebP image.")


def sanitize(data: bytes) -> SanitizedImage:
    """Validate, strip metadata, preserve transparency, and re-encode a logo image."""
    if len(data) > MAX_LOGO_BYTES:
        raise ImageTooLargeError("Logo file is too large. Maximum size is 5 MB.")

    sniffed = _sniff_format(data)
    fmt_name, mime_type, ext = _FORMAT_META[sniffed]

    try:
        with Image.open(io.BytesIO(data), formats=[sniffed]) as opened:
            width, height = opened.size
            if width <= 0 or height <= 0:
                raise UnsupportedImageTypeError("Image has invalid dimensions.")
            if width > MAX_LOGO_DIMENSION or height > MAX_LOGO_DIMENSION:
                raise ImageTooLargeError(
                    "Logo dimensions are too large. Maximum size is 4096 x 4096 pixels."
                )

            opened.seek(0)
            opened.load()

            transposed = ImageOps.exif_transpose(opened)
            out_w, out_h = transposed.size
            if out_w <= 0 or out_h <= 0:
                raise UnsupportedImageTypeError("Image has invalid dimensions.")
            if out_w > MAX_LOGO_DIMENSION or out_h > MAX_LOGO_DIMENSION:
                raise ImageTooLargeError(
                    "Logo dimensions are too large. Maximum size is 4096 x 4096 pixels."
                )

            icc_profile = opened.info.get("icc_profile") or transposed.info.get("icc_profile")
            prepared = _prepare_mode(transposed, sniffed)
            # Encoders read some metadata from ``info`` (JPEG writes ``comment`` back as a COM
            # segment). Keep only what rendering needs; ICC is passed explicitly below.
            prepared.info = {k: v for k, v in prepared.info.items() if k in _KEPT_INFO_KEYS}

            out_buf = io.BytesIO()
            save_kwargs: dict[str, Any] = {}
            if sniffed == "PNG":
                save_kwargs = {"format": "PNG", "optimize": True}
            elif sniffed == "JPEG":
                save_kwargs = {"format": "JPEG", "quality": 90}
            else:
                save_kwargs = {"format": "WEBP", "quality": 90, "save_all": False}

            if isinstance(icc_profile, bytes) and icc_profile:
                save_kwargs["icc_profile"] = icc_profile

            prepared.save(out_buf, **save_kwargs)
            encoded = out_buf.getvalue()
    except Image.DecompressionBombError as exc:
        raise ImageTooLargeError(
            "Logo dimensions are too large. Maximum size is 4096 x 4096 pixels."
        ) from exc
    except (ImageTooLargeError, UnsupportedImageTypeError):
        raise
    except (UnidentifiedImageError, OSError, SyntaxError, EOFError, ValueError) as exc:
        raise UnsupportedImageTypeError("Could not decode image as PNG, JPEG, or WebP.") from exc

    if len(encoded) > MAX_LOGO_BYTES:
        raise ImageTooLargeError("Logo file is too large. Maximum size is 5 MB.")

    return SanitizedImage(
        data=encoded,
        format=fmt_name,
        mime_type=mime_type,
        ext=ext,
        width=out_w,
        height=out_h,
    )


def _prepare_mode(image: Image.Image, sniffed: Literal["PNG", "JPEG", "WEBP"]) -> Image.Image:
    if image.mode == "P":
        if "transparency" in image.info:
            return image.convert("RGBA")
        return image.convert("RGB")
    if sniffed == "JPEG" and image.mode not in ("RGB", "L", "CMYK"):
        return image.convert("RGB")
    return image
