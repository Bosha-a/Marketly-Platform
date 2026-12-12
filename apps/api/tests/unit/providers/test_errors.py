"""Tests for ProviderError taxonomy, messages, truncation, redaction, and org guidance (T010)."""

from __future__ import annotations

import contextvars
from typing import get_args

import pytest

from app.errors import ERROR_CODE_CATALOG
from app.logging import register_secret
from app.providers.errors import (
    ORG_VERIFICATION_DETAIL_CODE,
    ORG_VERIFICATION_MESSAGE,
    ORG_VERIFICATION_SETTINGS_URL,
    PROVIDER_MESSAGES,
    RETRIES,
    ProviderError,
    ProviderErrorCode,
    error_body,
    to_api_error,
)

ALL_CODES: tuple[ProviderErrorCode, ...] = get_args(ProviderErrorCode)


def test_every_code_has_message_retry_and_catalog_entry() -> None:
    assert len(ALL_CODES) == 8
    for code in ALL_CODES:
        assert code in ERROR_CODE_CATALOG
        assert code in PROVIDER_MESSAGES and PROVIDER_MESSAGES[code]
        assert code in RETRIES


@pytest.mark.parametrize(
    ("code", "expected_status"),
    [
        ("provider.invalid_credentials", 409),
        ("provider.quota_exceeded", 409),
        ("provider.content_blocked", 409),
        ("provider.rate_limited", 502),
        ("provider.model_unavailable", 502),
        ("provider.timeout", 502),
        ("provider.unavailable", 502),
        ("provider.bad_response", 502),
    ],
)
def test_to_api_error_status_mapping(
    code: ProviderErrorCode,
    expected_status: int,
) -> None:
    err = ProviderError(code, detail="raw upstream message")
    api_err = to_api_error(err)
    assert api_err.status == expected_status
    assert api_err.code == code
    assert api_err.message == PROVIDER_MESSAGES[code]
    assert api_err.details == {}


def test_error_body_includes_org_verification_guidance_only_for_detail_code() -> None:
    plain = ProviderError("provider.model_unavailable")
    assert error_body(plain) == {
        "code": "provider.model_unavailable",
        "message": PROVIDER_MESSAGES["provider.model_unavailable"],
        "details": {},
    }

    org_err = ProviderError(
        "provider.model_unavailable",
        detail_code=ORG_VERIFICATION_DETAIL_CODE,
    )
    expected_body = {
        "code": "provider.model_unavailable",
        "message": ORG_VERIFICATION_MESSAGE,
        "details": {"settings_url": ORG_VERIFICATION_SETTINGS_URL},
    }
    assert error_body(org_err) == expected_body
    api_err = to_api_error(org_err)
    assert api_err.status == 502
    assert api_err.code == expected_body["code"]
    assert api_err.message == expected_body["message"]
    assert api_err.details == expected_body["details"]


def test_detail_is_redacted_and_truncated_to_300_chars() -> None:
    secret = "sk-" + "provider-secret-" + "0" * 20

    def _run() -> None:
        register_secret(secret)
        raw_detail = f"Failed using key {secret}: " + ("x" * 400)
        err = ProviderError("provider.bad_response", detail=raw_detail)
        assert err.detail is not None
        assert secret not in err.detail
        assert "[REDACTED]" in err.detail
        assert len(err.detail) == 300

    contextvars.copy_context().run(_run)
