"""User-scoped PostgREST repository for ``public.brand_kits`` (T006, research R5)."""

from __future__ import annotations

import builtins
import logging
from datetime import UTC, datetime
from typing import Any, NoReturn, cast
from uuid import UUID

from postgrest.exceptions import APIError as PostgrestAPIError

from app.db.user_db import UserDb
from app.errors import (
    BRAND_KIT_LIMIT_REACHED,
    BRAND_KIT_NAME_TAKEN,
    VALIDATION_FAILED,
    ApiError,
)

logger = logging.getLogger(__name__)

_NAME_TAKEN_MESSAGE = "You already have a Brand Kit with this name."
_LIMIT_REACHED_MESSAGE = "Brand Kit limit reached. You can have up to 20."
_UNIQUE_NAME_INDEX = "brand_kits_user_lower_name_idx"
BRAND_ASSETS_BUCKET = "brand-assets"
_FOLDER_PAGE_SIZE = 100
_MAX_FOLDER_SWEEPS = 20


def _map_postgrest_error(exc: PostgrestAPIError) -> NoReturn:
    code = exc.code or ""
    msg = str(exc.message or "")
    details = str(exc.details or "")

    if code == "23505" and (_UNIQUE_NAME_INDEX in msg or _UNIQUE_NAME_INDEX in details):
        raise ApiError(
            status=409,
            code=BRAND_KIT_NAME_TAKEN,
            message=_NAME_TAKEN_MESSAGE,
            details={"fields": {"name": _NAME_TAKEN_MESSAGE}},
        ) from None

    if code == "P0001" and msg == BRAND_KIT_LIMIT_REACHED:
        raise ApiError(
            status=409,
            code=BRAND_KIT_LIMIT_REACHED,
            message=_LIMIT_REACHED_MESSAGE,
        ) from None

    if code == "23514":
        logger.warning("Unexpected brand_kits 23514 check violation: %s", msg)
        raise ApiError(
            status=422,
            code=VALIDATION_FAILED,
            message="Some fields are invalid.",
        ) from None

    raise exc


class BrandKitRepo:
    """Repository for ``public.brand_kits`` operations scoped to one authenticated user."""

    def __init__(self, db: UserDb, user_id: UUID) -> None:
        self._db = db
        self._user_id = user_id

    async def list(
        self,
        limit: int,
        after: tuple[datetime, UUID] | None = None,
    ) -> builtins.list[dict[str, Any]]:
        """List kits newest first, fetching ``limit + 1`` rows for cursor detection."""
        query = self._db.table("brand_kits").select("*")
        if after is not None:
            cursor_ts, cursor_id = after
            ts_str = cursor_ts.astimezone(UTC).isoformat().replace("+00:00", "Z")
            # PostgREST reserves `,.:()` inside logic trees; timestamps contain `.` and `:`,
            # so values are double-quoted.
            query = query.or_(
                f'created_at.lt."{ts_str}",and(created_at.eq."{ts_str}",id.lt."{cursor_id}")'
            )

        resp = await (
            query.order("created_at", desc=True).order("id", desc=True).limit(limit + 1).execute()
        )
        return cast(list[dict[str, Any]], resp.data)

    async def get(self, kit_id: UUID) -> dict[str, Any] | None:
        """Fetch a single kit by ID, returning None when absent or hidden by RLS."""
        resp = await self._db.table("brand_kits").select("*").eq("id", str(kit_id)).execute()
        rows = cast(list[dict[str, Any]], resp.data)
        return rows[0] if rows else None

    async def insert(
        self,
        name: str,
        colors: builtins.list[dict[str, Any]],
        fonts: dict[str, Any],
    ) -> dict[str, Any]:
        """Insert a Brand Kit owned by the authenticated user and return the created row."""
        payload = {
            "user_id": str(self._user_id),
            "name": name,
            "colors": colors,
            "fonts": fonts,
        }
        try:
            resp = await self._db.table("brand_kits").insert(payload).execute()
        except PostgrestAPIError as exc:
            _map_postgrest_error(exc)
        rows = cast(list[dict[str, Any]], resp.data)
        return rows[0]

    async def update(self, kit_id: UUID, fields: dict[str, Any]) -> dict[str, Any] | None:
        """Update specified fields on a kit and return the updated row, or None if hidden."""
        try:
            resp = await self._db.table("brand_kits").update(fields).eq("id", str(kit_id)).execute()
        except PostgrestAPIError as exc:
            _map_postgrest_error(exc)
        rows = cast(list[dict[str, Any]], resp.data)
        return rows[0] if rows else None

    async def clear_kit_folder(self, kit_id: UUID) -> None:
        """Delete every object in ``{user_id}/brand-kits/{kit_id}/`` as the owner.

        The folder, not the ``brand_assets`` rows, is the source of truth: the
        ``brand_assets_path_in_kit_folder`` check keeps each asset's file directly in its own
        kit's folder, so this never touches another kit's logo, and it also catches a file
        whose row was never written or was already cascaded away. Safe to repeat; a Storage
        failure propagates.
        """
        folder = f"{self._user_id}/brand-kits/{kit_id}"
        bucket = self._db.storage.from_(BRAND_ASSETS_BUCKET)
        for _ in range(_MAX_FOLDER_SWEEPS):
            entries = await bucket.list(folder, {"limit": _FOLDER_PAGE_SIZE})
            names = [str(e["name"]) for e in entries if e.get("id") and e.get("name")]
            if not names:
                return
            await bucket.remove([f"{folder}/{name}" for name in names])
        raise RuntimeError(f"brand kit folder {kit_id} still has objects after cleanup")

    async def delete(self, kit_id: UUID) -> bool:
        """Delete a kit by ID and return True if a row was deleted."""
        resp = await self._db.table("brand_kits").delete().eq("id", str(kit_id)).execute()
        rows = cast(list[dict[str, Any]], resp.data)
        return bool(rows)
