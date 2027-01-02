"""Shared API error codes, exception types, and FastAPI exception handlers."""

from __future__ import annotations

import logging
from collections.abc import Mapping
from typing import Any, Final, Literal
from uuid import UUID, uuid4

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.middleware.request_id import request_id_var
from app.schemas.common import ErrorBody, ErrorEnvelope

logger = logging.getLogger(__name__)

# Shared error code catalog (contracts/conventions.md)
REQUEST_MALFORMED = "request.malformed"
PAGINATION_INVALID_CURSOR = "pagination.invalid_cursor"
AUTH_MISSING_TOKEN = "auth.missing_token"
AUTH_INVALID_TOKEN = "auth.invalid_token"
AUTH_TOKEN_EXPIRED = "auth.token_expired"
ROUTE_NOT_FOUND = "route.not_found"
METHOD_NOT_ALLOWED = "method.not_allowed"
IDEMPOTENCY_KEY_REUSED = "idempotency.key_reused"
REQUEST_TOO_LARGE = "request.too_large"
REQUEST_UNSUPPORTED_MEDIA_TYPE = "request.unsupported_media_type"
VALIDATION_FAILED = "validation.failed"
RATE_LIMITED_PER_MINUTE = "rate_limited.per_minute"
RATE_LIMITED_CONCURRENT = "rate_limited.concurrent"
CREDENTIALS_BAD_FORMAT = "credentials.bad_format"
CREDENTIALS_MISSING = "credentials.missing"
CREDENTIALS_INVALID = "credentials.invalid"
CREDENTIALS_NOT_FOUND = "credentials.not_found"
PROVIDER_INVALID_CREDENTIALS: Final = "provider.invalid_credentials"
PROVIDER_QUOTA_EXCEEDED: Final = "provider.quota_exceeded"
PROVIDER_CONTENT_BLOCKED: Final = "provider.content_blocked"
PROVIDER_MODEL_UNAVAILABLE: Final = "provider.model_unavailable"
PROVIDER_TIMEOUT: Final = "provider.timeout"
PROVIDER_UNAVAILABLE: Final = "provider.unavailable"
PROVIDER_RATE_LIMITED: Final = "provider.rate_limited"
PROVIDER_BAD_RESPONSE: Final = "provider.bad_response"
MODEL_UNKNOWN: Final = "model.unknown"
MODEL_DISABLED: Final = "model.disabled"
MODEL_PROVIDER_MISMATCH: Final = "model.provider_mismatch"
BRAND_KIT_NOT_FOUND: Final = "brand_kit.not_found"
BRAND_KIT_LIMIT_REACHED: Final = "brand_kit.limit_reached"
BRAND_KIT_NAME_TAKEN: Final = "brand_kit.name_taken"
BRAND_KIT_LOGO_MISSING: Final = "brand_kit.logo_missing"
BRAND_KIT_LOGO_MISSING_MESSAGE: Final = (
    "This Brand Kit doesn't have the selected logo. Upload it or choose another logo."
)
STORAGE_LIMIT_REACHED: Final = "storage.limit_reached"
STORAGE_LIMIT_REACHED_MESSAGE: Final = (
    "Your image storage is full. Delete some posts with images, or generate a caption only."
)
ASSET_TOO_LARGE: Final = "asset.too_large"
ASSET_UNSUPPORTED_TYPE: Final = "asset.unsupported_type"
ASSET_NOT_FOUND: Final = "asset.not_found"
GENERATION_NOT_CANCELABLE: Final = "generation.not_cancelable"
GENERATION_TERMINAL: Final = "generation.terminal"
GENERATION_INTERRUPTED: Final = "generation.interrupted"
CONTENT_SOURCE_DELETED: Final = "content.source_deleted"
INTERNAL_ERROR = "internal.error"
NOT_IMPLEMENTED = "not_implemented"

