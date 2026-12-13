"""Brand Kit application service, FastAPI dependency, and snapshot helper."""

from __future__ import annotations

import logging
from collections.abc import Mapping, Sequence
from copy import deepcopy
from datetime import datetime
from typing import Annotated, Any
from uuid import UUID

from fastapi import Depends
from pydantic import ValidationError

from app.auth.deps import CurrentUser, get_current_user
from app.db.user_db import UserDb, get_user_db
from app.errors import not_found
from app.repositories.brand_kits import BrandKitRepo
from app.schemas.brand_kits import BrandKitCreate, BrandKitOut, BrandKitUpdate
from app.schemas.common import Page, PageParams, encode_cursor

logger = logging.getLogger(__name__)


def _row_to_out(row: dict[str, Any]) -> BrandKitOut:
    return BrandKitOut.model_validate({**row, "logos": []})


def _parse_created_at(row: dict[str, Any]) -> datetime:
    return datetime.fromisoformat(str(row["created_at"]).replace("Z", "+00:00"))


class BrandKitService:
    """Application service for user-scoped Brand Kit CRUD."""

    def __init__(self, repo: BrandKitRepo) -> None:
        self._repo = repo

    async def list(self, params: PageParams) -> Page[BrandKitOut]:
        """Return a cursor-paginated page of the user's Brand Kits, newest first."""
        rows = await self._repo.list(params.limit, params.decoded_cursor)
        has_more = len(rows) > params.limit
        page_rows = rows[: params.limit]
        items: list[BrandKitOut] = []
        for row in page_rows:
            try:
                items.append(_row_to_out(row))
            except ValidationError:
                # Defence in depth: the database checks keep new rows readable, but a legacy
                # row written before they were validated must not take the whole page down.
                logger.warning("Skipping unreadable brand_kits row %s", row.get("id"))
        # The cursor comes from the last raw row, so a skipped row never stalls pagination.
        next_cursor = (
            encode_cursor(_parse_created_at(page_rows[-1]), UUID(str(page_rows[-1]["id"])))
            if has_more and page_rows
            else None
        )
        return Page[BrandKitOut](items=items, next_cursor=next_cursor)

    async def create(self, payload: BrandKitCreate) -> BrandKitOut:
        """Create a new Brand Kit and return its API representation."""
        row = await self._repo.insert(
            name=payload.name,
            colors=[color.model_dump() for color in payload.colors],
            fonts=payload.fonts.model_dump(),
        )
        return _row_to_out(row)

    async def get(self, kit_id: UUID) -> BrandKitOut:
        """Return a single Brand Kit or raise 404 brand_kit.not_found."""
        row = await self._repo.get(kit_id)
        if row is None:
            raise not_found("brand_kit")
        return _row_to_out(row)

    async def update(self, kit_id: UUID, payload: BrandKitUpdate) -> BrandKitOut:
        """Apply a partial update to a Brand Kit or raise 404 brand_kit.not_found."""
        fields = payload.model_dump(exclude_unset=True)
        row = await self._repo.update(kit_id, fields)
        if row is None:
            raise not_found("brand_kit")
        return _row_to_out(row)

    async def delete(self, kit_id: UUID) -> None:
        """Delete a Brand Kit and its logo files, or raise 404 brand_kit.not_found.

        The kit's Storage folder is cleared before the row, so a Storage failure keeps the
        kit and the request fails: a retry starts over (FR-006). It is cleared again after
        the row is gone, to catch a logo uploaded in between; once the row is gone no new
        ``brand_assets`` row can point at the folder. A DELETE that finds no kit also
        clears the folder, so retrying a request whose second sweep failed completes it.
        The folder is under the caller's own prefix, so this never reaches another user.
        """
        existed = await self._repo.get(kit_id) is not None
        if existed:
            await self._repo.clear_kit_folder(kit_id)
            existed = await self._repo.delete(kit_id)
        try:
            await self._repo.clear_kit_folder(kit_id)
        except Exception:
            # Best effort: the outcome (204 or 404) is already decided, and the folder is the
            # caller's own; a later DELETE of the same id sweeps it again.
            logger.warning("Logo folder for brand kit %s was not cleared", kit_id, exc_info=True)
        if not existed:
            raise not_found("brand_kit")


def get_brand_kit_service(
    user: Annotated[CurrentUser, Depends(get_current_user)],
    db: Annotated[UserDb, Depends(get_user_db)],
) -> BrandKitService:
    """Resolve ``BrandKitService`` scoped to the authenticated caller."""
    return BrandKitService(BrandKitRepo(db, user.id))


def snapshot(
    kit: BrandKitOut,
    assets: Sequence[Mapping[str, str]] = (),
) -> dict[str, Any]:
    """Build an immutable BrandKitSnapshot dictionary for generation persistence (R7)."""
    return {
        "id": str(kit.id),
        "name": kit.name,
        "colors": deepcopy([color.model_dump() for color in kit.colors]),
        "fonts": deepcopy(kit.fonts.model_dump()),
        "logos": [
            {
                "kind": str(asset["kind"]),
                "storage_path": str(asset["storage_path"]),
            }
            for asset in assets
        ],
    }
