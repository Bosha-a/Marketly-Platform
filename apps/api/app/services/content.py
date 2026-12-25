"""Content library detail service and FastAPI dependency (010)."""

from __future__ import annotations

import asyncio
import hashlib
import logging
from collections.abc import Awaitable, Callable, Mapping
from datetime import UTC, datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import Depends, Request

from app.auth.deps import CurrentUser, get_current_user
from app.config import Settings
from app.db.user_db import UserDb, get_user_db, user_db_for
from app.domain.platforms import PLATFORMS
from app.errors import VALIDATION_FAILED, ApiError, not_found
from app.generation.captions import hashtag_suffix, utf16_len
from app.generation.runner import GeneratedImageStorage, UserGeneratedStorage
from app.repositories.content import ContentRepo
from app.schemas.brand_kits import LogoKind, Platform
from app.schemas.common import Page, PageParams, encode_cursor
from app.schemas.content import (
    BrandKitSnapshot,
    ContentFilters,
    ContentItemOut,
    ContentListItem,
    ContentPatch,
)
from app.storage import signing

GENERATED_IMAGES_BUCKET: Literal["generated-images"] = "generated-images"
CONTENT_SIGNED_URL_TTL_S = 600
IMAGE_CLEANUP_TIMEOUT_S = 60
logger = logging.getLogger(__name__)


def _parse_utc(value: Any) -> datetime:
    return datetime.fromisoformat(str(value).replace("Z", "+00:00")).astimezone(UTC)


def _image_generation_id(image_path: Any) -> UUID | None:
    """The generation that made an image, from its ``{user}/{generation}/{item}.png`` path."""
    parts = str(image_path or "").split("/")
    try:
        return UUID(parts[1]) if len(parts) == 3 else None
    except ValueError:
        return None


def _snapshot_to_out(snapshot: Mapping[str, Any]) -> BrandKitSnapshot:
    if "logos" in snapshot and isinstance(snapshot["logos"], list):
        logo_kinds = [
            LogoKind(str(item["kind"]))
            for item in snapshot["logos"]
            if isinstance(item, Mapping) and "kind" in item
        ]
    else:
        raw_kinds = snapshot.get("logo_kinds") or []
        logo_kinds = [LogoKind(str(kind)) for kind in raw_kinds]

    return BrandKitSnapshot.model_validate(
        {
            "id": snapshot["id"],
            "name": snapshot["name"],
            "colors": snapshot["colors"],
            "fonts": snapshot["fonts"],
            "logo_kinds": logo_kinds,
        }
    )


