"""Content library and regeneration schemas."""

from __future__ import annotations

from typing import Annotated, Literal
from uuid import UUID

from fastapi import Query
from pydantic import BaseModel

from app.schemas.brand_kits import ColorEntry, Fonts, LogoKind, Platform
from app.schemas.common import UtcDateTime
from app.schemas.credentials import Provider
from app.schemas.generations import LogoOverlay


class ContentListItem(BaseModel):
    """Summary row for paginated content library listings."""

    id: UUID
    platform: Platform
    caption_preview: str
    thumbnail_url: str | None
    brand_kit_name: str
    text_model: str
    image_model: str | None
    is_favorite: bool
    created_at: UtcDateTime


class ContentVersion(BaseModel):
    """Linked version reference for regenerated content items."""

    id: UUID
    created_at: UtcDateTime


class BrandKitSnapshot(BaseModel):
    """Immutable Brand Kit snapshot captured at generation time."""

    id: UUID
    name: str
    colors: list[ColorEntry]
    fonts: Fonts
    logo_kinds: list[LogoKind]


class ContentItemOut(BaseModel):
    """Full content item detail representation."""

    id: UUID
    generation_id: UUID
    source_content_id: UUID | None
    platform: Platform
    caption: str
    original_caption: str
    hashtags: list[str]
    image_url: str | None
    download_url: str | None
    image_width: int | None
    image_height: int | None
    provider: Provider
    text_model: str
    image_model: str | None
    brand_kit_snapshot: BrandKitSnapshot
    is_favorite: bool
    versions: list[ContentVersion]
    created_at: UtcDateTime
    updated_at: UtcDateTime
    # The overlay used when the image was made, read from the generation; null when none was
    # used. Regeneration (014) shows it again so it can be reused (feature 011, FR-006).
    logo_overlay: LogoOverlay | None = None


class ContentPatch(BaseModel):
    """Partial update payload for editing or favoriting a content item."""

    caption: str | None = None
    revert_caption: bool = False
    is_favorite: bool | None = None


class RegenerateRequest(BaseModel):
    """Request payload to regenerate caption, image, or both from an existing item."""

    scope: Literal["caption", "image", "both"]
    brand_kit_id: UUID
    provider: Provider
    text_model: str
    image_model: str | None = None
    logo_overlay: LogoOverlay | None = None


class ContentFilters:
    """Query parameter filter dependency for GET /api/v1/content."""

    def __init__(
        self,
        platform: Annotated[Platform | None, Query()] = None,
        brand_kit_id: Annotated[UUID | None, Query()] = None,
        favorite: Annotated[bool | None, Query()] = None,
        created_from: Annotated[UtcDateTime | None, Query()] = None,
        created_to: Annotated[UtcDateTime | None, Query()] = None,
        q: Annotated[str | None, Query(min_length=2, max_length=200)] = None,
    ) -> None:
        self.platform = platform
        self.brand_kit_id = brand_kit_id
        self.favorite = favorite
        self.created_from = created_from
        self.created_to = created_to
        self.q = q
