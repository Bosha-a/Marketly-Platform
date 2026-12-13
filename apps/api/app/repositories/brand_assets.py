"""User-scoped PostgREST repository for ``public.brand_assets`` (T011)."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any, cast
from uuid import UUID

from postgrest.exceptions import APIError as PostgrestAPIError

from app.db.user_db import UserDb
from app.schemas.brand_kits import LogoKind

_UNIQUE_VIOLATION = "23505"
_CLEANUP_BATCH = 100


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

    def _payload(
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
        return {
            "user_id": str(self._user_id),
            "brand_kit_id": str(kit_id),
            "kind": kind.value,
            "storage_path": storage_path,
            "mime_type": mime_type,
            "width": width,
            "height": height,
            "byte_size": byte_size,
        }

    async def insert(
        self,
        *,
        kit_id: UUID,
        kind: LogoKind,
        storage_path: str,
        mime_type: str,
        width: int,
        height: int,
        byte_size: int,
    ) -> bool:
        """Insert the row for an empty ``(kit_id, kind)`` slot.

        Returns False when another request filled the slot first (unique violation on
        ``(brand_kit_id, kind)``); every other error propagates.
        """
        payload = self._payload(
            kit_id=kit_id,
            kind=kind,
            storage_path=storage_path,
            mime_type=mime_type,
            width=width,
            height=height,
            byte_size=byte_size,
        )
        try:
            await self._db.table("brand_assets").insert(payload).execute()
        except PostgrestAPIError as exc:
            if exc.code == _UNIQUE_VIOLATION:
                return False
            raise
        return True

    async def replace(
        self,
        *,
        kit_id: UUID,
        kind: LogoKind,
        expected_path: str,
        storage_path: str,
        mime_type: str,
        width: int,
        height: int,
        byte_size: int,
    ) -> bool:
        """Point the ``(kit_id, kind)`` slot at a new file, only if it still names
        ``expected_path`` (compare-and-swap).

        Returns True when this call displaced exactly ``expected_path``, so the caller may
        remove that file; False when the slot changed in between.
        """
        payload = self._payload(
            kit_id=kit_id,
            kind=kind,
            storage_path=storage_path,
            mime_type=mime_type,
            width=width,
            height=height,
            byte_size=byte_size,
        )
        resp = await (
            self._db.table("brand_assets")
            .update(payload)
            .eq("brand_kit_id", str(kit_id))
            .eq("kind", kind.value)
            .eq("storage_path", expected_path)
            .execute()
        )
        return bool(cast(list[dict[str, Any]], resp.data))

    async def delete(self, kit_id: UUID, kind: LogoKind) -> str | None:
        """Delete the ``(kit_id, kind)`` row and return the storage path of the row actually
        deleted, or None if there was none."""
        resp = await (
            self._db.table("brand_assets")
            .delete()
            .eq("brand_kit_id", str(kit_id))
            .eq("kind", kind.value)
            .execute()
        )
        rows = cast(list[dict[str, Any]], resp.data)
        return str(rows[0]["storage_path"]) if rows else None

    async def retire_unused_path(self, kit_id: UUID, storage_path: str) -> bool:
        """Fence a file the API uploaded (the cleanup queue's insert trigger).

        True: no row names it, and it is now queued, so no row can ever name it. False: a row
        names it, i.e. a write naming it committed (the trigger drops the insert). Both are
        final, because queueing and attaching a path take the same database lock.
        """
        try:
            resp = await (
                self._db.table("brand_asset_cleanup")
                .insert(
                    {
                        "storage_path": storage_path,
                        "user_id": str(self._user_id),
                        "brand_kit_id": str(kit_id),
                    }
                )
                .execute()
            )
        except PostgrestAPIError as exc:
            if exc.code == _UNIQUE_VIOLATION:
                return True  # already queued
            raise
        return bool(resp.data)

    async def pending_cleanup(self, kit_id: UUID) -> list[str]:
        """Storage paths of this kit that no row names any more and that still need removing."""
        resp = await (
            self._db.table("brand_asset_cleanup")
            .select("storage_path")
            .eq("brand_kit_id", str(kit_id))
            .is_("removed_at", "null")
            .order("queued_at")
            .limit(_CLEANUP_BATCH)
            .execute()
        )
        rows = cast(list[dict[str, Any]], resp.data)
        return [str(row["storage_path"]) for row in rows]

    async def finish_cleanup(self, storage_paths: Sequence[str]) -> None:
        """Mark queued paths as removed from Storage."""
        await (
            self._db.table("brand_asset_cleanup")
            .update({"removed_at": datetime.now(UTC).isoformat()})
            .in_("storage_path", list(storage_paths))
            .is_("removed_at", "null")
            .execute()
        )
