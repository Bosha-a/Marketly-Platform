"""Unit tests for platform image sizing (feature 011, US1; contracts/image-pipeline.md)."""

from __future__ import annotations

import io
import statistics
import time

import pytest
from PIL import Image

from app.domain.platforms import PLATFORMS
from app.images.compose import (
    Corner,
    LogoInput,
    LogoUnavailableError,
    SizeRequest,
    compose_for_platform,
    fit_to_platform,
    overlay_logo,
    request_size_for,
)
from app.schemas.brand_kits import Platform

_ALL_RATIOS = ("1:1", "4:5", "1.91:1")


def _request(
    platform: Platform,
    *,
    aspect_ratios: tuple[str, ...] = _ALL_RATIOS,
    size_step: int | None = None,
) -> SizeRequest:
    return request_size_for(platform, aspect_ratios=aspect_ratios, size_step=size_step)


def _png(width: int, height: int, color: tuple[int, int, int] = (34, 136, 238)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (width, height), color).save(buf, format="PNG")
    return buf.getvalue()


def _checkerboard(width: int, height: int, cell: int) -> Image.Image:
    img = Image.new("RGB", (width, height), (255, 255, 255))
    px = img.load()
    assert px is not None
    for y in range(height):
        for x in range(width):
            if ((x // cell) + (y // cell)) % 2 == 0:
                px[x, y] = (0, 0, 0)
    return img


# --- request_size_for (FR-002) ---------------------------------------------------------------


@pytest.mark.parametrize(
    ("platform", "expected"),
    [
        (Platform.INSTAGRAM, SizeRequest(aspect_ratio="4:5", size=(1088, 1360))),
        (Platform.FACEBOOK, SizeRequest(aspect_ratio="1:1", size=(1088, 1088))),
        (Platform.LINKEDIN, SizeRequest(aspect_ratio="1.91:1", size=(1200, 640))),
    ],
)
def test_request_size_rounds_each_side_up_to_size_step(
    platform: Platform, expected: SizeRequest
) -> None:
    assert _request(platform, size_step=16) == expected


@pytest.mark.parametrize("platform", list(Platform))
def test_ratio_only_model_gets_the_platform_ratio(platform: Platform) -> None:
    result = _request(platform)
    assert result == SizeRequest(aspect_ratio=PLATFORMS[platform].aspect_ratio, size=None)


def test_ratio_only_model_gets_the_nearest_listed_ratio() -> None:
    assert _request(Platform.INSTAGRAM, aspect_ratios=("1:1",)) == SizeRequest("1:1", None)

    no_portrait = ("1:1", "1.91:1")
    # 4:5 (0.8) is closer to 1:1 than to 1.91:1 on a log scale.
    assert _request(Platform.INSTAGRAM, aspect_ratios=no_portrait) == SizeRequest("1:1", None)
    assert _request(Platform.LINKEDIN, aspect_ratios=no_portrait) == SizeRequest("1.91:1", None)


def test_size_step_one_asks_for_the_exact_platform_size() -> None:
    result = _request(Platform.LINKEDIN, size_step=1)
    assert result == SizeRequest(aspect_ratio="1.91:1", size=(1200, 627))


# --- fit_to_platform (FR-001, edge cases) -----------------------------------------------------


@pytest.mark.parametrize("platform", list(Platform))
@pytest.mark.parametrize("source", [(1024, 1024), (1536, 1024), (1088, 1360), (400, 300)])
def test_fit_produces_the_exact_platform_size(platform: Platform, source: tuple[int, int]) -> None:
    target = PLATFORMS[platform].image_size
    out = fit_to_platform(Image.new("RGB", source, (10, 20, 30)), target)
    assert out.size == target


def test_fit_never_stretches() -> None:
    # Square cells must stay square after a non-uniform crop (1024² → 1080 × 1350 scales 1.318×).
    src = _checkerboard(1024, 1024, cell=64)
    out = fit_to_platform(src, (1080, 1350))
    px = out.load()
    assert px is not None
    scale = 1350 / 1024  # cover scale: the taller side decides
    cell = 64 * scale
    # Walk one row and one column through the middle; run lengths must match within 2 px.
    mid_y, mid_x = out.height // 2, out.width // 2

    def _runs(values: list[int]) -> list[int]:
        runs, count = [], 1
        for prev, cur in zip(values, values[1:], strict=False):
            if (prev < 128) == (cur < 128):
                count += 1
            else:
                runs.append(count)
                count = 1
        return runs[1:]  # drop the first, possibly partial, run

    row = [px[x, mid_y][0] for x in range(out.width)]
    col = [px[mid_x, y][0] for y in range(out.height)]
    for run in _runs(row) + _runs(col):
        assert abs(run - cell) <= 2


def test_fit_crops_from_the_center() -> None:
    # Left half red, right half blue, wide source: a centered crop keeps both colors equally.
    src = Image.new("RGB", (2000, 1000), (255, 0, 0))
    src.paste((0, 0, 255), (1000, 0, 2000, 1000))
    out = fit_to_platform(src, (1080, 1080))
    left = out.getpixel((10, 540))
    right = out.getpixel((1069, 540))
    assert isinstance(left, tuple) and isinstance(right, tuple)
    assert left[0] > 200 and left[2] < 50
    assert right[2] > 200 and right[0] < 50


# --- compose_for_platform --------------------------------------------------------------------


@pytest.mark.parametrize("platform", list(Platform))
def test_compose_returns_png_at_the_platform_size(platform: Platform) -> None:
    result = compose_for_platform(_png(1024, 1024), platform=platform, logo=None)
    assert (result.width, result.height) == PLATFORMS[platform].image_size
    with Image.open(io.BytesIO(result.png)) as decoded:
        assert decoded.format == "PNG"
        assert decoded.size == PLATFORMS[platform].image_size


def test_compose_is_fast_enough() -> None:
    data = _png(1536, 1024)
    durations = []
    for _ in range(5):
        start = time.perf_counter()
        compose_for_platform(data, platform=Platform.FACEBOOK, logo=None)
        durations.append(time.perf_counter() - start)
    assert statistics.median(durations) < 0.3


# --- overlay_logo (FR-004, FR-005; GEN-AC10) -------------------------------------------------

RED = (255, 0, 0, 255)
WHITE = (255, 255, 255, 255)


def _white(width: int, height: int) -> Image.Image:
    return Image.new("RGBA", (width, height), WHITE)


def _logo_png(width: int, height: int, color: tuple[int, int, int, int] = RED) -> bytes:
    buf = io.BytesIO()
    Image.new("RGBA", (width, height), color).save(buf, format="PNG")
    return buf.getvalue()


def test_overlay_pinned_example_bottom_right() -> None:
    out = overlay_logo(_white(1080, 1350), Image.new("RGBA", (100, 100), RED), "bottom_right")
    # Logo 162 × 162 (15 % of 1080) at x 875..1036, y 1145..1306 (margin 43 = 4 % of 1080).
    assert out.getpixel((1032, 1302)) == RED
    assert out.getpixel((875, 1145)) == RED
    assert out.getpixel((874, 1145)) == WHITE
    assert out.getpixel((1037, 1306)) == WHITE
    assert out.getpixel((5, 5)) == WHITE
    assert out.getpixel((1079, 1349)) == WHITE


@pytest.mark.parametrize(
    ("position", "inside", "outside"),
    [
        ("top_left", (47, 47), (1032, 1302)),
        ("top_right", (1032, 47), (47, 1302)),
        ("bottom_left", (47, 1302), (1032, 47)),
    ],
)
def test_overlay_other_corners_mirror_the_pinned_example(
    position: Corner, inside: tuple[int, int], outside: tuple[int, int]
) -> None:
    out = overlay_logo(_white(1080, 1350), Image.new("RGBA", (100, 100), RED), position)
    assert out.getpixel(inside) == RED
    assert out.getpixel(outside) == WHITE


def test_overlay_keeps_the_background_under_transparent_pixels() -> None:
    logo = Image.new("RGBA", (100, 100), (0, 0, 0, 0))
    logo.paste(RED, (0, 0, 50, 100))  # left half opaque red, right half fully transparent
    out = overlay_logo(_white(1080, 1080), logo, "top_left")
    # Logo is 162 px wide at x 43..204; its right half sits on untouched white.
    assert out.getpixel((60, 100)) == RED
    assert out.getpixel((190, 100)) == WHITE


def test_overlay_wide_logo_is_sized_by_width() -> None:
    out = overlay_logo(_white(1080, 1080), Image.new("RGBA", (400, 100), RED), "top_left")
    # 162 × 41 (round(162 / 4) = 40.5 → 41 or 40): red at the bottom row's middle, white below.
    assert out.getpixel((43 + 80, 43 + 39)) == RED
    assert out.getpixel((43 + 80, 43 + 42)) == WHITE
    assert out.getpixel((43 + 161, 43 + 10)) == RED
    assert out.getpixel((43 + 162, 43 + 10)) == WHITE


def test_overlay_very_tall_logo_is_capped_to_the_image_height() -> None:
    # On a 1200 × 627 LinkedIn image a 1:10 logo at 180 px wide would be 1800 px tall.
    out = overlay_logo(_white(1200, 627), Image.new("RGBA", (10, 100), RED), "top_left")
    margin = round(0.04 * 1200)  # 48
    max_h = 627 - 2 * margin  # 531
    assert out.getpixel((margin, margin + max_h - 1)) == RED
    assert out.getpixel((margin, margin + max_h)) == WHITE
    assert out.size == (1200, 627)


def test_compose_overlays_after_the_crop() -> None:
    result = compose_for_platform(
        _png(1024, 1024, (255, 255, 255)),
        platform=Platform.INSTAGRAM,
        logo=LogoInput(data=_logo_png(200, 200), position="bottom_right"),
    )
    assert (result.width, result.height) == (1080, 1350)
    with Image.open(io.BytesIO(result.png)) as decoded:
        rgb = decoded.convert("RGB")
        assert rgb.getpixel((1032, 1302)) == (255, 0, 0)
        assert rgb.getpixel((5, 5)) == (255, 255, 255)


@pytest.mark.parametrize("bad", [b"", b"not an image", b"\x89PNG\r\n\x1a\n" + b"\x00" * 20])
def test_compose_raises_logo_unavailable_for_undecodable_logo(bad: bytes) -> None:
    with pytest.raises(LogoUnavailableError):
        compose_for_platform(
            _png(1024, 1024),
            platform=Platform.FACEBOOK,
            logo=LogoInput(data=bad, position="top_left"),
        )


def test_compose_with_logo_is_fast_enough() -> None:
    data = _png(1536, 1024)
    logo = LogoInput(data=_logo_png(512, 512), position="bottom_right")
    durations = []
    for _ in range(5):
        start = time.perf_counter()
        compose_for_platform(data, platform=Platform.INSTAGRAM, logo=logo)
        durations.append(time.perf_counter() - start)
    assert statistics.median(durations) < 0.3
