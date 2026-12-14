"""Unit tests for utf16_len and fit_caption (T031)."""

from __future__ import annotations

import logging
import random
import re
import unicodedata

import pytest

from app.domain.platforms import PLATFORMS, PlatformSpec
from app.errors import PROVIDER_BAD_RESPONSE
from app.generation.captions import ParsedCaption, fit_caption, parse_caption, utf16_len
from app.providers.errors import ProviderError
from app.schemas.brand_kits import Platform

_TAG_RE = re.compile(r"^#[^\s#]+$")


def _combined(out: ParsedCaption) -> str:
    if out.hashtags:
        return f"{out.caption}\n\n{' '.join(out.hashtags)}"
    return out.caption


def _assert_postconditions(
    original: ParsedCaption,
    out: ParsedCaption,
    spec: PlatformSpec,
    include_hashtags: bool,
) -> None:
    combined = _combined(out)
    assert utf16_len(combined) <= spec.caption_hard_limit
    assert len(out.hashtags) <= spec.hashtags_max
    assert len({tag.lower() for tag in out.hashtags}) == len(out.hashtags)
    for tag in out.hashtags:
        assert _TAG_RE.fullmatch(tag), f"invalid tag {tag!r}"
    if not include_hashtags:
        assert out.hashtags == []

    # Postcondition 3: unchanged when input already fits
    orig_combined = (
        f"{original.caption}\n\n{' '.join(out.hashtags)}" if out.hashtags else original.caption
    )
    if utf16_len(orig_combined) <= spec.caption_hard_limit:
        assert out.caption == original.caption
    else:
        assert out.caption.endswith("…")

    # Postcondition 4: valid UTF-8, no lone surrogates, no split cluster or dangling combining mark
    encoded = out.caption.encode("utf-8")
    assert encoded.decode("utf-8") == out.caption
    if out.caption.endswith("…"):
        head = out.caption[:-1]
        assert original.caption.startswith(head)
        if head:
            assert head[-1] != "\u200d"
            assert not head[-1].isspace()
        remainder = original.caption[len(head) :]
        if remainder:
            nxt = remainder[0]
            assert unicodedata.combining(nxt) == 0
            assert nxt != "\u200d"
            assert not (0xFE00 <= ord(nxt) <= 0xFE0F)
            assert not (0x1F3FB <= ord(nxt) <= 0x1F3FF)


def test_utf16_len_counts_bmp_and_supplementary() -> None:
    assert utf16_len("abc") == 3
    assert utf16_len("مرحبا") == 5
    assert utf16_len("🚀") == 2
    assert utf16_len("👩‍🔬") == 5  # U+1F469 (2) + U+200D (1) + U+1F52C (2)


