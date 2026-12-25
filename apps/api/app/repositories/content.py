"""User-scoped PostgREST repository for ``public.content_items`` (010, 013)."""

from __future__ import annotations

import builtins
import re
from datetime import UTC, datetime
from typing import Any, cast
from uuid import UUID

from app.db.user_db import UserDb
from app.repositories.pagination import keyset_or_filter
from app.schemas.content import ContentFilters


class ContentRepo:
    """Repository for ``public.content_items`` operations scoped to one authenticated user."""

    def __init__(self, db: UserDb, user_id: UUID) -> None:
        self._db = db
        self._user_id = user_id

    async def get(self, content_id: UUID) -> dict[str, Any] | None:
        """Fetch a single content item by ID, returning None if absent or hidden by RLS.

        The linked generation's fields are embedded under ``generations`` through the
        composite ``(generation_id, user_id)`` foreign key, disambiguated from
        ``generations_source_content_user_fkey`` so RLS applies to both tables.
        """
        resp = (
            await self._db.table("content_items")
            .select(
                "*, generations!content_items_generation_user_fkey("
                "brand_kit_id, provider, text_model, image_model, logo_overlay, status, output)"
            )
            .eq("id", str(content_id))
            .execute()
        )
        rows = cast(list[dict[str, Any]], resp.data)
        return dict(rows[0]) if rows else None

    async def versions(self, version_group_id: UUID) -> builtins.list[dict[str, Any]]:
        """Return every item in ``version_group_id`` ordered by ``(created_at, id)`` ascending."""
        resp = await (
            self._db.table("content_items")
            .select("id, created_at, source_content_id")
            .eq("version_group_id", str(version_group_id))
            .order("created_at", desc=False)
            .order("id", desc=False)
            .execute()
        )
        return cast(builtins.list[dict[str, Any]], resp.data)

    async def logo_overlay_of(self, generation_id: UUID) -> dict[str, Any] | None:
        """Return the logo overlay ``generation_id`` used, or None if it had none."""
        resp = await (
            self._db.table("generations")
            .select("logo_overlay")
            .eq("id", str(generation_id))
            .execute()
        )
        rows = cast(builtins.list[dict[str, Any]], resp.data)
        return cast(dict[str, Any] | None, rows[0]["logo_overlay"]) if rows else None

    async def list(
        self,
        filters: ContentFilters,
        limit: int,
        after: tuple[datetime, UUID] | None = None,
    ) -> builtins.list[dict[str, Any]]:
        """List content items newest first, fetching ``limit + 1`` rows for cursor detection."""
        query = self._db.table("content_items").select(
            "id, platform, caption, image_path, text_model, image_model, "
            "is_favorite, created_at, kit_name:brand_kit_snapshot->>name"
        )
        if filters.platform is not None:
            query = query.eq("platform", filters.platform.value)
        if filters.brand_kit_id is not None:
            query = query.eq("brand_kit_snapshot->>id", str(filters.brand_kit_id))
        if filters.favorite is not None:
            query = query.eq("is_favorite", filters.favorite)
        if filters.created_from is not None:
            from_str = filters.created_from.astimezone(UTC).isoformat().replace("+00:00", "Z")
            query = query.gte("created_at", from_str)
        if filters.created_to is not None:
            to_str = filters.created_to.astimezone(UTC).isoformat().replace("+00:00", "Z")
            query = query.lt("created_at", to_str)
        if filters.q is not None:
            query = query.filter("caption", "imatch", re.escape(filters.q))
        if after is not None:
            query = query.or_(keyset_or_filter(after))

        resp = await (
            query.order("created_at", desc=True).order("id", desc=True).limit(limit + 1).execute()
        )
        return cast(builtins.list[dict[str, Any]], resp.data)

    async def update(
        self,
        content_id: UUID,
        fields: dict[str, Any],
    ) -> dict[str, Any] | None:
        """Update allowed fields on a content item and return the row, or None if missing."""
        resp = await (
            self._db.table("content_items").update(fields).eq("id", str(content_id)).execute()
        )
        rows = cast(builtins.list[dict[str, Any]], resp.data)
        return dict(rows[0]) if rows else None

    async def revert_caption(self, content_id: UUID) -> dict[str, Any] | None:
        """Restore ``caption`` to ``original_caption`` and return the row, or None if missing."""
        resp = await (
            self._db.table("content_items")
            .select("original_caption")
            .eq("id", str(content_id))
            .execute()
        )
        rows = cast(builtins.list[dict[str, Any]], resp.data)
        if not rows:
            return None
        return await self.update(content_id, {"caption": rows[0]["original_caption"]})

    async def delete(self, content_id: UUID) -> bool:
        """Delete a content item by ID and return True if a row was deleted."""
        resp = await self._db.table("content_items").delete().eq("id", str(content_id)).execute()
        rows = cast(builtins.list[dict[str, Any]], resp.data)
        return bool(rows)

    async def pending_cleanup(self, limit: int = 20) -> builtins.list[str]:
        """Return up to ``limit`` storage paths awaiting removal for the current user."""
        resp = await (
            self._db.table("generated_image_cleanup")
            .select("storage_path")
            .is_("removed_at", "null")
            .order("queued_at", desc=False)
            .limit(limit)
            .execute()
        )
        rows = cast(builtins.list[dict[str, Any]], resp.data)
        return [str(row["storage_path"]) for row in rows]

    async def mark_removed(self, paths: builtins.list[str]) -> None:
        """Mark pending cleanup paths as removed for the current user."""
        if not paths:
            return
        now_iso = datetime.now(UTC).isoformat().replace("+00:00", "Z")
        await (
            self._db.table("generated_image_cleanup")
            .update({"removed_at": now_iso})
            .in_("storage_path", paths)
            .is_("removed_at", "null")
            .execute()
        )
