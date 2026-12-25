"""Content library and regeneration schemas."""

from __future__ import annotations

from typing import Annotated, Literal
from uuid import UUID

from fastapi import Query
from pydantic import BaseModel, Field, field_validator, model_validator

from app.errors import VALIDATION_FAILED, ApiError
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
    source_content_id: UUID | None


class RegenerationDefaults(BaseModel):
    """Pre-filled regeneration choices derived from an item's source generation."""

    brand_kit_id: UUID | None
    brand_kit_name: str
    provider: Provider
    text_model: str
    image_model: str | None
    logo_overlay: LogoOverlay | None
    image_retry_available: bool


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
    regeneration: RegenerationDefaults


CAPTION_MAX_LENGTH = 63206


class ContentPatch(BaseModel):
    """Partial update payload for editing or favoriting a content item.

    Exactly one action must be provided per request: a non-blank ``caption``
    (bounded by the item's platform hard limit), ``revert_caption=true``, or an
    explicit ``is_favorite`` boolean.
    """

    # The per-platform limit needs the item, so the service checks it. This bound is the largest
    # platform limit (Facebook), so oversized bodies are refused before any database work.
    caption: str | None = Field(
        default=None,
        max_length=CAPTION_MAX_LENGTH,
        description="Updated caption text (trimmed; 1 to platform character limit).",
    )
    revert_caption: bool = Field(
        default=False,
        description="When true, restores caption to original_caption.",
    )
    is_favorite: bool | None = Field(
        default=None,
        description="Explicit favorite flag value.",
    )

    # A field validator, so the error names ``caption`` and the editor can show it there.
    @field_validator("caption")
    @classmethod
    def _trim_caption(cls, value: str | None) -> str | None:
        if value is None:
            return None
        trimmed = value.strip()
        if not trimmed:
            raise ValueError("Caption cannot be blank.")
        return trimmed

    @model_validator(mode="after")
    def _validate_single_action(self) -> ContentPatch:
        actions = (
            int(self.caption is not None)
            + int(self.revert_caption)
            + int(self.is_favorite is not None)
        )
        if actions != 1:
            raise ValueError("Provide exactly one of caption, revert_caption=true, or is_favorite.")
        return self


class RegenerateRequest(BaseModel):
    """Request payload to regenerate caption, image, or both from an existing item."""

    scope: Literal["caption", "image", "both"]
    brand_kit_id: UUID
    provider: Provider
    text_model: str
    image_model: str | None = None
    logo_overlay: LogoOverlay | None = None

    @model_validator(mode="after")
    def _validate_scope_fields(self) -> RegenerateRequest:
        if self.scope == "caption":
            if self.image_model is not None:
                raise ValueError("image_model must be null when scope is caption.")
            if self.logo_overlay is not None:
                raise ValueError("logo_overlay must be null when scope is caption.")
        elif self.image_model is None or not self.image_model.strip():
            raise ValueError(f"image_model is required when scope is {self.scope}.")
        return self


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
        if created_from is not None and created_to is not None and created_from >= created_to:
            raise ApiError(
                status=422,
                code=VALIDATION_FAILED,
                message="Some fields are invalid.",
                details={
                    "fields": {
                        "created_from": "created_from must be earlier than created_to.",
                        "created_to": "created_to must be later than created_from.",
                    }
                },
            )
        self.platform = platform
        self.brand_kit_id = brand_kit_id
        self.favorite = favorite
        self.created_from = created_from
        self.created_to = created_to
        self.q = q