ERROR_CODE_CATALOG: tuple[str, ...] = (
    REQUEST_MALFORMED,
    PAGINATION_INVALID_CURSOR,
    AUTH_MISSING_TOKEN,
    AUTH_INVALID_TOKEN,
    AUTH_TOKEN_EXPIRED,
    ROUTE_NOT_FOUND,
    METHOD_NOT_ALLOWED,
    IDEMPOTENCY_KEY_REUSED,
    REQUEST_TOO_LARGE,
    REQUEST_UNSUPPORTED_MEDIA_TYPE,
    VALIDATION_FAILED,
    RATE_LIMITED_PER_MINUTE,
    RATE_LIMITED_CONCURRENT,
    CREDENTIALS_BAD_FORMAT,
    CREDENTIALS_MISSING,
    CREDENTIALS_INVALID,
    CREDENTIALS_NOT_FOUND,
    PROVIDER_INVALID_CREDENTIALS,
    PROVIDER_QUOTA_EXCEEDED,
    PROVIDER_CONTENT_BLOCKED,
    PROVIDER_MODEL_UNAVAILABLE,
    PROVIDER_TIMEOUT,
    PROVIDER_UNAVAILABLE,
    PROVIDER_RATE_LIMITED,
    PROVIDER_BAD_RESPONSE,
    MODEL_UNKNOWN,
    MODEL_DISABLED,
    MODEL_PROVIDER_MISMATCH,
    BRAND_KIT_NOT_FOUND,
    BRAND_KIT_LIMIT_REACHED,
    BRAND_KIT_NAME_TAKEN,
    BRAND_KIT_LOGO_MISSING,
    STORAGE_LIMIT_REACHED,
    ASSET_TOO_LARGE,
    ASSET_UNSUPPORTED_TYPE,
    ASSET_NOT_FOUND,
    GENERATION_NOT_CANCELABLE,
    GENERATION_TERMINAL,
    GENERATION_INTERRUPTED,
    CONTENT_SOURCE_DELETED,
    INTERNAL_ERROR,
    NOT_IMPLEMENTED,
)

INTERNAL_ERROR_MESSAGE = "Something went wrong. Please try again."

AUTH_MESSAGES: dict[str, str] = {
    AUTH_MISSING_TOKEN: "Sign in to continue.",
    AUTH_INVALID_TOKEN: "Your session is not valid. Sign in again.",
    AUTH_TOKEN_EXPIRED: "Your session has expired. Sign in again.",
}

CREDENTIALS_MESSAGES: dict[str, str] = {
    CREDENTIALS_BAD_FORMAT: "That does not look like a valid API key for this provider.",
    CREDENTIALS_MISSING: "Add a provider API key before continuing.",
    CREDENTIALS_INVALID: "Your provider API key is invalid. Update it in API key settings.",
    CREDENTIALS_NOT_FOUND: "Credentials not found.",
}

PROVIDER_VERIFY_UNREACHABLE_SAVE_MESSAGE = (
    "Your key was saved, but we couldn't reach the provider. Try again."
)
PROVIDER_VERIFY_UNREACHABLE_RECHECK_MESSAGE = (
    "We couldn't reach the provider to verify your key. Try again."
)
GENERATION_NOT_CANCELABLE_MESSAGE = "This generation has already finished."
GENERATION_INTERRUPTED_MESSAGE = "This generation was interrupted. Please try again."
CONTENT_SOURCE_DELETED_MESSAGE = "The original post was deleted while this version was being made."
IDEMPOTENCY_KEY_REUSED_MESSAGE = "This request key was already used for a different request."
RATE_LIMITED_CONCURRENT_MESSAGE = (
    "You already have 3 generations running. Try again when one finishes."
)


def rate_limited_per_minute_message(retry_after_s: int) -> str:
    """Build user-facing 429 message for the per-minute start limit."""
    unit = "second" if retry_after_s == 1 else "seconds"
    return f"You've started 10 generations in the last minute. Try again in {retry_after_s} {unit}."


