"""Typed provider error taxonomy, user-safe messages, retry counts, and API translation."""

from __future__ import annotations

from typing import Any, Literal

from app.errors import (
    PROVIDER_BAD_RESPONSE,
    PROVIDER_CONTENT_BLOCKED,
    PROVIDER_INVALID_CREDENTIALS,
    PROVIDER_MODEL_UNAVAILABLE,
    PROVIDER_QUOTA_EXCEEDED,
    PROVIDER_RATE_LIMITED,
    PROVIDER_TIMEOUT,
    PROVIDER_UNAVAILABLE,
    ApiError,
)
from app.logging import redact

ProviderErrorCode = Literal[
    "provider.invalid_credentials",
    "provider.quota_exceeded",
    "provider.rate_limited",
    "provider.content_blocked",
    "provider.model_unavailable",
    "provider.timeout",
    "provider.unavailable",
    "provider.bad_response",
]

PROVIDER_MESSAGES: dict[ProviderErrorCode, str] = {
    PROVIDER_INVALID_CREDENTIALS: (
        "Your provider rejected this API key. Check or replace it in Settings → API keys."
    ),
    PROVIDER_QUOTA_EXCEEDED: (
        "Your provider account has run out of quota or credit. Check billing with your provider."
    ),
    PROVIDER_RATE_LIMITED: ("Your provider is limiting requests right now. Try again in a moment."),
    PROVIDER_CONTENT_BLOCKED: (
        "Your provider's safety filter blocked this request. Try rewording the brief."
    ),
    PROVIDER_MODEL_UNAVAILABLE: "This model isn't available on your provider account.",
    PROVIDER_TIMEOUT: "Your provider took too long to respond. Try again.",
    PROVIDER_UNAVAILABLE: "Your provider is unavailable right now. Try again later.",
    PROVIDER_BAD_RESPONSE: "Your provider returned a response we couldn't use. Try again.",
}

RETRIES: dict[ProviderErrorCode, int] = {
    PROVIDER_RATE_LIMITED: 2,
    PROVIDER_TIMEOUT: 2,
    PROVIDER_UNAVAILABLE: 2,
    PROVIDER_BAD_RESPONSE: 1,
    PROVIDER_INVALID_CREDENTIALS: 0,
    PROVIDER_QUOTA_EXCEEDED: 0,
    PROVIDER_CONTENT_BLOCKED: 0,
    PROVIDER_MODEL_UNAVAILABLE: 0,
}

ORG_VERIFICATION_DETAIL_CODE = "org_verification_required"
ORG_VERIFICATION_MESSAGE = (
    "OpenAI needs your organization to be verified before this model can be used. "
    "Verify it in your OpenAI settings, then try again."
)
ORG_VERIFICATION_SETTINGS_URL = "https://platform.openai.com/settings/organization/general"

_CLIENT_ACTION_409_CODES: frozenset[ProviderErrorCode] = frozenset(
    {
        PROVIDER_INVALID_CREDENTIALS,
        PROVIDER_QUOTA_EXCEEDED,
        PROVIDER_CONTENT_BLOCKED,
    }
)


class ProviderError(Exception):
    """Normalized provider failure carrying safe redacted metadata."""

    def __init__(
        self,
        code: ProviderErrorCode,
        *,
        retry_after: float | None = None,
        detail: str | None = None,
        detail_code: str | None = None,
    ) -> None:
        if code not in PROVIDER_MESSAGES:
            raise ValueError(f"Unsupported provider error code: {code!r}")
        if retry_after is not None and retry_after < 0:
            raise ValueError("retry_after must be >= 0 when provided")

        super().__init__(code)
        self.code: ProviderErrorCode = code
        self.retry_after = retry_after
        self.detail: str | None = redact(detail)[:300] if detail is not None else None
        self.detail_code = detail_code


def error_body(err: ProviderError) -> dict[str, Any]:
    """Build ``{code, message, details}`` shared by synchronous errors and generation jobs."""
    if err.detail_code == ORG_VERIFICATION_DETAIL_CODE:
        return {
            "code": err.code,
            "message": ORG_VERIFICATION_MESSAGE,
            "details": {"settings_url": ORG_VERIFICATION_SETTINGS_URL},
        }
    return {
        "code": err.code,
        "message": PROVIDER_MESSAGES[err.code],
        "details": {},
    }


def to_api_error(err: ProviderError) -> ApiError:
    """Translate ``ProviderError`` into a client-facing HTTP ``ApiError``."""
    body = error_body(err)
    status = 409 if err.code in _CLIENT_ACTION_409_CODES else 502
    return ApiError(
        status=status,
        code=str(body["code"]),
        message=str(body["message"]),
        details=dict(body["details"]),
    )
