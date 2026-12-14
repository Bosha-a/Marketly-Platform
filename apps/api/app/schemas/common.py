"""Shared API wire schemas, pagination types, timestamps, and OpenAPI helpers."""

from __future__ import annotations

import json
from base64 import b64decode, urlsafe_b64encode
from datetime import UTC, datetime
from typing import Annotated, Any
from uuid import UUID

from fastapi import Header, Query
from pydantic import AfterValidator, AwareDatetime, BaseModel, Field

# Stub endpoints temporarily emit "not_implemented" until their owning feature ships.
ERROR_CODE_PATTERN = r"^(not_implemented|[a-z][a-z0-9_]*(\.[a-z0-9_]+)+)$"
IDEMPOTENCY_KEY_PATTERN = r"^[A-Za-z0-9_-]{8,128}$"
# Real cursors are ~90 characters; the cap keeps oversized input away from the decoder.
CURSOR_MAX_LENGTH = 512


def _to_utc(value: datetime) -> datetime:
    """Normalize a timezone-aware datetime to UTC."""
    try:
        return value.astimezone(UTC)
    except OverflowError as exc:
        raise ValueError("Datetime is out of the supported range.") from exc


UtcDateTime = Annotated[AwareDatetime, AfterValidator(_to_utc)]


class ErrorBody(BaseModel):
    """Standard error payload inside ErrorEnvelope."""

    code: str = Field(pattern=ERROR_CODE_PATTERN)
    message: str = Field(min_length=1, max_length=300)
    details: dict[str, Any] = Field(default_factory=dict)
    request_id: UUID


class ErrorEnvelope(BaseModel):
    """Single top-level error envelope returned for every non-2xx response."""

    error: ErrorBody


class Page[T](BaseModel):
    """Cursor-paginated response envelope for list endpoints."""

    items: list[T]
    next_cursor: str | None


def encode_cursor(created_at: datetime, item_id: UUID) -> str:
    """Encode a (created_at, id) keyset pair as unpadded URL-safe base64 JSON."""
    if created_at.tzinfo is None or created_at.utcoffset() is None:
        raise ValueError("created_at must be timezone-aware")
    utc_dt = created_at.astimezone(UTC)
    payload = json.dumps(
        {"c": utc_dt.isoformat().replace("+00:00", "Z"), "i": str(item_id)},
        separators=(",", ":"),
    ).encode("utf-8")
    return urlsafe_b64encode(payload).decode("ascii").rstrip("=")


def decode_cursor(value: str) -> tuple[datetime, UUID]:
    """Decode an opaque pagination cursor or raise 400 pagination.invalid_cursor."""
    from app.errors import PAGINATION_INVALID_CURSOR, ApiError

    def _invalid() -> ApiError:
        return ApiError(400, PAGINATION_INVALID_CURSOR, "Pagination cursor is invalid.")

    if not value or "=" in value:
        raise _invalid()

    padded = value + "=" * (-len(value) % 4)
    try:
        raw_bytes = b64decode(padded, altchars=b"-_", validate=True)
        decoded = json.loads(raw_bytes.decode("utf-8"))
    except (ValueError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise _invalid() from exc

    if not isinstance(decoded, dict) or set(decoded.keys()) != {"c", "i"}:
        raise _invalid()

    raw_ts = decoded["c"]
    raw_id = decoded["i"]
    if not isinstance(raw_ts, str) or not isinstance(raw_id, str):
        raise _invalid()

    try:
        parsed_ts = datetime.fromisoformat(raw_ts)
        if parsed_ts.tzinfo is None or parsed_ts.utcoffset() is None:
            raise _invalid()
        parsed_id = UUID(raw_id)
        return parsed_ts.astimezone(UTC), parsed_id
    except (ValueError, OverflowError) as exc:
        raise _invalid() from exc


class PageParams:
    """Query parameter dependency for cursor-paginated list endpoints."""

    def __init__(
        self,
        limit: Annotated[int, Query(ge=1, le=50)] = 20,
        cursor: Annotated[str | None, Query(max_length=CURSOR_MAX_LENGTH)] = None,
    ) -> None:
        self.limit = limit
        self.cursor = cursor
        self.decoded_cursor: tuple[datetime, UUID] | None = (
            decode_cursor(cursor) if cursor is not None else None
        )


_STATUS_DESCRIPTIONS: dict[int, str] = {
    400: "Malformed request or invalid cursor",
    401: "Authentication required or token invalid",
    404: "Resource not found",
    405: "Method not allowed",
    409: "Conflict",
    413: "Payload too large",
    415: "Unsupported media type",
    422: "Validation failed",
    429: "Rate limit exceeded",
    500: "Internal server error",
    501: "Not implemented",
    502: "Upstream provider error",
    503: "Dependency unavailable",
}


def error_responses(*statuses: int) -> dict[int | str, dict[str, Any]]:
    """Build FastAPI OpenAPI response entries whose schema is ErrorEnvelope."""
    return {
        status: {
            "model": ErrorEnvelope,
            "description": _STATUS_DESCRIPTIONS.get(status, f"HTTP {status} error"),
        }
        for status in statuses
    }


def idempotency_key(
    idempotency_key: Annotated[
        str | None,
        Header(
            alias="Idempotency-Key",
            min_length=8,
            max_length=128,
            pattern=IDEMPOTENCY_KEY_PATTERN,
            description=(
                "Optional idempotency key (8-128 chars of [A-Za-z0-9_-]). "
                "Repeats with the same key and body within 24 hours return the original generation."
            ),
        ),
    ] = None,
) -> str | None:
    """Validate optional Idempotency-Key request header."""
    return idempotency_key
