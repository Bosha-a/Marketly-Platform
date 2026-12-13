"""Brand Kit application service, FastAPI dependency, and snapshot helper."""

from __future__ import annotations

import logging
from collections.abc import Mapping, Sequence
from copy import deepcopy
from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID, uuid4

import anyio.to_thread
from fastapi import Depends, Request
from pydantic import ValidationError
from starlette.datastructures import UploadFile

from app.auth.deps import CurrentUser, get_current_user
from app.config import Settings
from app.db.user_db import UserDb, get_user_db
from app.errors import (
    ASSET_NOT_FOUND,
    ASSET_TOO_LARGE,
    ASSET_UNSUPPORTED_TYPE,
    ApiError,
    not_found,
)
from app.images.sanitize import (
    MAX_LOGO_BYTES,
    ImageTooLargeError,
    UnsupportedImageTypeError,
    sanitize,
)
from app.repositories.brand_assets import BrandAssetRepo
from app.repositories.brand_kits import BrandKitRepo
from app.schemas.brand_kits import (
    BrandKitCreate,
    BrandKitOut,
    BrandKitUpdate,
    LogoKind,
    LogoOut,
)
from app.schemas.common import Page, PageParams, encode_cursor
from app.storage import signing

logger = logging.getLogger(__name__)
BRAND_ASSETS_BUCKET: Literal["brand-assets"] = "brand-assets"
LOGO_SIGNED_URL_TTL_S = 600
_UPLOAD_CHUNK_BYTES = 64 * 1024
_SLOT_WRITE_ATTEMPTS = 5
_LOGO_KIND_ORDER: dict[str, int] = {
    LogoKind.PRIMARY.value: 0,
    LogoKind.LIGHT.value: 1,
    LogoKind.ICON.value: 2,
}


def _row_to_out(row: dict[str, Any], logos: list[LogoOut] | None = None) -> BrandKitOut:
    return BrandKitOut.model_validate({**row, "logos": logos or []})


def _parse_created_at(row: dict[str, Any]) -> datetime:
    return datetime.fromisoformat(str(row["created_at"]).replace("Z", "+00:00"))


async def _read_upload_bounded(upload: UploadFile) -> bytes:
    chunks: list[bytes] = []
    total = 0
    while True:
        chunk = await upload.read(_UPLOAD_CHUNK_BYTES)
        if not chunk:
            break
        total += len(chunk)
        if total > MAX_LOGO_BYTES:
            raise ApiError(
                status=413,
                code=ASSET_TOO_LARGE,
                message="Logo file is too large. Maximum size is 5 MB.",
            )
        chunks.append(chunk)
    return b"".join(chunks)


