"""Unit tests for platform specifications (T005)."""

from __future__ import annotations

from dataclasses import FrozenInstanceError

import pytest

from app.domain.platforms import PLATFORMS, PlatformSpec
from app.schemas.brand_kits import Platform


def test_platform_specs_match_data_model() -> None:
    assert set(PLATFORMS.keys()) == {Platform.INSTAGRAM, Platform.FACEBOOK, Platform.LINKEDIN}

    ig = PLATFORMS[Platform.INSTAGRAM]
    assert ig == PlatformSpec(
        aspect_ratio="4:5",
        caption_hard_limit=2200,
        caption_target=(1, 2200),
        hashtags_min=3,
        hashtags_max=5,
    )

    fb = PLATFORMS[Platform.FACEBOOK]
    assert fb == PlatformSpec(
        aspect_ratio="1:1",
        caption_hard_limit=63206,
        caption_target=(40, 500),
        hashtags_min=0,
        hashtags_max=3,
    )

    li = PLATFORMS[Platform.LINKEDIN]
    assert li == PlatformSpec(
        aspect_ratio="1.91:1",
        caption_hard_limit=3000,
        caption_target=(1, 3000),
        hashtags_min=0,
        hashtags_max=3,
    )


def test_platform_spec_is_frozen() -> None:
    with pytest.raises(FrozenInstanceError):
        PLATFORMS[Platform.INSTAGRAM].caption_hard_limit = 999  # type: ignore[misc]
