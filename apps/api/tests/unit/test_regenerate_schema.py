"""Unit tests for RegenerateRequest scope rules, RegenerationDefaults, and ContentVersion (T007)."""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.schemas.content import (
    ContentItemOut,
    ContentVersion,
    RegenerateRequest,
    RegenerationDefaults,
)
from app.schemas.credentials import Provider


def _base_req(**overrides: object) -> dict[str, object]:
    data: dict[str, object] = {
        "scope": "caption",
        "brand_kit_id": str(uuid4()),
        "provider": "gemini",
        "text_model": "fake-text-gemini",
        "image_model": None,
        "logo_overlay": None,
    }
    data.update(overrides)
    return data


def test_caption_scope_requires_null_image_model_and_logo_overlay() -> None:
    req = RegenerateRequest.model_validate(_base_req(scope="caption"))
    assert req.scope == "caption"
    assert req.image_model is None
    assert req.logo_overlay is None

    with pytest.raises(ValidationError):
        RegenerateRequest.model_validate(_base_req(scope="caption", image_model="fake-img"))

    with pytest.raises(ValidationError):
        RegenerateRequest.model_validate(
            _base_req(
                scope="caption",
                logo_overlay={"logo": "primary", "position": "bottom_right"},
            )
        )


@pytest.mark.parametrize("scope", ["image", "both"])
def test_image_and_both_scopes_require_image_model(scope: str) -> None:
    with pytest.raises(ValidationError):
        RegenerateRequest.model_validate(_base_req(scope=scope, image_model=None))

    with pytest.raises(ValidationError):
        RegenerateRequest.model_validate(_base_req(scope=scope, image_model="   "))

    req = RegenerateRequest.model_validate(
        _base_req(
            scope=scope,
            image_model="fake-image-gemini",
            logo_overlay={"logo": "primary", "position": "top_left"},
        )
    )
    assert req.image_model == "fake-image-gemini"
    assert req.logo_overlay is not None
    assert req.logo_overlay.position == "top_left"


def test_content_version_and_regeneration_defaults_shapes() -> None:
    src_id = uuid4()
    ver = ContentVersion(
        id=uuid4(),
        created_at=datetime(2026, 12, 20, 10, 0, tzinfo=UTC),
        source_content_id=src_id,
    )
    assert ver.source_content_id == src_id

    defaults = RegenerationDefaults(
        brand_kit_id=None,
        brand_kit_name="Deleted Kit",
        provider=Provider.GEMINI,
        text_model="fake-text-gemini",
        image_model="fake-image-gemini",
        logo_overlay=None,
        image_retry_available=True,
    )
    assert defaults.brand_kit_id is None
    assert defaults.image_retry_available is True

    assert "regeneration" in ContentItemOut.model_fields