def test_fit_caption_table_cases(caplog: pytest.LogCaptureFixture) -> None:
    ig = PLATFORMS[Platform.INSTAGRAM]
    li = PLATFORMS[Platform.LINKEDIN]
    fb = PLATFORMS[Platform.FACEBOOK]

    # Fits unchanged
    short = ParsedCaption("Short crisp launch copy.", ["#Coffee", "coffee", " #Roast  Bean ", "#"])
    out_short = fit_caption(short, ig, True)
    assert out_short.caption == short.caption
    assert out_short.hashtags == ["#Coffee", "#RoastBean"]

    # Word-boundary cut with ellipsis
    long_words = ParsedCaption("word " * 600, [f"#tag{i}" for i in range(8)])
    out_long = fit_caption(long_words, ig, True)
    assert len(out_long.hashtags) == 5
    assert utf16_len(_combined(out_long)) <= 2200
    assert out_long.caption.endswith("…")
    assert not out_long.caption[:-1].endswith("wor")  # cut at word boundary

    # Hashtags off stores empty list
    out_no_tags = fit_caption(short, ig, False)
    assert out_no_tags.hashtags == []
    assert out_no_tags.caption == short.caption

    # Arabic fitting
    arabic = ParsedCaption(("قهوة " * 600).strip(), ["#قهوة", "#صباح", "#تذوق", "#مذاق"])
    out_ar = fit_caption(arabic, ig, True)
    assert utf16_len(_combined(out_ar)) <= 2200
    assert out_ar.caption.endswith("…")

    # Emoji with ZWJ never split mid-cluster
    zwj = ParsedCaption("👩‍🔬" * 500, ["#science", "#lab", "#ai"])
    out_zwj = fit_caption(zwj, ig, True)
    assert utf16_len(_combined(out_zwj)) <= 2200
    assert out_zwj.caption.endswith("…")
    body_before_ellipsis = out_zwj.caption[:-1]
    assert body_before_ellipsis.replace("👩‍🔬", "") == ""

    # Combining accents never left dangling
    combining = ParsedCaption("e\u0301" * 2300, [])
    out_comb = fit_caption(combining, ig, False)
    assert utf16_len(out_comb.caption) <= 2200
    assert out_comb.caption.endswith("…")
    assert out_comb.caption[:-1].endswith("\u0301")

    # CJK with no spaces
    cjk = ParsedCaption("新発売" * 1000, ["#新発売", "#日本", "#限定"])
    out_cjk = fit_caption(cjk, li, True)
    assert utf16_len(_combined(out_cjk)) <= 3000
    assert out_cjk.caption.endswith("…")

    # Facebook hard limit 63,206
    fb_over = ParsedCaption("x" * 64_000, ["#one", "#two", "#three", "#four"])
    out_fb = fit_caption(fb_over, fb, True)
    assert len(out_fb.hashtags) == 3
    assert utf16_len(_combined(out_fb)) <= 63_206

    # hashtags_below_min logged without inventing tags
    with caplog.at_level(logging.WARNING, logger="app.generation.captions"):
        out_few = fit_caption(ParsedCaption("Valid caption", ["#onlyone"]), ig, True)
    assert out_few.hashtags == ["#onlyone"]
    assert "hashtags_below_min" in caplog.text


def test_fit_caption_random_sweep() -> None:
    rng = random.Random(20261213)
    alphabet = [
        "a",
        "b",
        " ",
        " ",
        "قهوة",
        "م",
        "新",
        "漢",
        "e\u0301",
        "a\u0308",
        "🚀",
        "👩‍🔬",
        "👍🏽",
        "\n",
    ]
    platforms = list(PLATFORMS.values())

    for _ in range(2000):
        spec = rng.choice(platforms)
        include_hashtags = rng.choice([True, False])
        length = rng.randint(1, 3400)
        caption = "".join(rng.choice(alphabet) for _ in range(length))
        if not caption.strip():
            caption = "fallback " + caption
        raw_tags = [
            rng.choice(["#tag", "tag ", "##Double", " #a b ", "🚀", "عربي", ""]) + str(i)
            for i in range(rng.randint(0, 8))
        ]
        parsed = ParsedCaption(caption=caption, hashtags=raw_tags)
        out = fit_caption(parsed, spec, include_hashtags)
        _assert_postconditions(parsed, out, spec, include_hashtags)


def test_oversized_hashtag_dropped_and_fitting_caption_kept_unchanged() -> None:
    ig = PLATFORMS[Platform.INSTAGRAM]
    giant = "#" + "x" * 2300
    parsed = ParsedCaption("Short launch copy that fits.", ["#coffee", giant])
    out = fit_caption(parsed, ig, True)
    assert out.caption == parsed.caption
    assert out.hashtags == ["#coffee"]

    alone = fit_caption(ParsedCaption("Only caption.", [giant]), ig, True)
    assert alone.caption == "Only caption."
    assert alone.hashtags == []


def test_spacing_marks_never_split_from_base() -> None:
    ig = PLATFORMS[Platform.INSTAGRAM]
    exact = ParsedCaption("कि" * 1100, [])
    assert fit_caption(exact, ig, False).caption == exact.caption

    over = fit_caption(ParsedCaption("कि" * 1200, []), ig, False)
    assert utf16_len(over.caption) <= 2200
    assert over.caption.endswith("…")
    assert over.caption[:-1].replace("कि", "") == ""


@pytest.mark.parametrize(
    "raw",
    [
        '{"caption": "bad \\ud800 text", "hashtags": []}',
        '{"caption": "fine", "hashtags": ["#ok", "#\\udc00"]}',
    ],
)
def test_parse_caption_rejects_unpaired_surrogates(raw: str) -> None:
    with pytest.raises(ProviderError) as exc_info:
        parse_caption(raw)
    assert exc_info.value.code == PROVIDER_BAD_RESPONSE