class ContentService:
    """Application service for reading, editing, and deleting saved content items."""

    def __init__(
        self,
        repo: ContentRepo,
        settings: Settings,
        storage: GeneratedImageStorage | None = None,
    ) -> None:
        self._repo = repo
        self._settings = settings
        self._storage = storage

    async def drain_cleanup(self, limit: int = 20) -> None:
        """Remove up to ``limit`` queued generated images and mark them removed.

        Storage errors are logged with a SHA-256 digest of the path (never the raw path)
        so pending entries remain queued for the owner's next list or delete request.
        """
        if self._storage is None:
            return
        try:
            paths = await self._repo.pending_cleanup(limit=limit)
        except Exception as exc:
            logger.warning("content.image_cleanup_pending error=%s", type(exc).__name__)
            return

        for path in paths:
            digest = hashlib.sha256(path.encode("utf-8")).hexdigest()[:16]
            try:
                await self._storage.remove([path])
                await self._repo.mark_removed([path])
            except Exception as exc:
                logger.warning(
                    "content.image_cleanup_pending path_sha256=%s error=%s",
                    digest,
                    type(exc).__name__,
                )

    async def list(
        self,
        filters: ContentFilters,
        page: PageParams,
    ) -> Page[ContentListItem]:
        """List content items with cursor pagination, filters, and batched thumbnails."""
        rows = await self._repo.list(filters, page.limit, after=page.decoded_cursor)
        has_more = len(rows) > page.limit
        visible = rows[: page.limit]

        image_paths = [
            str(row["image_path"])
            for row in visible
            if isinstance(row.get("image_path"), str)
            and signing.is_valid_storage_path(str(row["image_path"]))
        ]
        signed_urls: dict[str, tuple[str, datetime]] = {}
        if image_paths:
            try:
                signed_urls = await signing.signed_urls(
                    self._settings,
                    GENERATED_IMAGES_BUCKET,
                    image_paths,
                    expires_in=CONTENT_SIGNED_URL_TTL_S,
                )
            except Exception as exc:
                # Thumbnails are optional: a Storage outage shows placeholders, not a broken
                # library. The detail view still fails loudly, since its image is the point.
                logger.warning("content.thumbnail_signing_failed error=%s", type(exc).__name__)

        items: list[ContentListItem] = []
        for row in visible:
            image_path = row.get("image_path")
            thumb_url = (
                signed_urls[image_path][0]
                if isinstance(image_path, str) and image_path in signed_urls
                else None
            )
            # Every snapshot written by finish_generation has a name; "" only guards bad data.
            kit_name = row.get("kit_name")
            if not isinstance(kit_name, str):
                kit_name = ""

            items.append(
                ContentListItem.model_validate(
                    {
                        "id": row["id"],
                        "platform": row["platform"],
                        "caption_preview": str(row["caption"])[:140],
                        "thumbnail_url": thumb_url,
                        "brand_kit_name": kit_name,
                        "text_model": row["text_model"],
                        "image_model": row.get("image_model"),
                        "is_favorite": bool(row.get("is_favorite", False)),
                        "created_at": _parse_utc(row["created_at"]),
                    }
                )
            )

        next_cursor: str | None = None
        if has_more and visible:
            last = visible[-1]
            next_cursor = encode_cursor(_parse_utc(last["created_at"]), UUID(str(last["id"])))

        return Page(items=items, next_cursor=next_cursor)

    async def get_detail(self, content_id: UUID) -> ContentItemOut:
        """Return full detail for one content item, or raise 404 ``content.not_found``."""
        return await self._detail(content_id, require_links=True)

    async def _detail(self, content_id: UUID, *, require_links: bool) -> ContentItemOut:
        """Build the detail; without ``require_links`` a signing failure gives null links."""
        row = await self._repo.get(content_id)
        if row is None:
            raise not_found("content")

        created_at = _parse_utc(row["created_at"])
        image_path = row.get("image_path")
        image_url: str | None = None
        download_url: str | None = None

        if isinstance(image_path, str) and signing.is_valid_storage_path(image_path):
            try:
                signed = await signing.signed_urls(
                    self._settings,
                    GENERATED_IMAGES_BUCKET,
                    [image_path],
                    expires_in=CONTENT_SIGNED_URL_TTL_S,
                )
                if image_path in signed:
                    image_url = signed[image_path][0]
                    download_name = f"marketly-{row['platform']}-{created_at:%Y-%m-%d}.png"
                    download_url, _ = await signing.signed_url(
                        self._settings,
                        GENERATED_IMAGES_BUCKET,
                        image_path,
                        expires_in=CONTENT_SIGNED_URL_TTL_S,
                        download=download_name,
                    )
            except Exception as exc:
                if require_links:
                    raise
                logger.warning("content.detail_signing_failed error=%s", type(exc).__name__)

        gen = row.get("generations") or {}
        snapshot_out = _snapshot_to_out(row["brand_kit_snapshot"])
        group_id_raw = row.get("version_group_id") or row["id"]
        version_rows = await self._repo.versions(UUID(str(group_id_raw)))
        versions = [
            {
                "id": vr["id"],
                "created_at": _parse_utc(vr["created_at"]),
                "source_content_id": vr.get("source_content_id"),
            }
            for vr in version_rows
        ]
        # A caption-only version reuses an earlier image, whose overlay its own generation
        # doesn't know. Generations outlive their posts, so the image's one can always be read.
        logo_overlay = gen.get("logo_overlay")
        image_gen_id = _image_generation_id(image_path)
        if image_gen_id is not None and image_gen_id != UUID(str(row["generation_id"])):
            logo_overlay = await self._repo.logo_overlay_of(image_gen_id)
        image_retry_available = (
            gen.get("status") == "partially_succeeded"
            and gen.get("output") == "caption_and_image"
            and row.get("image_path") is None
        )
        regeneration = {
            "brand_kit_id": gen.get("brand_kit_id"),
            "brand_kit_name": snapshot_out.name,
            "provider": gen.get("provider", row["provider"]),
            "text_model": gen.get("text_model", row["text_model"]),
            "image_model": row.get("image_model"),
            "logo_overlay": logo_overlay,
            "image_retry_available": image_retry_available,
        }

        return ContentItemOut.model_validate(
            {
                "id": row["id"],
                "generation_id": row["generation_id"],
                "source_content_id": row.get("source_content_id"),
                "platform": row["platform"],
                "caption": row["caption"],
                "original_caption": row["original_caption"],
                "hashtags": list(row.get("hashtags") or []),
                "image_url": image_url,
                "download_url": download_url,
                "image_width": row.get("image_width"),
                "image_height": row.get("image_height"),
                "provider": row["provider"],
                "text_model": row["text_model"],
                "image_model": row.get("image_model"),
                "brand_kit_snapshot": snapshot_out,
                "is_favorite": bool(row.get("is_favorite", False)),
                "versions": versions,
                "created_at": created_at,
                "updated_at": _parse_utc(row["updated_at"]),
                "logo_overlay": logo_overlay,
                "regeneration": regeneration,
            }
        )

    async def patch(self, content_id: UUID, payload: ContentPatch) -> ContentItemOut:
        """Apply one edit/revert/favorite action and return updated ``ContentItemOut``."""
        if payload.caption is not None:
            existing = await self._repo.get(content_id)
            if existing is None:
                raise not_found("content")
            platform = Platform(str(existing["platform"]))
            limit = PLATFORMS[platform].caption_hard_limit
            # Same rule as generation's fit_caption: what Copy produces must fit the platform.
            hashtags = [str(tag) for tag in existing.get("hashtags") or []]
            if utf16_len(payload.caption + hashtag_suffix(hashtags)) > limit:
                subject = "Caption and hashtags together" if hashtags else "Caption"
                raise ApiError(
                    status=422,
                    code=VALIDATION_FAILED,
                    message="Some fields are invalid.",
                    details={
                        "fields": {
                            "caption": (
                                f"{subject} must be at most {limit} characters "
                                f"for {platform.value}."
                            )
                        }
                    },
                )
            updated = await self._repo.update(content_id, {"caption": payload.caption})
        elif payload.revert_caption:
            updated = await self._repo.revert_caption(content_id)
        else:
            updated = await self._repo.update(
                content_id, {"is_favorite": bool(payload.is_favorite)}
            )

        if updated is None:
            raise not_found("content")
        # The change is already saved, so a Storage outage must not report it as failed.
        return await self._detail(content_id, require_links=False)

    async def delete(self, content_id: UUID) -> None:
        """Delete a content item (404 if missing); its image is queued for removal."""
        deleted = await self._repo.delete(content_id)
        if not deleted:
            raise not_found("content")


def get_content_service(
    request: Request,
    user: Annotated[CurrentUser, Depends(get_current_user)],
    db: Annotated[UserDb, Depends(get_user_db)],
) -> ContentService:
    """Resolve ``ContentService`` scoped to the authenticated caller."""
    settings: Settings = request.app.state.settings
    return ContentService(ContentRepo(db, user.id), settings, UserGeneratedStorage(db))


def get_image_cleanup(
    request: Request,
    user: Annotated[CurrentUser, Depends(get_current_user)],
) -> Callable[[], Awaitable[None]]:
    """Return a task that drains the caller's queued image removals after the response.

    It opens its own ``UserDb`` because the request's one belongs to the request.
    """
    settings: Settings = request.app.state.settings

    async def cleanup() -> None:
        db = user_db_for(user.id, user.access_token, settings)
        try:
            async with asyncio.timeout(IMAGE_CLEANUP_TIMEOUT_S):
                service = ContentService(
                    ContentRepo(db, user.id), settings, UserGeneratedStorage(db)
                )
                await service.drain_cleanup()
        except TimeoutError:
            # Whatever is left stays queued for the next list or delete.
            logger.warning("content.image_cleanup_pending error=TimeoutError")
        finally:
            await db.aclose()

    return cleanup
