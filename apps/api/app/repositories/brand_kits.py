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

    async def list_asset_paths(self, kit_id: UUID) -> builtins.list[str]:
        """Return the storage paths of the kit's logo assets (RLS limits them to the owner)."""
        resp = await (
            self._db.table("brand_assets")
            .select("storage_path")
            .eq("brand_kit_id", str(kit_id))
            .execute()
        )
        rows = cast(list[dict[str, Any]], resp.data)
        return [str(row["storage_path"]) for row in rows if row.get("storage_path")]

    async def remove_asset_objects(self, paths: builtins.list[str]) -> None:
        """Delete logo objects from Storage as the owner. Missing objects are not an error,
        so the call is safe to repeat; any other failure propagates."""
        if paths:
            await self._db.storage.from_(BRAND_ASSETS_BUCKET).remove(paths)

    async def delete(self, kit_id: UUID) -> bool:
        """Delete a kit by ID and return True if a row was deleted."""
        resp = await self._db.table("brand_kits").delete().eq("id", str(kit_id)).execute()
        rows = cast(list[dict[str, Any]], resp.data)
        return bool(rows)
