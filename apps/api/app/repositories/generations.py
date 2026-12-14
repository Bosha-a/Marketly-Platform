"""User-scoped PostgREST repository for ``public.generations`` (010)."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, Literal, cast
from uuid import UUID

from app.db.user_db import UserDb

StageName = Literal["caption", "image", "saving"]
TerminalStatus = Literal["succeeded", "partially_succeeded", "failed"]


class GenerationRepo:
    """Repository for ``public.generations`` operations scoped to one authenticated user."""

    def __init__(self, db: UserDb, user_id: UUID) -> None:
        self._db = db
        self._user_id = user_id

    async def insert(self, row: dict[str, Any]) -> dict[str, Any]:
        """Insert a queued generation row and return the persisted record."""
        payload = {**row, "user_id": str(self._user_id)}
        resp = await self._db.table("generations").insert(payload).execute()
        rows = cast(list[dict[str, Any]], resp.data)
        created = dict(rows[0])
        created["content_id"] = None
        return created

    async def get(self, generation_id: UUID) -> dict[str, Any] | None:
        """Fetch a generation row with its linked ``content_id`` if created, or None."""
        resp = await (
            self._db.table("generations").select("*").eq("id", str(generation_id)).execute()
        )
        rows = cast(list[dict[str, Any]], resp.data)
        if not rows:
            return None
        row = dict(rows[0])
        content_id: str | None = None
        if row.get("status") in {"succeeded", "partially_succeeded"}:
            c_resp = await (
                self._db.table("content_items")
                .select("id")
                .eq("generation_id", str(generation_id))
                .limit(1)
                .execute()
            )
            c_rows = cast(list[dict[str, Any]], c_resp.data)
            if c_rows:
                content_id = str(c_rows[0]["id"])
        row["content_id"] = content_id
        return row

    async def mark_running(self, generation_id: UUID, stage: StageName) -> bool:
        """Move ``queued`` or ``running`` row to ``running`` at ``stage``.

        Sets ``started_at`` on the first ``queued -> running`` transition only, never
        overwriting it on later stage changes. Returns False if the row is missing or
        already terminal.
        """
        queued_resp = await (
            self._db.table("generations")
            .update(
                {
                    "status": "running",
                    "stage": stage,
                    "started_at": datetime.now(UTC).isoformat(),
                }
            )
            .eq("id", str(generation_id))
            .eq("status", "queued")
            .execute()
        )
        if cast(list[dict[str, Any]], queued_resp.data):
            return True

        running_resp = await (
            self._db.table("generations")
            .update({"status": "running", "stage": stage})
            .eq("id", str(generation_id))
            .eq("status", "running")
            .execute()
        )
        return bool(cast(list[dict[str, Any]], running_resp.data))

    async def finish(
        self,
        generation_id: UUID,
        status: TerminalStatus,
        error: dict[str, Any] | None,
        content: dict[str, Any] | None,
    ) -> bool:
        """Atomically insert content (if any) and set final status via ``finish_generation``."""
        resp = await self._db.rpc(
            "finish_generation",
            {
                "p_generation_id": str(generation_id),
                "p_status": status,
                "p_error": error,
                "p_content": content,
            },
        ).execute()
        return bool(resp.data)

    async def cancel(self, generation_id: UUID) -> dict[str, Any] | None:
        """Cancel a queued or running generation via ``cancel_generation`` RPC."""
        resp = await self._db.rpc(
            "cancel_generation",
            {"p_generation_id": str(generation_id)},
        ).execute()
        rows = cast(list[dict[str, Any]], resp.data)
        if not rows:
            return None
        row = dict(rows[0])
        row["content_id"] = None
        return row

    async def content_exists(self, content_id: UUID) -> bool:
        """Return True when a ``content_items`` row with ``content_id`` is visible to the user."""
        resp = await (
            self._db.table("content_items").select("id").eq("id", str(content_id)).execute()
        )
        return bool(cast(list[dict[str, Any]], resp.data))

    async def is_canceled(self, generation_id: UUID) -> bool:
        """Return True when the generation is missing, canceled, or cancel-requested."""
        resp = await (
            self._db.table("generations")
            .select("status, cancel_requested")
            .eq("id", str(generation_id))
            .execute()
        )
        rows = cast(list[dict[str, Any]], resp.data)
        if not rows:
            return True
        row = rows[0]
        return row.get("status") == "canceled" or bool(row.get("cancel_requested"))
