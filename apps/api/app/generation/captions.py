"""Caption JSON parsing and platform length fitting (R7, R8)."""

from __future__ import annotations

import json
import logging
import re
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from app.domain.platforms import PlatformSpec
from app.errors import PROVIDER_BAD_RESPONSE
from app.providers.errors import ProviderError

logger = logging.getLogger(__name__)

_FENCE_RE = re.compile(r"^```(?:json)?\s*\n(.*?)\n```\s*$", re.DOTALL | re.IGNORECASE)
_HASHTAG_STRIP_RE = re.compile(r"[\s#]+")
_MARK_CATEGORIES = frozenset({"Mn", "Mc", "Me"})


@dataclass(frozen=True, slots=True)
class ParsedCaption:
    """Structured caption and hashtag list parsed from provider output."""

    caption: str
    hashtags: list[str]


def _unwrap_fence(raw: str) -> str:
    stripped = raw.strip()
    if stripped.startswith("```"):
        match = _FENCE_RE.fullmatch(stripped)
        if not match:
            raise ProviderError(PROVIDER_BAD_RESPONSE, detail="malformed markdown JSON fence")
        return match.group(1).strip()
    return stripped


def parse_caption(raw: str) -> ParsedCaption:
    """Parse provider caption JSON (bare or fenced) or raise ``provider.bad_response``."""
    if not isinstance(raw, str) or not raw.strip():
        raise ProviderError(PROVIDER_BAD_RESPONSE, detail="empty caption response")

    candidate = _unwrap_fence(raw)
    try:
        parsed: Any = json.loads(candidate)
    except json.JSONDecodeError as exc:
        raise ProviderError(PROVIDER_BAD_RESPONSE, detail="invalid caption JSON") from exc

    if not isinstance(parsed, dict):
        raise ProviderError(PROVIDER_BAD_RESPONSE, detail="caption JSON root must be an object")

    caption = parsed.get("caption")
    if not isinstance(caption, str) or not caption.strip():
        raise ProviderError(
            PROVIDER_BAD_RESPONSE, detail="caption field must be a non-empty string"
        )

    raw_hashtags = parsed.get("hashtags")
    if raw_hashtags is None:
        hashtags: list[str] = []
    elif isinstance(raw_hashtags, list) and all(isinstance(item, str) for item in raw_hashtags):
        hashtags = list(raw_hashtags)
    else:
        raise ProviderError(
            PROVIDER_BAD_RESPONSE, detail="hashtags field must be a list of strings"
        )

    if not all(_is_valid_unicode(text) for text in (caption, *hashtags)):
        raise ProviderError(PROVIDER_BAD_RESPONSE, detail="caption contains invalid unicode")

    return ParsedCaption(caption=caption, hashtags=hashtags)


def _is_valid_unicode(text: str) -> bool:
    try:
        text.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


def utf16_len(text: str) -> int:
    """Return the length of ``text`` in UTF-16 code units."""
    return len(text.encode("utf-16-le")) // 2


def hashtag_suffix(hashtags: Sequence[str]) -> str:
    """Return the text hashtags add after a caption when the post is copied."""
    return f"\n\n{' '.join(hashtags)}" if hashtags else ""


def _normalize_hashtags(raw_tags: list[str], max_count: int) -> list[str]:
    result: list[str] = []
    seen: set[str] = set()
    for raw in raw_tags:
        cleaned = _HASHTAG_STRIP_RE.sub("", raw)
        if not cleaned:
            continue
        tag = f"#{cleaned}"
        lowered = tag.lower()
        if lowered in seen:
            continue
        seen.add(lowered)
        result.append(tag)
        if len(result) >= max_count:
            break
    return result


def _is_cluster_extender(ch: str) -> bool:
    cp = ord(ch)
    return (
        unicodedata.combining(ch) != 0
        or unicodedata.category(ch) in _MARK_CATEGORIES
        or cp == 0x200D
        or (0xFE00 <= cp <= 0xFE0F)
        or (0xE0100 <= cp <= 0xE01EF)
        or (0x1F3FB <= cp <= 0x1F3FF)
    )


def _is_regional_indicator(ch: str) -> bool:
    cp = ord(ch)
    return 0x1F1E6 <= cp <= 0x1F1FF


def _max_prefix_index(text: str, budget_utf16: int) -> int:
    used = 0
    for idx, ch in enumerate(text):
        units = 2 if ord(ch) > 0xFFFF else 1
        if used + units > budget_utf16:
            return idx
        used += units
    return len(text)


def _safe_cut_index(text: str, max_idx: int) -> int:
    ws_floor = max(0, max_idx - max(1, max_idx // 5))
    for j in range(max_idx - 1, ws_floor - 1, -1):
        if text[j].isspace() and text[:j].strip():
            cut = len(text[:j].rstrip())
            if cut > 0:
                return _adjust_cluster_boundary(text, cut)

    return _adjust_cluster_boundary(text, max_idx)


def _adjust_cluster_boundary(text: str, cut_idx: int) -> int:
    while cut_idx > 0:
        prev = text[cut_idx - 1]
        nxt = text[cut_idx] if cut_idx < len(text) else ""
        if prev == "\u200d":
            cut_idx -= 1
            continue
        if nxt and _is_cluster_extender(nxt):
            cut_idx -= 1
            continue
        if _is_regional_indicator(prev) and nxt and _is_regional_indicator(nxt):
            ri_count = 0
            k = cut_idx - 1
            while k >= 0 and _is_regional_indicator(text[k]):
                ri_count += 1
                k -= 1
            if ri_count % 2 == 1:
                cut_idx -= 1
                continue
        break
    return cut_idx


def fit_caption(
    parsed: ParsedCaption,
    spec: PlatformSpec,
    include_hashtags: bool,
) -> ParsedCaption:
    """Normalize hashtags and truncate caption to fit ``spec.caption_hard_limit`` in UTF-16."""
    hashtags = _normalize_hashtags(parsed.hashtags, spec.hashtags_max) if include_hashtags else []
    if include_hashtags and len(hashtags) < spec.hashtags_min:
        logger.warning(
            "hashtags_below_min min=%d actual=%d",
            spec.hashtags_min,
            len(hashtags),
        )

    while True:
        suffix = hashtag_suffix(hashtags)
        if utf16_len(parsed.caption + suffix) <= spec.caption_hard_limit:
            return ParsedCaption(caption=parsed.caption, hashtags=hashtags)
        budget = spec.caption_hard_limit - utf16_len(suffix) - 1
        if budget > 0 or not hashtags:
            break
        # Tags alone leave no room for any caption text: drop the last tag and retry.
        hashtags.pop()

    if budget <= 0:
        return ParsedCaption(caption="…", hashtags=[])

    max_idx = _max_prefix_index(parsed.caption, budget)
    cut_idx = _safe_cut_index(parsed.caption, max_idx)
    head = parsed.caption[:cut_idx].rstrip()
    return ParsedCaption(caption=f"{head}…", hashtags=hashtags)