class ApiError(Exception):
    """Structured API error rendered using ErrorEnvelope."""

    def __init__(
        self,
        status: int,
        code: str,
        message: str,
        details: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.details = details if details is not None else {}
        self.headers = headers


_RESOURCE_LABELS: dict[str, str] = {
    "brand_kit": "Brand Kit",
    "logo": "Logo",
    "generation": "Generation",
    "content": "Content",
    "credentials": "Credentials",
}

ResourceName = Literal["brand_kit", "logo", "generation", "content", "credentials"]


def not_found(resource: ResourceName) -> ApiError:
    """Return a 404 ApiError for missing or not-owned resources.

    This helper is the only way to report a missing or not-owned resource;
    endpoints must never return 403 so existence cannot be probed across tenants.
    """
    label = _RESOURCE_LABELS[resource]
    return ApiError(status=404, code=f"{resource}.not_found", message=f"{label} not found.")


def build_error_response(
    status: int,
    code: str,
    message: str,
    details: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    """Create a JSONResponse formatted as ErrorEnvelope with the active request_id."""
    rid_str = request_id_var.get() or str(uuid4())
    envelope = ErrorEnvelope(
        error=ErrorBody(
            code=code,
            message=message,
            details=details if details is not None else {},
            request_id=UUID(rid_str),
        )
    )
    return JSONResponse(
        status_code=status,
        content=envelope.model_dump(mode="json"),
        headers=headers,
    )


def _format_field_path(loc: tuple[Any, ...]) -> str:
    if not loc:
        return "request"
    prefix = loc[0]
    rest = loc[1:] if prefix in {"body", "query", "path", "header", "cookie"} else loc
    if not rest:
        return str(prefix)
    if prefix == "header":
        parts = [str(part).lower().replace("-", "_") for part in rest]
    else:
        parts = [str(part) for part in rest]
    return ".".join(parts)


def _sanitize_validation_message(err: Mapping[str, Any]) -> str:
    msg = str(err.get("msg", "Invalid value."))
    if msg.startswith("Value error, "):
        msg = msg.removeprefix("Value error, ")
    return msg[:300] or "Invalid value."


async def _handle_api_error(_request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, ApiError)
    return build_error_response(
        status=exc.status,
        code=exc.code,
        message=exc.message,
        details=exc.details,
        headers=exc.headers,
    )


async def _handle_validation_error(_request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, RequestValidationError)
    errors = exc.errors()
    for err in errors:
        err_type = err.get("type")
        if err_type == "json_invalid" or (
            err_type in {"model_type", "model_attributes_type"} and err.get("loc") == ("body",)
        ):
            return build_error_response(
                status=400,
                code=REQUEST_MALFORMED,
                message="Request body is malformed.",
            )

    fields: dict[str, str] = {}
    for err in errors:
        field_key = _format_field_path(tuple(err.get("loc", ())))
        fields.setdefault(field_key, _sanitize_validation_message(err))

    return build_error_response(
        status=422,
        code=VALIDATION_FAILED,
        message="Some fields are invalid.",
        details={"fields": fields},
    )


async def _handle_http_exception(_request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, StarletteHTTPException)
    if exc.status_code == 404:
        code = ROUTE_NOT_FOUND
        message = "Route not found."
    elif exc.status_code == 405:
        code = METHOD_NOT_ALLOWED
        message = "Method not allowed."
    elif exc.status_code == 400:
        # Starlette raises a bare 400 when it cannot parse a form/multipart body.
        code = REQUEST_MALFORMED
        message = "Request body is malformed."
    else:
        code = f"http.{exc.status_code}"
        detail = exc.detail
        message = (
            detail[:300] if isinstance(detail, str) and detail else f"HTTP {exc.status_code} error."
        )
    headers = dict(exc.headers) if exc.headers else None
    return build_error_response(
        status=exc.status_code,
        code=code,
        message=message,
        headers=headers,
    )


async def _handle_unexpected_error(_request: Request, exc: Exception) -> JSONResponse:
    logger.exception("Unhandled exception for request_id=%s", request_id_var.get(), exc_info=exc)
    return build_error_response(
        status=500,
        code=INTERNAL_ERROR,
        message=INTERNAL_ERROR_MESSAGE,
    )


def install_error_handlers(app: FastAPI) -> None:
    """Register application error handlers on the FastAPI instance."""
    app.add_exception_handler(ApiError, _handle_api_error)
    app.add_exception_handler(RequestValidationError, _handle_validation_error)
    app.add_exception_handler(StarletteHTTPException, _handle_http_exception)
    app.add_exception_handler(Exception, _handle_unexpected_error)
