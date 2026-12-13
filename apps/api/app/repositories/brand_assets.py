"""User-scoped PostgREST repository for ``public.brand_assets`` (T011)."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any, cast
from uuid import UUID

from app.db.user_db import UserDb
from app.schemas.brand_kits import LogoKind


class BrandAssetRepo:
    """Repository for ``public.brand_assets`` operations scoped to one authenticated user."""

    def __init__(self, db: UserDb, user_id: UUID) -> None:
        self._db = db
        self._user_id = user_id

    async def list_for_kits(self, kit_ids: Sequence[UUID]) -> list[dict[str, Any]]:
        """List all logo asset rows for the given Brand Kit IDs."""
        if not kit_ids:
            return []
        resp = await (
            self._db.table("brand_assets")
            .select("*")
            .in_("brand_kit_id", [str(kid) for kid in kit_ids])
            .execute()
        )
        return cast(list[dict[str, Any]], resp.data)

    async def get(self, kit_id: UUID, kind: LogoKind) -> dict[str, Any] | None:
        """Fetch the asset row for ``(kit_id, kind)``, or None if absent."""
        resp = await (
            self._db.table("brand_assets")
            .select("*")
            .eq("brand_kit_id", str(kit_id))
            .eq("kind", kind.value)
            .execute()
        )
        rows = cast(list[dict[str, Any]], resp.data)
        return rows[0] if rows else None

    async def upsert(
        self,
        *,
        kit_id: UUID,
        kind: LogoKind,
        storage_path: str,
        mime_type: str,
        width: int,
        height: int,
        byte_size: int,
    ) -> dict[str, Any]:
        """Insert or replace the asset row for ``(kit_id, kind)``."""
        payload = {
            "user_id": str(self._user_id),
            "brand_kit_id": str(kit_id),
            "kind": kind.value,
            "storage_path": storage_path,
            "mime_type": mime_type,
            "width": width,
            "height": height,
            "byte_size": byte_size,
        }
        resp = await (
            self._db.table("brand_assets")
            .upsert(payload, on_conflict="brand_kit_id,kind")
            .execute()
        )
        rows = cast(list[dict[str, Any]], resp.data)
        return rows[0]

    async def delete(self, kit_id: UUID, kind: LogoKind) -> bool:
        """Delete the asset row for ``(kit_id, kind)`` and return True if removed."""
        resp = await (
            self._db.table("brand_assets")
            .delete()
            .eq("brand_kit_id", str(kit_id))
            .eq("kind", kind.value)
            .execute()
        )
        rows = cast(list[dict[str, Any]], resp.data)
        return bool(rows)
