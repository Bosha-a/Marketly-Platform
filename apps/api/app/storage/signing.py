"""Service-role storage gateway for uploading, removing, and signing private assets.

This is one of the three modules permitted to import ``app.security.service_role``
(AU-R13). In addition to creating short-lived signed URLs, it writes and removes
``brand-assets`` objects on behalf of callers after ``UserDb`` RLS confirms kit
ownership and the API sanitizes the uploaded image (BK-R3, FR-002).
"""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from typing import Any, Literal, cast
from uuid import UUID

from app.config import Settings
from app.security.service_role import get_service_client

logger = logging.getLogger(__name__)

_FOLDER_PAGE_SIZE = 100
_MAX_FOLDER_SWEEPS = 20


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _validate_storage_path(path: str, *, min_segments: int = 2) -> str:
    """Validate that a storage path is owner-UUID-prefixed and free of traversal tokens."""
    if not path or "\\" in path:
        raise ValueError(f"Unsafe storage path: {path!r}")
    segments = path.split("/")
    if any(seg in {".", ".."} for seg in segments):
        raise ValueError(f"Unsafe storage path: {path!r}")
    if len(segments) < min_segments or any(not seg for seg in segments):
        raise ValueError(f"Invalid storage path segments: {path!r}")
    try:
        UUID(segments[0])
    except ValueError as exc:
        raise ValueError(f"Storage path must start with a user UUID: {path!r}") from exc
    return path


def is_valid_storage_path(path: str) -> bool:
    """True when ``path`` passes the same checks every gateway call applies."""
    try:
        _validate_storage_path(path)
    except ValueError:
        return False
    return True


@asynccontextmanager
async def _service_storage_client(settings: Settings) -> AsyncIterator[Any]:
    client = get_service_client(settings)
    try:
        yield client
    finally:
        await client.session.aclose()


async def upload_object(
    settings: Settings,
    bucket: Literal["brand-assets"],
    path: str,
    data: bytes,
    content_type: str,
) -> None:
    """Upload bytes to ``bucket`` at ``path`` without overwriting (``x-upsert: false``)."""
    _validate_storage_path(path)
    async with _service_storage_client(settings) as client:
        await client.from_(bucket).upload(
            path,
            data,
            {"content-type": content_type, "x-upsert": "false"},
        )


async def remove_objects(
    settings: Settings,
    bucket: Literal["brand-assets"],
    paths: Sequence[str],
) -> None:
    """Remove the specified object paths from ``bucket``."""
    validated = [_validate_storage_path(path) for path in paths]
    if not validated:
        return
    async with _service_storage_client(settings) as client:
        await client.from_(bucket).remove(validated)


async def clear_folder(
    settings: Settings,
    bucket: Literal["brand-assets"],
    folder: str,
) -> None:
    """List in pages and delete every direct object inside ``folder``."""
    validated_folder = _validate_storage_path(folder, min_segments=3)
    async with _service_storage_client(settings) as client:
        storage_bucket = client.from_(bucket)
        offset = 0
        for _ in range(_MAX_FOLDER_SWEEPS):
            entries = await storage_bucket.list(
                validated_folder,
                {"limit": _FOLDER_PAGE_SIZE, "offset": offset},
            )
            names = [
                str(entry["name"]) for entry in entries if entry.get("id") and entry.get("name")
            ]
            if names:
                await storage_bucket.remove([f"{validated_folder}/{name}" for name in names])
                offset = 0
                continue
            if len(entries) < _FOLDER_PAGE_SIZE:
                return
            offset += _FOLDER_PAGE_SIZE
        raise RuntimeError(f"storage folder {validated_folder} still has objects after cleanup")


async def signed_url(
    settings: Settings,
    bucket: str,
    path: str,
    expires_in: int = 600,
    *,
    download: str | None = None,
) -> tuple[str, datetime]:
    """Create a short-lived signed URL for one object and return ``(url, expires_at)``."""
    _validate_storage_path(path)
    async with _service_storage_client(settings) as client:
        issued_at = _utcnow()
        storage_bucket = client.from_(bucket)
        if download is not None:
            res = await storage_bucket.create_signed_url(
                path,
                expires_in,
                options={"download": download},
            )
        else:
            res = await storage_bucket.create_signed_url(path, expires_in)
    raw_url = cast(str | None, res.get("signedURL") or res.get("signedUrl"))
    if not raw_url:
        raise RuntimeError(f"Failed to create signed URL for {path!r}")
    return raw_url, issued_at + timedelta(seconds=expires_in)


async def signed_urls(
    settings: Settings,
    bucket: str,
    paths: Sequence[str],
    expires_in: int = 600,
) -> dict[str, tuple[str, datetime]]:
    """Create short-lived signed URLs for ``paths`` in one batched Storage call.

    A path Storage can't sign (for example, its object is missing) is logged and left out of
    the result, so one bad logo never fails the others. A failure of the call itself raises.
    """
    validated = [_validate_storage_path(path) for path in paths]
    if not validated:
        return {}
    async with _service_storage_client(settings) as client:
        issued_at = _utcnow()
        items = await client.from_(bucket).create_signed_urls(validated, expires_in)
    expires_at = issued_at + timedelta(seconds=expires_in)
    result: dict[str, tuple[str, datetime]] = {}
    for item in items:
        item_path = str(item.get("path"))
        raw_url = cast(str | None, item.get("signedURL") or item.get("signedUrl"))
        if item.get("error") or not raw_url:
            logger.warning("Could not sign %s: %s", item_path, item.get("error") or "no URL")
            continue
        result[item_path] = (raw_url, expires_at)
    return result
