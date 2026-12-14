"""Platform image sizing and logo overlay (feature 011; contracts/image-pipeline.md).

Pure functions: no I/O, network or database. The runner fetches any logo bytes and passes them
in. The provider is only ever asked for a size or ratio; logos are composited here, after the
crop, so brand assets never leave the platform (SC-003).
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal, cast

from PIL import Image

from app.domain.platforms import PLATFORMS, AspectRatio
from app.images.output import GeneratedImage, decode_generated, encode_png
from app.images.sanitize import UnsupportedImageTypeError
from app.schemas.brand_kits import Platform

Corner = Literal["top_left", "top_right", "bottom_left", "bottom_right"]

LOGO_WIDTH_FRACTION = 0.15
LOGO_MARGIN_FRACTION = 0.04


class LogoUnavailableError(Exception):
    """The kit's logo bytes could not be decoded; the runner reports brand_kit.logo_missing."""


@dataclass(frozen=True, slots=True)
class SizeRequest:
    """What to ask the image model for: always a ratio, plus exact pixels when supported."""

    aspect_ratio: AspectRatio
    size: tuple[int, int] | None


@dataclass(frozen=True, slots=True)
class LogoInput:
    """Raw logo bytes from the brand kit and the corner to place them in."""

    data: bytes
    position: Corner


def _ratio_value(ratio: str) -> float:
    width, height = (float(part) for part in ratio.split(":"))
    return width / height


def _round_up(value: int, step: int) -> int:
    return math.ceil(value / step) * step


def request_size_for(
    platform: Platform,
    *,
    aspect_ratios: Sequence[str],
    size_step: int | None,
) -> SizeRequest:
    """Pick the size or nearest aspect ratio to request for ``platform`` (FR-002, R2).

    ``aspect_ratios`` and ``size_step`` come from the image model's catalog entry; they're
    passed separately so this module stays independent of the provider layer.
    """
    spec = PLATFORMS[platform]
    if size_step is not None:
        width, height = spec.image_size
        return SizeRequest(
            aspect_ratio=spec.aspect_ratio,
            size=(_round_up(width, size_step), _round_up(height, size_step)),
        )
    if spec.aspect_ratio in aspect_ratios:
        return SizeRequest(aspect_ratio=spec.aspect_ratio, size=None)
    if not aspect_ratios:
        raise ValueError("image model lists no aspect ratios")

    target = _ratio_value(spec.aspect_ratio)
    # Closest on a log scale (so 2× wider and 2× taller count the same); ties go to the wider.
    nearest = min(
        aspect_ratios,
        key=lambda r: (abs(math.log(_ratio_value(r) / target)), -_ratio_value(r)),
    )
    return SizeRequest(aspect_ratio=cast(AspectRatio, nearest), size=None)


def fit_to_platform(image: Image.Image, size: tuple[int, int]) -> Image.Image:
    """Scale ``image`` to cover ``size``, then center-crop to it exactly. Never stretches."""
    target_w, target_h = size
    if image.size == size:
        return image
    scale = max(target_w / image.width, target_h / image.height)
    # Round up so the scaled image always covers the target despite float error.
    scaled_w = max(target_w, math.ceil(image.width * scale))
    scaled_h = max(target_h, math.ceil(image.height * scale))
    scaled = image.resize((scaled_w, scaled_h), Image.Resampling.LANCZOS)
    left = (scaled_w - target_w) // 2
    top = (scaled_h - target_h) // 2
    return scaled.crop((left, top, left + target_w, top + target_h))


def overlay_logo(image: Image.Image, logo: Image.Image, position: Corner) -> Image.Image:
    """Place ``logo`` in a corner of ``image`` (FR-004, FR-005; contracts/image-pipeline.md).

    The logo is 15 % of the image width with its ratio kept, capped so it fits the height;
    it sits 4 % of the width from both edges. Transparent logo pixels leave the image as is.
    Returns an RGBA image the size of ``image``.
    """
    width, height = image.size
    margin = round(LOGO_MARGIN_FRACTION * width)
    logo_w = max(1, round(LOGO_WIDTH_FRACTION * width))
    logo_h = max(1, round(logo_w * logo.height / logo.width))
    max_h = max(1, height - 2 * margin)
    if logo_h > max_h:
        logo_h = max_h
        logo_w = max(1, round(max_h * logo.width / logo.height))

    scaled = logo.convert("RGBA").resize((logo_w, logo_h), Image.Resampling.LANCZOS)
    left = margin if position.endswith("_left") else width - margin - logo_w
    top = margin if position.startswith("top_") else height - margin - logo_h

    base = image.convert("RGBA")
    layer = Image.new("RGBA", base.size, (0, 0, 0, 0))
    layer.paste(scaled, (left, top))
    return Image.alpha_composite(base, layer)


def decode_logo(data: bytes) -> Image.Image:
    """Decode stored logo bytes, or raise ``LogoUnavailableError``."""
    try:
        logo, _ = decode_generated(data)
    except UnsupportedImageTypeError as exc:
        raise LogoUnavailableError("Could not decode the brand kit logo.") from exc
    return logo


def compose_for_platform(
    data: bytes,
    *,
    platform: Platform,
    logo: LogoInput | None = None,
) -> GeneratedImage:
    """Decode provider bytes, fit them to the platform size, overlay any logo, encode PNG.

    The logo is decoded first, so a bad logo fails before any heavy image work. Bad provider
    bytes raise ``UnsupportedImageTypeError``; a bad logo raises ``LogoUnavailableError``.
    """
    logo_image = decode_logo(logo.data) if logo is not None else None
    image, icc_profile = decode_generated(data)
    fitted = fit_to_platform(image, PLATFORMS[platform].image_size)
    if logo is not None and logo_image is not None:
        had_alpha = "A" in fitted.getbands()
        fitted = overlay_logo(fitted, logo_image, logo.position)
        if not had_alpha:
            fitted = fitted.convert("RGB")
    return encode_png(fitted, icc_profile)