class BrandKitService:
    """Application service for user-scoped Brand Kit and Logo CRUD."""

    def __init__(
        self,
        repo: BrandKitRepo,
        *,
        asset_repo: BrandAssetRepo | None = None,
        settings: Settings | None = None,
        user_id: UUID | None = None,
    ) -> None:
        self._repo = repo
        self._asset_repo = asset_repo
        self._settings = settings
        self._user_id = user_id

    async def _hydrate_logos_by_kit(self, kit_ids: Sequence[UUID]) -> dict[str, list[LogoOut]]:
        """Signed logos per kit. Logos are optional decoration on a kit read: any failure here
        (a row that can't be read, a path that fails validation, a file Storage can't sign,
        or Storage being down) is logged and leaves that logo out, never the kit."""
        if self._asset_repo is None or not kit_ids:
            return {}
        try:
            asset_rows = await self._asset_repo.list_for_kits(kit_ids)
            paths = []
            for row in asset_rows:
                path = str(row.get("storage_path", ""))
                if signing.is_valid_storage_path(path):
                    paths.append(path)
                else:
                    logger.warning("Skipping logo %s with an invalid storage path", row.get("id"))
            signed = (
                await signing.signed_urls(
                    self._require_settings(),
                    BRAND_ASSETS_BUCKET,
                    paths,
                    expires_in=LOGO_SIGNED_URL_TTL_S,
                )
                if paths
                else {}
            )
        except Exception:
            logger.warning("Could not load logos for %d kit(s)", len(kit_ids), exc_info=True)
            return {}

        grouped: dict[str, list[LogoOut]] = {}
        for row in asset_rows:
            link = signed.get(str(row.get("storage_path", "")))
            if link is None:
                continue
            url, expires_at = link
            try:
                logo = LogoOut(
                    kind=LogoKind(str(row["kind"])),
                    url=url,
                    mime_type=str(row["mime_type"]),
                    width=int(row["width"]),
                    height=int(row["height"]),
                    expires_at=expires_at,
                )
            except (KeyError, TypeError, ValueError):
                logger.warning("Skipping unreadable brand_assets row %s", row.get("id"))
                continue
            grouped.setdefault(str(row["brand_kit_id"]), []).append(logo)
        for logos in grouped.values():
            logos.sort(key=lambda item: _LOGO_KIND_ORDER.get(item.kind.value, 99))
        return grouped

    async def list(self, params: PageParams) -> Page[BrandKitOut]:
        """Return a cursor-paginated page of the user's Brand Kits, newest first."""
        rows = await self._repo.list(params.limit, params.decoded_cursor)
        has_more = len(rows) > params.limit
        page_rows = rows[: params.limit]
        kit_ids = [UUID(str(row["id"])) for row in page_rows]
        logos_by_kit = await self._hydrate_logos_by_kit(kit_ids)

        items: list[BrandKitOut] = []
        for row in page_rows:
            kit_key = str(row["id"])
            try:
                items.append(_row_to_out(row, logos=logos_by_kit.get(kit_key, [])))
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
        logos_by_kit = await self._hydrate_logos_by_kit([kit_id])
        return _row_to_out(row, logos=logos_by_kit.get(str(kit_id), []))

    async def update(self, kit_id: UUID, payload: BrandKitUpdate) -> BrandKitOut:
        """Apply a partial update to a Brand Kit or raise 404 brand_kit.not_found."""
        fields = payload.model_dump(exclude_unset=True)
        row = await self._repo.update(kit_id, fields)
        if row is None:
            raise not_found("brand_kit")
        logos_by_kit = await self._hydrate_logos_by_kit([kit_id])
        return _row_to_out(row, logos=logos_by_kit.get(str(kit_id), []))

    async def delete(self, kit_id: UUID) -> None:
        """Delete a Brand Kit and its logo files, or raise 404 brand_kit.not_found.

        The kit's Storage folder is cleared before the row, so a Storage failure keeps the
        kit and the request fails: a retry starts over (FR-006). It is cleared again after
        the row is gone, to catch a logo uploaded in between; once the row is gone no new
        ``brand_assets`` row can point at the folder. A DELETE that finds no kit also
        clears the folder, so retrying a request whose second sweep failed completes it.
        The folder is under the caller's own prefix, so this never reaches another user.
        """
        folder = f"{self._require_user_id()}/brand-kits/{kit_id}"
        settings = self._require_settings()
        existed = await self._repo.get(kit_id) is not None
        if existed:
            await signing.clear_folder(settings, BRAND_ASSETS_BUCKET, folder)
            existed = await self._repo.delete(kit_id)
        try:
            await signing.clear_folder(settings, BRAND_ASSETS_BUCKET, folder)
        except Exception:
            # Best effort: the outcome (204 or 404) is already decided, and the folder is the
            # caller's own; a later DELETE of the same id sweeps it again.
            logger.warning("Logo folder for brand kit %s was not cleared", kit_id, exc_info=True)
        if not existed:
            raise not_found("brand_kit")

    async def require_kit(self, kit_id: UUID) -> None:
        """Raise 404 ``brand_kit.not_found`` unless the caller owns ``kit_id`` (RLS)."""
        if await self._repo.get(kit_id) is None:
            raise not_found("brand_kit")

    async def put_logo(self, kit_id: UUID, kind: LogoKind, upload: UploadFile) -> LogoOut:
        """Validate, sanitize, store, and sign a Brand Kit logo upload (R6).

        The new file is uploaded under a fresh name, then the slot's row is pointed at it with
        a compare-and-swap, so the file removed afterwards is exactly the one this request
        displaced, even when other PUTs or DELETEs for the same slot run at the same time.
        A retried PUT is therefore safe: it displaces, and removes, the previous attempt's file.
        """
        await self.require_kit(kit_id)

        raw_bytes = await _read_upload_bounded(upload)
        try:
            sanitized = await anyio.to_thread.run_sync(sanitize, raw_bytes)
        except ImageTooLargeError as exc:
            raise ApiError(status=413, code=ASSET_TOO_LARGE, message=str(exc)) from None
        except UnsupportedImageTypeError as exc:
            raise ApiError(status=415, code=ASSET_UNSUPPORTED_TYPE, message=str(exc)) from None

        asset_repo = self._require_asset_repo()
        settings = self._require_settings()
        user_id = self._require_user_id()

        new_path = f"{user_id}/brand-kits/{kit_id}/{uuid4()}.{sanitized.ext}"
        await signing.upload_object(
            settings,
            BRAND_ASSETS_BUCKET,
            new_path,
            sanitized.data,
            sanitized.mime_type,
        )
        fields: dict[str, Any] = {
            "kit_id": kit_id,
            "kind": kind,
            "storage_path": new_path,
            "mime_type": sanitized.mime_type,
            "width": sanitized.width,
            "height": sanitized.height,
            "byte_size": len(sanitized.data),
        }
        displaced: str | None = None
        try:
            displaced = await self._point_slot_at(asset_repo, fields)
        except Exception:
            if not await self._slot_names(asset_repo, kit_id, kind, new_path):
                raise
            # The write committed and only its response was lost. Carry on: the file it
            # displaced is unknown and stays behind, under the kit folder that kit delete sweeps.
            logger.warning("Logo write for %s committed despite an error", new_path)

        if displaced is not None and displaced != new_path:
            try:
                await signing.remove_objects(settings, BRAND_ASSETS_BUCKET, [displaced])
            except Exception:
                logger.warning("Failed to remove old logo file %s", displaced, exc_info=True)

        url, expires_at = await signing.signed_url(
            settings,
            BRAND_ASSETS_BUCKET,
            new_path,
            expires_in=LOGO_SIGNED_URL_TTL_S,
        )
        return LogoOut(
            kind=kind,
            url=url,
            mime_type=sanitized.mime_type,
            width=sanitized.width,
            height=sanitized.height,
            expires_at=expires_at,
        )

    async def _point_slot_at(
        self, asset_repo: BrandAssetRepo, fields: dict[str, Any]
    ) -> str | None:
        """Make the slot name ``fields["storage_path"]``; return the path it displaced."""
        for _ in range(_SLOT_WRITE_ATTEMPTS):
            current = await asset_repo.get(fields["kit_id"], fields["kind"])
            if current is None:
                if await asset_repo.insert(**fields):
                    return None
                continue  # another request filled the slot first; swap against its row
            expected = str(current["storage_path"])
            if await asset_repo.replace(expected_path=expected, **fields):
                return expected
        raise RuntimeError("Logo slot kept changing; giving up")

    async def _slot_names(
        self, asset_repo: BrandAssetRepo, kit_id: UUID, kind: LogoKind, new_path: str
    ) -> bool:
        """After a failed write: True if the slot names ``new_path`` anyway (the write
        committed). Otherwise the new file is removed, unless the state can't be read, in
        which case it is kept rather than risk deleting a file a committed row names."""
        settings = self._require_settings()
        try:
            current = await asset_repo.get(kit_id, kind)
        except Exception:
            logger.warning("Kept %s: could not confirm whether its row committed", new_path)
            return False
        if current is not None and str(current["storage_path"]) == new_path:
            return True
        try:
            await signing.remove_objects(settings, BRAND_ASSETS_BUCKET, [new_path])
        except Exception:
            logger.warning("Failed to clean up logo %s after DB error", new_path, exc_info=True)
        return False

    async def delete_logo(self, kit_id: UUID, kind: LogoKind) -> None:
        """Delete a Brand Kit logo record and best-effort remove its object from Storage (R8).

        The file removed is the one named by the row this call deleted, not by an earlier
        read, so an overlapping PUT can't make it remove the wrong file.
        """
        await self.require_kit(kit_id)
        asset_repo = self._require_asset_repo()
        settings = self._require_settings()

        deleted_path = await asset_repo.delete(kit_id, kind)
        if deleted_path is None:
            raise ApiError(status=404, code=ASSET_NOT_FOUND, message="Logo not found.")
        try:
            await signing.remove_objects(settings, BRAND_ASSETS_BUCKET, [deleted_path])
        except Exception:
            logger.warning("Failed to remove deleted logo file %s", deleted_path, exc_info=True)

    async def snapshot_for_kit(self, kit_id: UUID) -> dict[str, Any]:
        """Load a kit and its stored asset paths into an immutable BrandKitSnapshot."""
        kit = await self.get(kit_id)
        assets: list[dict[str, Any]] = []
        if self._asset_repo is not None:
            assets = await self._asset_repo.list_for_kits([kit_id])
        return snapshot(kit, assets)

    def _require_settings(self) -> Settings:
        if self._settings is None:
            raise RuntimeError("BrandKitService requires Settings for storage operations")
        return self._settings

    def _require_user_id(self) -> UUID:
        if self._user_id is None:
            raise RuntimeError("BrandKitService requires user_id for storage operations")
        return self._user_id

    def _require_asset_repo(self) -> BrandAssetRepo:
        if self._asset_repo is None:
            raise RuntimeError("BrandKitService requires BrandAssetRepo for logo operations")
        return self._asset_repo


def get_brand_kit_service(
    request: Request,
    user: Annotated[CurrentUser, Depends(get_current_user)],
    db: Annotated[UserDb, Depends(get_user_db)],
) -> BrandKitService:
    """Resolve ``BrandKitService`` scoped to the authenticated caller."""
    settings: Settings = request.app.state.settings
    return BrandKitService(
        BrandKitRepo(db, user.id),
        asset_repo=BrandAssetRepo(db, user.id),
        settings=settings,
        user_id=user.id,
    )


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
