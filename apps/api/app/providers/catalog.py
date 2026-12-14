"""Version-controlled AI model catalog and registry (FR-001 to FR-005, FR-008)."""

from __future__ import annotations

import tomllib
from dataclasses import dataclass
from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

from pydantic import AnyHttpUrl, BaseModel, ConfigDict, Field, ValidationError, model_validator

from app.config import Settings, get_settings
from app.errors import (
    MODEL_DISABLED,
    MODEL_PROVIDER_MISMATCH,
    MODEL_UNKNOWN,
    VALIDATION_FAILED,
    ApiError,
)
from app.schemas.credentials import Provider
from app.schemas.models import ModelKind

CATALOG_DIR = Path(__file__).resolve().parent

ALLOWED_ASPECT_RATIOS: frozenset[str] = frozenset({"1:1", "4:5", "1.91:1"})
RETIRED_MODEL_IDS: frozenset[str] = frozenset(
    {
        "gpt-image-1",
        "gemini-2.5-flash",
        "gemini-2.5-pro",
    }
)
INITIAL_MODEL_IDS: frozenset[str] = frozenset(
    {
        "gemini-3.5-flash-lite",
        "gemini-nano-banana-2.1",
        "gpt-6.2-sol",
        "gpt-image-2.5-flare",
    }
)


class CatalogError(Exception):
    """Raised when a model catalog TOML file fails structural or policy validation."""


@dataclass(frozen=True, slots=True)
class Selection:
    """Validated explicit model selection persisted alongside a generation (FR-006)."""

    provider: Provider
    text_model: str
    image_model: str | None


