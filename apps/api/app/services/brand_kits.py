"""Brand Kit application service, FastAPI dependency, and snapshot helper."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from copy import deepcopy
from typing import Annotated, Any
from uuid import UUID

from fastapi import Depends

from app.auth.deps import CurrentUser, get_current_user
from app.db.user_db import UserDb, get_user_db
from app.errors import not_found
from app.repositories.brand_kits import BrandKitRepo
from app.schemas.brand_kits import BrandKitCreate, BrandKitOut, BrandKitUpdate
from app.schemas.common import Page, PageParams, encode_cursor


def _row_to_out(row: dict[str, Any]) -> BrandKitOut:
    return BrandKitOut.model_validate({**row, "logos": []})


class BrandKitService:
    """Application service for user-scoped Brand Kit CRUD."""

    def __init__(self, repo: BrandKitRepo) -> None:
        self._repo = repo

    async def list(self, params: PageParams) -> Page[BrandKitOut]:
        """Return a cursor-paginated page of the user's Brand Kits, newest first."""
        rows = await self._repo.list(params.limit, params.decoded_cursor)
        has_more = len(rows) > params.limit
        page_rows = rows[: params.limit]
        items = [_row_to_out(row) for row in page_rows]
        next_cursor = (
            encode_cursor(items[-1].created_at, items[-1].id) if has_more and items else None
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
        """Delete a Brand Kit or raise 404 brand_kit.not_found."""
        deleted = await self._repo.delete(kit_id)
        if not deleted:
            raise not_found("brand_kit")
        # feature 009: remove logo files after the row is deleted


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
