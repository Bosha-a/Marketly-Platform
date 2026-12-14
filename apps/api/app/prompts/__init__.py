"""Versioned prompt template loader (FR-004, research R5)."""

from __future__ import annotations

from functools import lru_cache
from importlib import resources

PROMPT_VERSION = "v1"


@lru_cache(maxsize=16)
def load_template(platform: str, version: str = PROMPT_VERSION) -> str:
    """Load and cache a versioned Markdown prompt template for ``platform``."""
    filename = f"{platform}.{version}.md"
    return resources.files("app.prompts").joinpath(filename).read_text(encoding="utf-8")
