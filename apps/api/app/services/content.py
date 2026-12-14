"""Content library detail service and FastAPI dependency (010)."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import Depends, Request

from app.auth.deps import CurrentUser, get_current_user
from app.config import Settings
from app.db.user_db import UserDb, get_user_db
from app.errors import not_found
from app.repositories.content import ContentRepo
from app.schemas.brand_kits import LogoKind
from app.schemas.content import BrandKitSnapshot, ContentItemOut
from app.storage import signing

GENERATED_IMAGES_BUCKET: Literal["generated-images"] = "generated-images"
CONTENT_SIGNED_URL_TTL_S = 600


def _parse_utc(value: Any) -> datetime:
    return datetime.fromisoformat(str(value).replace("Z", "+00:00")).astimezone(UTC)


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
    """Application service for reading saved content items."""

    def __init__(self, repo: ContentRepo, settings: Settings) -> None:
        self._repo = repo
        self._settings = settings

    async def get_detail(self, content_id: UUID) -> ContentItemOut:
        """Return full detail for one content item, or raise 404 ``content.not_found``."""
        row = await self._repo.get(content_id)
        if row is None:
            raise not_found("content")

        created_at = _parse_utc(row["created_at"])
        image_path = row.get("image_path")
        image_url: str | None = None
        download_url: str | None = None

        if isinstance(image_path, str) and signing.is_valid_storage_path(image_path):
            signed = await signing.signed_urls(
                self._settings,
                GENERATED_IMAGES_BUCKET,
                [image_path],
                expires_in=CONTENT_SIGNED_URL_TTL_S,
            )
            if image_path in signed:
                image_url = signed[image_path][0]
                download_name = f"{row['platform']}-{created_at:%Y%m%d-%H%M}.png"
                download_url, _ = await signing.signed_url(
                    self._settings,
                    GENERATED_IMAGES_BUCKET,
                    image_path,
                    expires_in=CONTENT_SIGNED_URL_TTL_S,
                    download=download_name,
                )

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
                "brand_kit_snapshot": _snapshot_to_out(row["brand_kit_snapshot"]),
                "is_favorite": bool(row.get("is_favorite", False)),
                "versions": [],
                "created_at": created_at,
                "updated_at": _parse_utc(row["updated_at"]),
                "logo_overlay": (row.get("generations") or {}).get("logo_overlay"),
            }
        )


def get_content_service(
    request: Request,
    user: Annotated[CurrentUser, Depends(get_current_user)],
    db: Annotated[UserDb, Depends(get_user_db)],
) -> ContentService:
    """Resolve ``ContentService`` scoped to the authenticated caller."""
    settings: Settings = request.app.state.settings
    return ContentService(ContentRepo(db, user.id), settings)
