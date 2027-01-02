"""User-scoped PostgREST repository for ``public.generations`` (010, 012)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Literal, cast
from uuid import UUID

from app.db.user_db import UserDb

StageName = Literal["caption", "image", "saving"]
TerminalStatus = Literal["succeeded", "partially_succeeded", "failed"]
StartOutcome = Literal[
    "created",
    "replayed",
    "key_reused",
    "rate_limited.per_minute",
    "rate_limited.concurrent",
]


@dataclass(frozen=True, slots=True)
class StartResult:
    """Outcome of calling ``public.start_generation``."""

    outcome: StartOutcome
    row: dict[str, Any] | None = None
    retry_after_s: int | None = None


class GenerationRepo:
    """Repository for ``public.generations`` operations scoped to one authenticated user."""

    def __init__(self, db: UserDb, user_id: UUID) -> None:
        self._db = db
        self._user_id = user_id

    async def _resolve_content_id(self, row: dict[str, Any]) -> str | None:
        if row.get("status") not in {"succeeded", "partially_succeeded"}:
            return None
        c_resp = await (
            self._db.table("content_items")
            .select("id")
            .eq("generation_id", str(row["id"]))
            .limit(1)
            .execute()
        )
        c_rows = cast(list[dict[str, Any]], c_resp.data)
        return str(c_rows[0]["id"]) if c_rows else None

    async def start(
        self,
        row: dict[str, Any],
        idem_key: str | None,
        request_hash: str,
        *,
        slot_available: bool = True,
    ) -> StartResult:
        """Atomically check idempotency/limits and insert a queued row via ``start_generation``.

        ``p_row`` may include ``source_content_id`` and ``regenerate_scope`` (both set or both
        null) for regeneration jobs (014). ``slot_available`` is False when the API has no
        in-process slot for a new job; the function then still replays a matching key but
        refuses to insert.
        """
        resp = await self._db.rpc(
            "start_generation",
            {
                "p_row": row,
                "p_idempotency_key": idem_key,
                "p_request_hash": request_hash,
                "p_slot_available": slot_available,
            },
        ).execute()
        payload = cast(dict[str, Any], resp.data)
        outcome = cast(StartOutcome, payload["outcome"])

        if outcome == "created":
            created = dict(cast(dict[str, Any], payload["generation"]))
            created["content_id"] = None
            return StartResult(outcome="created", row=created)

        if outcome == "replayed":
            replayed = dict(cast(dict[str, Any], payload["generation"]))
            replayed["content_id"] = await self._resolve_content_id(replayed)
            return StartResult(outcome="replayed", row=replayed)

        if outcome in {"rate_limited.per_minute", "rate_limited.concurrent"}:
            return StartResult(outcome=outcome, retry_after_s=int(payload["retry_after_s"]))

        return StartResult(outcome=outcome)

    async def image_storage_full(self) -> bool:
        """True when the caller has used their whole image storage allowance."""
        resp = await self._db.rpc("image_storage_full").execute()
        return bool(resp.data)

    async def source_for(self, content_id: UUID) -> dict[str, Any] | None:
        """Fetch a source content item and its generation under the caller's token, or None."""
        resp = await (
            self._db.table("content_items")
            .select(
                "*, generations!content_items_generation_user_fkey("
                "brand_kit_id, platform, provider, text_model, image_model, "
                "brief, goal, call_to_action, include_hashtags, output, "
                "logo_overlay, status, prompt_version)"
            )
            .eq("id", str(content_id))
            .execute()
        )
        rows = cast(list[dict[str, Any]], resp.data)
        return dict(rows[0]) if rows else None

    async def find_by_key(self, idem_key: str) -> dict[str, Any] | None:
        """Look up an active (last 24 h) generation by idempotency key, or None."""
        cutoff = (datetime.now(UTC) - timedelta(hours=24)).isoformat()
        resp = await (
            self._db.table("generations")
            .select("*")
            .eq("idempotency_key", idem_key)
            .gt("created_at", cutoff)
            .limit(1)
            .execute()
        )
        rows = cast(list[dict[str, Any]], resp.data)
        if not rows:
            return None
        row = dict(rows[0])
        row["content_id"] = await self._resolve_content_id(row)
        return row

    async def get(self, generation_id: UUID) -> dict[str, Any] | None:
        """Fetch a generation row with its linked ``content_id`` if created, or None."""
        resp = await (
            self._db.table("generations").select("*").eq("id", str(generation_id)).execute()
        )
        rows = cast(list[dict[str, Any]], resp.data)
        if not rows:
            return None
        row = dict(rows[0])
        row["content_id"] = await self._resolve_content_id(row)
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
