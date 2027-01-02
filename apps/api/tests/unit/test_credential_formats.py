"""Unit tests for provider key normalization, format validation, and hints (T010)."""

from __future__ import annotations

import pytest
from pydantic import SecretStr

from app.errors import ApiError
from app.schemas.credentials import Provider
from app.services.credentials.formats import check_format, key_hint, normalize


def _openai_key(prefix: str = "sk-", suffix: str = "ABCDEFGHIJKLMNOPQRST") -> str:
    return prefix + suffix


def _gemini_key() -> str:
    return "AIza" + "SyA" + ("1234567890" * 3) + "ab"


def test_normalize_trims_surrounding_whitespace() -> None:
    raw = "  \t " + _openai_key() + " \n "
    trimmed = normalize(SecretStr(raw))
    assert trimmed.get_secret_value() == _openai_key()


@pytest.mark.parametrize(
    ("provider", "candidate"),
    [
        (Provider.OPENAI, _openai_key("sk-", "0123456789abcdefghij")),
        (Provider.OPENAI, _openai_key("sk-proj-", "0123456789abcdefghij")),
        (Provider.OPENAI, _openai_key("sk-svcacct-", "0123456789abcdefghij")),
        (Provider.GEMINI, _gemini_key()),
        (Provider.GEMINI, "AQ" + ".Ab8" + ("1234567890" * 4)),
    ],
)
def test_check_format_accepts_valid_provider_patterns(
    provider: Provider,
    candidate: str,
) -> None:
    checked = check_format(provider, SecretStr(f"  {candidate}  "), allow_fake=False)
    assert checked.get_secret_value() == candidate


def test_cross_provider_key_raises_bad_format_without_echoing_value() -> None:
    gemini_secret = _gemini_key()
    with pytest.raises(ApiError) as exc_info:
        check_format(Provider.OPENAI, SecretStr(gemini_secret), allow_fake=False)

    err = exc_info.value
    assert err.status == 422
    assert err.code == "credentials.bad_format"
    assert err.details == {"fields": ["api_key"]}
    assert gemini_secret not in err.message
    assert "sk-" in err.message


def test_fake_keys_accepted_only_when_allow_fake_is_true() -> None:
    fake_secret = "fake-" + "valid-" + "0" * 12
    checked = check_format(Provider.OPENAI, SecretStr(fake_secret), allow_fake=True)
    assert checked.get_secret_value() == fake_secret

    with pytest.raises(ApiError) as exc_info:
        check_format(Provider.OPENAI, SecretStr(fake_secret), allow_fake=False)

    assert exc_info.value.status == 422
    assert exc_info.value.code == "credentials.bad_format"
    assert fake_secret not in exc_info.value.message


def test_key_hint_formats_ellipsis_plus_last_four_chars() -> None:
    hint = key_hint(SecretStr("  " + _openai_key("sk-", "1234567890123456a9F2") + "  "))
    assert hint == "…a9F2"
