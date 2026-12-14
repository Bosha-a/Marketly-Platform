"""User-scoped PostgREST repository for ``public.content_items`` (010)."""

from __future__ import annotations

from typing import Any, cast
from uuid import UUID

from app.db.user_db import UserDb


class ContentRepo:
    """Repository for ``public.content_items`` operations scoped to one authenticated user."""

    def __init__(self, db: UserDb, user_id: UUID) -> None:
        self._db = db
        self._user_id = user_id

    async def get(self, content_id: UUID) -> dict[str, Any] | None:
        """Fetch a single content item by ID, returning None if absent or hidden by RLS."""
        resp = await self._db.table("content_items").select("*").eq("id", str(content_id)).execute()
        rows = cast(list[dict[str, Any]], resp.data)
        return dict(rows[0]) if rows else None
