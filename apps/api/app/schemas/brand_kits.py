"""Brand Kit and logo asset schemas."""

from __future__ import annotations

import re
from enum import StrEnum
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, field_validator, model_validator

from app.schemas.common import UtcDateTime

COLOR_LABEL_MAX_LENGTH = 40
_HEX_COLOR_RE = re.compile(r"^#[0-9A-Fa-f]{6}$")


def _validate_kit_name(value: object) -> str:
    if not isinstance(value, str):
        raise ValueError("Brand Kit name must be a string.")
    stripped = value.strip()
    if not (1 <= len(stripped) <= 60):
        raise ValueError("Brand Kit name must be 1 to 60 characters.")
    return stripped


def _validate_kit_colors(colors: list[ColorEntry]) -> list[ColorEntry]:
    if not (1 <= len(colors) <= 10):
        raise ValueError("Choose between 1 and 10 colors.")
    primary_count = sum(1 for entry in colors if entry.role == "primary")
    if primary_count != 1:
        raise ValueError("Choose exactly one primary color.")
    return colors


class Platform(StrEnum):
    """Supported social media target platforms."""

    FACEBOOK = "facebook"
    INSTAGRAM = "instagram"
    LINKEDIN = "linkedin"


class LogoKind(StrEnum):
    """Brand logo variant slots."""

    PRIMARY = "primary"
    LIGHT = "light"
    ICON = "icon"


class ColorEntry(BaseModel):
    """Brand color swatch definition."""

    hex: str
    label: str | None = None
    role: Literal["primary", "secondary", "accent", "neutral", "background"]

    @field_validator("hex", mode="before")
    @classmethod
    def _validate_hex(cls, value: object) -> str:
        if not isinstance(value, str) or not _HEX_COLOR_RE.fullmatch(value):
            raise ValueError("Use a color like #1A2B3C.")
        return value.upper()

    @field_validator("label", mode="before")
    @classmethod
    def _validate_label(cls, value: object) -> str | None:
        if value is None:
            return None
        if not isinstance(value, str):
            raise ValueError("Color label must be a string.")
        stripped = value.strip()
        if not stripped:
            return None
        if len(stripped) > COLOR_LABEL_MAX_LENGTH:
            raise ValueError(f"Color label must be at most {COLOR_LABEL_MAX_LENGTH} characters.")
        return stripped


class FontSpec(BaseModel):
    """Typography family and fallback specification."""

    family: str
    fallback: Literal["serif", "sans-serif", "monospace"]

    @field_validator("family", mode="before")
    @classmethod
    def _validate_family(cls, value: object) -> str:
        if not isinstance(value, str):
            raise ValueError("Font family must be a string.")
        stripped = value.strip()
        if not (1 <= len(stripped) <= 60):
            raise ValueError("Font family must be 1 to 60 characters.")
        return stripped


class Fonts(BaseModel):
    """Heading and body font configuration."""

    heading: FontSpec
    body: FontSpec


class BrandKitCreate(BaseModel):
    """Payload to create a Brand Kit."""

    name: str
    colors: list[ColorEntry]
    fonts: Fonts

    @field_validator("name", mode="before")
    @classmethod
    def _validate_name(cls, value: object) -> str:
        return _validate_kit_name(value)

    @field_validator("colors", mode="after")
    @classmethod
    def _validate_colors(cls, value: list[ColorEntry]) -> list[ColorEntry]:
        return _validate_kit_colors(value)


class BrandKitUpdate(BaseModel):
    """Partial update payload for a Brand Kit."""

    name: str | None = None
    colors: list[ColorEntry] | None = None
    fonts: Fonts | None = None

    @field_validator("name", mode="before")
    @classmethod
    def _validate_name(cls, value: object) -> str:
        if value is None:
            raise ValueError("Brand Kit name cannot be null.")
        return _validate_kit_name(value)

    @field_validator("colors", mode="before")
    @classmethod
    def _reject_null_colors(cls, value: object) -> object:
        if value is None:
            raise ValueError("Colors cannot be null.")
        return value

    @field_validator("colors", mode="after")
    @classmethod
    def _validate_colors(cls, value: list[ColorEntry] | None) -> list[ColorEntry] | None:
        if value is None:
            raise ValueError("Colors cannot be null.")
        return _validate_kit_colors(value)

    @field_validator("fonts", mode="before")
    @classmethod
    def _reject_null_fonts(cls, value: object) -> object:
        if value is None:
            raise ValueError("Fonts cannot be null.")
        return value

    @model_validator(mode="after")
    def _require_non_empty_subset(self) -> BrandKitUpdate:
        if not self.model_fields_set:
            raise ValueError("Provide at least one field to update.")
        return self


class LogoOut(BaseModel):
    """Signed metadata for an uploaded Brand Kit logo."""

    kind: LogoKind
    url: str
    mime_type: str
    width: int
    height: int
    expires_at: UtcDateTime


class BrandKitOut(BaseModel):
    """Full Brand Kit representation."""

    id: UUID
    name: str
    colors: list[ColorEntry]
    fonts: Fonts
    logos: list[LogoOut]
    created_at: UtcDateTime
    updated_at: UtcDateTime
