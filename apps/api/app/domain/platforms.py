"""Platform specifications for social post generation (FR-005, FR-006)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from app.schemas.brand_kits import Platform

AspectRatio = Literal["1:1", "4:5", "1.91:1"]


@dataclass(frozen=True, slots=True)
class PlatformSpec:
    """Platform-specific image size and ratio, caption limits, and hashtag bounds."""

    aspect_ratio: AspectRatio
    image_size: tuple[int, int]
    caption_hard_limit: int
    caption_target: tuple[int, int]
    hashtags_min: int
    hashtags_max: int


PLATFORMS: dict[Platform, PlatformSpec] = {
    Platform.INSTAGRAM: PlatformSpec(
        aspect_ratio="4:5",
        image_size=(1080, 1350),
        caption_hard_limit=2200,
        caption_target=(1, 2200),
        hashtags_min=3,
        hashtags_max=5,
    ),
    Platform.FACEBOOK: PlatformSpec(
        aspect_ratio="1:1",
        image_size=(1080, 1080),
        caption_hard_limit=63206,
        caption_target=(40, 500),
        hashtags_min=0,
        hashtags_max=3,
    ),
    Platform.LINKEDIN: PlatformSpec(
        aspect_ratio="1.91:1",
        image_size=(1200, 627),
        caption_hard_limit=3000,
        caption_target=(1, 3000),
        hashtags_min=0,
        hashtags_max=3,
    ),
}