class ModelEntry(BaseModel):
    """Single validated entry from a model catalog TOML file."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    id: str = Field(min_length=1, max_length=100, pattern=r"^[a-z0-9][a-z0-9.\-]*$")
    provider: Provider
    kind: ModelKind
    display_name: str = Field(min_length=1, max_length=60)
    aspect_ratios: tuple[str, ...] = ()
    # Image models that accept exact pixel sizes: each side is requested rounded up to a
    # multiple of this step (feature 011, research R2). None means aspect ratio only.
    size_step: int | None = Field(default=None, ge=1, le=64)
    doc_url: AnyHttpUrl | None = None
    verified_at: date | None = None
    enabled: bool = False

    @model_validator(mode="after")
    def _validate_entry_rules(self) -> ModelEntry:
        if self.id in RETIRED_MODEL_IDS:
            raise ValueError(f"retired model id {self.id!r} is forbidden")

        if self.kind == ModelKind.TEXT:
            if self.aspect_ratios:
                raise ValueError("text models must not specify aspect_ratios")
            if self.size_step is not None:
                raise ValueError("text models must not specify size_step")
        elif self.kind == ModelKind.IMAGE:
            if not self.aspect_ratios:
                raise ValueError("image models must specify at least one aspect_ratio")
            if len(set(self.aspect_ratios)) != len(self.aspect_ratios):
                raise ValueError("aspect_ratios must not contain duplicates")
            unknown = sorted(set(self.aspect_ratios) - ALLOWED_ASPECT_RATIOS)
            if unknown:
                raise ValueError(f"unsupported aspect_ratios: {', '.join(unknown)}")

        if self.doc_url is not None and self.doc_url.scheme != "https":
            raise ValueError("doc_url must use https")

        if self.verified_at is not None and self.verified_at > date.today():
            raise ValueError("verified_at cannot be in the future")

        if self.enabled:
            if self.doc_url is None:
                raise ValueError("enabled models require an https doc_url")
            if self.verified_at is None:
                raise ValueError("enabled models require verified_at")

        return self


class ModelRegistry:
    """Immutable in-memory catalog of validated models (never suggests alternatives)."""

    def __init__(self, entries: tuple[ModelEntry, ...]) -> None:
        self._entries = entries
        self._by_id: dict[str, ModelEntry] = {entry.id: entry for entry in entries}

    @classmethod
    def load(cls, path: Path, *, fake: bool = False) -> ModelRegistry:
        """Load and validate a TOML catalog file from ``path``."""
        try:
            with path.open("rb") as handle:
                raw: Any = tomllib.load(handle)
        except (OSError, tomllib.TOMLDecodeError) as exc:
            raise CatalogError(f"Failed to load model catalog {path}: {exc}") from exc

        if not isinstance(raw, dict):
            raise CatalogError(f"Model catalog {path} must be a TOML table")
        raw_models = raw.get("models")
        if not isinstance(raw_models, list):
            raise CatalogError(f"Model catalog {path} must define a [[models]] array")

        entries: list[ModelEntry] = []
        seen_ids: set[str] = set()

        for idx, item in enumerate(raw_models):
            if not isinstance(item, dict):
                raise CatalogError(f"Catalog entry #{idx} in {path} must be a table")
            raw_id = item.get("id", f"<entry #{idx}>")
            if isinstance(raw_id, str):
                if raw_id in RETIRED_MODEL_IDS:
                    raise CatalogError(
                        f"Catalog entry {raw_id!r} uses a retired model ID (forbidden)"
                    )
                if raw_id in seen_ids:
                    raise CatalogError(f"Duplicate model ID {raw_id!r} in {path}")
            try:
                entry = ModelEntry.model_validate(item)
            except ValidationError as exc:
                raise CatalogError(f"Invalid catalog entry {raw_id!r}: {exc}") from exc

            if fake and not entry.id.startswith("fake-"):
                raise CatalogError(
                    f"Fake catalog entry {entry.id!r} must have an ID starting with 'fake-'"
                )

            seen_ids.add(entry.id)
            entries.append(entry)

        if not fake:
            # An initial model that was later retired (moved to RETIRED_MODEL_IDS and its row
            # removed) is no longer required; any other missing initial model is an error.
            missing = sorted(INITIAL_MODEL_IDS - RETIRED_MODEL_IDS - seen_ids)
            if missing:
                raise CatalogError(
                    f"Production catalog {path} is missing initial model IDs: {', '.join(missing)}"
                )

        return cls(tuple(entries))

    def all(self) -> list[ModelEntry]:
        """Return every entry in catalog order."""
        return list(self._entries)

    def enabled(self) -> list[ModelEntry]:
        """Return only enabled entries in catalog order."""
        return [entry for entry in self._entries if entry.enabled]

    def get(self, model_id: str) -> ModelEntry | None:
        """Look up a single entry by ID, or return None if absent."""
        return self._by_id.get(model_id)

    def _validate_model_field(
        self,
        *,
        field_name: str,
        model_id: str,
        expected_provider: Provider,
        expected_kind: ModelKind,
    ) -> ModelEntry:
        entry = self.get(model_id)
        if entry is None:
            raise ApiError(
                status=422,
                code=MODEL_UNKNOWN,
                message="Selected model is unknown. Pick another model.",
                details={"fields": {field_name: MODEL_UNKNOWN}},
            )
        if not entry.enabled:
            raise ApiError(
                status=422,
                code=MODEL_DISABLED,
                message="This model is no longer available. Pick another model.",
                details={"fields": {field_name: MODEL_DISABLED}},
            )
        if entry.provider != expected_provider or entry.kind != expected_kind:
            raise ApiError(
                status=422,
                code=MODEL_PROVIDER_MISMATCH,
                message="Selected model does not match the chosen provider or output type.",
                details={"fields": {field_name: MODEL_PROVIDER_MISMATCH}},
            )
        return entry

    def require_selection(
        self,
        provider: Provider,
        text_model: str,
        image_model: str | None,
        output: Literal["caption", "caption_and_image"],
    ) -> Selection:
        """Validate an explicit model selection and return it unchanged.

        No-fallback guarantee (Article IV.7, FR-005): this method never substitutes,
        defaults, or suggests an alternative model or provider. Callers (generation
        creation and regeneration) must persist and invoke the returned ``Selection``
        verbatim.
        """
        validated_text = self._validate_model_field(
            field_name="text_model",
            model_id=text_model,
            expected_provider=provider,
            expected_kind=ModelKind.TEXT,
        )

        if output == "caption":
            if image_model is not None:
                raise ApiError(
                    status=422,
                    code=VALIDATION_FAILED,
                    message="An image model cannot be provided for caption-only output.",
                    details={"fields": {"image_model": "not_allowed"}},
                )
            return Selection(
                provider=provider,
                text_model=validated_text.id,
                image_model=None,
            )

        if image_model is None:
            raise ApiError(
                status=422,
                code=VALIDATION_FAILED,
                message="An image model is required when generating an image.",
                details={"fields": {"image_model": "required"}},
            )

        validated_image = self._validate_model_field(
            field_name="image_model",
            model_id=image_model,
            expected_provider=provider,
            expected_kind=ModelKind.IMAGE,
        )
        return Selection(
            provider=provider,
            text_model=validated_text.id,
            image_model=validated_image.id,
        )


@lru_cache(maxsize=2)
def _load_registry_for_mode(fake_providers: bool) -> ModelRegistry:
    filename = "models.fake.toml" if fake_providers else "models.toml"
    return ModelRegistry.load(CATALOG_DIR / filename, fake=fake_providers)


def clear_registry_cache() -> None:
    """Clear the process-level cached model registries (intended for tests)."""
    _load_registry_for_mode.cache_clear()


def get_registry(settings: Settings | None = None) -> ModelRegistry:
    """Return the cached ``ModelRegistry`` for the configured provider mode."""
    resolved = settings if settings is not None else get_settings()
    return _load_registry_for_mode(resolved.fake_providers)
