"""Keep the Brand Kit migration's trimming rules in step with the Pydantic validators."""

from __future__ import annotations

import re
import sys
from pathlib import Path

from app.schemas.brand_kits import FontSpec

_MIGRATION = (
    Path(__file__).resolve().parents[4]
    / "supabase"
    / "migrations"
    / "20261212002000_brand_kit_rules.sql"
)
_CLASS_RE = re.compile(r"\[(\^?)((?:\\u[0-9a-f]{4}(?:-\\u[0-9a-f]{4})?)+)\]")
_ESC_RE = re.compile(r"\\u([0-9a-f]{4})(?:-\\u([0-9a-f]{4}))?")


def _decode(body: str) -> set[str]:
    chars: set[str] = set()
    for start, end in _ESC_RE.findall(body):
        lo = int(start, 16)
        hi = int(end, 16) if end else lo
        chars.update(chr(c) for c in range(lo, hi + 1))
    return chars


def test_whitespace_classes_match_python_strip() -> None:
    text = _MIGRATION.read_text(encoding="utf-8")
    assert text.isascii(), "write whitespace as \\uXXXX escapes so they survive editors"
    python_ws = {chr(c) for c in range(sys.maxunicode + 1) if chr(c).isspace()}

    classes = _CLASS_RE.findall(text)
    assert len(classes) == 10  # 2 in the label regex, 4 in each family regex
    for _negated, body in classes:
        assert _decode(body) == python_ws


def test_nbsp_only_family_is_rejected_by_python_too() -> None:
    import pytest
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        FontSpec(family="\u00a0\u3000", fallback="serif")
