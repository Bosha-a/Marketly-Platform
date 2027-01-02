"""Provider API key normalization, pattern validation, and hint formatting."""

from __future__ import annotations

import re

from pydantic import SecretStr

from app.errors import CREDENTIALS_BAD_FORMAT, ApiError
from app.schemas.credentials import Provider

_PROVIDER_PATTERNS: dict[Provider, re.Pattern[str]] = {
    Provider.OPENAI: re.compile(r"^sk-[A-Za-z0-9_-]{20,}$"),
    # Google AI Studio issues both forms: "AIza..." (older) and "AQ...." (newer).
    Provider.GEMINI: re.compile(r"^(?:AIza[0-9A-Za-z_-]{35}|AQ\.[0-9A-Za-z_-]{20,})$"),
}
_FAKE_PATTERN = re.compile(r"^fake-[a-z0-9-]{8,}$")

_FORMAT_ERROR_MESSAGES: dict[Provider, str] = {
    Provider.OPENAI: "Invalid OpenAI key format. API keys must start with 'sk-'.",
    Provider.GEMINI: "Invalid Gemini key format. API keys must start with 'AIza' or 'AQ.'.",
}


def normalize(key: SecretStr) -> SecretStr:
    """Trim surrounding whitespace from a submitted provider key."""
    return SecretStr(key.get_secret_value().strip())


def check_format(provider: Provider, key: SecretStr, *, allow_fake: bool = False) -> SecretStr:
    """Validate normalized key length and provider prefix pattern without echoing the key."""
    trimmed = normalize(key)
    raw = trimmed.get_secret_value()
    length_ok = 20 <= len(raw) <= 400
    pattern_ok = bool(_PROVIDER_PATTERNS[provider].match(raw)) or (
        allow_fake and bool(_FAKE_PATTERN.match(raw))
    )
    if not (length_ok and pattern_ok):
        raise ApiError(
            status=422,
            code=CREDENTIALS_BAD_FORMAT,
            message=_FORMAT_ERROR_MESSAGES[provider],
            details={"fields": ["api_key"]},
        )
    return trimmed


def key_hint(key: SecretStr) -> str:
    """Return the non-secret ``…last4`` display hint computed from the trimmed key."""
    raw = key.get_secret_value().strip()
    return f"…{raw[-4:]}"
