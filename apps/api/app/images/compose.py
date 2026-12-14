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
from app.schemas.brand_kits import Platform

Corner = Literal["top_left", "top_right", "bottom_left", "bottom_right"]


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


def compose_for_platform(
    data: bytes,
    *,
    platform: Platform,
    logo: LogoInput | None = None,
) -> GeneratedImage:
    """Decode provider bytes, fit them to the platform size, and encode a clean PNG."""
    image, icc_profile = decode_generated(data)
    fitted = fit_to_platform(image, PLATFORMS[platform].image_size)
    if logo is not None:
        raise NotImplementedError("logo overlay arrives with feature 011 US2")
    return encode_png(fitted, icc_profile)
